from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from typing import cast
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import Subquery
from sqlalchemy.orm import Session

from app.repositories import forecasts as forecast_repo
from app.repositories import organizations
from app.repositories import waste_projection as repo
from app.repositories.analytics import EventScope, local_date
from app.schemas import waste_projection as dto
from app.schemas.analytics import Currency, Origin
from app.schemas.catalogue import Unit
from app.schemas.forecasts import UnavailableForecast
from app.services import forecasts
from app.services.authorization import ScopeHidden
from app.services.catalogue_access import scope
from app.services.expiry_simulation import (
    PROJECTION_PRECISION,
    ZERO,
    Batch,
    Demand,
    simulate,
    valid_quantity,
)


class InventoryGroup(BaseModel):
    classification: dto.Classification
    currency: Currency
    origin: Origin
    batch_count: int = Field(gt=0)
    quantity: Decimal = Field(gt=0)
    exposure: Decimal = Field(ge=0)
    physical_quantity: Decimal = Field(gt=0)


def exposure_by_currency(
    entries: list[tuple[str, Origin, Decimal]],
) -> list[dto.CurrencyExposure]:
    groups: dict[str, dict[Origin, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for currency, origin, amount in entries:
        groups[currency][origin] += amount
    return [
        dto.CurrencyExposure(
            currency=currency,
            amount=sum(origins.values(), ZERO),
            by_origin=dict(sorted(origins.items())),
            has_estimated_acquisition_cost="estimated" in origins,
        )
        for currency, origins in sorted(groups.items())
    ]


def inventory_snapshot(db: Session, batches: Subquery) -> dto.InventorySnapshot:
    quantities: dict[dto.Classification, Decimal] = defaultdict(Decimal)
    expired: list[tuple[str, Origin, Decimal]] = []
    physical = ZERO
    count = 0
    for row in repo.inventory_groups(db, batches):
        group = InventoryGroup.model_validate(row)
        if count and physical != group.physical_quantity:
            raise ValueError("Physical inventory totals do not reconcile")
        physical = group.physical_quantity
        count += group.batch_count
        quantities[group.classification] += group.quantity
        if group.classification == "already_expired":
            expired.append((group.currency, group.origin, group.exposure))
    if sum(quantities.values(), ZERO) != physical:
        raise ValueError("Inventory classifications do not reconcile")
    return dto.InventorySnapshot(
        positive_batch_count=count,
        physical_quantity=physical,
        sellable_quantity=quantities["sellable"],
        already_expired_quantity=quantities["already_expired"],
        quarantined_quantity=quantities["quarantined"],
        already_expired_cost_by_currency=exposure_by_currency(expired),
    )


def batch_details(db: Session, batches: Subquery, count: int) -> list[dto.BatchDetail]:
    rows = repo.inventory_details(db, batches)
    if len(rows) != count:
        raise ValueError("Inventory batch count does not match the snapshot")
    return [
        dto.BatchDetail.model_validate(
            dict(row)
            | {
                "acquisition_cost": {
                    "currency": row.currency,
                    "origin": row.origin,
                    "unit_cost": row.unit_cost,
                },
                "projection": None,
            }
        )
        for row in rows
    ]


def projection(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    listing_id: UUID,
    reference_at: datetime,
    query: dto.ProjectionQuery,
) -> dto.AvailableProjection | dto.UnavailableProjection:
    access = scope(db, user_id, org_id, store_id)
    store = access.visible_store(organizations.store(db, org_id, store_id))
    for permission in ("store.forecasts.read", "store.inventory.read", "store.sales.read"):
        access.require_store(permission)
    resolved = forecast_repo.active_listing(db, org_id, store_id, listing_id)
    if resolved is None:
        raise ScopeHidden
    _, product = resolved
    today = local_date(db, reference_at, store.timezone)
    tomorrow = today + timedelta(days=1)
    same_day = EventScope(org_id, store_id, False, store.timezone, today, tomorrow, reference_at)
    observed = repo.current_sales(db, same_day, listing_id)

    with localcontext() as context:
        context.prec = PROJECTION_PRECISION
        recorded_sales = observed if observed is not None else ZERO
        if not valid_quantity(recorded_sales):
            raise ValueError("Invalid recorded sales quantity")
        batches = repo.positive_batches(org_id, store_id, listing_id, today)
        snapshot = inventory_snapshot(db, batches)
        metadata = dto.ProjectionMetadata(
            store_id=store_id,
            store_product_id=listing_id,
            product_id=product.id,
            reference_at=reference_at,
            timezone=store.timezone,
            quantity_unit=cast(Unit, product.unit_of_measure),
            horizon=query.horizon,
            window=dto.Window(
                start_date=today, end_date_exclusive=today + timedelta(days=query.horizon)
            ),
            current_day=dto.CurrentDay(
                recorded_sales=recorded_sales,
                has_recorded_sales=observed is not None,
            ),
            inventory=snapshot,
        )
        page = dto.BatchPage(
            limit=query.batch_limit,
            offset=query.batch_offset,
            total=snapshot.positive_batch_count,
            items=[],
            details_available=snapshot.positive_batch_count <= repo.MAX_POSITIVE_BATCHES,
        )
        if not page.details_available:
            return dto.UnavailableProjection(
                **metadata.model_dump(),
                forecast=None,
                batches=page,
                unavailable_reason="inventory_scope_too_large",
            )
        details = batch_details(db, batches, page.total)
        start, stop = page.offset, page.offset + page.limit
        page.items = details[start:stop]
        forecast = forecasts.forecast(
            db, user_id, org_id, store_id, listing_id, reference_at, query.horizon
        )
        if (
            forecast.store_id != store_id
            or forecast.store_product_id != listing_id
            or forecast.product_id != product.id
            or forecast.quantity_unit != metadata.quantity_unit
            or forecast.reference_at != reference_at
            or forecast.horizon != query.horizon
            or forecast.history.timezone != store.timezone
            or forecast.history.end_date_exclusive != today
        ):
            raise ValueError("Forecast does not match the projection scope")
        forecast_info = dto.ProjectionForecast(
            model_name=forecast.model_name,
            origin=forecast.forecast_origin,
            history=forecast.history,
        )
        if isinstance(forecast, UnavailableForecast):
            return dto.UnavailableProjection(
                **metadata.model_dump(),
                forecast=forecast_info,
                batches=page,
                unavailable_reason=forecast.unavailable_reason,
            )
        if (
            forecast.forecast_origin != today - timedelta(days=1)
            or len(forecast.predictions) != query.horizon
            or forecast.predictions[0].forecast_date != today
        ):
            raise ValueError("Forecast does not match the projection dates")
        result = simulate(
            [
                Batch(row.batch_id, row.starting_quantity, row.expiry_date, row.received_at)
                for row in details
                if row.classification == "sellable"
            ],
            [Demand(row.forecast_date, row.predicted_quantity) for row in forecast.predictions],
            metadata.current_day.recorded_sales,
        )
        if result.starting_sellable_quantity != snapshot.sellable_quantity:
            raise ValueError("Simulation does not match sellable inventory")
        costs: list[tuple[str, Origin, Decimal]] = []
        for row in details:
            batch = result.by_batch.get(row.batch_id)
            if batch is not None and batch.projected_expiry_waste_quantity:
                cost = row.acquisition_cost
                costs.append(
                    (
                        cost.currency,
                        cost.origin,
                        batch.projected_expiry_waste_quantity * cost.unit_cost,
                    )
                )
        for row in page.items:
            batch = result.by_batch.get(row.batch_id)
            if batch is not None:
                row.projection = dto.BatchProjection.model_validate(batch, from_attributes=True)
        first = result.days[0]
        metadata.current_day.whole_day_forecast = first.whole_day_forecast_quantity
        metadata.current_day.remaining_forecast = first.effective_forecast_quantity
        return dto.AvailableProjection(
            **metadata.model_dump(),
            forecast=forecast_info,
            batches=page,
            daily=[
                dto.DailyProjection.model_validate(day, from_attributes=True) for day in result.days
            ],
            projection=dto.ProjectionTotals.model_validate(
                {
                    **vars(result),
                    "projected_waste_share_percent": (
                        100 * result.projected_expiry_waste_quantity / snapshot.sellable_quantity
                        if snapshot.sellable_quantity
                        else None
                    ),
                    "projected_expiry_cost_by_currency": exposure_by_currency(costs),
                }
            ),
        )
