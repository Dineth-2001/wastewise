"""Deterministic markdown policy over a prepared current-stock FEFO snapshot."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, localcontext
from typing import Literal
from uuid import UUID

from app.core.order_quantities import COUNT_UNITS
from app.services.expiry_simulation import (
    PROJECTION_PRECISION,
    QUANTITY_SCALE,
    ZERO,
    PreparedSimulation,
    Simulation,
    run,
)

HORIZON = 7
PRICE_TICK = Decimal("0.0001")
MINIMUM_DISCOUNT = Decimal("0.05")
URGENCY_TIERS = (Decimal("0.30"), Decimal("0.20"), Decimal("0.10"), Decimal("0.10"))

Decision = Literal["recommended", "no_discount_required", "monitor", "financially_constrained"]
Reason = Literal[
    "urgent_projected_expiry",
    "no_sellable_stock",
    "no_projected_expiry_waste",
    "expiry_outside_intervention_trigger",
    "zero_list_price",
    "incompatible_acquisition_currency",
    "list_price_below_cost",
    "markdown_below_minimum",
]
FloorStatus = Literal["no_sellable_stock", "comparable", "incompatible"]
CostOrigin = Literal["purchase_order", "documented", "estimated"]


@dataclass(frozen=True)
class Cost:
    currency: str
    unit_cost: Decimal
    origin: CostOrigin


@dataclass(frozen=True)
class Pricing:
    currency: str
    list_price: Decimal
    floor_status: FloorStatus
    cost_floor: Decimal | None
    cost_origins: tuple[CostOrigin, ...]
    tier_percent: Decimal | None


@dataclass(frozen=True)
class SalesMetrics:
    effective_demand: Decimal
    sold_today: Decimal
    sold: Decimal
    unfulfilled: Decimal
    ending_sellable: Decimal
    ending_dated: Decimal
    revenue: Decimal
    cogs: Decimal | None
    gross_profit: Decimal | None


@dataclass(frozen=True)
class Scenario:
    kind: Literal["zero_uplift", "required_sales_target"]
    metrics: SalesMetrics
    additional_demand_today: Decimal
    additional_fulfilled_sales_today: Decimal
    net_additional_fulfilled_sales: Decimal
    avoided_projected_expiry_waste: Decimal
    expiry_waste: Decimal
    expiry_cost_exposure: Decimal


@dataclass(frozen=True)
class Target:
    sell_by_date_inclusive: date
    additional_sales_today: Decimal
    operational_additional_sales_today: Decimal
    percent_of_remaining_forecast: Decimal | None


@dataclass(frozen=True)
class BreakEven:
    total: Decimal
    additional: Decimal
    operational_total: Decimal
    operational_additional: Decimal
    inventory_feasible: bool


@dataclass(frozen=True)
class Markdown:
    unit_price: Decimal
    effective_discount_percent: Decimal
    target: Target
    baseline_revenue_sacrifice: Decimal
    revenue_break_even_today: BreakEven
    scenarios: tuple[Scenario, Scenario]


@dataclass(frozen=True)
class Assessment:
    decision: Decision
    reason: Reason
    pricing: Pricing
    baseline: Simulation
    metrics: SalesMetrics
    warnings: tuple[str, ...]
    markdown: Markdown | None = None


def ceiling_ratio(numerator: Decimal, price: Decimal, quantum: Decimal) -> Decimal:
    # Integer quotient/remainder avoids rounding a repeating ratio before applying the ceiling.
    ticks, remainder = divmod(numerator, price * quantum)
    return (ticks + bool(remainder)) * quantum


def revenue_break_even(
    baseline_sales: Decimal,
    list_price: Decimal,
    discounted_price: Decimal,
    quantum: Decimal,
    stock: Decimal,
) -> BreakEven:
    revenue = baseline_sales * list_price
    additional_revenue = revenue - baseline_sales * discounted_price
    operational_total = ceiling_ratio(revenue, discounted_price, quantum)
    return BreakEven(
        total=ceiling_ratio(revenue, discounted_price, QUANTITY_SCALE),
        additional=ceiling_ratio(additional_revenue, discounted_price, QUANTITY_SCALE),
        operational_total=operational_total,
        operational_additional=ceiling_ratio(additional_revenue, discounted_price, quantum),
        inventory_feasible=operational_total <= stock.quantize(quantum, rounding=ROUND_FLOOR),
    )


def sales_metrics(
    result: Simulation,
    list_price: Decimal,
    price_today: Decimal,
    costs: Mapping[UUID, Cost],
    *,
    comparable: bool,
) -> SalesMetrics:
    sold_today = result.days[0].projected_sold_quantity
    sold = result.projected_sold_quantity
    revenue = sold_today * price_today + (sold - sold_today) * list_price
    cogs = (
        sum(
            (
                row.projected_sold_quantity * costs[key].unit_cost
                for key, row in result.by_batch.items()
            ),
            ZERO,
        )
        if comparable
        else None
    )
    return SalesMetrics(
        result.effective_forecast_quantity,
        sold_today,
        sold,
        result.unfulfilled_forecast_quantity,
        result.remaining_sellable_quantity,
        result.remaining_future_expiry_quantity,
        revenue,
        cogs,
        revenue - cogs if cogs is not None else None,
    )


def compare(
    kind: Literal["zero_uplift", "required_sales_target"],
    result: Simulation,
    baseline: Simulation,
    pricing: Pricing,
    price: Decimal,
    costs: Mapping[UUID, Cost],
) -> Scenario:
    metrics = sales_metrics(result, pricing.list_price, price, costs, comparable=True)
    return Scenario(
        kind,
        metrics,
        result.days[0].effective_forecast_quantity - baseline.days[0].effective_forecast_quantity,
        metrics.sold_today - baseline.days[0].projected_sold_quantity,
        metrics.sold - baseline.projected_sold_quantity,
        baseline.projected_expiry_waste_quantity - result.projected_expiry_waste_quantity,
        result.projected_expiry_waste_quantity,
        sum(
            (
                row.projected_expiry_waste_quantity * costs[key].unit_cost
                for key, row in result.by_batch.items()
            ),
            ZERO,
        ),
    )


def build_markdown(
    prepared: PreparedSimulation,
    baseline: Simulation,
    pricing: Pricing,
    price: Decimal,
    costs: Mapping[UUID, Cost],
    unit: str,
    offset: int,
) -> Markdown:
    first = prepared.demands[0]
    deadline = baseline.days[offset]
    extra = deadline.projected_expiry_waste_quantity
    quantum = Decimal(1) if unit in COUNT_UNITS else QUANTITY_SCALE
    replay = replace(
        prepared, demands=(replace(first, effective=first.effective + extra), *prepared.demands[1:])
    )
    scenario = run(replay, details=True)
    if any(day.projected_expiry_waste_quantity for day in scenario.days[: offset + 1]):
        raise ValueError("Markdown target does not clear its expiry deadline")
    return Markdown(
        unit_price=price,
        effective_discount_percent=100 * (pricing.list_price - price) / pricing.list_price,
        target=Target(
            deadline.local_date,
            extra,
            extra.quantize(quantum, rounding=ROUND_CEILING),
            100 * extra / first.effective if first.effective else None,
        ),
        baseline_revenue_sacrifice=baseline.days[0].projected_sold_quantity
        * (pricing.list_price - price),
        revenue_break_even_today=revenue_break_even(
            baseline.days[0].projected_sold_quantity,
            pricing.list_price,
            price,
            quantum,
            prepared.starting_quantity,
        ),
        scenarios=(
            compare("zero_uplift", baseline, baseline, pricing, price, costs),
            compare("required_sales_target", scenario, baseline, pricing, price, costs),
        ),
    )


def assess(
    prepared: PreparedSimulation,
    costs: Mapping[UUID, Cost],
    list_price: Decimal,
    currency: str,
    unit: str,
) -> Assessment:
    if (
        len(prepared.demands) != HORIZON
        or prepared.receipts
        or costs.keys() != {batch.batch_id for batch in prepared.batches}
        or any(not cost.unit_cost.is_finite() or cost.unit_cost < ZERO for cost in costs.values())
    ):
        raise ValueError("Invalid markdown inventory, cost or forecast inputs")
    with localcontext() as context:
        context.prec = PROJECTION_PRECISION
        baseline = run(prepared, details=True)
        offset = next(
            (i for i, day in enumerate(baseline.days) if day.projected_expiry_waste_quantity), None
        )
        tier = URGENCY_TIERS[offset] if offset is not None and offset < len(URGENCY_TIERS) else None
        comparable = all(cost.currency == currency for cost in costs.values())
        origins = tuple(sorted({cost.origin for cost in costs.values()}))
        floor = (
            max((cost.unit_cost for cost in costs.values()), default=None) if comparable else None
        )
        pricing = Pricing(
            currency,
            list_price,
            ("comparable" if comparable else "incompatible") if costs else "no_sellable_stock",
            floor,
            origins,
            tier * 100 if tier is not None else None,
        )
        metrics = sales_metrics(baseline, list_price, list_price, costs, comparable=comparable)
        warnings: tuple[str, ...] = (
            ("estimated_acquisition_cost",) if "estimated" in origins else ()
        )

        def outcome(
            decision: Decision, reason: Reason, markdown: Markdown | None = None
        ) -> Assessment:
            return Assessment(decision, reason, pricing, baseline, metrics, warnings, markdown)

        if offset is None:
            return outcome(
                "no_discount_required",
                "no_projected_expiry_waste" if costs else "no_sellable_stock",
            )
        if tier is None:
            return outcome("monitor", "expiry_outside_intervention_trigger")
        if not list_price:
            return outcome("financially_constrained", "zero_list_price")
        if not comparable:
            return outcome("financially_constrained", "incompatible_acquisition_currency")
        if floor is None:
            raise ValueError("Missing cost floor for sellable stock")
        if list_price < floor:
            return outcome("financially_constrained", "list_price_below_cost")
        tier_price = (list_price * (1 - tier)).quantize(PRICE_TICK, rounding=ROUND_CEILING)
        price = max(tier_price, floor)
        if price <= ZERO or list_price - price < list_price * MINIMUM_DISCOUNT:
            return outcome("financially_constrained", "markdown_below_minimum")
        if price > tier_price:
            warnings += ("price_floor_applied",)
        return outcome(
            "recommended",
            "urgent_projected_expiry",
            build_markdown(prepared, baseline, pricing, price, costs, unit, offset),
        )
