from functools import lru_cache
from pathlib import Path
from threading import Lock

from sentence_transformers import SentenceTransformer

from app.core.config import settings
from app.core.embedding_snapshot import (
    EmbeddingSnapshotUnavailable, MINILM_DIRECTORY, MINILM_MODEL, MINILM_REVISION, verify_snapshot,
)


_model_lock = Lock()
_embedder: SentenceTransformer | None = None


@lru_cache(maxsize=1)
def _verified_snapshot(root: str) -> Path:
    return verify_snapshot(Path(root) / MINILM_DIRECTORY)


def require_offline_snapshot() -> Path | None:
    """Check snapshot integrity without initializing the embedding model."""
    if not settings.EMBEDDING_OFFLINE:
        return None
    if settings.EMBEDDING_MODEL != MINILM_MODEL:
        raise EmbeddingSnapshotUnavailable("Offline embedding requires the pinned MiniLM model.")
    return _verified_snapshot(settings.EMBEDDING_MODEL_DIR)


def get_embedder() -> SentenceTransformer:
    """Load one successful model per process, shared by retrieval and ingestion."""
    global _embedder
    if _embedder is None:
        with _model_lock:
            if _embedder is None:
                snapshot = require_offline_snapshot()
                if snapshot is not None:
                    _embedder = SentenceTransformer(str(snapshot), local_files_only=True)
                elif settings.EMBEDDING_MODEL == MINILM_MODEL:
                    _embedder = SentenceTransformer(MINILM_MODEL, revision=MINILM_REVISION)
                else:
                    _embedder = SentenceTransformer(settings.EMBEDDING_MODEL)
    return _embedder


def embed_query(text: str) -> list[float]:
    """Encode one query with the same cached model used for ingestion."""
    return get_embedder().encode([text])[0].tolist()
