from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from threading import Event
from time import perf_counter
from tracemalloc import get_traced_memory
from tracemalloc import start as trace_start
from tracemalloc import stop as trace_stop
from typing import Any, cast
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi import Response as FastAPIResponse
from httpx import Response
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.api.v1.auth import DB, Bearer, Config
from app.core.config import Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import (
    Category,
    InventoryBatch,
    InventoryMovement,
    InventoryReceipt,
    Product,
    Sale,
    SaleItem,
    Store,
    StoreProduct,
    WasteRecord,
)
from app.repositories import waste_projection as repo
from app.repositories.analytics import EventScope
from app.services import auth, discount_policy, discount_recommendation, forecasts, waste_projection
from app.services.authorization import STORE
from app.services.expiry_simulation import PreparedSimulation, Simulation, run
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
from tests.integration.test_waste_projection import duplicate_batches, mock_forecast

pytestmark = pytest.mark.integration


def path(tenant: Tenant, listing: str) -> str:
    return f"{tenant.store_path}/products/{listing}/discount-recommendation"


def get(tenant: Tenant, listing: str, role: str = "admin", query: str = "") -> Response:
    return tenant.request("GET", path(tenant, listing) + query, role=role)


def test_real_forecast_and_read_only_behavior(selling: Receiving) -> None:
    tenant = selling.purchasing.tenant
    zone = ZoneInfo("Asia/Colombo")
    today = datetime.now(zone).date()
    start = today - timedelta(days=7)
    listing, _ = seed(selling, opening("history", quantity="14"))
    with Session(tenant.engine) as db:
        age_listing(
            db, tenant, listing, datetime.combine(start - timedelta(days=1), time.min, zone)
        )
        db.commit()
    for i in range(7):
        response = sell(selling, f"discount-history-{i}", item(listing, "2"))
        assert response.status_code == 201, response.text
        with Session(tenant.engine) as db:
            backdate(
                db,
                response.json()["id"],
                datetime.combine(start + timedelta(days=i), time.min, zone),
            )
            db.commit()
    _, batches = seed(
        selling,
        opening("today", quantity="5", expiry_date=today.isoformat(), unit_cost="1"),
        opening("expired", quantity="2", expiry_date=(today - timedelta(days=1)).isoformat()),
        opening("held", quantity="2"),
        listing=listing,
    )
    assert (
        post(selling, f"batches/{batches['held']}/quarantine", "discount-hold", HOLD).status_code
        == 200
    )
    assert sell(selling, "discount-current", item(listing, "1")).status_code == 201

    def state() -> tuple[list[int | None], Decimal | None, Decimal | None]:
        with Session(tenant.engine) as db:
            counts = [
                db.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(model.organization_id == tenant.org_id)
                )
                for model in (Sale, InventoryMovement, WasteRecord)
            ]
            return (
                counts,
                db.scalar(
                    select(StoreProduct.selling_price).where(StoreProduct.id == UUID(listing))
                ),
                db.scalar(
                    select(InventoryBatch.current_quantity).where(
                        InventoryBatch.id == UUID(batches["today"])
                    )
                ),
            )

    before = state()
    response = get(tenant, listing, "analyst")
    result = body(response)
    assert response.headers["cache-control"] == "no-store"
    assert result["decision"] == "recommended" and result["forecast"]["model"] == "seasonal_naive_7"
    assert result["current_day"]["recorded_sales"] == "1.000"
    assert result["current_day"]["remaining_forecast"] == "1.000"
    assert result["inventory"] == {
        "positive_batches": 3,
        "physical": "8.000",
        "sellable": "4.000",
        "already_expired": "2.000",
        "quarantined": "2.000",
    }
    assert result["risk"]["quantity"] == "3.000"
    assert result["risk"]["batches"][0]["batch_id"] == batches["today"]
    assert result["recommendation"]["target"]["additional_sales_today"] == "3.000"
    assert state() == before


def test_permissions_validation_and_scope(tenant: Tenant, monkeypatch: pytest.MonkeyPatch) -> None:
    product = tenant.product()
    listing = tenant.listing(product)
    assert tenant.client.get(path(tenant, listing)).status_code == 401
    for role in ("member", "org_analyst", "other_admin"):
        assert get(tenant, listing, role).status_code == 404
    assert get(tenant, listing, "staff").status_code == 403
    original = STORE["analyst"]
    for grant in discount_recommendation.GRANTS:
        monkeypatch.setitem(STORE, "analyst", original - {grant})
        assert get(tenant, listing, "analyst").status_code == 403
    monkeypatch.setitem(STORE, "analyst", original)
    assert get(tenant, listing, "analyst").status_code == 200
    assert get(tenant, listing, query="?horizon=7").status_code == 422
    assert get(tenant, listing, query="?horizon=7&horizon=7").status_code == 422
    assert get(tenant, "malformed").status_code == 422
    assert get(tenant, str(uuid4())).status_code == 404
    with Session(tenant.engine) as db:
        category_id = db.scalar(select(Product.category_id).where(Product.id == UUID(product)))
        other = Store(
            organization_id=tenant.org_id, code="DISCOUNT-OTHER", name="Other", timezone="UTC"
        )
        db.add(other)
        db.flush()
        other_path = path(tenant, listing).replace(str(tenant.store_id), str(other.id))
        db.commit()
    assert tenant.request("GET", other_path, role="admin").status_code == 404
    for model, identifier in (
        (StoreProduct, UUID(listing)),
        (Product, UUID(product)),
        (Category, category_id),
        (Store, tenant.store_id),
    ):
        with Session(tenant.engine) as db:
            db.execute(update(model).where(model.id == identifier).values(is_active=False))
            db.commit()
        assert get(tenant, listing).status_code == 404
        with Session(tenant.engine) as db:
            db.execute(update(model).where(model.id == identifier).values(is_active=True))
            db.commit()


def test_empty_stock_forecast_errors_and_replay_failure(
    selling: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = selling.purchasing.tenant
    listing = tenant.listing(tenant.product())
    unavailable = get(tenant, listing)
    assert unavailable.headers["cache-control"] == "no-store"
    assert body(unavailable)["reason"] == "insufficient_history"
    assert body(unavailable)["decision"] is None
    monkeypatch.setattr(forecasts, "forecast", mock_forecast())
    empty = body(get(tenant, listing))
    assert empty["reason"] == "no_sellable_stock"
    assert (
        empty["pricing"]["floor_status"] == "no_sellable_stock"
        and empty["pricing"]["cost_floor"] is None
    )
    today = datetime.now(ZoneInfo("Asia/Colombo")).date()
    seed(
        selling,
        opening("past", expiry_date=(today - timedelta(days=1)).isoformat()),
        listing=listing,
    )
    past = body(get(tenant, listing))
    assert past["reason"] == "no_sellable_stock" and past["inventory"]["already_expired"] != "0.000"
    seed(selling, opening("current", quantity="5", expiry_date=today.isoformat()), listing=listing)
    first: Simulation | None = None

    def replay_fails(prepared: PreparedSimulation, *, details: bool) -> Simulation:
        nonlocal first
        if first is None:
            first = run(prepared, details=details)
        return first

    monkeypatch.setattr(discount_policy, "run", replay_fails)
    failed = get(tenant, listing)
    assert failed.status_code == 500
    assert failed.json()["detail"]["code"] == "internal_error"
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(precision_error=True))
    assert body(get(tenant, listing))["reason"] == "unsupported_quantity_precision"


@pytest.mark.parametrize(
    ("reference", "expected_today"),
    [
        (datetime(2026, 3, 8, 4, 59, 59, tzinfo=UTC), "2026-03-07"),
        (datetime(2026, 3, 8, 5, tzinfo=UTC), "2026-03-08"),
        (datetime(2026, 3, 9, 4, tzinfo=UTC), "2026-03-09"),
    ],
)
def test_store_date_boundaries(
    selling: Receiving, monkeypatch: pytest.MonkeyPatch, reference: datetime, expected_today: str
) -> None:
    from app.api.v1 import forecasts as forecast_api

    tenant = selling.purchasing.tenant
    listing, _ = seed(selling, opening(quantity="4", expiry_date=expected_today))
    with Session(tenant.engine) as db:
        product_id = db.scalar(
            select(StoreProduct.product_id).where(StoreProduct.id == UUID(listing))
        )
        assert product_id is not None
        db.execute(update(Product).where(Product.id == product_id).values(is_perishable=False))
        db.execute(
            update(Store).where(Store.id == tenant.store_id).values(timezone="America/New_York")
        )
        db.commit()
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(0)))

    def reader(
        db: DB,
        cfg: Config,
        token: Bearer,
        response: FastAPIResponse,
    ) -> forecast_api.ForecastReader:
        original = forecast_api.forecast_reader(db, cfg, token, response)
        return forecast_api.ForecastReader(db, original.user_id, reference)

    app = cast(FastAPI, tenant.client.app)
    app.dependency_overrides[forecast_api.forecast_reader] = reader
    try:
        result = body(get(tenant, listing))
    finally:
        app.dependency_overrides.pop(forecast_api.forecast_reader)
    assert result["assessment"]["start_date"] == expected_today
    assert result["risk"]["first_expiry_date"] == expected_today
    assert (
        result["recommendation"]["intervention"]["end_date_exclusive"]
        == (datetime.fromisoformat(expected_today).date() + timedelta(days=1)).isoformat()
    )


def test_snapshot_price_sales_inventory_and_cleanup(
    selling: Receiving, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = selling.purchasing.tenant
    today = datetime.now(ZoneInfo("Asia/Colombo")).date()
    listing, _ = seed(selling, opening(quantity="8", expiry_date=today.isoformat()))
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(3)))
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
        request = pool.submit(get, tenant, listing, "analyst")
        try:
            assert entered.wait(10)
            assert sell(selling, "discount-concurrent", item(listing, "2")).status_code == 201
            with Session(tenant.engine) as db:
                db.execute(
                    update(StoreProduct)
                    .where(StoreProduct.id == UUID(listing))
                    .values(selling_price=19)
                )
                db.commit()
        finally:
            resume.set()
        first = body(request.result(timeout=10))
    second = body(get(tenant, listing, "analyst"))
    assert first["inventory"]["sellable"] == "8.000" and second["inventory"]["sellable"] == "6.000"
    assert (
        first["current_day"]["recorded_sales"] == "0.000"
        and second["current_day"]["recorded_sales"] == "2.000"
    )
    assert (
        first["pricing"]["list_price"] != "19.0000" and second["pricing"]["list_price"] == "19.0000"
    )
    assert first["risk"]["quantity"] == second["risk"]["quantity"] == "5.000"

    def forbidden_write(db: Session, *_args: Any) -> None:
        db.execute(update(Store).where(Store.id == tenant.store_id).values(name="never written"))

    monkeypatch.setattr(discount_recommendation, "recommend", forbidden_write)
    assert get(tenant, listing).status_code == 500
    engine = cast(FastAPI, tenant.client.app).state.session_factory.kw["bind"]
    with engine.connect() as connection:
        assert connection.scalar(text("SHOW transaction_read_only")) == "off"
        assert connection.scalar(text("SHOW transaction_isolation")) == "read committed"


def test_currency_clipping(selling: Receiving, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant = selling.purchasing.tenant
    today = datetime.now(ZoneInfo("Asia/Colombo")).date()
    listing = tenant.listing(tenant.product())
    for i, currency in enumerate(
        ["LKR", "USD", "EUR", "CAD", "AUD", "JPY", "SGD", "NZD", "AED", "NOK", "CHF"]
    ):
        _, batch = seed(
            selling,
            opening(str(i), quantity="1", unit_cost="1", expiry_date=today.isoformat()),
            listing=listing,
        )
        with Session(tenant.engine) as db:
            row = db.get(InventoryBatch, UUID(batch[str(i)]))
            assert row is not None
            db.execute(
                update(InventoryReceipt)
                .where(InventoryReceipt.id == row.receipt_id)
                .values(currency_code=currency)
            )
            db.commit()
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(0)))
    result = body(get(tenant, listing))
    assert result["reason"] == "incompatible_acquisition_currency"
    assert result["baseline"]["cogs"] is None and result["baseline"]["gross_profit"] is None
    assert result["risk"]["quantity"] == "11.000"
    assert result["risk"]["expiry_cost_group_count"] == 11
    groups = result["risk"]["expiry_cost_groups"]
    assert len(groups) == 10 and groups[0]["currency"] == "LKR"
    assert [g["currency"] for g in groups[1:]] == sorted(g["currency"] for g in groups[1:])


def test_limits_and_measurements(
    selling: Receiving,
    database_configuration: DatabaseTestSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = selling.purchasing.tenant
    today = datetime.now(ZoneInfo("Asia/Colombo")).date()
    listing, batches = seed(selling, opening("first", quantity="1", expiry_date=today.isoformat()))
    listing_id = UUID(listing)
    first = UUID(batches["first"])
    monkeypatch.setattr(forecasts, "forecast", mock_forecast(quantity=Decimal(0)))
    durations: list[float] = []
    simulations = []
    assess = discount_policy.assess

    def timed_assess(*args: Any) -> discount_policy.Assessment:
        started = perf_counter()
        result = assess(*args)
        durations.append(perf_counter() - started)
        return result

    def counted_run(*args: Any, **kwargs: Any) -> Any:
        simulations.append(1)
        return run(*args, **kwargs)

    monkeypatch.setattr(discount_policy, "assess", timed_assess)
    monkeypatch.setattr(discount_policy, "run", counted_run)
    for count, insert in ((1, 0), (500, 499), (5000, 4500)):
        if insert:
            with Session(tenant.engine) as db:
                verify_test_connection(db.connection(), database_configuration, Settings())
                duplicate_batches(db, first, first, insert)
                db.commit()
        for traced in (False, True):
            simulations.clear()
            if traced:
                trace_start()
            try:
                started = perf_counter()
                response = get(tenant, listing)
                elapsed = perf_counter() - started
                peak = get_traced_memory()[1] if traced else None
            finally:
                if traced:
                    trace_stop()
            result = body(response)
            assert result["decision"] == "recommended"
            assert (
                result["risk"]["batch_count"] == count
                and result["risk"]["quantity"] == f"{count}.000"
            )
            assert len(result["risk"]["batches"]) == min(count, 20)
            assert len(response.content) < 32 * 1024 and len(simulations) == 2
            print(
                f"discount batches={count} traced={traced} request_ms={elapsed * 1000:.1f} "
                f"policy_ms={durations[-1] * 1000:.1f} bytes={len(response.content)} "
                f"runs={len(simulations)} peak={peak}"
            )

    with Session(tenant.engine) as db:
        connection = db.connection()
        verify_test_connection(connection, database_configuration, Settings())
        now = datetime.now(UTC)
        headers = [sale_header(tenant, now - timedelta(minutes=i % 120)) for i in range(6000)]
        db.add_all(headers)
        db.flush()
        db.add_all(
            [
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
            ]
        )
        db.flush()
        stock = repo.positive_batches(tenant.org_id, tenant.store_id, listing_id, today)
        event = EventScope(
            tenant.org_id,
            tenant.store_id,
            False,
            "Asia/Colombo",
            today,
            today + timedelta(days=1),
            now,
        )
        explain(connection, "discount-grouped-5000", lambda: repo.inventory_groups(db, stock))
        explain(connection, "discount-details-5000", lambda: repo.inventory_details(db, stock))
        explain(
            connection, "discount-sales-6000", lambda: repo.current_sales(db, event, listing_id)
        )
        db.rollback()
        duplicate_batches(db, first, first, 1)
        db.commit()

    def must_skip(*_args: Any) -> None:
        raise AssertionError("Inventory cap must skip both details and forecasting")

    monkeypatch.setattr(forecasts, "forecast", must_skip)
    monkeypatch.setattr(waste_projection, "batch_details", must_skip)
    result = body(get(tenant, listing))
    assert result["reason"] == "inventory_scope_too_large"
    assert result["inventory"]["physical"] == "5001.000" and result["decision"] is None
    assert result["forecast"] is None and result["baseline"] is None and result["risk"] is None
