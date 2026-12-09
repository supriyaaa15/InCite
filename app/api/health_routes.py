from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.chroma_client import get_chroma_client
from app.core.database import get_db
from app.core.observability import event

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
@router.head("")
def health():
    """Is the app process alive at all. HEAD supported explicitly —
    uptime monitors (UptimeRobot etc.) commonly default to HEAD requests
    to save bandwidth, and FastAPI doesn't auto-add HEAD for a GET route."""
    return {"status": "ok"}


@router.get("/db")
@router.head("/db")
def health_db(db: Session = Depends(get_db)):
    """Can we actually reach Postgres and run a query."""
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}
    except Exception:
        event("health_check_failed", dependency="database")
        return JSONResponse({"status": "error", "database": "unreachable"}, status_code=503)


@router.get("/chroma")
@router.head("/chroma")
def health_chroma():
    """Check the shared embedded Chroma client's heartbeat."""
    try:
        client = get_chroma_client()
        client.heartbeat()
        return {"status": "ok", "chroma": "connected"}
    except Exception:
        event("health_check_failed", dependency="chroma")
        return JSONResponse({"status": "error", "chroma": "unreachable"}, status_code=503)
