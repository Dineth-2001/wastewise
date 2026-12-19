from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier, Event
from typing import Any, cast
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from httpx import Response
from sqlalchemy import Connection, delete, func, insert, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import ROOT, Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    AuthSession,
    InventoryBatch,
    InventoryBatchLifecycleRequest,
    InventoryBatchStatusEvent,
    InventoryMovement,
    InventoryReceipt,
    Organization,
    StoreMembership,
    StoreProduct,
)
from app.repositories import inventory as repo
from app.repositories import procurement
from app.repositories.auth import lock_user
from app.repositories.inventory_reports import fefo
from app.schemas.inventory import AdjustmentAccepted
from app.services import inventory
from tests.integration.test_catalogue import tenant as tenant
from tests.integration.test_inventory import Receiving, batch, group
from tests.integration.test_inventory import receiving as receiving
from tests.integration.test_procurement import purchasing as purchasing

pytestmark = pytest.mark.integration
HOLD = {"reason": "quality_hold", "notes": "Check packaging"}
RELEASE = {"reason": "hold_resolved", "notes": "Packaging checked"}


def post(stock: Receiving, path: str, key: str, body: object, role: str = "admin") -> Response:
    tenant = stock.purchasing.tenant
    return cast(
        Response,
        tenant.client.post(
            f"{stock.path}/{path}",
            json=body,
            headers=tenant.headers(role) | {"Idempotency-Key": key},
        ),
    )


def opening(lot: str = "Warehouse lot", **fields: object) -> dict[str, object]:
    return {
        "batch_number": lot,
        "quantity": "2",
        "unit_cost": "4.1234",
        "cost_origin": "estimated",
        "expiry_date": "2090-06-01",
    } | fields


def opening_body(listing: str, *batches: dict[str, object]) -> dict[str, Any]:
    return {
        "notes": "Initial stock count",
        "items": [{"store_product_id": listing, "batches": batches}],
    }


def open_batches(stock: Receiving, *batches: dict[str, object]) -> tuple[str, list[str]]:
    _, listing = stock.purchasing.product(f"OPEN-{uuid4().hex[:12]}")
    result = post(stock, "opening-stock", uuid4().hex, opening_body(listing, *batches))
    assert result.status_code == 201, result.text
    return listing, [item["id"] for item in result.json()["batches"]]


def adjustment(delta: str, expected: str) -> dict[str, str]:
    return {
        "quantity_delta": delta,
        "expected_current_quantity": expected,
        "reason": "stock_count_correction",
        "notes": "Checked against count sheet",
    }


def test_opening_stock_sources_and_expired_valuation(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stock = receiving
    p = stock.purchasing
    monkeypatch.setattr(procurement, "clock", lambda _: datetime(2040, 6, 1, 20, tzinfo=UTC))
    _, listing = p.product("EXP", "kg")
    _, second = p.product("SECOND")
    _, empty = p.product("EMPTY")
    payload = opening_body(
        listing,
        opening(quantity="1.500", expiry_date="2040-06-01", manufactured_date="2039-02-01"),
        opening(quantity="1.500", expiry_date="2040-06-01", manufactured_date="2039-02-01"),
    )
    payload["items"].append(
        {
            "store_product_id": second,
            "batches": [
                opening("today", cost_origin="documented", unit_cost="0", expiry_date="2040-06-02"),
            ],
        }
    )
    assert post(stock, "opening-stock", "shared", payload, "staff").status_code == 403
    accepted = post(stock, "opening-stock", "shared", payload)
    assert accepted.status_code == 201, accepted.text
    receipt = accepted.json()
    assert receipt["source_type"] == "opening_stock"
    assert receipt["currency_code"] == "LKR"
    assert (
        receipt["purchase_order_id"]
        is receipt["supplier_id"]
        is receipt["order_status_after"]
        is None
    )
    assert len({row["id"] for row in receipt["batches"]}) == 3
    assert {row["acquisition_cost_origin"] for row in receipt["batches"]} == {
        "estimated",
        "documented",
    }
    assert post(stock, "opening-stock", "shared", payload).json() == receipt
    assert post(stock, "opening-stock", "shared", payload | {"notes": "Changed"}).status_code == 409
    assert p.tenant.request("GET", accepted.headers["location"]).status_code == 200

    # The same actor may use the same key in the purchase-order receipt namespace.
    order, lines, _ = stock.ordered()
    assert (
        stock.receive(
            order, "shared", {"items": [group(lines[0], batch())]}, role="admin"
        ).status_code
        == 201
    )
    expired = p.tenant.request("GET", f"{stock.path}/expiring?view=expired").json()
    assert expired["local_date"] == "2040-06-02"
    assert {item["days_until_expiry"] for item in expired["items"]} == {-1}
    assert all(not row["is_sellable"] for row in expired["items"])
    today = p.tenant.request("GET", f"{stock.path}/expiring?window_days=0").json()
    assert [(item["days_until_expiry"], item["currency_code"]) for item in today["items"]] == [
        (0, "LKR")
    ]
    expiring_id = today["items"][0]["id"]
    held = post(stock, f"batches/{expiring_id}/quarantine", "holds-today", HOLD)
    assert held.status_code == 200, held.text
    with Session(p.tenant.engine) as db:
        assert (
            list(
                db.scalars(
                    fefo(
                        p.tenant.org_id,
                        p.tenant.store_id,
                        UUID(listing),
                        datetime(2040, 6, 2).date(),
                    )
                )
            )
            == []
        )
        organization = db.get(Organization, p.tenant.org_id)
        assert organization is not None
        organization.currency_code = "USD"
        db.commit()
    extra = post(
        stock,
        "opening-stock",
        "new-currency",
        opening_body(
            listing, opening("fresh", quantity="99999999999.999", unit_cost="9999999999.9999")
        ),
    )
    assert extra.status_code == 201, extra.text
    summary = p.tenant.request("GET", f"{stock.path}/summary").json()
    values = {row["store_product_id"]: row for row in summary["items"]}
    assert values[empty]["physical_quantity"] == "0.000"
    assert values[empty]["valuations"] == []
    assert values[listing]["physical_quantity"] == "100000000002.999"
    assert values[listing]["sellable_quantity"] == "99999999999.999"
    assert values[listing]["expired_quantity"] == "3.000"
    assert values[second]["quarantined_quantity"] == "2.000"
    assert values[second]["sellable_quantity"] == "0.000"
    assert values[listing]["valuations"] == [
        {
            "currency_code": "LKR",
            "inventory_value": "12.3702",
            "sellable_inventory_value": "0.0000",
            "expired_inventory_value": "12.3702",
        },
        {
            "currency_code": "USD",
            "inventory_value": "999999999999980000000.0000",
            "sellable_inventory_value": "999999999999980000000.0000",
            "expired_inventory_value": "0.0000",
        },
    ]
    beyond = p.tenant.request("GET", f"{stock.path}/summary?offset=1000").json()
    assert beyond["items"] == [] and beyond["total"] == summary["total"]


def test_adjustment_closure_and_lifecycle_replay(receiving: Receiving) -> None:
    stock = receiving
    _, (first, other) = open_batches(stock, opening("first"), opening("second"))
    base = f"batches/{first}"
    hold = post(stock, f"{base}/quarantine", "same", HOLD)
    assert hold.status_code == 200, hold.text
    no_op = post(stock, f"{base}/quarantine", "noop", HOLD)
    assert no_op.json() == {
        "batch_id": first,
        "changed": False,
        "event": None,
        "resulting_status": "quarantined",
    }
    released = post(stock, f"{base}/release", "same", RELEASE)
    assert released.status_code == 200 and released.json()["changed"]
    assert post(stock, f"{base}/quarantine", "same", HOLD).json() == hold.json()
    assert post(stock, f"{base}/quarantine", "noop", HOLD).json() == no_op.json()
    assert post(stock, f"batches/{other}/quarantine", "same", HOLD).status_code == 409
    assert (
        post(stock, f"{base}/quarantine", "same", HOLD | {"notes": "different"}).status_code == 409
    )

    endpoint = f"{base}/adjustments"
    accepted = post(stock, endpoint, "increase", adjustment("1", "2"))
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["quantity_after"] == "3.000"
    assert (
        post(stock, endpoint, "stale", adjustment("1", "2")).json()["detail"]["code"]
        == "stale_inventory_balance"
    )
    assert (
        post(stock, endpoint, "insufficient", adjustment("-4", "3")).json()["detail"]["code"]
        == "insufficient_physical_stock"
    )
    assert post(stock, endpoint, "fraction", adjustment("0.2", "3")).status_code == 422
    assert (
        post(stock, f"batches/{other}/adjustments", "increase", adjustment("1", "2")).status_code
        == 409
    )
    closed = post(stock, endpoint, "close", adjustment("-3", "3"))
    assert closed.status_code == 201 and closed.json()["status_after"] == "closed"
    assert post(stock, endpoint, "increase", adjustment("1", "2")).json() == accepted.json()
    assert post(stock, endpoint, "reopen", adjustment("1", "0")).status_code == 409
    assert post(stock, f"{base}/release", "same", RELEASE).json() == released.json()
    request = stock.purchasing.tenant.request
    history = request("GET", f"{stock.path}/{base}/status-history").json()
    assert [(row["sequence"], row["new_status"]) for row in history["items"]] == [
        (3, "closed"),
        (2, "available"),
        (1, "quarantined"),
    ]
    assert request("GET", f"{stock.path}/movements?batch_id={first}").json()["total"] == 3
    assert (
        request("GET", f"{stock.path}/reconciliation?batch_id={first}").json()["items"][0]["issues"]
        == []
    )


def test_expired_quarantine_and_adjustment(receiving: Receiving) -> None:
    stock = receiving
    _, (batch_id,) = open_batches(stock, opening(expiry_date="2000-01-02"))
    path = f"batches/{batch_id}"
    assert post(stock, f"{path}/quarantine", "hold", HOLD).status_code == 200
    assert post(stock, f"{path}/release", "release", RELEASE).status_code == 409
    corrected = post(stock, f"{path}/adjustments", "positive", adjustment("1", "2"))
    assert corrected.status_code == 201 and corrected.json()["status_after"] == "quarantined"
    result = stock.purchasing.tenant.request("GET", f"{stock.path}/summary").json()["items"][0]
    assert result["expired_quantity"] == result["quarantined_quantity"] == "3.000"
    assert result["sellable_quantity"] == "0.000"


def test_reconciliation_cursor_and_missing_opening(receiving: Receiving) -> None:
    stock = receiving
    _, ids = open_batches(stock, opening("a"), opening("b"), opening("c"))
    ids.sort()
    tenant = stock.purchasing.tenant
    with Session(tenant.engine) as db:
        db.execute(delete(InventoryMovement).where(InventoryMovement.batch_id == UUID(ids[1])))
        db.commit()
    page = tenant.request("GET", f"{stock.path}/reconciliation?mismatch_only=true&limit=1")
    assert page.status_code == 200, page.text
    assert page.json() == {"items": [], "scanned_count": 1, "next_after_batch_id": ids[0]}
    result = tenant.request(
        "GET",
        f"{stock.path}/reconciliation?mismatch_only=true&limit=1&after_batch_id={ids[0]}",
    ).json()["items"][0]
    assert result["issues"] == ["balance_mismatch", "missing_opening"]
    assert result["difference"] == "2.000"
    with Session(tenant.engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(InventoryMovement)
                .where(InventoryMovement.batch_id == UUID(ids[1]))
            )
            == 0
        )


def test_lifecycle_scope_constraints_and_atomic_failure(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stock = receiving
    tenant = stock.purchasing.tenant
    _, (batch_id, second_id) = open_batches(stock, opening("a"), opening("b"))
    path = f"batches/{batch_id}/quarantine"
    original = inventory.lifecycle_result

    def fail(*args: object) -> Any:
        raise RuntimeError("synthetic private details")

    with monkeypatch.context() as patch:
        patch.setattr(inventory, "lifecycle_result", fail)
        rejected = post(stock, path, "hold", HOLD)
        assert rejected.status_code == 500
        assert "synthetic" not in rejected.text
    assert inventory.lifecycle_result is original
    assert tenant.request("GET", f"{stock.path}/batches/{batch_id}").json()["status"] == "available"
    assert (
        tenant.request("GET", f"{stock.path}/batches/{batch_id}/status-history").json()["total"]
        == 0
    )
    success = post(stock, path, "hold", HOLD)
    assert success.status_code == 200, success.text
    event_id = UUID(success.json()["event"]["id"])
    values = {
        "organization_id": tenant.org_id,
        "store_id": tenant.store_id,
        "batch_id": UUID(batch_id),
        "performed_by": tenant.users["admin"],
        "operation": "quarantine",
        "idempotency_key": "sql",
        "request_fingerprint": b"x" * 32,
        "fingerprint_version": 1,
        "resulting_status": "quarantined",
        "event_previous_status": "available",
    }
    with Session(tenant.engine) as db:
        for change, name in (
            ({"store_id": tenant.other_store_id}, "fk_inventory_lifecycle_requests_batch"),
            ({"organization_id": tenant.other_org_id}, "fk_inventory_lifecycle_requests_batch"),
            ({"resulting_status": "available"}, "ck_inventory_batch_lifecycle_requests_result"),
            ({"operation": "other"}, "ck_inventory_batch_lifecycle_requests_result"),
            ({"status_event_id": event_id}, "uq_inventory_lifecycle_requests_event"),
        ):
            with pytest.raises(IntegrityError) as error, db.begin_nested():
                db.execute(insert(InventoryBatchLifecycleRequest).values(**(values | change)))
            assert isinstance(error.value.orig, psycopg.Error)
            assert error.value.orig.diag.constraint_name == name
        # Temporarily detach the valid link so uniqueness does not mask the composite FK.
        db.execute(
            delete(InventoryBatchLifecycleRequest).where(
                InventoryBatchLifecycleRequest.status_event_id == event_id
            )
        )
        for change in (
            {"batch_id": UUID(second_id)},
            {"performed_by": tenant.users["manager"]},
            {
                "operation": "release",
                "resulting_status": "available",
                "event_previous_status": "quarantined",
            },
        ):
            with pytest.raises(IntegrityError) as error, db.begin_nested():
                db.execute(
                    insert(InventoryBatchLifecycleRequest).values(
                        **(values | {"status_event_id": event_id} | change)
                    )
                )
            assert isinstance(error.value.orig, psycopg.Error)
            assert error.value.orig.diag.constraint_name == "fk_inventory_lifecycle_requests_event"
        db.rollback()


def test_concurrent_lifecycle_duplicates_and_independent_batches(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stock = receiving
    _, (first,) = open_batches(stock, opening("a"))
    _, (second,) = open_batches(stock, opening("b"))
    start = Barrier(2)

    def request() -> Response:
        start.wait(timeout=10)
        return post(stock, f"batches/{first}/quarantine", "duplicate", HOLD)

    with ThreadPoolExecutor(max_workers=2) as workers:
        a, b = workers.submit(request), workers.submit(request)
        assert a.result(15).json() == b.result(15).json()
    locked, finish = Event(), Event()
    change = inventory.change_status

    def pause(db: Session, row: InventoryBatch, *args: Any) -> InventoryBatchStatusEvent:
        if str(row.id) == first:
            locked.set()
            assert finish.wait(10)
        return change(db, row, *args)

    monkeypatch.setattr(inventory, "change_status", pause)
    with ThreadPoolExecutor(max_workers=2) as workers:
        a = workers.submit(post, stock, f"batches/{first}/release", "held", RELEASE)
        try:
            assert locked.wait(10)
            b = workers.submit(
                post, stock, f"batches/{second}/quarantine", "other", HOLD, "manager"
            )
            assert b.result(8).status_code == 200
        finally:
            finish.set()
        assert a.result(15).status_code == 200


def test_opening_constraints_and_fefo(receiving: Receiving) -> None:
    stock = receiving
    tenant = stock.purchasing.tenant
    _, listing = stock.purchasing.product("FEFO")
    _, other_listing = stock.purchasing.product("OTHER-LISTING")
    invalid = post(
        stock,
        "opening-stock",
        "bad",
        opening_body(listing, opening("valid"), opening("bad", expiry_date=None)),
    )
    assert invalid.status_code == 422
    assert tenant.request("GET", f"{stock.path}/receipts").json()["total"] == 0
    result = post(
        stock,
        "opening-stock",
        "opening",
        opening_body(
            listing,
            opening("late"),
            opening("tie1", expiry_date="2080-01-01"),
            opening("tie2", expiry_date="2080-01-01"),
            opening("past", expiry_date="2000-01-01"),
        ),
    )
    assert result.status_code == 201, result.text
    stored = {item["batch_number"]: UUID(item["id"]) for item in result.json()["batches"]}
    initial = UUID(result.json()["id"])
    order, lines, _ = stock.ordered()
    proc = stock.receive(order, "proc", {"items": [group(lines[0], batch())]}).json()
    with Session(tenant.engine) as db:
        query = fefo(tenant.org_id, tenant.store_id, UUID(listing), datetime(2060, 1, 1).date())
        assert [row.id for row in db.scalars(query)] == [
            *sorted([stored["tie1"], stored["tie2"]]),
            stored["late"],
        ]
        table = InventoryBatch
        original = db.get(table, stored["late"])
        assert original is not None
        base = {
            "organization_id": tenant.org_id,
            "store_id": tenant.store_id,
            "receipt_id": initial,
            "store_product_id": UUID(listing),
            "source_type": "opening_stock",
            "acquisition_cost_origin": "estimated",
            "batch_number": "raw",
            "initial_quantity": 1,
            "current_quantity": 1,
            "received_at": original.received_at,
            "unit_cost": 0,
        }
        for changes, name in (
            ({"receipt_id": UUID(proc["id"])}, "fk_inventory_batches_source_receipt"),
            ({"store_product_id": uuid4()}, "fk_inventory_batches_listing"),
            ({"purchase_order_item_id": UUID(lines[0])}, "ck_inventory_batches_source"),
        ):
            with pytest.raises(IntegrityError) as err, db.begin_nested():
                db.execute(insert(table).values(**(base | changes)))
            assert isinstance(err.value.orig, psycopg.Error)
            assert err.value.orig.diag.constraint_name == name
        with pytest.raises(IntegrityError) as err, db.begin_nested():
            db.execute(
                text("UPDATE inventory_batches SET store_product_id = :listing WHERE id = :id"),
                {"listing": other_listing, "id": proc["batches"][0]["id"]},
            )
        assert isinstance(err.value.orig, psycopg.Error)
        assert err.value.orig.diag.constraint_name == "fk_inventory_batches_order_item"
        db.rollback()


def migration_config(
    connection: Connection, database_configuration: DatabaseTestSettings
) -> Config:
    verify_test_connection(connection, database_configuration, Settings())
    config = Config(str(ROOT / "backend/alembic.ini"))
    config.attributes.update(connection=connection, test_configuration=database_configuration)
    return config


def test_0005_legacy_receipt_round_trip(
    receiving: Receiving,
    database_configuration: DatabaseTestSettings,
) -> None:
    stock = receiving
    receipts = []
    for quantity in ("2", "4"):
        order, lines, _ = stock.ordered()
        payload = {"items": [group(lines[0], batch(quantity))]}
        result = stock.receive(order, quantity, payload)
        assert result.status_code == 201
        receipts.append((order, quantity, payload, result.json()))
    tenant = stock.purchasing.tenant
    with tenant.engine.begin() as connection:
        config = migration_config(connection, database_configuration)
        command.downgrade(config, "0004")
        assert MigrationContext.configure(connection).get_current_revision() == "0004"
        original_rows = connection.execute(
            text(
                "SELECT id, request_fingerprint, fingerprint_version, received_at "
                "FROM inventory_receipts ORDER BY id"
            )
        ).all()
        command.upgrade(config, "0005")
        assert (
            connection.execute(
                text(
                    "SELECT id, request_fingerprint, fingerprint_version, received_at "
                    "FROM inventory_receipts ORDER BY id"
                )
            ).all()
            == original_rows
        )
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM inventory_receipts "
                    "WHERE source_type = 'purchase_order' AND currency_code = 'LKR'"
                )
            )
            == 2
        )
        command.upgrade(config, "0006")
        command.check(config)
    for order, key, payload, expected in receipts:
        replay = stock.receive(order, key, payload)
        assert replay.status_code == 200 and replay.json() == expected


@pytest.mark.parametrize("kind", ["opening", "adjustment", "event", "noop"])
def test_0005_downgrade_rejects_incompatible_data(
    receiving: Receiving,
    database_configuration: DatabaseTestSettings,
    kind: str,
) -> None:
    stock = receiving
    if kind == "opening":
        open_batches(stock, opening())
    else:
        order, lines, _ = stock.ordered()
        receipt = stock.receive(order, "legacy", {"items": [group(lines[0], batch("2"))]})
        path = f"batches/{receipt.json()['batches'][0]['id']}"
        if kind == "adjustment":
            assert (
                post(stock, f"{path}/adjustments", "fix", adjustment("1", "2")).status_code == 201
            )
        elif kind == "event":
            assert post(stock, f"{path}/quarantine", "hold", HOLD).status_code == 200
        else:
            assert post(stock, f"{path}/release", "noop", RELEASE).json()["event"] is None
    with stock.purchasing.tenant.engine.connect() as connection:
        config = migration_config(connection, database_configuration)
        command.downgrade(config, "0005")
        if kind == "event":
            connection.execute(delete(InventoryBatchLifecycleRequest))
        statements = [
            select(func.count()).select_from(table)
            for table in (
                InventoryReceipt,
                InventoryBatch,
                InventoryMovement,
                InventoryBatchStatusEvent,
                InventoryBatchLifecycleRequest,
            )
        ]
        before = [connection.scalar(statement) for statement in statements]
        if kind == "noop":
            assert before[-2:] == [0, 1]
        with (
            pytest.raises(RuntimeError, match="Inventory history cannot be represented"),
            connection.begin_nested(),
        ):
            command.downgrade(config, "0004")
        assert MigrationContext.configure(connection).get_current_revision() == "0005"
        assert [connection.scalar(statement) for statement in statements] == before
        command.upgrade(config, "0006")
        command.check(config)
        connection.rollback()


@pytest.mark.parametrize("competitor", ["adjust", "quarantine", "close"])
def test_concurrent_batch_operations(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
    competitor: str,
) -> None:
    stock = receiving
    _, (batch_id,) = open_batches(stock, opening())
    path = f"batches/{batch_id}"
    start = Barrier(2)
    lock = repo.lock_listings

    def synchronized_lock(*args: Any) -> dict[UUID, StoreProduct]:
        start.wait(timeout=10)
        return lock(*args)

    monkeypatch.setattr(repo, "lock_listings", synchronized_lock)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(post, stock, f"{path}/adjustments", "a", adjustment("-1", "2"))
        if competitor == "quarantine":
            b = pool.submit(post, stock, f"{path}/quarantine", "b", HOLD, "manager")
        else:
            args = adjustment("-1" if competitor == "adjust" else "-2", "2")
            b = pool.submit(post, stock, f"{path}/adjustments", "b", args, "manager")
        first, second = a.result(15), b.result(15)
    if competitor == "quarantine":
        assert (first.status_code, second.status_code) == (201, 200)
        assert (
            stock.purchasing.tenant.request("GET", f"{stock.path}/{path}").json()["status"]
            == "quarantined"
        )
    else:
        assert sorted([first.status_code, second.status_code]) == [201, 409]
    result = stock.purchasing.tenant.request(
        "GET", f"{stock.path}/reconciliation?batch_id={batch_id}"
    ).json()["items"][0]
    assert result["issues"] == []


def test_same_actor_adjustment_key_concurrently_reused(receiving: Receiving) -> None:
    stock = receiving
    _, (first, second) = open_batches(stock, opening("first"), opening("second"))
    start = Barrier(2)

    def submit(batch_id: str) -> Response:
        start.wait(10)
        return post(stock, f"batches/{batch_id}/adjustments", "cross-batch", adjustment("1", "2"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(submit, first), pool.submit(submit, second)
        assert sorted([a.result(15).status_code, b.result(15).status_code]) == [201, 409]


@pytest.mark.parametrize("change", ["grant", "session"])
def test_inventory_waiting_mutation_rechecks_authorization(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    stock = receiving
    tenant = stock.purchasing.tenant
    _, (batch_id,) = open_batches(stock, opening())
    entered = Event()
    from app.services import catalogue_access

    original = lock_user

    def watched(db: Session, user_id: UUID) -> Any:
        entered.set()
        return original(db, user_id)

    monkeypatch.setattr(catalogue_access, "lock_user", watched)
    with ThreadPoolExecutor(max_workers=1) as pool, Session(tenant.engine) as writer:
        assert lock_user(writer, tenant.users["manager"]) is not None
        pending = pool.submit(
            post, stock, f"batches/{batch_id}/quarantine", "held", HOLD, "manager"
        )
        assert entered.wait(10)
        if change == "grant":
            grant = writer.get(StoreMembership, (tenant.store_id, tenant.users["manager"]))
            assert grant is not None
            grant.role = "analyst"
        else:
            session = writer.get(AuthSession, tenant.sessions["manager"])
            assert session is not None
            session.revoked_at = datetime.now(UTC)
            session.revocation_reason = "logout"
        writer.commit()
        assert pending.result(10).status_code == (403 if change == "grant" else 401)
    assert (
        tenant.request("GET", f"{stock.path}/batches/{batch_id}/status-history").json()["total"]
        == 0
    )


def test_opening_stock_coordinates_with_retirement(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stock = receiving
    tenant = stock.purchasing.tenant
    _, listing = stock.purchasing.product("RETIRE")
    wrote, waiting, finish = Event(), Event(), Event()
    write = inventory.write_batches
    from app.repositories import organizations

    lookup = organizations.organization

    def held(db: Session, receipt: InventoryReceipt, batches: list[InventoryBatch]) -> None:
        write(db, receipt, batches)
        wrote.set()
        assert finish.wait(10)

    def watch(db: Session, org_id: UUID, *, lock: bool = False) -> Any:
        if lock:
            waiting.set()
        return lookup(db, org_id, lock=lock)

    monkeypatch.setattr(inventory, "write_batches", held)
    monkeypatch.setattr(organizations, "organization", watch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(post, stock, "opening-stock", "race", opening_body(listing, opening()))
        try:
            assert wrote.wait(10)
            b = pool.submit(
                tenant.request,
                "POST",
                f"{tenant.store_path}/products/{listing}/deactivate",
                role="second_admin",
            )
            assert waiting.wait(10)
        finally:
            finish.set()
        assert a.result(12).status_code == 201
        assert b.result(12).status_code == 409


def test_inventory_history_access_after_closure_and_retirement(receiving: Receiving) -> None:
    stock = receiving
    tenant = stock.purchasing.tenant
    listing, (batch_id,) = open_batches(stock, opening())
    path = f"batches/{batch_id}"
    assert post(stock, f"{path}/quarantine", "hold", HOLD, "manager").status_code == 200
    accepted = post(stock, f"{path}/adjustments", "clear", adjustment("-2", "2"), "manager")
    assert accepted.status_code == 201
    assert (
        tenant.request("POST", f"{tenant.store_path}/products/{listing}/deactivate").status_code
        == 204
    )
    assert (
        post(stock, f"{path}/adjustments", "clear", adjustment("-2", "2"), "manager").json()
        == accepted.json()
    )
    assert (
        post(stock, "opening-stock", "inactive", opening_body(listing, opening())).status_code
        == 409
    )
    assert tenant.request("POST", f"{tenant.store_path}/deactivate").status_code == 204
    history = f"{stock.path}/{path}/status-history"
    assert tenant.request("GET", history).status_code == 404
    assert tenant.request("GET", f"{history}?include_inactive_store=true").json()["total"] == 2
    assert (
        tenant.request("GET", f"{history}?include_inactive_store=true", role="manager").status_code
        == 403
    )
    assert tenant.request("GET", f"{stock.path}/summary").status_code == 404
    assert (
        post(stock, f"{path}/adjustments", "clear", adjustment("-2", "2"), "manager").status_code
        == 404
    )


def test_fefo_nulls_and_expiry_non_expiring(receiving: Receiving) -> None:
    stock = receiving
    tenant = stock.purchasing.tenant
    product = tenant.request(
        "POST",
        f"{tenant.path}/products",
        body=tenant.product_body("SHELF") | {"is_perishable": False},
    )
    assert product.status_code == 201
    listing = tenant.listing(product.json()["id"])
    result = post(
        stock,
        "opening-stock",
        "dates",
        opening_body(
            listing,
            opening("undated", expiry_date=None),
            opening("dated", expiry_date="2080-06-01"),
        ),
    )
    assert result.status_code == 201
    with Session(tenant.engine) as db:
        query = fefo(tenant.org_id, tenant.store_id, UUID(listing), datetime(2070, 1, 1).date())
        assert [row.batch_number for row in db.scalars(query)] == ["dated", "undated"]
    response = tenant.request("GET", f"{stock.path}/expiring?view=non_expiring").json()
    assert [(item["batch_number"], item["days_until_expiry"]) for item in response["items"]] == [
        ("undated", None)
    ]


@pytest.mark.parametrize("delta", ["0", "-0.000", "NaN", "Infinity", "0.0001", "100000000000"])
def test_invalid_adjustment_decimals(delta: str) -> None:
    from pydantic import ValidationError

    from app.schemas.inventory import AdjustmentCreate

    with pytest.raises(ValidationError):
        AdjustmentCreate.model_validate(adjustment(delta, "2"))


def test_inventory_mutation_limits_and_scope(receiving: Receiving) -> None:
    stock = receiving
    tenant = stock.purchasing.tenant
    listing, (batch_id,) = open_batches(stock, opening())
    paths = (
        ("opening-stock", 256 * 1024, opening_body(listing, opening())),
        (f"batches/{batch_id}/adjustments", 16 * 1024, adjustment("1", "2")),
        (f"batches/{batch_id}/quarantine", 16 * 1024, HOLD),
        (f"batches/{batch_id}/release", 16 * 1024, RELEASE),
    )
    for suffix, limit, payload in paths:
        path = f"{stock.path}/{suffix}"
        headers = list(tenant.headers().items())
        assert tenant.client.post(path, json=payload, headers=headers).status_code == 422
        repeated = headers + [("Idempotency-Key", "same"), ("Idempotency-Key", "same")]
        assert tenant.client.post(path, json=payload, headers=repeated).status_code == 422
        streamed = tenant.client.post(
            path,
            headers=headers + [("Idempotency-Key", "size"), ("Content-Type", "application/json")],
            content=iter([b"{", b" " * limit]),
        )
        assert streamed.status_code == 413
    other_path = f"{tenant.path}/stores/{tenant.other_store_id}/inventory"
    scoped_headers = tenant.headers() | {"Idempotency-Key": "wrong-store"}
    assert (
        tenant.client.post(
            f"{other_path}/opening-stock",
            headers=scoped_headers,
            json=opening_body(listing, opening()),
        ).status_code
        == 404
    )
    assert (
        tenant.client.post(
            f"{other_path}/batches/{batch_id}/release", headers=scoped_headers, json=RELEASE
        ).status_code
        == 404
    )
    assert (
        post(
            stock, f"batches/{batch_id}/release", "wrong-tenant", RELEASE, "other_admin"
        ).status_code
        == 404
    )
    assert tenant.request("GET", f"{stock.path}/reconciliation", role="staff").status_code == 403
    assert tenant.request("GET", f"{stock.path}/summary", role="staff").status_code == 200


def test_opening_and_adjustment_rollback_after_flush(
    receiving: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stock = receiving
    _, listing = stock.purchasing.product("ROLLBACK")
    tenant = stock.purchasing.tenant
    payload = opening_body(listing, opening())

    def fail(*args: object, **kwargs: object) -> Any:
        raise OperationalError(
            "private SQL", {"secret": "private-value"}, RuntimeError("private driver")
        )

    with monkeypatch.context() as patch:
        patch.setattr(inventory, "opening_accepted", fail)
        failure = post(stock, "opening-stock", "atomic", payload)
        assert failure.status_code == 500
        assert "private" not in failure.text
    assert tenant.request("GET", f"{stock.path}/receipts").json()["total"] == 0
    receipt = post(stock, "opening-stock", "atomic", payload)
    assert receipt.status_code == 201
    batch_id = receipt.json()["batches"][0]["id"]
    with monkeypatch.context() as patch:
        patch.setattr(AdjustmentAccepted, "model_validate", fail)
        failure = post(stock, f"batches/{batch_id}/adjustments", "atomic", adjustment("-2", "2"))
        assert failure.status_code == 500
        assert "private" not in failure.text
    detail = tenant.request("GET", f"{stock.path}/batches/{batch_id}").json()
    assert detail["status"] == "available" and detail["current_quantity"] == "2.000"
    assert (
        tenant.request("GET", f"{stock.path}/batches/{batch_id}/status-history").json()["total"]
        == 0
    )
    assert tenant.request("GET", f"{stock.path}/movements").json()["total"] == 1
    result = post(stock, f"batches/{batch_id}/adjustments", "atomic", adjustment("-2", "2"))
    assert result.status_code == 201 and result.json()["status_after"] == "closed"
