import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.observability import event
from app.core.security import decode_access_token
from app.models.user import User
from app.repositories import user_repository

bearer_scheme = HTTPBearer()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """
    Add `current_user: User = Depends(get_current_user)` to any route to
    require a valid JWT. FastAPI runs this before the route body, and the
    route gets the actual User object — never write raw token-decoding
    logic in a route.
    """
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    claims = decode_access_token(credentials.credentials)
    if claims is None:
        raise unauthorized
    user_id_str, auth_version = claims

    try:
        user_id = uuid.UUID(user_id_str)
    except ValueError:
        raise unauthorized

    try:
        user = user_repository.get_by_id(db, user_id)
    except (OperationalError, PoolTimeoutError):
        event("authentication_storage_unavailable", dependency="postgres")
        raise HTTPException(status_code=503, detail="InCite is temporarily unavailable.") from None
    if user is None or user.auth_version != auth_version:
        raise unauthorized

    return user
