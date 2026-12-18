from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint as Check
from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        Check("created_at <= last_used_at AND last_used_at < expires_at", name="lifetime"),
        Check("revoked_at IS NULL OR revoked_at >= created_at", name="revocation_time"),
        Check("(revoked_at IS NULL) = (revocation_reason IS NULL)", name="revocation_pair"),
        Check(
            "revocation_reason IN ('logout','logout_all','refresh_reuse','user_disabled')",
            name="reason",
        ),
        Index("ix_auth_sessions_user_id_pair", "user_id", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revocation_reason: Mapped[str | None] = mapped_column(String(32))


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        UniqueConstraint("session_id", "id", name="uq_refresh_tokens_session_id_pair"),
        ForeignKeyConstraint(
            ["session_id", "replaced_by_id"],
            ["refresh_tokens.session_id", "refresh_tokens.id"],
            name="fk_refresh_tokens_successor",
            ondelete="NO ACTION",
            onupdate="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
        ),
        Check("octet_length(token_hash) = 32", name="digest_size"),
        Check("expires_at > created_at", name="lifetime"),
        Check(
            "used_at IS NULL OR (used_at >= created_at AND used_at < expires_at)", name="used_time"
        ),
        Check("revoked_at IS NULL OR revoked_at >= created_at", name="revocation_time"),
        Check(
            "(used_at IS NULL) = (replaced_by_id IS NULL) AND replaced_by_id <> id",
            name="replacement",
        ),
        Index(
            "uq_refresh_tokens_outstanding",
            "session_id",
            unique=True,
            postgresql_where=text("used_at IS NULL AND revoked_at IS NULL"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("auth_sessions.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_id: Mapped[UUID | None] = mapped_column(unique=True)
