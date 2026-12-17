"""Capture and resolve the original Q&A prompt evidence without retrieving anew."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.chat import ChatSession, Message, MessageRole
from app.models.chunk import Chunk
from app.models.collection import Collection
from app.models.document import Document, DocumentStatus


class EvidenceAccessDenied(Exception):
    """The requested assistant message is outside the authorized scope."""


class EvidenceUnavailable(Exception):
    """The complete original prompt evidence could not be established."""


class EvidenceStorageUnavailable(Exception):
    """The SQL read could not be completed."""


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source_id: str
    document_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
    document_name: str
    page_number: Annotated[int, Field(ge=1)]
    chunk_index: Annotated[int, Field(ge=0)]
    chunk_id: str
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]

    @model_validator(mode="after")
    def canonical_identity(self):
        if self.chunk_id != f"{self.document_id}_p{self.page_number}_c{self.chunk_index}":
            raise ValueError("Inconsistent chunk identity")
        return self


class EvidenceManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: Literal[1]
    sources: Annotated[list[SourceReference], Field(min_length=1)]
    selected_source_ids: list[str]

    @field_validator("version", mode="before")
    @classmethod
    def require_integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("Invalid manifest version")
        return value

    @model_validator(mode="after")
    def validate_source_sets(self):
        labels = [source.source_id for source in self.sources]
        if labels != [f"S{i}" for i in range(1, len(labels) + 1)]:
            raise ValueError("Invalid prompt source order")
        if len({source.chunk_id for source in self.sources}) != len(labels):
            raise ValueError("Duplicate prompt chunk")
        if len(set(self.selected_source_ids)) != len(self.selected_source_ids) or not set(self.selected_source_ids) <= set(labels):
            raise ValueError("Invalid selected source labels")
        return self


def _digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def build_manifest(prompt_sources: dict, selected_source_ids: list[str]) -> dict:
    """Use the same ordered source map as the prompt renderer."""
    return EvidenceManifest.model_validate({
        "version": 1,
        "sources": [
            {
                "source_id": label,
                "document_id": source["document_id"],
                "document_name": source["document_name"],
                "page_number": source["page_number"],
                "chunk_index": source["chunk_index"],
                "chunk_id": f"{source['document_id']}_p{source['page_number']}_c{source['chunk_index']}",
                "sha256": _digest(source["chunk_text"]),
            }
            for label, source in prompt_sources.items()
        ],
        "selected_source_ids": selected_source_ids,
    }).model_dump()


@dataclass(frozen=True)
class EvidenceSnapshot:
    passages: tuple[tuple[SourceReference, str], ...]
    selected_source_ids: tuple[str, ...]


def _authorized_message(user_id: UUID, session_id: UUID, message_id: UUID):
    return (
        select(Message.evidence_manifest, Collection.id, Collection.delete_requested_at)
        .select_from(Message)
        .join(ChatSession, ChatSession.id == Message.session_id)
        .join(Collection, Collection.id == ChatSession.collection_id)
        .where(Message.id == message_id, Message.role == MessageRole.assistant,
               ChatSession.id == session_id, ChatSession.user_id == user_id, Collection.user_id == user_id)
    )


def resolve_evidence(db: Session, user_id: UUID, session_id: UUID, message_id: UUID) -> EvidenceSnapshot:
    """Read a complete eligible snapshot. The caller owns the read transaction."""
    authorized = _authorized_message(user_id, session_id, message_id)
    try:
        row = db.execute(authorized).one_or_none()
        if row is None:
            raise EvidenceAccessDenied()
        raw, collection_id, deleted = row
        if deleted is not None:
            raise EvidenceUnavailable()
        try:
            manifest = EvidenceManifest.model_validate(raw)
        except ValidationError:
            raise EvidenceUnavailable() from None

        # Reassert ownership and lifecycle conditions in the same statement
        # that reads the text. No row locks or external calls are needed.
        statement = (
            authorized.add_columns(Chunk.chroma_id, Chunk.document_id, Chunk.page_number,
                                   Chunk.chunk_index, Chunk.content)
            .join(Document, Document.collection_id == Collection.id)
            .join(Chunk, Chunk.document_id == Document.id)
            .where(Collection.id == collection_id, Collection.delete_requested_at.is_(None),
                   Document.status == DocumentStatus.ready, Document.delete_requested_at.is_(None),
                   Chunk.chroma_id.in_([source.chunk_id for source in manifest.sources]))
        )
        chunks = {}
        for current, _, _, chunk_id, document_id, page, index, content in db.execute(statement):
            if current != raw or chunk_id in chunks:
                raise EvidenceUnavailable()
            chunks[chunk_id] = (document_id, page, index, content)

        passages = []
        for source in manifest.sources:
            chunk = chunks.get(source.chunk_id)
            if chunk is None:
                raise EvidenceUnavailable()
            document_id, page, index, content = chunk
            if (document_id, page, index) != (UUID(source.document_id), source.page_number, source.chunk_index):
                raise EvidenceUnavailable()
            if _digest(content) != source.sha256:
                raise EvidenceUnavailable()
            passages.append((source, content))
        return EvidenceSnapshot(tuple(passages), tuple(manifest.selected_source_ids))
    except SQLAlchemyError:
        raise EvidenceStorageUnavailable() from None


def revalidate_evidence(db: Session, user_id: UUID, session_id: UUID, message_id: UUID,
                        snapshot: EvidenceSnapshot) -> None:
    """Recheck using a fresh read transaction before releasing a future assessment."""
    if resolve_evidence(db, user_id, session_id, message_id) != snapshot:
        raise EvidenceUnavailable()
