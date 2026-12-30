from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import perf_counter
from tracemalloc import get_traced_memory
from tracemalloc import start as trace_start
from tracemalloc import stop as trace_stop
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import and_, func, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    InventoryBatch,
    InventoryReceipt,
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    SaleItem,
    Supplier,
    SupplierProduct,
)
from app.repositories import replenishment as repo
from app.repositories import waste_projection as inventory_repo
from app.repositories.analytics import EventScope
from app.repositories.procurement import LINE_SCOPE, OUTSTANDING
from app.services import forecasts
from app.services import replenishment as service
from app.services import replenishment_policy as policy
from app.services.expiry_simulation import run as run_simulation
from tests.integration.test_analytics import sale_header
from tests.integration.test_analytics_plans import explain
from tests.integration.test_catalogue import Tenant
from tests.integration.test_catalogue import tenant as tenant
from tests.integration.test_forecasts import body
from tests.integration.test_inventory import Receiving
from tests.integration.test_inventory import receiving as receiving
from tests.integration.test_inventory_operations import opening
from tests.integration.test_procurement import purchasing as purchasing
from tests.integration.test_replenishment import LOCAL, get
from tests.integration.test_sales import seed
from tests.integration.test_sales import selling as selling
from tests.integration.test_waste_projection import duplicate_batches, mock_forecast

pytestmark = pytest.mark.integration


def create_orders(
    db: Session,
    tenant: Tenant,
    product: UUID,
    listing: UUID,
    suppliers: list[UUID],
    now: datetime,
    count: int,
    *,
    split: bool = False,
) -> list[UUID]:
    orders, lines, receipts, batches = [], [], [], []
    for index in range(count):
        order_id, item_id, receipt_id = uuid4(), uuid4(), uuid4()
        supplier = suppliers[index % len(suppliers)]
        partial = split and index % 2 == 0
        currency = "LKR" if index % 3 else "USD"
        orders.append(
            PurchaseOrder(
                id=order_id,
                organization_id=tenant.org_id,
                store_id=tenant.store_id,
                supplier_id=supplier,
                created_by=tenant.users["admin"],
                order_number=f"PO-{order_id.hex.upper()}",
                currency_code=currency,
                status="partially_received" if partial else "ordered",
                ordered_at=now,
                created_at=now,
                expected_delivery_date=now.astimezone(LOCAL).date() + timedelta(days=1),
            )
        )
        lines.append(
            PurchaseOrderItem(
                id=item_id,
                organization_id=tenant.org_id,
                store_id=tenant.store_id,
                supplier_id=supplier,
                product_id=product,
                purchase_order_id=order_id,
                store_product_id=listing,
                ordered_quantity=Decimal(".003" if partial else ".001"),
                unit_cost=Decimal(1),
                minimum_order_quantity_snapshot=Decimal(".001"),
                order_multiple_snapshot=Decimal(".001"),
                lead_time_days_snapshot=1,
            )
        )
        if partial:
            receipts.append(
                InventoryReceipt(
                    id=receipt_id,
                    organization_id=tenant.org_id,
                    store_id=tenant.store_id,
                    purchase_order_id=order_id,
                    supplier_id=supplier,
                    source_type="purchase_order",
                    currency_code=currency,
                    order_status_after="partially_received",
                    received_by=tenant.users["admin"],
                    received_at=now,
                    idempotency_key=receipt_id.hex,
                    request_fingerprint=bytes(32),
                )
            )
            for suffix in "AB":
                batches.append(
                    InventoryBatch(
                        organization_id=tenant.org_id,
                        store_id=tenant.store_id,
                        store_product_id=listing,
                        purchase_order_id=order_id,
                        purchase_order_item_id=item_id,
                        receipt_id=receipt_id,
                        source_type="purchase_order",
                        acquisition_cost_origin="purchase_order",
                        batch_number=f"{receipt_id.hex}-{suffix}",
                        initial_quantity=Decimal(".001"),
                        current_quantity=Decimal(0),
                        unit_cost=Decimal(1),
                        expiry_date=now.date(),
                        received_at=now,
                        status="closed",
                    )
                )
    for rows in (orders, lines, receipts, batches):
        db.add_all(rows)
        db.flush()
    return [line.id for line in lines]


def comparison_query(tenant: Tenant, listing: UUID) -> Any:
    i, o, b = PurchaseOrderItem, PurchaseOrder, InventoryBatch
    received = (
        select(func.coalesce(func.sum(b.initial_quantity), 0))
        .where(
            b.organization_id == i.organization_id,
            b.store_id == i.store_id,
            b.store_product_id == i.store_product_id,
            b.purchase_order_id == i.purchase_order_id,
            b.purchase_order_item_id == i.id,
        )
        .correlate(i)
        .scalar_subquery()
    )
    return (
        select(i.id, i.ordered_quantity - received)
        .select_from(i)
        .join(o, and_(LINE_SCOPE, o.supplier_id == i.supplier_id))
        .where(
            i.organization_id == tenant.org_id,
            i.store_id == tenant.store_id,
            i.store_product_id == listing,
            o.status.in_(OUTSTANDING),
        )
        .order_by(i.id)
        .limit(257)
    )


def test_open_line_selection_preserves_uuid_order_and_counts_zero_outstanding(
    receiving: Receiving, database_configuration: DatabaseTestSettings
) -> None:
    buying = receiving.purchasing
    tenant = buying.tenant
    product, listing = map(UUID, buying.product("OPEN-LINE-CAP", "kg"))
    other_product, other_listing = map(UUID, buying.product("OTHER-OPEN-LINE", "kg"))
    supplier = buying.supplier()
    for product_id in (product, other_product):
        buying.terms(
            supplier, str(product_id), minimum_order_quantity="0.001", order_multiple="0.001"
        )

    supplier_id = UUID(supplier)
    now = datetime.now(UTC)
    historical = now - timedelta(days=180)
    cap = policy.MAX_INCOMING_LINES
    args = (tenant, product, listing, [supplier_id])
    other_args = (tenant, other_product, other_listing, [supplier_id])
    scope = (tenant.org_id, tenant.store_id, listing)
    with Session(tenant.engine) as db:
        verify_test_connection(db.connection(), database_configuration, Settings())
        eligible = create_orders(db, *args, now, cap, split=True)
        # This line is fulfilled, but its order remains partial because an
        # unrelated listing on the same order still has outstanding quantity.
        fulfilled = db.get_one(PurchaseOrderItem, eligible[0])
        fulfilled.ordered_quantity = Decimal("0.002")
        db.add(
            PurchaseOrderItem(
                organization_id=tenant.org_id,
                store_id=tenant.store_id,
                purchase_order_id=fulfilled.purchase_order_id,
                supplier_id=supplier_id,
                product_id=other_product,
                store_product_id=other_listing,
                ordered_quantity=Decimal("0.004"),
                unit_cost=Decimal(1),
                minimum_order_quantity_snapshot=Decimal("0.001"),
                order_multiple_snapshot=Decimal("0.001"),
                lead_time_days_snapshot=1,
            )
        )
        (received,) = create_orders(db, *args, historical, 1, split=True)
        received_line = db.get_one(PurchaseOrderItem, received)
        received_line.ordered_quantity = Decimal("0.002")
        db.get_one(PurchaseOrder, received_line.purchase_order_id).status = "received"
        draft, cancelled = create_orders(db, *args, historical, 2)
        draft_order = db.get_one(
            PurchaseOrder, db.get_one(PurchaseOrderItem, draft).purchase_order_id
        )
        draft_order.status = "draft"
        draft_order.ordered_at = None
        cancelled_order = db.get_one(
            PurchaseOrder, db.get_one(PurchaseOrderItem, cancelled).purchase_order_id
        )
        cancelled_order.status = "cancelled"
        cancelled_order.cancelled_at = historical
        create_orders(db, *other_args, historical, 3, split=True)
        db.flush()

        expected = dict.fromkeys(eligible, Decimal("0.001"))
        expected[fulfilled.id] = Decimal("0.000")
        assert [
            (row.item_id, row.quantity, row.invalid_receipts)
            for row in repo.outstanding(db, *scope)
        ] == [(line_id, expected[line_id], 0) for line_id in sorted(expected)]

        expected.update(dict.fromkeys(create_orders(db, *args, now, 2), Decimal("0.001")))
        assert [
            (row.item_id, row.quantity, row.invalid_receipts)
            for row in repo.outstanding(db, *scope)
        ] == [(line_id, expected[line_id], 0) for line_id in sorted(expected)[: cap + 1]]
        db.rollback()


def test_joint_cap_plans_and_request(
    selling: Receiving,
    database_configuration: DatabaseTestSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = selling.purchasing.tenant
    p, listing = selling.purchasing.product("JOINT-CAP", "kg")
    product_id, listing_id = UUID(p), UUID(listing)
    _, a = seed(selling, opening("A", quantity="0.001"), listing=listing)
    _, b = seed(selling, opening("B", quantity="0.001"), listing=listing)
    batch_a, batch_b = UUID(a["A"]), UUID(b["B"])
    suppliers = [uuid4() for _ in range(16)]
    now = datetime.now(UTC)
    today = now.astimezone(LOCAL).date()
    with Session(tenant.engine) as db:
        connection = db.connection()
        verify_test_connection(connection, database_configuration, Settings())
        db.add_all(
            Supplier(id=key, organization_id=tenant.org_id, name=f"Cap supplier {i}")
            for i, key in enumerate(suppliers)
        )
        db.flush()
        db.add_all(
            SupplierProduct(
                organization_id=tenant.org_id,
                supplier_id=key,
                product_id=product_id,
                unit_cost=Decimal(i + 1),
                lead_time_days=1,
                minimum_order_quantity=Decimal(1),
                order_multiple=Decimal(1),
            )
            for i, key in enumerate(suppliers)
        )
        db.execute(
            update(Product).where(Product.id == product_id).values(default_shelf_life_days=30)
        )
        db.commit()
        # Run the plan fixture entirely inside a rollback boundary. Load the
        # same bounded stock/order shape separately for the HTTP measurements.
        duplicate_batches(db, batch_a, batch_b, 4998)
        create_orders(db, tenant, product_id, listing_id, suppliers, now, 256, split=True)
        headers = [sale_header(tenant, now - timedelta(seconds=i % 90)) for i in range(6000)]
        db.add_all(headers)
        db.flush()
        db.add_all(
            SaleItem(
                organization_id=tenant.org_id,
                store_id=tenant.store_id,
                sale_id=sale.id,
                store_product_id=listing_id,
                quantity=Decimal(1),
                unit_list_price=Decimal(1),
                unit_selling_price=Decimal(1),
            )
            for sale in headers
        )
        db.flush()
        connection = db.connection()
        verify_test_connection(connection, database_configuration, Settings())
        current = EventScope(
            tenant.org_id, tenant.store_id, False, str(LOCAL), today, today + timedelta(days=1), now
        )
        stock = inventory_repo.positive_batches(tenant.org_id, tenant.store_id, listing_id, today)
        per_line = comparison_query(tenant, listing_id)
        outstanding = repo.outstanding(db, tenant.org_id, tenant.store_id, listing_id)
        assert [(row.item_id, row.quantity) for row in outstanding] == [
            (key, amount) for key, amount in db.execute(per_line)
        ]
        assert len(outstanding) == 256 and all(
            row.quantity == Decimal(".001") and row.invalid_receipts == 0 for row in outstanding
        )
        explain(connection, "stock 5000", lambda: inventory_repo.inventory_details(db, stock))
        explain(
            connection,
            "same-day sales 6000",
            lambda: inventory_repo.current_sales(db, current, listing_id),
        )
        explain(connection, "per-line 256", lambda: db.execute(per_line).all())
        explain(
            connection,
            "bounded per-line with receipt validation 256",
            lambda: repo.outstanding(db, tenant.org_id, tenant.store_id, listing_id),
        )
        explain(
            connection,
            "terms 16",
            lambda: repo.eligible_suppliers(db, tenant.org_id, tenant.store_id, listing_id),
        )
        db.rollback()
        duplicate_batches(db, batch_a, batch_b, 4998)
        create_orders(db, tenant, product_id, listing_id, suppliers, now, 256, split=True)
        db.commit()

    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(6)))
    assess = policy.assess
    baseline = run_simulation
    outstanding_query = repo.outstanding
    measurements: list[tuple[float, int]] = []
    baseline_durations: list[float] = []
    query_durations: list[float] = []

    def timed_outstanding(db: Session, org: UUID, store: UUID, listing: UUID) -> list[RowMapping]:
        before = perf_counter()
        result = outstanding_query(db, org, store, listing)
        query_durations.append(perf_counter() - before)
        return result

    def timed_assessment(*args: Any) -> policy.Assessment:
        before = perf_counter()
        result = assess(*args)
        measurements.append((perf_counter() - before, result.simulations))
        return result

    def timed_baseline(*args: Any) -> Any:
        before = perf_counter()
        result = baseline(*args)
        baseline_durations.append(perf_counter() - before)
        return result

    monkeypatch.setattr(policy, "assess", timed_assessment)
    monkeypatch.setattr(service, "run", timed_baseline)
    monkeypatch.setattr(repo, "outstanding", timed_outstanding)
    before = perf_counter()
    response = get(tenant, listing)
    duration = perf_counter() - before
    result = body(response)
    assert result["inventory"]["positive_batch_count"] == 5000
    assert result["decision"] in {"recommended", "required_constrained"}
    assert len(result["alternatives"]) == 3
    assert measurements[0][1] == 49
    assert sum(
        (Decimal(r["quantity"]) for r in result["incoming"]["scheduled"]), Decimal(0)
    ) == Decimal(".256")
    trace_start()
    try:
        before = perf_counter()
        traced = get(tenant, listing)
        traced_time = perf_counter() - before
        _, peak = get_traced_memory()
    finally:
        trace_stop()
    assert body(traced)["decision"] == result["decision"]
    print(
        f"joint cap: simulations={measurements[0][1]} latency={duration:.3f}s "
        f"outstanding={query_durations[0]:.3f}s "
        f"policy={measurements[0][0] + baseline_durations[0]:.3f}s "
        f"bytes={len(response.content)} traced_latency={traced_time:.3f}s "
        f"traced_outstanding={query_durations[1]:.3f}s "
        f"traced_policy={measurements[1][0] + baseline_durations[1]:.3f}s traced_peak={peak}"
    )
    extra = uuid4()
    with Session(tenant.engine) as db:
        db.add(Supplier(id=extra, organization_id=tenant.org_id, name="Overflow"))
        db.flush()
        db.add(
            SupplierProduct(
                organization_id=tenant.org_id,
                supplier_id=extra,
                product_id=product_id,
                unit_cost=Decimal(1),
                lead_time_days=1,
                minimum_order_quantity=Decimal(1),
                order_multiple=Decimal(1),
            )
        )
        db.commit()
    assert body(get(tenant, listing))["reasons"] == ["supplier_scope_too_large"]
    with Session(tenant.engine) as db:
        create_orders(db, tenant, product_id, listing_id, suppliers, now, 1)
        db.commit()
    assert body(get(tenant, listing))["reasons"] == ["incoming_scope_too_large"]
    with Session(tenant.engine) as db:
        duplicate_batches(db, batch_a, batch_b, 1)
        db.commit()
    assert body(get(tenant, listing))["reasons"] == ["inventory_scope_too_large"]
