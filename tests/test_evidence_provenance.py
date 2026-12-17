from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session

from app.models import Base, ChatSession, Chunk, Collection, Document, Message, User
from app.models.chat import MessageRole
from app.models.document import DocumentStatus
from app.repositories.chat_repository import create_message
from app.services.evidence_provenance import (
    EvidenceAccessDenied, EvidenceUnavailable, build_manifest, resolve_evidence,
)


@pytest.fixture
def saved():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[item.__table__ for item in (
        User, Collection, Document, ChatSession, Message, Chunk,
    )])
    with Session(engine) as db:
        user = User(email="synthetic@example.test", hashed_password="unused")
        db.add(user)
        db.flush()
        collection = Collection(user_id=user.id, name="Synthetic")
        db.add(collection)
        db.flush()
        document = Document(collection_id=collection.id, filename="fixture.pdf",
                            file_path="synthetic", status=DocumentStatus.ready)
        session = ChatSession(user_id=user.id, collection_id=collection.id)
        db.add_all([document, session])
        db.flush()
        chunk_id = f"{document.id}_p2_c0"
        content = "  Ω\t synthetic evidence.\n "
        chunk = Chunk(chroma_id=chunk_id, document_id=document.id, page_number=2, chunk_index=0, content=content)
        db.add(chunk)
        manifest = build_manifest(
            {"S1": {"document_id": str(document.id), "document_name": document.filename,
                    "page_number": 2, "chunk_index": 0, "chunk_text": content}}, ["S1"],
        )
        message = create_message(db, session.id, MessageRole.assistant, "Synthetic reply",
                                 citations=[], evidence_manifest=manifest)
        yield db, user, collection, document, session, message, chunk
    engine.dispose()


@pytest.mark.parametrize("change", [
    "legacy", "bad_version", "malformed", "duplicate", "bad_label", "missing_chunk", "changed_text",
    "pending", "deleted", "archived", "other_collection", "physical_delete",
])
def test_exact_evidence_and_fail_closed_after_change(saved, change):
    db, user, collection, document, session, message, chunk = saved
    assert resolve_evidence(db, user.id, session.id, message.id).passages[0][1] == chunk.content
    if change == "legacy":
        message.evidence_manifest = None
    elif change == "bad_version":
        message.evidence_manifest = dict(message.evidence_manifest, version=2)
    elif change == "malformed":
        message.evidence_manifest = {"version": 1, "sources": "bad"}
    elif change in {"duplicate", "bad_label"}:
        [first] = message.evidence_manifest["sources"]
        sources = [first, dict(first, source_id="S2")] if change == "duplicate" else [dict(first, source_id="S9")]
        message.evidence_manifest = dict(message.evidence_manifest, sources=sources)
    elif change == "missing_chunk":
        db.delete(chunk)
    elif change == "changed_text":
        chunk.content = chunk.content.rstrip()
    elif change == "pending":
        document.status = DocumentStatus.processing
    elif change == "deleted":
        document.delete_requested_at = datetime.now(timezone.utc)
    elif change == "archived":
        collection.delete_requested_at = datetime.now(timezone.utc)
        collection.cleanup_completed_at = collection.delete_requested_at
    elif change == "other_collection":
        other = Collection(user_id=user.id, name="Other")
        db.add(other)
        db.flush()
        document.collection_id = other.id
    else:
        db.delete(document)
    db.commit()
    with pytest.raises(EvidenceUnavailable):
        resolve_evidence(db, user.id, session.id, message.id)


def test_assistant_message_and_session_binding(saved):
    db, user, _, _, session, message, _ = saved
    with pytest.raises(EvidenceAccessDenied):
        resolve_evidence(db, user.id, uuid4(), message.id)
    message.role = MessageRole.user
    db.commit()
    with pytest.raises(EvidenceAccessDenied):
        resolve_evidence(db, user.id, session.id, message.id)


def test_manifest_write_failure_does_not_commit_assistant_message(saved):
    db, _, _, _, session, _, _ = saved
    session_id = session.id
    with pytest.raises(StatementError):
        create_message(db, session_id, MessageRole.assistant, "must roll back",
                       citations=[], evidence_manifest={"invalid": object()})
    db.rollback()
    assert db.scalar(select(Message.id).where(Message.session_id == session_id,
                                              Message.content == "must roll back")) is None
