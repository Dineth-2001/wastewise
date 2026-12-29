from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from random import Random
from re import DOTALL, findall
from typing import cast
from uuid import UUID

import pytest
from pydantic import TypeAdapter

from app.schemas.discount_recommendation import DiscountResponse
from app.services import discount_policy as policy
from app.services.expiry_simulation import Batch, Demand, PreparedSimulation, prepare, run

TODAY = date(2026, 12, 29)
RECEIVED = datetime(2026, 12, 28, tzinfo=UTC)


def inventory(
    dated: list[tuple[str, int | None]], demand: list[str], recorded: str = "0"
) -> PreparedSimulation:
    return prepare(
        [
            Batch(
                UUID(int=i),
                Decimal(q),
                TODAY + timedelta(days=offset) if offset is not None else None,
                RECEIVED,
            )
            for i, (q, offset) in enumerate(dated, 1)
        ],
        [
            Demand(TODAY + timedelta(days=i), Decimal(demand[i] if i < len(demand) else 0))
            for i in range(7)
        ],
        Decimal(recorded),
    )


def prices(stock: PreparedSimulation, cost: str = "4") -> dict[UUID, policy.Cost]:
    return {b.batch_id: policy.Cost("LKR", Decimal(cost), "documented") for b in stock.batches}


@pytest.mark.parametrize(
    ("offset", "tier", "decision"),
    [
        (0, 30, "recommended"),
        (1, 20, "recommended"),
        (2, 10, "recommended"),
        (3, 10, "recommended"),
        (4, None, "monitor"),
        (6, None, "monitor"),
        (7, None, "no_discount_required"),
    ],
)
def test_urgency_and_horizon(offset: int, tier: int | None, decision: str) -> None:
    stock = inventory([("5", offset)], ["0"])
    result = policy.assess(stock, prices(stock), Decimal(10), "LKR", "each")
    assert result.decision == decision
    assert result.pricing.tier_percent == tier
    assert result.metrics.ending_dated == (5 if offset == 7 else 0)
    if result.markdown:
        assert result.markdown.target.percent_of_remaining_forecast is None
        assert result.markdown.revenue_break_even_today.total == 0


def test_empty_and_natural_sell_through() -> None:
    empty = policy.assess(inventory([], ["1"]), {}, Decimal(10), "LKR", "each")
    assert (empty.reason, empty.pricing.floor_status, empty.pricing.cost_floor) == (
        "no_sellable_stock",
        "no_sellable_stock",
        None,
    )
    assert empty.metrics.unfulfilled == 1 and empty.metrics.cogs == 0
    stock = inventory([("5", 1)], ["2", "3"])
    result = policy.assess(stock, prices(stock), Decimal(10), "LKR", "each")
    assert result.reason == "no_projected_expiry_waste" and result.metrics.sold == 5


def test_financial_example_and_listing_wide_price() -> None:
    # The second, undated batch is also included in the floor and in COGS.
    stock = inventory([("10", 0), ("8", None)], ["8", "3", "2", "1", "1", "1", "1"], "2")
    costs = prices(stock)
    costs[UUID(int=2)] = policy.Cost("LKR", Decimal(6), "purchase_order")
    result = policy.assess(stock, costs, Decimal(10), "LKR", "each")
    assert result.pricing.cost_floor == 6
    assert (
        result.metrics.sold_today,
        result.metrics.sold,
        result.metrics.revenue,
        result.metrics.cogs,
    ) == (Decimal(6), Decimal(14), Decimal(140), Decimal(72))
    markdown = result.markdown
    assert markdown is not None
    assert (
        markdown.unit_price,
        markdown.target.additional_sales_today,
        markdown.baseline_revenue_sacrifice,
    ) == (Decimal(7), Decimal(4), Decimal(18))
    assert markdown.revenue_break_even_today == policy.BreakEven(
        Decimal("8.572"), Decimal("2.572"), Decimal(9), Decimal(3), True
    )
    unchanged, target = markdown.scenarios
    assert (unchanged.metrics.revenue, unchanged.metrics.gross_profit, unchanged.expiry_waste) == (
        Decimal(122),
        Decimal(50),
        Decimal(4),
    )
    assert (target.metrics.revenue, target.metrics.gross_profit, target.expiry_waste) == (
        Decimal(150),
        Decimal(62),
        Decimal(0),
    )
    assert (
        target.additional_demand_today,
        target.additional_fulfilled_sales_today,
        target.net_additional_fulfilled_sales,
        target.avoided_projected_expiry_waste,
    ) == (Decimal(4),) * 4
    earlier = inventory([("2", 0), ("10", 1)], ["5", "2"])
    later = policy.assess(earlier, prices(earlier), Decimal(10), "LKR", "each")
    assert later.markdown is not None
    # All five sales today are repriced, including three units from tomorrow's batch.
    assert later.markdown.scenarios[0].metrics.revenue == 60


def test_analytical_target_deadline_and_infeasible_break_even() -> None:
    stock = inventory([("5", 0), ("5", 1)], ["4.750", "2"])
    result = policy.assess(stock, prices(stock), Decimal(10), "LKR", "each")
    assert result.markdown is not None
    assert result.markdown.target.sell_by_date_inclusive == TODAY
    assert result.markdown.target.additional_sales_today == Decimal(".250")
    assert result.markdown.target.operational_additional_sales_today == 1
    target = result.markdown.scenarios[1]
    assert target.additional_demand_today == Decimal(".250")
    assert target.avoided_projected_expiry_waste == Decimal(".250")
    assert target.expiry_waste == 3
    assert result.markdown.revenue_break_even_today.additional == Decimal("2.036")
    assert result.markdown.revenue_break_even_today.operational_additional == 3
    no_capacity = inventory([("5", 0)], ["4.750"])
    result = policy.assess(no_capacity, prices(no_capacity), Decimal(10), "LKR", "each")
    assert result.markdown is not None
    assert not result.markdown.revenue_break_even_today.inventory_feasible
    assert result.markdown.revenue_break_even_today.operational_total == 7


def test_scenario_deltas_distinguish_advanced_and_unfulfilled_sales() -> None:
    # Independently exercise the shared comparison with more demand than the target policy adds.
    stock = inventory([("2", 0), ("5", 1)], ["0", "5"])
    costs = prices(stock)
    baseline = run(stock, details=True)
    advance = replace(
        stock, demands=(replace(stock.demands[0], effective=Decimal(9)), *stock.demands[1:])
    )
    result = run(advance, details=True)
    pricing = policy.Pricing(
        "LKR", Decimal(10), "comparable", Decimal(4), ("documented",), Decimal(30)
    )
    case = policy.compare("required_sales_target", result, baseline, pricing, Decimal(7), costs)
    assert (
        case.additional_demand_today,
        case.additional_fulfilled_sales_today,
        case.net_additional_fulfilled_sales,
        case.avoided_projected_expiry_waste,
        case.expiry_waste,
    ) == (Decimal(9), Decimal(7), Decimal(2), Decimal(2), Decimal(0))


@pytest.mark.parametrize(
    ("price", "cost", "currency", "reason", "recommendation"),
    [
        ("0", "11", "USD", "zero_list_price", None),
        ("10", "11", "USD", "incompatible_acquisition_currency", None),
        ("10", "11", "LKR", "list_price_below_cost", None),
        ("10", "9.5001", "LKR", "markdown_below_minimum", None),
        ("10", "9.5000", "LKR", "urgent_projected_expiry", "9.5000"),
        ("0.0003", "0", "LKR", "markdown_below_minimum", None),
        ("0.0004", "0", "LKR", "urgent_projected_expiry", "0.0003"),
        ("9999999999.9999", "0", "LKR", "urgent_projected_expiry", "7000000000.0000"),
    ],
)
def test_price_policy(
    price: str, cost: str, currency: str, reason: str, recommendation: str | None
) -> None:
    stock = inventory([("99999999999.999", 0), ("99999999999.999", None)], ["1.5"])
    costs = prices(stock, cost)
    costs[UUID(int=2)] = policy.Cost(currency, Decimal(cost), "estimated")
    result = policy.assess(stock, costs, Decimal(price), "LKR", "kg")
    assert result.reason == reason
    assert "estimated_acquisition_cost" in result.warnings
    assert (result.metrics.cogs is None) == (currency != "LKR")
    if recommendation:
        assert result.markdown is not None and result.markdown.unit_price == Decimal(recommendation)
        assert ("price_floor_applied" in result.warnings) == (cost == "9.5000")
    else:
        assert result.markdown is None


def test_failed_replay_is_not_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    stock = inventory([("5", 0)], ["1"])
    unchanged = run(stock, details=True)
    monkeypatch.setattr(policy, "run", lambda *_args, **_kwargs: unchanged)
    with pytest.raises(ValueError, match="expiry deadline"):
        policy.assess(stock, prices(stock), Decimal(10), "LKR", "each")


def test_generated_targets_clear_deadline_and_conserve() -> None:
    rng = Random(204)
    for _ in range(100):
        stock = inventory(
            [(str(rng.randint(1, 10)), rng.choice([None, *range(9)])) for _ in range(10)],
            [str(rng.randint(0, 7)) for _ in range(7)],
        )
        result = policy.assess(stock, prices(stock), Decimal(10), "LKR", "each")
        if result.markdown is not None:
            for scenario in result.markdown.scenarios:
                assert (
                    stock.starting_quantity
                    == scenario.metrics.sold
                    + scenario.expiry_waste
                    + scenario.metrics.ending_sellable
                )
                assert (
                    scenario.metrics.effective_demand
                    == scenario.metrics.sold + scenario.metrics.unfulfilled
                )


def test_documented_discount_responses() -> None:
    doc = Path(__file__).resolve().parents[3] / "docs/architecture/discount-recommendation-api.md"
    examples = findall(r"```json\n(.*?)\n```", doc.read_text(encoding="utf-8"), flags=DOTALL)
    adapter = TypeAdapter(cast(type[DiscountResponse], DiscountResponse))
    responses = [adapter.validate_json(example) for example in examples]
    assert [(row.status, row.decision, row.reason) for row in responses] == [
        ("available", "recommended", "urgent_projected_expiry"),
        ("available", "no_discount_required", "no_projected_expiry_waste"),
        ("available", "financially_constrained", "markdown_below_minimum"),
        ("available", "monitor", "expiry_outside_intervention_trigger"),
        ("unavailable", None, "incomplete_history"),
        ("unavailable", None, "inventory_scope_too_large"),
    ]
    for row in responses:
        assert row.assessment.end_date_exclusive - row.assessment.start_date == timedelta(days=7)
        if row.status == "available":
            assert (
                row.inventory.sellable
                == row.baseline.sold + row.risk.quantity + row.baseline.ending_sellable
            )
            assert row.baseline.effective_demand == row.baseline.sold + row.baseline.unfulfilled
            assert row.baseline.revenue == row.baseline.sold * row.pricing.list_price
            assert row.baseline.cogs is not None
            assert row.baseline.gross_profit == row.baseline.revenue - row.baseline.cogs
            if row.decision == "financially_constrained":
                assert row.pricing.cost_floor == Decimal("9.8000")
                assert row.baseline.cogs == Decimal("102.4000")
            if row.decision == "monitor":
                assert row.risk.first_expiry_date == row.assessment.start_date + timedelta(days=4)
                assert row.risk.quantity == 4 and row.baseline.cogs == 52
            if row.recommendation:
                advice = row.recommendation
                assert advice.intervention.start_at == row.reference_at
                assert (
                    advice.intervention.end_date_exclusive
                    == row.assessment.start_date + timedelta(days=1)
                )
                for case in advice.scenarios:
                    assert case.effective_demand == case.sold + case.unfulfilled
                    assert (
                        row.inventory.sellable
                        == case.sold + case.expiry_waste + case.ending_sellable
                    )
                    assert (
                        case.revenue
                        == case.sold_today * advice.unit_price
                        + (case.sold - case.sold_today) * row.pricing.list_price
                    )
                    assert case.cogs is not None and case.gross_profit == case.revenue - case.cogs
                zero, target = advice.scenarios
                assert zero.revenue == row.baseline.revenue - advice.baseline_revenue_sacrifice
                assert row.risk.first_expiry_date == advice.target.sell_by_date_inclusive
                assert advice.target.additional_sales_today == target.additional_demand_today == 4
                assert advice.revenue_break_even_today.total == Decimal("8.572")
                assert advice.revenue_break_even_today.operational_total == 9
                assert advice.revenue_break_even_today.inventory_feasible
                assert target.expiry_waste == 0 and target.avoided_projected_expiry_waste == 4
        elif row.reason == "inventory_scope_too_large":
            assert row.forecast is None and row.inventory.positive_batches == 5001
