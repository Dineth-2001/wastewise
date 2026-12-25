from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Connection, event, insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    InventoryBatch,
    InventoryReceipt,
    Product,
    Sale,
    SaleAllocation,
    SaleItem,
    Store,
    StoreProduct,
    WasteRecord,
)
from app.repositories.analytics import EventScope, sales_metrics, waste_metrics, waste_ranking
from app.repositories.inventory_reports import store_snapshot
from tests.integration.test_catalogue import Tenant
from tests.integration.test_catalogue import tenant as tenant

pytestmark = pytest.mark.integration
PRODUCTS = 80
SALES_PER_STORE = 2400
WASTE_PER_STORE = 3000
START = date(2025, 1, 1)
END = date(2026, 1, 2)
REFERENCE = datetime(2026, 1, 2, 12, tzinfo=UTC)


def load_fixture(db: Session, tenant: Tenant) -> None:
    org = tenant.org_id
    actor = tenant.users["admin"]
    stores = [tenant.store_id, tenant.other_store_id, uuid4(), uuid4()]
    db.execute(
        insert(Store),
        [
            dict(
                id=store,
                organization_id=org,
                name=f"Plan store {number}",
                code=f"PLAN-{number}",
                timezone="UTC",
                is_active=number == 2,
            )
            for number, store in enumerate(stores[2:], start=2)
        ],
    )
    products = [uuid4() for _ in range(PRODUCTS)]
    db.execute(
        insert(Product),
        [
            dict(
                id=product,
                organization_id=org,
                category_id=tenant.category_id,
                sku=f"PLAN-{i}",
                name=f"Plan product {i}",
                unit_of_measure=("each", "kg")[i % 2],
                is_perishable=True,
                is_active=i % 11 != 0,
            )
            for i, product in enumerate(products)
        ],
    )
    listings, receipts, batches, sales, items, allocations, waste = ([] for _ in range(7))
    for store_index, store in enumerate(stores):
        scope = dict(organization_id=org, store_id=store)
        opened = datetime(2024, 12, 1, tzinfo=UTC)
        currencies = ("LKR", "USD")
        receipt_ids = [uuid4(), uuid4()]
        for receipt, currency in zip(receipt_ids, currencies, strict=True):
            receipts.append(
                dict(
                    id=receipt,
                    **scope,
                    source_type="opening_stock",
                    currency_code=currency,
                    received_by=actor,
                    received_at=opened,
                    notes="Plan fixture opening stock",
                    idempotency_key=receipt.hex,
                    request_fingerprint=bytes(32),
                )
            )
        stock = {}
        for i, product in enumerate(products):
            listing = uuid4()
            listings.append(
                dict(
                    id=listing,
                    **scope,
                    product_id=product,
                    selling_price=10,
                    reorder_point=3,
                    safety_stock=0,
                    is_active=i % 13 != 0,
                )
            )
            stock[i] = (listing, [uuid4() for _ in range(4)])
            for j, batch in enumerate(stock[i][1]):
                batches.append(
                    dict(
                        id=batch,
                        **scope,
                        store_product_id=listing,
                        source_type="opening_stock",
                        acquisition_cost_origin=("estimated", "documented")[j % 2],
                        receipt_id=receipt_ids[j % 2],
                        batch_number=f"B-{i}-{j}",
                        initial_quantity=150,
                        current_quantity=(0, 2, 20, 30)[j],
                        unit_cost=(0, 2, 3, 4)[j],
                        received_at=opened,
                        expiry_date=date(2025, 12, 30) + timedelta(days=j * 4),
                        status=("closed", "quarantined", "available", "available")[j],
                    )
                )
        for i in range(SALES_PER_STORE):
            sale = uuid4()
            sold_at = datetime(2025, 1, 1, 10, tzinfo=UTC) + timedelta(
                days=(i * 53 + store_index) % 366
            )
            sales.append(
                dict(
                    id=sale,
                    **scope,
                    recorded_by=actor,
                    transaction_number=f"SAL-{sale.hex.upper()}",
                    currency_code="LKR",
                    sold_at=sold_at,
                    idempotency_key=sale.hex,
                    request_fingerprint=bytes(32),
                    fingerprint_version=1,
                )
            )
            for j in range(2):
                listing, lots = stock[(i * 7 + j) % PRODUCTS]
                item = uuid4()
                items.append(
                    dict(
                        id=item,
                        **scope,
                        sale_id=sale,
                        store_product_id=listing,
                        quantity=2,
                        unit_list_price=10,
                        unit_selling_price=9 - i % 3,
                    )
                )
                for k in range(2):
                    allocations.append(
                        dict(
                            **scope,
                            sale_item_id=item,
                            store_product_id=listing,
                            batch_id=lots[k],
                            allocation_sequence=k + 1,
                            quantity=1,
                            unit_acquisition_cost=(0, 2)[k],
                            acquisition_currency_code=currencies[k],
                            acquisition_cost_origin=("estimated", "documented")[k],
                        )
                    )
        for i in range(WASTE_PER_STORE):
            listing, lots = stock[(i * 7) % PRODUCTS]
            disposal = uuid4()
            k = (i // PRODUCTS + store_index) % 4
            wasted_at = datetime(2025, 1, 1, 13, tzinfo=UTC) + timedelta(
                days=(i * 29 + store_index) % 366
            )
            waste.append(
                dict(
                    id=disposal,
                    **scope,
                    recorded_by=actor,
                    store_product_id=listing,
                    batch_id=lots[k],
                    quantity=1,
                    reason=("damaged", "spoiled")[i % 2],
                    wasted_at=wasted_at,
                    unit_acquisition_cost=(0, 2, 3, 4)[k],
                    acquisition_currency_code=currencies[k % 2],
                    acquisition_cost_origin=("estimated", "documented")[k % 2],
                    idempotency_key=disposal.hex,
                    request_fingerprint=bytes(32),
                    fingerprint_version=1,
                )
            )
    for model, rows in (
        (StoreProduct, listings),
        (InventoryReceipt, receipts),
        (InventoryBatch, batches),
        (Sale, sales),
        (SaleItem, items),
        (SaleAllocation, allocations),
        (WasteRecord, waste),
    ):
        db.execute(insert(model), rows)
    db.connection().exec_driver_sql(
        "ANALYZE sales, sale_items, sale_allocations, waste_records, "
        "stores, products, store_products, inventory_batches, inventory_receipts"
    )


def explain(connection: Connection, label: str, run: Callable[[], object]) -> None:
    statements: list[tuple[str, Any]] = []

    def capture(
        _conn: Connection,
        _cursor: Any,
        statement: str,
        parameters: Any,
        _context: Any,
        _executemany: bool,
    ) -> None:
        statements.append((statement, parameters))

    event.listen(connection, "before_cursor_execute", capture)
    try:
        run()
    finally:
        event.remove(connection, "before_cursor_execute", capture)
    assert statements
    for count, (statement, parameters) in enumerate(statements, 1):
        report = connection.exec_driver_sql(
            "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + statement, parameters
        ).scalar_one()[0]
        plan = report["Plan"]
        stack = [plan]
        scans, joins, sorts = set(), set(), set()
        while stack:
            node = stack.pop()
            if "Scan" in node["Node Type"]:
                scans.add(
                    f"{node['Node Type']}:{node.get('Relation Name', node.get('CTE Name', ''))}"
                )
            if "Join" in node["Node Type"] or node["Node Type"] == "Nested Loop":
                joins.add(node["Node Type"])
            if "Sort Method" in node:
                sorts.add(
                    f"{node['Sort Method']}:{node['Sort Space Used']}{node['Sort Space Type']}"
                )
            stack.extend(node.get("Plans", ()))
        print(
            label,
            count,
            f"{report['Execution Time']}ms",
            f"rows={plan['Actual Rows']}",
            f"hits={plan.get('Shared Hit Blocks', 0)} reads={plan.get('Shared Read Blocks', 0)}",
            f"temp_read={plan.get('Temp Read Blocks', 0)}",
            f"temp_write={plan.get('Temp Written Blocks', 0)}",
            "scans=" + ",".join(sorted(scans)),
            "joins=" + ",".join(sorted(joins)),
            "sorts=" + ",".join(sorted(sorts)),
        )


def test_operational_analytics_plans(
    tenant: Tenant, database_configuration: DatabaseTestSettings
) -> None:
    with Session(tenant.engine) as db:
        connection = db.connection()
        verify_test_connection(connection, database_configuration, Settings())
        load_fixture(db, tenant)
        full = EventScope(
            tenant.org_id, tenant.store_id, False, "Asia/Colombo", START, END, REFERENCE
        )
        daily = EventScope(
            tenant.org_id,
            tenant.store_id,
            False,
            "Asia/Colombo",
            END - timedelta(days=92),
            END,
            REFERENCE,
        )
        narrow = EventScope(
            tenant.org_id,
            tenant.store_id,
            False,
            "Asia/Colombo",
            END - timedelta(days=1),
            END,
            REFERENCE,
        )
        organization = EventScope(
            tenant.org_id, None, False, "UTC", END - timedelta(days=92), END, REFERENCE
        )
        explain(connection, "sales-one-day", lambda: sales_metrics(db, narrow, "day"))
        explain(connection, "sales-daily-92", lambda: sales_metrics(db, daily, "day"))
        explain(connection, "sales-store-366", lambda: sales_metrics(db, full, None))
        explain(connection, "org-sales-92", lambda: sales_metrics(db, organization, None))
        explain(connection, "org-waste-92", lambda: waste_metrics(db, organization))
        explain(connection, "waste-daily-92", lambda: waste_metrics(db, daily, "day"))
        explain(connection, "waste-weekly-366", lambda: waste_metrics(db, full, "week"))
        explain(connection, "waste-ranking-first", lambda: waste_ranking(db, full, "LKR", 20, 0))
        explain(connection, "waste-ranking-deep", lambda: waste_ranking(db, full, "LKR", 20, 60))
        explain(
            connection,
            "current-stock",
            lambda: store_snapshot(db, tenant.org_id, tenant.store_id, END, 7),
        )
        db.rollback()
