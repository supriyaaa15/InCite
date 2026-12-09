from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.background import BackgroundTask
from starlette.responses import JSONResponse
import pytest

from app.api import health_routes
from app.core import observability
from app.core.database import get_db
from app.core.deps import get_current_user
from app.main import app
from app.services import deletion_cleanup, ingestion_service


PRIVATE = "synthetic-secret-prompt-and-credential"


@pytest.fixture
def events(monkeypatch):
    records = []
    monkeypatch.setattr(observability.logger, "log", lambda level, message: records.append(json.loads(message)))
    return records


def test_concurrent_request_context_cors_and_errors(events):
    web = FastAPI()
    origin = "https://example.invalid"
    web.add_middleware(observability.RequestDiagnostics, allowed_origins=[origin])
    overlap = Barrier(2)

    @web.get("/resource/{name}")
    def resource(name: str):
        overlap.wait(timeout=5)
        if name.endswith("-failure"):
            raise ValueError(PRIVATE)
        return {"id": observability.request_id.get()}

    client = TestClient(web)
    headers = {"Origin": origin, "X-Request-ID": PRIVATE}
    with ThreadPoolExecutor(max_workers=2) as executor:
        success, failure = list(executor.map(
            lambda suffix: client.get(f"/resource/{PRIVATE}{suffix}?secret={PRIVATE}", headers=headers),
            ["", "-failure"],
        ))
    assert success.status_code == 200 and failure.status_code == 500
    assert failure.json() == {"detail": "An unexpected error occurred."}
    assert failure.headers["Access-Control-Allow-Origin"] == origin
    assert "X-Request-ID" in failure.headers["Access-Control-Expose-Headers"]
    ids = {response.headers["X-Request-ID"] for response in (success, failure)}
    assert len(ids) == 2 and all(UUID(hex=value).version == 4 for value in ids)
    assert success.json()["id"] == success.headers["X-Request-ID"]
    completions = [item for item in events if item["event"] == "request_completed"]
    assert {item["request_id"] for item in completions} == ids
    assert {item["route"] for item in completions} == {"/resource/{name}"}
    assert {item["status"] for item in completions} == {200, 500}
    assert PRIVATE not in json.dumps(events) + failure.text
    assert observability.request_id.get() is None
    preflight = client.options("/resource/ok", headers={
        "Origin": origin, "Access-Control-Request-Method": "GET",
    })
    assert preflight.status_code == 200 and preflight.headers["X-Request-ID"]


@pytest.mark.parametrize("fails", [False, True])
def test_dependency_health_is_redacted_and_liveness_stays_up(monkeypatch, fails):
    probe = Mock(side_effect=OSError(PRIVATE) if fails else None)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: SimpleNamespace(execute=probe))
    monkeypatch.setattr(health_routes, "get_chroma_client", lambda: SimpleNamespace(heartbeat=probe))
    client = TestClient(app)
    for endpoint in ("/health/db", "/health/chroma"):
        for method in ("GET", "HEAD"):
            response = client.request(method, endpoint)
            assert response.status_code == (503 if fails else 200)
            assert response.headers["X-Request-ID"]
            assert PRIVATE not in response.text
    assert client.get("/health").status_code == 200


def test_validation_is_redacted_and_auth_messages_remain_usable(monkeypatch):
    client = TestClient(app)
    payload = {"email": "synthetic@example.test", "password": PRIVATE * 6, "full_name": "Synthetic"}
    auth = client.post("/auth/register", json=payload)
    path = "/sessions/" + PRIVATE + "/messages"
    unauthenticated = client.get(path, headers={"Authorization": "Bearer invalid-test-token"})
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(id=uuid4()))
    validation = client.get(path)
    assert auth.status_code == 422 and PRIVATE not in auth.text
    assert "msg" in auth.json()["detail"][0]
    assert auth.headers["X-Request-ID"]
    assert unauthenticated.status_code == 401
    assert validation.status_code == 422 and PRIVATE not in validation.text
    assert validation.headers["X-Request-ID"]


def test_worker_events_are_timed_and_independent(events, monkeypatch):
    db = Mock()
    monkeypatch.setattr(ingestion_service, "SessionLocal", lambda: db)
    monkeypatch.setattr(ingestion_service.document_repository, "get_by_id", lambda *_: None)
    ingestion_service.ingest_document(str(uuid4()))

    monkeypatch.setattr(deletion_cleanup, "_due_targets", lambda _: [(uuid4(), uuid4()), (uuid4(), None)])
    monkeypatch.setattr(deletion_cleanup, "_cleanup_target", Mock(side_effect=[
        ("deferred", "lock"), OSError(PRIVATE),
    ]))
    retry = Mock()
    monkeypatch.setattr(deletion_cleanup, "_record_failure", retry)
    deletion_cleanup.run_cleanup_pass()

    assert [item["outcome"] for item in events] == ["skipped", "deferred", "retry_scheduled"]
    assert len({item["operation_id"] for item in events}) == 3
    assert all(item["elapsed_ms"] >= 0 for item in events)
    assert PRIVATE not in json.dumps(events)
    retry.assert_called_once()


def test_logging_sink_failure_is_best_effort(monkeypatch):
    monkeypatch.setattr(observability.logger, "log", Mock(side_effect=OSError(PRIVATE)))
    response = TestClient(app).get("/health")
    assert response.status_code == 200 and response.headers["X-Request-ID"]



def test_request_completion_excludes_background_work(events):
    web = FastAPI()
    web.add_middleware(observability.RequestDiagnostics, allowed_origins=[])

    @web.get("/work")
    def work():
        return JSONResponse({}, background=BackgroundTask(observability.event, "synthetic_worker"))

    response = TestClient(web).get("/work")
    assert [item["event"] for item in events] == ["request_completed", "synthetic_worker"]
    assert all(item["request_id"] == response.headers["X-Request-ID"] for item in events)



@pytest.mark.parametrize("url", [
    f"malformed connection string {PRIVATE}", f"postgresql://example.invalid:{PRIVATE}/synthetic",
])
def test_invalid_database_startup_does_not_expose_connection_string(tmp_path, url):
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
           "DATABASE_URL": url}
    result = subprocess.run(
        [sys.executable, "-B", "-c", "import app.core.database"], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode != 0
    assert "Invalid database configuration. Check DATABASE_URL." in result.stderr
    assert PRIVATE not in result.stdout + result.stderr


def test_operational_logging_suppresses_foreign_handlers(tmp_path):
    code = f"""
import logging
from app.core.observability import configure_logging, event
names = ("uvicorn.access", "uvicorn.error", "groq._base_client", "httpx", "httpcore", "sqlalchemy.engine.Engine")
for name in names:
    log = logging.getLogger(name)
    log.addHandler(logging.StreamHandler())
    log.setLevel(logging.DEBUG)
configure_logging("DEBUG")
for name in names:
    logging.getLogger(name).error({PRIVATE!r})
event("startup_test")
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", code], cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        capture_output=True, text=True, timeout=30, check=True,
    )
    assert PRIVATE not in result.stdout + result.stderr
    assert json.loads(result.stdout)["event"] == "startup_test"
