import uuid

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.user import User


def get_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter(User.email == email).first()


def get_by_id(db: Session, user_id: uuid.UUID) -> User | None:
    return db.query(User).filter(User.id == user_id).first()


def create(db: Session, email: str, hashed_password: str, full_name: str) -> User:
    user = User(email=email, hashed_password=hashed_password, full_name=full_name)
    db.add(user)
    db.commit()
    db.refresh(user)  # pulls back the DB-generated id and created_at
    return user


def replace_password(db: Session, user: User, hashed_password: str) -> bool:
    # PostgreSQL rechecks this predicate after waiting for a concurrent update.
    result = db.execute(
        update(User)
        .where(User.id == user.id, User.auth_version == user.auth_version)
        .values(hashed_password=hashed_password, auth_version=User.auth_version + 1)
        .returning(User.id)
        .execution_options(synchronize_session=False)
    )
    if result.scalar_one_or_none() is None:
        db.rollback()
        return False
    db.commit()
    return True
