# ADR-026 — Compute operational sales forecasts in process

## Status

Accepted for MVP-BE-01.

## Decision

The backend depends on the local `wastewise-ml` project via uv. Each project has
its own lock. The inference package is standard-library-only. Dataset and
exploration dependencies are opt-in. The API image installs the local package
non-editably from repository-root context.

Compute a forecast on demand using the public `ForecastService`. Its default
Seasonal Naive model uses a seven-day period. Model injection uses the existing
`Forecaster` protocol. The reusable backend service assembles authorized
operational sales history and destination metadata. PostgreSQL groups sale
items at the listing and local-day grain inside one read-only, repeatable-read
snapshot. The database evaluates the scoped timestamp window once before
joining item quantities. No allocations participate in the aggregation.

The seven completed dates must each have recorded sales. Capture completeness
remains unknown and empty dates are unknown. The listing's latest update is a
conservative lifecycle cutoff until a use case justifies activation history.
The API uses the previous local date as origin and returns whole-day estimates
starting on the current local date.

## Trade-offs

On-demand computation avoids forecast storage, a serving process and scheduled
jobs. Existing indexes support the bounded query. Typical product history
depth and store traffic affect query cost. Sparse listings and recent catalogue
edits reduce availability. Explicit coverage metadata would require a trusted
producer before it could make zero-sales days distinguishable from missing
data. Synthetic model evaluation establishes baseline behavior under simulated
weekly seasonality. Stockouts and partial capture can limit operational accuracy.

See the [API contract](../architecture/forecasts-api.md), [dataset provenance
ADR](025-dataset-foundation.md), and [analytical read snapshot
ADR](024-operational-analytics.md).
