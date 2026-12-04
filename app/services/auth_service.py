from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories import user_repository


class EmailAlreadyRegisteredError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class CurrentPasswordError(Exception):
    pass


class PasswordReuseError(Exception):
    pass


class StalePasswordChangeError(Exception):
    pass


def register(db: Session, email: str, password: str, full_name: str) -> User:
    existing = user_repository.get_by_email(db, email)
    if existing:
        raise EmailAlreadyRegisteredError()

    hashed = hash_password(password)
    return user_repository.create(db, email=email, hashed_password=hashed, full_name=full_name)


def login(db: Session, email: str, password: str) -> str:
    """Returns a JWT access token if credentials are valid."""
    user = user_repository.get_by_email(db, email)

    # Deliberately the same error for "no such user" and "wrong password" —
    # revealing which one it was lets an attacker enumerate valid emails.
    if not user or not verify_password(password, user.hashed_password):
        raise InvalidCredentialsError()

    return create_access_token(user_id=str(user.id), auth_version=user.auth_version)


def update_profile(db: Session, user: User, full_name: str) -> User:
    user.full_name = full_name
    db.commit()
    db.refresh(user)
    return user


def change_password(db: Session, user: User, current_password: str, new_password: str) -> None:
    if not verify_password(current_password, user.hashed_password):
        raise CurrentPasswordError()
    if verify_password(new_password, user.hashed_password):
        raise PasswordReuseError()
    if not user_repository.replace_password(db, user, hash_password(new_password)):
        raise StalePasswordChangeError()
