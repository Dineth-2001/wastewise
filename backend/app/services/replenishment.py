from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from typing import cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.repositories import forecasts as forecast_repo
from app.repositories import organizations
from app.repositories import replenishment as repo
from app.repositories import waste_projection as inventory_repo
from app.repositories.analytics import EventScope, local_date
from app.schemas import replenishment as dto
from app.schemas.catalogue import Unit
from app.schemas.forecasts import UnavailableForecast
from app.schemas.waste_projection import CurrentDay, ProjectionForecast
from app.services import forecasts, waste_projection
from app.services import replenishment_policy as policy
from app.services.authorization import ScopeHidden
from app.services.catalogue_access import scope
from app.services.expiry_simulation import (
    PROJECTION_PRECISION,
    ZERO,
    Batch,
    Demand,
    Receipt,
    prepare,
    run,
    valid_quantity,
)

GRANTS = (
    "store.recommendations.read",
    "store.forecasts.read",
    "store.inventory.read",
    "store.sales.read",
    "store.procurement.read",
    "store.procurement.write",
)


@dataclass(frozen=True)
class Incoming:
    receipts: list[Receipt]
    summary: dto.IncomingSupply
    warnings: list[str]


def incoming_supply(
    db: Session,
    org: UUID,
    store: UUID,
    listing: UUID,
    today: date,
    config: policy.InventoryPolicy,
) -> Incoming | None:
    rows = repo.outstanding(db, org, store, listing)
    if len(rows) > policy.MAX_INCOMING_LINES:
        return None
    if any(row.invalid_receipts or not valid_quantity(row.quantity) for row in rows):
        raise ValueError("Inconsistent purchase order receipts")
    lines = [
        policy.IncomingLine(row.item_id, row.delivery_date, row.quantity, row.currency)
        for row in rows
    ]
    receipts, excluded, warnings = policy.schedule(lines, today, config)
    currencies = {line.item_id: line.currency for line in lines}
    groups: dict[tuple[date, str], Decimal] = defaultdict(Decimal)
    for receipt in receipts:
        groups[receipt.arrival, currencies[receipt.receipt_id]] += receipt.quantity
    return Incoming(
        receipts,
        dto.IncomingSupply(
            scheduled=[
                dto.ScheduledSupply(date=day, currency=currency, quantity=value)
                for (day, currency), value in sorted(groups.items())
            ],
            excluded=[
                dto.ExcludedSupply.model_validate(row, from_attributes=True) for row in excluded
            ],
        ),
        warnings,
    )


def evaluation(offer: policy.Offer, currency: str) -> dto.SupplierEvaluation:
    values = asdict(offer)
    values["terms"]["currency"] = currency
    return dto.SupplierEvaluation.model_validate(values)


def recommend(
    db: Session,
    user: UUID,
    org: UUID,
    store_id: UUID,
    listing_id: UUID,
    reference_at: datetime,
) -> dto.AvailableRecommendation | dto.UnavailableRecommendation:
    access = scope(db, user, org, store_id)
    store = access.visible_store(organizations.store(db, org, store_id))
    for grant in GRANTS:
        access.require_store(grant)
    resolved = forecast_repo.active_listing(db, org, store_id, listing_id)
    if resolved is None:
        raise ScopeHidden
    listing, product = resolved
    today = local_date(db, reference_at, store.timezone)
    config = policy.InventoryPolicy(
        product.unit_of_measure,
        listing.reorder_point,
        listing.safety_stock,
        listing.max_stock,
        product.is_perishable,
        product.default_shelf_life_days,
    )
    event = EventScope(
        org, store_id, False, store.timezone, today, today + timedelta(days=1), reference_at
    )
    observed = inventory_repo.current_sales(db, event, listing_id)
    with localcontext() as context:
        context.prec = PROJECTION_PRECISION
        recorded = observed if observed is not None else ZERO
        if not valid_quantity(recorded):
            raise ValueError("Invalid current-day sales")
        batches = inventory_repo.positive_batches(org, store_id, listing_id, today)
        snapshot = waste_projection.inventory_snapshot(db, batches)
        metadata = dto.RecommendationMetadata(
            scope=dto.Scope(store_id=store_id, store_product_id=listing_id, product_id=product.id),
            reference_at=reference_at,
            timezone=store.timezone,
            quantity_unit=cast(Unit, config.unit),
            planning=dto.Planning(
                start_date=today, end_date_exclusive=today + timedelta(days=policy.HORIZON)
            ),
            policy=dto.InventoryPolicy.model_validate(config, from_attributes=True),
            today=CurrentDay(recorded_sales=recorded, has_recorded_sales=observed is not None),
            inventory=snapshot,
            warnings=[],
            reasons=(),
        )
        if snapshot.positive_batch_count > inventory_repo.MAX_POSITIVE_BATCHES:
            metadata.reasons = ("inventory_scope_too_large",)
            return dto.UnavailableRecommendation(**metadata.model_dump())
        incoming = incoming_supply(db, org, store_id, listing_id, today, config)
        if incoming is None:
            metadata.reasons = ("incoming_scope_too_large",)
            return dto.UnavailableRecommendation(**metadata.model_dump())
        metadata.incoming = incoming.summary
        metadata.warnings = incoming.warnings
        forecast = forecasts.forecast(
            db, user, org, store_id, listing_id, reference_at, policy.HORIZON
        )
        if (
            forecast.store_id != store_id
            or forecast.store_product_id != listing_id
            or forecast.product_id != product.id
            or forecast.quantity_unit != config.unit
            or forecast.reference_at != reference_at
            or forecast.horizon != policy.HORIZON
            or forecast.history.timezone != store.timezone
            or forecast.history.end_date_exclusive != today
        ):
            raise ValueError("Forecast does not match replenishment scope")
        metadata.forecast = ProjectionForecast(
            model_name=forecast.model_name,
            origin=forecast.forecast_origin,
            history=forecast.history,
        )
        if isinstance(forecast, UnavailableForecast):
            metadata.reasons = (forecast.unavailable_reason,)
            return dto.UnavailableRecommendation(**metadata.model_dump())
        if (
            forecast.forecast_origin != today - timedelta(days=1)
            or len(forecast.predictions) != policy.HORIZON
            or forecast.predictions[0].forecast_date != today
        ):
            raise ValueError("Forecast does not match replenishment dates")
        rows = waste_projection.batch_details(db, batches, snapshot.positive_batch_count)
        prepared = prepare(
            [
                Batch(row.batch_id, row.starting_quantity, row.expiry_date, row.received_at)
                for row in rows
                if row.classification == "sellable"
            ],
            [Demand(day.forecast_date, day.predicted_quantity) for day in forecast.predictions],
            recorded,
            incoming.receipts,
        )
        baseline = run(prepared)
        if baseline.starting_sellable_quantity != snapshot.sellable_quantity:
            raise ValueError("Baseline does not match sellable inventory")
        metadata.today.whole_day_forecast = baseline.days[0].whole_day_forecast_quantity
        metadata.today.remaining_forecast = baseline.days[0].effective_forecast_quantity
        metadata.baseline = dto.Baseline.model_validate(
            {
                **vars(baseline),
                "first_shortage": next(
                    (day.local_date for day in baseline.days if day.unfulfilled_forecast_quantity),
                    None,
                ),
                "review_signals": policy.review_signals(baseline, config),
            }
        )
        if config.max_stock is not None and any(
            day.opening_sellable_quantity > config.max_stock for day in baseline.days
        ):
            metadata.warnings.append("baseline_balance_above_max_stock")
        suppliers = (
            repo.eligible_suppliers(db, org, store_id, listing_id)
            if policy.horizon_needs_supply(baseline, config)
            else []
        )
        if len(suppliers) > policy.MAX_SUPPLIERS:
            metadata.reasons = ("supplier_scope_too_large",)
            return dto.UnavailableRecommendation(**metadata.model_dump())
        result = policy.assess(prepared, baseline, config, suppliers)
        currency = access.organization.currency_code
        metadata.reasons = result.reasons
        metadata.alternatives = [evaluation(offer, currency) for offer in result.alternatives]
        if result.decision is None:
            return dto.UnavailableRecommendation(**metadata.model_dump())
        return dto.AvailableRecommendation(
            **metadata.model_dump(),
            decision=result.decision,
            recommendation=evaluation(result.selected, currency) if result.selected else None,
        )
