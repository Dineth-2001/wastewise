from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from threading import Barrier, Event
from typing import Any, cast
from uuid import UUID, uuid4

import psycopg
import pytest
from httpx import Response
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import AuthSettings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    AuthSession,
    InventoryBatch,
    InventoryBatchLifecycleRequest,
    InventoryBatchStatusEvent,
    InventoryMovement,
    InventoryReceipt,
    Organization,
    PurchaseOrder,
    StoreMembership,
    User,
)
from app.repositories import inventory as inventory_repo
from app.repositories import organizations
from app.repositories import procurement as order_repo
from app.repositories.auth import lock_user
from app.services import catalogue_access, inventory
from tests.integration.test_catalogue import tenant as tenant
from tests.integration.test_procurement import Purchasing
from tests.integration.test_procurement import purchasing as purchasing

pytestmark = pytest.mark.integration


@dataclass
class Receiving:
    purchasing: Purchasing

    @property
    def path(self) -> str:
        return f"{self.purchasing.tenant.store_path}/inventory"

    def ordered(
        self, quantities: tuple[str, ...] = ("4",), *, unit: str = "each", terms_multiple: str = "2"
    ) -> tuple[str, list[str], str]:
        p = self.purchasing
        supplier = p.supplier(f"Supplier {uuid4()}")
        items: list[str] = []
        terms = ""
        for index, quantity in enumerate(quantities):
            product, listing = p.product(f"RECV-{index}-{uuid4().hex[:8]}", unit)
            terms = p.terms(
                supplier,
                product,
                unit_cost="12.3456",
                order_multiple=terms_multiple,
                minimum_order_quantity=terms_multiple,
            )
            if not items:
                order = p.order(supplier)
            items.append(p.line(order, listing, quantity))
        result = p.tenant.request("POST", f"{order}/submit")
        assert result.status_code == 200, result.json()
        return order, items, terms

    def receive(self, order: str, key: str, body: object, role: str = "staff") -> Response:
        tenant = self.purchasing.tenant
        return cast(
            Response,
            tenant.client.post(
                f"{order}/receive",
                headers=tenant.headers(role) | {"Idempotency-Key": key},
                json=body,
            ),
        )


@pytest.fixture
def receiving(
    purchasing: Purchasing, database_configuration: DatabaseTestSettings
) -> Iterator[Receiving]:
    try:
        yield Receiving(purchasing)
    finally:
        tenant = purchasing.tenant
        with Session(tenant.engine) as db:
            verify_test_connection(db.connection(), database_configuration, Settings())
            for table in (
                InventoryBatchLifecycleRequest,
                InventoryBatchStatusEvent,
                InventoryMovement,
                InventoryBatch,
                InventoryReceipt,
            ):
                db.execute(
                    delete(table).where(
                        table.organization_id.in_([tenant.org_id, tenant.other_org_id])
                    )
                )
            db.commit()


def batch(quantity: str = "1", lot: str = " Lot-A ", **fields: object) -> dict[str, object]:
    return {"batch_number": lot, "quantity": quantity, "expiry_date": "2090-12-31"} | fields


def group(item: str, *batches: dict[str, object]) -> dict[str, object]:
    return {"purchase_order_item_id": item, "batches": list(batches)}


def test_partial_complete_progress_ledger_and_frozen_terms(receiving: Receiving) -> None:
    recv = receiving
    p = recv.purchasing
    tenant = p.tenant
    order, items, terms = recv.ordered(("4", "2"))
    supplier = tenant.request("GET", order).json()["supplier_id"]
    terms_path = f"{p.suppliers}/{supplier}/products/{terms}"
    assert tenant.request("PATCH", terms_path, body={"unit_cost": "99.0000"}).status_code == 200
    assert tenant.request("POST", f"{terms_path}/deactivate").status_code == 204
    with Session(tenant.engine) as db:
        organization = db.get(Organization, tenant.org_id)
        assert organization is not None
        organization.currency_code = "USD"
        db.commit()
    request = {
        "delivery_reference": "  Delivery %_  ",
        "items": [group(items[0], batch(), batch())],
    }
    response = recv.receive(order, "first", request)
    assert response.status_code == 201, response.json()
    first = response.json()
    assert first["order_status_after"] == "partially_received"
    assert first["currency_code"] == "LKR"
    assert first["received_by"] == str(tenant.users["staff"])
    assert len({row["id"] for row in first["batches"]}) == 2
    assert all(
        row["batch_number"] == "Lot-A" and row["unit_cost"] == "12.3456" for row in first["batches"]
    )
    assert all(
        "current_quantity" not in row and "is_expired" not in row for row in first["batches"]
    )
    assert "idempotency_key" not in first and "request_fingerprint" not in first
    partial = tenant.request("GET", order).json()
    lines = {row["id"]: row for row in partial["items"]["items"]}
    assert lines[items[0]]["received_quantity"] == "2.000"
    assert lines[items[0]]["outstanding_quantity"] == "2.000"
    assert lines[items[1]]["outstanding_quantity"] == "2.000"
    assert partial["item_count"] == 2 and partial["total"] == "74.0736"
    assert (
        recv.receive(order, "over", {"items": [group(items[0], batch("3"))]}).json()["detail"][
            "code"
        ]
        == "over_receiving"
    )
    assert (
        recv.receive(
            order,
            "complete",
            {
                "items": [group(items[1], batch("2")), group(items[0], batch("2"))],
            },
            role="manager",
        ).json()["order_status_after"]
        == "received"
    )
    assert recv.receive(order, "first", request).json() == first
    assert recv.receive(order, "first", request).status_code == 200
    assert (
        recv.receive(order, "new-key", request).json()["detail"]["code"] == "order_not_receivable"
    )
    completed = tenant.request("GET", f"{order}?limit=1&offset=1").json()
    assert completed["status"] == "received" and completed["total"] == partial["total"]
    assert completed["items"]["items"][0]["outstanding_quantity"] == "0.000"
    assert (
        tenant.request("POST", f"{order}/cancel").json()["detail"]["code"] == "order_has_receipts"
    )

    detail = tenant.request("GET", f"{response.headers['location']}?limit=1&offset=100").json()
    assert detail["batches"] == {"items": [], "total": 2, "limit": 1, "offset": 100}
    assert detail["batch_count"] == 2
    first_batch = first["batches"][0]
    batch_read = tenant.request("GET", f"{recv.path}/batches/{first_batch['id']}").json()
    assert batch_read["current_quantity"] == first_batch["initial_quantity"] == "1.000"
    movement = tenant.request("GET", f"{recv.path}/movements?batch_id={first_batch['id']}").json()[
        "items"
    ][0]
    assert movement["quantity_delta"] == "1.000" and movement["movement_type"] == "RECEIVE"
    assert movement["occurred_at"] == first_batch["received_at"] == first["received_at"]
    assert movement["performed_by"] == first["received_by"]
    receipts = tenant.request("GET", f"{recv.path}/receipts?q=%25_&offset=50").json()
    assert receipts["total"] == 1 and receipts["items"] == []
    assert tenant.request("GET", f"{recv.path}/batches?q=Lot-A").json()["total"] == 4
    assert tenant.request("GET", f"{recv.path}/batches?q=a&q=b").status_code == 422


def test_replay_is_canonical_versioned_scoped_and_session_independent(receiving: Receiving) -> None:
    recv = receiving
    tenant = recv.purchasing.tenant
    order, items, _ = recv.ordered(("4", "4"))
    initial = {
        "items": [
            group(items[0], batch("1", "X"), batch("1.000", "X"), batch("1", "Y")),
            group(items[1], batch("1", "Z")),
        ]
    }
    first = recv.receive(order, "canonical-Key", initial)
    assert first.status_code == 201, first.json()
    canonical = {
        "delivery_reference": None,
        "notes": None,
        "items": [
            group(items[1], batch("1.0", " Z ", manufactured_date=None)),
            group(items[0], batch("1.00", "Y"), batch("1.000", "X"), batch("1", "X")),
        ],
    }
    retry = recv.receive(order, "canonical-Key", canonical)
    assert retry.status_code == 200 and retry.json() == first.json()
    assert retry.headers["location"] == first.headers["location"]
    changed = {
        "items": [
            group(items[0], batch("1", "X"), batch("1", "Y")),
            group(items[1], batch("1", "Z")),
        ]
    }
    assert (
        recv.receive(order, "canonical-Key", changed).json()["detail"]["code"]
        == "idempotency_conflict"
    )
    other_order, _, _ = recv.ordered()
    assert (
        recv.receive(other_order, "canonical-Key", initial).json()["detail"]["code"]
        == "idempotency_conflict"
    )
    assert recv.receive(order, "canonical-Key", initial, role="analyst").status_code == 403
    assert recv.receive(order, "canonical-Key", initial, role="other_admin").status_code == 404

    from datetime import timedelta

    from app.core.security import issue

    new_session = uuid4()
    now = datetime.now(UTC)
    with Session(tenant.engine) as db:
        db.add(
            AuthSession(
                id=new_session, user_id=tenant.users["staff"], expires_at=now + timedelta(hours=1)
            )
        )
        db.commit()
    cfg = AuthSettings()
    fresh, _ = issue(cfg, tenant.users["staff"], new_session, now, now + timedelta(hours=1))
    retry = tenant.client.post(
        f"{order}/receive",
        headers={"Authorization": f"Bearer {fresh}", "Idempotency-Key": "canonical-Key"},
        json=canonical,
    )
    assert retry.status_code == 200 and retry.json() == first.json()
    with Session(tenant.engine) as db:
        row = db.get(InventoryReceipt, UUID(first.json()["id"]))
        assert (
            row is not None and row.fingerprint_version == 1 and len(row.request_fingerprint) == 32
        )


def test_date_cutoff_whole_units_and_fractional_deliveries(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recv = receiving
    tenant = recv.purchasing.tenant
    order, items, _ = recv.ordered()
    instant = datetime(2040, 1, 1, 18, 29, tzinfo=UTC)
    monkeypatch.setattr(order_repo, "clock", lambda db: instant)
    for fields, code in (
        ({"expiry_date": None}, "expiry_required"),
        ({"manufactured_date": "2040-01-02"}, "invalid_manufactured_date"),
        ({"expiry_date": "2039-12-31"}, "invalid_expiry_date"),
        ({"quantity": "1.25"}, "invalid_receipt_quantity"),
    ):
        payload = {"items": [group(items[0], batch() | fields)]}
        assert recv.receive(order, "date", payload).json()["detail"]["code"] == code
    accepted = recv.receive(
        order,
        "date",
        {
            "items": [
                group(items[0], batch(expiry_date="2040-01-01", manufactured_date="2040-01-01")),
            ]
        },
    )
    assert accepted.status_code == 201
    batch_id = accepted.json()["batches"][0]["id"]
    detail = f"{recv.path}/batches/{batch_id}"
    assert tenant.request("GET", detail).json()["is_expired"] is False
    instant = instant.replace(minute=30)
    expired = tenant.request("GET", detail).json()
    assert expired["is_expired"] is True and expired["current_quantity"] == "1.000"
    assert expired["status"] == "available"
    assert (
        recv.receive(
            order,
            "date",
            {
                "items": [
                    group(items[0], batch(expiry_date="2040-01-01", manufactured_date="2040-01-01"))
                ]
            },
        ).json()
        == accepted.json()
    )
    assert (
        recv.receive(
            order, "late", {"items": [group(items[0], batch(expiry_date="2040-01-01"))]}
        ).json()["detail"]["code"]
        == "invalid_expiry_date"
    )

    fractional, line, _ = recv.ordered(("2.500",), unit="kg", terms_multiple="1.250")
    result = recv.receive(fractional, "fractional", {"items": [group(line[0], batch("0.125"))]})
    assert result.status_code == 201 and result.json()["batches"][0]["initial_quantity"] == "0.125"


def test_invalid_payload_and_repeated_header(receiving: Receiving) -> None:
    recv = receiving
    tenant = recv.purchasing.tenant
    order, items, _ = recv.ordered()
    invalid_bodies: tuple[object, ...] = (
        {"items": []},
        {"items": [group(items[0])]},
        {"items": [group(items[0], batch()), group(items[0], batch())]},
        {"items": [group(items[0], batch("1.0001"))]},
        {"items": [group(items[0], batch() | {"unit_cost": "99"})]},
        {"items": [group(items[0], batch(expiry_date="2024-1-01"))]},
    )
    for body in invalid_bodies:
        response = recv.receive(order, "failed-validation", body)
        assert response.status_code == 422 and set(response.json()["detail"]) == {"code", "message"}
    headers = list(tenant.headers().items()) + [
        ("Idempotency-Key", "same"),
        ("Idempotency-Key", "same"),
    ]
    assert (
        tenant.client.post(
            f"{order}/receive", headers=headers, json={"items": [group(items[0], batch())]}
        ).status_code
        == 422
    )
    response = recv.receive(order, "contains whitespace", {"items": [group(items[0], batch())]})
    assert response.status_code == 422 and "contains whitespace" not in response.text
    assert (
        tenant.client.post(
            f"{order}/receive", headers=tenant.headers(), json={"items": [group(items[0], batch())]}
        ).status_code
        == 422
    )
    assert (
        recv.receive(order, "failed-validation", {"items": [group(items[0], batch())]}).status_code
        == 201
    )


def test_atomic_failure_rolls_back_and_allows_same_key(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recv = receiving
    tenant = recv.purchasing.tenant
    order, items, _ = recv.ordered()
    original = inventory.write_batches

    def failure(db: Session, receipt: InventoryReceipt, rows: list[InventoryBatch]) -> None:
        original(db, receipt, rows)
        raise IntegrityError(
            "PRIVATE SQL", {"secret": "synthetic-private-data"}, psycopg.errors.UniqueViolation()
        )

    payload = {"items": [group(items[0], batch())]}
    with monkeypatch.context() as patch:
        patch.setattr(inventory, "write_batches", failure)
        failed = recv.receive(order, "same-after-failure", payload)
    assert (
        failed.status_code == 500
        and "PRIVATE SQL" not in failed.text
        and "synthetic" not in failed.text
    )
    with Session(tenant.engine) as db:
        for model in (InventoryReceipt, InventoryBatch, InventoryMovement):
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(
                        model.organization_id == tenant.org_id,
                    )
                )
                == 0
            )
    assert tenant.request("GET", order).json()["status"] == "ordered"
    assert recv.receive(order, "same-after-failure", payload).status_code == 201


def test_db_scope_constraints_and_unique_opening_movement(receiving: Receiving) -> None:
    recv = receiving
    tenant = recv.purchasing.tenant
    order, items, _ = recv.ordered()
    other_order, other_items, _ = recv.ordered()
    accepted = recv.receive(order, "db", {"items": [group(items[0], batch())]}).json()
    first = accepted["batches"][0]
    second = recv.receive(other_order, "db-2", {"items": [group(other_items[0], batch())]}).json()
    base: dict[str, Any] = {
        "organization_id": tenant.org_id,
        "store_id": tenant.store_id,
        "purchase_order_id": UUID(first["purchase_order_id"]),
        "purchase_order_item_id": UUID(first["purchase_order_item_id"]),
        "store_product_id": UUID(first["store_product_id"]),
        "source_type": "purchase_order",
        "acquisition_cost_origin": "purchase_order",
        "receipt_id": UUID(accepted["id"]),
        "batch_number": "DB",
        "initial_quantity": Decimal(1),
        "current_quantity": Decimal(1),
        "unit_cost": Decimal(0),
        "received_at": datetime.now(UTC),
    }
    with Session(tenant.engine) as db:
        for changes, name in (
            ({"organization_id": tenant.other_org_id}, None),
            ({"store_id": tenant.other_store_id}, None),
            ({"receipt_id": UUID(second["id"])}, "fk_inventory_batches_receipt"),
            ({"purchase_order_item_id": UUID(other_items[0])}, "fk_inventory_batches_order_item"),
            (
                {"store_product_id": UUID(second["batches"][0]["store_product_id"])},
                "fk_inventory_batches_order_item",
            ),
        ):
            with pytest.raises(IntegrityError) as error, db.begin_nested():
                db.execute(insert(InventoryBatch).values(**(base | changes)))
            assert isinstance(error.value.orig, psycopg.Error)
            assert error.value.orig.sqlstate == "23503"
            if name:
                assert error.value.orig.diag.constraint_name == name
        with pytest.raises(IntegrityError) as error, db.begin_nested():
            db.execute(
                insert(InventoryMovement).values(
                    organization_id=tenant.org_id,
                    store_id=tenant.store_id,
                    batch_id=UUID(first["id"]),
                    movement_type="RECEIVE",
                    quantity_delta=1,
                    performed_by=tenant.users["staff"],
                    occurred_at=datetime.now(UTC),
                )
            )
        assert isinstance(error.value.orig, psycopg.Error)
        assert error.value.orig.diag.constraint_name == "uq_inventory_movements_receive_batch"
        with pytest.raises(IntegrityError) as negative, db.begin_nested():
            db.execute(
                insert(InventoryMovement).values(
                    organization_id=tenant.org_id,
                    store_id=tenant.store_id,
                    batch_id=UUID(first["id"]),
                    movement_type="RECEIVE",
                    quantity_delta=Decimal("-1.000"),
                    performed_by=tenant.users["staff"],
                    occurred_at=datetime.now(UTC),
                )
            )
        assert isinstance(negative.value.orig, psycopg.Error)
        assert negative.value.orig.diag.constraint_name == "ck_inventory_movements_delta"


def test_physical_stock_guards_and_retired_history(receiving: Receiving) -> None:
    recv = receiving
    tenant = recv.purchasing.tenant
    order, items, _ = recv.ordered(("2",))
    response = recv.receive(order, "history", {"items": [group(items[0], batch("2"))]})
    first = response.json()["batches"][0]
    order_detail = tenant.request("GET", order).json()
    product = order_detail["items"]["items"][0]["product_id"]
    with Session(tenant.engine) as db:
        row = db.get(InventoryBatch, UUID(first["id"]))
        assert row is not None
        row.status = "quarantined"
        row.expiry_date = datetime(2000, 1, 1, tzinfo=UTC).date()
        db.commit()
    paths = [
        (f"{tenant.store_path}/deactivate", "store_has_stock"),
        (
            f"{tenant.store_path}/products/{first['store_product_id']}/deactivate",
            "listing_has_stock",
        ),
        (f"{tenant.path}/products/{product}/deactivate", "product_has_stock"),
        (f"{tenant.path}/categories/{tenant.category_id}/deactivate", "category_has_stock"),
    ]
    for path, code in paths:
        response = tenant.request("POST", path)
        assert response.status_code == 409 and response.json()["detail"]["code"] == code
    # Simulate a future zero-stock batch in the guarded fixture only.
    with Session(tenant.engine) as db:
        row = db.get(InventoryBatch, UUID(first["id"]))
        assert row is not None
        row.status, row.current_quantity = "closed", Decimal(0)
        db.commit()
    assert tenant.request("POST", paths[1][0]).status_code == 204
    assert tenant.request("POST", paths[2][0]).status_code == 204
    assert (
        tenant.request("GET", f"{recv.path}/batches/{first['id']}", role="analyst").status_code
        == 200
    )
    assert tenant.request("POST", paths[0][0]).status_code == 204
    for resource in ("receipts", "batches", "movements"):
        path = f"{recv.path}/{resource}"
        assert tenant.request("GET", path).status_code == 404
        assert (
            tenant.request("GET", f"{path}?include_inactive_store=true", role="staff").status_code
            == 403
        )
        assert tenant.request("GET", f"{path}?include_inactive_store=true").json()["total"] == 1
    assert (
        recv.receive(order, "history", {"items": [group(items[0], batch("2"))]}).status_code == 404
    )


def test_concurrent_duplicate_gate(receiving: Receiving) -> None:
    recv = receiving
    order, items, _ = recv.ordered()
    start = Barrier(2)
    payload = {"items": [group(items[0], batch())]}

    def post() -> Response:
        start.wait(timeout=10)
        return recv.receive(order, "duplicate", payload)

    with ThreadPoolExecutor(max_workers=2) as workers:
        a, b = workers.submit(post), workers.submit(post)
        first, second = a.result(timeout=15), b.result(timeout=15)
    assert sorted([first.status_code, second.status_code]) == [200, 201]
    assert first.json() == second.json()
    assert recv.purchasing.tenant.request("GET", f"{recv.path}/movements").json()["total"] == 1


@pytest.mark.parametrize("competitor", ["over_received", "cancel", "retire_listing"])
def test_receive_wins_order_and_catalogue_races(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
    competitor: str,
) -> None:
    recv = receiving
    p = recv.purchasing
    tenant = p.tenant
    order, items, _ = recv.ordered()
    line = tenant.request("GET", order).json()["items"]["items"][0]
    first_locked, waiting, release = Event(), Event(), Event()
    original_write, original_header, original_org = (
        inventory.write_batches,
        order_repo.header,
        organizations.organization,
    )

    def hold_write(db: Session, receipt: InventoryReceipt, batches: list[InventoryBatch]) -> None:
        original_write(db, receipt, batches)
        first_locked.set()
        assert release.wait(10)

    def watch_order(
        db: Session,
        org_id: UUID,
        store_id: UUID,
        order_id: UUID,
        *,
        lock: bool = False,
    ) -> PurchaseOrder | None:
        if lock and first_locked.is_set():
            waiting.set()
        return original_header(db, org_id, store_id, order_id, lock=lock)

    def watch_org(db: Session, org_id: UUID, *, lock: bool = False) -> Organization | None:
        if lock and first_locked.is_set():
            waiting.set()
        return original_org(db, org_id, lock=lock)

    monkeypatch.setattr(inventory, "write_batches", hold_write)
    monkeypatch.setattr(order_repo, "header", watch_order)
    monkeypatch.setattr(organizations, "organization", watch_org)
    quantity = "4" if competitor == "retire_listing" else "3"
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(
            recv.receive, order, "winning", {"items": [group(items[0], batch(quantity))]}
        )
        try:
            assert first_locked.wait(10)
            if competitor == "over_received":
                second = workers.submit(
                    recv.receive, order, "late", {"items": [group(items[0], batch("2"))]}, "manager"
                )
                expected = "over_receiving"
            elif competitor == "cancel":
                second = workers.submit(tenant.request, "POST", f"{order}/cancel", role="manager")
                expected = "order_has_receipts"
            else:
                path = f"{tenant.store_path}/products/{line['store_product_id']}/deactivate"
                second = workers.submit(tenant.request, "POST", path, role="manager")
                expected = "listing_has_stock"
            assert waiting.wait(10)
            assert not second.done()
        finally:
            release.set()
        assert first.result(timeout=15).status_code == 201
        result = second.result(timeout=15)
        assert result.status_code == 409 and result.json()["detail"]["code"] == expected


def test_cancel_first_rejects_waiting_receipt(
    receiving: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    recv = receiving
    tenant = recv.purchasing.tenant
    order, items, _ = recv.ordered()
    locked, waiting, release = Event(), Event(), Event()
    original_guard, original_header = inventory_repo.order_has_receipts, order_repo.header

    def hold_cancel(db: Session, org_id: UUID, store_id: UUID, order_id: UUID) -> bool:
        locked.set()
        assert release.wait(10)
        return original_guard(db, org_id, store_id, order_id)

    def watch_order(
        db: Session,
        org_id: UUID,
        store_id: UUID,
        order_id: UUID,
        *,
        lock: bool = False,
    ) -> PurchaseOrder | None:
        if lock and locked.is_set():
            waiting.set()
        return original_header(db, org_id, store_id, order_id, lock=lock)

    monkeypatch.setattr(inventory_repo, "order_has_receipts", hold_cancel)
    monkeypatch.setattr(order_repo, "header", watch_order)
    with ThreadPoolExecutor(max_workers=2) as workers:
        cancel = workers.submit(tenant.request, "POST", f"{order}/cancel", role="manager")
        try:
            assert locked.wait(10)
            receive = workers.submit(
                recv.receive, order, "cancelled", {"items": [group(items[0], batch())]}
            )
            assert waiting.wait(10)
            assert not receive.done()
        finally:
            release.set()
        assert cancel.result(timeout=15).json()["status"] == "cancelled"
        assert receive.result(timeout=15).json()["detail"]["code"] == "order_not_receivable"


def test_independent_receipts_and_quote_change_progress_concurrently(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recv = receiving
    p = recv.purchasing
    order, items, terms = recv.ordered()
    current = p.tenant.request("GET", order).json()
    supplier = current["supplier_id"]
    second = p.order(supplier)
    second_product, second_listing = p.product(f"INDEPENDENT-{uuid4().hex[:10]}")
    p.terms(supplier, second_product, unit_cost="12.3456")
    item = p.line(second, second_listing, "4")
    assert p.tenant.request("POST", f"{second}/submit").status_code == 200
    locked, release = Event(), Event()
    original = inventory.write_batches

    def hold_first(db: Session, receipt: InventoryReceipt, batches: list[InventoryBatch]) -> None:
        original(db, receipt, batches)
        if str(receipt.purchase_order_id) == current["id"]:
            locked.set()
            assert release.wait(10)

    monkeypatch.setattr(inventory, "write_batches", hold_first)
    with ThreadPoolExecutor(max_workers=3) as workers:
        first = workers.submit(
            recv.receive, order, "hold-first", {"items": [group(items[0], batch())]}
        )
        try:
            assert locked.wait(10)
            update = workers.submit(
                p.tenant.request,
                "PATCH",
                f"{p.suppliers}/{supplier}/products/{terms}",
                role="second_admin",
                body={"unit_cost": "99.99"},
            )
            independently = workers.submit(
                recv.receive, second, "independent", {"items": [group(item, batch())]}, "manager"
            )
            assert update.result(timeout=8).status_code == 200
            result = independently.result(timeout=8)
            assert (
                result.status_code == 201 and result.json()["batches"][0]["unit_cost"] == "12.3456"
            )
            assert not first.done()
        finally:
            release.set()
        assert first.result(timeout=15).json()["batches"][0]["unit_cost"] == "12.3456"


@pytest.mark.parametrize("change", ["grant", "session"])
def test_receiving_rechecks_grants_and_sessions_during_waits(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    recv = receiving
    tenant = recv.purchasing.tenant
    order, items, _ = recv.ordered()
    waiting = Event()
    original_membership = organizations.store_membership

    def observe_user(db: Session, uid: UUID) -> User | None:
        waiting.set()
        return lock_user(db, uid)

    def observe_membership(
        db: Session,
        org_id: UUID,
        store_id: UUID,
        actor: UUID,
        *,
        lock: bool = False,
    ) -> str | None:
        if lock:
            waiting.set()
        return original_membership(db, org_id, store_id, actor, lock=lock)

    with ThreadPoolExecutor(max_workers=1) as workers, Session(tenant.engine) as blocker:
        uid = tenant.users["staff"]
        if change == "session":
            monkeypatch.setattr(catalogue_access, "lock_user", observe_user)
            assert blocker.get(User, uid, with_for_update=True) is not None
            auth = blocker.get(AuthSession, tenant.sessions["staff"], with_for_update=True)
            assert auth is not None
            auth.revoked_at, auth.revocation_reason = datetime.now(UTC), "logout"
        else:
            monkeypatch.setattr(organizations, "store_membership", observe_membership)
            grant = blocker.get(StoreMembership, (tenant.store_id, uid))
            assert grant is not None
            grant.role = "analyst"
        blocker.flush()
        request = workers.submit(
            recv.receive, order, "auth-wait", {"items": [group(items[0], batch())]}
        )
        assert waiting.wait(10)
        assert not request.done()
        blocker.commit()
        assert request.result(timeout=15).status_code == (401 if change == "session" else 403)
    assert tenant.request("GET", order).json()["status"] == "ordered"
    assert tenant.request("GET", f"{recv.path}/receipts").json()["total"] == 0


def test_draft_scope_and_cancellation_uses_receipt_records(receiving: Receiving) -> None:
    recv = receiving
    p = recv.purchasing
    tenant = p.tenant
    supplier = p.supplier()
    product, listing = p.product()
    p.terms(supplier, product)
    order = p.order(supplier)
    item = p.line(order, listing)
    payload = {"items": [group(item, batch())]}
    assert recv.receive(order, "draft", payload).json()["detail"]["code"] == "order_not_receivable"
    assert tenant.request("POST", f"{order}/submit").status_code == 200
    assert (
        recv.receive(
            order.replace(str(tenant.store_id), str(tenant.other_store_id)),
            "draft",
            payload,
            role="admin",
        ).status_code
        == 404
    )
    assert (
        recv.receive(order, "wrong-line", {"items": [group(str(uuid4()), batch())]}).status_code
        == 404
    )
    assert recv.receive(order, "draft", payload).status_code == 201

    id = UUID(order.rsplit("/", 1)[-1])
    with Session(tenant.engine) as db:
        row = db.get(PurchaseOrder, id)
        assert row is not None
        # A stale status produced by an external writer must not permit cancellation.
        row.status = "ordered"
        stock = db.scalar(select(InventoryBatch).where(InventoryBatch.purchase_order_id == id))
        assert stock is not None
        stock.current_quantity = Decimal("3")
        db.commit()
    assert (
        tenant.request("POST", f"{order}/cancel").json()["detail"]["code"] == "order_has_receipts"
    )
    detail = tenant.request("GET", order).json()["items"]["items"][0]
    assert detail["received_quantity"] == "1.000"
