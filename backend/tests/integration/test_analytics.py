from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from threading import Event
from typing import Any, cast
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import Response
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.models import (
    Category,
    InventoryBatch,
    InventoryMovement,
    Product,
    Sale,
    SaleAllocation,
    SaleItem,
    Store,
    StoreMembership,
    StoreProduct,
    WasteRecord,
)
from app.services import analytics, auth
from tests.integration.test_catalogue import Tenant
from tests.integration.test_catalogue import tenant as tenant
from tests.integration.test_inventory import Receiving
from tests.integration.test_inventory import receiving as receiving
from tests.integration.test_inventory_operations import HOLD, opening, post
from tests.integration.test_procurement import purchasing as purchasing
from tests.integration.test_sales import item, seed, sell
from tests.integration.test_sales import selling as selling
from tests.integration.test_waste import discard
from tests.integration.test_waste import disposing as disposing

pytestmark = pytest.mark.integration


def report(
    tenant: Tenant,
    name: str,
    *,
    role: object = "admin",
    organization: object = False,
    **params: object,
) -> Response:
    assert isinstance(role, str)
    prefix = tenant.path if organization else tenant.store_path
    return cast(
        Response,
        tenant.client.get(
            f"{prefix}/analytics/{name}", headers=tenant.headers(role), params=params
        ),
    )


def ok(response: Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def period(day: date) -> dict[str, str]:
    return {"start_date": day.isoformat(), "end_date": (day + timedelta(days=1)).isoformat()}


def local_today() -> date:
    return datetime.now(ZoneInfo("Asia/Colombo")).date()


def test_overview_trends_ranking_and_snapshot(disposing: Receiving) -> None:
    tenant = disposing.purchasing.tenant
    today = local_today()
    listing, batches = seed(
        disposing,
        opening("first", quantity="1", expiry_date=today.isoformat(), unit_cost="0"),
        opening(
            "second",
            quantity="6",
            expiry_date=(today + timedelta(days=1)).isoformat(),
            unit_cost="2.1000",
            cost_origin="documented",
        ),
        opening("held", quantity="3", expiry_date=(today - timedelta(days=1)).isoformat()),
    )
    assert post(disposing, f"batches/{batches['held']}/quarantine", "hold", HOLD).status_code == 200
    second, _ = seed(disposing, opening("kg", quantity="4.125", unit_cost="0"), unit="kg")
    disposing.purchasing.product("NEVER-STOCKED")
    first_sale = sell(disposing, "sale1", item(listing, "3"), item(second, "0.125"))
    assert first_sale.status_code == 201, first_sale.text
    second_sale = sell(disposing, "sale2", item(listing, "1", unit_selling_price="0"))
    assert second_sale.status_code == 201, second_sale.text
    waste = discard(disposing, "waste", batches["second"], "1")
    assert waste.status_code == 201, waste.text

    result = ok(report(tenant, "overview", role="analyst", **period(today)))
    sales = result["sales"]
    assert sales["transaction_count"] == 2
    assert sales["discounted_transaction_count"] == 1
    assert sales["quantity_sold_by_unit"] == [
        {"unit": "each", "quantity": "4.000"},
        {"unit": "kg", "quantity": "0.125"},
    ]
    totals = sales["by_selling_currency"][0]
    assert totals["revenue"] == "38.5628"
    assert totals["list_price_value"] == "50.9029"
    assert totals["discount_amount"] == "12.3401"
    assert totals["discount_rate_percent"] == "24.2424"
    assert totals["average_transaction_value"] == "19.2814"
    assert totals["cogs_by_currency"][0]["amount"] == "6.3000"
    assert totals["gross_profit"] == "32.2628"
    assert totals["cost_currency_status"] == "compatible"
    assert totals["has_estimated_acquisition_cost"] is True
    assert totals["cogs_by_currency"][0]["by_provenance"] == [
        {"acquisition_cost_origin": "documented", "amount": "6.3000"},
        {"acquisition_cost_origin": "estimated", "amount": "0.0000"},
    ]
    assert result["waste"]["waste_record_count"] == 1
    assert result["waste"]["waste_acquisition_cost_by_currency"][0]["amount"] == "2.1000"
    stock = result["inventory_snapshot"]
    assert stock["reference_at"] == result["reference_at"]
    assert stock["positive_stock_batch_count"] == 3
    assert stock["expired_batch_count"] == 1
    assert stock["near_expiry_batch_count"] == 1
    assert stock["out_of_stock_listing_count"] == 1
    assert stock["low_stock_listing_count"] == 2
    values = stock["acquisition_value_by_currency"][0]
    assert values["physical_acquisition_value"] == "16.5702"
    assert values["sellable_acquisition_value"] == "4.2000"
    assert (
        values["expired_acquisition_value"] == values["quarantined_acquisition_value"] == "12.3702"
    )
    assert values["near_expiry_acquisition_value"] == "4.2000"

    ranks = ok(report(tenant, "waste-by-product", acquisition_currency_code="LKR", **period(today)))
    rank = ranks["items"][0]
    assert ranks["total"] == 1
    assert rank["waste_record_count_all_currencies"] == 1
    assert rank["waste_quantity_all_currencies"] == "1.000"
    assert rank["sold_quantity_all_currencies"] == "4.000"
    assert rank["ranked_currency_waste_cost"] == "2.1000"
    assert rank["recorded_waste_outflow_share_percent"] == "20.0000"
    page = ok(
        report(
            tenant, "waste-by-product", acquisition_currency_code="LKR", offset=1, **period(today)
        )
    )
    assert page["total"] == 1 and page["items"] == []
    reasons = ok(report(tenant, "waste-by-reason", **period(today)))["items"]
    assert [row["reason"] for row in reasons] == [
        "expired",
        "spoiled",
        "damaged",
        "quality_issue",
        "other",
    ]
    assert [row["waste_record_count"] for row in reasons] == [0, 0, 1, 0, 0]
    assert reasons[0]["waste_acquisition_cost_by_currency"] == []

    yesterday = today - timedelta(days=1)
    params = period(today) | {"start_date": yesterday}
    daily = ok(report(tenant, "daily-sales", **params))["buckets"]
    assert daily[0]["by_selling_currency"] == [] and daily[0]["transaction_count"] == 0
    assert daily[1]["transaction_count"] == 2 and daily[1]["is_partial"] is True
    weekly = ok(report(tenant, "waste-trends", granularity="week", **params))["buckets"]
    assert sum(row["waste_record_count"] for row in weekly) == 1
    assert weekly[-1]["is_partial"] is True
    historical = ok(report(tenant, "overview", **period(yesterday)))
    assert historical["sales"]["transaction_count"] == 0
    assert historical["inventory_snapshot"]["local_date"] == today.isoformat()
    assert historical["inventory_snapshot"]["positive_stock_batch_count"] == 3
    with Session(tenant.engine) as db:
        balance = db.scalar(
            select(InventoryBatch.current_quantity).where(InventoryBatch.id == batches["second"])
        )
        assert str(balance) == "2.000"


def test_permissions_query_validation_and_retired_scope(tenant: Tenant) -> None:
    assert report(tenant, "overview", role="staff").status_code == 403
    assert report(tenant, "overview", role="org_analyst").status_code == 404
    assert report(tenant, "overview", role="other_admin").status_code == 404
    assert report(tenant, "overview", organization=True, role="analyst").status_code == 403
    digest = ok(report(tenant, "overview", organization=True, role="org_analyst"))
    assert set(digest) == {"reference_at", "period", "sales", "waste"}
    assert digest["period"]["timezone"] == "UTC"
    assert (
        report(tenant, "overview", organization=True, store_id=tenant.store_id).status_code == 422
    )
    assert report(tenant, "overview", include_inactive_store="yes").status_code == 422
    assert report(tenant, "overview", start_date="2024-01-01").status_code == 422
    assert (
        report(tenant, "overview", start_date="20240101", end_date="2024-01-02").status_code == 422
    )
    assert (
        report(tenant, "overview", start_date="2024-01-02", end_date="2024-01-01").status_code
        == 422
    )
    assert (
        report(tenant, "overview", start_date="2024-01-01", end_date="2024-01-01").status_code
        == 422
    )
    assert (
        report(tenant, "overview", **period(local_today() + timedelta(days=1))).status_code == 422
    )
    assert report(tenant, "waste-by-product", acquisition_currency_code="lkr").status_code == 422
    assert (
        report(
            tenant, "waste-by-product", acquisition_currency_code="LKR", offset=10001
        ).status_code
        == 422
    )
    repeated = tenant.request(
        "GET", f"{tenant.store_path}/analytics/overview?window_days=2&window_days=3"
    )
    assert repeated.status_code == 422
    limits = {"start_date": "2024-01-01", "end_date": "2024-04-03"}
    assert report(tenant, "daily-sales", **limits).status_code == 422
    assert report(tenant, "waste-trends", **limits).status_code == 422
    assert report(tenant, "waste-trends", granularity="week", **limits).status_code == 200
    maximum = ok(
        report(
            tenant,
            "waste-trends",
            granularity="week",
            start_date="2024-01-02",
            end_date="2025-01-02",
        )
    )
    assert len(maximum["buckets"]) == 53
    assert maximum["buckets"][0]["is_partial"] and maximum["buckets"][-1]["is_partial"]
    assert (
        report(
            tenant,
            "overview",
            organization=True,
            role="org_analyst",
            include_inactive_stores="true",
        ).status_code
        == 403
    )
    with Session(tenant.engine) as db:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(is_active=False))
        db.commit()
    assert report(tenant, "overview").status_code == 404
    assert (
        report(tenant, "overview", role="analyst", include_inactive_store="true").status_code == 403
    )
    assert (
        ok(report(tenant, "overview", include_inactive_store="true"))["inventory_snapshot"] is None
    )


def test_future_events_and_organization_utc_period(disposing: Receiving) -> None:
    tenant = disposing.purchasing.tenant
    listing, _ = seed(disposing, opening())
    result = sell(disposing, "midnight", item(listing))
    assert result.status_code == 201, result.text
    instant = datetime(2024, 7, 13, 20, tzinfo=UTC)
    with Session(tenant.engine) as db:
        db.execute(
            update(Sale).where(Sale.organization_id == tenant.org_id).values(sold_at=instant)
        )
        db.commit()
    utc_day = period(instant.date())
    local_day = period(date(2024, 7, 14))
    assert ok(report(tenant, "overview", **utc_day))["sales"]["transaction_count"] == 0
    assert ok(report(tenant, "overview", **local_day))["sales"]["transaction_count"] == 1
    assert (
        ok(report(tenant, "overview", organization=True, **utc_day))["sales"]["transaction_count"]
        == 1
    )
    assert (
        ok(report(tenant, "overview", organization=True, **local_day))["sales"]["transaction_count"]
        == 0
    )
    with Session(tenant.engine) as db:
        db.execute(
            update(Sale)
            .where(Sale.organization_id == tenant.org_id)
            .values(sold_at=datetime.now(UTC) + timedelta(hours=1))
        )
        db.commit()
    params = period(local_today()) | {"start_date": local_today() - timedelta(days=1)}
    assert ok(report(tenant, "overview", **params))["sales"]["transaction_count"] == 0


def sale_header(tenant: Tenant, sold_at: datetime) -> Sale:
    sale_id = uuid4()
    return Sale(
        id=sale_id,
        organization_id=tenant.org_id,
        store_id=tenant.store_id,
        recorded_by=tenant.users["admin"],
        transaction_number=f"SAL-{sale_id.hex.upper()}",
        currency_code="LKR",
        sold_at=sold_at,
        idempotency_key=sale_id.hex,
        request_fingerprint=bytes(32),
        fingerprint_version=1,
    )


def test_cost_incompatibility_missing_items_and_allocations(disposing: Receiving) -> None:
    tenant = disposing.purchasing.tenant
    listing, _ = seed(disposing, opening(unit_cost="0"))
    response = sell(disposing, "zero", item(listing, "1", unit_selling_price="0"))
    assert response.status_code == 201, response.text
    today = local_today()
    params = period(today)

    def financial() -> dict[str, Any]:
        return cast(
            dict[str, Any],
            ok(report(tenant, "overview", **params))["sales"]["by_selling_currency"][0],
        )

    latest = financial()
    assert latest["gross_profit"] == "0.0000"
    assert latest["gross_profit_margin_percent"] is None
    assert latest["has_estimated_acquisition_cost"]
    with Session(tenant.engine) as db:
        allocation = db.scalars(
            select(SaleAllocation).where(SaleAllocation.organization_id == tenant.org_id)
        ).one()
        allocation.acquisition_currency_code = "USD"
        allocation_id = allocation.id
        db.commit()
    latest = financial()
    assert latest["cost_currency_status"] == "incompatible"
    assert latest["gross_profit"] is None
    assert latest["cogs_by_currency"][0]["amount"] == "0.0000"
    with Session(tenant.engine) as db:
        header_only = sale_header(tenant, datetime.now(UTC))
        db.add(header_only)
        db.commit()
        header_id = header_only.id
    latest = financial()
    assert latest["cost_currency_status"] == "incomplete"
    assert latest["transaction_count"] == 2
    assert latest["cogs_by_currency"][0]["acquisition_currency_code"] == "USD"
    with Session(tenant.engine) as db:
        db.execute(delete(Sale).where(Sale.id == header_id))
        db.execute(
            delete(InventoryMovement).where(InventoryMovement.sale_allocation_id == allocation_id)
        )
        locked_allocation = db.get(SaleAllocation, allocation_id)
        assert locked_allocation is not None
        locked_allocation.quantity = Decimal("0.500")
        db.commit()
    latest = financial()
    assert latest["cost_currency_status"] == "incomplete" and latest["gross_profit"] is None
    assert latest["cogs_by_currency"][0]["acquisition_currency_code"] == "USD"
    with Session(tenant.engine) as db:
        db.execute(delete(SaleAllocation).where(SaleAllocation.id == allocation_id))
        db.commit()
    latest = financial()
    assert latest["cost_currency_status"] == "incomplete" and latest["cogs_by_currency"] == []


def test_raw_ranking_all_currencies_zero_estimates_and_retirement(disposing: Receiving) -> None:
    tenant = disposing.purchasing.tenant
    ids = []
    for name, cost in (("A", "0.0001"), ("B", "0.0002"), ("C", "0.0002"), ("D", "0")):
        listing, batches = seed(
            disposing, opening(name, quantity="0.003", unit_cost=cost), unit="kg"
        )
        response = discard(disposing, name, batches[name], "0.001")
        assert response.status_code == 201, response.text
        with Session(tenant.engine) as db:
            store_product = db.get(StoreProduct, UUID(listing))
            assert store_product is not None
            ids.append(store_product.product_id)
        if name == "B":
            response = discard(disposing, "foreign", batches[name], "0.001")
            assert response.status_code == 201, response.text
            foreign_id = UUID(response.json()["id"])
    replacement = uuid4()
    with Session(tenant.engine) as db:
        db.add(Category(id=replacement, organization_id=tenant.org_id, name="New category"))
        db.flush()
        db.execute(
            update(Product)
            .where(Product.id == ids[1])
            .values(name="New name", category_id=replacement, is_active=False)
        )
        db.execute(
            update(StoreProduct).where(StoreProduct.product_id == ids[1]).values(is_active=False)
        )
        db.execute(
            update(WasteRecord)
            .where(WasteRecord.id == foreign_id)
            .values(acquisition_currency_code="USD")
        )
        db.commit()
    result = ok(
        report(tenant, "waste-by-product", acquisition_currency_code="LKR", **period(local_today()))
    )
    data = result["items"]
    expected = [*sorted(ids[1:3]), ids[0], ids[3]]
    assert [row["product_id"] for row in data] == [str(product) for product in expected]
    assert all(row["ranked_currency_waste_cost"] == "0.0000" for row in data)
    assert all(row["has_estimated_acquisition_cost"] for row in data)
    renamed = next(row for row in data if row["product_id"] == str(ids[1]))
    assert renamed["product_name"] == "New name"
    assert renamed["waste_quantity_all_currencies"] == "0.002"
    assert renamed["waste_record_count_all_currencies"] == 2
    assert renamed["recorded_waste_outflow_share_percent"] == "100.0000"
    with Session(tenant.engine) as db:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(is_active=False))
        db.commit()
    assert (
        ok(report(tenant, "overview", organization=True, **period(datetime.now(UTC).date())))[
            "waste"
        ]["waste_record_count"]
        == 0
    )
    assert (
        ok(
            report(
                tenant,
                "overview",
                organization=True,
                include_inactive_stores="true",
                **period(datetime.now(UTC).date()),
            )
        )["waste"]["waste_record_count"]
        == 5
    )
    retired = ok(report(tenant, "overview", include_inactive_store="true", **period(local_today())))
    assert retired["inventory_snapshot"] is None and retired["waste"]["waste_record_count"] == 5


@pytest.mark.parametrize(
    ("timezone", "start", "instants", "counts"),
    [
        (
            "America/New_York",
            "2024-03-10",
            [
                "2024-03-10T04:59:59+00:00",
                "2024-03-10T05:00:00+00:00",
                "2024-03-11T03:59:59+00:00",
                "2024-03-11T04:00:00+00:00",
            ],
            [2, 1],
        ),
        (
            "America/New_York",
            "2024-11-03",
            [
                "2024-11-03T04:00:00+00:00",
                "2024-11-03T05:30:00+00:00",
                "2024-11-03T06:30:00+00:00",
                "2024-11-04T04:59:59+00:00",
                "2024-11-04T05:00:00+00:00",
            ],
            [4, 1],
        ),
        (
            "Pacific/Apia",
            "2011-12-30",
            [
                "2011-12-30T09:59:59+00:00",
                "2011-12-30T10:00:00+00:00",
            ],
            [0, 1],
        ),
    ],
)
def test_calendar_membership_at_timezone_transitions(
    selling: Receiving, timezone: str, start: str, instants: list[str], counts: list[int]
) -> None:
    tenant = selling.purchasing.tenant
    with Session(tenant.engine) as db:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(timezone=timezone))
        db.add_all([sale_header(tenant, datetime.fromisoformat(instant)) for instant in instants])
        db.commit()
    end = date.fromisoformat(start) + timedelta(days=2)
    buckets = ok(report(tenant, "daily-sales", start_date=start, end_date=end))["buckets"]
    assert [row["transaction_count"] for row in buckets] == counts


def test_analytics_snapshot_and_pool_state(
    disposing: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = disposing.purchasing.tenant
    listing, batch_ids = seed(disposing, opening(quantity="5", unit_cost="1.0000"))
    batch_id = next(iter(batch_ids.values()))
    entered, resume = Event(), Event()
    original = auth.authenticated

    def pause(db: Session, *args: Any, **kwargs: Any) -> Any:
        if kwargs.get("reference_at") is not None and not resume.is_set():
            assert db.scalar(text("SHOW transaction_isolation")) == "repeatable read"
            assert db.scalar(text("SHOW transaction_read_only")) == "on"
            entered.set()
            assert resume.wait(10)
        return original(db, *args, **kwargs)

    monkeypatch.setattr(auth, "authenticated", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(report, tenant, "overview", role="analyst", **period(local_today()))
        try:
            assert entered.wait(10)
            sale = sell(disposing, "new-sale", item(listing))
            assert sale.status_code == 201, sale.text
            waste = discard(disposing, "new-waste", batch_id)
            assert waste.status_code == 201, waste.text
            with Session(tenant.engine) as db:
                db.execute(
                    update(StoreMembership)
                    .where(StoreMembership.user_id == tenant.users["analyst"])
                    .values(role="inventory_staff")
                )
                db.commit()
        finally:
            resume.set()
        response = ok(running.result(timeout=10))
    assert response["sales"]["transaction_count"] == response["waste"]["waste_record_count"] == 0
    assert (
        response["inventory_snapshot"]["acquisition_value_by_currency"][0][
            "physical_acquisition_value"
        ]
        == "5.0000"
    )
    assert report(tenant, "overview", role="analyst").status_code == 403
    fresh = ok(report(tenant, "overview", **period(local_today())))
    assert fresh["sales"]["transaction_count"] == fresh["waste"]["waste_record_count"] == 1
    assert (
        fresh["inventory_snapshot"]["acquisition_value_by_currency"][0][
            "physical_acquisition_value"
        ]
        == "3.0000"
    )
    with tenant.engine.connect() as first, tenant.engine.connect() as second:
        for connection in (first, second):
            assert connection.scalar(text("SHOW transaction_isolation")) == "read committed"
            assert connection.scalar(text("SHOW transaction_read_only")) == "off"


def test_analytics_read_only_enforced_and_sanitized(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = analytics.overview

    def write_attempt(db: Session, _report: analytics.ReportScope) -> Any:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(name="Must not persist"))

    monkeypatch.setattr(analytics, "overview", write_attempt)
    response = report(tenant, "overview")
    assert response.status_code == 500
    assert response.json() == {
        "detail": {"code": "internal_error", "message": "Internal server error"}
    }
    with Session(tenant.engine) as db:
        store = db.get(Store, tenant.store_id)
        assert store is not None and store.name == "City Centre"

    def timeout(db: Session, _report: analytics.ReportScope) -> Any:
        db.execute(text("SET LOCAL statement_timeout = '1ms'"))
        db.execute(text("SELECT pg_sleep(0.1)"))

    monkeypatch.setattr(analytics, "overview", timeout)
    response = report(tenant, "overview")
    assert response.status_code == 503
    assert response.json() == {"detail": {"code": "unavailable", "message": "Service unavailable"}}
    monkeypatch.setattr(analytics, "overview", original)
    assert report(tenant, "overview").status_code == 200


def test_exact_large_values_and_half_up_ratios(disposing: Receiving) -> None:
    tenant = disposing.purchasing.tenant
    listing, lots = seed(disposing, opening(), unit="kg")
    scope = {
        "organization_id": tenant.org_id,
        "store_id": tenant.store_id,
        "store_product_id": UUID(listing),
    }
    big_date = date(2025, 8, 1)
    tiny_date = date(2025, 8, 2)
    with Session(tenant.engine) as db:
        for day, quantities, list_price, sold_price, cost in (
            (
                big_date,
                ("99999999999.999", "99999999999.999"),
                "9999999999.9999",
                "9999999999.9999",
                "9999999999.9998",
            ),
            (tiny_date, ("0.001",), "0.0128", "0.0127", "0"),
        ):
            for quantity in quantities:
                sale = sale_header(tenant, datetime(day.year, day.month, day.day, 12, tzinfo=UTC))
                line_id = uuid4()
                db.add(sale)
                db.flush()
                db.add(
                    SaleItem(
                        **scope,
                        id=line_id,
                        sale_id=sale.id,
                        quantity=Decimal(quantity),
                        unit_list_price=Decimal(list_price),
                        unit_selling_price=Decimal(sold_price),
                    )
                )
                db.flush()
                db.add(
                    SaleAllocation(
                        **scope,
                        sale_item_id=line_id,
                        batch_id=UUID(next(iter(lots.values()))),
                        allocation_sequence=1,
                        quantity=Decimal(quantity),
                        unit_acquisition_cost=Decimal(cost),
                        acquisition_currency_code="LKR",
                        acquisition_cost_origin="estimated",
                    )
                )
        db.commit()
    big = ok(report(tenant, "daily-sales", **period(big_date)))["buckets"][0]
    assert big["quantity_sold_by_unit"] == [{"unit": "kg", "quantity": "199999999999.998"}]
    value = big["by_selling_currency"][0]
    assert value["revenue"] == "1999999999999960000000.0000"
    assert value["cogs_by_currency"][0]["amount"] == "1999999999999940000000.0000"
    assert value["gross_profit"] == "20000000.0000"
    tiny = ok(report(tenant, "daily-sales", **period(tiny_date)))["buckets"][0][
        "by_selling_currency"
    ][0]
    assert tiny["list_price_value"] == tiny["revenue"] == tiny["discount_amount"] == "0.0000"
    assert tiny["discount_rate_percent"] == "0.7813"
    assert tiny["discounted_transaction_count"] == 1


def test_org_analyst_can_aggregate_other_stores_without_store_access(selling: Receiving) -> None:
    tenant = selling.purchasing.tenant
    lst, _ = seed(selling, opening())
    response = sell(selling, "first-store", item(lst))
    assert response.status_code == 201, response.text
    ref = datetime.now(UTC)
    with Session(tenant.engine) as db:
        db.execute(update(Sale).where(Sale.organization_id == tenant.org_id).values(sold_at=ref))
        second = sale_header(tenant, ref)
        second.store_id = tenant.other_store_id
        db.add(second)
        db.commit()
    outcome = ok(
        report(tenant, "overview", role="org_analyst", organization=True, **period(ref.date()))
    )
    assert outcome["sales"]["transaction_count"] == 2
    h = tenant.headers("org_analyst")
    assert (
        tenant.client.get(
            f"{tenant.path}/stores/{tenant.other_store_id}/analytics/overview", headers=h
        ).status_code
        == 404
    )
    outcome_text = str(outcome)
    assert (
        str(tenant.store_id) not in outcome_text and str(tenant.other_store_id) not in outcome_text
    )
