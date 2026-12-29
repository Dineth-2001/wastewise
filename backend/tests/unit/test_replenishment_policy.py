from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from random import Random
from uuid import UUID

import pytest

from app.services.expiry_simulation import Batch, Demand, Receipt, prepare, run
from app.services.replenishment_policy import (
    IncomingLine,
    InventoryPolicy,
    SupplierTerms,
    assess,
    assumed_expiry,
    candidate_quantities,
    review_signals,
    schedule,
)

DAY = date(2026, 12, 28)
REFERENCE = datetime(2026, 12, 28, 12, tzinfo=UTC)
CONFIG = InventoryPolicy("each", Decimal(4), Decimal(2), None, False, None)


def vendor(lead: int, key: int = 1, minimum: str = "1", step: str = "1") -> SupplierTerms:
    return SupplierTerms(
        UUID(int=key),
        f"Supplier {key}",
        UUID(int=100 + key),
        lead,
        Decimal(minimum),
        Decimal(step),
        Decimal("1.2345"),
    )


def sku(quantity: str, expiry: int | None = None) -> Batch:
    return Batch(
        UUID(int=1),
        Decimal(quantity),
        DAY + timedelta(days=expiry) if expiry is not None else None,
        REFERENCE,
    )


def forecasts(*values: int) -> list[Demand]:
    return [
        Demand(DAY + timedelta(days=i), Decimal(value))
        for i, value in enumerate((*values, *(0 for _ in range(14 - len(values)))))
    ]


def test_long_lead_order_now_despite_clear_review_window() -> None:
    prepared = prepare([sku("10")], forecasts(1, 1, 1, 4, 5, 2, 2), Decimal(0))
    baseline = run(prepared)
    assert review_signals(baseline, CONFIG) == []
    decision = assess(prepared, baseline, CONFIG, [vendor(4)])
    assert decision.decision == "recommended"
    assert decision.selected is not None and decision.selected.outcomes is not None
    assert decision.selected.delivery_date == DAY + timedelta(days=4)
    assert decision.selected.quantity == Decimal(8)
    assert decision.selected.raw_requirement == Decimal(8)
    assert decision.selected.outcomes.coverage_unfulfilled == 0
    assert decision.selected.outcomes.coverage_ending_sellable == 2


def test_threshold_with_scheduled_supply_and_zero_requirement() -> None:
    supply = Receipt("scheduled", UUID(int=1), DAY, Decimal(20), None)
    prepared = prepare([sku("3")], forecasts(4, 4, 4), Decimal(0), [supply])
    baseline = run(prepared)
    assert review_signals(baseline, CONFIG) == ["current_at_or_below_reorder_point"]
    for suppliers in ([], [vendor(4)], [vendor(2**31 - 1)]):
        result = assess(prepared, baseline, CONFIG, suppliers)
        assert result.decision == "no_order_required" and result.simulations == 1


def test_uncovered_shortage_versus_no_supplier_and_zero_raw_target() -> None:
    prepared = prepare([], forecasts(2, 1), Decimal(0))
    baseline = run(prepared)
    no_reserve = replace(CONFIG, safety_stock=Decimal(0))
    assert assess(prepared, baseline, no_reserve, []).decision == "no_feasible_supplier"
    zero = assess(prepared, baseline, no_reserve, [vendor(4)])
    assert zero.decision is None
    assert zero.reasons == ("insufficient_planning_coverage",)
    assert zero.alternatives[0].raw_requirement == 0
    result = assess(
        prepared, baseline, CONFIG, [vendor(11), vendor(12, 2), vendor(14, 3), vendor(2**31 - 1, 4)]
    )
    assert result.selected is not None
    assert result.selected.delivery_date == DAY + timedelta(days=11)
    assert (
        result.selected.outcomes is not None
        and result.selected.outcomes.pre_delivery_unfulfilled == 3
    )
    assert {row.reasons[0] for row in result.alternatives} == {
        "insufficient_post_delivery_coverage",
        "arrival_outside_forecast",
    }


def test_headroom_after_same_day_receipts_and_partial_improvement() -> None:
    receipt = Receipt("scheduled", UUID(int=1), DAY, Decimal(2), None)
    prepared = prepare([sku("1")], forecasts(12, 1, 1), Decimal(2), [receipt])
    baseline = run(prepared)
    limited = replace(CONFIG, max_stock=Decimal(7))
    result = assess(prepared, baseline, limited, [vendor(0, minimum="2", step="2")])
    assert result.decision == "required_constrained"
    assert result.selected is not None and result.selected.outcomes is not None
    assert result.selected.quantity == 4
    assert result.selected.arrival_sellable == 3 and result.selected.arrival_headroom == 4
    assert result.selected.outcomes.coverage_unfulfilled == 5
    assert "same_day_arrival_before_remaining_sales_assumed" in result.selected.warnings
    blocked = assess(prepared, baseline, limited, [vendor(0, minimum="5", step="2")])
    assert blocked.reasons == ("no_valid_increment_within_arrival_headroom",)


def test_policy_candidate_rounding_dedup_and_safety_only_quantum() -> None:
    terms = vendor(0, minimum="1.100", step="0.250")
    assert candidate_quantities(Decimal(3), Decimal("1.260"), terms, "kg", Decimal("2.600")) == (
        Decimal("2.500"),
        Decimal("1.500"),
        Decimal("1.250"),
    )
    assert candidate_quantities(
        Decimal(3), Decimal(2), vendor(0, step="2"), "each", Decimal(3)
    ) == (Decimal(2),)
    assert not candidate_quantities(Decimal("1.1"), Decimal(0), vendor(0, step="3"), "each", None)
    assert candidate_quantities(Decimal("1.1"), Decimal(0), vendor(0), "each", None) == (
        Decimal(2),
        Decimal(1),
    )


def test_shelf_life_exclusions_expiry_guard_and_unresolved_stock() -> None:
    unknown = replace(CONFIG, perishable=True)
    lines = [
        IncomingLine(UUID(int=index), delivery, Decimal(2), "LKR")
        for index, delivery in enumerate(
            (None, DAY - timedelta(days=1), DAY + timedelta(days=14), DAY)
        )
    ]
    receipts, excluded, _ = schedule(lines, DAY, unknown)
    assert not receipts
    assert {row.reason for row in excluded} == {
        "undated",
        "overdue",
        "beyond_horizon",
        "shelf_life_unknown",
    }
    assert sum((row.quantity for row in excluded), Decimal(0)) == 8
    prepared = prepare([], forecasts(1, 5), Decimal(0))
    baseline = run(prepared)
    assert assess(prepared, baseline, unknown, [vendor(0)]).reasons == ("shelf_life_unknown",)
    short = replace(unknown, default_shelf_life_days=1)
    assert assess(prepared, baseline, short, [vendor(0, minimum="2")]).reasons == (
        "strict_waste_guard",
    )
    assert assess(prepared, baseline, short, [vendor(0)]).decision == "required_constrained"
    long = replace(unknown, default_shelf_life_days=2**31 - 1)
    assert assumed_expiry(DAY, long) == (date.max, True)
    selected = assess(prepared, baseline, long, [vendor(0)]).selected
    assert selected is not None and selected.outcomes is not None
    assert selected.assumed_expiry_date is None
    assert selected.outcomes.unresolved_new_dated_stock == 2


def test_namespace_and_same_day_order_nonempty_baseline() -> None:
    existing = sku("1", 1)
    dated = DAY + timedelta(days=1)
    scheduled = Receipt("scheduled", UUID(int=1), dated, Decimal(2), dated)
    proposed = Receipt("proposed", UUID(int=1), dated, Decimal(4), dated)
    prepared = prepare([existing], forecasts(0, 3), Decimal(0), [scheduled])
    result = run(prepared, proposed=proposed, details=True)
    assert result.days[0].remaining_sellable_quantity == 1
    assert result.days[1].opening_sellable_quantity == 7
    assert result.by_batch[UUID(int=1)].projected_sold_quantity == 1
    assert (
        result.proposed_batch is not None
        and result.proposed_batch.projected_expiry_waste_quantity == 4
    )
    assert run(prepared).projected_expiry_waste_quantity == 0
    with pytest.raises(ValueError, match="identity"):
        prepare([existing], forecasts(1), Decimal(0), [scheduled, scheduled])


def test_ranking_is_stable_and_uses_unrounded_cost() -> None:
    prepared = prepare([], forecasts(4, 4, 4), Decimal(0))
    baseline = run(prepared)
    low = replace(vendor(0, 2), unit_cost=Decimal("1.2344"))
    expensive = vendor(0, 1)
    same = replace(low, supplier_id=UUID(int=3), supplier_term_id=UUID(int=103))
    result = assess(prepared, baseline, CONFIG, [expensive, same, low])
    assert result == assess(prepared, baseline, CONFIG, [low, same, expensive])
    assert result.selected is not None
    assert result.selected.terms == low
    assert result.selected.estimated_total == Decimal("17.2816")
    assert [row.terms for row in result.alternatives] == [same, expensive]


def test_generated_arrivals_conserve_and_never_enter_before_their_date() -> None:
    random = Random(2803)
    for _ in range(75):
        daily = forecasts(*(random.randrange(12) for _ in range(14)))
        receipts = [
            Receipt(
                "scheduled",
                UUID(int=key),
                DAY + timedelta(days=arrival),
                Decimal(random.randrange(1, 100)).scaleb(-1),
                DAY + timedelta(days=arrival + random.randrange(4)),
            )
            for key, arrival in enumerate(random.randrange(14) for _ in range(random.randrange(15)))
        ]
        starts = Decimal(random.randrange(1, 10))
        prepared = prepare([sku(str(starts))], daily, Decimal(0), receipts)
        result = run(prepared)
        prior = starts
        for day in result.days:
            arrived = sum((r.quantity for r in receipts if r.arrival == day.local_date), Decimal(0))
            assert day.opening_sellable_quantity == prior + arrived
            assert (
                day.effective_forecast_quantity
                == day.projected_sold_quantity + day.unfulfilled_forecast_quantity
            )
            prior += arrived - day.projected_sold_quantity - day.projected_expiry_waste_quantity
            assert prior == day.remaining_sellable_quantity
        assert starts + result.received_quantity == (
            result.projected_sold_quantity + result.projected_expiry_waste_quantity + prior
        )
