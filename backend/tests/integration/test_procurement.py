from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from threading import Barrier, Event
from typing import Literal
from uuid import UUID

import psycopg
import pytest
from httpx import Response
from sqlalchemy import delete, insert
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    AuthSession,
    OrganizationMembership,
    PurchaseOrder,
    PurchaseOrderItem,
    StoreProduct,
    Supplier,
    SupplierProduct,
    User,
)
from app.repositories import procurement as repo
from app.repositories.auth import lock_user
from app.services import catalogue_access
from tests.integration.test_catalogue import Tenant
from tests.integration.test_catalogue import tenant as tenant

pytestmark = pytest.mark.integration


@dataclass
class Purchasing:
    tenant: Tenant

    @property
    def suppliers(self) -> str:
        return f"{self.tenant.path}/suppliers"

    @property
    def orders(self) -> str:
        return f"{self.tenant.store_path}/purchase-orders"

    def supplier(self, name: str = "Dairy UK") -> str:
        return self.created("POST", self.suppliers, {"name": name, "email": "sales@example.test"})

    def created(self, method: str, path: str, body: object) -> str:
        result = self.tenant.request(method, path, body=body)
        assert result.status_code == 201, result.json()
        assert self.tenant.request("GET", result.headers["location"]).status_code == 200
        return str(result.json()["id"])

    def terms(self, supplier_id: str, product_id: str, **fields: object) -> str:
        return self.created(
            "POST",
            f"{self.suppliers}/{supplier_id}/products",
            {
                "product_id": product_id,
                "unit_cost": "2.3501",
                "lead_time_days": 2,
                "minimum_order_quantity": "1",
                "order_multiple": "1",
            }
            | fields,
        )

    def product(self, sku: str = "M-1", unit: str = "each") -> tuple[str, str]:
        product_id = self.created(
            "POST",
            f"{self.tenant.path}/products",
            self.tenant.product_body(sku) | {"unit_of_measure": unit},
        )
        return product_id, self.tenant.listing(product_id)

    def order(self, supplier_id: str, **fields: object) -> str:
        oid = self.created("POST", self.orders, {"supplier_id": supplier_id} | fields)
        return f"{self.orders}/{oid}"

    def line(self, order: str, listing_id: str, quantity: str = "1", **fields: object) -> str:
        return self.created(
            "POST",
            f"{order}/items",
            {
                "store_product_id": listing_id,
                "ordered_quantity": quantity,
            }
            | fields,
        )

    def ready(self) -> tuple[str, str, str, str]:
        supplier_id = self.supplier()
        product_id, listing_id = self.product()
        terms_id = self.terms(supplier_id, product_id)
        order = self.order(supplier_id)
        item_id = self.line(order, listing_id)
        return supplier_id, terms_id, order, item_id


@pytest.fixture
def purchasing(
    tenant: Tenant, database_configuration: DatabaseTestSettings
) -> Iterator[Purchasing]:
    try:
        yield Purchasing(tenant)
    finally:
        with Session(tenant.engine) as db:
            verify_test_connection(db.connection(), database_configuration, Settings())
            for model in (PurchaseOrderItem, PurchaseOrder, SupplierProduct, Supplier):
                db.execute(
                    delete(model).where(
                        model.organization_id.in_([tenant.org_id, tenant.other_org_id])
                    )
                )
            db.commit()


def test_supplier_identity_and_retained_relationships(purchasing: Purchasing) -> None:
    p = purchasing
    request = p.tenant.request
    first = p.supplier()
    path = f"{p.suppliers}/{first}"
    assert request("GET", p.suppliers, role="member").status_code == 403
    assert request("GET", path, role="other_admin").status_code == 404
    assert (
        request("POST", p.suppliers, body={"name": " dairy uk "}).json()["detail"]["code"]
        == "duplicate_supplier_name"
    )
    assert (
        request("POST", p.suppliers, body={"name": "Other", "email": "invalid"}).status_code == 422
    )
    assert (
        request("PATCH", path, body={"email": None, "phone": "+94 11 234 0000"}).json()["email"]
        is None
    )
    assert (
        request("PATCH", path, body={"organization_id": str(p.tenant.other_org_id)}).status_code
        == 422
    )
    product, _ = p.product()
    term_id = p.terms(first, product)
    relationship_path = f"{path}/products/{term_id}"
    assert request("GET", f"{path}/products").json()["total"] == 1
    duplicate = request(
        "POST",
        f"{path}/products",
        body={
            "product_id": product,
            "unit_cost": "0",
            "lead_time_days": 0,
            "minimum_order_quantity": "1",
            "order_multiple": "1",
        },
    )
    assert duplicate.json()["detail"]["code"] == "duplicate_supplier_product"
    assert request("POST", f"{relationship_path}/deactivate").status_code == 204
    assert request("POST", f"{relationship_path}/reactivate").json()["id"] == term_id
    draft = p.order(first)
    assert request("POST", f"{path}/deactivate").status_code == 204
    second = p.supplier("dairy UK")
    assert first != second
    assert request("GET", draft).json()["supplier_id"] == first
    assert request("GET", path).status_code == 404
    assert request("GET", f"{p.suppliers}?status=all&q=dairy").json()["total"] == 2
    retained = request("GET", f"{relationship_path}?include_inactive=true").json()
    assert retained["is_active"] is True and retained["is_eligible"] is False
    assert request("GET", f"{path}/products?status=all&offset=100").json()["total"] == 1
    assert request("POST", f"{relationship_path}/deactivate").status_code == 204
    assert request("POST", f"{relationship_path}/reactivate").status_code == 409
    assert request("POST", f"{draft}/cancel", role="manager").status_code == 200


def test_item_quote_snapshots_and_lifecycle(purchasing: Purchasing) -> None:
    p = purchasing
    request = p.tenant.request
    supplier, terms_id, order, item_id = p.ready()
    item_path = f"{order}/items/{item_id}"
    terms_path = f"{p.suppliers}/{supplier}/products/{terms_id}"
    assert (
        request("PATCH", terms_path, body={"unit_cost": "3.1000", "lead_time_days": 3}).status_code
        == 200
    )
    updated = request("PATCH", item_path, body={"ordered_quantity": "2"})
    assert updated.json()["unit_cost"] == "2.3501"
    stale = request("POST", f"{order}/submit")
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "stale_unit_cost"
    assert request("GET", order).json()["items"]["items"][0]["lead_time_days_snapshot"] is None
    assert request("PATCH", item_path, body={"accept_unit_cost": "3.00"}).status_code == 409
    assert (
        request("PATCH", item_path, body={"accept_unit_cost": "3.1000"}).json()["unit_cost"]
        == "3.1000"
    )
    result = request("POST", f"{order}/submit", role="manager")
    assert result.status_code == 200
    ordered = result.json()
    assert ordered["status"] == "ordered" and ordered["total"] == "6.2000"
    assert request("POST", f"{order}/submit").json()["ordered_at"] == ordered["ordered_at"]
    line = request("GET", order, role="staff").json()["items"]["items"][0]
    assert [
        line[k]
        for k in (
            "minimum_order_quantity_snapshot",
            "order_multiple_snapshot",
            "lead_time_days_snapshot",
        )
    ] == ["1.000", "1.000", 3]
    assert request("GET", order, role="analyst").status_code == 403
    assert request("GET", order, role="member").status_code == 404
    assert request("PATCH", item_path, body={"ordered_quantity": "3"}).status_code == 409
    assert request("DELETE", item_path).status_code == 409
    assert request("PATCH", order, body={"expected_delivery_date": None}).status_code == 409
    assert request("POST", f"{p.suppliers}/{supplier}/deactivate").status_code == 409
    assert (
        request(
            "POST", f"{p.tenant.store_path}/products/{line['store_product_id']}/deactivate"
        ).status_code
        == 409
    )
    assert request("POST", f"{p.tenant.store_path}/deactivate").status_code == 409
    assert request("POST", f"{terms_path}/deactivate").status_code == 204
    assert request("GET", order).json()["items"]["items"][0] == line
    cancelled = request("POST", f"{order}/cancel").json()
    assert cancelled["status"] == "cancelled" and cancelled["ordered_at"] == ordered["ordered_at"]
    assert request("POST", f"{order}/cancel").json()["cancelled_at"] == cancelled["cancelled_at"]
    assert request("POST", f"{order}/submit").status_code == 409
    assert request("POST", f"{p.tenant.store_path}/deactivate").status_code == 204
    assert request("GET", order).status_code == 404
    assert request("GET", f"{order}?include_inactive_store=true").json()["id"] == cancelled["id"]
    assert request("GET", f"{order}?include_inactive_store=true", role="manager").status_code == 403
    assert request("GET", f"{p.orders}?include_inactive_store=true&offset=100").json()["total"] == 1
    assert request("POST", f"{order}/cancel").status_code == 404


def test_draft_cleanup_and_cross_module_retirement(purchasing: Purchasing) -> None:
    p = purchasing
    request = p.tenant.request
    supplier = p.supplier()
    product, listing = p.product()
    terms = p.terms(supplier, product)
    order = p.order(supplier)
    assert request("POST", f"{order}/submit").json()["detail"]["code"] == "empty_order"
    item = p.line(order, listing)
    assert (
        request("POST", f"{p.tenant.store_path}/deactivate").json()["detail"]["code"]
        == "store_has_open_orders"
    )
    assert (
        request("POST", f"{p.tenant.store_path}/products/{listing}/deactivate").status_code == 204
    )
    assert request("POST", f"{order}/submit").status_code == 409
    assert request("DELETE", f"{order}/items/{item}", role="manager").status_code == 204
    assert (
        request("POST", f"{p.tenant.store_path}/products/{listing}/reactivate").status_code == 200
    )
    item = p.line(order, listing)
    terms_path = f"{p.suppliers}/{supplier}/products/{terms}"
    assert request("POST", f"{terms_path}/deactivate").status_code == 204
    assert request("DELETE", f"{order}/items/{item}").status_code == 204
    assert request("POST", f"{terms_path}/reactivate").status_code == 200
    assert (
        request("POST", f"{p.tenant.store_path}/products/{listing}/deactivate").status_code == 204
    )
    assert request("POST", f"{p.tenant.path}/products/{product}/deactivate").status_code == 204
    assert request("GET", f"{terms_path}?include_inactive=true").json()["is_eligible"] is False
    assert request("POST", f"{terms_path}/deactivate").status_code == 204
    assert request("POST", f"{terms_path}/reactivate").status_code == 409
    assert request("POST", f"{order}/cancel").status_code == 200


def test_procurement_lookup_store_visibility_and_quotes(purchasing: Purchasing) -> None:
    p = purchasing
    request = p.tenant.request
    supplier = p.supplier("50%_Dairy")
    unavailable = p.supplier("Unlisted")
    product, listing = p.product()
    p.terms(supplier, product)
    lookup = f"{p.tenant.store_path}/procurement/suppliers"
    other_lookup = f"{p.tenant.path}/stores/{p.tenant.other_store_id}/procurement/suppliers"
    result = request("GET", f"{lookup}?q=%25_", role="manager").json()
    assert result["total"] == 1 and result["items"] == [{"id": supplier, "name": "50%_Dairy"}]
    assert request("GET", f"{lookup}?offset=100", role="manager").json()["total"] == 1
    assert request("GET", f"{lookup}?q=a&q=b", role="manager").status_code == 422
    assert request("GET", lookup, role="staff").status_code == 403
    assert request("GET", other_lookup, role="manager").status_code == 404
    assert request("GET", other_lookup).json()["total"] == 0
    assert request("GET", f"{lookup}/{unavailable}/products").status_code == 404
    candidate = request("GET", f"{lookup}/{supplier}/products", role="manager").json()["items"][0]
    assert candidate["store_product_id"] == listing
    assert "email" not in candidate and "address" not in candidate
    assert request("GET", f"{lookup}/{supplier}/products?offset=100").json()["total"] == 1
    unavailable_order = request("POST", p.orders, role="manager", body={"supplier_id": unavailable})
    assert unavailable_order.status_code == 404
    draft = p.order(supplier)
    stale = request(
        "POST",
        f"{draft}/items",
        body={
            "store_product_id": listing,
            "ordered_quantity": "1",
            "expected_unit_cost": "0.00",
        },
    )
    assert stale.status_code == 409
    assert (
        request(
            "GET", draft.replace(str(p.tenant.store_id), str(p.tenant.other_store_id))
        ).status_code
        == 404
    )


def test_decimal_boundary_order_total_and_pagination(purchasing: Purchasing) -> None:
    p = purchasing
    supplier = p.supplier()
    max_qty = "99999999999.999"
    max_cost = "9999999999.9999"
    for sku, cost in (("A", max_cost), ("B", "0.0001"), ("C", "0.0001")):
        product, listing = p.product(sku, "kg")
        p.terms(
            supplier,
            product,
            unit_cost=cost,
            minimum_order_quantity="0.001",
            order_multiple="0.001",
        )
        if sku == "A":
            order = p.order(supplier)
        p.line(order, listing, max_qty if sku == "A" else "0.500")
    with localcontext() as ctx:
        ctx.prec = 60
        expected = (Decimal(max_qty) * Decimal(max_cost) + Decimal("0.0001")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
    for offset in (0, 1, 100):
        detail = p.tenant.request("GET", f"{order}?limit=1&offset={offset}").json()
        assert detail["total"] == str(expected) and detail["item_count"] == 3
        assert detail["items"]["total"] == 3
        assert len(detail["items"]["items"]) == (0 if offset == 100 else 1)
    result = p.tenant.request("GET", f"{p.orders}?status=draft&offset=100").json()
    assert result["total"] == 1 and result["items"] == []
    assert p.tenant.request("GET", p.orders).json()["items"][0]["total"] == str(expected)


def test_whole_units_and_failed_submission_are_atomic(purchasing: Purchasing) -> None:
    p = purchasing
    request = p.tenant.request
    supplier = p.supplier()
    first, first_listing = p.product("A")
    assert (
        request(
            "POST",
            f"{p.suppliers}/{supplier}/products",
            body={
                "product_id": first,
                "unit_cost": "2",
                "lead_time_days": 1,
                "minimum_order_quantity": "1.500",
                "order_multiple": "1",
            },
        ).status_code
        == 422
    )
    p.terms(supplier, first)
    second, second_listing = p.product("B", "kg")
    second_term = p.terms(supplier, second, minimum_order_quantity="1.100", order_multiple="0.250")
    order = p.order(supplier)
    assert (
        request(
            "POST",
            f"{order}/items",
            body={
                "store_product_id": first_listing,
                "ordered_quantity": "1.500",
            },
        ).status_code
        == 409
    )
    p.line(order, first_listing)
    p.line(order, second_listing, "1.250")
    assert (
        request(
            "PATCH",
            f"{p.suppliers}/{supplier}/products/{second_term}",
            body={"minimum_order_quantity": "1.700"},
        ).status_code
        == 200
    )
    failed = request("POST", f"{order}/submit")
    assert failed.status_code == 409
    detail = request("GET", order).json()
    assert detail["status"] == "draft" and detail["ordered_at"] is None
    assert all(row["minimum_order_quantity_snapshot"] is None for row in detail["items"]["items"])


def test_store_local_date_rollover(purchasing: Purchasing, monkeypatch: pytest.MonkeyPatch) -> None:
    p = purchasing
    supplier = p.supplier()
    product, listing = p.product()
    p.terms(supplier, product)
    # Colombo has already moved to January 2 at 18:30 UTC.
    instant = datetime(2035, 1, 1, 18, 29, tzinfo=UTC)
    monkeypatch.setattr(repo, "clock", lambda db: instant)
    order = p.order(supplier, expected_delivery_date="2035-01-01")
    p.line(order, listing)
    instant = instant.replace(minute=30)
    assert p.tenant.request("POST", f"{order}/submit").status_code == 422
    assert (
        p.tenant.request("PATCH", order, body={"expected_delivery_date": "2035-01-01"}).status_code
        == 422
    )
    assert (
        p.tenant.request("PATCH", order, body={"expected_delivery_date": "2035-01-02"}).status_code
        == 200
    )
    result = p.tenant.request("POST", f"{order}/submit")
    assert result.status_code == 200
    assert datetime.fromisoformat(result.json()["ordered_at"]) == instant


def test_item_composite_foreign_keys_and_nullable_checks(purchasing: Purchasing) -> None:
    p = purchasing
    supplier = p.supplier()
    second = p.supplier("Second")
    product, listing = p.product("A")
    other_product, _ = p.product("B")
    p.terms(supplier, product)
    p.terms(supplier, other_product)
    p.terms(second, product)
    order_path = p.order(supplier)
    other_listing = p.created(
        "POST",
        f"{p.tenant.path}/stores/{p.tenant.other_store_id}/products",
        p.tenant.listing_body(product),
    )
    order_id = UUID(order_path.rsplit("/", 1)[1])
    values = {
        "organization_id": p.tenant.org_id,
        "store_id": p.tenant.store_id,
        "supplier_id": UUID(supplier),
        "product_id": UUID(product),
        "purchase_order_id": order_id,
        "store_product_id": UUID(listing),
        "ordered_quantity": Decimal("1"),
        "unit_cost": Decimal("2"),
    }
    with Session(p.tenant.engine) as db:
        for change, name in (
            ({"store_product_id": UUID(other_listing)}, "fk_purchase_order_items_listing"),
            ({"supplier_id": UUID(second)}, "fk_purchase_order_items_order"),
            ({"product_id": UUID(other_product)}, "fk_purchase_order_items_listing"),
            ({"order_multiple_snapshot": Decimal("1")}, "ck_purchase_order_items_terms"),
            (
                {
                    "minimum_order_quantity_snapshot": Decimal("1"),
                    "order_multiple_snapshot": Decimal("0"),
                    "lead_time_days_snapshot": 0,
                },
                "ck_purchase_order_items_terms",
            ),
        ):
            with pytest.raises(IntegrityError) as error, db.begin_nested():
                db.execute(insert(PurchaseOrderItem).values(**(values | change)))
            assert isinstance(error.value.orig, psycopg.Error)
            assert error.value.orig.diag.constraint_name == name
        with pytest.raises(IntegrityError) as bad_status, db.begin_nested():
            row = db.get(PurchaseOrder, order_id)
            assert row is not None
            row.status = "ordered"
            db.flush()
        assert isinstance(bad_status.value.orig, psycopg.Error)
        assert bad_status.value.orig.diag.constraint_name == "ck_purchase_orders_state_times"


@pytest.mark.parametrize("competitor", ["cancel", "edit"])
def test_submit_serializes_with_existing_order_mutations(
    purchasing: Purchasing,
    monkeypatch: pytest.MonkeyPatch,
    competitor: str,
) -> None:
    p = purchasing
    _, _, order, item = p.ready()
    entered, waiting, release = Event(), Event(), Event()
    original_items, original_header = repo.items, repo.header

    def hold_items(
        db: Session,
        header: PurchaseOrder,
        *,
        item_id: UUID | None = None,
        lock: bool = False,
    ) -> list[PurchaseOrderItem]:
        if not entered.is_set():
            entered.set()
            assert release.wait(10)
        return original_items(db, header, item_id=item_id, lock=lock)

    def watch_header(
        db: Session,
        org_id: UUID,
        store_id: UUID,
        order_id: UUID,
        *,
        lock: bool = False,
    ) -> PurchaseOrder | None:
        if entered.is_set() and lock:
            waiting.set()
        return original_header(db, org_id, store_id, order_id, lock=lock)

    monkeypatch.setattr(repo, "items", hold_items)
    monkeypatch.setattr(repo, "header", watch_header)
    with ThreadPoolExecutor(max_workers=2) as workers:
        submit = workers.submit(p.tenant.request, "POST", f"{order}/submit", role="manager")
        try:
            assert entered.wait(10)
            other = (
                workers.submit(p.tenant.request, "POST", f"{order}/cancel", role="second_admin")
                if competitor == "cancel"
                else workers.submit(
                    p.tenant.request,
                    "PATCH",
                    f"{order}/items/{item}",
                    role="second_admin",
                    body={"ordered_quantity": "4"},
                )
            )
            assert waiting.wait(10)
            assert not other.done()
        finally:
            release.set()
        assert submit.result(timeout=15).status_code == 200
        assert other.result(timeout=15).status_code == (200 if competitor == "cancel" else 409)
    detail = p.tenant.request("GET", order).json()
    assert detail["status"] == ("cancelled" if competitor == "cancel" else "ordered")
    assert detail["items"]["items"][0]["ordered_quantity"] == "1.000"


def test_independent_orders_progress_under_same_supplier(
    purchasing: Purchasing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    p = purchasing
    supplier, _, first, _ = p.ready()
    second = p.order(supplier)
    detail = p.tenant.request("GET", first).json()
    listing = detail["items"]["items"][0]["store_product_id"]
    item = p.line(second, listing)
    first_id = UUID(detail["id"])
    entered, release = Event(), Event()
    original_items = repo.items

    def hold_first(
        db: Session,
        header: PurchaseOrder,
        *,
        item_id: UUID | None = None,
        lock: bool = False,
    ) -> list[PurchaseOrderItem]:
        if header.id == first_id and not entered.is_set():
            entered.set()
            assert release.wait(10)
        return original_items(db, header, item_id=item_id, lock=lock)

    monkeypatch.setattr(repo, "items", hold_first)
    with ThreadPoolExecutor(max_workers=2) as workers:
        submit = workers.submit(p.tenant.request, "POST", f"{first}/submit", role="manager")
        try:
            assert entered.wait(10)
            edit = workers.submit(
                p.tenant.request,
                "PATCH",
                f"{second}/items/{item}",
                role="second_admin",
                body={"ordered_quantity": "2"},
            )
            assert edit.result(timeout=6).status_code == 200
            assert not submit.done()
        finally:
            release.set()
        assert submit.result(timeout=15).status_code == 200


def test_supplier_retirement_wins_against_submission(
    purchasing: Purchasing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    p = purchasing
    supplier, _, order, _ = p.ready()
    entered, waiting, release = Event(), Event(), Event()
    original_guard, original_supplier = repo.blocks_supplier, repo.supplier

    def hold_retirement(db: Session, org_id: UUID, supplier_id: UUID) -> bool:
        entered.set()
        assert release.wait(10)
        return original_guard(db, org_id, supplier_id)

    def watch_supplier(
        db: Session,
        org_id: UUID,
        supplier_id: UUID,
        *,
        lock: Literal["share", "update"] | None = None,
    ) -> Supplier | None:
        if lock == "share":
            waiting.set()
        return original_supplier(db, org_id, supplier_id, lock=lock)

    monkeypatch.setattr(repo, "blocks_supplier", hold_retirement)
    monkeypatch.setattr(repo, "supplier", watch_supplier)
    with ThreadPoolExecutor(max_workers=2) as workers:
        retirement = workers.submit(
            p.tenant.request, "POST", f"{p.suppliers}/{supplier}/deactivate"
        )
        try:
            assert entered.wait(10)
            submit = workers.submit(p.tenant.request, "POST", f"{order}/submit", role="manager")
            assert waiting.wait(10)
            assert not submit.done()
        finally:
            release.set()
        assert retirement.result(timeout=15).status_code == 204
        assert submit.result(timeout=15).json()["detail"]["code"] == "inactive_supplier"
    assert p.tenant.request("POST", f"{order}/cancel").status_code == 200


def test_catalogue_retirement_wins_against_item_creation(
    purchasing: Purchasing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.models import Organization
    from app.repositories import organizations

    p = purchasing
    supplier = p.supplier()
    product, listing = p.product()
    p.terms(supplier, product)
    order = p.order(supplier)
    entered, waiting, release = Event(), Event(), Event()
    original_guard, original_lock = repo.outstanding_items, organizations.lock_shared_organization

    def hold_retirement(
        db: Session,
        org_id: UUID,
        *,
        product_id: UUID | None = None,
        listing: StoreProduct | None = None,
    ) -> bool:
        entered.set()
        assert release.wait(10)
        return original_guard(db, org_id, product_id=product_id, listing=listing)

    def watch_org(db: Session, org_id: UUID) -> Organization | None:
        waiting.set()
        return original_lock(db, org_id)

    monkeypatch.setattr(repo, "outstanding_items", hold_retirement)
    monkeypatch.setattr(organizations, "lock_shared_organization", watch_org)
    with ThreadPoolExecutor(max_workers=2) as workers:
        retirement = workers.submit(
            p.tenant.request,
            "POST",
            f"{p.tenant.store_path}/products/{listing}/deactivate",
        )
        try:
            assert entered.wait(10)
            new_item = workers.submit(
                p.tenant.request,
                "POST",
                f"{order}/items",
                role="manager",
                body={"store_product_id": listing, "ordered_quantity": "1"},
            )
            assert waiting.wait(10)
            assert not new_item.done()
        finally:
            release.set()
        assert retirement.result(timeout=15).status_code == 204
        assert new_item.result(timeout=15).json()["detail"]["code"] == "item_not_eligible"


def test_quote_update_wins_against_submission(
    purchasing: Purchasing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    p = purchasing
    _, term_id, order, _ = p.ready()
    waiting = Event()
    original = repo.lock_terms

    def observe(
        db: Session, org_id: UUID, supplier_id: UUID, ids: set[UUID]
    ) -> dict[UUID, SupplierProduct]:
        waiting.set()
        return original(db, org_id, supplier_id, ids)

    monkeypatch.setattr(repo, "lock_terms", observe)
    with ThreadPoolExecutor(max_workers=1) as workers, Session(p.tenant.engine) as writer:
        term = writer.get(SupplierProduct, UUID(term_id), with_for_update=True)
        assert term is not None
        term.unit_cost = Decimal("4.10")
        writer.flush()
        submit = workers.submit(p.tenant.request, "POST", f"{order}/submit", role="manager")
        assert waiting.wait(10)
        assert not submit.done()
        writer.commit()
        assert submit.result(timeout=15).json()["detail"]["code"] == "stale_unit_cost"


@pytest.mark.parametrize("change", ["membership", "revocation"])
def test_procurement_rechecks_revocation_and_grants(
    purchasing: Purchasing,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    from app.models import StoreMembership
    from app.repositories import organizations

    p = purchasing
    _, _, order, _ = p.ready()
    waiting = Event()
    original_membership = organizations.store_membership

    def watch_user(db: Session, uid: UUID) -> User | None:
        waiting.set()
        return lock_user(db, uid)

    def watch_membership(
        db: Session,
        org_id: UUID,
        store_id: UUID,
        uid: UUID,
        *,
        lock: bool = False,
    ) -> str | None:
        if lock:
            waiting.set()
        return original_membership(db, org_id, store_id, uid, lock=lock)

    with ThreadPoolExecutor(max_workers=1) as workers, Session(p.tenant.engine) as blocker:
        user_id = p.tenant.users["manager"]
        if change == "revocation":
            monkeypatch.setattr(catalogue_access, "lock_user", watch_user)
            assert blocker.get(User, user_id, with_for_update=True) is not None
            auth = blocker.get(AuthSession, p.tenant.sessions["manager"], with_for_update=True)
            assert auth is not None
            auth.revoked_at, auth.revocation_reason = datetime.now(UTC), "logout"
        else:
            monkeypatch.setattr(organizations, "store_membership", watch_membership)
            grant = blocker.get(StoreMembership, (p.tenant.store_id, user_id))
            assert grant is not None
            grant.role = "inventory_staff"
        blocker.flush()
        submit = workers.submit(p.tenant.request, "POST", f"{order}/submit", role="manager")
        assert waiting.wait(10)
        assert not submit.done()
        blocker.commit()
        assert submit.result(timeout=15).status_code == (401 if change == "revocation" else 403)
    assert p.tenant.request("GET", order).json()["status"] == "draft"


def test_duplicate_quotes_and_order_numbers_under_concurrency(purchasing: Purchasing) -> None:
    p = purchasing
    supplier = p.supplier()
    product, _ = p.product()

    def concurrently(path: str, body: dict[str, object]) -> tuple[Response, Response]:
        start = Barrier(2)

        def post(role: str) -> Response:
            start.wait(timeout=10)
            return p.tenant.request("POST", path, role=role, body=body)

        with ThreadPoolExecutor(max_workers=2) as workers:
            first, second = workers.submit(post, "admin"), workers.submit(post, "second_admin")
            return first.result(timeout=15), second.result(timeout=15)

    terms = concurrently(
        f"{p.suppliers}/{supplier}/products",
        {
            "product_id": product,
            "unit_cost": "0",
            "lead_time_days": 0,
            "minimum_order_quantity": "1",
            "order_multiple": "1",
        },
    )
    assert sorted(result.status_code for result in terms) == [201, 409]
    orders = concurrently(p.orders, {"supplier_id": supplier})
    numbers = set()
    for result in orders:
        assert result.status_code == 201
        data = result.json()
        assert data["order_number"] == f"PO-{UUID(data['id']).hex.upper()}"
        numbers.add(data["order_number"])
    assert len(numbers) == 2


def test_creator_identity_survives_membership_removal(purchasing: Purchasing) -> None:
    p = purchasing
    supplier = p.supplier()
    product, _ = p.product()
    p.terms(supplier, product)
    result = p.tenant.request("POST", p.orders, role="manager", body={"supplier_id": supplier})
    assert result.status_code == 201
    from app.models import StoreMembership

    with Session(p.tenant.engine) as db:
        db.execute(
            delete(StoreMembership).where(StoreMembership.user_id == p.tenant.users["manager"])
        )
        db.execute(
            delete(OrganizationMembership).where(
                OrganizationMembership.user_id == p.tenant.users["manager"],
                OrganizationMembership.organization_id == p.tenant.org_id,
            )
        )
        db.commit()
    path = result.headers["location"]
    assert p.tenant.request("GET", path, role="manager").status_code == 404
    assert p.tenant.request("GET", path).json()["created_by"] == str(p.tenant.users["manager"])


def test_error_classification_keeps_diagnostics_private(
    purchasing: Purchasing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    p = purchasing
    _, _, order, _ = p.ready()
    sensitive = "synthetic-private-purchase-diagnostic"

    def unexpected(db: Session) -> datetime:
        raise IntegrityError(
            "PRIVATE SQL", {"data": sensitive}, psycopg.errors.UniqueViolation(sensitive)
        )

    def unavailable(db: Session) -> datetime:
        raise OperationalError(
            "PRIVATE SQL", {"data": sensitive}, psycopg.errors.AdminShutdown(sensitive)
        )

    for failure, status in ((unexpected, 500), (unavailable, 503)):
        with monkeypatch.context() as patch:
            patch.setattr(repo, "clock", failure)
            result = p.tenant.request("POST", f"{order}/submit")
        assert result.status_code == status
        assert sensitive not in result.text and "PRIVATE SQL" not in result.text
        assert p.tenant.request("GET", order).json()["status"] == "draft"


def test_aggregate_rounds_once_at_a_half_up_boundary(purchasing: Purchasing) -> None:
    p = purchasing
    supplier = p.supplier()
    first, listing = p.product("A", "l")
    p.terms(
        supplier, first, unit_cost="0.0001", minimum_order_quantity="0.001", order_multiple="0.001"
    )
    order = p.order(supplier)
    p.line(order, listing, "0.500")
    assert p.tenant.request("GET", order).json()["total"] == "0.0001"
    second, listing = p.product("B", "l")
    p.terms(
        supplier, second, unit_cost="0.0001", minimum_order_quantity="0.001", order_multiple="0.001"
    )
    p.line(order, listing, "0.500")
    assert p.tenant.request("GET", order).json()["total"] == "0.0001"


def test_reserved_statuses_protect_open_orders_and_terminal_history(purchasing: Purchasing) -> None:
    p = purchasing
    _, _, order_path, _ = p.ready()
    order_id = UUID(p.tenant.request("POST", f"{order_path}/submit").json()["id"])
    line = p.tenant.request("GET", order_path).json()["items"]["items"][0]
    with Session(p.tenant.engine) as db:
        order = db.get(PurchaseOrder, order_id)
        listing = db.get(StoreProduct, UUID(line["store_product_id"]))
        assert order is not None and listing is not None
        order.status = "partially_received"
        # Simulate an inactive legacy listing to exercise the direct product-order guard.
        listing.is_active = False
        db.commit()
    reject = p.tenant.request("POST", f"{p.tenant.path}/products/{line['product_id']}/deactivate")
    assert (
        reject.status_code == 409 and reject.json()["detail"]["code"] == "product_has_open_orders"
    )
    assert p.tenant.request("POST", f"{order_path}/cancel").status_code == 409
    assert p.tenant.request("POST", f"{p.tenant.store_path}/deactivate").status_code == 409
    with Session(p.tenant.engine) as db:
        order = db.get(PurchaseOrder, order_id)
        assert order is not None
        order.status = "received"
        db.commit()
    assert p.tenant.request("POST", f"{p.tenant.store_path}/deactivate").status_code == 204
    assert (
        p.tenant.request("GET", f"{order_path}?include_inactive_store=true").json()["status"]
        == "received"
    )
    assert (
        p.tenant.request(
            "GET", f"{order_path}?include_inactive_store=true", role="staff"
        ).status_code
        == 403
    )


def test_cross_tenant_supplier_configuration_and_order_visibility(purchasing: Purchasing) -> None:
    p = purchasing
    supplier, _, order, _ = p.ready()
    foreign_product = p.tenant.request(
        "POST",
        f"/api/v1/organizations/{p.tenant.other_org_id}/products",
        role="other_admin",
        body=p.tenant.product_body("FOREIGN") | {"category_id": str(p.tenant.other_category_id)},
    )
    assert foreign_product.status_code == 201
    body = {
        "product_id": foreign_product.json()["id"],
        "unit_cost": "1",
        "lead_time_days": 0,
        "minimum_order_quantity": "1",
        "order_multiple": "1",
    }
    assert (
        p.tenant.request("POST", f"{p.suppliers}/{supplier}/products", body=body).status_code == 404
    )
    assert p.tenant.request("GET", order, role="other_admin").status_code == 404
