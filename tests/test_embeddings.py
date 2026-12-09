from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Barrier, Event
from unittest.mock import Mock, call

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.core import embedding_snapshot, embeddings
from app.core.config import settings
from app import main


@pytest.fixture(autouse=True)
def isolated_embedding_settings(monkeypatch):
    monkeypatch.setattr(embeddings, "_embedder", None)
    monkeypatch.setattr(settings, "EMBEDDING_MODEL", embedding_snapshot.MINILM_MODEL)
    monkeypatch.setattr(settings, "EMBEDDING_OFFLINE", False)
    embeddings._verified_snapshot.cache_clear()
    yield
    embeddings._verified_snapshot.cache_clear()


def test_query_matches_legacy_single_item_batch_and_reuses_model(monkeypatch):
    model = Mock()
    model.encode.return_value = np.arange(384, dtype=np.float32).reshape(1, 384) / 256
    factory = Mock(return_value=model)
    monkeypatch.setattr(embeddings, "SentenceTransformer", factory)

    queries = ["Where is the crossing?", "  ", "Καλημέρα"]
    for query in queries:
        legacy_vector = model.encode([query])[0].tolist()
        assert embeddings.embed_query(query) == legacy_vector

    factory.assert_called_once_with(embedding_snapshot.MINILM_MODEL, revision=embedding_snapshot.MINILM_REVISION)
    assert model.encode.call_args_list == [call([query]) for query in queries for _ in range(2)]


def test_concurrent_cold_calls_share_one_initialization(monkeypatch):
    workers = 6
    ready = Barrier(workers)
    constructing = Event()
    release = Event()
    model = object()

    def load(*args, **kwargs):
        constructing.set()
        assert release.wait(timeout=5)
        return model

    def concurrent_get():
        ready.wait(timeout=5)
        return embeddings.get_embedder()

    factory = Mock(side_effect=load)
    monkeypatch.setattr(embeddings, "SentenceTransformer", factory)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(concurrent_get) for _ in range(workers)]
        try:
            assert constructing.wait(timeout=5)
        finally:
            release.set()
        assert all(future.result(timeout=5) is model for future in futures)
    assert factory.call_count == 1


def test_failed_initialization_can_be_retried(monkeypatch):
    model = object()
    factory = Mock(side_effect=[RuntimeError("synthetic failure"), model])
    monkeypatch.setattr(embeddings, "SentenceTransformer", factory)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        embeddings.get_embedder()
    assert embeddings.get_embedder() is model
    assert embeddings.get_embedder() is model
    assert factory.call_count == 2


@pytest.fixture
def model_files(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    fixture = {"model.safetensors": b"synthetic checkpoint", "1_Pooling/config.json": b"{}"}
    for name, content in fixture.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    monkeypatch.setattr(embedding_snapshot, "FILES", {
        name: sha256(content).hexdigest() for name, content in fixture.items()
    })
    return source


def test_local_provisioning_copies_only_allowlisted_files(model_files, tmp_path):
    (model_files / "unapproved.txt").write_text("synthetic extra file")
    root = tmp_path / "models"
    prepared = embedding_snapshot.provision_snapshot(root, source=model_files)
    assert prepared.name == embedding_snapshot.MINILM_DIRECTORY
    assert embedding_snapshot.verify_snapshot(prepared) == prepared
    assert not (prepared / "unapproved.txt").exists()
    assert embedding_snapshot.provision_snapshot(root, source=tmp_path / "missing") == prepared


@pytest.mark.parametrize("problem", ["missing", "modified", "extra"])
def test_invalid_existing_snapshot_is_not_overwritten(model_files, tmp_path, problem):
    root = tmp_path / "models"
    prepared = embedding_snapshot.provision_snapshot(root, source=model_files)
    weights = prepared / "model.safetensors"
    if problem == "missing":
        weights.unlink()
    elif problem == "modified":
        weights.write_bytes(b"unverified")
    else:
        (prepared / "adapter_config.json").write_text("{}")
    with pytest.raises(embedding_snapshot.EmbeddingSnapshotUnavailable, match="missing or invalid"):
        embedding_snapshot.provision_snapshot(root, source=model_files)


def test_offline_startup_verifies_snapshot_without_loading_weights(model_files, tmp_path, monkeypatch):
    root = tmp_path / "models"
    prepared = embedding_snapshot.provision_snapshot(root, source=model_files)
    monkeypatch.setattr(settings, "EMBEDDING_OFFLINE", True)
    monkeypatch.setattr(settings, "EMBEDDING_MODEL_DIR", str(root))
    monkeypatch.setattr(settings, "DELETION_CLEANUP_ENABLED", False)
    monkeypatch.setattr(main, "configure_logging", Mock())
    factory = Mock()
    monkeypatch.setattr(embeddings, "SentenceTransformer", factory)
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        factory.assert_not_called()
        embeddings.get_embedder()
    factory.assert_called_once_with(str(prepared), local_files_only=True)


def test_offline_startup_fails_closed_for_unprovisioned_volume(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_OFFLINE", True)
    monkeypatch.setattr(settings, "EMBEDDING_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(main, "configure_logging", Mock())
    factory = Mock()
    monkeypatch.setattr(embeddings, "SentenceTransformer", factory)
    with pytest.raises(embedding_snapshot.EmbeddingSnapshotUnavailable, match="Provision the model volume"):
        with TestClient(main.app):
            pytest.fail("The app started with an unavailable pinned model.")
    factory.assert_not_called()



def test_download_is_explicitly_pinned_and_anonymous(model_files, tmp_path, monkeypatch):
    download = Mock(return_value=str(model_files))
    monkeypatch.setattr("huggingface_hub.snapshot_download", download)
    embedding_snapshot.provision_snapshot(tmp_path / "models")
    args = download.call_args.kwargs
    assert args["repo_id"] == embedding_snapshot.MINILM_MODEL
    assert args["revision"] == embedding_snapshot.MINILM_REVISION
    assert set(args["allow_patterns"]) == embedding_snapshot.FILES.keys()
    assert args["token"] is False
