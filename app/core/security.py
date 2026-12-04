from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__truncate_error=True)


def hash_password(plain_password: str) -> str:
    """Bcrypt is deliberately slow — that's the point, it resists brute force."""
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if "\x00" in plain_password:
        return False
    try:
        encoded = plain_password.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return pwd_context.verify(encoded, hashed_password)


def create_access_token(user_id: str, auth_version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    payload = {"sub": user_id, "exp": expire, "auth_version": auth_version}
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> tuple[str, int] | None:
    """Return the subject and session version from a signed, unexpired token."""
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        user_id = payload.get("sub")
        version = payload.get("auth_version", 0)
        if not isinstance(user_id, str) or type(version) is not int or version < 0:
            return None
        return user_id, version
    except JWTError:
        return None
