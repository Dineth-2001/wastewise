import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pwdlib.exceptions import HashVerificationError, UnknownHashError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.security import DUMMY_HASH, AuthError, AuthSettings, decode, digest, issue, passwords
from app.models import AuthSession, RefreshToken, User
from app.repositories.auth import locate_token, lock_session, lock_user
from app.schemas.auth import Tokens


class IssuedTokens(Tokens):
    session_id: UUID


class BrowserSessionChanged(Exception):
    """The presented refresh credential identifies a different session."""


def live(user: User | None, record: AuthSession | None, now: datetime) -> bool:
    return bool(
        user
        and user.is_active
        and record
        and record.user_id == user.id
        and record.revoked_at is None
        and now < record.expires_at
    )


def authenticated(
    db: Session, cfg: AuthSettings, bearer: str, *, reference_at: datetime | None = None
) -> tuple[User, AuthSession]:
    uid, sid = decode(cfg, bearer, reference_at=reference_at)
    row = db.execute(
        select(User, AuthSession)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(User.id == uid, AuthSession.id == sid)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if not row or not live(row[0], row[1], reference_at or datetime.now(UTC)):
        raise AuthError
    return row[0], row[1]


def mint(
    db: Session, cfg: AuthSettings, record: AuthSession, now: datetime, tid: UUID
) -> IssuedTokens:
    raw = secrets.token_urlsafe(32)
    jwt_token, ttl = issue(cfg, record.user_id, record.id, now, record.expires_at)
    db.add(
        RefreshToken(
            id=tid,
            session_id=record.id,
            token_hash=digest(raw),
            created_at=now,
            expires_at=record.expires_at,
        )
    )
    return IssuedTokens(
        access_token=jwt_token,
        refresh_token=raw,
        expires_in=ttl,
        session_expires_at=record.expires_at,
        session_id=record.id,
    )


def login(db: Session, cfg: AuthSettings, email: str, password: str) -> IssuedTokens:
    candidate = db.execute(
        select(User.id, User.password_hash).where(User.email == email.strip().lower())
    ).one_or_none()
    try:
        ok, new_hash = passwords.verify_and_update(
            password, candidate.password_hash if candidate else DUMMY_HASH
        )
    except (UnknownHashError, HashVerificationError, ValueError):
        passwords.verify(password, DUMMY_HASH)
        raise AuthError from None
    if not ok or not candidate:
        raise AuthError
    user = lock_user(db, candidate.id)
    if not user or not user.is_active or user.password_hash != candidate.password_hash:
        raise AuthError
    if new_hash:
        user.password_hash = new_hash
    now = datetime.now(UTC)
    record = AuthSession(
        id=uuid4(),
        user_id=user.id,
        created_at=now,
        last_used_at=now,
        expires_at=now + timedelta(seconds=cfg.session_ttl_seconds),
    )
    db.add(record)
    db.flush()
    result = mint(db, cfg, record, now, uuid4())
    db.commit()
    return result


def revoke(db: Session, record: AuthSession, now: datetime, reason: str) -> None:
    record.revoked_at = now
    record.revocation_reason = reason
    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.session_id == record.id,
            RefreshToken.used_at.is_(None),
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


def lock_refresh(db: Session, raw: str) -> tuple[User, AuthSession, RefreshToken]:
    found = locate_token(db, digest(raw))
    if not found:
        raise AuthError
    uid, sid, tid = found
    user = lock_user(db, uid)
    record = lock_session(db, sid)
    token = db.get(RefreshToken, tid, with_for_update=True, populate_existing=True)
    if user is None or record is None or record.user_id != user.id or token is None:
        raise AuthError
    if token.session_id != record.id:
        raise AuthError
    return user, record, token


def rotate(
    db: Session, cfg: AuthSettings, raw: str, *, expected_session_id: UUID | None = None
) -> IssuedTokens:
    user, record, token = lock_refresh(db, raw)
    now = datetime.now(UTC)
    if not live(user, record, now):
        raise AuthError
    if token.used_at is not None:
        revoke(db, record, now, "refresh_reuse")
        db.commit()
        raise AuthError
    if token.revoked_at is not None or token.expires_at <= now:
        raise AuthError
    if expected_session_id is not None and record.id != expected_session_id:
        raise BrowserSessionChanged
    successor = uuid4()
    token.used_at = now
    token.replaced_by_id = successor
    record.last_used_at = now
    db.flush()
    result = mint(db, cfg, record, now, successor)
    db.commit()
    return result


def logout_browser(db: Session, raw: str | None, expected_session_id: UUID | None) -> None:
    if raw is None:
        return
    try:
        _, record, token = lock_refresh(db, raw)
    except AuthError:
        return
    if expected_session_id is not None and record.id != expected_session_id:
        raise BrowserSessionChanged
    now = datetime.now(UTC)
    if record.revoked_at is not None or now >= min(record.expires_at, token.expires_at):
        return
    # Consumed credentials can close their own family, even for a disabled account.
    revoke(db, record, now, "logout")
    db.commit()


def logout(
    db: Session,
    cfg: AuthSettings,
    bearer: str,
    *,
    all_sessions: bool,
    browser_binding: tuple[str, UUID] | None = None,
) -> None:
    uid, sid = decode(cfg, bearer)
    user = lock_user(db, uid)
    record = lock_session(db, sid)
    if record is None or not live(user, record, datetime.now(UTC)):
        raise AuthError
    if browser_binding is not None:
        raw, expected_session_id = browser_binding
        found = locate_token(db, digest(raw))
        if found is None:
            raise AuthError
        if found[:2] != (uid, sid) or expected_session_id != sid:
            raise BrowserSessionChanged
        # The user and current session locks serialize credential changes. Read
        # the token without locking it before acquiring any other session locks.
        token = db.get(RefreshToken, found[2], populate_existing=True)
        if (
            token is None
            or token.session_id != sid
            or token.used_at is not None
            or token.revoked_at is not None
            or token.expires_at <= datetime.now(UTC)
        ):
            raise AuthError
    now = datetime.now(UTC)
    decode(cfg, bearer)
    if not live(user, record, now):
        raise AuthError
    records = (
        list(
            db.scalars(
                select(AuthSession)
                .where(
                    AuthSession.user_id == uid,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > now,
                )
                .order_by(AuthSession.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if all_sessions
        else [record]
    )
    if browser_binding is not None:
        now = datetime.now(UTC)
        decode(cfg, bearer)
        if not live(user, record, now) or token is None or token.expires_at <= now:
            raise AuthError
    for item in records:
        revoke(db, item, now, "logout_all" if all_sessions else "logout")
    db.commit()
