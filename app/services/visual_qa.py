"""One opt-in vision call over a trusted, request-local PDF crop."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from threading import BoundedSemaphore
from typing import Annotated, Literal
from uuid import UUID

from groq import GroqError
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select

from app.core.collection_artifacts import collection_artifact_lock
from app.core.config import settings
from app.core.llm import classify_provider_error, get_llm, parse_structured_content
from app.core.observability import event
from app.models.chat import ChatSession, Message, MessageRole
from app.models.document import DocumentStatus
from app.repositories import document_repository
from app.schemas.chat import ChatResponse, MessageResponse, VisualQuestion
from app.services import collection_service, retrieval_service
from app.services.storage_service import storage_service
from app.services.chat_service import ChatSessionNotFoundError, SessionCollectionMismatchError, get_owned_session
from app.utils.visual_pdf import FigureRegion, figure_labels, inspect_figures, mentions_figure_caption


_PICK_PAGE = "I couldn't identify a single reliable figure. Choose a PDF and its physical page in Ask about figures, then send the question again."
_PAGE_UNCLEAR = "I could not isolate one readable figure on that physical page. Try naming the figure or choosing another page."
_RENDER_FAILED = "I could not isolate and render one readable figure. Try selecting the PDF and physical page."
_UNAVAILABLE = "The original figure is unavailable. Choose an available PDF and its physical page."
_ABSTAIN = "I couldn't determine the answer from the visible labels or relationships in this figure."
_PROVIDER_FAILED = "The vision service is temporarily unavailable. Please try again later."
_MAX_CANDIDATE_PAGES = 3
_slots = BoundedSemaphore(2)


class VisualQAUnavailable(Exception):
    """This deployment has not enabled visual requests."""


class VisualQABusy(Exception):
    """All visual-processing slots are occupied."""


class _VisionAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    answer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000, pattern=r"^[^\x00]*$")]
    supported: bool
    used_source_ids: list[Literal["V1"]] = Field(max_length=1)

    @model_validator(mode="after")
    def validate_attribution(self):
        if self.supported:
            if not self.answer or self.used_source_ids != ["V1"]:
                raise ValueError("Supported answers require the supplied figure")
        elif self.used_source_ids:
            raise ValueError("Abstention cannot select a source")
        return self


_Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class VisualSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source_id: Literal["V1"] = "V1"
    kind: Literal["figure"] = "figure"
    document_id: UUID
    document_sha256: _Digest
    document_name: str
    page_number: int = Field(ge=1)
    region: tuple[int, int, int, int]
    coordinates: Literal["pymupdf-unrotated-cropbox-millipoints-v1"] = "pymupdf-unrotated-cropbox-millipoints-v1"
    image_sha256: _Digest
    visual_id: str

    @staticmethod
    def identity(document_id, document_sha256, page_number, region):
        key = json.dumps([str(document_id), document_sha256, page_number, region], separators=(",", ":"))
        return "figure-v1-" + sha256(key.encode("ascii")).hexdigest()

    @model_validator(mode="after")
    def validate_identity(self):
        x0, y0, x1, y1 = self.region
        if not (0 <= x0 < x1 and 0 <= y0 < y1):
            raise ValueError("Invalid visual region")
        if self.visual_id != self.identity(self.document_id, self.document_sha256, self.page_number, self.region):
            raise ValueError("Inconsistent visual identity")
        return self


class VisualEvidenceManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    version: Literal[2] = 2
    sources: tuple[VisualSource]
    selected_source_ids: tuple[Literal["V1"]] = ("V1",)


def citation_with_region(citation: dict, manifest: VisualEvidenceManifest | None) -> dict:
    # Never use region metadata stored independently of the manifest.
    public = {key: value for key, value in citation.items() if key != "visual_region"}
    if public.get("kind") != "figure" or manifest is None or len(manifest.sources) != 1:
        return public
    source = manifest.sources[0]
    if (public.get("document_id"), public.get("page_number")) != (str(source.document_id), source.page_number):
        return public
    return {**public, "visual_region": {"visual_id": source.visual_id,
                                        "box": source.region, "coordinates": source.coordinates}}


def restore_citation_regions(message):
    if not any(citation.get("kind") == "figure" for citation in message.citations or []):
        return message
    manifest = None
    raw = message.evidence_manifest
    if message.role == MessageRole.assistant and isinstance(raw, dict) and raw.get("version") == 2:
        try:
            manifest = VisualEvidenceManifest.model_validate_json(json.dumps(raw))
        except (TypeError, ValueError):
            pass  # Preserve page-only navigation for malformed historical provenance.
    return {
        **{field: getattr(message, field) for field in MessageResponse.model_fields if field != "citations"},
        "citations": [citation_with_region(item, manifest) for item in message.citations],
    }


@dataclass(frozen=True)
class _Candidate:
    document_id: UUID
    name: str
    path: str = field(repr=False)
    page: int
    region: FigureRegion = field(repr=False)
    pdf_digest: str
    image: bytes | None = field(repr=False)


def _ready_document(db, collection_id, document_id):
    document = document_repository.lock_by_id(db, document_id, collection_id)
    if document is None or document.delete_requested_at is not None or document.status != DocumentStatus.ready:
        return None
    return document


def _read_candidate(db, user_id, collection_id, document_id, page, question, *, explicit):
    handle = None
    try:
        with collection_artifact_lock(collection_id):
            collection_service.lock_owned_active_collection(db, user_id, collection_id)
            document = _ready_document(db, collection_id, document_id)
            if document is None:
                return None
            name, path = document.filename, document.file_path
            handle, length = storage_service.open_document_pdf(user_id, collection_id, path)
        db.rollback()
        if not 0 < length <= settings.max_upload_size_bytes:
            return None
        data = handle.read(length + 1)
        if len(data) != length:
            return None
        result = inspect_figures(data, page, question, explicit=explicit)
        if result is None:
            return None
        region, image = result
        return _Candidate(document_id, name, path, page, region, sha256(data).hexdigest(), image)
    except (OSError, ValueError, RuntimeError):
        return None
    finally:
        try:
            if handle is not None:
                handle.close()
        finally:
            db.rollback()


def _discover(db, user_id, collection_id, question, visual):
    if visual.page is not None:
        return _read_candidate(db, user_id, collection_id, visual.page.document_id,
                               visual.page.page_number, question, explicit=True)

    retrieved = retrieval_service.retrieve(collection_id, question, db, top_k=settings.TOP_K)
    citations = retrieval_service.build_citations(retrieved)
    db.rollback()
    requested = figure_labels(question)
    label = next(iter(requested)) if len(requested) == 1 else None
    pages = {}
    for citation in citations:
        key = UUID(citation["document_id"]), citation["page_number"]
        # A later chunk on the same page can carry its caption reference.
        if key not in pages or not pages[key]:
            pages[key] = bool(label and mentions_figure_caption(citation.get("chunk_text", ""), label))
    candidates = []
    for document_id, page in sorted(pages, key=pages.get, reverse=True)[:_MAX_CANDIDATE_PAGES]:
        candidate = _read_candidate(db, user_id, collection_id, document_id, page, question, explicit=False)
        if candidate:
            candidates.append(candidate)
    candidates.sort(key=lambda item: -item.region.score)
    if not candidates or (len(candidates) > 1 and candidates[0].region.score == candidates[1].region.score):
        return None
    return candidates[0]


def _answer_candidate(db, user_id, collection_id, question, candidate):
    if candidate is None:
        return _PICK_PAGE, None, None
    if not candidate.image:
        return _RENDER_FAILED, None, None

    # A fresh eligibility check immediately precedes handoff. Release locks
    # before inference. Bytes already sent cannot be recalled after deletion.
    try:
        collection_service.lock_owned_active_collection(db, user_id, collection_id)
        document = _ready_document(db, collection_id, candidate.document_id)
        if document is None or document.file_path != candidate.path:
            return _UNAVAILABLE, None, None
    finally:
        db.rollback()
    try:
        message = get_llm(settings.VISION_MODEL).describe_figure_once(
            question, candidate.region.caption, candidate.image,
        )
        result = parse_structured_content(message.content or "", _VisionAnswer)
    except (GroqError, TimeoutError, ValueError) as error:
        event("vision_generation_failed", category=classify_provider_error(error))
        return _PROVIDER_FAILED, None, "error"
    if result is None:
        return _PROVIDER_FAILED, None, "error"
    if not result.supported:
        return _ABSTAIN, None, None
    return result.answer, result, None


def send_visual_message(db, user_id, collection_id, question, session_id, visual: VisualQuestion):
    collection_service.get_owned_collection(db, user_id, collection_id)
    if session_id is not None and get_owned_session(db, user_id, session_id).collection_id != collection_id:
        raise SessionCollectionMismatchError()
    db.rollback()
    if not settings.VISUAL_QA_ENABLED or visual.consent is not True:
        raise VisualQAUnavailable()

    if not _slots.acquire(blocking=False):
        raise VisualQABusy()
    try:
        try:
            candidate = _discover(db, user_id, collection_id, question, visual)
        finally:
            db.rollback()
        answer, result, confidence = _answer_candidate(db, user_id, collection_id, question, candidate)
        if candidate is None and visual.page is not None:
            answer = _PAGE_UNCLEAR
    finally:
        _slots.release()

    # Lock in deletion order through commit so an ineligible visual result
    # cannot be saved or returned from this transaction.
    citations, manifest = [], None
    collection_service.lock_owned_active_collection(db, user_id, collection_id)
    if result is not None:
        document = _ready_document(db, collection_id, candidate.document_id)
        if document is None or document.file_path != candidate.path:
            answer = _UNAVAILABLE
        else:
            region = candidate.region
            source = VisualSource(
                document_id=candidate.document_id, document_sha256=candidate.pdf_digest,
                document_name=candidate.name, page_number=candidate.page, region=region.box,
                image_sha256=sha256(candidate.image).hexdigest(),
                visual_id=VisualSource.identity(candidate.document_id, candidate.pdf_digest,
                                                candidate.page, region.box),
            )
            manifest = VisualEvidenceManifest(sources=(source,), selected_source_ids=tuple(result.used_source_ids))
            citations = [{"kind": "figure", "document_id": str(source.document_id), "score": None,
                          "document_name": source.document_name, "page_number": source.page_number,
                          "excerpt": region.caption}]
    if session_id is None:
        session = ChatSession(user_id=user_id, collection_id=collection_id, title=question[:60])
        db.add(session)
        db.flush()
        session_id = session.id
    else:
        session = db.scalar(select(ChatSession).where(
            ChatSession.id == session_id, ChatSession.user_id == user_id,
            ChatSession.collection_id == collection_id,
        ).with_for_update())
        if session is None:
            raise ChatSessionNotFoundError()

    # PostgreSQL now() is constant within this atomic turn transaction.
    created_at = datetime.now(timezone.utc)
    db.add(Message(session_id=session_id, role=MessageRole.user, content=question, created_at=created_at))
    assistant = Message(session_id=session_id, role=MessageRole.assistant, content=answer,
                        created_at=created_at + timedelta(microseconds=1),
                        citations=citations, evidence_manifest=manifest.model_dump(mode="json") if manifest else None)
    db.add(assistant)
    db.flush()
    assistant_id = assistant.id
    db.commit()
    return ChatResponse(session_id=session_id, assistant_message_id=assistant_id, message=answer,
                        reasoning="", citations=[citation_with_region(item, manifest) for item in citations],
                        confidence=confidence)
