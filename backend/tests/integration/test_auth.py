import secrets
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session

from app.core.config import ROOT, Settings
from app.core.security import AuthError, AuthSettings, decode, digest, passwords
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.main import create_app
from app.models import (
    AuthSession,
    Organization,
    OrganizationMembership,
    RefreshToken,
    StoreMembership,
    User,
)
from app.repositories.auth import lock_user
from app.services import auth
from app.services.authorization import Forbidden, ScopeHidden, authorize, profile
from scripts.bootstrap_admin import bootstrap
from tests.integration.test_core_schema import catalog_for

pytestmark = pytest.mark.integration


@pytest.fixture
def migrated(test_engine: Engine, database_configuration: DatabaseTestSettings) -> Engine:
    with test_engine.begin() as c:
        cfg = Config(str(ROOT / "backend/alembic.ini"))
        cfg.attributes.update(connection=c, test_configuration=database_configuration)
        command.upgrade(cfg, "head")
    return test_engine


@pytest.fixture
def account(
    migrated: Engine, database_configuration: DatabaseTestSettings
) -> Iterator[tuple[UUID, str, str]]:
    password = secrets.token_urlsafe(24)
    email = f"{uuid4()}@example.test"
    with Session(migrated) as db:
        u = User(email=email, password_hash=passwords.hash(password), full_name="Synthetic")
        db.add(u)
        db.flush()
        uid = u.id
        db.commit()
    try:
        yield uid, email, password
    finally:
        with Session(migrated) as db:
            verify_test_connection(db.connection(), database_configuration, Settings())
            ids = select(AuthSession.id).where(AuthSession.user_id == uid)
            db.execute(delete(RefreshToken).where(RefreshToken.session_id.in_(ids)))
            db.execute(delete(AuthSession).where(AuthSession.user_id == uid))
            db.execute(delete(User).where(User.id == uid))
            db.commit()


def test_api_lifecycle(
    account: tuple[UUID, str, str],
    database_configuration: DatabaseTestSettings,
    migrated: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    uid, email, pw = account
    cfg = AuthSettings()
    with TestClient(
        create_app(database_configuration.application_settings(Settings()), cfg)
    ) as client:
        base = "/api/v1/auth/"
        for bad_email, bad_pw in [(email, "incorrect"), ("unknown@example.test", pw)]:
            response = client.post(base + "login", json=dict(email=bad_email, password=bad_pw))
            assert response.status_code == 401
            assert response.json()["detail"] == {
                "code": "unauthenticated",
                "message": "Invalid credentials",
            }
            assert pw not in response.text + caplog.text
        pair = client.post(base + "login", json=dict(email=email.upper(), password=pw))
        assert pair.status_code == 200 and pair.headers["cache-control"] == "no-store"
        tokens = pair.json()
        bearer = {"Authorization": "Bearer " + tokens["access_token"]}
        me = client.get(base + "me", headers=bearer)
        assert me.headers["cache-control"] == "no-store"
        assert me.json() == dict(
            id=str(uid), email=email, full_name="Synthetic", organizations=[], stores=[]
        )
        for route in ["logout", "logout-all"]:
            extra = client.post(base + "login", json=dict(email=email, password=pw)).json()
            header = {"Authorization": "Bearer " + extra["access_token"]}
            logged_out = client.post(base + route, headers=header)
            assert logged_out.status_code == 204
            assert logged_out.headers["cache-control"] == "no-store"
            assert client.get(base + "me", headers=header).status_code == 401
        tokens = client.post(base + "login", json=dict(email=email, password=pw)).json()
        bearer = {"Authorization": "Bearer " + tokens["access_token"]}
        raw = tokens["refresh_token"]
        rotated = client.post(base + "refresh", json=dict(refresh_token=raw))
        assert rotated.status_code == 200 and rotated.json()["refresh_token"] != raw
        replay = client.post(base + "refresh", json=dict(refresh_token=raw))
        assert replay.status_code == 401
        assert raw not in replay.text + caplog.text
        assert client.get(base + "me", headers=bearer).status_code == 401
        assert (
            client.post(
                base + "refresh", json=dict(refresh_token=rotated.json()["refresh_token"])
            ).status_code
            == 401
        )
        with Session(migrated) as db:
            encoded = db.get_one(User, uid).password_hash
        for value in [
            pw,
            raw,
            tokens["access_token"],
            cfg.jwt_secret.get_secret_value(),
            encoded,
            digest(raw).hex(),
        ]:
            validation = client.post(
                base + "login", json=dict(email=email, password=pw, unexpected=value)
            )
            assert validation.status_code == 422
            assert value not in validation.text + caplog.text
        with Session(migrated) as db:
            db.execute(update(User).where(User.id == uid).values(is_active=False))
            db.commit()
        assert client.post(base + "login", json=dict(email=email, password=pw)).status_code == 401


def test_refresh_concurrency(migrated: Engine, account: tuple[UUID, str, str]) -> None:
    _, email, pw = account
    cfg = AuthSettings()
    with Session(migrated) as db:
        pair = auth.login(db, cfg, email, pw)
    barrier = Barrier(2)

    def rotate() -> bool:
        with Session(migrated) as db:
            barrier.wait(timeout=10)
            try:
                auth.rotate(db, cfg, pair.refresh_token)
                return True
            except AuthError:
                return False

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(rotate) for _ in range(2)]
        assert sorted(f.result(15) for f in futures) == [False, True]
    with Session(migrated) as db:
        sid = decode(cfg, pair.access_token)[1]
        assert db.get_one(AuthSession, sid).revocation_reason == "refresh_reuse"


def test_rotation_rollback(migrated: Engine, account: tuple[UUID, str, str]) -> None:
    _, email, pw = account
    cfg = AuthSettings()
    with Session(migrated) as db:
        pair = auth.login(db, cfg, email, pw)
    with (
        pytest.raises(RuntimeError),
        Session(migrated) as db,
        patch("app.services.auth.mint", side_effect=RuntimeError),
    ):
        auth.rotate(db, cfg, pair.refresh_token)
    with Session(migrated) as db:
        assert auth.rotate(db, cfg, pair.refresh_token).refresh_token != pair.refresh_token


@pytest.mark.parametrize("action", ["logout", "expire", "revoke_token", "expire_token", "elapse"])
def test_refresh_waits_for_logout_or_expiry(
    action: str, migrated: Engine, account: tuple[UUID, str, str]
) -> None:
    uid, email, pw = account
    cfg = (
        AuthSettings(access_ttl_seconds=1, session_ttl_seconds=2)
        if action == "elapse"
        else AuthSettings()
    )
    with Session(migrated) as db:
        pair = auth.login(db, cfg, email, pw)
    sid = pair.session_id
    with Session(migrated) as db:
        deadline = db.get_one(AuthSession, sid).expires_at
    entered = Event()
    original = lock_user

    def waiting_lock(db: Session, user_id: UUID) -> User | None:
        entered.set()
        return original(db, user_id)

    def refresh() -> None:
        with Session(migrated) as db:
            auth.rotate(db, cfg, pair.refresh_token)

    clock = deadline - timedelta(microseconds=1)
    with ThreadPoolExecutor(1) as pool, Session(migrated) as blocker:
        original(blocker, uid)
        with (
            patch("app.services.auth.lock_user", side_effect=waiting_lock),
            patch("app.services.auth.datetime", wraps=datetime) as checked_clock,
        ):
            if action == "elapse":
                checked_clock.now.side_effect = lambda _: clock
            future = pool.submit(refresh)
            assert entered.wait(10)
            if action == "elapse":
                # Advance across the expiry boundary while the user lock is held.
                clock = deadline
                blocker.commit()
            elif action == "logout":
                auth.logout(blocker, cfg, pair.access_token, all_sessions=False)
            else:
                past = datetime.now(UTC) - timedelta(seconds=1)
                if action == "expire":
                    blocker.execute(
                        update(AuthSession)
                        .where(AuthSession.id == sid)
                        .values(
                            created_at=past - timedelta(seconds=2),
                            last_used_at=past - timedelta(seconds=1),
                            expires_at=past,
                        )
                    )
                elif action == "expire_token":
                    blocker.execute(
                        update(RefreshToken)
                        .where(RefreshToken.session_id == sid)
                        .values(created_at=past - timedelta(seconds=1), expires_at=past)
                    )
                else:
                    blocker.execute(
                        update(RefreshToken)
                        .where(RefreshToken.session_id == sid)
                        .values(revoked_at=datetime.now(UTC))
                    )
                blocker.commit()
            with pytest.raises(AuthError):
                future.result(15)


def test_login_ordered_after_logout_all(migrated: Engine, account: tuple[UUID, str, str]) -> None:
    uid, email, pw = account
    cfg = AuthSettings()
    with Session(migrated) as db:
        old = [auth.login(db, cfg, email, pw) for _ in range(2)]
    entered = Event()
    original = lock_user

    def waiting_lock(db: Session, user_id: UUID) -> User | None:
        entered.set()
        return original(db, user_id)

    def login() -> str:
        with Session(migrated) as db:
            return auth.login(db, cfg, email, pw).access_token

    with ThreadPoolExecutor(1) as pool, Session(migrated) as blocker:
        original(blocker, uid)
        with patch("app.services.auth.lock_user", side_effect=waiting_lock):
            future = pool.submit(login)
            assert entered.wait(10)
            auth.logout(blocker, cfg, old[0].access_token, all_sessions=True)
            new = future.result(15)
    with Session(migrated) as db:
        for pair in old:
            with pytest.raises(AuthError):
                auth.authenticated(db, cfg, pair.access_token)
        assert auth.authenticated(db, cfg, new)[0].id == uid


def test_live_scopes_and_profile(migrated: Engine) -> None:
    with (
        migrated.connect() as c,
        c.begin() as tx,
        Session(c, join_transaction_mode="create_savepoint") as db,
    ):
        a, b = catalog_for(db), catalog_for(db)
        cfg = AuthSettings()
        password = secrets.token_urlsafe(16)
        a.user.password_hash = passwords.hash(password)
        db.commit()
        token = auth.login(db, cfg, a.user.email, password).access_token
        u = auth.authenticated(db, cfg, token)[0]
        own, branch = a.organization.id, a.store.id
        authorize(db, u, own, "org.read")
        authorize(db, u, own, "org.catalog.read")
        with pytest.raises(Forbidden):
            authorize(db, u, own, "org.catalog.write")
        authorize(db, u, own, "store.inventory.receive", branch)
        with pytest.raises(Forbidden):
            authorize(db, u, own, "store.inventory.adjust", branch)
        with pytest.raises(ScopeHidden):
            authorize(db, u, own, "store.read", b.store.id)
        with pytest.raises(ScopeHidden):
            authorize(db, u, b.organization.id, "org.read")
        member = db.get_one(OrganizationMembership, (own, u.id))
        member.role = "analyst"
        db.flush()
        authorize(db, u, own, "org.analytics.read")
        grant = db.get_one(StoreMembership, (branch, u.id))
        for role, permitted, denied in (
            ("inventory_staff", "store.waste.record", "store.inventory.adjust"),
            ("analyst", "store.analytics.read", "store.inventory.receive"),
            ("store_manager", "store.inventory.adjust", "store.unknown"),
        ):
            grant.role = role
            db.flush()
            authorize(db, u, own, permitted, branch)
            with pytest.raises(Forbidden):
                authorize(db, u, own, denied, branch)
            view = profile(db, u)
            assert [(x.store_id, x.organization_id, x.role) for x in view.stores] == [
                (branch, own, role)
            ]
            assert [(x.organization_id, x.role) for x in view.organizations] == [(own, "analyst")]
        db.delete(grant)
        db.flush()
        with pytest.raises(ScopeHidden):
            authorize(db, u, own, "store.read", branch)
        member.role = "member"
        db.flush()
        with pytest.raises(ScopeHidden):
            authorize(db, u, own, "store.read", branch)
        member.role = "organization_admin"
        db.flush()
        authorize(db, auth.authenticated(db, cfg, token)[0], own, "store.manage", branch)
        with pytest.raises(Forbidden):
            authorize(db, u, own, "store.undefined", branch)
        assert profile(db, u).stores == []
        a.store.is_active = False
        db.flush()
        with pytest.raises(ScopeHidden):
            authorize(db, u, own, "store.read", branch)
        a.organization.is_active = False
        db.flush()
        with pytest.raises(ScopeHidden):
            authorize(db, u, own, "org.read")
        assert profile(db, u).organizations == []
        a.user.is_active = False
        db.flush()
        with pytest.raises(AuthError):
            auth.authenticated(db, cfg, token)
        db.close()
        tx.rollback()


def test_bootstrap(migrated: Engine) -> None:
    with migrated.connect() as c, c.begin() as tx:
        args = dict(
            organization="Synthetic",
            business_type="other",
            currency="USD",
            email="BOOTSTRAP@example.test",
            name="Operator",
            password=secrets.token_urlsafe(24),
        )
        with Session(c, join_transaction_mode="create_savepoint") as db:
            bootstrap(db, **args)
            with pytest.raises(ValueError, match="empty installation"):
                bootstrap(db, **args)
            user = db.scalars(select(User).where(User.email == "bootstrap@example.test")).one()
            assert passwords.verify(args["password"], user.password_hash)
            assert (
                db.scalars(
                    select(OrganizationMembership.role).where(
                        OrganizationMembership.user_id == user.id
                    )
                ).one()
                == "organization_admin"
            )
        tx.rollback()


def test_bootstrap_concurrent_guard(
    migrated: Engine, database_configuration: DatabaseTestSettings
) -> None:
    args = dict(
        organization=f"Bootstrap {uuid4()}",
        business_type="other",
        currency="USD",
        email=f"{uuid4()}@example.test",
        name="Synthetic operator",
        password=secrets.token_urlsafe(24),
    )
    barrier = Barrier(2)

    def attempt() -> bool:
        with Session(migrated) as db:
            barrier.wait(timeout=10)
            try:
                bootstrap(db, **args)
                return True
            except ValueError:
                return False

    with ThreadPoolExecutor(2) as pool:
        outcomes = sorted(
            future.result(20) for future in [pool.submit(attempt), pool.submit(attempt)]
        )
    assert outcomes == [False, True]
    with Session(migrated) as db:
        verify_test_connection(db.connection(), database_configuration, Settings())
        user = db.scalars(select(User).where(User.email == args["email"])).one()
        org = db.scalars(
            select(Organization.id)
            .join(OrganizationMembership)
            .where(OrganizationMembership.user_id == user.id)
        ).one()
        db.execute(delete(OrganizationMembership).where(OrganizationMembership.user_id == user.id))
        db.execute(delete(User).where(User.id == user.id))
        db.execute(delete(Organization).where(Organization.id == org))
        db.commit()
