from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from threading import Event
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import Response
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.models import (
    InventoryBatch,
    InventoryMovement,
    InventoryReceipt,
    PurchaseOrder,
    PurchaseOrderItem,
    Store,
    StoreProduct,
    WasteRecord,
)
from app.repositories import replenishment as repo
from app.repositories import waste_projection
from app.services import auth, forecasts, replenishment
from app.services import replenishment_policy as policy
from app.services.authorization import STORE
from tests.integration.test_catalogue import Tenant
from tests.integration.test_catalogue import tenant as tenant
from tests.integration.test_forecasts import age_listing, backdate, body
from tests.integration.test_inventory import Receiving, batch, group
from tests.integration.test_inventory import receiving as receiving
from tests.integration.test_inventory_operations import opening
from tests.integration.test_procurement import purchasing as purchasing
from tests.integration.test_sales import item, seed, sell
from tests.integration.test_sales import selling as selling
from tests.integration.test_waste_projection import mock_forecast

pytestmark = pytest.mark.integration
LOCAL = ZoneInfo("Asia/Colombo")


def path(tenant: Tenant, listing: str) -> str:
    return f"{tenant.store_path}/products/{listing}/replenishment-recommendation"


def get(tenant: Tenant, listing: str, role: str = "admin", query: str = "") -> Response:
    return tenant.request("GET", path(tenant, listing) + query, role=role)


def history(stock: Receiving) -> tuple[Tenant, str, str]:
    tenant = stock.purchasing.tenant
    product, listing = stock.purchasing.product("REPL-HISTORY")
    assert (
        tenant.request(
            "PATCH", f"{tenant.path}/products/{product}", body={"default_shelf_life_days": 20}
        ).status_code
        == 200
    )
    assert (
        tenant.request(
            "PATCH", f"{tenant.store_path}/products/{listing}", body={"safety_stock": "0"}
        ).status_code
        == 200
    )
    today = datetime.now(LOCAL).date()
    start = today - timedelta(days=7)
    with Session(tenant.engine) as db:
        age_listing(
            db, tenant, listing, datetime.combine(start - timedelta(days=2), time.min, LOCAL)
        )
        db.commit()
    seed(stock, opening("history", quantity="28"), listing=listing)
    for offset in range(7):
        sale = sell(stock, f"history-{offset}", item(listing, "4"))
        assert sale.status_code == 201
        with Session(tenant.engine) as db:
            backdate(
                db,
                sale.json()["id"],
                datetime.combine(start + timedelta(days=offset), time.min, LOCAL),
            )
            db.commit()
    return tenant, product, listing


def observe_counts(tenant: Tenant) -> list[int]:
    with Session(tenant.engine) as db:
        return [
            db.scalar(
                select(func.count())
                .select_from(model)
                .where(model.organization_id == tenant.org_id)
            )
            or 0
            for model in (
                InventoryBatch,
                InventoryReceipt,
                InventoryMovement,
                WasteRecord,
                PurchaseOrder,
            )
        ]


def test_real_forecast_and_retired_split_receipts(selling: Receiving) -> None:
    tenant, product, listing = history(selling)
    today = datetime.now(LOCAL).date()
    buying = selling.purchasing
    previous = buying.supplier("Frozen supplier")
    frozen = buying.terms(previous, product)
    order = buying.order(previous, expected_delivery_date=(today + timedelta(days=1)).isoformat())
    line = buying.line(order, listing, "6")
    assert tenant.request("POST", f"{order}/submit").status_code == 200
    assert (
        tenant.request(
            "POST", f"{buying.suppliers}/{previous}/products/{frozen}/deactivate"
        ).status_code
        == 204
    )
    received = selling.receive(
        order, "split", {"items": [group(line, batch("1", "A"), batch("2", "B"))]}
    )
    assert received.status_code == 201, received.text
    actual = sell(selling, "sold-entire-receipt", item(listing, "3"))
    assert actual.status_code == 201 and len(actual.json()["items"][0]["allocations"]) == 2
    current = buying.supplier("Current supplier")
    term = buying.terms(
        current, product, lead_time_days=0, minimum_order_quantity="2", order_multiple="2"
    )
    before = observe_counts(tenant)
    result = body(get(tenant, listing))
    assert result["status"] == "available" and result["decision"] == "recommended"
    assert result["forecast"]["model_name"] == "seasonal_naive_7"
    assert result["today"]["recorded_sales"] == "3.000"
    assert result["today"]["remaining_forecast"] == "1.000"
    assert result["inventory"]["sellable_quantity"] == "0.000"
    assert result["incoming"]["scheduled"] == [
        {"date": (today + timedelta(days=1)).isoformat(), "currency": "LKR", "quantity": "3.000"}
    ]
    selected = result["recommendation"]
    assert selected["terms"]["supplier_term_id"] == term
    assert selected["terms"]["supplier_id"] == current
    assert selected["quantity"] == "6.000"
    assert selected["estimated_total"] == "14.1006"
    assert selected["outcomes"]["coverage_unfulfilled"] == "0.000"
    assert "same_day_arrival_before_remaining_sales_assumed" in selected["warnings"]
    assert observe_counts(tenant) == before


def test_permissions_inactive_scope_and_query(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    product = tenant.product()
    listing = tenant.listing(product)
    assert tenant.client.get(path(tenant, listing)).status_code == 401
    assert get(tenant, listing, "other_admin").status_code == 404
    assert get(tenant, listing, "analyst").status_code == 403
    assert get(tenant, listing, "staff").status_code == 403
    manager = STORE["store_manager"]
    for permission in replenishment.GRANTS:
        monkeypatch.setitem(STORE, "store_manager", manager - {permission})
        assert get(tenant, listing, "manager").status_code == 403
    monkeypatch.setitem(STORE, "store_manager", manager)
    assert body(get(tenant, listing, "manager"))["reasons"] == ["insufficient_history"]
    assert get(tenant, listing, query="?horizon=14").status_code == 422
    assert get(tenant, listing, query="?x=1&x=2").status_code == 422
    other = path(tenant, listing).replace(str(tenant.store_id), str(tenant.other_store_id))
    assert tenant.request("GET", other).status_code == 404
    with Session(tenant.engine) as db:
        db.execute(
            update(StoreProduct).where(StoreProduct.id == UUID(listing)).values(is_active=False)
        )
        db.commit()
    assert get(tenant, listing).status_code == 404


def test_open_line_exclusions_and_inconsistent_receipt_fail_closed(receiving: Receiving) -> None:
    tenant = receiving.purchasing.tenant
    buying = receiving.purchasing
    product, listing = buying.product("SCOPE-REPL")
    assert (
        tenant.request(
            "PATCH", f"{tenant.path}/products/{product}", body={"default_shelf_life_days": 20}
        ).status_code
        == 200
    )
    supplier = buying.supplier()
    buying.terms(supplier, product)
    today = datetime.now(LOCAL).date()
    expected = (today + timedelta(days=1)).isoformat()
    draft = buying.order(supplier, expected_delivery_date=expected)
    buying.line(draft, listing, "10")
    cancelled = buying.order(supplier, expected_delivery_date=expected)
    buying.line(cancelled, listing, "10")
    assert tenant.request("POST", f"{cancelled}/cancel").status_code == 200
    complete = buying.order(supplier, expected_delivery_date=expected)
    complete_line = buying.line(complete, listing, "2")
    assert tenant.request("POST", f"{complete}/submit").status_code == 200
    assert (
        receiving.receive(
            complete, "complete", {"items": [group(complete_line, batch("2"))]}
        ).status_code
        == 201
    )
    excluded = (
        (buying.order(supplier), "undated"),
        (buying.order(supplier, expected_delivery_date=expected), "overdue"),
        (
            buying.order(supplier, expected_delivery_date=(today + timedelta(days=14)).isoformat()),
            "beyond_horizon",
        ),
    )
    for order, reason in excluded:
        buying.line(order, listing, "3")
        assert tenant.request("POST", f"{order}/submit").status_code == 200
        if reason == "overdue":
            with Session(tenant.engine) as db:
                db.execute(
                    update(PurchaseOrder)
                    .where(PurchaseOrder.id == UUID(order.rsplit("/", 1)[-1]))
                    .values(expected_delivery_date=today - timedelta(days=1))
                )
                db.commit()
    result = body(get(tenant, listing))
    assert result["incoming"]["scheduled"] == []
    assert {row["reason"]: row["quantity"] for row in result["incoming"]["excluded"]} == {
        "undated": "3.000",
        "overdue": "3.000",
        "beyond_horizon": "3.000",
    }
    partial = buying.order(supplier, expected_delivery_date=expected)
    partial_line = buying.line(partial, listing, "4")
    assert tenant.request("POST", f"{partial}/submit").status_code == 200
    assert (
        receiving.receive(
            partial, "partial", {"items": [group(partial_line, batch("2"))]}
        ).status_code
        == 201
    )
    with Session(tenant.engine) as db:
        db.execute(
            update(PurchaseOrderItem)
            .where(PurchaseOrderItem.id == UUID(partial_line))
            .values(ordered_quantity=Decimal(1))
        )
        db.commit()
    failure = get(tenant, listing)
    assert failure.status_code == 500
    assert failure.json() == {
        "detail": {"code": "internal_error", "message": "Internal server error"}
    }


def test_unavailable_forecast_inventory_and_supplier_cap(
    receiving: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = receiving.purchasing.tenant
    listing, _ = seed(receiving, opening(quantity="2"))
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(precision_error=True))
    assert body(get(tenant, listing))["reasons"] == ["unsupported_quantity_precision"]
    monkeypatch.setattr(waste_projection, "MAX_POSITIVE_BATCHES", 0)
    assert body(get(tenant, listing))["reasons"] == ["inventory_scope_too_large"]
    monkeypatch.setattr(waste_projection, "MAX_POSITIVE_BATCHES", 1)
    monkeypatch.setattr(policy, "MAX_INCOMING_LINES", 0)
    order, _, _ = receiving.ordered()
    other_listing = tenant.request("GET", order).json()["items"]["items"][0]["store_product_id"]
    assert body(get(tenant, other_listing))["reasons"] == ["incoming_scope_too_large"]
    monkeypatch.setattr(policy, "MAX_INCOMING_LINES", 1)
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal("2")))
    monkeypatch.setattr(policy, "MAX_SUPPLIERS", 0)
    assert body(get(tenant, other_listing))["reasons"] == ["supplier_scope_too_large"]
    assert body(get(tenant, listing))["decision"] == "no_feasible_supplier"


def test_snapshot_spans_receipts_sales_terms_and_pool_cleanup(
    selling: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = selling.purchasing.tenant
    today = datetime.now(LOCAL).date()
    buying = selling.purchasing
    product, listing = buying.product("SNAPSHOT-REPL")
    assert (
        tenant.request(
            "PATCH", f"{tenant.path}/products/{product}", body={"default_shelf_life_days": 20}
        ).status_code
        == 200
    )
    seed(selling, opening(quantity="8"), listing=listing)
    supplier = buying.supplier()
    term = buying.terms(supplier, product, lead_time_days=0)
    order = buying.order(supplier, expected_delivery_date=today.isoformat())
    line = buying.line(order, listing, "4")
    assert tenant.request("POST", f"{order}/submit").status_code == 200
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(6)))
    entered, resume = Event(), Event()
    original = auth.authenticated

    def pause(db: Session, *args: Any, **kwargs: Any) -> Any:
        if kwargs.get("reference_at") is not None and not resume.is_set():
            assert db.scalar(text("SHOW transaction_read_only")) == "on"
            assert db.scalar(text("SHOW transaction_isolation")) == "repeatable read"
            entered.set()
            assert resume.wait(10)
        return original(db, *args, **kwargs)

    monkeypatch.setattr(auth, "authenticated", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(get, tenant, listing)
        try:
            assert entered.wait(10)
            received = selling.receive(order, "now", {"items": [group(line, batch("2"))]})
            assert received.status_code == 201, received.text
            assert sell(selling, "now", item(listing, "1")).status_code == 201
            assert (
                tenant.request(
                    "PATCH",
                    f"{buying.suppliers}/{supplier}/products/{term}",
                    body={"unit_cost": "3"},
                ).status_code
                == 200
            )
        finally:
            resume.set()
        first = body(pending.result(timeout=10))
    second = body(get(tenant, listing))
    assert first["inventory"]["sellable_quantity"] == "8.000"
    assert second["inventory"]["sellable_quantity"] == "9.000"
    assert first["today"]["recorded_sales"] == "0.000"
    assert second["today"]["recorded_sales"] == "1.000"
    assert first["incoming"]["scheduled"][0]["quantity"] == "4.000"
    assert second["incoming"]["scheduled"][0]["quantity"] == "2.000"
    assert first["recommendation"]["terms"]["unit_cost"] == "2.3501"
    assert second["recommendation"]["terms"]["unit_cost"] == "3.0000"

    def forbidden_write(db: Session, *args: Any) -> None:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(name="never written"))

    monkeypatch.setattr(replenishment, "recommend", forbidden_write)
    response = get(tenant, listing)
    assert response.status_code == 500 and response.headers["cache-control"] == "no-store"
    with tenant.engine.connect() as connection:
        assert connection.scalar(text("SHOW transaction_read_only")) == "off"
        assert connection.scalar(text("SHOW transaction_isolation")) == "read committed"


def test_current_day_boundary_for_store_local_dst(
    selling: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = selling.purchasing.tenant
    listing, _ = seed(selling, opening(quantity="8"))
    when = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
    zone = ZoneInfo("America/New_York")
    midnight = datetime.combine(when.astimezone(zone).date(), time.min, zone)
    for index, instant in enumerate(
        (midnight - timedelta(microseconds=1), midnight, when, when + timedelta(microseconds=1))
    ):
        sale = sell(selling, f"sale-{index}", item(listing))
        assert sale.status_code == 201
        with Session(tenant.engine) as db:
            backdate(db, sale.json()["id"], instant)
            db.commit()
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(1)))
    with Session(tenant.engine) as db:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(timezone=zone.key))
        assert repo.outstanding(db, tenant.org_id, tenant.store_id, UUID(listing)) == []
        result = replenishment.recommend(
            db, tenant.users["admin"], tenant.org_id, tenant.store_id, UUID(listing), when
        )
        assert result.today.recorded_sales == 2 and result.today.remaining_forecast == 0
        assert result.inventory.sellable_quantity == 4
