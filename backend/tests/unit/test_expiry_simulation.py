from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from random import Random
from uuid import UUID

import pytest

from app.services.expiry_simulation import Batch, Demand, simulate
from app.services.waste_projection import exposure_by_currency

START = date(2026, 3, 7)
RECEIVED = datetime(2026, 3, 1, tzinfo=UTC)


def batch(key: int, amount: str, expiry: int | None, received_offset: int = 0) -> Batch:
    return Batch(
        UUID(int=key),
        Decimal(amount),
        START + timedelta(days=expiry) if expiry is not None else None,
        RECEIVED + timedelta(seconds=received_offset),
    )


def demand(*values: str) -> list[Demand]:
    return [Demand(START + timedelta(days=day), Decimal(value)) for day, value in enumerate(values)]


def test_expected_fefo_sales_expiry_and_remaining() -> None:
    result = simulate(
        [batch(4, "2", None), batch(2, "6", 1), batch(3, "4", 5), batch(1, "5", 0)],
        demand("6", "4", "3"),
        Decimal(3),
    )
    assert [
        (
            day.effective_forecast_quantity,
            day.projected_sold_quantity,
            day.projected_expiry_waste_quantity,
            day.remaining_sellable_quantity,
        )
        for day in result.days
    ] == [tuple(map(Decimal, values)) for values in [(3, 3, 2, 12), (4, 4, 2, 6), (3, 3, 0, 3)]]
    assert result.starting_sellable_quantity == 17
    assert result.projected_sold_quantity == 10
    assert result.projected_expiry_waste_quantity == 4
    assert result.unfulfilled_forecast_quantity == 0
    assert result.remaining_future_expiry_quantity == 1
    assert result.remaining_non_expiring_quantity == 2
    assert [result.by_batch[UUID(int=key)].outcome for key in range(1, 5)] == [
        "expiry_evaluated",
        "expiry_evaluated",
        "unresolved_expiry",
        "remaining_non_expiring",
    ]


def test_ties_and_fully_consumed_future_expiry() -> None:
    result = simulate(
        [batch(1, "1", 8, 1), batch(3, "1", 8), batch(2, "1", 8), batch(4, "3", None)],
        demand("2.500"),
        Decimal(0),
    )
    assert [result.by_batch[UUID(int=key)].projected_sold_quantity for key in (2, 3, 1, 4)] == [
        Decimal(1),
        Decimal(1),
        Decimal("0.500"),
        Decimal(0),
    ]
    assert result.by_batch[UUID(int=2)].outcome == "consumed"
    assert result.remaining_future_expiry_quantity == Decimal("0.500")


def test_inclusive_final_expiry_and_unfulfilled_demand() -> None:
    result = simulate([batch(1, "2", 1), batch(2, "1", 0)], demand("0", "0.5"), Decimal(4))
    assert result.days[0].effective_forecast_quantity == 0
    assert [day.projected_expiry_waste_quantity for day in result.days] == [1, Decimal("1.5")]
    assert result.remaining_sellable_quantity == 0
    empty = simulate([], demand("1.5", "2"), Decimal(1))
    assert empty.unfulfilled_forecast_quantity == Decimal("2.5")
    assert empty.projected_sold_quantity == empty.projected_expiry_waste_quantity == 0


def test_normalizes_before_adjustment_and_exact_large_financial_products() -> None:
    with localcontext() as deliberately_small:
        deliberately_small.prec = 4
        result = simulate([batch(1, "99999999999.999", 0)], demand("1.2345"), Decimal("0.001"))
    assert result.days[0].whole_day_forecast_quantity == Decimal("1.235")
    assert result.projected_sold_quantity == Decimal("1.234")
    assert result.projected_expiry_waste_quantity == Decimal("99999999998.765")
    with localcontext() as context:
        context.prec = 400
        stock, cost = Decimal("99999999999.999"), Decimal("9999999999.9999")
        values = exposure_by_currency(
            [
                ("LKR", "documented", stock * cost),
                ("LKR", "documented", stock * cost),
                ("USD", "estimated", Decimal(0)),
            ]
        )
    assert values[0].model_dump(mode="json")["amount"] == "1999999999999960000000.0000"
    assert values[1].has_estimated_acquisition_cost
    assert values[1].amount == 0


@pytest.mark.parametrize("forecast", ["NaN", "Infinity", "-0.001", "1E309"])
def test_invalid_forecast_fails_closed(forecast: str) -> None:
    with pytest.raises(ValueError, match="Invalid forecast"):
        simulate([], demand(forecast), Decimal(0))


@pytest.mark.parametrize("sales", ["NaN", "-0.001", "0.0001"])
def test_invalid_recorded_sales_fail_closed(sales: str) -> None:
    with pytest.raises(ValueError, match="Invalid recorded sales"):
        simulate([], demand("1"), Decimal(sales))


def test_rejects_duplicate_expired_invalid_or_unordered_inputs() -> None:
    for batches in (
        [batch(1, "1", 1)] * 2,
        [batch(1, "1", -1)],
        [batch(1, "0", 0)],
        [batch(1, "0.0001", 0)],
    ):
        with pytest.raises(ValueError, match="Invalid sellable"):
            simulate(batches, demand("1"), Decimal(0))
    with pytest.raises(ValueError, match="Invalid forecast"):
        simulate([], [Demand(START, Decimal(0)), Demand(START, Decimal(1))], Decimal(0))


def test_generated_scenarios_reconcile_and_ignore_input_order() -> None:
    random = Random(2702)
    for _ in range(100):
        horizon = random.randint(1, 14)
        batches = [
            batch(
                key,
                str(Decimal(random.randint(1, 5000)).scaleb(-3)),
                random.choice([None, *range(horizon + 4)]),
                random.randrange(4),
            )
            for key in range(random.randrange(40))
        ]
        forecasts = demand(
            *(str(Decimal(random.randrange(6000)).scaleb(-3)) for _ in range(horizon))
        )
        actual = Decimal(random.randrange(6000)).scaleb(-3)
        result = simulate(batches, forecasts, actual)
        random.shuffle(batches)
        assert simulate(batches, forecasts, actual) == result
        remaining = sum((row.starting_quantity for row in batches), Decimal(0))
        for day in result.days:
            assert day.effective_forecast_quantity == (
                day.projected_sold_quantity + day.unfulfilled_forecast_quantity
            )
            remaining -= day.projected_sold_quantity + day.projected_expiry_waste_quantity
            assert day.remaining_sellable_quantity == remaining >= 0
        for row in batches:
            outcome = result.by_batch[row.batch_id]
            assert row.starting_quantity == (
                outcome.projected_sold_quantity
                + outcome.projected_expiry_waste_quantity
                + outcome.remaining_quantity
            )
