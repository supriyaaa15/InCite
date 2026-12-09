from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api import auth_routes, chat_routes, collection_routes, document_routes, health_routes
from app.core.config import settings
from app.core.embedding_snapshot import EmbeddingSnapshotUnavailable
from app.core.embeddings import require_offline_snapshot
from app.core.observability import RequestDiagnostics, configure_logging, event
from app.services.deletion_cleanup import cleanup_lifespan

@asynccontextmanager
async def lifespan(app):
    configure_logging(settings.LOG_LEVEL)
    try:
        require_offline_snapshot()
    except EmbeddingSnapshotUnavailable:
        event("embedding_snapshot_unavailable", level=logging.ERROR, action="provision_pinned_minilm_snapshot")
        raise
    async with cleanup_lifespan(app):
        event("application_started")
        try:
            yield
        finally:
            event("application_stopping")


app = FastAPI(title="InCite API", lifespan=lifespan)
app.add_middleware(RequestDiagnostics, allowed_origins=settings.ALLOWED_ORIGINS.split(","))


@app.exception_handler(RequestValidationError)
async def safe_validation_error(_request: Request, exc: RequestValidationError):
    detail = [
        {"type": issue["type"], "loc": issue["loc"][:1], "msg": "Invalid request value."}
        for issue in exc.errors()
    ]
    return JSONResponse({"detail": detail}, status_code=422)


app.include_router(health_routes.router)
app.include_router(auth_routes.router)
app.include_router(collection_routes.router)
app.include_router(document_routes.router)
app.include_router(chat_routes.router)
