from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from app.core.config import ROOT, Settings
from app.core.security import AuthSettings, issue
from app.db.session import build_session_factory
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.main import create_app
from app.models import (
    AuthSession,
    Category,
    Organization,
    OrganizationMembership,
    Product,
    Store,
    StoreMembership,
    StoreProduct,
    User,
)
from app.repositories import catalogue as queries
from app.repositories import organizations as org_queries
from app.repositories.auth import lock_user
from app.services import catalogue_access
from app.services import organizations as org_service
from app.services.catalogue_access import apply_patch

pytestmark = pytest.mark.integration


@dataclass
class Tenant:
    client: TestClient
    engine: Engine
    org_id: UUID
    other_org_id: UUID
    store_id: UUID
    other_store_id: UUID
    category_id: UUID
    other_category_id: UUID
    sessions: dict[str, UUID]
    users: dict[str, UUID]
    tokens: dict[str, str] = field(repr=False)

    @property
    def path(self) -> str:
        return f"/api/v1/organizations/{self.org_id}"

    @property
    def store_path(self) -> str:
        return f"{self.path}/stores/{self.store_id}"

    def headers(self, role: str = "admin") -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[role]}"}

    def request(
        self, method: str, path: str, *, role: str = "admin", body: object = None
    ) -> Response:
        return cast(
            Response, self.client.request(method, path, headers=self.headers(role), json=body)
        )

    def product_body(self, sku: str = "YOG-1") -> dict[str, Any]:
        return {
            "category_id": str(self.category_id),
            "sku": sku,
            "name": "Cold Yogurt",
            "unit_of_measure": "each",
            "is_perishable": True,
            "description": "Original",
        }

    def product(self, sku: str = "YOG-1") -> str:
        response = self.request("POST", f"{self.path}/products", body=self.product_body(sku))
        assert response.status_code == 201, response.json()
        return str(response.json()["id"])

    def listing_body(self, product_id: str) -> dict[str, str]:
        return {
            "product_id": product_id,
            "selling_price": "12.3401",
            "reorder_point": "10.125",
            "safety_stock": "2.001",
            "max_stock": "20",
        }

    def listing(self, product_id: str) -> str:
        response = self.request(
            "POST", f"{self.store_path}/products", body=self.listing_body(product_id)
        )
        assert response.status_code == 201, response.json()
        return str(response.json()["id"])


@pytest.fixture
def tenant(test_engine: Engine, database_configuration: DatabaseTestSettings) -> Iterator[Tenant]:
    with test_engine.begin() as connection:
        config = Config(str(ROOT / "backend/alembic.ini"))
        config.attributes.update(connection=connection, test_configuration=database_configuration)
        command.upgrade(config, "head")

    auth = AuthSettings()
    now = datetime.now(UTC)
    tokens, users, sessions = {}, {}, {}
    with Session(test_engine) as db:
        org = Organization(
            id=uuid4(), name="Alpha Markets", business_type="supermarket", currency_code="LKR"
        )
        other_org = Organization(
            id=uuid4(), name="Beta Markets", business_type="grocery_store", currency_code="USD"
        )
        db.add_all([org, other_org])
        db.flush()
        org_ids = [org.id, other_org.id]
        store = Store(
            id=uuid4(),
            organization_id=org.id,
            name="City Centre",
            code="CC",
            timezone="Asia/Colombo",
        )
        other_store = Store(
            id=uuid4(), organization_id=org.id, name="Harbour", code="HB", timezone="UTC"
        )
        category = Category(id=uuid4(), organization_id=org.id, name="Chilled")
        other_category = Category(id=uuid4(), organization_id=other_org.id, name="Other tenant")
        db.add_all([store, other_store, category, other_category])
        db.flush()
        store_id, other_store_id, category_id, other_category_id = (
            store.id,
            other_store.id,
            category.id,
            other_category.id,
        )
        for label, org_role, store_role in (
            ("admin", "organization_admin", None),
            ("second_admin", "organization_admin", None),
            ("other_admin", "organization_admin", None),
            ("member", "member", None),
            ("org_analyst", "analyst", None),
            ("manager", "member", "store_manager"),
            ("staff", "member", "inventory_staff"),
            ("analyst", "member", "analyst"),
        ):
            org_id = other_org.id if label == "other_admin" else org.id
            uid, sid = uuid4(), uuid4()
            users[label], sessions[label] = uid, sid
            db.add(
                User(id=uid, full_name=label, email=f"{uid}@example.test", password_hash="unused")
            )
            db.flush()
            db.add_all(
                [
                    OrganizationMembership(organization_id=org_id, user_id=uid, role=org_role),
                    AuthSession(
                        id=sid,
                        user_id=uid,
                        created_at=now - timedelta(minutes=1),
                        expires_at=now + timedelta(hours=1),
                    ),
                ]
            )
            db.flush()
            if store_role is not None:
                db.add(
                    StoreMembership(
                        organization_id=org_id, store_id=store_id, user_id=uid, role=store_role
                    )
                )
            tokens[label] = issue(auth, uid, sid, now, now + timedelta(hours=1))[0]
        db.commit()

    application = create_app(
        database_configuration.application_settings(Settings()), auth_settings=auth
    )
    try:
        with TestClient(application, raise_server_exceptions=True) as client:
            application.state.session_factory = build_session_factory(test_engine)
            yield Tenant(
                client,
                test_engine,
                org_ids[0],
                org_ids[1],
                store_id,
                other_store_id,
                category_id,
                other_category_id,
                sessions,
                users,
                tokens,
            )
    finally:
        with Session(test_engine) as db:
            verify_test_connection(db.connection(), database_configuration, Settings())
            user_ids = list(users.values())
            for domain in (
                StoreProduct,
                Product,
                Category,
                StoreMembership,
                Store,
                OrganizationMembership,
            ):
                db.execute(delete(domain).where(domain.organization_id.in_(org_ids)))
            db.execute(delete(AuthSession).where(AuthSession.user_id.in_(user_ids)))
            db.execute(delete(User).where(User.id.in_(user_ids)))
            db.execute(delete(Organization).where(Organization.id.in_(org_ids)))
            db.commit()


def test_organization_and_store_permissions_and_updates(tenant: Tenant) -> None:
    request = tenant.request
    list_path = f"{tenant.path}/stores"
    results = request("GET", "/api/v1/organizations", role="member").json()
    assert results["total"] == 1
    assert results["items"][0]["id"] == str(tenant.org_id)
    assert request("GET", tenant.path, role="other_admin").status_code == 404
    assert request("PATCH", tenant.path, role="member", body={"name": "Other"}).status_code == 403
    updated = request("PATCH", tenant.path, body={"name": " Market ", "business_type": "bakery"})
    assert updated.status_code == 200
    assert updated.json()["name"] == "Market"
    assert request("PATCH", tenant.path, body={"currency_code": "USD"}).status_code == 422
    assert request("PATCH", tenant.path, body={"business_type": "pharmacy"}).status_code == 422

    assert request("GET", list_path).json()["total"] == 2
    for role in ("member", "org_analyst"):
        assert request("GET", list_path, role=role).json()["total"] == 0
        assert request("GET", tenant.store_path, role=role).status_code == 404
    assert request("GET", list_path, role="manager").json()["total"] == 1
    assert request("GET", f"{list_path}/{tenant.other_store_id}", role="manager").status_code == 404
    new_store = {"name": "Airport", "code": " ap ", "timezone": "Asia/Colombo"}
    assert request("POST", list_path, role="manager", body=new_store).status_code == 403
    assert request("POST", list_path, body=new_store | {"timezone": "bad/zone"}).status_code == 422
    response = request("POST", list_path, body=new_store)
    assert response.status_code == 201
    assert response.headers["location"] == f"{list_path}/{response.json()['id']}"
    assert response.json()["code"] == "AP"
    assert (
        request("POST", list_path, body=new_store).json()["detail"]["code"]
        == "duplicate_store_code"
    )
    assert request("PATCH", tenant.store_path, role="staff", body={"name": "No"}).status_code == 403
    assert (
        request("PATCH", tenant.store_path, role="manager", body={"address": "10 Lane"}).status_code
        == 200
    )
    assert request("PATCH", tenant.store_path, body={"timezone": "UTC"}).status_code == 422
    assert request("POST", f"{tenant.store_path}/deactivate", role="manager").status_code == 403
    assert request("POST", f"{tenant.store_path}/deactivate").content == b""
    assert request("GET", tenant.store_path).status_code == 404
    assert request("GET", f"{tenant.store_path}?include_inactive=true").json()["is_active"] is False
    assert (
        request("GET", f"{tenant.store_path}?include_inactive=true", role="staff").status_code
        == 403
    )
    assert request("GET", f"{list_path}?status=inactive", role="analyst").status_code == 403
    assert request("GET", f"{list_path}?status=inactive").json()["total"] == 1
    assert request("POST", f"{tenant.store_path}/deactivate").status_code == 204


def test_catalogue_lifecycle_and_visibility(tenant: Tenant) -> None:
    request = tenant.request
    categories = f"{tenant.path}/categories"
    products = f"{tenant.path}/products"
    assert request("GET", categories, role="member").json()["total"] == 1
    assert request("GET", categories, role="org_analyst").status_code == 200
    assert request("POST", categories, body={"name": "Dry"}, role="member").status_code == 403
    assert (
        request("POST", categories, body={"name": "Chilled"}).json()["detail"]["code"]
        == "duplicate_category_name"
    )
    response = request(
        "POST", categories, body={"name": "chilled", "description": "Different case"}
    )
    assert response.status_code == 201
    new_category = response.headers["location"]
    assert request("PATCH", new_category, body={"description": None}).json()["description"] is None
    assert request("POST", f"{new_category}/deactivate").status_code == 204
    assert request("GET", new_category).status_code == 404
    assert request("GET", f"{new_category}?include_inactive=true", role="member").status_code == 200
    assert (
        request(
            "POST",
            products,
            body=tenant.product_body() | {"category_id": new_category.rsplit("/", 1)[-1]},
        ).status_code
        == 409
    )
    assert (
        request(
            "POST",
            products,
            body=tenant.product_body() | {"category_id": str(tenant.other_category_id)},
        ).status_code
        == 404
    )

    product = tenant.product()
    detail = f"{products}/{product}"
    assert (
        request("POST", products, body=tenant.product_body(" yog-1 ")).json()["detail"]["code"]
        == "duplicate_sku"
    )
    assert request("GET", detail, role="member").json()["sku"] == "YOG-1"
    assert request("PATCH", detail, role="member", body={"name": "No"}).status_code == 403
    assert (
        request("PATCH", detail, body={"name": "Cold Yogurt 2"}).json()["description"] == "Original"
    )
    assert (
        request("PATCH", detail, body={"description": None, "default_shelf_life_days": 2}).json()[
            "description"
        ]
        is None
    )
    assert (
        request("PATCH", detail, body={"organization_id": str(tenant.other_org_id)}).status_code
        == 422
    )
    assert request("PATCH", detail, body={"sku": "IMMUTABLE"}).status_code == 422
    assert (
        request("POST", f"{categories}/{tenant.category_id}/deactivate").json()["detail"]["code"]
        == "category_in_use"
    )
    assert request("POST", f"{detail}/deactivate").status_code == 204
    assert request("GET", detail).status_code == 404
    assert request("GET", f"{detail}?include_inactive=true").status_code == 200
    assert request("POST", f"{categories}/{tenant.category_id}/deactivate").status_code == 204
    assert request("GET", f"{detail}?include_inactive=true").status_code == 404


def test_listings_decimal_roles_and_effective_availability(tenant: Tenant) -> None:
    request = tenant.request
    path = f"{tenant.store_path}/products"
    product = tenant.product()
    listing_body = tenant.listing_body(product)
    assert request("POST", path, role="staff", body=listing_body).status_code == 403
    response = request("POST", path, role="manager", body=listing_body)
    assert response.status_code == 201
    assert response.json()["selling_price"] == "12.3401"
    assert response.json()["reorder_point"] == "10.125"
    assert response.json()["max_stock"] == "20.000"
    listing_id = response.json()["id"]
    detail = response.headers["location"]
    for role in ("staff", "analyst"):
        assert request("GET", detail, role=role).json()["id"] == listing_id
        assert (
            request("PATCH", detail, role=role, body={"selling_price": "8.5000"}).status_code == 403
        )
    assert request("GET", detail, role="org_analyst").status_code == 404
    assert (
        request(
            "GET", f"{tenant.path}/stores/{tenant.other_store_id}/products/{listing_id}"
        ).status_code
        == 404
    )
    foreign = request(
        "POST",
        f"/api/v1/organizations/{tenant.other_org_id}/products",
        role="other_admin",
        body=tenant.product_body() | {"category_id": str(tenant.other_category_id)},
    )
    assert foreign.status_code == 201
    assert request("POST", path, body=tenant.listing_body(foreign.json()["id"])).status_code == 404
    assert request("PATCH", detail, body={"product_id": foreign.json()["id"]}).status_code == 422
    assert (
        request("PATCH", detail, body={"reorder_point": "21.000", "selling_price": "1"}).status_code
        == 422
    )
    assert request("GET", detail).json()["selling_price"] == "12.3401"
    assert (
        request("PATCH", detail, body={"max_stock": None, "reorder_point": "21.001"}).json()[
            "reorder_point"
        ]
        == "21.001"
    )
    assert request("POST", f"{detail}/deactivate", role="manager").status_code == 204
    assert request("POST", f"{detail}/deactivate").status_code == 204
    assert request("GET", detail).status_code == 404
    assert request("GET", f"{detail}?include_inactive=true").json()["is_active"] is False
    assert request("POST", path, body=listing_body).json()["detail"]["code"] == "duplicate_listing"
    for _ in range(2):
        result = request("POST", f"{detail}/reactivate", role="manager")
        assert result.status_code == 200
        assert result.json()["id"] == listing_id and result.json()["is_active"]
    retire = f"{tenant.path}/products/{product}/deactivate"
    assert request("POST", retire).json()["detail"]["code"] == "product_in_use"
    assert request("POST", f"{tenant.store_path}/deactivate").status_code == 204
    assert request("GET", f"{path}?status=all").status_code == 404
    assert request("POST", path, body=listing_body).status_code == 404
    assert request("POST", f"{detail}/reactivate").status_code == 404
    assert request("POST", retire).status_code == 204
    with Session(tenant.engine) as db:
        row = db.get(StoreProduct, UUID(listing_id))
        assert row is not None and row.is_active and row.max_stock is None
        assert str(row.reorder_point) == "21.001"
    active_store_listing = f"{tenant.path}/stores/{tenant.other_store_id}/products"
    assert (
        request("POST", active_store_listing, body=listing_body).json()["detail"]["code"]
        == "inactive_product"
    )


def test_pagination_literal_search_and_sanitized_validation(tenant: Tenant) -> None:
    path = f"{tenant.path}/categories"
    for name in ("Tie", "tie", "50%_off"):
        assert tenant.request("POST", path, body={"name": name}).status_code == 201
    assert tenant.request("GET", f"{path}?q=%25_").json()["total"] == 1
    assert tenant.request("GET", f"{path}?q=%25_&offset=100").json() == {
        "items": [],
        "total": 1,
        "limit": 20,
        "offset": 100,
    }
    result = tenant.request("GET", f"{path}?q=TIE&sort=name&limit=1")
    assert result.json()["total"] == 2
    next_page = tenant.request("GET", f"{path}?q=tie&limit=1&offset=1").json()
    assert result.json()["items"][0]["id"] < next_page["items"][0]["id"]
    assert set(result.json()["items"][0]) == {
        "id",
        "is_active",
        "created_at",
        "updated_at",
        "organization_id",
        "name",
        "description",
    }
    for query in (
        "sort=bad-secret",
        "limit=0",
        "limit=101",
        "limit=2&limit=3",
        "q=a&q=b",
        "sort=name&sort=created_at",
        "offset=-1",
        "organization_id=bad-secret",
        f"q={'s' * 201}",
    ):
        response = tenant.request("GET", f"{path}?{query}")
        assert response.status_code == 422, query
        assert "bad-secret" not in response.text
        assert set(response.json()["detail"]) == {"code", "message"}
    assert tenant.request("GET", f"{path}?q={'s' * 200}").status_code == 200
    assert tenant.request("GET", f"{path}?status=all", role="other_admin").status_code == 404
    assert tenant.client.get(path).status_code == 401


def test_concurrent_duplicate_writes(tenant: Tenant) -> None:
    product = tenant.product()

    def create(role: str, path: str, body: dict[str, str], start: Barrier) -> int:
        start.wait(timeout=10)
        return tenant.request("POST", path, body=body, role=role).status_code

    for path, body, other_role in (
        (f"{tenant.path}/categories", {"name": "Same category"}, "second_admin"),
        (f"{tenant.store_path}/products", tenant.listing_body(product), "manager"),
    ):
        start = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(create, "admin", path, body, start)
            second = workers.submit(create, other_role, path, body, start)
            assert sorted([first.result(timeout=15), second.result(timeout=15)]) == [201, 409]


def test_product_deactivate_and_listing_reactivate_serialize(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    product = tenant.product()
    detail = f"{tenant.store_path}/products/{tenant.listing(product)}"
    assert tenant.request("POST", f"{detail}/deactivate").status_code == 204
    retire = f"{tenant.path}/products/{product}/deactivate"
    entered, competing, release = Event(), Event(), Event()
    original_check = queries.product_has_active_listings
    original_scope = org_queries.organization

    def block_check(db: Session, org_id: UUID, product_id: UUID) -> bool:
        entered.set()
        assert release.wait(timeout=10)
        return original_check(db, org_id, product_id)

    def observe_lock(db: Session, org_id: UUID, *, lock: bool = False) -> Organization | None:
        if entered.is_set() and lock:
            competing.set()
        return original_scope(db, org_id, lock=lock)

    monkeypatch.setattr(queries, "product_has_active_listings", block_check)
    monkeypatch.setattr(org_queries, "organization", observe_lock)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(tenant.request, "POST", retire)
        try:
            assert entered.wait(timeout=10)
            second = workers.submit(tenant.request, "POST", f"{detail}/reactivate", role="manager")
            assert competing.wait(timeout=10)
            assert not second.done()
        finally:
            release.set()
        assert first.result(timeout=15).status_code == 204
        assert second.result(timeout=15).status_code == 404


def test_category_deactivation_serializes_with_dependent_creation(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, competing, release = Event(), Event(), Event()
    original_check = queries.category_has_active_products
    original_scope = org_queries.organization

    def block_check(db: Session, org_id: UUID, category_id: UUID) -> bool:
        entered.set()
        assert release.wait(timeout=10)
        return original_check(db, org_id, category_id)

    def observe_lock(db: Session, org_id: UUID, *, lock: bool = False) -> Organization | None:
        if entered.is_set() and lock:
            competing.set()
        return original_scope(db, org_id, lock=lock)

    monkeypatch.setattr(queries, "category_has_active_products", block_check)
    monkeypatch.setattr(org_queries, "organization", observe_lock)
    with ThreadPoolExecutor(max_workers=2) as workers:
        retire = workers.submit(
            tenant.request, "POST", f"{tenant.path}/categories/{tenant.category_id}/deactivate"
        )
        try:
            assert entered.wait(timeout=10)
            create = workers.submit(
                tenant.request,
                "POST",
                f"{tenant.path}/products",
                role="second_admin",
                body=tenant.product_body(),
            )
            assert competing.wait(timeout=10)
            assert not create.done()
        finally:
            release.set()
        assert retire.result(timeout=15).status_code == 204
        assert create.result(timeout=15).status_code == 409


def test_membership_role_change_while_mutation_waits(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = Event()
    original = org_queries.store_membership

    def observe(
        db: Session, org_id: UUID, store_id: UUID, user_id: UUID, *, lock: bool = False
    ) -> str | None:
        if lock:
            entered.set()
        return original(db, org_id, store_id, user_id, lock=lock)

    monkeypatch.setattr(org_queries, "store_membership", observe)
    with ThreadPoolExecutor(max_workers=1) as workers, Session(tenant.engine) as blocker:
        membership = blocker.get(StoreMembership, (tenant.store_id, tenant.users["manager"]))
        assert membership is not None
        membership.role = "inventory_staff"
        blocker.flush()
        pending = workers.submit(
            tenant.request, "PATCH", tenant.store_path, role="manager", body={"name": "Denied"}
        )
        assert entered.wait(timeout=10)
        assert not pending.done()
        blocker.commit()
        assert pending.result(timeout=15).status_code == 403
    assert tenant.request("GET", tenant.store_path, role="manager").json()["name"] == "City Centre"


@pytest.mark.parametrize("session_change", ["revoke", "expire"])
def test_session_change_while_mutation_waits(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch, session_change: str
) -> None:
    entered = Event()

    def observe(db: Session, uid: UUID) -> User | None:
        entered.set()
        return lock_user(db, uid)

    monkeypatch.setattr(catalogue_access, "lock_user", observe)
    with ThreadPoolExecutor(max_workers=1) as workers, Session(tenant.engine) as blocker:
        assert blocker.get(User, tenant.users["admin"], with_for_update=True) is not None
        record = blocker.get(AuthSession, tenant.sessions["admin"], with_for_update=True)
        assert record is not None
        pending = workers.submit(tenant.request, "PATCH", tenant.path, body={"name": "Denied"})
        assert entered.wait(timeout=10)
        assert not pending.done()
        if session_change == "revoke":
            record.revoked_at = datetime.now(UTC)
            record.revocation_reason = "logout"
        else:
            record.last_used_at = record.created_at
            record.expires_at = record.created_at + timedelta(seconds=1)
        blocker.commit()
        assert pending.result(timeout=15).status_code == 401
    with Session(tenant.engine) as db:
        assert (
            db.scalar(select(Organization.name).where(Organization.id == tenant.org_id))
            == "Alpha Markets"
        )


def test_sanitized_unexpected_integrity_transient_and_internal_errors(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg
    from pydantic import BaseModel
    from sqlalchemy import insert
    from sqlalchemy.exc import OperationalError

    sensitive = "synthetic-password-must-stay-private"

    def unexpected_pk(row: object, body: BaseModel) -> object:
        from sqlalchemy.orm import object_session

        assert isinstance(row, Organization)
        db = object_session(row)
        assert db is not None
        row.name = "Rolled back"
        db.flush()
        db.execute(
            insert(Organization).values(
                id=row.id, name=sensitive, business_type="other", currency_code="LKR"
            )
        )
        return row

    with monkeypatch.context() as patch:
        patch.setattr(org_service, "apply_patch", unexpected_pk)
        response = tenant.request("PATCH", tenant.path, body={"name": "Test"})
    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "internal_error"
    assert sensitive not in response.text
    assert tenant.request("GET", tenant.path).json()["name"] == "Alpha Markets"

    def unavailable(*args: object) -> None:
        raise OperationalError(
            "SELECT private_sql", [sensitive], psycopg.errors.AdminShutdown(sensitive)
        )

    def unexpected(*args: object) -> None:
        raise RuntimeError(sensitive)

    for failure, status in ((unavailable, 503), (unexpected, 500)):
        with monkeypatch.context() as patch:
            patch.setattr(org_service, "get_organization", failure)
            response = tenant.request("GET", tenant.path)
        assert response.status_code == status
        assert sensitive not in response.text and "private_sql" not in response.text
        assert set(response.json()["detail"]) == {"code", "message"}


def test_inactive_user_and_organization(tenant: Tenant) -> None:
    with Session(tenant.engine) as db:
        user = db.get(User, tenant.users["member"])
        organization = db.get(Organization, tenant.org_id)
        assert user is not None and organization is not None
        user.is_active = False
        organization.is_active = False
        db.commit()
    assert tenant.request("GET", f"{tenant.path}/categories", role="member").status_code == 401
    assert tenant.request("GET", f"{tenant.path}/categories").status_code == 404
    assert tenant.request("GET", "/api/v1/organizations").json()["total"] == 0


def test_inactive_category_hides_legacy_active_product_and_listing(tenant: Tenant) -> None:
    product_id = tenant.product()
    listing_id = tenant.listing(product_id)
    with Session(tenant.engine) as db:
        category = db.get(Category, tenant.category_id)
        assert category is not None
        category.is_active = False
        db.commit()

    assert tenant.request("GET", f"{tenant.path}/products?status=all").json()["total"] == 0
    assert tenant.request("GET", f"{tenant.store_path}/products?status=all").json()["total"] == 0
    detail = f"{tenant.store_path}/products/{listing_id}"
    assert tenant.request("GET", f"{detail}?include_inactive=true").status_code == 404
    assert tenant.request("POST", f"{detail}/reactivate").status_code == 404
    assert (
        tenant.request(
            "POST", f"{tenant.store_path}/products", body=tenant.listing_body(product_id)
        ).json()["detail"]["code"]
        == "inactive_category"
    )


def test_mutation_membership_share_lock_blocks_role_updates(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg
    from pydantic import BaseModel
    from sqlalchemy import text, update
    from sqlalchemy.exc import OperationalError

    entered, release = Event(), Event()

    def block_patch(row: object, body: BaseModel) -> None:
        entered.set()
        assert release.wait(timeout=10)
        apply_patch(row, body)

    monkeypatch.setattr(org_service, "apply_patch", block_patch)
    with ThreadPoolExecutor(max_workers=1) as workers:
        mutation = workers.submit(
            tenant.request, "PATCH", tenant.store_path, body={"name": "Allowed"}, role="manager"
        )
        try:
            assert entered.wait(timeout=10)
            with Session(tenant.engine) as role_writer:
                role_writer.execute(text("SET LOCAL lock_timeout = '250ms'"))
                with pytest.raises(OperationalError) as rejected:
                    role_writer.execute(
                        update(StoreMembership)
                        .where(
                            StoreMembership.organization_id == tenant.org_id,
                            StoreMembership.store_id == tenant.store_id,
                            StoreMembership.user_id == tenant.users["manager"],
                        )
                        .values(role="inventory_staff")
                    )
                assert isinstance(rejected.value.orig, psycopg.errors.LockNotAvailable)
                role_writer.rollback()
        finally:
            release.set()
        assert mutation.result(timeout=15).status_code == 200


def test_session_expiry_after_target_row_wait(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, expired = Event(), Event()
    original_store = org_queries.store

    class Clock:
        @staticmethod
        def now(tz: object) -> datetime:
            current = datetime.now(UTC)
            return current + timedelta(hours=2) if expired.is_set() else current

    def observe(db: Session, org_id: UUID, store_id: UUID, *, lock: bool = False) -> Store | None:
        if lock:
            entered.set()
        return original_store(db, org_id, store_id, lock=lock)

    monkeypatch.setattr(catalogue_access, "datetime", Clock)
    monkeypatch.setattr(org_queries, "store", observe)
    with ThreadPoolExecutor(max_workers=1) as workers, Session(tenant.engine) as blocker:
        assert blocker.get(Store, tenant.store_id, with_for_update=True) is not None
        pending = workers.submit(
            tenant.request, "PATCH", tenant.store_path, body={"name": "Too late"}
        )
        assert entered.wait(timeout=10)
        assert not pending.done()
        expired.set()
        blocker.commit()
        assert pending.result(timeout=15).status_code == 401
    assert tenant.request("GET", tenant.store_path).json()["name"] == "City Centre"
