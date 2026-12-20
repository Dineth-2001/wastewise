from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from threading import Barrier, Event
from time import monotonic
from typing import Any, cast
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.migration import MigrationContext
from httpx import Response
from sqlalchemy import delete, insert, select, text
from sqlalchemy.exc import DataError, IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    AuthSession,
    InventoryBatch,
    InventoryMovement,
    Organization,
    StoreMembership,
    StoreProduct,
    WasteRecord,
)
from app.repositories import inventory as inventory_repo
from app.repositories import organizations, procurement
from app.repositories.auth import lock_user
from app.services import catalogue_access, waste
from tests.integration.test_catalogue import tenant as tenant
from tests.integration.test_inventory import Receiving, batch, group
from tests.integration.test_inventory import receiving as receiving
from tests.integration.test_inventory_operations import (
    HOLD,
    RELEASE,
    adjustment,
    migration_config,
    opening,
    opening_body,
    post,
)
from tests.integration.test_procurement import purchasing as purchasing
from tests.integration.test_sales import batch_path, item, seed, sell
from tests.integration.test_sales import selling as selling

pytestmark = pytest.mark.integration


@pytest.fixture
def disposing(
    selling: Receiving, database_configuration: DatabaseTestSettings
) -> Iterator[Receiving]:
    yield selling
    tenant = selling.purchasing.tenant
    with Session(tenant.engine) as db:
        verify_test_connection(db.connection(), database_configuration, Settings())
        db.execute(
            delete(InventoryMovement).where(
                InventoryMovement.organization_id == tenant.org_id,
                InventoryMovement.movement_type == "WASTE",
            )
        )
        db.execute(delete(WasteRecord).where(WasteRecord.organization_id == tenant.org_id))
        db.commit()


def endpoint(stock: Receiving) -> str:
    return f"{stock.purchasing.tenant.store_path}/waste-records"


def discard(
    stock: Receiving,
    key: str,
    batch_id: str,
    quantity: str = "1",
    reason: str = "damaged",
    role: str = "admin",
    **extra: object,
) -> Response:
    tenant = stock.purchasing.tenant
    return cast(
        Response,
        tenant.client.post(
            endpoint(stock),
            headers=tenant.headers(role) | {"Idempotency-Key": key},
            json={"batch_id": batch_id, "quantity": quantity, "reason": reason} | extra,
        ),
    )


def test_waste_cost_quarantine_closure_history_and_reconciliation(disposing: Receiving) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    listing, ids = seed(
        stock,
        opening("fractional", quantity="1.125", unit_cost="0.2004", cost_origin="estimated"),
        unit="kg",
    )
    with Session(tenant.engine) as db:
        organization = db.get(Organization, tenant.org_id)
        assert organization is not None
        organization.currency_code = "USD"
        db.commit()
    batch_id = ids["fractional"]
    path = f"batches/{batch_id}"
    held = post(stock, f"{path}/quarantine", "hold", HOLD)
    assert held.status_code == 200
    first = discard(
        stock,
        "observed",
        batch_id,
        "0.125",
        "quality_issue",
        "staff",
        notes="  Container contaminated  ",
    )
    assert first.status_code == 201, first.text
    record = first.json()
    assert record["quantity"] == "0.125" and record["notes"] == "Container contaminated"
    assert record["unit_acquisition_cost"] == "0.2004" and record["waste_cost"] == "0.0251"
    assert (record["acquisition_currency_code"], record["acquisition_cost_origin"]) == (
        "LKR",
        "estimated",
    )
    assert record["recorded_by"] == str(tenant.users["staff"])
    current = tenant.request("GET", batch_path(stock, batch_id)).json()
    assert (current["status"], current["current_quantity"]) == ("quarantined", "1.000")
    assert (
        tenant.request(
            "PATCH", f"{tenant.store_path}/products/{listing}", body={"selling_price": "999"}
        ).status_code
        == 200
    )
    closed = discard(stock, "finish", batch_id, "1", "spoiled")
    assert closed.status_code == 201, closed.text
    assert discard(stock, "again", batch_id).json()["detail"]["code"] == "batch_closed"
    assert post(stock, f"{path}/quarantine", "hold", HOLD).json() == held.json()
    events = tenant.request("GET", f"{batch_path(stock, batch_id)}/status-history").json()["items"]
    assert [e["sequence"] for e in events] == [2, 1]
    assert (
        events[0]["reason"] == "zero_balance"
        and events[0]["occurred_at"] == closed.json()["wasted_at"]
    )
    moves = tenant.request("GET", f"{stock.path}/movements?movement_type=WASTE").json()
    assert moves["total"] == 2
    movement = next(m for m in moves["items"] if m["id"] == record["movement_id"])
    assert movement["waste_record_id"] == record["id"] and movement["quantity_delta"] == "-0.125"
    assert movement["occurred_at"] == record["wasted_at"] and movement["reason"] is None
    assert movement["sale_allocation_id"] is None
    reconciled = tenant.request("GET", f"{stock.path}/reconciliation?batch_id={batch_id}").json()
    assert reconciled["items"][0]["issues"] == []
    assert tenant.request("GET", first.headers["location"], role="analyst").json() == record
    listing_row = tenant.request("GET", f"{tenant.store_path}/products/{listing}").json()
    for filt in (
        f"product_id={listing_row['product_id']}",
        f"store_product_id={listing}",
        f"batch_id={batch_id}",
        "acquisition_currency_code=LKR",
    ):
        page = tenant.request("GET", f"{endpoint(stock)}?{filt}&limit=1").json()
        assert page["total"] == 2 and page["items"][0]["id"] == closed.json()["id"]
    for filt in ("reason=quality_issue", f"recorded_by={tenant.users['staff']}"):
        assert tenant.request("GET", f"{endpoint(stock)}?{filt}").json()["items"] == [record]
    assert tenant.request("GET", f"{endpoint(stock)}?offset=90").json()["total"] == 2
    assert (
        tenant.request("GET", f"{endpoint(stock)}?wasted_to={record['wasted_at']}").json()["total"]
        == 0
    )
    assert (
        tenant.request("GET", f"{endpoint(stock)}?wasted_from={record['wasted_at']}").json()[
            "total"
        ]
        == 2
    )


def test_expiry_reasons_and_exact_batch_selection(
    disposing: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    listing, ids = seed(
        stock,
        opening("today", quantity="1", expiry_date="2080-01-02"),
        opening("expired", expiry_date="2080-01-01"),
        opening("spare", quantity="5"),
    )
    response = tenant.request(
        "POST",
        f"{tenant.path}/products",
        body=tenant.product_body("NO-DATE") | {"is_perishable": False},
    )
    assert response.status_code == 201
    _, stable = seed(
        stock, opening("undated", expiry_date=None), listing=tenant.listing(response.json()["id"])
    )
    monkeypatch.setattr(procurement, "clock", lambda _: datetime(2080, 1, 1, 20, tzinfo=UTC))
    for label in (ids["today"], stable["undated"]):
        failure = discard(stock, "bad-expiry", label, reason="expired")
        assert (
            failure.status_code == 409
            and failure.json()["detail"]["code"] == "invalid_waste_expiry_reason"
        )
    assert discard(stock, "expires", ids["expired"], reason="expired").status_code == 201
    assert discard(stock, "no-whole", ids["today"], "0.25").status_code == 422
    assert discard(stock, "missing-note", ids["today"], reason="quality_issue").status_code == 422
    assert discard(stock, "missing-other", ids["today"], reason="other").status_code == 422
    result = discard(stock, "exact", ids["today"], "2")
    assert (
        result.status_code == 409
        and result.json()["detail"]["code"] == "insufficient_physical_stock"
    )
    assert discard(stock, "observed-today", ids["today"], reason="damaged").status_code == 201
    assert (
        discard(
            stock,
            "nonperishable",
            stable["undated"],
            reason="other",
            notes="Contaminated shipment packaging",
        ).status_code
        == 201
    )
    assert (
        tenant.request("GET", batch_path(stock, ids["spare"])).json()["current_quantity"] == "5.000"
    )
    with Session(tenant.engine) as db:
        db.execute(
            text("UPDATE store_products SET is_active=false WHERE id=:id"), {"id": UUID(listing)}
        )
        db.commit()
    failure = discard(stock, "inactive", ids["spare"])
    assert (
        failure.status_code == 409
        and failure.json()["detail"]["code"] == "inactive_inventory_resource"
    )


def test_waste_replay_after_adjustment_sale_expiry_and_retirement(
    disposing: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    listing, ids = seed(
        stock,
        opening("replay", quantity="3", expiry_date="2090-01-01"),
        opening("other", quantity="1"),
    )
    batch_id = ids["replay"]
    first = discard(stock, "same", batch_id, role="staff")
    assert (
        first.status_code == 201
        and discard(stock, "same", batch_id, "1.000", role="staff", notes=None).json()
        == first.json()
    )
    assert (
        discard(stock, "same", ids["other"], role="staff").json()["detail"]["code"]
        == "idempotency_conflict"
    )
    assert (
        post(stock, f"batches/{batch_id}/adjustments", "increase", adjustment("1", "2")).status_code
        == 201
    )
    assert sell(stock, "sale", item(listing, "2")).status_code == 201
    # FEFO may have consumed a unit from the second batch first when both have equal expiry.
    for label in ids.values():
        row = tenant.request("GET", batch_path(stock, label)).json()
        if Decimal(row["current_quantity"]) > 0:
            assert (
                discard(stock, f"finish-{label}", label, row["current_quantity"]).status_code == 201
            )
    monkeypatch.setattr(procurement, "clock", lambda _: datetime(2099, 1, 1, tzinfo=UTC))
    assert (
        tenant.request("POST", f"{tenant.store_path}/products/{listing}/deactivate").status_code
        == 204
    )
    assert discard(stock, "same", batch_id, role="staff").json() == first.json()
    with Session(tenant.engine) as db:
        membership = db.get(StoreMembership, (tenant.store_id, tenant.users["staff"]))
        assert membership is not None
        membership.role = "analyst"
        db.commit()
    assert discard(stock, "same", batch_id, role="staff").status_code == 403
    assert tenant.request("POST", f"{tenant.store_path}/deactivate").status_code == 204
    assert discard(stock, "finish", batch_id).status_code == 404
    assert tenant.request("GET", first.headers["location"]).status_code == 404
    assert (
        tenant.request("GET", first.headers["location"] + "?include_inactive_store=true").json()
        == first.json()
    )
    assert (
        tenant.request(
            "GET", endpoint(stock) + "?include_inactive_store=true", role="analyst"
        ).status_code
        == 403
    )


def test_waste_scope_streaming_and_orphan_invariant(disposing: Receiving) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    _, ids = seed(stock, opening("scope"))
    target = ids["scope"]
    url = endpoint(stock)
    assert discard(stock, "wrong-org", target, role="other_admin").status_code == 404
    assert discard(stock, "no-grant", target, role="analyst").status_code == 403
    headers = list(tenant.headers().items())
    body = {"batch_id": target, "quantity": "1", "reason": "damaged"}
    for keys in (
        [],
        [("Idempotency-Key", "bad/key")],
        [("Idempotency-Key", "a"), ("Idempotency-Key", "b")],
    ):
        assert tenant.client.post(url, headers=headers + keys, json=body).status_code == 422
    assert (
        tenant.client.post(
            url,
            headers=headers + [("Idempotency-Key", "large"), ("Content-Type", "application/json")],
            content=iter([b"{", b" " * (16 * 1024)]),
        ).status_code
        == 413
    )
    assert discard(stock, "unknown", target, wasted_at="2020-01-01").status_code == 422
    other = f"{tenant.path}/stores/{tenant.other_store_id}/waste-records"
    assert (
        tenant.client.post(
            other, headers=headers + [("Idempotency-Key", "scope")], json=body
        ).status_code
        == 404
    )
    assert tenant.request("GET", url + "?reason=damaged&reason=spoiled").status_code == 422
    assert tenant.request("GET", url + "?wasted_from=2090-01-02T00:00:00").status_code == 422
    accepted = discard(stock, "invariant", target)
    assert accepted.status_code == 201
    with Session(tenant.engine) as db:
        db.execute(
            delete(InventoryMovement).where(
                InventoryMovement.id == UUID(accepted.json()["movement_id"])
            )
        )
        db.commit()
    for path in (url, accepted.headers["location"]):
        failure = tenant.request("GET", path)
        assert failure.status_code == 500 and "invariant" not in failure.text
    assert tenant.request("GET", url + "?offset=50").json()["total"] == 1
    assert discard(stock, "invariant", target).status_code == 500


def test_rollback_and_retry_preserve_balance_and_closure(
    disposing: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    _, ids = seed(stock, opening("rollback", quantity="1"))
    target = ids["rollback"]

    def fail(*args: object) -> Any:
        raise OperationalError("private SQL", {"private": "value"}, RuntimeError("private driver"))

    with monkeypatch.context() as patch:
        patch.setattr(waste, "historical_response", fail)
        response = discard(stock, "retry", target)
        assert response.status_code == 500 and "private" not in response.text
    assert tenant.request("GET", endpoint(stock)).json()["total"] == 0
    assert tenant.request("GET", f"{stock.path}/movements?movement_type=WASTE").json()["total"] == 0
    assert tenant.request("GET", batch_path(stock, target)).json()["current_quantity"] == "1.000"
    assert tenant.request("GET", f"{batch_path(stock, target)}/status-history").json()["total"] == 0
    assert discard(stock, "retry", target).status_code == 201


def test_waste_database_scope_precision_and_movement_constraints(disposing: Receiving) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    listing, ids = seed(stock, opening("main"), opening("unused"))
    other_listing, other = seed(stock, opening("other"))
    accepted = discard(stock, "constraints", ids["main"])
    assert accepted.status_code == 201
    row = accepted.json()
    waste_id = UUID(row["id"])
    movement_id = UUID(row["movement_id"])
    base: dict[str, Any] = {
        "organization_id": tenant.org_id,
        "store_id": tenant.store_id,
        "store_product_id": UUID(listing),
        "batch_id": UUID(ids["main"]),
        "recorded_by": tenant.users["admin"],
        "quantity": Decimal("1"),
        "reason": "damaged",
        "unit_acquisition_cost": Decimal("0.1234"),
        "acquisition_currency_code": "LKR",
        "acquisition_cost_origin": "estimated",
        "wasted_at": datetime.fromisoformat(row["wasted_at"]),
        "idempotency_key": "raw",
        "request_fingerprint": b"w" * 32,
        "fingerprint_version": 1,
    }
    move: dict[str, Any] = {
        "organization_id": tenant.org_id,
        "store_id": tenant.store_id,
        "batch_id": UUID(ids["main"]),
        "waste_record_id": waste_id,
        "movement_type": "WASTE",
        "quantity_delta": Decimal("-1"),
        "performed_by": tenant.users["admin"],
        "occurred_at": base["wasted_at"],
    }

    def rejects(db: Session, model: type[Any], fields: dict[str, Any], name: str) -> None:
        with pytest.raises(IntegrityError) as error, db.begin_nested():
            db.execute(insert(model).values(**fields))
        assert isinstance(error.value.orig, psycopg.Error)
        if name == "not_null":
            assert error.value.orig.sqlstate == "23502"
        else:
            assert error.value.orig.diag.constraint_name == name

    with Session(tenant.engine) as db:
        persisted = db.get(WasteRecord, waste_id)
        assert persisted is not None and persisted.ledger_delta == Decimal("-1.000")
        for changes, name in (
            ({"organization_id": tenant.other_org_id}, "fk_waste_records_batch"),
            ({"store_id": tenant.other_store_id}, "fk_waste_records_batch"),
            ({"store_product_id": UUID(other_listing)}, "fk_waste_records_batch"),
            ({"batch_id": UUID(other["other"])}, "fk_waste_records_batch"),
            ({"quantity": Decimal("1.0001")}, "ck_waste_records_quantity"),
            ({"quantity": Decimal("NaN")}, "ck_waste_records_quantity"),
            ({"unit_acquisition_cost": Decimal("0.00001")}, "ck_waste_records_cost"),
            ({"unit_acquisition_cost": Decimal("-1")}, "ck_waste_records_cost"),
            ({"reason": "other"}, "ck_waste_records_required_notes"),
            ({"reason": "quality_issue"}, "ck_waste_records_required_notes"),
            ({"notes": ""}, "ck_waste_records_notes"),
        ):
            rejects(db, WasteRecord, base | changes, name)
        # The generated fixed-precision value rejects overflow before PostgreSQL
        # reaches the explicit range check on the unrestricted quantity column.
        with pytest.raises(DataError) as overflow, db.begin_nested():
            db.execute(insert(WasteRecord).values(**(base | {"quantity": Decimal("100000000000")})))
        assert isinstance(overflow.value.orig, psycopg.Error)
        assert overflow.value.orig.sqlstate == "22003"
        rejects(db, InventoryMovement, move, "uq_inventory_movements_waste_record")
        db.execute(delete(InventoryMovement).where(InventoryMovement.id == movement_id))
        cases: list[tuple[dict[str, Any], str]] = [
            ({"batch_id": UUID(ids["unused"])}, "fk_inventory_movements_waste_record"),
            ({"quantity_delta": Decimal("-0.999")}, "fk_inventory_movements_waste_record"),
            ({"performed_by": tenant.users["manager"]}, "fk_inventory_movements_waste_record"),
            (
                {"occurred_at": datetime(2000, 1, 1, tzinfo=UTC)},
                "fk_inventory_movements_waste_record",
            ),
            ({"waste_record_id": None}, "ck_inventory_movements_waste_record"),
            ({"reason": "other"}, "ck_inventory_movements_adjustment_fields"),
            ({"quantity_delta": Decimal("1")}, "ck_inventory_movements_delta"),
            (
                {"movement_type": "RECEIVE", "quantity_delta": Decimal("1")},
                "ck_inventory_movements_waste_record",
            ),
            ({"sale_allocation_id": uuid4()}, "ck_inventory_movements_sale_allocation"),
            (
                {"movement_type": "SALE", "sale_allocation_id": uuid4()},
                "ck_inventory_movements_waste_record",
            ),
        ]
        for field in (
            "organization_id",
            "store_id",
            "batch_id",
            "quantity_delta",
            "performed_by",
            "occurred_at",
        ):
            cases.append(({field: None}, "not_null"))
        for changes, name in cases:
            rejects(db, InventoryMovement, move | changes, name)
        db.rollback()


@pytest.mark.parametrize("duplicate", [True, False])
def test_concurrent_duplicate_and_distinct_waste_deductions(
    disposing: Receiving,
    duplicate: bool,
) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    _, ids = seed(stock, opening("duplicate", quantity="1"), opening("deduct", quantity="1"))
    start = Barrier(2)
    target = ids["duplicate" if duplicate else "deduct"]

    def submit(key: str, role: str) -> Response:
        start.wait(8)
        return discard(stock, key, target, role=role)

    with ThreadPoolExecutor(max_workers=2) as workers:
        a = workers.submit(submit, "shared" if duplicate else "a-deduct", "admin")
        b = workers.submit(
            submit, "shared" if duplicate else "distinct", "admin" if duplicate else "manager"
        )
        first, second = a.result(12), b.result(12)
    if duplicate:
        assert sorted([first.status_code, second.status_code]) == [200, 201]
        assert first.json() == second.json()
    else:
        assert sorted([first.status_code, second.status_code]) == [201, 409]
    assert tenant.request("GET", batch_path(stock, target)).json()["current_quantity"] == "0.000"


@pytest.mark.parametrize(
    "operation", ["sale", "receiving", "opening", "increase", "decrease", "quarantine", "release"]
)
@pytest.mark.parametrize("waste_first", [True, False])
def test_waste_and_inventory_writers_share_listing_lock(
    disposing: Receiving,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    waste_first: bool,
) -> None:
    stock = disposing
    p = stock.purchasing
    tenant = p.tenant
    product, listing = p.product("COORDINATE-WASTE")
    _, ids = seed(
        stock,
        opening("target", expiry_date="2080-01-01", quantity="2"),
        opening("fallback", expiry_date="2090-01-01", quantity="2"),
        listing=listing,
    )
    target = ids["target"]
    order = line = ""
    if operation == "receiving":
        supplier = p.supplier()
        p.terms(supplier, product)
        order = p.order(supplier)
        line = p.line(order, listing, "2")
        assert tenant.request("POST", f"{order}/submit").status_code == 200
    if operation == "release":
        assert post(stock, f"batches/{target}/quarantine", "hold-waste", HOLD).status_code == 200

    def mutate() -> Response:
        if operation == "sale":
            return sell(stock, "consume", item(listing, "2"), role="manager")
        if operation == "receiving":
            return stock.receive(
                order,
                "shipment",
                {"items": [group(line, batch("2", "incoming", expiry_date="2070-01-01"))]},
                "manager",
            )
        if operation == "opening":
            return post(
                stock,
                "opening-stock",
                "shipment",
                opening_body(listing, opening("incoming", expiry_date="2070-01-01")),
                "manager",
            )
        if operation in {"increase", "decrease"}:
            return post(
                stock,
                f"batches/{target}/adjustments",
                "adjust",
                adjustment("1" if operation == "increase" else "-1", "2"),
                "manager",
            )
        return post(
            stock,
            f"batches/{target}/{operation}",
            "change",
            HOLD if operation == "quarantine" else RELEASE,
            "manager",
        )

    def remove() -> Response:
        return discard(stock, "remove", target, quantity="2" if operation == "sale" else "1")

    held, waiting, finish = Event(), Event(), Event()
    lock = inventory_repo.lock_listings

    def gate(*args: Any) -> Any:
        if held.is_set():
            waiting.set()
            return lock(*args)
        result = lock(*args)
        held.set()
        assert finish.wait(8)
        return result

    monkeypatch.setattr(inventory_repo, "lock_listings", gate)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(remove if waste_first else mutate)
        try:
            assert held.wait(8)
            second = workers.submit(mutate if waste_first else remove)
            assert waiting.wait(8) and not second.done()
        finally:
            finish.set()
        a, b = first.result(12), second.result(12)
    removed, changed = (a, b) if waste_first else (b, a)
    if operation == "sale":
        assert changed.status_code == 201, changed.text
        assert changed.json()["items"][0]["allocations"][0]["batch_id"] == (
            ids["fallback"] if waste_first else target
        )
        assert removed.status_code == (201 if waste_first else 409)
    else:
        assert removed.status_code == 201 and removed.json()["batch_id"] == target, removed.text
        if waste_first and operation in {"increase", "decrease"}:
            assert (
                changed.status_code == 409
                and changed.json()["detail"]["code"] == "stale_inventory_balance"
            )
        else:
            assert changed.status_code in {200, 201}, changed.text
    reconciliation = tenant.request("GET", f"{stock.path}/reconciliation").json()
    assert all(not row["issues"] for row in reconciliation["items"])


@pytest.mark.parametrize("resource", ["listing", "batch"])
def test_waste_clock_after_actual_midnight_lock_wait(
    disposing: Receiving, monkeypatch: pytest.MonkeyPatch, resource: str
) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    listing, batches = seed(stock, opening("midnight", quantity="1", expiry_date="2080-01-01"))
    target = batches["midnight"]
    before = datetime(2080, 1, 1, 18, 29, tzinfo=UTC)
    after = datetime(2080, 1, 1, 18, 31, tzinfo=UTC)
    clock = [before]
    monkeypatch.setattr(procurement, "clock", lambda _: clock[0])
    assert discard(stock, "expiry-date", target, reason="expired").status_code == 409
    entered = Event()
    pids: list[int] = []
    if resource == "listing":
        original_listing = inventory_repo.lock_listings

        def watched_listing(db: Session, org_id: UUID, store_id: UUID, ids: set[UUID]) -> Any:
            pid = db.scalar(text("SELECT pg_backend_pid()"))
            assert isinstance(pid, int)
            pids.append(pid)
            entered.set()
            return original_listing(db, org_id, store_id, ids)

        monkeypatch.setattr(inventory_repo, "lock_listings", watched_listing)
        locking = (
            select(StoreProduct.id)
            .where(StoreProduct.id == UUID(listing))
            .with_for_update(key_share=True)
        )
    else:
        original_batch = inventory_repo.lock_batch

        def watched_batch(db: Session, org_id: UUID, store_id: UUID, batch_id: UUID) -> Any:
            pid = db.scalar(text("SELECT pg_backend_pid()"))
            assert isinstance(pid, int)
            pids.append(pid)
            entered.set()
            return original_batch(db, org_id, store_id, batch_id)

        monkeypatch.setattr(inventory_repo, "lock_batch", watched_batch)
        locking = (
            select(InventoryBatch.id).where(InventoryBatch.id == UUID(target)).with_for_update()
        )

    with ThreadPoolExecutor(max_workers=1) as workers, Session(tenant.engine) as blocker:
        assert blocker.scalar(locking) is not None
        pending = workers.submit(discard, stock, "after-midnight", target, reason="expired")
        try:
            assert entered.wait(6)
            deadline = monotonic() + 6
            while not blocker.scalar(
                text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": pids[0]}
            ):
                assert monotonic() < deadline
            clock[0] = after
        finally:
            blocker.rollback()
        accepted = pending.result(12)
    assert accepted.status_code == 201, accepted.text
    assert datetime.fromisoformat(accepted.json()["wasted_at"]) == after
    history = tenant.request("GET", f"{batch_path(stock, target)}/status-history").json()["items"]
    assert history[0]["occurred_at"] == accepted.json()["wasted_at"]


@pytest.mark.parametrize("change", ["session", "grant"])
def test_waiting_waste_observes_current_access(
    disposing: Receiving, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    _, ids = seed(stock, opening("waiting"))
    entered = Event()

    def watched(db: Session, user: UUID) -> Any:
        entered.set()
        return lock_user(db, user)

    monkeypatch.setattr(catalogue_access, "lock_user", watched)
    with ThreadPoolExecutor(max_workers=1) as pool, Session(tenant.engine) as db:
        assert lock_user(db, tenant.users["manager"]) is not None
        pending = pool.submit(discard, stock, "waiting", ids["waiting"], role="manager")
        assert entered.wait(8)
        if change == "session":
            record = db.get(AuthSession, tenant.sessions["manager"])
            assert record is not None
            record.revoked_at = datetime.now(UTC)
            record.revocation_reason = "logout"
        else:
            membership = db.get(StoreMembership, (tenant.store_id, tenant.users["manager"]))
            assert membership is not None
            membership.role = "analyst"
        db.commit()
        assert pending.result(12).status_code == (401 if change == "session" else 403)


def test_independent_listing_and_retirement_wait(
    disposing: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    first, ids = seed(stock, opening("retire", quantity="1"))
    _, other = seed(stock, opening("independent", quantity="1"))
    ready, finish, retirement = Event(), Event(), Event()
    lock = inventory_repo.lock_listings
    organization = organizations.organization

    def hold(db: Session, org_id: UUID, store_id: UUID, ids: set[UUID]) -> Any:
        locked = lock(db, org_id, store_id, ids)
        if UUID(first) in ids:
            ready.set()
            assert finish.wait(10)
        return locked

    def watch(db: Session, org_id: UUID, *, lock: bool = False) -> Any:
        if lock:
            retirement.set()
        return organization(db, org_id, lock=lock)

    monkeypatch.setattr(inventory_repo, "lock_listings", hold)
    monkeypatch.setattr(organizations, "organization", watch)
    with ThreadPoolExecutor(max_workers=3) as workers:
        a = workers.submit(discard, stock, "first", ids["retire"])
        try:
            assert ready.wait(8)
            independent = workers.submit(
                discard, stock, "second", other["independent"], role="manager"
            )
            assert independent.result(8).status_code == 201
            retire = workers.submit(
                tenant.request,
                "POST",
                f"{tenant.store_path}/products/{first}/deactivate",
                role="second_admin",
            )
            assert retirement.wait(8)
        finally:
            finish.set()
        assert a.result(12).status_code == 201
        assert retire.result(12).status_code == 204


def test_0007_sentinel_round_trip_and_failed_downgrade(
    disposing: Receiving,
    database_configuration: DatabaseTestSettings,
) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    order, lines, terms = stock.ordered()
    receipt_body = {"items": [group(lines[0], batch("2"))]}
    receipt = stock.receive(order, "legacy-receive", receipt_body)
    assert receipt.status_code == 201
    opening_listing, ids = seed(stock, opening("history", quantity="3", cost_origin="documented"))
    path = f"batches/{ids['history']}"
    adjusted = post(stock, f"{path}/adjustments", "legacy-adjust", adjustment("1", "3"))
    held = post(stock, f"{path}/quarantine", "legacy-hold", HOLD)
    released = post(stock, f"{path}/release", "legacy-release", RELEASE)
    sale = sell(stock, "legacy-sale", item(opening_listing))
    assert [adjusted.status_code, held.status_code, released.status_code, sale.status_code] == [
        201,
        200,
        200,
        201,
    ]
    tables = (
        "organizations",
        "auth_sessions",
        "store_products",
        "purchase_orders",
        "purchase_order_items",
        "inventory_receipts",
        "inventory_batches",
        "inventory_movements",
        "inventory_batch_status_events",
        "inventory_batch_lifecycle_requests",
        "sales",
        "sale_items",
        "sale_allocations",
    )
    constraints = text("""
        SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid = 'inventory_movements'::regclass ORDER BY conname
    """)
    with tenant.engine.begin() as conn:
        config = migration_config(conn, database_configuration)
        command.downgrade(config, "0006")
        assert MigrationContext.configure(conn).get_current_revision() == "0006"
        assert conn.scalar(text("SELECT to_regclass('waste_records')")) is None
        # Establish an additional foundation sentinel directly under 0006.
        foundation = conn.execute(
            text(
                "INSERT INTO organizations (name,business_type,currency_code) "
                "VALUES ('Waste migration sentinel','other','USD') RETURNING id"
            )
        ).scalar_one()
        legacy_checks = conn.execute(constraints).all()
        before = {
            name: conn.execute(
                text(f"SELECT to_jsonb(t) - 'waste_record_id' FROM {name} t ORDER BY id")
            ).all()
            for name in tables
        }
        command.upgrade(config, "0007")
        assert before == {
            name: conn.execute(
                text(f"SELECT to_jsonb(t) - 'waste_record_id' FROM {name} t ORDER BY id")
            ).all()
            for name in tables
        }
        command.downgrade(config, "0006")
        assert conn.execute(constraints).all() == legacy_checks
        assert (
            conn.scalar(text("SELECT id FROM organizations WHERE id=:id"), {"id": foundation})
            == foundation
        )
        # This fixture does not own the additional sentinel after commit.
        conn.execute(text("DELETE FROM organizations WHERE id=:id"), {"id": foundation})
        command.upgrade(config, "0007")
        command.check(config)
    assert stock.receive(order, "legacy-receive", receipt_body).json() == receipt.json()
    assert (
        post(stock, f"{path}/adjustments", "legacy-adjust", adjustment("1", "3")).json()
        == adjusted.json()
    )
    assert post(stock, f"{path}/quarantine", "legacy-hold", HOLD).json() == held.json()
    assert post(stock, f"{path}/release", "legacy-release", RELEASE).json() == released.json()
    assert sell(stock, "legacy-sale", item(opening_listing)).json() == sale.json()
    order_supplier = receipt.json()["supplier_id"]
    terms_path = f"{stock.purchasing.suppliers}/{order_supplier}/products/{terms}"
    assert tenant.request("PATCH", terms_path, body={"unit_cost": "999"}).status_code == 200
    discarded = discard(stock, "irreversible", receipt.json()["batches"][0]["id"])
    assert discarded.status_code == 201
    assert discarded.json()["unit_acquisition_cost"] == "12.3456"
    assert discarded.json()["acquisition_cost_origin"] == "purchase_order"
    with tenant.engine.connect() as conn:
        config = migration_config(conn, database_configuration)
        names = ("waste_records", "inventory_movements", "inventory_batches")
        before_rows = [
            conn.execute(text(f"SELECT to_jsonb(t) FROM {n} t ORDER BY id")).all() for n in names
        ]
        with (
            pytest.raises(RuntimeError, match="Waste history cannot be represented"),
            conn.begin_nested(),
        ):
            command.downgrade(config, "0006")
        assert MigrationContext.configure(conn).get_current_revision() == "0007"
        assert [
            conn.execute(text(f"SELECT to_jsonb(t) FROM {n} t ORDER BY id")).all() for n in names
        ] == before_rows
        command.check(config)


def test_maximum_waste_quantity_moves_exactly(disposing: Receiving) -> None:
    stock = disposing
    quantity = "99999999999.999"
    _, batches = seed(
        stock,
        opening("maximum", quantity=quantity, unit_cost="9999999999.9999"),
        unit="kg",
    )
    accepted = discard(stock, "maximum", batches["maximum"], quantity)
    assert accepted.status_code == 201
    assert accepted.json()["quantity"] == quantity
    assert accepted.json()["waste_cost"] == "999999999999980000000.0000"
    result = stock.purchasing.tenant.request(
        "GET",
        f"{stock.path}/movements?movement_type=WASTE&batch_id={batches['maximum']}",
    ).json()
    assert result["items"][0]["quantity_delta"] == f"-{quantity}"
    assert (
        stock.purchasing.tenant.request(
            "GET",
            batch_path(stock, batches["maximum"]),
        ).json()["current_quantity"]
        == "0.000"
    )
