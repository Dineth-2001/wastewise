# ADR-027 — Simulate forecast-based expiry waste on demand

## Status

Accepted for MVP-BE-02.

## Decision

The application projects one listing using an in-process, read-only snapshot.
It requires forecast, inventory, and sales read grants and uses one database
instant for authentication, catalogue, batch balances, historical costs,
forecast history, and current-day sales. The API calls the backend forecast
service with that same session.

A pure Decimal algorithm in the backend service layer allocates effective
forecast sales over the current sellable batches in FEFO order. Today's
estimate uses a recorded-sales adjustment. Residual stock expiring in the
window is classified after sales on the expiry date. Product and batch
results conserve quantity. Acquisition-cost exposure uses historical batch
cost and receipt currency, preserving cost provenance.

## Trade-offs

The read-only scenario supports explanation and model replacement without
requiring projection persistence or a separate trained model. The result
depends on recorded-sales coverage and the assumption of unchanged stock
and demand policies during the window. Batch detail pages each observe a
live snapshot. The 5,000-positive-batch limit prevents loading or simulating
an unbounded listing and preserves exact current snapshot aggregates for
overflow. Local guarded fixture plans support the existing indexes.

[Waste projection API](../architecture/waste-projection-api.md) ·
[Algorithm and metrics](../architecture/waste-projection-metrics.md) ·
[Forecasting ADR](026-operational-forecasting.md)
