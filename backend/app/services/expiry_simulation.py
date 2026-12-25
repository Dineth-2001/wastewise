"""Deterministic allocation over a fixed batch snapshot and daily sales forecasts."""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Literal
from uuid import UUID

ZERO = Decimal(0)
QUANTITY_SCALE = Decimal("0.001")
# Inference accepts finite Python floats (up to 309 integral digits).
# Leave room for 14 forecasts, stock totals, cost products and display precision.
PROJECTION_PRECISION = 400
Outcome = Literal["consumed", "expiry_evaluated", "unresolved_expiry", "remaining_non_expiring"]


@dataclass(frozen=True)
class Batch:
    batch_id: UUID
    starting_quantity: Decimal
    expiry_date: date | None
    received_at: datetime


@dataclass(frozen=True)
class Demand:
    local_date: date
    whole_day_forecast_quantity: Decimal


@dataclass
class Balance:
    batch: Batch
    remaining: Decimal
    sold: Decimal = ZERO
    waste: Decimal = ZERO


@dataclass(frozen=True)
class BatchResult:
    projected_sold_quantity: Decimal
    projected_expiry_waste_quantity: Decimal
    remaining_quantity: Decimal
    outcome: Outcome


@dataclass(frozen=True)
class DayResult:
    local_date: date
    whole_day_forecast_quantity: Decimal
    effective_forecast_quantity: Decimal
    projected_sold_quantity: Decimal
    projected_expiry_waste_quantity: Decimal
    unfulfilled_forecast_quantity: Decimal
    remaining_sellable_quantity: Decimal


@dataclass(frozen=True)
class Simulation:
    by_batch: dict[UUID, BatchResult]
    days: tuple[DayResult, ...]
    starting_sellable_quantity: Decimal
    effective_forecast_quantity: Decimal
    projected_sold_quantity: Decimal
    projected_expiry_waste_quantity: Decimal
    unfulfilled_forecast_quantity: Decimal
    remaining_sellable_quantity: Decimal
    remaining_future_expiry_quantity: Decimal
    remaining_non_expiring_quantity: Decimal


def valid_quantity(value: Decimal) -> bool:
    return (
        value.is_finite()
        and value >= ZERO
        and value.adjusted() <= 308
        and value == value.quantize(QUANTITY_SCALE, rounding=ROUND_HALF_UP)
    )


def batch_result(balance: Balance) -> BatchResult:
    if balance.batch.starting_quantity != balance.sold + balance.waste + balance.remaining:
        raise ValueError("Batch quantities do not reconcile")
    outcome: Outcome
    if balance.waste:
        outcome = "expiry_evaluated"
    elif not balance.remaining:
        outcome = "consumed"
    elif balance.batch.expiry_date is None:
        outcome = "remaining_non_expiring"
    else:
        outcome = "unresolved_expiry"
    return BatchResult(balance.sold, balance.waste, balance.remaining, outcome)


def simulate(
    batches: Sequence[Batch], forecasts: Sequence[Demand], recorded_sales_today: Decimal
) -> Simulation:
    if not 1 <= len(forecasts) <= 14:
        raise ValueError("Invalid projection horizon")
    start = forecasts[0].local_date
    with localcontext() as context:
        context.prec = PROJECTION_PRECISION
        if not valid_quantity(recorded_sales_today):
            raise ValueError("Invalid recorded sales quantity")
        seen: set[UUID] = set()
        for batch in batches:
            if (
                batch.batch_id in seen
                or not valid_quantity(batch.starting_quantity)
                or batch.starting_quantity == ZERO
                or (batch.expiry_date is not None and batch.expiry_date < start)
                or batch.received_at.utcoffset() is None
            ):
                raise ValueError("Invalid sellable batch")
            seen.add(batch.batch_id)
        balances = [
            Balance(batch, batch.starting_quantity)
            for batch in sorted(
                batches,
                key=lambda row: (
                    row.expiry_date is None,
                    row.expiry_date or date.max,
                    row.received_at,
                    row.batch_id,
                ),
            )
        ]
        queue = deque(balances)
        starting = sum((row.remaining for row in balances), ZERO)
        remaining = starting
        days: list[DayResult] = []
        for offset, forecast in enumerate(forecasts):
            day = forecast.local_date
            quantity = forecast.whole_day_forecast_quantity
            if (
                day != start + timedelta(days=offset)
                or not quantity.is_finite()
                or quantity < ZERO
                or quantity.adjusted() > 308
            ):
                raise ValueError("Invalid forecast date or quantity")
            whole = quantity.quantize(QUANTITY_SCALE, rounding=ROUND_HALF_UP)
            effective = max(ZERO, whole - recorded_sales_today) if offset == 0 else whole
            outstanding = effective
            sold = ZERO
            waste = ZERO
            while outstanding and queue:
                stock = queue[0]
                allocated = min(stock.remaining, outstanding)
                stock.sold += allocated
                stock.remaining -= allocated
                outstanding -= allocated
                sold += allocated
                if not stock.remaining:
                    queue.popleft()
            while queue and queue[0].batch.expiry_date == day:
                stock = queue.popleft()
                stock.waste = stock.remaining
                waste += stock.waste
                stock.remaining = ZERO
            after = remaining - sold - waste
            if after < ZERO or effective != sold + outstanding:
                raise ValueError("Daily quantities do not reconcile")
            remaining = after
            days.append(DayResult(day, whole, effective, sold, waste, outstanding, remaining))
        by_batch = {row.batch.batch_id: batch_result(row) for row in balances}
        total_effective = sum((day.effective_forecast_quantity for day in days), ZERO)
        total_sold = sum((day.projected_sold_quantity for day in days), ZERO)
        total_waste = sum((day.projected_expiry_waste_quantity for day in days), ZERO)
        total_unfulfilled = sum((day.unfulfilled_forecast_quantity for day in days), ZERO)
        future = sum((row.remaining for row in queue if row.batch.expiry_date is not None), ZERO)
        non_expiring = sum((row.remaining for row in queue if row.batch.expiry_date is None), ZERO)
        if (
            starting != total_sold + total_waste + remaining
            or total_effective != total_sold + total_unfulfilled
            or remaining != future + non_expiring
            or total_sold != sum((row.projected_sold_quantity for row in by_batch.values()), ZERO)
            or total_waste
            != sum((row.projected_expiry_waste_quantity for row in by_batch.values()), ZERO)
            or remaining != sum((row.remaining_quantity for row in by_batch.values()), ZERO)
        ):
            raise ValueError("Projection totals do not reconcile")
        return Simulation(
            by_batch,
            tuple(days),
            starting,
            total_effective,
            total_sold,
            total_waste,
            total_unfulfilled,
            remaining,
            future,
            non_expiring,
        )
