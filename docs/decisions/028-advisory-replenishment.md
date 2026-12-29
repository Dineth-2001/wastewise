# ADR-028 — Evaluate bounded order-now replenishment

## Decision

Use one store-scoped advisory read over a repeatable-read snapshot.
Combine the existing sales forecast, current sellable batches and
eligible outstanding receipts using the shared Decimal FEFO simulator.
Evaluate supplier-specific order quantities over fixed 14-day forecasts
and three-day delivery coverage. Existing procurement grants, historical
receipt inputs and current order-term validation define the boundaries.

## Consequences

The recommendation accounts for supplier lead time even before review
urgency is visible. Decisions remain bounded to one listing and one
hypothetical new supplier order. Quantity, arrival stock, and strict
expiry checks can constrain an otherwise useful order. Expected arrival,
shelf life and recorded-sales completeness remain uncertain. No schema,
dependency or order execution changes are required.

[Policy and metrics](../architecture/replenishment-policy.md) ·
[API contract](../architecture/replenishment-api.md) ·
[Waste projection ADR](027-expiry-waste-projection.md)
