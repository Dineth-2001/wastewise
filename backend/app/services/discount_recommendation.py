from datetime import date, datetime, timedelta
from decimal import localcontext
from typing import cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.repositories import forecasts as forecast_repo
from app.repositories import organizations
from app.repositories import waste_projection as inventory_repo
from app.repositories.analytics import EventScope, local_date
from app.schemas import discount_recommendation as dto
from app.schemas.catalogue import Unit
from app.schemas.forecasts import UnavailableForecast
from app.schemas.waste_projection import Window
from app.services import discount_policy as policy
from app.services import forecasts, waste_projection
from app.services.authorization import ScopeHidden
from app.services.catalogue_access import scope
from app.services.expiry_simulation import (
    PROJECTION_PRECISION,
    ZERO,
    Batch,
    Demand,
    PreparedSimulation,
    prepare,
    valid_quantity,
)

GRANTS = (
    "store.recommendations.read",
    "store.forecasts.read",
    "store.inventory.read",
    "store.sales.read",
    "store.catalog.read",
)


def risk_summary(
    prepared: PreparedSimulation, costs: dict[UUID, policy.Cost], result: policy.Assessment
) -> dto.Risk:
    baseline = result.baseline
    batches: list[dto.BatchRisk] = []
    entries = []
    for batch in prepared.batches:
        waste = baseline.by_batch[batch.batch_id].projected_expiry_waste_quantity
        if not waste:
            continue
        if batch.expiry_date is None:
            raise ValueError("Undated inventory cannot expire")
        cost = costs[batch.batch_id]
        entries.append((cost.currency, cost.origin, waste * cost.unit_cost))
        if len(batches) < dto.MAX_RISK_BATCHES:
            batches.append(
                dto.BatchRisk(
                    batch_id=batch.batch_id,
                    expiry_date=batch.expiry_date,
                    starting_quantity=batch.starting_quantity,
                    projected_waste=waste,
                )
            )
    groups = waste_projection.exposure_by_currency(entries)
    groups.sort(key=lambda group: (group.currency != result.pricing.currency, group.currency))
    return dto.Risk(
        first_expiry_date=batches[0].expiry_date if batches else None,
        quantity=baseline.projected_expiry_waste_quantity,
        share_percent=(
            100 * baseline.projected_expiry_waste_quantity / baseline.starting_sellable_quantity
            if baseline.starting_sellable_quantity
            else None
        ),
        batch_count=len(entries),
        batches=batches,
        expiry_cost_group_count=len(groups),
        expiry_cost_groups=[
            dto.Exposure(currency=group.currency, amount=group.amount, by_origin=group.by_origin)
            for group in groups[: dto.MAX_EXPOSURE_GROUPS]
        ],
    )


def recommendation(
    markdown: policy.Markdown, reference_at: datetime, end: date
) -> dto.Recommendation:
    return dto.Recommendation(
        intervention=dto.Intervention(start_at=reference_at, end_date_exclusive=end),
        unit_price=markdown.unit_price,
        effective_discount_percent=markdown.effective_discount_percent,
        target=dto.Target.model_validate(markdown.target, from_attributes=True),
        baseline_revenue_sacrifice=markdown.baseline_revenue_sacrifice,
        revenue_break_even_today=dto.BreakEven.model_validate(
            markdown.revenue_break_even_today, from_attributes=True
        ),
        scenarios=tuple(
            dto.Scenario.model_validate(vars(case.metrics) | vars(case))
            for case in markdown.scenarios
        ),
    )


def recommend(
    db: Session, user: UUID, org: UUID, store_id: UUID, listing_id: UUID, reference_at: datetime
) -> dto.AvailableDiscount | dto.UnavailableDiscount:
    access = scope(db, user, org, store_id)
    store = access.visible_store(organizations.store(db, org, store_id))
    for grant in GRANTS:
        access.require_store(grant)
    resolved = forecast_repo.active_listing(db, org, store_id, listing_id)
    if resolved is None:
        raise ScopeHidden
    listing, product = resolved
    today = local_date(db, reference_at, store.timezone)
    tomorrow = today + timedelta(days=1)
    unit = cast(Unit, product.unit_of_measure)
    currency = access.organization.currency_code
    event = EventScope(org, store_id, False, store.timezone, today, tomorrow, reference_at)
    observed = inventory_repo.current_sales(db, event, listing_id)

    with localcontext() as context:
        context.prec = PROJECTION_PRECISION
        recorded = observed if observed is not None else ZERO
        if not valid_quantity(recorded):
            raise ValueError("Invalid recorded sales quantity")
        batches = inventory_repo.positive_batches(org, store_id, listing_id, today)
        stock = waste_projection.inventory_snapshot(db, batches)
        metadata = dto.Metadata(
            organization_id=org,
            store_id=store_id,
            store_product_id=listing_id,
            product_id=product.id,
            reference_at=reference_at,
            timezone=store.timezone,
            unit=unit,
            assessment=Window(
                start_date=today, end_date_exclusive=today + timedelta(days=policy.HORIZON)
            ),
            current_day=dto.CurrentDay(
                recorded_sales=recorded, has_recorded_sales=observed is not None
            ),
            inventory=dto.Inventory(
                positive_batches=stock.positive_batch_count,
                physical=stock.physical_quantity,
                sellable=stock.sellable_quantity,
                already_expired=stock.already_expired_quantity,
                quarantined=stock.quarantined_quantity,
            ),
            pricing=dto.Pricing(currency=currency, list_price=listing.selling_price),
        )
        if stock.positive_batch_count > inventory_repo.MAX_POSITIVE_BATCHES:
            return dto.UnavailableDiscount(
                **metadata.model_dump(), reason="inventory_scope_too_large"
            )
        forecast = forecasts.forecast(
            db, user, org, store_id, listing_id, reference_at, policy.HORIZON
        )
        if (
            forecast.store_id != store_id
            or forecast.store_product_id != listing_id
            or forecast.product_id != product.id
            or forecast.quantity_unit != unit
            or forecast.reference_at != reference_at
            or forecast.horizon != policy.HORIZON
            or forecast.history.timezone != store.timezone
            or forecast.history.end_date_exclusive != today
        ):
            raise ValueError("Forecast does not match markdown scope")
        info = dto.Forecast(
            model=forecast.model_name,
            origin=forecast.forecast_origin,
            history_start=forecast.history.start_date,
            history_end_exclusive=today,
            observed_days=forecast.history.days_with_observations,
            missing_dates=forecast.history.missing_dates,
        )
        if isinstance(forecast, UnavailableForecast):
            return dto.UnavailableDiscount(
                **metadata.model_dump(), forecast=info, reason=forecast.unavailable_reason
            )
        if (
            forecast.forecast_origin != today - timedelta(days=1)
            or len(forecast.predictions) != policy.HORIZON
            or forecast.predictions[0].forecast_date != today
        ):
            raise ValueError("Forecast does not match markdown dates")
        rows = [
            row
            for row in waste_projection.batch_details(db, batches, stock.positive_batch_count)
            if row.classification == "sellable"
        ]
        prepared = prepare(
            [
                Batch(row.batch_id, row.starting_quantity, row.expiry_date, row.received_at)
                for row in rows
            ],
            [Demand(day.forecast_date, day.predicted_quantity) for day in forecast.predictions],
            recorded,
        )
        if prepared.starting_quantity != stock.sellable_quantity:
            raise ValueError("Markdown inventory does not match sellable stock")
        costs = {
            row.batch_id: policy.Cost(
                row.acquisition_cost.currency,
                row.acquisition_cost.unit_cost,
                row.acquisition_cost.origin,
            )
            for row in rows
        }
        result = policy.assess(prepared, costs, listing.selling_price, currency, unit)
        metadata.current_day.whole_day_forecast = prepared.demands[0].whole
        metadata.current_day.remaining_forecast = prepared.demands[0].effective
        metadata.pricing = dto.Pricing.model_validate(result.pricing, from_attributes=True)
        metadata.warnings = result.warnings
        return dto.AvailableDiscount(
            **metadata.model_dump(),
            decision=result.decision,
            reason=result.reason,
            forecast=info,
            baseline=dto.Baseline.model_validate(result.metrics, from_attributes=True),
            risk=risk_summary(prepared, costs, result),
            recommendation=recommendation(result.markdown, reference_at, tomorrow)
            if result.markdown
            else None,
        )
