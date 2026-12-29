"""Deterministic allocation over a fixed batch snapshot and daily sales forecasts."""

from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from heapq import heappop, heappush
from itertools import chain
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

    def expiry_key(self) -> tuple[bool, date]:
        return self.expiry_date is None, self.expiry_date or date.max


@dataclass(frozen=True)
class Demand:
    local_date: date
    whole_day_forecast_quantity: Decimal


ReceiptKind = Literal["scheduled", "proposed"]


@dataclass(frozen=True)
class Receipt:
    kind: ReceiptKind
    receipt_id: UUID
    arrival: date
    quantity: Decimal
    expiry_date: date | None


@dataclass(frozen=True)
class DailyDemand:
    date: date
    whole: Decimal
    effective: Decimal


@dataclass
class Balance:
    batch: Batch
    remaining: Decimal
    sold: Decimal = ZERO
    waste: Decimal = ZERO
    receipt: Receipt | None = None


class SellableQueue:
    """Merge pre-sorted actual stock with a heap of assumed arrivals."""

    def __init__(self, balances: list[Balance]) -> None:
        self.current = deque(balances)
        self.incoming: list[tuple[tuple[bool, date, date, bool, UUID], Balance]] = []

    def add(self, stock: Balance, receipt: Receipt) -> None:
        key = (
            *stock.batch.expiry_key(),
            receipt.arrival,
            receipt.kind == "proposed",
            receipt.receipt_id,
        )
        heappush(self.incoming, (key, stock))

    def head(self) -> Balance | None:
        if not self.incoming:
            return self.current[0] if self.current else None
        candidate = self.incoming[0][1]
        if self.current and self.current[0].batch.expiry_key() <= candidate.batch.expiry_key():
            return self.current[0]
        return candidate

    def remove(self, stock: Balance) -> None:
        if stock.receipt is None:
            self.current.popleft()
        else:
            heappop(self.incoming)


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
    opening_sellable_quantity: Decimal
    received_quantity: Decimal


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
    received_quantity: Decimal
    proposed_batch: BatchResult | None


@dataclass(frozen=True)
class PreparedSimulation:
    batches: tuple[Batch, ...]
    demands: tuple[DailyDemand, ...]
    receipts: tuple[Receipt, ...]
    starting_quantity: Decimal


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


def prepare(
    batches: Sequence[Batch],
    forecasts: Sequence[Demand],
    recorded_sales_today: Decimal,
    receipts: Sequence[Receipt] = (),
) -> PreparedSimulation:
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
        demands = []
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
            demands.append(DailyDemand(day, whole, effective))
        seen_receipts: set[UUID] = set()
        for receipt in receipts:
            if receipt.kind != "scheduled" or receipt.receipt_id in seen_receipts:
                raise ValueError("Invalid scheduled receipt identity")
            validate_receipt(receipt, start, demands[-1].date)
            seen_receipts.add(receipt.receipt_id)
        return PreparedSimulation(
            tuple(
                sorted(
                    batches,
                    key=lambda batch: (
                        *batch.expiry_key(),
                        batch.received_at,
                        batch.batch_id,
                    ),
                )
            ),
            tuple(demands),
            tuple(receipts),
            sum((batch.starting_quantity for batch in batches), ZERO),
        )


def validate_receipt(receipt: Receipt, start: date, end: date) -> None:
    if (
        not start <= receipt.arrival <= end
        or (receipt.expiry_date is not None and receipt.expiry_date < receipt.arrival)
        or not valid_quantity(receipt.quantity)
        or not receipt.quantity
    ):
        raise ValueError("Invalid hypothetical receipt")


def run(
    prepared: PreparedSimulation, *, proposed: Receipt | None = None, details: bool = False
) -> Simulation:
    with localcontext() as context:
        context.prec = PROJECTION_PRECISION
        arrivals: dict[date, list[Receipt]] = defaultdict(list)
        for receipt in prepared.receipts:
            arrivals[receipt.arrival].append(receipt)
        if proposed is not None:
            if proposed.kind != "proposed":
                raise ValueError("Invalid proposed receipt identity")
            validate_receipt(proposed, prepared.demands[0].date, prepared.demands[-1].date)
            arrivals[proposed.arrival].append(proposed)
        balances = [Balance(batch, batch.starting_quantity) for batch in prepared.batches]
        queue = SellableQueue(balances)
        starting = prepared.starting_quantity
        remaining = starting
        days: list[DayResult] = []
        for demand in prepared.demands:
            day = demand.date
            received = ZERO
            for receipt in arrivals[day]:
                arrival_balance = Balance(
                    Batch(
                        receipt.receipt_id,
                        receipt.quantity,
                        receipt.expiry_date,
                        datetime.combine(day, time.min, UTC),
                    ),
                    receipt.quantity,
                    receipt=receipt,
                )
                balances.append(arrival_balance)
                queue.add(arrival_balance, receipt)
                received += receipt.quantity
            opening = remaining + received
            outstanding = demand.effective
            sold = ZERO
            waste = ZERO
            while outstanding and (stock := queue.head()) is not None:
                allocated = min(stock.remaining, outstanding)
                stock.sold += allocated
                stock.remaining -= allocated
                outstanding -= allocated
                sold += allocated
                if not stock.remaining:
                    queue.remove(stock)
            while (stock := queue.head()) is not None and stock.batch.expiry_date == day:
                queue.remove(stock)
                stock.waste = stock.remaining
                waste += stock.waste
                stock.remaining = ZERO
            after = opening - sold - waste
            if after < ZERO or demand.effective != sold + outstanding:
                raise ValueError("Daily quantities do not reconcile")
            remaining = after
            days.append(
                DayResult(
                    day,
                    demand.whole,
                    demand.effective,
                    sold,
                    waste,
                    outstanding,
                    remaining,
                    opening,
                    received,
                )
            )
        by_batch: dict[UUID, BatchResult] = {}
        proposed_result = None
        checked_sold = checked_waste = checked_remaining = ZERO
        for row in balances:
            if row.batch.starting_quantity != row.sold + row.waste + row.remaining:
                raise ValueError("Batch quantities do not reconcile")
            checked_sold += row.sold
            checked_waste += row.waste
            checked_remaining += row.remaining
            if row.receipt is proposed and proposed is not None:
                proposed_result = batch_result(row)
            elif details and row.receipt is None:
                by_batch[row.batch.batch_id] = batch_result(row)
        total_effective = sum((day.effective_forecast_quantity for day in days), ZERO)
        total_sold = sum((day.projected_sold_quantity for day in days), ZERO)
        total_waste = sum((day.projected_expiry_waste_quantity for day in days), ZERO)
        total_unfulfilled = sum((day.unfulfilled_forecast_quantity for day in days), ZERO)
        total_received = sum((day.received_quantity for day in days), ZERO)
        future = non_expiring = ZERO
        for row in chain(queue.current, (stock for _, stock in queue.incoming)):
            if row.batch.expiry_date is None:
                non_expiring += row.remaining
            else:
                future += row.remaining
        if (
            starting + total_received != total_sold + total_waste + remaining
            or total_effective != total_sold + total_unfulfilled
            or remaining != future + non_expiring
            or total_sold != checked_sold
            or total_waste != checked_waste
            or remaining != checked_remaining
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
            total_received,
            proposed_result,
        )


def simulate(
    batches: Sequence[Batch],
    forecasts: Sequence[Demand],
    recorded_sales_today: Decimal,
    *,
    receipts: Sequence[Receipt] = (),
) -> Simulation:
    return run(prepare(batches, forecasts, recorded_sales_today, receipts), details=True)
