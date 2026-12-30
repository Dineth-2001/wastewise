from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, tzinfo
from http.cookies import SimpleCookie
from threading import Barrier, Event
from typing import Self, cast
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import AuthSettings, digest, issue
from app.db.test_safety import DatabaseTestSettings
from app.main import create_app
from app.models import AuthSession, RefreshToken, User
from app.repositories.auth import lock_user
from app.services import auth
from tests.integration import test_auth as auth_fixtures
from tests.integration.test_auth import account as account
from tests.integration.test_auth import migrated as migrated

pytestmark = pytest.mark.integration
other_account = auth_fixtures.account
ORIGIN = "https://wastewise.example.test"
PREFIX = "/api/v1/auth"
BROWSER = PREFIX + "/browser"
COOKIE = "__Host-ww_refresh"
HEADERS = {"Origin": ORIGIN, "X-WasteWise-Browser": "1"}


@pytest.fixture
def browser(database_configuration: DatabaseTestSettings) -> Iterator[TestClient]:
    settings = Settings(browser_auth_mode="https", browser_auth_origin=ORIGIN)
    with TestClient(
        create_app(database_configuration.application_settings(settings)), base_url=ORIGIN
    ) as client:
        yield client


def post(
    client: TestClient,
    action: str,
    body: object,
    *,
    cookie: str | None = None,
    bearer: str | None = None,
) -> Response:
    headers = dict(HEADERS)
    if cookie is not None:
        headers["Cookie"] = f"{COOKIE}={cookie}"
    if bearer is not None:
        headers["Authorization"] = f"Bearer {bearer}"
    return cast(Response, client.post(f"{BROWSER}/{action}", json=body, headers=headers))


def sign_in(client: TestClient, account: tuple[UUID, str, str]) -> tuple[str, str, str]:
    client.cookies.clear()
    response = post(client, "login", {"email": account[1], "password": account[2]})
    assert response.status_code == 200
    assert "refresh_token" not in response.json()
    assert response.headers["cache-control"] == "no-store"
    return response.json()["session_id"], response.json()["access_token"], secret(response)


def secret(response: Response) -> str:
    return SimpleCookie(response.headers["set-cookie"])[COOKIE].value


def assert_cleared(response: Response) -> None:
    value = response.headers["set-cookie"]
    assert "Max-Age=0" in value and "Path=/" in value and "1970" in value
    assert "Secure" in value and "HttpOnly" in value and "SameSite=strict" in value
    assert "Domain" not in value


def assert_revoked(engine: Engine, sid: str, reason: str) -> None:
    with Session(engine) as db:
        record = db.get_one(AuthSession, UUID(sid))
        assert record.revoked_at is not None and record.revocation_reason == reason
        assert not db.scalar(
            select(func.count())
            .select_from(RefreshToken)
            .where(
                RefreshToken.session_id == record.id,
                RefreshToken.used_at.is_(None),
                RefreshToken.revoked_at.is_(None),
            )
        )


def test_browser_rotation_keeps_deadline_and_replay_revokes_even_with_other_sid(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
) -> None:
    sid, access, raw = sign_in(browser, account)
    original_cookie = browser.cookies[COOKIE]
    assert original_cookie == raw
    other_sid, other_access, _ = sign_in(browser, account)
    rotated = post(browser, "refresh", {"expected_session_id": sid}, cookie=raw)
    assert rotated.status_code == 200
    replacement = secret(rotated)
    assert replacement != raw and browser.cookies[COOKIE] == replacement
    assert rotated.json()["session_id"] == sid
    assert replacement not in rotated.text and raw not in rotated.text
    with Session(migrated) as db:
        record = db.get_one(AuthSession, UUID(sid))
        generations = db.scalars(
            select(RefreshToken).where(RefreshToken.session_id == record.id)
        ).all()
        assert {item.token_hash for item in generations} == {digest(raw), digest(replacement)}
        assert all(item.expires_at == record.expires_at for item in generations)
        assert datetime.fromisoformat(rotated.json()["session_expires_at"]) == record.expires_at
    replayed = post(browser, "refresh", {"expected_session_id": other_sid}, cookie=raw)
    assert replayed.status_code == 401
    assert_cleared(replayed)
    assert "www-authenticate" not in replayed.headers
    assert_revoked(migrated, sid, "refresh_reuse")
    assert (
        browser.get(PREFIX + "/me", headers={"Authorization": "Bearer " + access}).status_code
        == 401
    )
    assert (
        browser.get(PREFIX + "/me", headers={"Authorization": "Bearer " + other_access}).status_code
        == 200
    )
    assert post(browser, "refresh", {}, cookie=replacement).status_code == 401


def test_mismatched_refresh_and_logout_leave_unrelated_family_live(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
) -> None:
    sid, _, _ = sign_in(browser, account)
    other_sid, _, other_raw = sign_in(browser, account)
    for action in ("refresh", "logout"):
        failure = post(browser, action, {"expected_session_id": sid}, cookie=other_raw)
        assert failure.status_code == 409
        assert failure.json()["detail"]["code"] == "browser_session_changed"
        assert "set-cookie" not in failure.headers and browser.cookies[COOKIE] == other_raw
    with Session(migrated) as db:
        record = db.get_one(AuthSession, UUID(other_sid))
        token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == digest(other_raw)))
        assert token is not None and token.used_at is None and record.revoked_at is None
    assert post(browser, "refresh", {}, cookie=other_raw).json()["session_id"] == other_sid


@pytest.mark.parametrize("credential", ["expired-access", "consumed", "disabled"])
def test_cookie_logout_reaches_only_bound_family(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
    credential: str,
) -> None:
    sid, access, raw = sign_in(browser, account)
    other_sid, _, other_raw = sign_in(browser, account)
    if credential == "expired-access":
        before = datetime.now(UTC) - timedelta(hours=2)
        access, _ = issue(
            AuthSettings(), account[0], UUID(sid), before, before + timedelta(hours=1)
        )
        assert (
            browser.get(PREFIX + "/me", headers={"Authorization": "Bearer " + access}).status_code
            == 401
        )
    elif credential == "consumed":
        assert post(browser, "refresh", {}, cookie=raw).status_code == 200
    else:
        with Session(migrated) as db:
            db.execute(update(User).where(User.id == account[0]).values(is_active=False))
            db.commit()
        assert post(browser, "refresh", {}, cookie=raw).status_code == 401
        assert (
            post(browser, "login", {"email": account[1], "password": account[2]}).status_code == 401
        )
    logout = post(browser, "logout", {"expected_session_id": sid}, cookie=raw)
    assert logout.status_code == 204
    assert_cleared(logout)
    assert_revoked(migrated, sid, "logout")
    assert post(browser, "refresh", {}, cookie=raw).status_code == 401
    with Session(migrated) as db:
        assert db.get_one(AuthSession, UUID(other_sid)).revoked_at is None
    if credential != "disabled":
        assert post(browser, "refresh", {}, cookie=other_raw).status_code == 200


def test_idempotent_and_deliberate_recovery_logout(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
) -> None:
    sid, _, raw = sign_in(browser, account)
    browser.cookies.clear()
    for cookie in (None, "Y" * 43):
        response = post(browser, "logout", {"expected_session_id": sid}, cookie=cookie)
        assert response.status_code == 204
        assert_cleared(response)
    with Session(migrated) as db:
        assert db.get_one(AuthSession, UUID(sid)).revoked_at is None
    assert_cleared(post(browser, "logout", {"expected_session_id": None}, cookie=raw))
    assert_revoked(migrated, sid, "logout")


def test_expired_session_refresh_clears_cookie(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
) -> None:
    sid, _, raw = sign_in(browser, account)
    start = datetime.now(UTC) - timedelta(hours=2)
    expiry = start + timedelta(hours=1)
    with Session(migrated) as db:
        record = db.get_one(AuthSession, UUID(sid))
        record.created_at = record.last_used_at = start
        record.expires_at = expiry
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.session_id == record.id)
            .values(
                created_at=start,
                expires_at=expiry,
            )
        )
        db.commit()
    rejected = post(browser, "refresh", {}, cookie=raw)
    assert rejected.status_code == 401
    assert_cleared(rejected)


def test_logout_all_requires_three_way_binding(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
    other_account: tuple[UUID, str, str],
) -> None:
    sid, access, raw = sign_in(browser, account)
    sibling_sid, _, sibling_raw = sign_in(browser, account)
    other_sid, other_access, other_raw = sign_in(browser, other_account)
    for cookie in (sibling_raw, other_raw):
        failed = post(
            browser, "logout-all", {"expected_session_id": sid}, bearer=access, cookie=cookie
        )
        assert failed.status_code == 409 and "set-cookie" not in failed.headers
    wrong_expected = post(
        browser,
        "logout-all",
        {"expected_session_id": other_sid},
        bearer=access,
        cookie=raw,
    )
    assert wrong_expected.status_code == 409 and "set-cookie" not in wrong_expected.headers
    for bearer in (None, "invalid"):
        missing = post(
            browser,
            "logout-all",
            {"expected_session_id": sid},
            bearer=bearer,
            cookie=raw,
        )
        assert missing.status_code == 401 and missing.headers["www-authenticate"] == "Bearer"
        assert "set-cookie" not in missing.headers
    browser.cookies.clear()
    missing_cookie = post(browser, "logout-all", {"expected_session_id": sid}, bearer=access)
    assert missing_cookie.status_code == 401 and "set-cookie" not in missing_cookie.headers
    accepted = post(browser, "logout-all", {"expected_session_id": sid}, bearer=access, cookie=raw)
    assert accepted.status_code == 204
    assert_cleared(accepted)
    for closed in (sid, sibling_sid):
        assert_revoked(migrated, closed, "logout_all")
    assert (
        browser.get(PREFIX + "/me", headers={"Authorization": "Bearer " + other_access}).status_code
        == 200
    )


@pytest.mark.parametrize("action", ["refresh", "logout", "logout-all"])
def test_browser_refresh_races(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
    action: str,
) -> None:
    sid, access, raw = sign_in(browser, account)
    ready = Barrier(2)

    def run(operation: str) -> Response:
        client = TestClient(browser.app, base_url=ORIGIN)
        try:
            ready.wait(timeout=10)
            return post(
                client,
                operation,
                {"expected_session_id": sid},
                cookie=raw,
                bearer=access if operation == "logout-all" else None,
            )
        finally:
            client.close()

    with ThreadPoolExecutor(2) as executor:
        refreshing = executor.submit(run, "refresh")
        competing = executor.submit(run, action)
        refreshed, competed = refreshing.result(15), competing.result(15)
    if action == "refresh":
        assert sorted([refreshed.status_code, competed.status_code]) == [200, 401]
        assert_revoked(migrated, sid, "refresh_reuse")
    elif action == "logout":
        assert competed.status_code == 204 and refreshed.status_code in (200, 401)
        assert_revoked(migrated, sid, "logout")
    elif competed.status_code == 204:
        assert refreshed.status_code == 401
        assert_revoked(migrated, sid, "logout_all")
    else:
        # A refresh that commits first consumes the cookie presented for logout-all.
        assert competed.status_code == 401 and "set-cookie" not in competed.headers
        assert refreshed.status_code == 200
        finished = post(
            browser,
            "logout-all",
            {"expected_session_id": sid},
            cookie=secret(refreshed),
            bearer=refreshed.json()["access_token"],
        )
        assert finished.status_code == 204
        assert_revoked(migrated, sid, "logout_all")


@pytest.mark.parametrize("expires_after_wait", [False, True])
def test_cookie_refresh_rechecks_binding_and_expiry_after_lock_wait(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
    expires_after_wait: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sid, _, raw = sign_in(browser, account)
    sibling, _, _ = sign_in(browser, account)
    waiting = Event()
    clock = datetime.now(UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromtimestamp(clock.timestamp(), tz)

    def observed_lock(db: Session, uid: UUID) -> User | None:
        waiting.set()
        return lock_user(db, uid)

    monkeypatch.setattr(auth, "datetime", Clock)
    monkeypatch.setattr(auth, "lock_user", observed_lock)
    with ThreadPoolExecutor(1) as executor, Session(migrated) as blocker:
        lock_user(blocker, account[0])
        pending = executor.submit(
            post,
            browser,
            "refresh",
            {"expected_session_id": sibling},
            cookie=raw,
        )
        try:
            assert waiting.wait(10)
            assert not pending.done()
            if expires_after_wait:
                clock = blocker.get_one(AuthSession, UUID(sid)).expires_at
        finally:
            blocker.rollback()
        response = pending.result(15)
    assert response.status_code == (401 if expires_after_wait else 409)
    assert ("set-cookie" in response.headers) == expires_after_wait
    with Session(migrated) as db:
        token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == digest(raw)))
        assert token is not None and token.used_at is None and token.revoked_at is None


@pytest.mark.parametrize("actually_committed", [False, True])
def test_commit_disconnect_never_sends_or_clears_cookie(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
    actually_committed: bool,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sid, _, raw = sign_in(browser, account)
    commit = Session.commit
    calls = 0

    def interrupted(db: Session) -> None:
        nonlocal calls
        calls += 1
        if actually_committed:
            commit(db)
        raise psycopg.OperationalError(raw)

    with monkeypatch.context() as patched:
        patched.setattr(Session, "commit", interrupted)
        response = post(browser, "refresh", {}, cookie=raw)
    assert response.status_code == 503 and "set-cookie" not in response.headers
    assert raw not in response.text + caplog.text
    assert calls == 1
    with Session(migrated) as db:
        token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == digest(raw)))
        assert token is not None
        assert (token.used_at is not None) == actually_committed
    if actually_committed:
        assert post(browser, "refresh", {}, cookie=raw).status_code == 401
        assert_revoked(migrated, sid, "refresh_reuse")
    else:
        assert post(browser, "refresh", {}, cookie=raw).status_code == 200


def test_pre_auth_rejections_do_not_create_or_modify_sessions(
    browser: TestClient,
    migrated: Engine,
    account: tuple[UUID, str, str],
) -> None:
    sid, _, raw = sign_in(browser, account)
    for action, payload in (
        ("login", {"email": account[1], "password": account[2]}),
        ("refresh", {}),
        ("logout", {"expected_session_id": sid}),
        ("logout-all", {"expected_session_id": sid}),
    ):
        rejection = browser.post(
            f"{BROWSER}/{action}",
            json=payload,
            headers=HEADERS | {"Origin": "https://bad.test"},
        )
        assert rejection.status_code == 403 and "set-cookie" not in rejection.headers
    with Session(migrated) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuthSession)
                .where(AuthSession.user_id == account[0])
            )
            == 1
        )
        session = db.get_one(AuthSession, UUID(sid))
        token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == digest(raw)))
        assert session.revoked_at is None and token is not None and token.used_at is None
