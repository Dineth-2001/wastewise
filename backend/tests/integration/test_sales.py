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
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    AuthSession,
    InventoryBatch,
    InventoryMovement,
    Organization,
    Sale,
    SaleAllocation,
    SaleItem,
    StoreMembership,
)
from app.repositories import inventory as inventory_repo
from app.repositories import procurement
from app.repositories import sales as sales_repo
from app.repositories.auth import lock_user
from app.services import catalogue_access, sales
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

pytestmark = pytest.mark.integration
LIST_PRICE = "12.3401"


@pytest.fixture
def selling(
    receiving: Receiving, database_configuration: DatabaseTestSettings
) -> Iterator[Receiving]:
    yield receiving
    tenant = receiving.purchasing.tenant
    with Session(tenant.engine) as db:
        verify_test_connection(db.connection(), database_configuration, Settings())
        db.execute(
            delete(InventoryMovement).where(
                InventoryMovement.organization_id == tenant.org_id,
                InventoryMovement.movement_type == "SALE",
            )
        )
        for table in (SaleAllocation, SaleItem, Sale):
            db.execute(delete(table).where(table.organization_id == tenant.org_id))
        db.commit()


def endpoint(stock: Receiving) -> str:
    return f"{stock.purchasing.tenant.store_path}/sales"


def item(listing: str, quantity: str = "1", **fields: object) -> dict[str, object]:
    return {
        "store_product_id": listing,
        "expected_list_price": LIST_PRICE,
        "quantity": quantity,
    } | fields


def sell(
    stock: Receiving,
    key: str,
    *items: dict[str, object],
    role: str = "admin",
    reference: str | None = None,
) -> Response:
    tenant = stock.purchasing.tenant
    return cast(
        Response,
        tenant.client.post(
            endpoint(stock),
            headers=tenant.headers(role) | {"Idempotency-Key": key},
            json={"external_reference": reference, "items": items},
        ),
    )


def seed(
    stock: Receiving, *batches: dict[str, object], unit: str = "each", listing: str | None = None
) -> tuple[str, dict[str, str]]:
    if listing is None:
        _, listing = stock.purchasing.product(f"SALE-{uuid4().hex[:12]}", unit)
    receipt = post(stock, "opening-stock", uuid4().hex, opening_body(listing, *batches))
    assert receipt.status_code == 201, receipt.text
    return listing, {entry["batch_number"]: entry["id"] for entry in receipt.json()["batches"]}


def batch_path(stock: Receiving, batch_id: str) -> str:
    return f"{stock.path}/batches/{batch_id}"


def test_fefo_financials_ledger_and_complete_sale_totals(selling: Receiving) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    first, ids = seed(
        stock,
        opening("late", expiry_date="2090-05-01"),
        opening("tie-a", expiry_date="2080-01-01", quantity="1", unit_cost="1.1111"),
        opening(
            "tie-b",
            expiry_date="2080-01-01",
            quantity="1",
            unit_cost="2.2222",
            cost_origin="documented",
        ),
        opening("expired", expiry_date="2000-01-02"),
        opening("hold", expiry_date="2070-01-01"),
    )
    second, _ = seed(stock, opening("fractional", quantity="1.125", unit_cost="0.1234"), unit="kg")
    assert post(stock, f"batches/{ids['hold']}/quarantine", "hold", HOLD).status_code == 200
    accepted = sell(
        stock,
        "order",
        item(first, "3", unit_selling_price="10.1234"),
        item(second, "0.125", unit_selling_price="1.4321"),
        reference=" Till-67 ",
    )
    assert accepted.status_code == 201, accepted.text
    sale = accepted.json()
    assert sale["transaction_number"] == "SAL-" + UUID(sale["id"]).hex.upper()
    assert sale["external_reference"] == "Till-67"
    lines = {entry["store_product_id"]: entry for entry in sale["items"]}
    assert [a["batch_id"] for a in lines[first]["allocations"]] == [
        *sorted([ids["tie-a"], ids["tie-b"]]),
        ids["late"],
    ]
    assert [a["quantity"] for a in lines[first]["allocations"]] == ["1.000"] * 3
    assert {a["acquisition_cost_origin"] for a in lines[first]["allocations"]} == {
        "documented",
        "estimated",
    }
    assert sale["list_price_value"] == "38.5628" and sale["revenue"] == "30.5492"
    assert sale["discount_amount"] == "8.0136"
    assert sale["cogs_by_currency"] == [{"currency_code": "LKR", "amount": "7.4721"}]
    assert sale["gross_profit"] == "23.0771"
    assert tenant.request("GET", accepted.headers["location"], role="analyst").json() == sale
    listing_detail = tenant.request("GET", f"{tenant.store_path}/products/{second}").json()
    for query in (
        f"product_id={listing_detail['product_id']}",
        f"store_product_id={second}",
        "q=Till-67",
        f"transaction_number={sale['transaction_number'].lower()}",
        f"recorded_by={tenant.users['admin']}",
    ):
        page = tenant.request("GET", f"{endpoint(stock)}?{query}").json()
        assert page["total"] == 1 and page["items"][0]["revenue"] == sale["revenue"]
        assert page["items"][0]["item_count"] == 2
        assert page["items"][0]["cogs_by_currency"] == sale["cogs_by_currency"]
    assert tenant.request("GET", f"{endpoint(stock)}?offset=200").json()["total"] == 1
    for label in ("tie-a", "tie-b"):
        path = batch_path(stock, ids[label])
        assert tenant.request("GET", path).json()["status"] == "closed"
        assert (
            tenant.request("GET", f"{path}/status-history").json()["items"][0]["reason"]
            == "zero_balance"
        )
    reconciled = tenant.request("GET", f"{stock.path}/reconciliation").json()
    assert all(not row["issues"] for row in reconciled["items"])
    moves = tenant.request("GET", f"{stock.path}/movements?movement_type=SALE").json()
    assert moves["total"] == 4
    with Session(tenant.engine) as db:
        for move in moves["items"]:
            allocation = db.get(SaleAllocation, UUID(move["sale_allocation_id"]))
            assert allocation is not None
            assert (
                allocation.ledger_delta == Decimal(move["quantity_delta"]) == -allocation.quantity
            )


def test_sale_replay_discounts_retirement_and_price_changes(selling: Receiving) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    listing, ids = seed(stock, opening("lot", quantity="3"))
    assert (
        sell(stock, "denied", item(listing, unit_selling_price="0"), role="staff").status_code
        == 403
    )
    first = sell(stock, "ordinary", item(listing), role="staff", reference=" till ")
    assert first.status_code == 201
    assert (
        sell(
            stock,
            "ordinary",
            item(listing, "1.000", unit_selling_price=LIST_PRICE),
            role="staff",
            reference="till",
        ).json()
        == first.json()
    )
    assert (
        sell(stock, "ordinary", item(listing, "2"), role="staff", reference="till").status_code
        == 409
    )
    discounted = sell(
        stock, "discounted", item(listing, "2", unit_selling_price="0"), role="manager"
    )
    assert discounted.status_code == 201, discounted.text
    assert discounted.json()["revenue"] == "0.0000"
    assert discounted.json()["gross_profit"] == "-8.2468"
    assert discounted.json()["gross_profit_margin_percent"] is None
    listing_path = f"{tenant.store_path}/products/{listing}"
    assert tenant.request("PATCH", listing_path, body={"selling_price": "20"}).status_code == 200
    assert sell(stock, "stale", item(listing)).json()["detail"]["code"] == "stale_list_price"
    assert (
        sell(
            stock, "above", item(listing, expected_list_price="20", unit_selling_price="21")
        ).status_code
        == 422
    )
    assert tenant.request("POST", f"{listing_path}/deactivate").status_code == 204
    assert (
        sell(stock, "ordinary", item(listing), role="staff", reference="till").json()
        == first.json()
    )
    with Session(tenant.engine) as db:
        manager = db.get(StoreMembership, (tenant.store_id, tenant.users["manager"]))
        assert manager is not None
        manager.role = "inventory_staff"
        db.commit()
    assert (
        sell(
            stock, "discounted", item(listing, "2", unit_selling_price="0"), role="manager"
        ).status_code
        == 403
    )
    assert (
        tenant.request("GET", batch_path(stock, ids["lot"])).json()["current_quantity"] == "0.000"
    )
    assert tenant.request("POST", f"{tenant.store_path}/deactivate").status_code == 204
    assert sell(stock, "ordinary", item(listing), role="staff", reference="till").status_code == 404
    assert tenant.request("GET", endpoint(stock)).status_code == 404
    assert (
        tenant.request("GET", f"{endpoint(stock)}?include_inactive_store=true").json()["total"] == 2
    )
    assert (
        tenant.request(
            "GET", f"{endpoint(stock)}?include_inactive_store=true", role="staff"
        ).status_code
        == 403
    )
    assert (
        tenant.request("GET", first.headers["location"] + "?include_inactive_store=true").json()
        == first.json()
    )


def test_mixed_currency_zero_list_sale_and_non_expiring_order(selling: Receiving) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    response = tenant.request(
        "POST",
        f"{tenant.path}/products",
        body=tenant.product_body("SHELF-SALE") | {"is_perishable": False},
    )
    assert response.status_code == 201
    listing = tenant.listing(response.json()["id"])
    _, old = seed(stock, opening("dated", quantity="1"), listing=listing)
    with Session(tenant.engine) as db:
        organization = db.get(Organization, tenant.org_id)
        assert organization is not None
        organization.currency_code = "USD"
        db.commit()
    _, new = seed(stock, opening("undated", expiry_date=None), listing=listing)
    assert (
        tenant.request(
            "PATCH", f"{tenant.store_path}/products/{listing}", body={"selling_price": "0"}
        ).status_code
        == 200
    )
    sold = sell(stock, "mixed", item(listing, "2", expected_list_price="0"), role="staff")
    assert sold.status_code == 201, sold.text
    assert (
        sold.json()["revenue"] == "0.0000" and sold.json()["cost_currency_status"] == "incompatible"
    )
    assert (
        sold.json()["gross_profit"] is None and sold.json()["gross_profit_margin_percent"] is None
    )
    assert {entry["currency_code"] for entry in sold.json()["cogs_by_currency"]} == {"USD", "LKR"}
    assert [a["batch_id"] for a in sold.json()["items"][0]["allocations"]] == [
        old["dated"],
        new["undated"],
    ]


def test_sale_validation_insufficient_stock_and_atomic_failure(
    selling: Receiving,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    listing, ids = seed(stock, opening("valid", quantity="1"))
    _, unavailable = stock.purchasing.product("UNAVAILABLE")
    bad = sell(stock, "all", item(listing), item(unavailable))
    assert bad.status_code == 409 and bad.json()["detail"]["code"] == "insufficient_sellable_stock"
    assert sell(stock, "duplicate", item(listing), item(listing)).status_code == 422
    assert sell(stock, "fractional", item(listing, "0.5")).status_code == 422
    assert sell(stock, "wrong-tenant", item(listing), role="other_admin").status_code == 404
    assert sell(stock, "no-grant", item(listing), role="analyst").status_code == 403

    def fail(*args: object) -> Any:
        raise OperationalError(
            "private SQL", {"token": "private-value"}, RuntimeError("private driver")
        )

    with monkeypatch.context() as patch:
        patch.setattr(sales, "detail_response", fail)
        failure = sell(stock, "all", item(listing))
        assert failure.status_code == 500 and "private" not in failure.text
    assert tenant.request("GET", endpoint(stock)).json()["total"] == 0
    assert (
        tenant.request("GET", batch_path(stock, ids["valid"])).json()["current_quantity"] == "1.000"
    )
    assert (
        tenant.request("GET", f"{batch_path(stock, ids['valid'])}/status-history").json()["total"]
        == 0
    )
    assert tenant.request("GET", f"{stock.path}/movements?movement_type=SALE").json()["total"] == 0
    with Session(tenant.engine) as db:
        for model in (Sale, SaleItem, SaleAllocation):
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(model.organization_id == tenant.org_id)
                )
                == 0
            )
    assert sell(stock, "all", item(listing)).status_code == 201


def test_request_limit_and_scope(selling: Receiving) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    listing, _ = seed(stock, opening("valid"))
    headers = list(tenant.headers().items())
    url = endpoint(stock)
    assert (
        tenant.client.post(url, headers=headers, json={"items": [item(listing)]}).status_code == 422
    )
    for keys in (
        [("Idempotency-Key", "bad/key")],
        [("Idempotency-Key", "a"), ("Idempotency-Key", "b")],
    ):
        assert (
            tenant.client.post(
                url, headers=headers + keys, json={"items": [item(listing)]}
            ).status_code
            == 422
        )
    response = tenant.client.post(
        url,
        headers=headers + [("Idempotency-Key", "size"), ("Content-Type", "application/json")],
        content=iter([b"{", b" " * (64 * 1024)]),
    )
    assert response.status_code == 413
    other_store = f"{tenant.path}/stores/{tenant.other_store_id}/sales"
    failure = tenant.client.post(
        other_store,
        headers=headers + [("Idempotency-Key", "scope")],
        json={"items": [item(listing)]},
    )
    assert failure.status_code == 404


def test_fragmentation_limit_keeps_all_stock(selling: Receiving) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    _, listing = stock.purchasing.product("FRAGMENTED")
    for group_index in range(11):
        count = 1 if group_index == 10 else 20
        seed(
            stock,
            *(opening(f"lot-{group_index}-{index}", quantity="1") for index in range(count)),
            listing=listing,
        )
    result = sell(stock, "fragmented", item(listing, "201"))
    assert result.status_code == 409 and result.json()["detail"]["code"] == "sale_allocation_limit"
    shortage = sell(stock, "fragmented-shortage", item(listing, "202"))
    assert shortage.status_code == 409
    assert shortage.json()["detail"]["code"] == "insufficient_sellable_stock"
    assert tenant.request("GET", endpoint(stock)).json()["total"] == 0
    assert (
        tenant.request("GET", f"{stock.path}/summary").json()["items"][0]["physical_quantity"]
        == "201.000"
    )


def test_database_allocation_ledger_constraints(selling: Receiving) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    listing, batches = seed(stock, opening("first"), opening("another"))
    wrong_listing, other = seed(stock, opening("wrong"))
    sale = sell(stock, "strict", item(listing))
    assert sale.status_code == 201, sale.text
    item_id = UUID(sale.json()["items"][0]["id"])
    allocation_id = UUID(sale.json()["items"][0]["allocations"][0]["id"])
    batch_id = UUID(sale.json()["items"][0]["allocations"][0]["batch_id"])
    unused = next(UUID(i) for i in batches.values() if UUID(i) != batch_id)
    allocation = dict(
        organization_id=tenant.org_id,
        store_id=tenant.store_id,
        store_product_id=UUID(listing),
        sale_item_id=item_id,
        batch_id=unused,
        allocation_sequence=2,
        quantity=Decimal("1.000"),
        unit_acquisition_cost=Decimal("1.0000"),
        acquisition_currency_code="LKR",
        acquisition_cost_origin="estimated",
    )
    movement = dict(
        organization_id=tenant.org_id,
        store_id=tenant.store_id,
        batch_id=batch_id,
        sale_allocation_id=allocation_id,
        movement_type="SALE",
        quantity_delta=Decimal("-1"),
        performed_by=tenant.users["admin"],
        occurred_at=datetime.now(UTC),
    )

    def rejects(db: Session, model: type[Any], values: dict[str, Any], name: str | None) -> None:
        with pytest.raises(IntegrityError) as err, db.begin_nested():
            db.execute(insert(model).values(**values))
        assert isinstance(err.value.orig, psycopg.Error)
        if name is not None:
            assert err.value.orig.diag.constraint_name == name
        else:
            assert err.value.orig.sqlstate == "23503"

    with Session(tenant.engine) as db:
        for changes, name in (
            ({"organization_id": tenant.other_org_id}, None),
            ({"store_id": tenant.other_store_id}, None),
            ({"batch_id": UUID(other["wrong"])}, "fk_sale_allocations_batch"),
            (
                {"store_product_id": UUID(wrong_listing), "batch_id": UUID(other["wrong"])},
                "fk_sale_allocations_item",
            ),
            ({"quantity": Decimal("1.0001")}, "ck_sale_allocations_quantity"),
            ({"unit_acquisition_cost": Decimal("1.00001")}, "ck_sale_allocations_cost"),
        ):
            rejects(db, SaleAllocation, allocation | changes, name)
        rejects(db, InventoryMovement, movement, "uq_inventory_movements_sale_allocation")
        db.execute(
            delete(InventoryMovement).where(InventoryMovement.sale_allocation_id == allocation_id)
        )
        for movement_changes, name in (
            ({"batch_id": unused}, "fk_inventory_movements_sale_allocation"),
            ({"quantity_delta": Decimal("-0.999")}, "fk_inventory_movements_sale_allocation"),
            ({"sale_allocation_id": None}, "ck_inventory_movements_sale_allocation"),
            (
                {"movement_type": "RECEIVE", "quantity_delta": Decimal("1")},
                "ck_inventory_movements_sale_allocation",
            ),
            ({"reason": "other"}, "ck_inventory_movements_adjustment_fields"),
        ):
            rejects(db, InventoryMovement, movement | movement_changes, name)
        with pytest.raises(IntegrityError) as err, db.begin_nested():
            db.execute(
                text("UPDATE sale_items SET unit_selling_price = 1.00001 WHERE id = :id"),
                {"id": item_id},
            )
        assert isinstance(err.value.orig, psycopg.Error)
        assert err.value.orig.diag.constraint_name == "ck_sale_items_selling_price"
        db.rollback()


@pytest.mark.parametrize("reverse", [False, True])
def test_multi_listing_concurrent_sales_serialize(selling: Receiving, reverse: bool) -> None:
    stock = selling
    a, _ = seed(stock, opening("a", quantity="1"))
    b, _ = seed(stock, opening("b", quantity="1"))
    start = Barrier(2)

    def submit(key: str, role: str, ids: tuple[str, str]) -> Response:
        start.wait(10)
        return sell(stock, key, *(item(listing) for listing in ids), role=role)

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(submit, "a", "admin", (a, b))
        second = workers.submit(submit, "b", "manager", (b, a) if reverse else (a, b))
        assert sorted([first.result(15).status_code, second.result(15).status_code]) == [201, 409]
    assert stock.purchasing.tenant.request("GET", endpoint(stock)).json()["total"] == 1


def test_concurrent_identical_sale_replay(selling: Receiving) -> None:
    stock = selling
    listing, _ = seed(stock, opening("dedupe"))
    start = Barrier(2)

    def submit() -> Response:
        start.wait(10)
        return sell(stock, "same", item(listing), role="staff")

    with ThreadPoolExecutor(max_workers=2) as workers:
        a, b = workers.submit(submit), workers.submit(submit)
        first, second = a.result(15), b.result(15)
    assert sorted([first.status_code, second.status_code]) == [200, 201]
    assert first.json() == second.json()


@pytest.mark.parametrize(
    "operation", ["receiving", "opening", "increase", "decrease", "quarantine", "release"]
)
@pytest.mark.parametrize("sale_first", [False, True])
def test_inventory_writers_on_both_sides_of_listing_lock(
    selling: Receiving,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    sale_first: bool,
) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    p = stock.purchasing
    product, listing = p.product("COORDINATED")
    _, ids = seed(
        stock,
        opening("existing", expiry_date="2080-01-01"),
        opening("fallback", expiry_date="2090-01-01"),
        listing=listing,
    )
    existing = ids["existing"]
    order = line = ""
    if operation == "receiving":
        supplier = p.supplier()
        p.terms(supplier, product)
        order = p.order(supplier)
        line = p.line(order, listing, "2")
        assert tenant.request("POST", f"{order}/submit").status_code == 200
    if operation == "release":
        assert post(stock, f"batches/{existing}/quarantine", "setup", HOLD).status_code == 200

    def mutate() -> Response:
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
                f"batches/{existing}/adjustments",
                "adjust",
                adjustment("1" if operation == "increase" else "-1", "2"),
                "manager",
            )
        return post(
            stock,
            f"batches/{existing}/{operation}",
            "change",
            HOLD if operation == "quarantine" else RELEASE,
            "manager",
        )

    held, competitor, finish = Event(), Event(), Event()
    lock = inventory_repo.lock_listings

    def gate(*args: Any) -> Any:
        if held.is_set():
            competitor.set()
            return lock(*args)
        result = lock(*args)
        held.set()
        assert finish.wait(8)
        return result

    monkeypatch.setattr(inventory_repo, "lock_listings", gate)

    def purchase() -> Response:
        return sell(stock, "sale", item(listing, "2"))

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(purchase if sale_first else mutate)
        try:
            assert held.wait(8)
            second = workers.submit(mutate if sale_first else purchase)
            assert competitor.wait(8)
            assert not second.done()
        finally:
            finish.set()
        primary, secondary = first.result(12), second.result(12)
    sale, mutation = (primary, secondary) if sale_first else (secondary, primary)
    assert sale.status_code == 201, sale.text
    allocations = sale.json()["items"][0]["allocations"]
    if operation in {"opening", "receiving"} and not sale_first:
        assert allocations[0]["batch_id"] == mutation.json()["batches"][0]["id"]
    elif (operation == "quarantine" and not sale_first) or (operation == "release" and sale_first):
        assert allocations[0]["batch_id"] == ids["fallback"]
    else:
        assert allocations[0]["batch_id"] == existing
    if operation == "decrease" and not sale_first:
        assert [allocation["quantity"] for allocation in allocations] == ["1.000", "1.000"]
    if sale_first and operation in {"increase", "decrease", "quarantine"}:
        assert mutation.status_code == 409
    else:
        assert mutation.status_code in {200, 201}, mutation.text
    assert all(
        not row["issues"]
        for row in tenant.request("GET", f"{stock.path}/reconciliation").json()["items"]
    )


@pytest.mark.parametrize("twice", [False, True])
def test_midnight_replans_under_listing_lock(
    selling: Receiving,
    monkeypatch: pytest.MonkeyPatch,
    twice: bool,
) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    listing, ids = seed(
        stock,
        opening("early", expiry_date="2080-01-01"),
        opening("later", expiry_date="2080-01-05"),
    )
    before = datetime(2080, 1, 1, 18, 29, tzinfo=UTC)
    after = datetime(2080, 1, 1, 18, 31, tzinfo=UTC)
    last = datetime(2080, 1, 2, 18, 31, tzinfo=UTC) if twice else after
    clocks = iter((before, after, after, last))
    monkeypatch.setattr(procurement, "clock", lambda _: next(clocks, last))
    candidates = sales_repo.candidates
    observed = []

    def probe(*args: Any) -> Any:
        observed.append(args[-2])
        if len(observed) == 2:
            # The first savepoint has rolled back. Another connection can lock the old
            # batch, but the listing mutex (acquired outside the savepoint) still holds.
            with Session(tenant.engine) as outside:
                assert (
                    outside.scalar(
                        select(InventoryBatch.id)
                        .where(InventoryBatch.id == UUID(ids["early"]))
                        .with_for_update(nowait=True)
                    )
                    is not None
                )
                with pytest.raises(OperationalError) as error, outside.begin_nested():
                    outside.execute(
                        text("SELECT id FROM store_products WHERE id=:id FOR NO KEY UPDATE NOWAIT"),
                        {"id": UUID(listing)},
                    )
                assert isinstance(error.value.orig, psycopg.Error)
                assert error.value.orig.sqlstate == "55P03"
        return candidates(*args)

    monkeypatch.setattr(sales_repo, "candidates", probe)
    entering_batch_lock = Event()
    waiting_pids: list[int] = []
    lock_batches = inventory_repo.lock_batches

    def watch(db: Session, org_id: UUID, store_id: UUID, batch_ids: set[UUID]) -> Any:
        if UUID(ids["early"]) in batch_ids:
            pid = db.scalar(text("SELECT pg_backend_pid()"))
            assert isinstance(pid, int)
            waiting_pids.append(pid)
            entering_batch_lock.set()
        return lock_batches(db, org_id, store_id, batch_ids)

    monkeypatch.setattr(inventory_repo, "lock_batches", watch)
    with ThreadPoolExecutor(max_workers=1) as workers, Session(tenant.engine) as blocker:
        assert (
            blocker.scalar(
                select(InventoryBatch.id)
                .where(InventoryBatch.id == UUID(ids["early"]))
                .with_for_update()
            )
            is not None
        )
        pending = workers.submit(sell, stock, "midnight", item(listing))
        try:
            assert entering_batch_lock.wait(5)
            query = text("SELECT cardinality(pg_blocking_pids(:pid))")
            deadline = monotonic() + 5
            while not blocker.scalar(query, {"pid": waiting_pids[0]}):
                assert monotonic() < deadline
        finally:
            blocker.rollback()
        sold = pending.result(10)
    assert len(observed) == 2 and observed[0] < observed[1]
    if twice:
        assert sold.status_code == 409
        assert sold.json()["detail"]["code"] == "inventory_business_date_changed"
        assert tenant.request("GET", endpoint(stock)).json()["total"] == 0
    else:
        assert sold.status_code == 201, sold.text
        assert sold.json()["items"][0]["allocations"][0]["batch_id"] == ids["later"]
        assert datetime.fromisoformat(sold.json()["sold_at"]) == after
    assert (
        tenant.request("GET", batch_path(stock, ids["early"])).json()["current_quantity"] == "2.000"
    )


@pytest.mark.parametrize("change", ["session", "grant"])
def test_waiting_sale_rechecks_authentication(
    selling: Receiving,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    listing, _ = seed(stock, opening("waiting"))
    entering = Event()

    def watched(db: Session, user: UUID) -> Any:
        entering.set()
        return lock_user(db, user)

    monkeypatch.setattr(catalogue_access, "lock_user", watched)
    with ThreadPoolExecutor(max_workers=1) as pool, Session(tenant.engine) as db:
        assert lock_user(db, tenant.users["manager"]) is not None
        pending = pool.submit(sell, stock, "waiting", item(listing), role="manager")
        assert entering.wait(8)
        if change == "session":
            auth = db.get(AuthSession, tenant.sessions["manager"])
            assert auth is not None
            auth.revoked_at = datetime.now(UTC)
            auth.revocation_reason = "logout"
        else:
            membership = db.get(StoreMembership, (tenant.store_id, tenant.users["manager"]))
            assert membership is not None
            membership.role = "analyst"
        db.commit()
        assert pending.result(12).status_code == (401 if change == "session" else 403)


def test_independent_listing_and_retirement_wait(
    selling: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    first, _ = seed(stock, opening("first", quantity="1"))
    second, _ = seed(stock, opening("second"))
    ready, finish, retirement = Event(), Event(), Event()
    lock = inventory_repo.lock_listings
    from app.repositories import organizations

    organization = organizations.organization

    def hold(db: Session, org_id: UUID, store_id: UUID, ids: set[UUID]) -> Any:
        result = lock(db, org_id, store_id, ids)
        if UUID(first) in ids:
            ready.set()
            assert finish.wait(10)
        return result

    def watch(db: Session, org_id: UUID, *, lock: bool = False) -> Any:
        if lock:
            retirement.set()
        return organization(db, org_id, lock=lock)

    monkeypatch.setattr(inventory_repo, "lock_listings", hold)
    monkeypatch.setattr(organizations, "organization", watch)
    with ThreadPoolExecutor(max_workers=3) as workers:
        a = workers.submit(sell, stock, "first", item(first))
        try:
            assert ready.wait(8)
            # Run the independent sale before the exclusive lock queues on the organization.
            b = workers.submit(sell, stock, "second", item(second), role="manager")
            assert b.result(8).status_code == 201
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


def test_0006_compatible_sentinels_and_fail_closed_downgrade(
    selling: Receiving,
    database_configuration: DatabaseTestSettings,
) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    order, lines, _ = stock.ordered()
    receipt_body = {"items": [group(lines[0], batch("2"))]}
    receipt = stock.receive(order, "legacy", receipt_body)
    assert receipt.status_code == 201
    listing, batches = seed(stock, opening("operations", quantity="1"))
    path = f"batches/{batches['operations']}"
    corrected = post(stock, f"{path}/adjustments", "legacy", adjustment("1", "1"))
    held = post(stock, f"{path}/quarantine", "legacy", HOLD)
    released = post(stock, f"{path}/release", "legacy", RELEASE)
    assert [corrected.status_code, held.status_code, released.status_code] == [201, 200, 200]
    with tenant.engine.begin() as conn:
        config = migration_config(conn, database_configuration)
        command.downgrade(config, "0005")
        assert MigrationContext.configure(conn).get_current_revision() == "0005"
        sentinel_names = (
            "organizations",
            "auth_sessions",
            "store_products",
            "purchase_orders",
            "inventory_receipts",
            "inventory_batches",
            "inventory_movements",
            "inventory_batch_status_events",
            "inventory_batch_lifecycle_requests",
        )
        # Strip the one added nullable column to compare the existing movement data exactly.
        before = {
            name: conn.execute(
                text(f"SELECT to_jsonb(t) - 'sale_allocation_id' FROM {name} t ORDER BY id")
            ).all()
            for name in sentinel_names
        }
        command.upgrade(config, "0006")
        assert before == {
            name: conn.execute(
                text(f"SELECT to_jsonb(t) - 'sale_allocation_id' FROM {name} t ORDER BY id")
            ).all()
            for name in sentinel_names
        }
        command.upgrade(config, "0007")
        command.check(config)
    assert stock.receive(order, "legacy", receipt_body).json() == receipt.json()
    assert (
        post(stock, f"{path}/adjustments", "legacy", adjustment("1", "1")).json()
        == corrected.json()
    )
    accepted = sell(stock, "after-migration", item(listing, "2"))
    assert accepted.status_code == 201, accepted.text
    assert post(stock, f"{path}/quarantine", "legacy", HOLD).json() == held.json()
    assert post(stock, f"{path}/release", "legacy", RELEASE).json() == released.json()
    with tenant.engine.connect() as conn:
        config = migration_config(conn, database_configuration)
        command.downgrade(config, "0006")
        tables = (
            "sales",
            "sale_items",
            "sale_allocations",
            "inventory_movements",
            "inventory_batches",
            "inventory_batch_status_events",
        )
        counts = [conn.scalar(text(f"SELECT count(*) FROM {name}")) for name in tables]
        with (
            pytest.raises(RuntimeError, match="Sales history cannot be represented"),
            conn.begin_nested(),
        ):
            command.downgrade(config, "0005")
        assert MigrationContext.configure(conn).get_current_revision() == "0006"
        assert [conn.scalar(text(f"SELECT count(*) FROM {name}")) for name in tables] == counts
        command.upgrade(config, "0007")
        command.check(config)


def test_large_precise_amounts_and_closed_batches(selling: Receiving) -> None:
    stock = selling
    tenant = stock.purchasing.tenant
    quantity = "99999999999.999"
    price = "9999999999.9999"
    listing, ids = seed(stock, opening("max", quantity=quantity, unit_cost=price), unit="kg")
    assert (
        tenant.request(
            "PATCH", f"{tenant.store_path}/products/{listing}", body={"selling_price": price}
        ).status_code
        == 200
    )
    sold = sell(stock, "large", item(listing, quantity, expected_list_price=price))
    assert sold.status_code == 201
    assert sold.json()["revenue"] == "999999999999980000000.0000"
    assert sold.json()["cogs_by_currency"][0]["amount"] == sold.json()["revenue"]
    assert sold.json()["gross_profit"] == "0.0000"
    assert (
        tenant.request("GET", endpoint(stock)).json()["items"][0]["revenue"]
        == sold.json()["revenue"]
    )
    conflict = sell(stock, "closed", item(listing, "0.001", expected_list_price=price))
    assert (
        conflict.status_code == 409
        and conflict.json()["detail"]["code"] == "insufficient_sellable_stock"
    )
    assert tenant.request("GET", batch_path(stock, ids["max"])).json()["status"] == "closed"
