"""Pure, bounded order-now policy for a single listing."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, localcontext
from typing import Literal
from uuid import UUID

from app.core.order_quantities import COUNT_UNITS, MAX_ORDER_QUANTITY, meets_order_terms, whole_unit
from app.services.expiry_simulation import (
    PROJECTION_PRECISION,
    QUANTITY_SCALE,
    ZERO,
    PreparedSimulation,
    Receipt,
    Simulation,
    run,
    valid_quantity,
)

HORIZON = 14
REVIEW_DAYS = 3
COVERAGE_DAYS = 3
MAX_SUPPLIERS = 16
MAX_INCOMING_LINES = 256
MAX_ALTERNATIVES = 3
Decision = Literal[
    "recommended", "required_constrained", "no_order_required", "no_feasible_supplier"
]


@dataclass(frozen=True)
class InventoryPolicy:
    unit: str
    reorder_point: Decimal
    safety_stock: Decimal
    max_stock: Decimal | None
    perishable: bool
    default_shelf_life_days: int | None


@dataclass(frozen=True)
class SupplierTerms:
    supplier_id: UUID
    supplier_name: str
    supplier_term_id: UUID
    lead_time_days: int
    minimum: Decimal
    increment: Decimal
    unit_cost: Decimal


@dataclass(frozen=True)
class IncomingLine:
    item_id: UUID
    delivery_date: date | None
    quantity: Decimal
    currency: str


@dataclass(frozen=True)
class ExcludedIncoming:
    reason: str
    currency: str
    quantity: Decimal
    line_count: int


def assumed_expiry(arrival: date, policy: InventoryPolicy) -> tuple[date | None, bool]:
    if not policy.perishable or policy.default_shelf_life_days is None:
        return None, False
    ordinal = arrival.toordinal() + policy.default_shelf_life_days - 1
    return date.fromordinal(min(date.max.toordinal(), ordinal)), ordinal > date.max.toordinal()


def schedule(
    lines: Sequence[IncomingLine], today: date, policy: InventoryPolicy
) -> tuple[list[Receipt], list[ExcludedIncoming], list[str]]:
    receipts: list[Receipt] = []
    excluded: dict[tuple[str, str], tuple[Decimal, int]] = {}
    warnings: set[str] = set()
    with localcontext() as context:
        context.prec = PROJECTION_PRECISION
        for line in lines:
            if not valid_quantity(line.quantity):
                raise ValueError("Invalid outstanding quantity")
            if not line.quantity:
                continue
            day = line.delivery_date
            reason = None
            if day is None:
                reason = "undated"
            elif day < today:
                reason = "overdue"
            elif (day - today).days >= HORIZON:
                reason = "beyond_horizon"
            elif policy.perishable and policy.default_shelf_life_days is None:
                reason = "shelf_life_unknown"
            if reason is not None:
                key = (reason, line.currency)
                amount, count = excluded.get(key, (ZERO, 0))
                excluded[key] = amount + line.quantity, count + 1
                continue
            assert day is not None
            expiry, overflow = assumed_expiry(day, policy)
            receipts.append(Receipt("scheduled", line.item_id, day, line.quantity, expiry))
            warnings.add("expected_arrival_unconfirmed")
            if day == today:
                warnings.add("same_day_arrival_before_remaining_sales_assumed")
            if expiry is not None:
                warnings.add("hypothetical_expiry_assumed")
            if overflow:
                warnings.add("hypothetical_expiry_beyond_calendar")
    return (
        receipts,
        [
            ExcludedIncoming(reason, currency, amount, count)
            for (reason, currency), (amount, count) in sorted(excluded.items())
        ],
        sorted(warnings),
    )


@dataclass(frozen=True)
class Coverage:
    pre_delivery_unfulfilled: Decimal
    coverage_unfulfilled: Decimal
    coverage_ending_sellable: Decimal
    safety_stock_deficit: Decimal
    horizon_unfulfilled: Decimal
    expiry_waste: Decimal
    additional_expiry_waste: Decimal
    unresolved_new_dated_stock: Decimal


@dataclass(frozen=True)
class Offer:
    terms: SupplierTerms
    delivery_date: date | None
    coverage_end_exclusive: date | None = None
    baseline: Coverage | None = None
    raw_requirement: Decimal | None = None
    arrival_sellable: Decimal | None = None
    arrival_headroom: Decimal | None = None
    quantity: Decimal | None = None
    assumed_expiry_date: date | None = None
    estimated_total: Decimal | None = None
    outcomes: Coverage | None = None
    reasons: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Assessment:
    decision: Decision | None
    reasons: tuple[str, ...]
    selected: Offer | None
    alternatives: tuple[Offer, ...]
    simulations: int


def review_signals(baseline: Simulation, policy: InventoryPolicy) -> list[str]:
    signals = []
    if baseline.starting_sellable_quantity <= policy.reorder_point:
        signals.append("current_at_or_below_reorder_point")
    if any(
        day.remaining_sellable_quantity <= policy.reorder_point
        for day in baseline.days[:REVIEW_DAYS]
    ):
        signals.append("review_balance_at_or_below_reorder_point")
    if any(day.unfulfilled_forecast_quantity for day in baseline.days[:REVIEW_DAYS]):
        signals.append("review_shortage")
    return signals


def horizon_needs_supply(baseline: Simulation, policy: InventoryPolicy) -> bool:
    return bool(baseline.unfulfilled_forecast_quantity) or any(
        day.remaining_sellable_quantity < policy.safety_stock
        for day in baseline.days[COVERAGE_DAYS - 1 :]
    )


def coverage(scenario: Simulation, baseline: Simulation, offset: int, safety: Decimal) -> Coverage:
    window = scenario.days[offset : offset + COVERAGE_DAYS]
    ending = window[-1].remaining_sellable_quantity
    new = scenario.proposed_batch
    return Coverage(
        sum((day.unfulfilled_forecast_quantity for day in scenario.days[:offset]), ZERO),
        sum((day.unfulfilled_forecast_quantity for day in window), ZERO),
        ending,
        max(ZERO, safety - ending),
        scenario.unfulfilled_forecast_quantity,
        scenario.projected_expiry_waste_quantity,
        scenario.projected_expiry_waste_quantity - baseline.projected_expiry_waste_quantity,
        new.remaining_quantity if new and new.outcome == "unresolved_expiry" else ZERO,
    )


def candidate_quantities(
    required: Decimal,
    service: Decimal,
    terms: SupplierTerms,
    unit: str,
    headroom: Decimal | None,
) -> tuple[Decimal, ...]:
    if required <= ZERO:
        return ()
    maximum = MAX_ORDER_QUANTITY if headroom is None else min(MAX_ORDER_QUANTITY, headroom)
    multiple = terms.increment
    if not service:
        quantum = Decimal(1) if unit in COUNT_UNITS else QUANTITY_SCALE
        maximum = min(maximum, required.quantize(quantum, rounding=ROUND_CEILING))
    ceiling = (maximum / multiple).to_integral_value(rounding=ROUND_FLOOR) * multiple
    quantities: dict[Decimal, None] = {}
    for need in (required, service, terms.minimum):
        if need <= ZERO:
            continue
        rounded = (max(need, terms.minimum) / multiple).to_integral_value(
            rounding=ROUND_CEILING
        ) * multiple
        quantity = min(ceiling, rounded)
        if quantity > ZERO and meets_order_terms(quantity, terms.minimum, multiple, unit):
            quantities[quantity] = None
    return tuple(quantities)


def rank(
    offer: Offer,
) -> tuple[
    bool, Decimal, Decimal, Decimal, Decimal, Decimal, Decimal, date, Decimal, UUID, UUID, Decimal
]:
    result = offer.outcomes
    assert result is not None and offer.delivery_date is not None
    assert offer.estimated_total is not None and offer.quantity is not None
    return (
        bool(result.coverage_unfulfilled or result.safety_stock_deficit),
        result.coverage_unfulfilled,
        result.horizon_unfulfilled,
        result.pre_delivery_unfulfilled,
        result.safety_stock_deficit,
        result.additional_expiry_waste,
        result.unresolved_new_dated_stock,
        offer.delivery_date,
        offer.estimated_total,
        offer.terms.supplier_id,
        offer.terms.supplier_term_id,
        offer.quantity,
    )


def evaluate_supplier(
    prepared: PreparedSimulation,
    baseline: Simulation,
    policy: InventoryPolicy,
    terms: SupplierTerms,
) -> tuple[Offer, int]:
    offset = terms.lead_time_days
    if not 0 <= offset < HORIZON:
        return Offer(terms, None, reasons=("arrival_outside_forecast",)), 0
    delivery = prepared.demands[offset].date
    if offset + COVERAGE_DAYS > HORIZON:
        return Offer(terms, delivery, reasons=("insufficient_post_delivery_coverage",)), 0
    end = prepared.demands[offset + COVERAGE_DAYS - 1].date + timedelta(days=1)
    before = coverage(baseline, baseline, offset, policy.safety_stock)
    requirement = before.coverage_unfulfilled + before.safety_stock_deficit
    opening = baseline.days[offset].opening_sellable_quantity
    headroom = None if policy.max_stock is None else max(ZERO, policy.max_stock - opening)
    fields = (terms, delivery, end, before, requirement, opening, headroom)
    if not requirement:
        return Offer(*fields, reasons=("coverage_and_reserve_satisfied",)), 0
    if policy.perishable and policy.default_shelf_life_days is None:
        return Offer(*fields, reasons=("shelf_life_unknown",)), 0
    if (
        not whole_unit(policy.unit, terms.minimum, terms.increment)
        or not valid_quantity(terms.minimum)
        or terms.minimum <= ZERO
        or not valid_quantity(terms.increment)
        or terms.increment <= ZERO
        or not terms.unit_cost.is_finite()
        or terms.unit_cost < ZERO
    ):
        return Offer(*fields, reasons=("invalid_order_terms",)), 0
    quantities = candidate_quantities(
        requirement, before.coverage_unfulfilled, terms, policy.unit, headroom
    )
    if not quantities:
        reason = (
            "no_valid_increment_within_arrival_headroom"
            if headroom is not None
            and headroom < MAX_ORDER_QUANTITY
            and (
                (headroom / terms.increment).to_integral_value(rounding=ROUND_FLOOR)
                * terms.increment
                < terms.minimum
            )
            else "safety_only_quantity_limit"
            if not before.coverage_unfulfilled
            else "no_operational_order_quantity"
        )
        return Offer(*fields, reasons=(reason,)), 0
    expiry, overflow = assumed_expiry(delivery, policy)
    passed: list[Offer] = []
    rejected: set[str] = set()
    for quantity in quantities:
        scenario = run(
            prepared,
            proposed=Receipt("proposed", terms.supplier_term_id, delivery, quantity, expiry),
        )
        outcome = coverage(scenario, baseline, offset, policy.safety_stock)
        assert scenario.proposed_batch is not None
        if (
            scenario.proposed_batch.projected_expiry_waste_quantity
            or outcome.additional_expiry_waste > ZERO
        ):
            rejected.add("strict_waste_guard")
            continue
        if outcome.coverage_unfulfilled > before.coverage_unfulfilled or (
            outcome.coverage_unfulfilled == before.coverage_unfulfilled
            and outcome.safety_stock_deficit >= before.safety_stock_deficit
        ):
            rejected.add("no_service_or_reserve_improvement")
            continue
        warnings = ["supplier_delivery_unconfirmed"]
        if offset == 0:
            warnings.append("same_day_arrival_before_remaining_sales_assumed")
        if expiry is not None:
            warnings.append("hypothetical_expiry_assumed")
        if overflow:
            warnings.append("hypothetical_expiry_beyond_calendar")
        if outcome.unresolved_new_dated_stock:
            warnings.append("eventual_expiry_unresolved")
        if policy.max_stock is not None and any(
            day.opening_sellable_quantity > policy.max_stock for day in scenario.days[offset + 1 :]
        ):
            warnings.append("later_projected_balance_above_max_stock")
        passed.append(
            Offer(
                *fields,
                quantity=quantity,
                assumed_expiry_date=None if overflow else expiry,
                estimated_total=quantity * terms.unit_cost,
                outcomes=outcome,
                warnings=tuple(warnings),
            )
        )
    if passed:
        return min(passed, key=rank), len(quantities)
    return Offer(*fields, reasons=tuple(sorted(rejected))), len(quantities)


def assess(
    prepared: PreparedSimulation,
    baseline: Simulation,
    policy: InventoryPolicy,
    suppliers: Sequence[SupplierTerms],
) -> Assessment:
    with localcontext() as context:
        context.prec = PROJECTION_PRECISION
        if not horizon_needs_supply(baseline, policy):
            return Assessment(
                "no_order_required", ("horizon_service_and_reserve_satisfied",), None, (), 1
            )
        if not suppliers:
            return Assessment("no_feasible_supplier", ("no_eligible_supplier",), None, (), 1)
        evaluated = [evaluate_supplier(prepared, baseline, policy, terms) for terms in suppliers]
        count = 1 + sum(runs for _, runs in evaluated)
        passing = sorted((offer for offer, _ in evaluated if offer.outcomes is not None), key=rank)
        blocked = sorted(
            (offer for offer, _ in evaluated if offer.outcomes is None),
            key=lambda offer: (
                not bool(offer.raw_requirement),
                offer.delivery_date or date.max,
                offer.terms.supplier_id,
                offer.terms.supplier_term_id,
            ),
        )
        if passing:
            best = passing[0]
            assert best.outcomes is not None
            partial = bool(best.outcomes.coverage_unfulfilled or best.outcomes.safety_stock_deficit)
            return Assessment(
                "required_constrained" if partial else "recommended",
                ("partial_coverage_or_reserve_improvement",)
                if partial
                else ("coverage_and_reserve_restored",),
                best,
                tuple((passing[1:] + blocked)[:MAX_ALTERNATIVES]),
                count,
            )
        if any(offer.raw_requirement for offer in blocked):
            reasons = tuple(
                sorted(
                    {
                        reason
                        for offer in blocked
                        if offer.raw_requirement
                        for reason in offer.reasons
                    }
                )
            )
            return Assessment(
                "no_feasible_supplier", reasons, None, tuple(blocked[:MAX_ALTERNATIVES]), count
            )
        # No positive target in the evaluable windows. The horizon still shows
        # a shortage or reserve gap, so these windows cannot establish no need.
        date_limits = tuple(
            sorted(
                {
                    reason
                    for offer in blocked
                    for reason in offer.reasons
                    if reason in {"arrival_outside_forecast", "insufficient_post_delivery_coverage"}
                }
            )
        )
        return Assessment(
            None,
            ("insufficient_planning_coverage", *date_limits),
            None,
            tuple(blocked[:MAX_ALTERNATIVES]),
            count,
        )
