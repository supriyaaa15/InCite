"""Exercise Phase 1A against migrated PostgreSQL 16 and embedded Chroma."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import time
from threading import Barrier, Event
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest


run_id = os.environ.get("INCITE_PHASE1A_RUN")
if not run_id:
    pytest.skip("Run scripts/run_phase1a_integration.py to provision PostgreSQL 16.", allow_module_level=True)

import chromadb
from chromadb.api.models.Collection import Collection as ChromaCollection
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import fitz
import httpx
from groq import APIStatusError
from jose import jwt
from requests.adapters import HTTPAdapter
from sqlalchemy import event, select, text
from sqlalchemy.engine import make_url


repo = Path(__file__).resolve().parents[2]
scratch = Path.cwd()
database_url = os.environ.get("DATABASE_URL", "")
database = make_url(database_url)
system_id = os.environ.get("INCITE_PHASE1A_SYSTEM_ID", "")
if not (
    re.fullmatch(r"[0-9a-f]{32}", run_id) and system_id.isdecimal()
    and database.drivername == "postgresql+psycopg2" and database.host == "127.0.0.1"
    and database.port is not None and 1024 < database.port < 65536 and database.port != 5432
    and database.database == f"incite_phase1a_{run_id}" and database.username == "incite_test"
    and re.fullmatch(r"[0-9a-f]{48}", database.password or "")
    and dict(database.query) == {"sslmode": "disable", "connect_timeout": "5"}
    and scratch.name.startswith("incite-phase1a-") and not (scratch / ".env").exists()
    and os.environ.get("CHROMA_PERSIST_PATH") == str(scratch / "chroma")
    and not (scratch / "chroma").exists()
    and os.environ.get("UPLOAD_DIR") == str(scratch / "uploads")
    and os.environ.get("GROQ_API_KEY") == "synthetic-phase1a-key"
):
    raise RuntimeError("Integration tests require the disposable settings from the Phase 1A runner.")

from app.core import bm25_store
from app.core.chroma_client import get_collection_store, get_existing_collection_store
from app.core.collection_artifacts import collection_artifact_lock
from app.api import document_routes
from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import ChatSession, Chunk, Collection, Document, Message, User
from app.models.chat import MessageRole
from app.models.document import DocumentStatus
from app.models.query_log import QueryLog
from app.repositories import document_repository, user_repository
from app.services import chat_service, comparison_service, deletion_cleanup, deletion_service, ingestion_service, retrieval_service


QUESTIONS = ("What do the notes explain?", "Compare alpha.pdf and beta.pdf", "Which PDF should I read?")
RECENT_USER = "I am studying for a synthetic quiz."
OLD_ASSISTANT = "Archived assistant reply about an unavailable source."


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    if settings.DATABASE_URL != database_url or engine.url != database:
        pytest.fail("The application resolved an unexpected database URL.")
    if Path(settings.CHROMA_PERSIST_PATH) != scratch / "chroma" or Path(settings.UPLOAD_DIR) != scratch / "uploads":
        pytest.fail("The application resolved unexpected storage paths.")
    with engine.connect() as connection:
        identity = connection.execute(text(
            "SELECT current_database(), current_user, current_setting('server_version_num')::int, "
            "system_identifier::text, version() FROM pg_control_system()"
        )).one()
        if not (
            identity[0] == database.database and identity[1] == database.username
            and 160000 <= identity[2] < 170000 and identity[3] == system_id
        ):
            pytest.fail("The host connection did not reach the verified PostgreSQL 16 container.")
        if connection.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")) != 0:
            pytest.fail("Expected an empty database before applying migrations.")

    config = Config(str(repo / "alembic.ini"))
    config.set_main_option("script_location", str(repo / "alembic").replace("%", "%%"))
    try:
        command.upgrade(config, "b2c3d4e5f6a7")
        user_id, collection_id, doc_id = uuid4(), uuid4(), uuid4()
        with engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO users (id, email, hashed_password) VALUES (:id, 'migration@example.com', :password)"
            ), {"id": user_id, "password": hash_password("Legacy-test-password")})
            connection.execute(text(
                "INSERT INTO collections (id, user_id, name) VALUES (:id, :user_id, 'Existing')"
            ), {"id": collection_id, "user_id": user_id})
            connection.execute(text(
                "INSERT INTO documents (id, collection_id, filename, file_path, status) "
                "VALUES (:id, :collection_id, 'existing.pdf', 'synthetic.pdf', 'ready')"
            ), {"id": doc_id, "collection_id": collection_id})
        command.upgrade(config, "head")
        legacy_session, legacy_message = uuid4(), uuid4()
        command.downgrade(config, "e5f6a7b8c9d0")
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO chat_sessions (id, user_id, collection_id) VALUES (:s, :u, :c)"),
                               {"s": legacy_session, "u": user_id, "c": collection_id})
            connection.execute(text("INSERT INTO messages (id, session_id, role, content) VALUES (:m, :s, 'assistant', 'Legacy')"),
                               {"m": legacy_message, "s": legacy_session})
        command.upgrade(config, "head")
        with SessionLocal() as db:
            legacy = db.get(Message, legacy_message)
            assert legacy.evidence_manifest is None and legacy.content == "Legacy"
            legacy.evidence_manifest = {"version": 1}
            db.commit()
        command.downgrade(config, "e5f6a7b8c9d0")
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT content FROM messages WHERE id=:m"), {"m": legacy_message}) == "Legacy"
            assert not connection.scalar(text(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name='messages' AND column_name='evidence_manifest'"
            ))
        command.upgrade(config, "head")
        with SessionLocal() as db:
            assert db.get(Message, legacy_message).evidence_manifest is None
            assert document_repository.get_ready_document_names(db, collection_id, {doc_id}) == {doc_id: "existing.pdf"}
            collection = db.get(Collection, collection_id)
            assert collection.delete_requested_at is None and collection.cleanup_completed_at is None
            user = db.get(User, user_id)
            assert user.full_name is None and user.auth_version == 0
            assert collection.user_id == user_id
        print(f"\nVerified {identity[4]}")
        print(f"Chroma {chromadb.__version__}: PersistentClient, temporary storage, cosine, 2D embeddings")
        yield
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def offline_adapters(monkeypatch):
    def deny_http(*args, **kwargs):
        pytest.fail("The integration test attempted external HTTP.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_http)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny_http)
    monkeypatch.setattr(HTTPAdapter, "send", deny_http)
    monkeypatch.setattr(retrieval_service, "embed_query", lambda _: [1.0, 0.0])


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    prompts = []
    responses = {
        "AnswerWithReasoning": {"answer": "Synthetic answer.", "reasoning": "Synthetic evidence.", "has_supported_answer": True, "used_source_ids": ["S1"]},
        "_ComparisonResult": {"sections": [], "sources": ["alpha.pdf", "beta.pdf"]},
        "_RecommendationResult": {"summary": "Synthetic recommendation.", "rankings": []},
    }

    class Provider:
        def generate_structured(self, prompt, schema):
            prompts.append((schema.__name__, prompt))
            return schema.model_validate(responses[schema.__name__])

        def generate_text(self, prompt):
            pytest.fail("Unexpected plain-text provider call.")

    for service in (chat_service, comparison_service):
        monkeypatch.setattr(service, "get_llm", lambda model: Provider())
    return prompts


@pytest.fixture
def corpus():
    owner_id, other_user_id, collection_id, foreign_id, second_owned_id, session_id = [uuid4() for _ in range(6)]
    with SessionLocal() as db:
        db.add_all([
            User(id=owner_id, email=f"{owner_id}@example.test", hashed_password="synthetic"),
            User(id=other_user_id, email=f"{other_user_id}@example.test", hashed_password="synthetic"),
        ])
        db.flush()
        db.add_all([
            Collection(id=collection_id, user_id=owner_id, name="Synthetic notes"),
            Collection(id=foreign_id, user_id=other_user_id, name="Other user's notes"),
            Collection(id=second_owned_id, user_id=owner_id, name="Other owned collection"),
        ])
        db.flush()
        db.add(ChatSession(id=session_id, user_id=owner_id, collection_id=collection_id))
        db.flush()
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        db.add_all([
            Message(session_id=session_id, role=MessageRole.user, content=RECENT_USER, created_at=start),
            Message(session_id=session_id, role=MessageRole.assistant, content=OLD_ASSISTANT, created_at=start + timedelta(seconds=1)),
        ])
        store = get_collection_store(str(collection_id))
        assert store.metadata == {"hnsw:space": "cosine"}

        def seed(key, status, *, collection=collection_id, embedding=(1.0, 0.0), legacy=False, page=1):
            doc_id = uuid4()
            if status is not None:
                db.add(Document(
                    id=doc_id, collection_id=collection, filename=f"{key}.pdf",
                    file_path="synthetic-fixture.pdf", status=status,
                ))
                db.flush()
            metadata = {"document_id": str(doc_id), "page_number": page, "chunk_index": 0}
            if not legacy:
                metadata["document_name"] = "untrusted.pdf" if key in {"alpha", "beta"} else "alpha.pdf"
            chunk_id = f"{doc_id}_p1_c0"
            keyword = " glacier" if key in {"beta", "failed", "mismatch"} else ""
            store.upsert(
                ids=[chunk_id], embeddings=[list(embedding)],
                documents=[f"Synthetic {key} evidence.{keyword}"], metadatas=[metadata],
            )
            return doc_id, chunk_id

        ready, processing, failed = DocumentStatus.ready, DocumentStatus.processing, DocumentStatus.failed
        chunks = {}
        for key, status, options in (
            ("alpha", ready, {"legacy": True, "embedding": (1.0, 0.2)}),
            ("beta", ready, {"embedding": (1.0, 0.3)}),
            ("processing", processing, {"legacy": True}),
            ("failed", failed, {}),
            ("foreign", ready, {"collection": foreign_id}),
            ("deleted", ready, {}),
            ("orphan", None, {}),
        ):
            chunks[key] = seed(key, status, **options)
        db.delete(db.get(Document, chunks["deleted"][0]))
        db.commit()
        yield SimpleNamespace(
            db=db, store=store, seed=seed, chunks=chunks, collection_id=collection_id,
            second_owned_id=second_owned_id, foreign_id=foreign_id, session_id=session_id,
            owner_id=owner_id, other_user_id=other_user_id,
        )


def names(results):
    return {doc.metadata["document_name"] for doc, _ in results}


def auth(user_id):
    return {"Authorization": f"Bearer {create_access_token(str(user_id))}"}


def add_preview_pdf(corpus, content, *, collection_id=None, ready=True):
    collection_id = collection_id or corpus.collection_id
    document_id = uuid4()
    owner_id = corpus.db.get(Collection, collection_id).user_id
    directory = Path(settings.UPLOAD_DIR) / str(owner_id) / str(collection_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{document_id}.pdf"
    with fitz.open() as pdf:
        pdf.new_page()
        pdf.new_page().insert_text((72, 72), content)
        pdf.save(path)
    corpus.db.add(Document(id=document_id, collection_id=collection_id, filename="Shared name.pdf",
                           file_path=str(path), status=DocumentStatus.ready if ready else DocumentStatus.processing,
                           page_count=1))
    corpus.db.commit()
    return document_id, path


def test_pdf_content_requires_owner_and_ready_document(corpus):
    first, first_pdf = add_preview_pdf(corpus, "First synthetic PDF")
    second, second_pdf = add_preview_pdf(corpus, "Distinct PDF with the same display name")
    processing, _ = add_preview_pdf(corpus, "Not ready", ready=False)
    owner = auth(corpus.owner_id)
    with TestClient(app) as client:
        path = f"/documents/{first}/content"
        assert client.get(path).status_code == 403
        assert client.get(path, headers={"Authorization": "Bearer invalid"}).status_code == 401
        foreign = client.get(path, headers=auth(corpus.other_user_id))
        missing = client.get(f"/documents/{uuid4()}/content", headers=owner)
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()
        assert client.get(f"/documents/{processing}/content", headers=owner).status_code == 404
        response = client.get(path, headers={**owner, "Range": "bytes=0-10"})
        assert response.status_code == 200 and response.content == first_pdf.read_bytes()
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["content-disposition"] == "inline; filename=\"document.pdf\"; filename*=UTF-8''Shared%20name.pdf"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "accept-ranges" not in response.headers
        other_preview = client.get(f"/documents/{second}/content", headers=owner)
        assert other_preview.status_code == 200 and other_preview.content == second_pdf.read_bytes() != response.content
        assert client.delete(f"/documents/{first}", headers=owner).status_code == 202
        assert first_pdf.is_file()
        deleted = client.get(path, headers=owner)
        assert deleted.status_code == 404 and deleted.json() == missing.json()
        assert client.delete(f"/collections/{corpus.collection_id}", headers=owner).status_code == 202
        assert second_pdf.is_file()
        pending_parent = client.get(f"/documents/{second}/content", headers=owner)
        assert pending_parent.status_code == 404 and pending_parent.json() == missing.json()


def test_pdf_content_rejects_missing_files_paths_and_links(corpus, tmp_path):
    identifier, owned_pdf = add_preview_pdf(corpus, "Allowed fixture")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(owned_pdf.read_bytes())
    alias = owned_pdf.with_name("alias.pdf")
    os.link(outside, alias)
    owner = auth(corpus.owner_id)
    with TestClient(app) as client:
        for path in (outside, owned_pdf.with_name("missing.pdf"), owned_pdf.parent / ".." / owned_pdf.parent.name / owned_pdf.name, alias):
            corpus.db.get(Document, identifier).file_path = str(path)
            corpus.db.commit()
            response = client.get(f"/documents/{identifier}/content", headers=owner)
            assert response.status_code == 404 and response.json() == {"detail": "Document not found"}


def test_pdf_content_rejects_linked_collection_directory(corpus, tmp_path):
    identifier, owned_pdf = add_preview_pdf(corpus, "Allowed fixture", collection_id=corpus.second_owned_id)
    real_directory = tmp_path / "moved-files"
    owned_pdf.parent.rename(real_directory)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(real_directory), str(owned_pdf.parent))
    else:
        owned_pdf.parent.symlink_to(real_directory, target_is_directory=True)
    try:
        with TestClient(app) as client:
            denied = client.get(f"/documents/{identifier}/content", headers=auth(corpus.owner_id))
            assert denied.status_code == 404
    finally:
        if os.name == "nt":
            owned_pdf.parent.rmdir()
        else:
            owned_pdf.parent.unlink()


def test_pdf_content_inflight_read_survives_logical_and_physical_cleanup(corpus, monkeypatch):
    identifier, pdf = add_preview_pdf(corpus, "Already authorized bytes")
    expected = pdf.read_bytes()
    opened, resume = Event(), Event()
    stream = document_routes.OpenPdfResponse.__call__

    async def pause_after_open(self, scope, receive, send):
        opened.set()
        if not await asyncio.to_thread(resume.wait, 12):
            pytest.fail("Timed out waiting to resume the in-flight PDF stream")
        await stream(self, scope, receive, send)

    monkeypatch.setattr(document_routes.OpenPdfResponse, "__call__", pause_after_open)
    headers = auth(corpus.owner_id)
    pdf_route = f"/documents/{identifier}/content"
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        requested = pool.submit(client.get, pdf_route, headers=headers)
        try:
            assert opened.wait(8), "PDF never acquired a file handle"
            assert client.delete(f"/documents/{identifier}", headers=headers).status_code == 202
            assert client.get(pdf_route, headers=headers).status_code == 404
            result, _ = deletion_cleanup._cleanup_target(corpus.collection_id, identifier)
            if os.name == "nt" and pdf.exists():
                # Windows can defer unlinking an open descriptor. Cleanup retries.
                assert result == "retry_scheduled"
            else:
                assert result == "completed" and not pdf.exists()
        finally:
            resume.set()
        response = requested.result(timeout=12)
        assert response.status_code == 200 and response.content == expected
        assert client.get(pdf_route, headers=headers).status_code == 404


def test_pdf_content_rechecks_deletion_after_waiting_for_artifact_lock(corpus, monkeypatch):
    identifier, pdf = add_preview_pdf(corpus, "Must not be delivered after deletion wins")
    waiting = Event()

    @contextmanager
    def observed_lock(collection_id):
        waiting.set()
        with collection_artifact_lock(collection_id):
            yield

    monkeypatch.setattr(document_routes, "collection_artifact_lock", observed_lock)
    headers = auth(corpus.owner_id)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        with collection_artifact_lock(corpus.collection_id):
            requested = pool.submit(client.get, f"/documents/{identifier}/content", headers=headers)
            assert waiting.wait(8), "PDF request did not reach the artifact lock"
            assert client.delete(f"/documents/{identifier}", headers=headers).status_code == 202
            assert pdf.is_file()
        response = requested.result(timeout=8)
        assert response.status_code == 404 and response.json() == {"detail": "Document not found"}


@pytest.mark.parametrize("resource,field,limit", [("collections", "name", 200), ("sessions", "title", 120)])
def test_rename_validation_and_ownership(corpus, resource, field, limit):
    identifier = corpus.collection_id if resource == "collections" else corpus.session_id
    path = f"/{resource}/{identifier}"
    owner = auth(corpus.owner_id)
    with TestClient(app) as client:
        assert client.patch(path, json={field: "Synthetic"}).status_code == 403
        assert client.patch(path, headers={"Authorization": "Bearer invalid"},
                            json={field: "Synthetic"}).status_code == 401
        foreign = client.patch(path, headers=auth(corpus.other_user_id), json={field: "Synthetic"})
        missing = client.patch(f"/{resource}/{uuid4()}", headers=owner, json={field: "Synthetic"})
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()
        for invalid in ("", " \t ", "x" * (limit + 1), "x\0y", None):
            assert client.patch(path, headers=owner, json={field: invalid}).status_code == 422
        assert client.patch(path, headers=owner, json={field: "Synthetic", "id": str(uuid4())}).status_code == 422
        exact_limit = "é" * limit
        renamed = client.patch(path, headers=owner, json={field: f"  {exact_limit} \t"})
        assert renamed.status_code == 200
        assert renamed.json()[field] == exact_limit
        assert renamed.json()["id"] == str(identifier)


def test_collection_rename_changes_only_display_name(corpus):
    identifier = corpus.collection_id
    owner = auth(corpus.owner_id)
    path = f"/collections/{identifier}"
    vector_fields = ["documents", "metadatas", "embeddings"]
    before_vectors = corpus.store.get(include=vector_fields)
    with TestClient(app) as client:
        before = client.get(path, headers=owner).json()
        documents = client.get(f"{path}/documents", headers=owner).json()
        sessions = client.get("/sessions", headers=owner).json()
        file_paths = {doc["id"]: corpus.db.get(Document, UUID(doc["id"])).file_path for doc in documents}
        renamed = client.patch(path, headers=owner, json={"name": "  Other owned collection  "})
        assert renamed.status_code == 200
        assert renamed.json() == {**before, "name": "Other owned collection"}
        assert client.get(path, headers=owner).json() == renamed.json()
        assert client.get(f"{path}/documents", headers=owner).json() == documents
        assert client.get("/sessions", headers=owner).json() == sessions
        collections = client.get("/collections", headers=owner).json()
        assert sum(item["name"] == "Other owned collection" for item in collections) == 2
    with SessionLocal() as db:
        assert {id_: db.get(Document, UUID(id_)).file_path for id_ in file_paths} == file_paths
    store = get_existing_collection_store(str(identifier))
    assert store.name == corpus.store.name
    after_vectors = store.get(include=vector_fields)
    for field in ("ids", "documents", "metadatas"):
        assert after_vectors[field] == before_vectors[field]
    assert after_vectors["embeddings"].tolist() == before_vectors["embeddings"].tolist()


def test_chat_rename_preserves_history_and_manual_title(corpus):
    owner = auth(corpus.owner_id)
    chat_path = f"/collections/{corpus.collection_id}/chat"
    with TestClient(app) as client:
        created = client.post(chat_path, headers=owner, json={"message": "Hello"})
        assert created.status_code == 200
        identifier = created.json()["session_id"]
        path = f"/sessions/{identifier}"
        session = next(item for item in client.get("/sessions", headers=owner).json() if item["id"] == identifier)
        assert session["title"] == "Hello"
        history = client.get(f"{path}/messages", headers=owner).json()
        renamed = client.patch(path, headers=owner, json={"title": "  Study notes  "})
        assert renamed.status_code == 200
        assert renamed.json() == {**session, "title": "Study notes"}
        assert client.get(f"{path}/messages", headers=owner).json() == history
        continued = client.post(chat_path, headers=owner, json={"message": QUESTIONS[0], "session_id": identifier})
        assert continued.status_code == 200
        assert continued.json()["session_id"] == identifier
        saved_history = client.get(f"{path}/messages", headers=owner).json()
        assert len(saved_history) == len(history) + 2
        assert continued.json()["citations"] and saved_history[-1]["citations"] == continued.json()["citations"]
        assert client.delete(f"/collections/{corpus.collection_id}", headers=owner).status_code == 202
        sessions = client.get("/sessions", headers=owner).json()
        assert next(item for item in sessions if item["id"] == identifier) == renamed.json()
        assert client.patch(path, headers=owner, json={"title": "Archived study notes"}).status_code == 200
        assert client.get(f"{path}/messages", headers=owner).status_code == 200


@pytest.mark.parametrize("resource", ["collections", "sessions"])
def test_rename_waits_for_delete_and_returns_not_found(corpus, resource):
    collection = resource == "collections"
    model = Collection if collection else ChatSession
    identifier = corpus.collection_id if collection else corpus.session_id
    owner = auth(corpus.owner_id)
    with TestClient(app) as client, SessionLocal() as deleting, ThreadPoolExecutor(max_workers=1) as pool:
        row = deleting.scalar(select(model).where(model.id == identifier).with_for_update())
        blocker = deleting.scalar(text("SELECT pg_backend_pid()"))
        renamed = pool.submit(client.patch, f"/{resource}/{identifier}", headers=owner,
                              json={"name" if collection else "title": "Too late"})
        try:
            deadline = time.monotonic() + 5
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                while not connection.scalar(text(
                    "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE :blocker = ANY(pg_blocking_pids(pid)))"
                ), {"blocker": blocker}):
                    assert not renamed.done() and time.monotonic() < deadline, "Rename never waited for the delete lock"
                    time.sleep(0.01)
            if collection:
                deletion_service.request_deletion(deleting, corpus.owner_id, collection_id=identifier)
            else:
                deleting.delete(row)
                deleting.commit()
        finally:
            deleting.rollback()
        assert renamed.result(timeout=5).status_code == 404
        assert client.patch(f"/{resource}/{identifier}", headers=owner,
                            json={"name" if collection else "title": "Still too late"}).status_code == 404
        if collection:
            deleting.refresh(row)
            assert row.name == "Synthetic notes" and row.delete_requested_at is not None


def signup_account(client):
    email = f"account-{uuid4().hex}@example.com"
    password = "Synthetic-current-password"
    response = client.post("/auth/register", json={
        "email": email, "full_name": "  Aïcha O’Neil · 李  ", "password": password,
    })
    assert response.status_code == 201
    assert set(response.json()) == {"id", "email", "full_name", "created_at"}
    assert response.json()["full_name"] == "Aïcha O’Neil · 李"
    return email, password, UUID(response.json()["id"])


def login_headers(client, email, password):
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def password_fields(current, new):
    return {"current_password": current, "new_password": new, "confirm_password": new}


def test_auth_profile_updates_only_the_authenticated_account():
    with TestClient(app) as client:
        email, password, user_id = signup_account(client)
        other_email, other_password, _ = signup_account(client)
        headers = login_headers(client, email, password)
        other_headers = login_headers(client, other_email, other_password)
        assert client.patch("/auth/me", json={"full_name": "Someone"}).status_code in (401, 403)
        assert client.post("/auth/me/password", json=password_fields(password, "New-password")).status_code in (401, 403)
        assert client.patch("/auth/me", headers=headers, json={"full_name": " "}).status_code == 422
        assert client.patch("/auth/me", headers=headers, json={
            "full_name": "New profile", "email": other_email,
        }).status_code == 422
        changed = client.patch("/auth/me", headers=headers, json={"full_name": "  李・D’Arcy  "})
        assert changed.status_code == 200
        assert changed.json()["id"] == str(user_id)
        assert changed.json()["full_name"] == "李・D’Arcy"
        assert client.get("/auth/me", headers=headers).json() == changed.json()
        assert client.get("/auth/me", headers=other_headers).json()["full_name"] == "Aïcha O’Neil · 李"


def test_migrated_account_and_legacy_tokens_then_revocation():
    with TestClient(app) as client:
        email, password = "migration@example.com", "Legacy-test-password"
        headers = login_headers(client, email, password)
        identity = client.get("/auth/me", headers=headers).json()
        assert identity["full_name"] is None
        legacy = jwt.encode(
            {"sub": identity["id"], "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
            settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM,
        )
        legacy_headers = {"Authorization": f"Bearer {legacy}"}
        assert client.get("/auth/me", headers=legacy_headers).status_code == 200
        assert len(client.get("/collections", headers=legacy_headers).json()) == 1
        changed = client.post("/auth/me/password", headers=headers, json=password_fields(password, "New-legacy-password"))
        assert changed.status_code == 204 and not changed.content
        for token in (headers, legacy_headers):
            for path in ("/auth/me", "/collections", "/sessions"):
                assert client.get(path, headers=token).status_code == 401
        assert client.post("/auth/login", json={"email": email, "password": password}).status_code == 401
        fresh = login_headers(client, email, "New-legacy-password")
        assert len(client.get("/collections", headers=fresh).json()) == 1
        assert client.patch("/auth/me", headers=fresh, json={"full_name": "Legacy Account"}).status_code == 200
        with SessionLocal() as db:
            assert db.get(User, UUID(identity["id"])).auth_version == 1


def test_auth_rejects_password_errors_without_echoing_credentials():
    with TestClient(app) as client:
        email, password, _ = signup_account(client)
        headers = login_headers(client, email, password)
        wrong = "Synthetic-wrong-current-password"
        assert client.post("/auth/me/password", headers=headers, json=password_fields(
            wrong, "New-password",
        )).json() == {"detail": "Current password is incorrect."}
        assert client.get("/auth/me", headers=headers).status_code == 200
        assert client.post("/auth/me/password", headers=headers, json=password_fields(
            password, password,
        )).status_code == 400
        for body in (
            {**password_fields(password, "New-password"), "confirm_password": wrong},
            password_fields(password, "é" * 37),
        ):
            response = client.post("/auth/me/password", headers=headers, json=body)
            assert response.status_code == 422
            assert all("input" not in item for item in response.json()["detail"])
            assert all(value not in response.text for value in body.values())
        response = client.post("/auth/register", json={"password": wrong})
        assert response.status_code == 422 and wrong not in response.text
        assert client.get("/auth/me", headers=headers).status_code == 200


def test_concurrent_password_changes_commit_only_once(monkeypatch):
    with TestClient(app) as client:
        email, password, user_id = signup_account(client)
        headers = login_headers(client, email, password)
        ready = Barrier(2, timeout=20)
        original = user_repository.replace_password

        def wait_for_both_verified(db, user, new_hash):
            assert user.auth_version == 0
            ready.wait()
            return original(db, user, new_hash)

        monkeypatch.setattr(user_repository, "replace_password", wait_for_both_verified)
        passwords = ["First-replacement-password", "Second-replacement-password"]
        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(
                lambda new: client.post("/auth/me/password", headers=headers, json=password_fields(password, new)),
                passwords,
            ))
        assert sorted(response.status_code for response in responses) == [204, 401]
        for new, response in zip(passwords, responses):
            login = client.post("/auth/login", json={"email": email, "password": new})
            assert login.status_code == (200 if response.status_code == 204 else 401)
        assert client.get("/auth/me", headers=headers).status_code == 401
        with SessionLocal() as db:
            assert db.get(User, user_id).auth_version == 1


def _cleanup_fixture(corpus, key="alpha"):
    document_id, chunk_id = corpus.chunks[key]
    pdf = scratch / "uploads" / str(corpus.owner_id) / str(corpus.collection_id) / f"{document_id}.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"synthetic PDF artifact")
    corpus.db.get(Document, document_id).file_path = str(pdf)
    corpus.db.add(Chunk(document_id=document_id, page_number=1, chunk_index=0,
                        content="Synthetic chunk", chroma_id=chunk_id))
    corpus.db.commit()
    return document_id, chunk_id, pdf


def _assert_cleaned(corpus, document_id, chunk_id, pdf):
    with SessionLocal() as db:
        assert db.get(Document, document_id) is None
        assert db.scalar(select(Chunk.id).where(Chunk.document_id == document_id)) is None
    assert not corpus.store.get(ids=[chunk_id])["ids"]
    assert not pdf.exists()


def test_busy_collection_does_not_starve_later_document(corpus, monkeypatch):
    blocked = []
    for index in range(16):
        key = f"busy-{index}"
        corpus.chunks[key] = corpus.seed(key, DocumentStatus.ready)
        target = _cleanup_fixture(corpus, key)
        deletion_service.request_deletion(corpus.db, corpus.owner_id, document_id=target[0])
        blocked.append(target)

    later_id = uuid4()
    later_chunk = f"{later_id}_p1_c0"
    later_pdf = scratch / "uploads" / str(corpus.owner_id) / str(corpus.second_owned_id) / f"{later_id}.pdf"
    later_pdf.parent.mkdir(parents=True)
    later_pdf.write_bytes(b"synthetic PDF")
    later_store = get_collection_store(str(corpus.second_owned_id))
    later_store.upsert(ids=[later_chunk], embeddings=[[1.0, 0.0]],
                       metadatas=[{"document_id": str(later_id)}], documents=["Synthetic later document"])
    corpus.db.add(Document(id=later_id, collection_id=corpus.second_owned_id, filename="later.pdf",
                           file_path=str(later_pdf), status=DocumentStatus.ready))
    corpus.db.flush()
    corpus.db.add(Chunk(document_id=later_id, page_number=1, chunk_index=0,
                        content="Synthetic later document", chroma_id=later_chunk))
    corpus.db.commit()
    deletion_service.request_deletion(corpus.db, corpus.owner_id, document_id=later_id)

    now = datetime.now(timezone.utc)
    monkeypatch.setattr(deletion_cleanup, "_now", lambda: now)
    with collection_artifact_lock(corpus.collection_id):
        deletion_cleanup.run_cleanup_pass()
        with SessionLocal() as db:
            assert db.get(Document, later_id) is not None
        now += timedelta(seconds=deletion_cleanup.POLL_SECONDS)
        deletion_cleanup.run_cleanup_pass()
        with SessionLocal() as db:
            assert db.get(Document, later_id) is None
            assert db.scalar(select(Chunk.id).where(Chunk.document_id == later_id)) is None
            for document_id, chunk_id, pdf in blocked:
                document = db.get(Document, document_id)
                assert document.cleanup_retry_at > now
                assert document.cleanup_attempts == 0 and document.cleanup_error is None
                assert pdf.exists()
                assert corpus.store.get(ids=[chunk_id])["ids"] == [chunk_id]
        assert not later_pdf.exists()
        assert not later_store.get(ids=[later_chunk])["ids"]

    deletion_cleanup.run_cleanup_pass()
    with SessionLocal() as db:
        assert all(db.get(Document, document_id) is not None for document_id, _, _ in blocked)
    now += timedelta(seconds=deletion_cleanup.POLL_SECONDS)
    deletion_cleanup.run_cleanup_pass()
    for target in blocked:
        _assert_cleaned(corpus, *target)


def test_cleanup_is_scoped_and_evicts_bm25(corpus):
    document_id, chunk_id, pdf = _cleanup_fixture(corpus)
    _, neighbor_id, neighbor_pdf = _cleanup_fixture(corpus, "beta")
    neighbor_store = get_collection_store(str(corpus.second_owned_id))
    neighbor_store.upsert(ids=[chunk_id], embeddings=[[1.0, 0.0]], documents=["Another collection"])
    owner_headers = auth(corpus.owner_id)
    with TestClient(app) as client:
        assert client.delete(f"/documents/{document_id}", headers=auth(corpus.other_user_id)).status_code == 404
        deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
        assert pdf.exists()
        assert client.delete(f"/documents/{document_id}", headers=owner_headers).status_code == 202
        assert chunk_id in bm25_store.get_index(corpus.collection_id, corpus.store).chroma_ids
        deletion_cleanup._cleanup_target(corpus.second_owned_id, document_id)
        assert pdf.exists()
        deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
        deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
        assert client.delete(f"/documents/{document_id}", headers=owner_headers).status_code == 404
    _assert_cleaned(corpus, document_id, chunk_id, pdf)
    assert neighbor_pdf.exists() and corpus.store.get(ids=[neighbor_id])["ids"] == [neighbor_id]
    assert neighbor_store.get(ids=[chunk_id])["ids"] == [chunk_id]
    assert chunk_id not in bm25_store.get_index(corpus.collection_id, corpus.store).chroma_ids


def test_collection_cleanup_removes_documents_and_retains_history(corpus):
    artifacts = [_cleanup_fixture(corpus, key) for key in ("alpha", "beta", "processing", "failed")]
    neighbor = get_collection_store(str(corpus.second_owned_id))
    headers = auth(corpus.owner_id)
    url = f"/collections/{corpus.collection_id}"
    with TestClient(app) as client:
        assert client.delete(url, headers=headers).status_code == 202
        deletion_cleanup._cleanup_target(corpus.collection_id, None)
        assert get_existing_collection_store(str(corpus.collection_id)) is not None
        for document_id, chunk_id, pdf in artifacts:
            deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
            _assert_cleaned(corpus, document_id, chunk_id, pdf)
        # The orphan vector belongs to this archived Chroma collection.
        assert corpus.store.get(ids=[corpus.chunks["orphan"][1]])["ids"]
        deletion_cleanup._cleanup_target(corpus.collection_id, None)
        deletion_cleanup._cleanup_target(corpus.collection_id, None)
        assert client.delete(url, headers=headers).status_code == 204
        assert client.get(url, headers=headers).status_code == 404
        history = f"/sessions/{corpus.session_id}/messages"
        assert [row["content"] for row in client.get(history, headers=headers).json()] == [RECENT_USER, OLD_ASSISTANT]
        assert client.get(history, headers=auth(corpus.other_user_id)).status_code == 404
    with SessionLocal() as db:
        assert db.get(Collection, corpus.collection_id).cleanup_completed_at is not None
        assert retrieval_service.retrieve(corpus.collection_id, "notes", db) == []
    assert get_existing_collection_store(str(corpus.collection_id)) is None
    assert get_existing_collection_store(str(corpus.second_owned_id)).name == neighbor.name
    assert not artifacts[0][2].parent.exists()


@pytest.mark.parametrize("step,when", [
    ("chroma", "before"), ("chroma", "after"),
    ("filesystem", "before"), ("filesystem", "after"), ("postgres", "before"),
])
def test_cleanup_retries_partial_work(corpus, monkeypatch, step, when):
    document_id, chunk_id, pdf = _cleanup_fixture(corpus)
    deletion_service.request_deletion(corpus.db, corpus.owner_id, document_id=document_id)
    calls = []

    def inject(original):
        def fail(*args, **kwargs):
            calls.append(step)
            if when == "after":
                original(*args, **kwargs)
            raise OSError("synthetic interruption")
        return fail

    def fail_sql(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("DELETE FROM documents WHERE"):
            calls.append(step)
            return "SELECT 1 / 0", {}
        return statement, parameters

    with monkeypatch.context() as overrides:
        if step == "chroma":
            overrides.setattr(deletion_cleanup, "_delete_document_vectors", inject(deletion_cleanup._delete_document_vectors))
        elif step == "filesystem":
            storage = deletion_cleanup.storage_service
            overrides.setattr(storage, "delete_document_pdf", inject(storage.delete_document_pdf))
        else:
            event.listen(engine, "before_cursor_execute", fail_sql, retval=True)
        try:
            deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
            deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
        finally:
            if step == "postgres":
                event.remove(engine, "before_cursor_execute", fail_sql)
    assert calls == [step]  # The immediate retry was deferred.
    assert pdf.exists() == (step == "chroma" or (step, when) == ("filesystem", "before"))
    assert bool(corpus.store.get(ids=[chunk_id])["ids"]) == ((step, when) == ("chroma", "before"))
    with SessionLocal.begin() as db:
        pending = db.get(Document, document_id)
        assert pending.delete_requested_at is not None and pending.cleanup_attempts == 1
        assert pending.cleanup_error.startswith(f"{step}:")
        assert pending.cleanup_retry_at > datetime.now(timezone.utc)
        pending.cleanup_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
    _assert_cleaned(corpus, document_id, chunk_id, pdf)


def test_cleanup_accepts_already_missing_artifacts(corpus):
    document_id, chunk_id, pdf = _cleanup_fixture(corpus)
    pdf.unlink()
    corpus.store.delete(ids=[chunk_id])
    deletion_service.request_deletion(corpus.db, corpus.owner_id, document_id=document_id)
    deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
    _assert_cleaned(corpus, document_id, chunk_id, pdf)


def test_cleanup_preserves_an_outside_path(corpus):
    document_id, _, pdf = _cleanup_fixture(corpus)
    outside = scratch / f"outside-{document_id}.pdf"
    outside.write_bytes(b"outside configured upload directory")
    corpus.db.get(Document, document_id).file_path = str(outside)
    corpus.db.commit()
    deletion_service.request_deletion(corpus.db, corpus.owner_id, document_id=document_id)
    deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
    assert outside.read_bytes() == b"outside configured upload directory" and pdf.exists()
    with SessionLocal() as db:
        assert db.get(Document, document_id).cleanup_error == "filesystem: UnsafeUploadPath"


def test_collection_cleanup_preserves_unregistered_files(corpus):
    collection_id = corpus.second_owned_id
    leftover = scratch / "uploads" / str(corpus.owner_id) / str(collection_id) / "unregistered.pdf"
    leftover.parent.mkdir(parents=True, exist_ok=True)
    leftover.write_bytes(b"synthetic unregistered upload")
    deletion_service.request_deletion(corpus.db, corpus.owner_id, collection_id=collection_id)
    deletion_cleanup._cleanup_target(collection_id, None)
    assert leftover.read_bytes() == b"synthetic unregistered upload"
    with SessionLocal() as db:
        collection = db.get(Collection, collection_id)
        assert collection.cleanup_completed_at is None
        assert collection.cleanup_error.startswith("filesystem:")
        assert collection.cleanup_retry_at is not None


def test_cleanup_resumes_on_application_start(corpus, monkeypatch):
    document_id, chunk_id, pdf = _cleanup_fixture(corpus)
    with TestClient(app) as client:
        assert client.delete(f"/documents/{document_id}", headers=auth(corpus.owner_id)).status_code == 202
    assert pdf.exists()
    monkeypatch.setattr(settings, "DELETION_CLEANUP_ENABLED", True)
    with TestClient(app):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with SessionLocal() as db:
                if db.get(Document, document_id) is None:
                    break
            time.sleep(0.05)
        else:
            pytest.fail("Startup worker did not discover the persisted request.")
    _assert_cleaned(corpus, document_id, chunk_id, pdf)


def test_document_deletion_is_owned_durable_and_repeatable(corpus):
    document_id, chunk_id = corpus.chunks["alpha"]
    pdf = scratch / "uploads" / f"{document_id}.pdf"
    pdf.parent.mkdir(exist_ok=True)
    pdf.write_bytes(b"synthetic PDF artifact")
    document = corpus.db.get(Document, document_id)
    document.file_path = str(pdf)
    chunk = Chunk(document_id=document_id, page_number=1, chunk_index=0,
                  content="Synthetic chunk", chroma_id=chunk_id)
    corpus.db.add(chunk)
    corpus.db.commit()
    chunk_row_id = chunk.id
    url = f"/documents/{document_id}"
    headers = auth(corpus.owner_id)
    with TestClient(app) as client:
        assert client.delete(url, headers=auth(corpus.other_user_id)).status_code == 404
        corpus.db.refresh(document)
        assert document.delete_requested_at is None
        result = client.delete(url, headers=headers)
        assert result.status_code == 202 and result.json() == {"status": "cleanup_pending"}
        corpus.db.refresh(document)
        original_request = document.delete_requested_at
        assert original_request is not None
        assert client.delete(url, headers=headers).json() == result.json()
        assert client.get(url, headers=headers).status_code == 404
        listed = client.get(f"/collections/{corpus.collection_id}/documents", headers=headers).json()
        assert str(document_id) not in {row["id"] for row in listed}
    corpus.db.refresh(document)
    assert document.delete_requested_at == original_request
    assert document.status == DocumentStatus.ready
    assert pdf.exists() and corpus.store.get(ids=[chunk_id])["ids"] == [chunk_id]
    assert corpus.db.get(Chunk, chunk_row_id) is not None


@pytest.mark.parametrize("mode", ["vector", "hybrid", "hybrid_rerank"])
def test_pending_document_never_supplies_evidence(corpus, monkeypatch, mode):
    document_id, chunk_id = corpus.chunks["alpha"]
    deletion_service.request_deletion(corpus.db, corpus.owner_id, document_id=document_id)
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", mode)
    ranked = []

    def predict(pairs):
        ranked.extend(pairs)
        return [1.0] * len(pairs)

    monkeypatch.setattr(retrieval_service, "_get_reranker", lambda model: SimpleNamespace(predict=predict))
    result = retrieval_service.retrieve(corpus.collection_id, "glacier", corpus.db, top_k=5)
    assert names(result) == {"beta.pdf"}
    assert corpus.store.get(ids=[chunk_id])["ids"] == [chunk_id]
    if mode == "hybrid_rerank":
        assert ranked == [("glacier", "Synthetic beta evidence. glacier")]


def test_deleted_evidence_stays_out_of_followup_until_reuploaded(corpus, monkeypatch, provider):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "hybrid")
    monkeypatch.setattr(settings, "QUERY_EXPANSION_ENABLED", False)
    monkeypatch.setattr(ingestion_service, "get_embedder", lambda: SimpleNamespace(
        encode=lambda texts: SimpleNamespace(tolist=lambda: [[1.0, 0.0] for _ in texts]),
    ))
    with fitz.open() as pdf:
        pdf.new_page().insert_text((72, 72), "The beacon relay requires a 24 volt supply.")
        data = pdf.tobytes()
    collection = corpus.second_owned_id
    route = f"/collections/{collection}"
    headers = auth(corpus.owner_id)
    question = "What is a beacon relay?"

    with TestClient(app) as client:
        def upload():
            response = client.post(f"{route}/documents", headers=headers,
                                   files={"file": ("relay.pdf", data, "application/pdf")})
            assert response.status_code == 201, response.text
            document_id = response.json()["id"]
            assert client.get(f"/documents/{document_id}", headers=headers).json()["status"] == "ready"
            return document_id

        original = upload()
        initial = client.post(f"{route}/chat", headers=headers, json={"message": question})
        assert initial.status_code == 200
        session_id = initial.json()["session_id"]
        assert [card["document_id"] for card in initial.json()["citations"]] == [original]
        assert "24 volt supply" in provider[-1][1]
        assert client.delete(f"/documents/{original}", headers=headers).status_code == 202
        store = get_existing_collection_store(str(collection))
        old_chunk = f"{original}_p1_c0"
        assert store.get(ids=[old_chunk])["ids"] == [old_chunk]
        with SessionLocal() as db:
            assert retrieval_service.retrieve(collection, question, db, top_k=5) == []

        before_followup = len(provider)
        follow_up = client.post(f"{route}/chat", headers=headers,
                                json={"message": "How does it work?", "session_id": session_id})
        assert follow_up.status_code == 200 and follow_up.json()["citations"] == []
        assert len(provider) == before_followup
        assert client.get(f"/sessions/{session_id}/messages", headers=headers).json()[-1]["citations"] == []

        replacement = upload()
        assert replacement != original
        with SessionLocal() as db:
            results = retrieval_service.retrieve(collection, question, db, top_k=5)
            assert {chunk.metadata["document_id"] for chunk, _ in results} == {replacement}
        restored = client.post(f"{route}/chat", headers=headers,
                               json={"message": question, "session_id": session_id})
        assert restored.status_code == 200
        assert [card["document_id"] for card in restored.json()["citations"]] == [replacement]


def test_pending_collection_rejects_new_work_and_preserves_history(corpus, provider):
    url = f"/collections/{corpus.collection_id}"
    headers = auth(corpus.owner_id)
    with TestClient(app) as client:
        assert client.delete(url, headers=auth(corpus.other_user_id)).status_code == 404
        first = client.delete(url, headers=headers)
        assert first.status_code == 202 and first.json() == {"status": "cleanup_pending"}
        with SessionLocal() as fresh:
            collection = fresh.get(Collection, corpus.collection_id)
            requested_at = collection.delete_requested_at
            assert requested_at is not None and collection.cleanup_completed_at is None
        assert client.delete(url, headers=headers).status_code == 202
        assert client.get(url, headers=headers).status_code == 404
        listed = client.get("/collections", headers=headers).json()
        assert {row["id"] for row in listed} == {str(corpus.second_owned_id)}
        assert client.post(f"{url}/chat", headers=headers, json={"message": QUESTIONS[0]}).status_code == 404
        assert client.post(f"{url}/chat", headers=headers, json={"message": "Hi!"}).status_code == 404
        omitted_upload = client.post(f"{url}/documents", headers=headers, files={"file": ("dummy.pdf", b"dummy")})
        assert omitted_upload.status_code == 404
        history = f"/sessions/{corpus.session_id}/messages"
        assert [row["content"] for row in client.get(history, headers=headers).json()] == [RECENT_USER, OLD_ASSISTANT]
        assert client.get(history, headers=auth(corpus.other_user_id)).status_code == 404
    with SessionLocal() as fresh:
        assert fresh.get(Collection, corpus.collection_id).delete_requested_at == requested_at
        assert fresh.get(Document, corpus.chunks["alpha"][0]).delete_requested_at is None
        assert retrieval_service.retrieve(corpus.collection_id, "glacier", fresh) == []
    assert provider == []


def test_failed_deletion_transaction_leaves_document_active(corpus):
    document_id, _ = corpus.chunks["alpha"]

    def fail_update(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE documents SET delete_requested_at"):
            return "SELECT 1 / 0", {}
        return statement, parameters

    event.listen(engine, "before_cursor_execute", fail_update, retval=True)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.delete(f"/documents/{document_id}", headers=auth(corpus.owner_id))
            assert response.status_code == 500
    finally:
        event.remove(engine, "before_cursor_execute", fail_update)
    with SessionLocal() as fresh:
        assert fresh.get(Document, document_id).delete_requested_at is None
        assert document_repository.get_ready_document_names(fresh, corpus.collection_id, {document_id}) == {
            document_id: "alpha.pdf"
        }


@pytest.mark.parametrize("target", ["document", "collection"])
def test_stale_worker_cannot_publish_ready(corpus, target):
    document_id, _ = corpus.chunks["processing"]
    document = corpus.db.get(Document, document_id)
    args = {"document_id": document_id} if target == "document" else {"collection_id": corpus.collection_id}
    with SessionLocal() as separate:
        deletion_service.request_deletion(separate, corpus.owner_id, **args)
    assert document.status == DocumentStatus.processing
    assert not document_repository.finish_processing(corpus.db, document, DocumentStatus.ready, page_count=1)
    with SessionLocal() as fresh:
        assert fresh.get(Document, document_id).status == DocumentStatus.processing


def test_in_flight_chroma_batch_cannot_register_sql_chunks_after_delete(corpus, monkeypatch):
    document_id, chunk_id = corpus.chunks["processing"]
    pdf = scratch / "uploads" / str(corpus.owner_id) / str(corpus.collection_id) / f"{document_id}.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"synthetic PDF artifact")
    corpus.db.get(Document, document_id).file_path = str(pdf)
    corpus.db.commit()
    calls = []
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(deletion_cleanup, "_now", lambda: now)

    def upsert(**kwargs):
        calls.extend(kwargs["ids"])
        with SessionLocal() as separate:
            separate.execute(text("SET LOCAL lock_timeout = '2s'"))
            deletion_service.request_deletion(separate, corpus.owner_id, document_id=document_id)
        deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
        with SessionLocal() as fresh:
            assert fresh.get(Document, document_id) is not None
        assert pdf.exists() and corpus.store.get(ids=kwargs["ids"])["ids"] == kwargs["ids"]
        corpus.store.upsert(**kwargs)  # Complete the in-flight write after DELETE.

    def pages(path, *, check_active):
        yield 1, "An embedding batch written while deletion is requested."

    monkeypatch.setattr(ingestion_service, "get_collection_store", lambda key: SimpleNamespace(upsert=upsert))
    monkeypatch.setattr(ingestion_service, "iter_pages", pages)
    monkeypatch.setattr(ingestion_service, "get_embedder", lambda: SimpleNamespace(
        encode=lambda texts: SimpleNamespace(tolist=lambda: [[1.0, 0.0] for _ in texts]),
    ))
    ingestion_service.ingest_document(str(document_id))
    assert calls and corpus.store.get(ids=calls)["ids"] == calls
    with SessionLocal() as fresh:
        document = fresh.get(Document, document_id)
        assert document.delete_requested_at is not None and document.status == DocumentStatus.processing
        assert fresh.scalar(select(Chunk.id).where(Chunk.document_id == document_id)) is None
        now = document.cleanup_retry_at
    deletion_cleanup._cleanup_target(corpus.collection_id, document_id)
    _assert_cleaned(corpus, document_id, chunk_id, pdf)
    calls_before = calls.copy()
    ingestion_service.ingest_document(str(document_id))
    assert calls == calls_before


def test_upload_rechecks_collection_after_validation(corpus, monkeypatch):
    pdf = scratch / "uploads" / f"{uuid4()}.pdf"

    def save_file(*args):
        pdf.parent.mkdir(exist_ok=True)
        pdf.write_bytes(b"unregistered synthetic upload")
        return str(pdf)

    def validate(path):
        with SessionLocal() as separate:
            separate.execute(text("SET LOCAL lock_timeout = '2s'"))
            deletion_service.request_deletion(separate, corpus.owner_id, collection_id=corpus.collection_id)

    monkeypatch.setattr(document_routes.storage_service, "save_file", save_file)
    monkeypatch.setattr(document_routes, "validate_upload", lambda file: None)
    monkeypatch.setattr(document_routes, "validate_pdf_file", validate)
    with TestClient(app) as client:
        result = client.post(f"/collections/{corpus.collection_id}/documents", headers=auth(corpus.owner_id),
                             files={"file": ("racing.pdf", b"synthetic")})
    assert result.status_code == 404
    assert not pdf.exists()
    with SessionLocal() as fresh:
        assert fresh.scalar(select(Document.id).where(
            Document.collection_id == corpus.collection_id, Document.filename == "racing.pdf"
        )) is None


def test_vector_filters_stale_and_cross_collection_chunks(corpus, monkeypatch):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "vector")
    _, raw = retrieval_service._vector_retrieve(corpus.collection_id, "notes", 8)
    assert set(raw) == {chunk_id for _, chunk_id in corpus.chunks.values()}
    assert "document_name" not in raw[corpus.chunks["alpha"][1]][0].metadata
    assert raw[corpus.chunks["beta"][1]][0].metadata["document_name"] == "untrusted.pdf"
    assert raw[corpus.chunks["foreign"][1]][0].metadata["document_name"] == "alpha.pdf"
    results = retrieval_service.retrieve(corpus.collection_id, "notes", corpus.db, top_k=2)
    assert [(doc.page_content, doc.metadata["document_name"]) for doc, _ in results] == [
        ("Synthetic alpha evidence.", "alpha.pdf"), ("Synthetic beta evidence. glacier", "beta.pdf"),
    ]
    assert (scratch / "chroma" / "chroma.sqlite3").is_file()


@pytest.mark.parametrize("mode", ["hybrid", "hybrid_rerank"])
def test_hybrid_checks_bm25_only_ids_and_hydrated_metadata(corpus, monkeypatch, mode):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", mode)
    _, beta = corpus.chunks["beta"]
    _, failed = corpus.chunks["failed"]
    corpus.store.update(ids=[beta, failed], embeddings=[[-1.0, 0.0], [-1.0, 0.1]])
    _, mismatch = corpus.seed("mismatch", DocumentStatus.ready, embedding=(-1.0, -0.1), page=2)
    for index in range(3):
        corpus.seed(f"filler{index}", None)
    corpus.db.commit()
    _, vector = retrieval_service._vector_retrieve(corpus.collection_id, "glacier", 8)
    bm25 = dict(retrieval_service._bm25_retrieve(corpus.collection_id, "glacier", 8, None))
    assert {beta, failed, mismatch} <= bm25.keys() - vector.keys()
    assert corpus.chunks["alpha"][1] in vector

    hydrated = []
    original_get = ChromaCollection.get

    def track_get(store, *args, **kwargs):
        hydrated.extend(kwargs.get("ids") or [])
        return original_get(store, *args, **kwargs)

    pairs = []

    def predict(candidates):
        pairs.extend(candidates)
        return [1.0] * len(candidates)

    monkeypatch.setattr(ChromaCollection, "get", track_get)
    monkeypatch.setattr(retrieval_service, "_get_reranker", lambda model: SimpleNamespace(predict=predict))
    results = retrieval_service.retrieve(corpus.collection_id, "glacier", corpus.db, top_k=2)
    assert names(results) == {"alpha.pdf", "beta.pdf"}
    assert set(hydrated) == {beta, mismatch}
    hydrated_beta = next(doc for doc, _ in results if doc.metadata["document_name"] == "beta.pdf")
    assert hydrated_beta.metadata["_vector_rank"] is None
    assert hydrated_beta.metadata["_bm25_rank"] is not None
    if mode == "hybrid_rerank":
        assert set(pairs) == {("glacier", "Synthetic alpha evidence."), ("glacier", "Synthetic beta evidence. glacier")}


@pytest.mark.parametrize("message", [QUESTIONS[0], "Hello again!"])
def test_http_authorization_and_session_binding(corpus, monkeypatch, provider, message):
    def unexpected_search(*args, **kwargs):
        pytest.fail("An unauthorized or mismatched chat reached retrieval.")

    monkeypatch.setattr(retrieval_service, "retrieve", unexpected_search)
    data = {"message": message, "session_id": str(corpus.session_id)}
    with TestClient(app) as client:
        denied = client.post(f"/collections/{corpus.collection_id}/chat", json=data, headers=auth(corpus.other_user_id))
        assert denied.status_code == 404
        assert denied.json()["detail"] == "Collection not found"
        response = client.post(f"/collections/{corpus.second_owned_id}/chat", json=data, headers=auth(corpus.owner_id))
        assert response.status_code == 400
        assert response.json()["detail"] == "session_id belongs to a different collection"
        response = client.post(f"/collections/{corpus.foreign_id}/chat", json=data, headers=auth(corpus.other_user_id))
        assert response.status_code == 404
        assert response.json()["detail"] == "Chat session not found"
        assert client.get(f"/sessions/{corpus.session_id}/messages", headers=auth(corpus.other_user_id)).status_code == 404
    assert provider == []


@pytest.mark.parametrize(
    "message, new_session",
    [("hello whatsup", True), ("Hiii! How are you?", False), ("yo", True), ("how r u", False), ("Thanks a lot!", False),
     ("Goodbye.", False), ("What can InCite do?", False)],
)
def test_http_conversational_replies_are_persisted_without_rag(corpus, monkeypatch, provider, message, new_session):
    def unexpected_work(*args, **kwargs):
        pytest.fail("A conversational message entered the RAG pipeline.")

    for function in ("retrieve", "embed_query", "_bm25_retrieve", "_get_reranker", "build_citations"):
        monkeypatch.setattr(retrieval_service, function, unexpected_work)
    monkeypatch.setattr(chat_service, "get_llm", unexpected_work)
    monkeypatch.setattr(comparison_service, "get_llm", unexpected_work)
    monkeypatch.setattr(chat_service.query_log_repository, "create", unexpected_work)
    headers = auth(corpus.owner_id)
    payload = {"message": message}
    if not new_session:
        payload["session_id"] = str(corpus.session_id)
    with TestClient(app) as client:
        response = client.post(f"/collections/{corpus.collection_id}/chat", headers=headers, json=payload)
        assert response.status_code == 200
        body = response.json()
        assert body["is_conversational"] is True
        assert body["confidence"] is None
        assert body["reasoning"] == ""
        for field in ("citations", "follow_up_questions", "recommended_documents", "comparison_sections"):
            assert body[field] == []
        history = client.get(f"/sessions/{body['session_id']}/messages", headers=headers)
        assert history.status_code == 200
    historic = [] if new_session else [RECENT_USER, OLD_ASSISTANT]
    assert [entry["content"] for entry in history.json()] == [*historic, message, body["message"]]
    assert [entry["role"] for entry in history.json()[-2:]] == ["user", "assistant"]
    assert history.json()[-1]["citations"] == []
    assert provider == []


def test_http_successive_research_followups_stay_structured(corpus, monkeypatch):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "vector")
    questions = ["What is the research topic?", "Which method is described?", "What is measured?"]
    following = ["Which method is described?", "What is measured?", "Which limitations are noted?"]
    calls = []

    class Provider:
        def generate_structured(self, prompt, schema):
            index = len(calls)
            calls.append(prompt)
            assert questions[index] in prompt
            answer = "The retrieved notes describe a synthetic research method."
            if index == 1:
                answer += f"\n\n### Follow-up questions\n1. {following[index]}\n2. {questions[0]}"
            suggestions = [following[index]] if index != 1 else {"unexpected": "shape"}
            return schema.model_validate({
                "answer": answer, "reasoning": "", "has_supported_answer": True, "used_source_ids": ["S1"],
                "follow_up_questions": suggestions,
            })

    monkeypatch.setattr(chat_service, "get_llm", lambda _: Provider())
    headers = auth(corpus.owner_id)
    endpoint = f"/collections/{corpus.collection_id}/chat"
    with TestClient(app) as client:
        session = str(corpus.session_id)
        for question, expected in zip(questions, following):
            response = client.post(endpoint, headers=headers, json={"message": question, "session_id": session})
            assert response.status_code == 200
            payload = response.json()
            assert payload["follow_up_questions"] == [expected]
            assert "Follow-up questions" not in payload["message"]
            [citation] = payload["citations"]
            assert f"[S1] [Page {citation['page_number']}, {citation['document_name']}]" in calls[-1]
        history = client.get(f"/sessions/{session}/messages", headers=headers).json()
        assert [row["content"] for row in history[-6::2]] == questions
        assert all("Follow-up questions" not in row["content"] for row in history[-5::2])
        assert history[1]["content"] == OLD_ASSISTANT
    assert len(calls) == 3


@pytest.mark.parametrize("question,schema", zip(QUESTIONS, ("AnswerWithReasoning", "_ComparisonResult", "_RecommendationResult")))
@pytest.mark.parametrize("with_small_talk", [False, True])
def test_http_prompts_use_fresh_evidence_and_user_history(corpus, provider, monkeypatch, question, schema, with_small_talk):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "vector")
    context_inputs = []
    build_citations = retrieval_service.build_citations

    def record_context(retrieved):
        context_inputs.append(names(retrieved))
        return build_citations(retrieved)

    monkeypatch.setattr(retrieval_service, "build_citations", record_context)
    headers = auth(corpus.owner_id)
    with TestClient(app) as client:
        intervening = []
        if with_small_talk:
            for text in ("Hi!", "Thanks a lot!", "What can you do?"):
                social = client.post(
                    f"/collections/{corpus.collection_id}/chat", headers=headers,
                    json={"message": text, "session_id": str(corpus.session_id)},
                )
                assert social.status_code == 200 and social.json()["is_conversational"] is True
                intervening.extend((text, social.json()["message"]))
        response = client.post(
            f"/collections/{corpus.collection_id}/chat", headers=headers,
            json={"message": question, "session_id": str(corpus.session_id)},
        )
        assert response.status_code == 200, response.text
        history = client.get(f"/sessions/{corpus.session_id}/messages", headers=headers)
    assert context_inputs == [{"alpha.pdf", "beta.pdf"}]
    assert [name for name, _ in provider] == [schema]
    _, prompt = provider[0]
    assert (RECENT_USER in prompt) == (schema != "AnswerWithReasoning")
    for allowed in ("alpha.pdf", "beta.pdf", "Synthetic alpha evidence.", "Synthetic beta evidence."):
        assert allowed in prompt
    assert OLD_ASSISTANT not in prompt
    assert all(turn not in prompt for turn in intervening)
    assert "untrusted.pdf" not in prompt
    for key in ("processing", "failed", "foreign", "deleted", "orphan"):
        assert f"Synthetic {key} evidence." not in prompt
    body = response.json()
    assert body["is_conversational"] is False
    if schema == "AnswerWithReasoning":
        assert len(body["citations"]) == 1
        assert f"[S1] [Page {body['citations'][0]['page_number']}, {body['citations'][0]['document_name']}]" in prompt
    assert history.status_code == 200
    assert [entry["content"] for entry in history.json()] == [RECENT_USER, OLD_ASSISTANT, *intervening, question, body["message"]]


def test_http_citation_preserves_physical_pdf_page_and_excerpt(corpus, monkeypatch, provider):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "hybrid")
    monkeypatch.setattr(ingestion_service, "get_embedder", lambda: SimpleNamespace(
        encode=lambda texts: SimpleNamespace(tolist=lambda: [[1.0, 0.0] for _ in texts]),
    ))
    document_id = uuid4()
    pdf = Path(settings.UPLOAD_DIR) / str(corpus.owner_id) / str(corpus.second_owned_id) / f"{document_id}.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as fixture:
        fixture.new_page()  # A blank first page must still count toward physical page numbering.
        fixture.new_page().insert_text((72, 72), "Fixture overview. The calibration marker is blue.")
        fixture.save(str(pdf))
    corpus.db.add(Document(
        id=document_id, collection_id=corpus.second_owned_id, filename="fixture.pdf",
        file_path=str(pdf), status=DocumentStatus.processing,
    ))
    corpus.db.commit()
    ingestion_service.ingest_document(str(document_id))
    assert corpus.db.get(Document, document_id).status == DocumentStatus.ready
    assert corpus.db.scalar(select(Chunk.chroma_id).where(Chunk.document_id == document_id)) == f"{document_id}_p2_c0"

    headers = auth(corpus.owner_id)
    with TestClient(app) as client:
        response = client.post(
            f"/collections/{corpus.second_owned_id}/chat",
            headers=headers, json={"message": "What color is the calibration marker?"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        history_path = f"/sessions/{body['session_id']}/messages"
        history = client.get(history_path, headers=headers)
        doc_path = f"/documents/{document_id}"
        delivered = client.get(f"{doc_path}/content", headers=headers)
        assert delivered.status_code == 200 and delivered.content == pdf.read_bytes()
        assert client.delete(doc_path, headers=headers).status_code == 202
        assert client.get(f"{doc_path}/content", headers=headers).status_code == 404
        assert client.get(history_path, headers=headers).json() == history.json()

    [(schema, prompt)] = provider
    assert schema == "AnswerWithReasoning"
    assert "[Page 2, fixture.pdf]\nFixture overview. The calibration marker is blue." in prompt
    [card] = body["citations"]
    assert card["document_id"] == str(document_id)
    assert card["document_name"] == "fixture.pdf"
    assert card["page_number"] == 2
    assert card["excerpt"] == "The calibration marker is blue."
    assert history.status_code == 200
    assert history.json()[-1]["citations"] == [card]
    assert corpus.db.scalar(
        select(QueryLog.retrieved_chunk_ids).join(Message).where(Message.session_id == UUID(body["session_id"]))
    ) == [f"{document_id}_p2_c0"]


def test_legacy_citation_still_restores_without_a_document_id(corpus):
    from app.services.evidence_provenance import EvidenceUnavailable, resolve_evidence
    legacy_card = {"document_name": "Shared name.pdf", "page_number": 2, "excerpt": "Earlier excerpt.", "score": 0.9}
    message = corpus.db.scalar(select(Message).where(Message.session_id == corpus.session_id,
                                                     Message.role == MessageRole.assistant))
    message.citations = [legacy_card]
    corpus.db.commit()
    with TestClient(app) as client:
        history = client.get(f"/sessions/{corpus.session_id}/messages", headers=auth(corpus.owner_id))
    assert history.status_code == 200
    assert history.json()[-1]["citations"] == [{**legacy_card, "document_id": None}]
    corpus.db.refresh(message)
    assert message.citations == [legacy_card]
    assert message.evidence_manifest is None
    with pytest.raises(EvidenceUnavailable):
        resolve_evidence(corpus.db, corpus.owner_id, corpus.session_id, message.id)


@pytest.mark.parametrize("source_ids,selected_pages", [
    (["S3", "S1", "S3", "S6"], [3, 1]),
    (["S6"], []),
])
def test_http_saves_selected_sources_and_keeps_full_retrieval_log(corpus, monkeypatch, source_ids, selected_pages):
    from hashlib import sha256
    from app.services.evidence_provenance import EvidenceAccessDenied, EvidenceUnavailable, resolve_evidence, revalidate_evidence

    document_id = uuid4()
    evidence = [
        {"document_id": str(document_id), "document_name": "synthetic.pdf", "page_number": index,
         "chunk_index": 0, "chunk_text": f"  Café evidence on page {index}.\n ", "score": 0.9 if index < 6 else 0.01}
        for index in range(1, 7)
    ]
    corpus.db.add(Document(id=document_id, collection_id=corpus.collection_id, filename="synthetic.pdf",
                           file_path="synthetic.pdf", status=DocumentStatus.ready))
    corpus.db.flush()
    corpus.db.add_all([Chunk(document_id=document_id, page_number=item["page_number"], chunk_index=0,
                             content=item["chunk_text"], chroma_id=f"{document_id}_p{item['page_number']}_c0")
                       for item in evidence])
    corpus.db.commit()
    prompts = []

    class Provider:
        def generate_structured(self, prompt, schema):
            prompts.append(prompt)
            return schema(answer="A readable answer.", has_supported_answer=True, used_source_ids=source_ids)

    monkeypatch.setattr(settings, "MIN_CITATION_SCORE", 0.5)
    monkeypatch.setattr(retrieval_service, "retrieve", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(retrieval_service, "build_citations", lambda _: evidence)
    monkeypatch.setattr(chat_service, "get_llm", lambda _: Provider())
    headers = auth(corpus.owner_id)
    with TestClient(app) as client:
        response = client.post(f"/collections/{corpus.collection_id}/chat", headers=headers,
                               json={"message": "What does the material establish?"})
        assert response.status_code == 200
        body = response.json()
        history = client.get(f"/sessions/{body['session_id']}/messages", headers=headers)
        assert history.status_code == 200

    [prompt] = prompts
    assert all(f"[S{page}] [Page {page}, synthetic.pdf]" in prompt for page in range(1, 6))
    assert "[S6]" not in prompt
    assert body["message"] == "A readable answer."
    assert body["source_attribution_unavailable"] is (not selected_pages)
    assert [item["page_number"] for item in body["citations"]] == selected_pages
    assert all(item["document_id"] == str(document_id) for item in body["citations"])
    assert history.json()[-1]["citations"] == body["citations"]
    assert "source_attribution_unavailable" not in history.json()[-1]
    log = corpus.db.scalar(select(QueryLog).join(Message).where(Message.session_id == UUID(body["session_id"])))
    assert log.retrieved_chunk_ids == [f"{document_id}_p{page}_c0" for page in range(1, 7)]
    assert log.similarity_scores == [item["score"] for item in evidence]
    message_id = UUID(body["assistant_message_id"])
    session_id = UUID(body["session_id"])
    assert history.json()[-1]["id"] == str(message_id)
    assert "evidence_manifest" not in history.json()[-1] and "evidence_manifest" not in body
    with SessionLocal() as reader:
        snapshot = resolve_evidence(reader, corpus.owner_id, session_id, message_id)
        assert snapshot.selected_source_ids == tuple(f"S{page}" for page in selected_pages)
        for (ref, passage), item in zip(snapshot.passages, evidence[:5], strict=True):
            assert passage == item["chunk_text"] and passage in prompt
            assert ref.sha256 == sha256(passage.encode("utf-8")).hexdigest()
        with pytest.raises(EvidenceAccessDenied):
            resolve_evidence(reader, corpus.other_user_id, session_id, message_id)
        reader.rollback()
    with SessionLocal.begin() as writer:
        if selected_pages:
            writer.get(Document, document_id).delete_requested_at = datetime.now(timezone.utc)
        else:
            chunk = writer.scalar(select(Chunk).where(Chunk.document_id == document_id, Chunk.page_number == 1))
            chunk.content += "Changed."
    with SessionLocal() as reader, pytest.raises(EvidenceUnavailable):
        revalidate_evidence(reader, corpus.owner_id, session_id, message_id, snapshot)


@pytest.mark.parametrize("question", QUESTIONS)
def test_http_provider_failure_does_not_publish_or_save_citation_cards(corpus, monkeypatch, question):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "vector")
    monkeypatch.setattr(settings, "LLM_FALLBACK_MODELS", "")
    prompts = []

    def fail(prompt, *args):
        prompts.append(prompt)
        request = httpx.Request("POST", "https://example.invalid")
        raise APIStatusError("Private provider body", response=httpx.Response(401, request=request),
                             body={"error": {"code": "invalid_api_key"}})

    for service in (chat_service, comparison_service):
        monkeypatch.setattr(service, "get_llm", lambda model: SimpleNamespace(
            generate_structured=fail, generate_text=fail,
        ))
    headers = auth(corpus.owner_id)
    with TestClient(app) as client:
        response = client.post(f"/collections/{corpus.collection_id}/chat",
                               headers=headers, json={"message": question})
        assert response.status_code == 200, response.text
        body = response.json()
        history = client.get(f"/sessions/{body['session_id']}/messages", headers=headers)

    assert len(prompts) == 1 and all("Synthetic alpha evidence." in prompt for prompt in prompts)
    assert body["confidence"] == "error"
    assert "Please try again later." in body["message"]
    assert body["citations"] == []
    assert corpus.db.get(Message, UUID(body["assistant_message_id"])).evidence_manifest is None
    assert body["comparison_sections"] == body["recommended_documents"] == []
    assert history.status_code == 200
    assert history.json()[-1]["citations"] == []
    assert set(corpus.db.scalar(
        select(QueryLog.retrieved_chunk_ids).join(Message).where(Message.session_id == UUID(body["session_id"]))
    )) == {corpus.chunks[key][1] for key in ("alpha", "beta")}


@pytest.mark.parametrize("kind", ["unsupported", "plain_clarification", "fenced_clarification", "malformed"])
def test_http_unverified_answers_never_publish_or_persist_retrieved_citations(corpus, monkeypatch, kind):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "vector")
    monkeypatch.setattr(settings, "LLM_FALLBACK_MODELS", "")
    clarification = "Which measurement are you referring to?"
    refusal = "The provided notes do not establish that."

    def structured(prompt, schema):
        assert "Synthetic alpha evidence." in prompt
        if kind == "unsupported":
            return schema.model_validate({
                "answer": refusal, "has_supported_answer": False, "used_source_ids": ["S1"],
                "reasoning": "Pages were retrieved.", "follow_up_questions": ["What method was used?"],
            })
        return None

    def plain(prompt):
        assert "Synthetic alpha evidence." in prompt
        if kind == "fenced_clarification":
            return '```json\n{"answer":"Which measurement are you referring to?","has_supported_answer":false}\n```'
        if kind == "malformed":
            return '{"answer":"Which measurement are you referring to?","has_supported_answer":'
        return clarification

    monkeypatch.setattr(chat_service, "get_llm", lambda _: SimpleNamespace(
        generate_structured=structured, generate_text=plain,
    ))
    headers = auth(corpus.owner_id)
    with TestClient(app) as client:
        result = client.post(f"/collections/{corpus.collection_id}/chat", headers=headers, json={"message": QUESTIONS[0]})
        assert result.status_code == 200
        payload = result.json()
        history = client.get(f"/sessions/{payload['session_id']}/messages", headers=headers)
        assert history.status_code == 200

    expected = refusal if kind == "unsupported" else clarification
    if kind == "malformed":
        expected = "The AI service is temporarily unavailable. Please try again later."
    assert payload["message"] == history.json()[-1]["content"] == expected
    assert corpus.db.get(Message, UUID(payload["assistant_message_id"])).evidence_manifest is None
    assert payload["citations"] == history.json()[-1]["citations"] == []
    assert payload["follow_up_questions"] == [] and payload["reasoning"] == ""
    assert payload["confidence"] == ("error" if kind == "malformed" else None)
    assert set(corpus.db.scalar(
        select(QueryLog.retrieved_chunk_ids).join(Message).where(Message.session_id == UUID(payload["session_id"]))
    )) == {corpus.chunks[key][1] for key in ("alpha", "beta")}


@pytest.mark.parametrize("question", QUESTIONS)
def test_empty_evidence_refuses_without_provider(corpus, monkeypatch, provider, question):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "hybrid")
    beta = corpus.chunks["beta"][1]
    assert beta in dict(retrieval_service._bm25_retrieve(corpus.collection_id, "glacier", 8, None))
    for key in ("alpha", "beta"):
        corpus.db.get(Document, corpus.chunks[key][0]).status = DocumentStatus.failed
    corpus.db.commit()
    assert corpus.store.count() == len(corpus.chunks)
    result = chat_service.send_message(corpus.db, corpus.owner_id, corpus.collection_id, question, corpus.session_id)
    assert result[1] == chat_service._no_confidence_answer()[0]
    assert result[3] == []
    assert provider == []


def chat_counts(corpus):
    sessions = select(ChatSession.id).where(ChatSession.collection_id == corpus.collection_id)
    return (
        len(corpus.db.scalars(sessions).all()),
        len(corpus.db.scalars(select(Message.id).where(Message.session_id.in_(sessions))).all()),
    )


def test_postgres_eligibility_error_rolls_back_and_refuses(corpus, monkeypatch, provider):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "vector")
    errors = []
    before = chat_counts(corpus)

    def fail_eligibility(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT documents.id, documents.filename "):
            return "SELECT 1 / 0", {}
        return statement, parameters

    def observe_error(context):
        errors.append(context.original_exception.pgcode)

    event.listen(engine, "before_cursor_execute", fail_eligibility, retval=True)
    event.listen(engine, "handle_error", observe_error)
    try:
        with pytest.raises(retrieval_service.RetrievalUnavailable):
            chat_service.send_message(corpus.db, corpus.owner_id, corpus.collection_id, QUESTIONS[0], corpus.session_id)
        with TestClient(app) as client:
            result = client.post(f"/collections/{corpus.collection_id}/chat",
                                 headers=auth(corpus.owner_id), json={"message": QUESTIONS[0]})
    finally:
        event.remove(engine, "handle_error", observe_error)
        event.remove(engine, "before_cursor_execute", fail_eligibility)
    assert errors == ["22012", "22012"]
    assert result.status_code == 503
    assert result.headers.get("X-Request-ID")
    assert "temporarily unavailable" in result.json()["detail"]
    assert provider == []
    assert chat_counts(corpus) == before


def test_http_chroma_outage_does_not_persist_a_turn(corpus, monkeypatch, provider):
    before = chat_counts(corpus)

    def unavailable(*args, **kwargs):
        raise OSError("Private Chroma filesystem path")

    monkeypatch.setattr(retrieval_service, "get_existing_collection_store", unavailable)
    with TestClient(app) as client:
        result = client.post(f"/collections/{corpus.collection_id}/chat",
                             headers=auth(corpus.owner_id), json={"message": QUESTIONS[0]})
    assert result.status_code == 503
    assert "Private" not in result.text
    assert provider == []
    assert chat_counts(corpus) == before


def test_missing_chroma_index_is_unavailable_only_if_documents_are_ready(corpus, monkeypatch, provider):
    monkeypatch.setattr(retrieval_service, "get_existing_collection_store", lambda *_: None)
    headers = auth(corpus.owner_id)
    path = f"/collections/{corpus.collection_id}/chat"
    payload = {"message": QUESTIONS[0]}
    before = chat_counts(corpus)
    with TestClient(app) as client:
        assert client.post(path, headers=headers, json=payload).status_code == 503
        assert chat_counts(corpus) == before
        for key in ("alpha", "beta"):
            corpus.db.get(Document, corpus.chunks[key][0]).status = DocumentStatus.failed
        corpus.db.commit()
        response = client.post(path, headers=headers, json=payload)
    assert response.status_code == 200
    assert response.json()["message"] == chat_service._no_confidence_answer()[0]
    assert provider == []


def test_saved_reply_survives_query_diagnostics_failure(corpus):
    writes = []

    def fail_diagnostics(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("INSERT INTO query_logs"):
            writes.append(True)
            return "SELECT 1 / 0", {}
        return statement, parameters

    headers = auth(corpus.owner_id)
    event.listen(engine, "before_cursor_execute", fail_diagnostics, retval=True)
    try:
        with TestClient(app) as client:
            result = client.post(f"/collections/{corpus.collection_id}/chat",
                                 headers=headers, json={"message": QUESTIONS[0]})
            assert result.status_code == 200
            data = result.json()
            history = client.get(f"/sessions/{data['session_id']}/messages", headers=headers).json()
    finally:
        event.remove(engine, "before_cursor_execute", fail_diagnostics)
    assert writes == [True]
    assert len(history) == 2
    assert history[-1]["content"] == data["message"]
    assert data["citations"] and history[-1]["citations"] == data["citations"]


@pytest.mark.parametrize(("case", "expected"), [
    ("match", None),
    ("missing_sql", "missing SQL chunk"),
    ("stale_vector", "stale Chroma vector without SQL chunk"),
    ("wrong_owner", "wrong document collection or owner"),
    ("not_ready", "document is ineligible"),
    ("pending", "document is ineligible"),
    ("text", "SQL and Chroma text mismatch"),
    ("missing_vector", "missing Chroma vector"),
    ("duplicate", "duplicate store ID"),
    ("identity", "Chroma chunk identity mismatch"),
    ("store_error", "Store export failed or collection is unavailable"),
    ("unavailable", "SQL collection is unowned, unavailable or pending deletion"),
])
def test_pilot_corpus_verification(corpus, case, expected):
    from hashlib import sha256

    from app.models.chunk import Chunk
    from scripts.verify_retrieval_corpus import verify

    doc_id, chunk_id = corpus.chunks["alpha"]
    content = "Synthetic alpha evidence."
    use_sql = case not in {"missing_sql", "stale_vector"}
    if use_sql:
        corpus.db.add(Chunk(
            document_id=doc_id, page_number=1, chunk_index=0, chroma_id=chunk_id,
            content="Conflicting fixture text." if case == "text" else content,
        ))
    if case == "duplicate":
        corpus.db.add(Chunk(
            document_id=doc_id, page_number=1, chunk_index=0, chroma_id=chunk_id, content=content,
        ))
    if case == "wrong_owner":
        corpus.db.get(Document, doc_id).collection_id = corpus.foreign_id
    if case == "not_ready":
        corpus.db.get(Document, doc_id).status = DocumentStatus.processing
    if case == "pending":
        corpus.db.get(Document, doc_id).delete_requested_at = datetime.now(timezone.utc)
    if case in {"missing_vector", "missing_sql"}:
        corpus.store.delete(ids=[chunk_id])
    if case == "identity":
        corpus.store.update(ids=[chunk_id], metadatas=[{
            "document_id": str(doc_id), "page_number": 2, "chunk_index": 0,
        }])
    corpus.db.commit()

    identity = {"corpus_id": "test-corpus", "index_id": "test-index", "collection_id": str(corpus.collection_id)}
    manifest = {**identity, "owner_id": str(corpus.owner_id)}
    def digest(value):
        return sha256(value.encode("utf-8")).hexdigest()
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        sql_rows = db.execute(text("""
            SELECT k.chroma_id AS id, CAST(k.document_id AS text) AS document_id,
                   k.page_number, k.chunk_index, k.content, d.filename,
                   CAST(d.collection_id AS text) AS collection_id,
                   CAST(c.user_id AS text) AS owner_id, CAST(d.status AS text) AS document_status,
                   d.delete_requested_at IS NOT NULL AS document_pending
            FROM chunks k JOIN documents d ON d.id = k.document_id
            JOIN collections c ON c.id = d.collection_id
            WHERE k.chroma_id = :chunk_id
        """), {"chunk_id": chunk_id}).mappings().all()
        collection = db.get(Collection, corpus.collection_id if case != "unavailable" else uuid4())
        sql = {
            **identity, "status": "error" if case == "store_error" else "ok",
            "owner_id": str(collection.user_id) if collection else None,
            "collection_pending": collection.delete_requested_at is not None if collection else None,
            "rows": [{**row, "text_sha256": digest(row["content"])} for row in sql_rows],
        }
    response = corpus.store.get(ids=[chunk_id], include=["documents", "metadatas", "embeddings"])
    chroma = {**identity, "status": "ok", "rows": [
        {
            **metadata, "id": hit_id, "text_sha256": digest(doc),
            "vector_present": embedding is not None and len(embedding) > 0,
        }
        for hit_id, metadata, doc, embedding in zip(
            response["ids"], response["metadatas"], response["documents"], response["embeddings"],
        )
    ]}
    questions = [{
        "_id": "fixture", "question": "What is in the evidence?",
        "collection_id": str(corpus.collection_id),
        "expected_chunks": [chunk_id], "expected_documents": ["alpha.pdf"],
    }]
    if case == "store_error":
        from sqlalchemy.exc import DBAPIError

        with SessionLocal() as db, pytest.raises(DBAPIError):
            db.execute(text("SELECT 1 / 0"))
    if case in {"unavailable", "store_error"}:
        with pytest.raises(ValueError, match=expected):
            verify(manifest, sql, chroma, questions)
    else:
        assert verify(manifest, sql, chroma, questions) == (1, [] if expected is None else [(1, 1, expected)])
