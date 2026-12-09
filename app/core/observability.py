"""Allowlisted events and HTTP request correlation."""

from contextvars import ContextVar
import json
import logging
import sys
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse


request_id = ContextVar("request_id", default=None)
logger = logging.getLogger("app.events")


def configure_logging(level: str) -> None:
    # Foreign log records can contain arbitrary request data, even at ERROR.
    root = logging.getLogger()
    root.handlers[:] = [logging.NullHandler()]
    for name, child in logging.root.manager.loggerDict.copy().items():
        if isinstance(child, logging.Logger) and name != "app.events":
            child.handlers.clear()
            child.propagate = True

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.handlers[:] = [handler]
    logging.raiseExceptions = False
    logger.setLevel(level)
    logger.propagate = False


def event(name: str, *, level: int = logging.INFO, **fields) -> None:
    """Use fixed codes, opaque identifiers, and numeric measurements."""
    try:
        record = {"event": name, "level": logging.getLevelName(level), **fields}
        if request_id.get() is not None:
            record["request_id"] = request_id.get()
        logger.log(level, json.dumps(record, separators=(",", ":")))
    except Exception:
        # An unavailable logging sink must not change an operation's result.
        pass


def elapsed_ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 2)


class RequestDiagnostics:
    def __init__(self, app, *, allowed_origins):
        self.app = CORSMiddleware(
            self.handle_errors, allow_origins=allowed_origins, allow_credentials=True,
            allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Request-ID"],
        )
        self.routes = app

    async def handle_errors(self, scope, receive, send):
        started = False

        async def track_start(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.routes(scope, receive, track_start)
        except Exception:
            event("request_exception", level=logging.ERROR, outcome="internal_error", response_started=started)
            if not started:
                response = JSONResponse({"detail": "An unexpected error occurred."}, status_code=500)
                await response(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.routes(scope, receive, send)
            return

        identifier = uuid4().hex
        context = request_id.set(identifier)
        started = perf_counter()
        status = 500
        completed = False

        def complete():
            nonlocal completed
            if completed:
                return
            completed = True
            route = getattr(scope.get("route"), "path", None)
            method = scope["method"]
            event("request_completed", method=method if method in {
                "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS",
            } else "OTHER", route=route, status=status, elapsed_ms=elapsed_ms(started))

        async def correlate(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = identifier
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                complete()

        try:
            await self.app(scope, receive, correlate)
        finally:
            complete()
            request_id.reset(context)
