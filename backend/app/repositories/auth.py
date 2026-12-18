from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuthSession, RefreshToken, User


def lock_user(db: Session, uid: UUID) -> User | None:
    return db.get(User, uid, with_for_update=True, populate_existing=True)


def lock_session(db: Session, sid: UUID) -> AuthSession | None:
    return db.get(AuthSession, sid, with_for_update=True, populate_existing=True)


def locate_token(db: Session, hashed: bytes) -> tuple[UUID, UUID, UUID] | None:
    row = db.execute(
        select(AuthSession.user_id, AuthSession.id, RefreshToken.id)
        .join(RefreshToken, RefreshToken.session_id == AuthSession.id)
        .where(RefreshToken.token_hash == hashed)
    ).one_or_none()
    return tuple(row) if row else None
