# ADR-029 — Recommend expiry-aware listing markdowns on demand

## Decision

Use the store-scoped recorded-sales forecast and shared Decimal FEFO model
over seven local dates with no incoming stock. A fixed urgency policy
proposes a listing-wide markdown through today's local date boundary when
positive expiry waste is imminent. Protect recorded acquisition costs across
all sellable units in the current selling currency. Keep the advisory read
within one read-only repeatable-read snapshot.

Show the effect of unchanged demand and one analytical additional-sales
target. Distinguish acquisition-cost exposure, gross profit, and intervention
revenue break-even. Extra demand in the replay is a hypothetical input.

## Consequences

The current sale-line workflow can apply the price manually with its existing
permissions. The recommendation does not write prices, create promotions, or
estimate price response. Historical currency differences can block the price.
The workload is bounded by the existing positive-stock cap and two FEFO runs.
No persistence, migration, or dependency change is required.

[API](../architecture/discount-recommendation-api.md) ·
[Policy and metrics](../architecture/discount-policy.md)
