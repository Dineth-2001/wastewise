from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from threading import Event
from time import perf_counter
from tracemalloc import get_traced_memory
from tracemalloc import start as trace_start
from tracemalloc import stop as trace_stop
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import Response
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    Category,
    InventoryBatch,
    InventoryMovement,
    InventoryReceipt,
    Organization,
    Product,
    SaleItem,
    Store,
    StoreProduct,
    WasteRecord,
)
from app.repositories import waste_projection as repo
from app.repositories.analytics import EventScope, local_date
from app.schemas.forecasts import (
    AvailableForecast,
    HistoryCoverage,
    Prediction,
    UnavailableForecast,
)
from app.services import auth, forecasts, waste_projection
from app.services.authorization import STORE
from app.services.expiry_simulation import Batch, Demand, simulate
from tests.integration.test_analytics import sale_header
from tests.integration.test_analytics_plans import explain
from tests.integration.test_catalogue import Tenant
from tests.integration.test_catalogue import tenant as tenant
from tests.integration.test_forecasts import age_listing, backdate, body
from tests.integration.test_inventory import Receiving
from tests.integration.test_inventory import receiving as receiving
from tests.integration.test_inventory_operations import HOLD, opening, post
from tests.integration.test_procurement import purchasing as purchasing
from tests.integration.test_sales import item, seed, sell
from tests.integration.test_sales import selling as selling

pytestmark = pytest.mark.integration


def path(tenant: Tenant, listing: str) -> str:
    return f"{tenant.store_path}/products/{listing}/waste-projection"


def get(tenant: Tenant, listing: str, role: str = "admin", query: str = "") -> Response:
    return tenant.request("GET", path(tenant, listing) + query, role=role)


def test_real_forecast_current_day_and_costs(selling: Receiving) -> None:
    tenant = selling.purchasing.tenant
    zone = ZoneInfo("Asia/Colombo")
    today = datetime.now(zone).date()
    start = today - timedelta(days=7)
    listing, _ = seed(selling, opening("history", quantity="16"), unit="kg")
    with Session(tenant.engine) as db:
        age_listing(
            db, tenant, listing, datetime.combine(start - timedelta(days=1), time.min, zone)
        )
        db.commit()
    for offset in range(7):
        sold = sell(selling, f"history-{offset}", item(listing, "4" if offset == 0 else "2"))
        assert sold.status_code == 201, sold.text
        with Session(tenant.engine) as db:
            backdate(
                db,
                sold.json()["id"],
                datetime.combine(start + timedelta(days=offset), time.min, zone),
            )
            db.commit()
    _, first = seed(
        selling, opening("first", quantity="2", expiry_date=today.isoformat()), listing=listing
    )
    _, tomorrow = seed(
        selling,
        opening(
            "tomorrow",
            quantity="5",
            expiry_date=(today + timedelta(days=1)).isoformat(),
            unit_cost="2.0000",
            cost_origin="documented",
        ),
        listing=listing,
    )
    sold = sell(selling, "today", item(listing, "3"))
    assert sold.status_code == 201 and len(sold.json()["items"][0]["allocations"]) == 2
    _, later_today = seed(
        selling,
        opening("today-rest", quantity="3", expiry_date=today.isoformat(), unit_cost="0"),
        listing=listing,
    )
    _, blocked = seed(
        selling,
        opening("expired", quantity="2", expiry_date=(today - timedelta(days=1)).isoformat()),
        opening("held", quantity="1"),
        listing=listing,
    )
    for key in ("expired", "held"):
        assert (
            post(selling, f"batches/{blocked[key]}/quarantine", f"hold-{key}", HOLD).status_code
            == 200
        )
    with Session(tenant.engine) as db:
        row = db.get(InventoryBatch, UUID(tomorrow["tomorrow"]))
        assert row is not None
        db.execute(
            update(InventoryReceipt)
            .where(InventoryReceipt.id == row.receipt_id)
            .values(currency_code="USD")
        )
        db.commit()

    def counts() -> list[int | None]:
        with Session(tenant.engine) as db:
            return [
                db.scalar(
                    select(func.count())
                    .select_from(InventoryMovement)
                    .where(InventoryMovement.organization_id == tenant.org_id)
                ),
                db.scalar(
                    select(func.count())
                    .select_from(WasteRecord)
                    .where(WasteRecord.organization_id == tenant.org_id)
                ),
            ]

    before = counts()
    result = body(get(tenant, listing, "analyst", "?horizon=2"))
    assert result["status"] == "available"
    assert result["forecast"]["model_name"] == "seasonal_naive_7"
    assert result["current_day"] == {
        "whole_day_forecast": "4.000",
        "recorded_sales": "3.000",
        "has_recorded_sales": True,
        "sales_capture": "unverified",
        "remaining_forecast": "1.000",
    }
    assert result["inventory"]["physical_quantity"] == "10.000"
    assert result["inventory"]["sellable_quantity"] == "7.000"
    assert result["inventory"]["already_expired_quantity"] == "2.000"
    assert result["inventory"]["quarantined_quantity"] == "1.000"
    assert [item["projected_expiry_waste_quantity"] for item in result["daily"]] == [
        "2.000",
        "2.000",
    ]
    assert [item["remaining_sellable_quantity"] for item in result["daily"]] == ["4.000", "0.000"]
    assert result["projection"]["projected_waste_share_percent"] == "57.14"
    assert result["projection"]["effective_forecast_quantity"] == "3.000"
    assert result["projection"]["projected_sold_quantity"] == "3.000"
    assert result["projection"]["projected_expiry_cost_by_currency"] == [
        {
            "currency": "LKR",
            "amount": "0.0000",
            "by_origin": {"estimated": "0.0000"},
            "has_estimated_acquisition_cost": True,
        },
        {
            "currency": "USD",
            "amount": "4.0000",
            "by_origin": {"documented": "4.0000"},
            "has_estimated_acquisition_cost": False,
        },
    ]
    by_id = {row["batch_id"]: row for row in result["batches"]["items"]}
    assert first["first"] not in by_id
    assert by_id[blocked["expired"]]["status"] == "quarantined"
    assert by_id[blocked["expired"]]["classification"] == "already_expired"
    assert by_id[blocked["expired"]]["projection"] is None
    assert by_id[later_today["today-rest"]]["projection"]["projected_sold_quantity"] == "1.000"
    page = body(get(tenant, listing, query="?horizon=2&batch_limit=1&batch_offset=1"))
    assert page["batches"]["items"] == result["batches"]["items"][1:2]
    assert page["daily"] == result["daily"] and page["projection"] == result["projection"]
    high = body(get(tenant, listing, query="?horizon=2&batch_offset=10000"))
    assert high["batches"]["items"] == [] and high["projection"] == result["projection"]
    assert counts() == before
    with Session(tenant.engine) as db:
        assert db.scalar(
            select(InventoryBatch.current_quantity).where(
                InventoryBatch.id == UUID(later_today["today-rest"])
            )
        ) == Decimal(3)


def test_permissions_visibility_and_query_validation(
    tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    product = tenant.product()
    listing = tenant.listing(product)
    assert tenant.client.get(path(tenant, listing)).status_code == 401
    for role in ("member", "org_analyst", "other_admin"):
        assert get(tenant, listing, role).status_code == 404
    assert get(tenant, listing, "staff").status_code == 403
    analyst = STORE["analyst"]
    for grant in ("store.forecasts.read", "store.inventory.read", "store.sales.read"):
        monkeypatch.setitem(STORE, "analyst", analyst - {grant})
        assert get(tenant, listing, "analyst").status_code == 403
    monkeypatch.setitem(STORE, "analyst", analyst - {"store.waste.read"})
    assert body(get(tenant, listing, "analyst"))["unavailable_reason"] == "insufficient_history"
    other = path(tenant, listing).replace(str(tenant.store_id), str(tenant.other_store_id))
    assert tenant.request("GET", other).status_code == 404
    for params in (
        "horizon=15",
        "horizon=1.0",
        "batch_limit=201",
        "batch_offset=10001",
        "batch_offset=1&batch_offset=2",
        "unknown=1",
        "batch_limit=0",
    ):
        assert get(tenant, listing, query=f"?{params}").status_code == 422
    for model, identifier in (
        (StoreProduct, UUID(listing)),
        (Product, UUID(product)),
        (Category, tenant.category_id),
        (Store, tenant.store_id),
        (Organization, tenant.org_id),
    ):
        with Session(tenant.engine) as db:
            db.execute(update(model).where(model.id == identifier).values(is_active=False))
            db.commit()
        assert get(tenant, listing).status_code == 404
        with Session(tenant.engine) as db:
            db.execute(update(model).where(model.id == identifier).values(is_active=True))
            db.commit()


def mock_forecast(*, quantity: Decimal = Decimal("1.2345"), precision_error: bool = False) -> Any:
    def infer(
        db: Session,
        user_id: UUID,
        org_id: UUID,
        store_id: UUID,
        listing_id: UUID,
        reference_at: datetime,
        horizon: int,
    ) -> AvailableForecast | UnavailableForecast:
        del user_id, org_id
        row, store = db.get(StoreProduct, listing_id), db.get(Store, store_id)
        assert row is not None and store is not None
        product = db.get(Product, row.product_id)
        assert product is not None
        today = local_date(db, reference_at, store.timezone)
        metadata: dict[str, Any] = dict(
            store_id=store_id,
            store_product_id=listing_id,
            product_id=row.product_id,
            model_name="test_fixture",
            reference_at=reference_at,
            horizon=horizon,
            quantity_unit=product.unit_of_measure,
            history=HistoryCoverage(
                timezone=store.timezone,
                start_date=today - timedelta(days=7),
                end_date_exclusive=today,
                days_with_observations=7,
                missing_dates=[],
            ),
        )
        if precision_error:
            return UnavailableForecast(
                **metadata, unavailable_reason="unsupported_quantity_precision"
            )
        predictions = [
            Prediction.model_construct(
                forecast_date=today + timedelta(days=offset), predicted_quantity=quantity
            )
            for offset in range(horizon)
        ]
        return AvailableForecast(
            **metadata, forecast_origin=today - timedelta(days=1), predictions=predictions
        )

    return infer


def test_unavailable_and_empty_stock(tenant: Tenant, monkeypatch: pytest.MonkeyPatch) -> None:
    listing = tenant.listing(tenant.product())
    unavailable = body(get(tenant, listing))
    assert unavailable["projection"] is None and unavailable["daily"] == []
    assert unavailable["inventory"]["physical_quantity"] == "0.000"
    monkeypatch.setattr(forecasts, "forecast", mock_forecast())
    result = body(get(tenant, listing, query="?horizon=1"))
    assert result["current_day"]["has_recorded_sales"] is False
    assert result["current_day"]["recorded_sales"] == "0.000"
    assert result["projection"]["unfulfilled_forecast_quantity"] == "1.235"
    assert result["projection"]["projected_waste_share_percent"] is None
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(precision_error=True))
    assert body(get(tenant, listing))["unavailable_reason"] == "unsupported_quantity_precision"
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal("NaN")))
    failed = get(tenant, listing)
    assert failed.status_code == 500
    assert failed.json()["detail"]["code"] == "internal_error"


def test_projection_snapshot_and_pool(selling: Receiving, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant = selling.purchasing.tenant
    listing, _ = seed(selling, opening(quantity="8"))
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(1)))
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
        running = pool.submit(get, tenant, listing, "analyst", "?horizon=1")
        try:
            assert entered.wait(10)
            sold = sell(selling, "snapshot", item(listing, "2"))
            assert sold.status_code == 201, sold.text
        finally:
            resume.set()
        first = body(running.result(timeout=10))
    second = body(get(tenant, listing, query="?horizon=1"))
    assert first["inventory"]["physical_quantity"] == "8.000"
    assert first["current_day"]["recorded_sales"] == "0.000"
    assert second["inventory"]["physical_quantity"] == "6.000"
    assert second["current_day"]["recorded_sales"] == "2.000"
    assert second["daily"][0]["effective_forecast_quantity"] == "0.000"

    def forbidden_write(db: Session, *args: Any) -> None:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(name="never written"))

    monkeypatch.setattr(waste_projection, "projection", forbidden_write)
    failed = get(tenant, listing)
    assert failed.status_code == 500 and failed.headers["cache-control"] == "no-store"
    with tenant.engine.connect() as connection:
        assert connection.scalar(text("SHOW transaction_read_only")) == "off"
        assert connection.scalar(text("SHOW transaction_isolation")) == "read committed"
        assert (
            connection.scalar(select(Store.name).where(Store.id == tenant.store_id))
            == "City Centre"
        )


def duplicate_batches(db: Session, first: UUID, second: UUID, quantity: int) -> None:
    db.execute(
        text("""
        INSERT INTO inventory_batches
            (organization_id, store_id, store_product_id, receipt_id, batch_number,
             source_type, acquisition_cost_origin, initial_quantity, current_quantity,
             unit_cost, expiry_date, received_at, status)
        SELECT organization_id, store_id, store_product_id, receipt_id,
               'plan-' || n, source_type, acquisition_cost_origin,
               initial_quantity, current_quantity, unit_cost, expiry_date, received_at, status
        FROM generate_series(1, :quantity) n
        JOIN inventory_batches b ON b.id = CASE WHEN n % 2 = 0 THEN :first ELSE :second END
        """),
        {"first": first, "second": second, "quantity": quantity},
    )


def test_cap_pagination_and_high_batch_measurements(
    selling: Receiving,
    database_configuration: DatabaseTestSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = selling.purchasing.tenant
    today = datetime.now(ZoneInfo("Asia/Colombo")).date()
    listing, first = seed(selling, opening("first", quantity="1", expiry_date=today.isoformat()))
    _, second = seed(
        selling, opening("second", quantity="1", expiry_date=today.isoformat()), listing=listing
    )
    first_id, second_id = UUID(first["first"]), UUID(second["second"])
    listing_id = UUID(listing)
    with Session(tenant.engine) as db:
        verify_test_connection(db.connection(), database_configuration, Settings())
        row = db.get(InventoryBatch, second_id)
        assert row is not None
        db.execute(
            update(InventoryReceipt)
            .where(InventoryReceipt.id == row.receipt_id)
            .values(currency_code="USD")
        )
        duplicate_batches(db, first_id, second_id, 4998)
        db.commit()

    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(0)))
    started = perf_counter()
    response = get(tenant, listing, query="?horizon=14&batch_limit=200")
    duration = perf_counter() - started
    at_cap = body(response)
    assert at_cap["status"] == "available" and at_cap["batches"]["total"] == 5000
    assert len(at_cap["batches"]["items"]) == 200
    assert at_cap["inventory"]["physical_quantity"] == "5000.000"
    assert at_cap["projection"]["projected_expiry_waste_quantity"] == "5000.000"
    assert [
        row["currency"] for row in at_cap["projection"]["projected_expiry_cost_by_currency"]
    ] == [
        "LKR",
        "USD",
    ]
    assert len(at_cap["daily"]) == 14
    print(
        "projection endpoint 5000 batches / 14 days / 200 details: "
        f"{duration:.4f}s, {len(response.content)} bytes"
    )

    with Session(tenant.engine) as db:
        connection = db.connection()
        verify_test_connection(connection, database_configuration, Settings())
        now = datetime.now(UTC)
        headers = [
            sale_header(tenant, now - timedelta(minutes=offset % 120)) for offset in range(6000)
        ]
        db.add_all(headers)
        db.flush()
        db.add_all(
            SaleItem(
                organization_id=tenant.org_id,
                store_id=tenant.store_id,
                sale_id=header.id,
                store_product_id=listing_id,
                quantity=Decimal(1),
                unit_list_price=Decimal(1),
                unit_selling_price=Decimal(1),
            )
            for header in headers
        )
        db.flush()
        batches = repo.positive_batches(tenant.org_id, tenant.store_id, listing_id, today)
        events = EventScope(
            tenant.org_id,
            tenant.store_id,
            False,
            "Asia/Colombo",
            today,
            today + timedelta(days=1),
            now,
        )
        explain(connection, "projection-grouped-5000", lambda: repo.inventory_groups(db, batches))
        explain(connection, "projection-details-5000", lambda: repo.inventory_details(db, batches))
        explain(
            connection, "projection-sales-6000", lambda: repo.current_sales(db, events, listing_id)
        )
        db.rollback()

    fixtures = [Batch(uuid4(), Decimal(1), today, datetime.now(UTC)) for _ in range(5000)]
    days = [Demand(today + timedelta(days=offset), Decimal(0)) for offset in range(14)]
    trace_start()
    try:
        started = perf_counter()
        run = simulate(fixtures, days, Decimal(0))
        duration = perf_counter() - started
        _, peak = get_traced_memory()
    finally:
        trace_stop()
    assert run.projected_expiry_waste_quantity == 5000
    print(f"pure simulation 5000 batches / 14 days: {duration:.4f}s, {peak} peak traced bytes")

    with Session(tenant.engine) as db:
        duplicate_batches(db, first_id, second_id, 1)
        db.commit()

    def fail_forecast(*args: Any) -> None:
        raise AssertionError("An overflowing scope must skip forecasting")

    monkeypatch.setattr(forecasts, "forecast", fail_forecast)
    overflow = body(get(tenant, listing))
    assert overflow["unavailable_reason"] == "inventory_scope_too_large"
    assert overflow["inventory"]["physical_quantity"] == "5001.000"
    assert (
        overflow["forecast"] is None and overflow["projection"] is None and overflow["daily"] == []
    )
    assert not overflow["batches"]["details_available"] and overflow["batches"]["items"] == []


@pytest.mark.parametrize(
    "timezone,when",
    [
        ("Asia/Colombo", datetime(2026, 1, 2, 19, tzinfo=UTC)),
        ("America/New_York", datetime(2026, 11, 1, 6, 30, tzinfo=UTC)),
    ],
)
def test_current_day_reference_filters(
    selling: Receiving, timezone: str, when: datetime, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = selling.purchasing.tenant
    listing, _ = seed(selling, opening(quantity="8"))
    local = when.astimezone(ZoneInfo(timezone))
    midnight = datetime.combine(local.date(), time.min, local.tzinfo)
    for index, happened in enumerate(
        (midnight - timedelta(microseconds=1), midnight, when, when + timedelta(microseconds=1))
    ):
        sold = sell(selling, f"boundary-{index}", item(listing))
        assert sold.status_code == 201, sold.text
        with Session(tenant.engine) as db:
            backdate(db, sold.json()["id"], happened)
            db.commit()
    with Session(tenant.engine) as db:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(timezone=timezone))
        db.commit()
    from app.schemas.waste_projection import ProjectionQuery

    monkeypatch.setattr(forecasts, "forecast", mock_forecast())
    with Session(tenant.engine) as db:
        result = waste_projection.projection(
            db,
            tenant.users["admin"],
            tenant.org_id,
            tenant.store_id,
            UUID(listing),
            when,
            ProjectionQuery(horizon=1),
        )
        assert result.current_day.recorded_sales == 2
        assert result.current_day.remaining_forecast == 0
        assert result.inventory.physical_quantity == 4
