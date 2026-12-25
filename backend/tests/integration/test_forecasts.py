from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from threading import Event
from typing import Any, cast
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import Response
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session
from wastewise_ml.forecasting import ForecastResult, ForecastService, SalesHistory
from wastewise_ml.forecasting.seasonal_naive import SeasonalNaiveForecaster

from app.models import Category, Product, Sale, SaleItem, Store, StoreMembership, StoreProduct
from app.repositories.analytics import EventScope
from app.repositories.forecasts import daily_sales_query
from app.services import auth, forecasts
from tests.integration.test_analytics import sale_header
from tests.integration.test_catalogue import Tenant
from tests.integration.test_catalogue import tenant as tenant
from tests.integration.test_inventory import Receiving, batch, group
from tests.integration.test_inventory import receiving as receiving
from tests.integration.test_inventory_operations import adjustment, opening, post
from tests.integration.test_procurement import purchasing as purchasing
from tests.integration.test_sales import item, seed, sell
from tests.integration.test_sales import selling as selling
from tests.integration.test_waste import discard
from tests.integration.test_waste import disposing as disposing

pytestmark = pytest.mark.integration


def path(tenant: Tenant, listing: str) -> str:
    return f"{tenant.store_path}/products/{listing}/forecast"


def get(tenant: Tenant, listing: str, role: str = "admin", query: str = "") -> Response:
    return tenant.request("GET", path(tenant, listing) + query, role=role)


def body(response: Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return cast(dict[str, Any], response.json())


def age_listing(db: Session, tenant: Tenant, listing: str, earlier: datetime) -> UUID:
    row = db.get(StoreProduct, UUID(listing))
    assert row is not None
    db.execute(update(Store).where(Store.id == tenant.store_id).values(created_at=earlier))
    db.execute(update(Product).where(Product.id == row.product_id).values(created_at=earlier))
    row.created_at = row.updated_at = earlier
    return row.product_id


def backdate(db: Session, sale_id: str, when: datetime) -> None:
    sale = db.get(Sale, UUID(sale_id))
    assert sale is not None
    sale.sold_at = when


def test_operational_totals_dates_lifecycle_and_query_plan(disposing: Receiving) -> None:
    stock = disposing
    tenant = stock.purchasing.tenant
    zone = ZoneInfo("Asia/Colombo")
    today = datetime.now(zone).date()
    start = today - timedelta(days=7)
    earliest = datetime.combine(start - timedelta(days=1), time.max, zone)
    _, listing = stock.purchasing.product("FORECAST-KG", "kg")
    with Session(tenant.engine) as db:
        product_id = age_listing(db, tenant, listing, earliest)
        db.commit()
    _, batches = seed(
        stock,
        opening("first", quantity="0.500", expiry_date="2089-12-31"),
        opening("second", quantity="35"),
        listing=listing,
    )
    unrelated, _ = seed(stock, opening("other", quantity="15"), unit="kg")
    timestamped_sales: list[tuple[str, datetime]] = []
    for offset in range(7):
        line_items = [item(listing, f"{offset + 1}.125")]
        if offset == 0:
            line_items.append(item(unrelated, "10.000"))
        sold = sell(stock, f"sale-{offset}", *line_items)
        assert sold.status_code == 201, sold.text
        if offset == 0:
            target = next(row for row in sold.json()["items"] if row["store_product_id"] == listing)
            assert len(target["allocations"]) == 2
        timestamped_sales.append(
            (sold.json()["id"], datetime.combine(start + timedelta(days=offset), time.min, zone))
        )
    for key, quantity, when in (
        ("extra", "0.250", datetime.combine(start, time.max, zone)),
        ("before", "1.000", earliest),
        ("today", "1.000", datetime.combine(today, time.min, zone)),
        ("future", "1.000", datetime.combine(today + timedelta(days=1), time.min, zone)),
    ):
        sold = sell(stock, key, item(listing, quantity))
        assert sold.status_code == 201, sold.text
        timestamped_sales.append((sold.json()["id"], when))
    with Session(tenant.engine) as db:
        for sale_id, when in timestamped_sales:
            backdate(db, sale_id, when)
        db.commit()

    result = body(get(tenant, listing, "analyst"))
    assert result["status"] == "available"
    assert result["product_id"] == str(product_id)
    assert result["store_product_id"] == listing
    assert result["store_id"] == str(tenant.store_id)
    assert result["quantity_unit"] == "kg"
    assert result["forecast_target"] == "recorded_sales"
    assert result["model_name"] == "seasonal_naive_7"
    assert result["forecast_origin"] == (today - timedelta(days=1)).isoformat()
    assert result["horizon"] == 14
    quantities = ["1.375", *(f"{day}.125" for day in range(2, 8))]
    assert result["predictions"] == [
        {
            "forecast_date": (today + timedelta(days=offset)).isoformat(),
            "predicted_quantity": quantity,
        }
        for offset, quantity in enumerate(quantities * 2)
    ]
    assert result["history"] == {
        "timezone": "Asia/Colombo",
        "start_date": start.isoformat(),
        "end_date_exclusive": today.isoformat(),
        "coverage_basis": "recorded_transactions",
        "completeness": "unverified",
        "days_with_observations": 7,
        "missing_dates": [],
    }

    increased = post(
        stock, f"batches/{batches['second']}/adjustments", "add", adjustment("5", "3.375")
    )
    assert increased.status_code == 201, increased.text
    wasted = discard(stock, "discard", batches["second"])
    assert wasted.status_code == 201, wasted.text
    with Session(tenant.engine) as db:
        assert (
            db.scalar(select(StoreProduct.updated_at).where(StoreProduct.id == UUID(listing)))
            == earliest
        )

        # Exercise an aged listing at realistic history depth in a rolled-back fixture.
        headers = [
            sale_header(tenant, earliest - timedelta(hours=offset + 1)) for offset in range(2400)
        ]
        db.add_all(headers)
        db.flush()
        db.add_all(
            SaleItem(
                organization_id=tenant.org_id,
                store_id=tenant.store_id,
                sale_id=header.id,
                store_product_id=UUID(listing),
                quantity=Decimal(1),
                unit_list_price=Decimal(1),
                unit_selling_price=Decimal(1),
            )
            for header in headers
        )
        db.flush()
        events = EventScope(
            tenant.org_id, tenant.store_id, False, str(zone), start, today, datetime.now(UTC)
        )
        statement = daily_sales_query(events, UUID(listing))
        sql = str(statement.compile(tenant.engine, compile_kwargs={"literal_binds": True}))
        plan = db.execute(text("EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) " + sql)).scalars().all()
        print("\n".join(plan))
        assert "sale_allocations" not in "\n".join(plan)
        assert [str(row[1]) for row in db.execute(statement)] == quantities

    assert body(get(tenant, listing, query="?horizon=1"))["status"] == "available"
    edited = tenant.request(
        "PATCH", f"{tenant.store_path}/products/{listing}", body={"selling_price": "13.00"}
    )
    assert edited.status_code == 200, edited.text
    assert body(get(tenant, listing))["unavailable_reason"] == "insufficient_history"


def test_receive_does_not_update_listing(receiving: Receiving) -> None:
    order, lines, _ = receiving.ordered()
    tenant = receiving.purchasing.tenant
    listing = tenant.request("GET", order).json()["items"]["items"][0]["store_product_id"]
    earlier = datetime.now(UTC) - timedelta(days=10)
    with Session(tenant.engine) as db:
        age_listing(db, tenant, listing, earlier)
        db.commit()
    accepted = receiving.receive(order, "arrival", {"items": [group(lines[0], batch("4"))]})
    assert accepted.status_code == 201, accepted.text
    with Session(tenant.engine) as db:
        assert (
            db.scalar(select(StoreProduct.updated_at).where(StoreProduct.id == UUID(listing)))
            == earlier
        )


def test_unavailable_history_and_exact_dst_membership(selling: Receiving) -> None:
    tenant = selling.purchasing.tenant
    listing, _ = seed(selling, opening(quantity="15"))
    zone = "America/Los_Angeles"
    start, end = date(2026, 10, 28), date(2026, 11, 4)
    reference_at = datetime(2026, 11, 4, 12, tzinfo=UTC)
    with Session(tenant.engine) as db:
        earlier = datetime(2026, 10, 1, tzinfo=UTC)
        age_listing(db, tenant, listing, earlier)
        db.execute(update(Store).where(Store.id == tenant.store_id).values(timezone=zone))
        db.commit()
    with Session(tenant.engine) as db:
        empty = forecasts.forecast(
            db, tenant.users["admin"], tenant.org_id, tenant.store_id, UUID(listing), reference_at
        )
        assert empty.unavailable_reason == "insufficient_history"
    instants = (
        "2026-10-28T06:59:59+00:00",  # Before the first local midnight.
        "2026-10-28T07:00:00+00:00",
        "2026-11-01T08:30:00+00:00",  # Repeated local hour.
        "2026-11-01T09:30:00+00:00",
        "2026-11-04T07:59:59+00:00",
        "2026-11-04T08:00:00+00:00",  # Incomplete current day.
    )
    for index, instant in enumerate(instants):
        sale = sell(selling, str(index), item(listing))
        assert sale.status_code == 201, sale.text
        with Session(tenant.engine) as db:
            backdate(db, sale.json()["id"], datetime.fromisoformat(instant))
            db.commit()
    with Session(tenant.engine) as db:
        events = EventScope(tenant.org_id, tenant.store_id, False, zone, start, end, reference_at)
        rows = db.execute(daily_sales_query(events, UUID(listing))).tuples().all()
        assert list(rows) == [
            (date(2026, 10, 28), Decimal(1)),
            (date(2026, 11, 1), Decimal(2)),
            (date(2026, 11, 3), Decimal(1)),
        ]
        result = forecasts.forecast(
            db, tenant.users["manager"], tenant.org_id, tenant.store_id, UUID(listing), reference_at
        )
        assert result.unavailable_reason == "incomplete_history"
        assert result.forecast_origin is None and not result.predictions
        assert date(2026, 11, 2) in result.history.missing_dates


def test_forecast_permissions_validation_and_inactive_resources(tenant: Tenant) -> None:
    product = tenant.product()
    listing = tenant.listing(product)
    assert tenant.client.get(path(tenant, listing)).status_code == 401
    assert get(tenant, listing, "staff").status_code == 403
    for role in ("other_admin", "member", "org_analyst"):
        assert get(tenant, listing, role).status_code == 404
    for value in ("0", "15", "1.0", "no", "1&horizon=2", "1&other=x"):
        assert get(tenant, listing, query=f"?horizon={value}").json() == {
            "detail": {
                "code": "invalid_request",
                "message": (
                    "Repeated query parameters are unsupported"
                    if "&horizon=" in value
                    else "Invalid request"
                ),
            }
        }
    other_store_path = path(tenant, listing).replace(
        str(tenant.store_id), str(tenant.other_store_id)
    )
    assert tenant.request("GET", other_store_path, role="analyst").status_code == 404
    assert tenant.request("GET", other_store_path).status_code == 404
    assert get(tenant, str(uuid4())).status_code == 404
    assert get(tenant, "invalid-uuid").status_code == 422
    for model, identity in (
        (StoreProduct, UUID(listing)),
        (Product, UUID(product)),
        (Store, tenant.store_id),
        (Category, tenant.category_id),
    ):
        with Session(tenant.engine) as db:
            db.execute(update(model).where(model.id == identity).values(is_active=False))
            db.commit()
        assert get(tenant, listing).status_code == 404
        with Session(tenant.engine) as db:
            db.execute(update(model).where(model.id == identity).values(is_active=True))
            db.commit()


def test_snapshot_read_only_and_pool_cleanup(
    selling: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = selling.purchasing.tenant
    listing, _ = seed(selling, opening(quantity="5"))
    zone = ZoneInfo("Asia/Colombo")
    today = datetime.now(zone).date()
    earlier = datetime.combine(today - timedelta(days=10), time.min, zone)
    with Session(tenant.engine) as db:
        age_listing(db, tenant, listing, earlier)
        db.commit()
    entered, resume = Event(), Event()
    original_auth = auth.authenticated

    def pause(db: Session, *args: Any, **kwargs: Any) -> Any:
        if kwargs.get("reference_at") is not None and not resume.is_set():
            assert db.scalar(text("SHOW transaction_isolation")) == "repeatable read"
            assert db.scalar(text("SHOW transaction_read_only")) == "on"
            entered.set()
            assert resume.wait(10)
        return original_auth(db, *args, **kwargs)

    monkeypatch.setattr(auth, "authenticated", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(get, tenant, listing, "analyst")
        try:
            assert entered.wait(10)
            sold = sell(selling, "after-snapshot", item(listing))
            assert sold.status_code == 201, sold.text
            with Session(tenant.engine) as db:
                backdate(
                    db,
                    sold.json()["id"],
                    datetime.combine(today - timedelta(days=1), time.min, zone),
                )
                db.execute(
                    update(StoreMembership)
                    .where(StoreMembership.user_id == tenant.users["analyst"])
                    .values(role="inventory_staff")
                )
                db.execute(
                    update(StoreProduct)
                    .where(StoreProduct.id == UUID(listing))
                    .values(is_active=False)
                )
                db.commit()
        finally:
            resume.set()
        in_flight = body(pending.result(timeout=10))
    assert in_flight["unavailable_reason"] == "insufficient_history"
    assert in_flight["history"]["days_with_observations"] == 0
    assert get(tenant, listing, "analyst").status_code == 403
    assert get(tenant, listing).status_code == 404
    with Session(tenant.engine) as db:
        db.execute(
            update(StoreProduct)
            .where(StoreProduct.id == UUID(listing))
            .values(is_active=True, updated_at=earlier)
        )
        db.commit()
    fresh = body(get(tenant, listing))
    assert fresh["unavailable_reason"] == "incomplete_history"
    assert fresh["history"]["days_with_observations"] == 1

    def write(db: Session, *_args: object) -> None:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(name="Never written"))

    monkeypatch.setattr(forecasts, "forecast", write)
    failed = get(tenant, listing)
    assert failed.status_code == 500
    assert failed.json() == {
        "detail": {"code": "internal_error", "message": "Internal server error"}
    }
    assert failed.headers["cache-control"] == "no-store"
    with tenant.engine.connect() as first, tenant.engine.connect() as second:
        for connection in (first, second):
            assert connection.scalar(text("SHOW transaction_read_only")) == "off"
            assert connection.scalar(text("SHOW transaction_isolation")) == "read committed"
            assert (
                connection.scalar(select(Store.name).where(Store.id == tenant.store_id))
                == "City Centre"
            )


class InvalidModel(SeasonalNaiveForecaster):
    def predict(self, history: SalesHistory, horizon: int) -> ForecastResult:
        result = super().predict(history, horizon)
        object.__setattr__(result.predictions[0], "predicted_quantity", float("nan"))
        return result


def test_invalid_model_output_is_sanitized(
    selling: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = selling.purchasing.tenant
    listing, _ = seed(selling, opening(quantity="8"))
    zone = ZoneInfo("Asia/Colombo")
    start = datetime.combine(datetime.now(zone).date() - timedelta(days=7), time.min, zone)
    with Session(tenant.engine) as db:
        age_listing(db, tenant, listing, start - timedelta(days=1))
        db.commit()
    for offset in range(7):
        sold = sell(selling, f"history-{offset}", item(listing))
        assert sold.status_code == 201, sold.text
        with Session(tenant.engine) as db:
            backdate(db, sold.json()["id"], start + timedelta(days=offset))
            db.commit()
    monkeypatch.setattr(forecasts, "ForecastService", lambda: ForecastService(InvalidModel()))
    response = get(tenant, listing, query="?horizon=1")
    assert response.status_code == 500
    assert response.json() == {
        "detail": {"code": "internal_error", "message": "Internal server error"}
    }
