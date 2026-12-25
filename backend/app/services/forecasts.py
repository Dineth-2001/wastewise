from datetime import date, datetime, timedelta
from decimal import Decimal
from math import isfinite
from typing import cast
from uuid import UUID

from sqlalchemy.orm import Session
from wastewise_ml.forecasting import (
    DEFAULT_HORIZON,
    ForecastService,
    SalesHistory,
    SalesObservation,
    validate_forecast_horizon,
)

from app.repositories import forecasts as repo
from app.repositories import organizations
from app.repositories.analytics import EventScope, local_date
from app.schemas import forecasts as dto
from app.schemas.analytics import fixed
from app.schemas.catalogue import Unit
from app.services.authorization import ScopeHidden
from app.services.catalogue_access import scope

HISTORY_DAYS = 7
ONE_DAY = timedelta(days=1)


def inference_quantity(quantity: Decimal) -> float | None:
    if not quantity.is_finite() or quantity < 0:
        raise ValueError("Invalid daily sales quantity")
    candidate = float(quantity)
    if (
        not isfinite(candidate)
        or Decimal(fixed(Decimal.from_float(candidate), 3)) != quantity
        or Decimal(fixed(Decimal(str(candidate)), 3)) != quantity
    ):
        return None
    return candidate


def forecast(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    listing_id: UUID,
    reference_at: datetime,
    horizon: int = DEFAULT_HORIZON,
    *,
    service: ForecastService | None = None,
) -> dto.AvailableForecast | dto.UnavailableForecast:
    """Forecast within the caller's authorized read snapshot."""
    validate_forecast_horizon(horizon)
    access = scope(db, user_id, org_id, store_id)
    store = access.visible_store(organizations.store(db, org_id, store_id))
    access.require_store("store.forecasts.read")
    resolved = repo.active_listing(db, org_id, store_id, listing_id)
    if resolved is None:
        raise ScopeHidden
    listing, product = resolved

    today = local_date(db, reference_at, store.timezone)
    start = today - timedelta(days=HISTORY_DAYS)
    earliest = (
        local_date(
            db,
            max(store.created_at, product.created_at, listing.created_at, listing.updated_at),
            store.timezone,
        )
        + ONE_DAY
    )
    required_days = [start + timedelta(days=offset) for offset in range(HISTORY_DAYS)]
    observed: dict[date, Decimal] = {}
    if earliest < today:
        events = EventScope(
            org_id, store_id, False, store.timezone, max(start, earliest), today, reference_at
        )
        observed = dict(repo.daily_sales(db, events, listing_id))

    inference = service if service is not None else ForecastService()
    missing = [day for day in required_days if day not in observed]
    metadata = dto.ForecastMetadata(
        store_id=store_id,
        store_product_id=listing.id,
        product_id=product.id,
        model_name=inference.model_name,
        reference_at=reference_at,
        horizon=horizon,
        quantity_unit=cast(Unit, product.unit_of_measure),
        history=dto.HistoryCoverage(
            timezone=store.timezone,
            start_date=start,
            end_date_exclusive=today,
            days_with_observations=len(observed),
            missing_dates=missing,
        ),
    )
    if earliest > start or not observed:
        return dto.UnavailableForecast(
            **metadata.model_dump(), unavailable_reason="insufficient_history"
        )
    if missing:
        return dto.UnavailableForecast(
            **metadata.model_dump(), unavailable_reason="incomplete_history"
        )

    observations = []
    for day in required_days:
        quantity = inference_quantity(observed[day])
        if quantity is None:
            return dto.UnavailableForecast(
                **metadata.model_dump(), unavailable_reason="unsupported_quantity_precision"
            )
        observations.append(SalesObservation(day, quantity))
    history = SalesHistory(
        store_id=str(store_id),
        product_id=str(product.id),
        quantity_unit=product.unit_of_measure,
        observations=tuple(observations),
    )
    result = inference.predict(history, horizon)
    return dto.AvailableForecast(
        **metadata.model_dump(),
        forecast_origin=result.forecast_origin,
        predictions=[
            dto.Prediction(
                forecast_date=prediction.forecast_date,
                predicted_quantity=Decimal(str(prediction.predicted_quantity)),
            )
            for prediction in result.predictions
        ],
    )
