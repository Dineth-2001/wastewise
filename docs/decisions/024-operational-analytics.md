# ADR-024 — Aggregate operational analytics in PostgreSQL

## Decision

Use scoped SQLAlchemy queries and PostgreSQL NUMERIC aggregation over sales,
sale items, allocations, confirmed waste and current inventory. Aggregate sale
headers, items and allocations at their own grains before combining results.
Read stock using shared inventory eligibility and receipt currency. Product
ranking uses an unrounded selected-currency sum and a stable UUID tie-breaker.
Application responses assemble bounded aggregates and round at serialization.

A report starts a transaction-local REPEATABLE READ, READ ONLY transaction
before authentication queries establish their snapshot. Authorization, event
aggregates, ranking, and inventory then see one committed view. The reference
instant comes from PostgreSQL. The request session rolls back and releases
the pooled connection even on failure. Existing transactional routes keep
READ COMMITTED. Subsequent requests reauthenticate and can see newly
committed revocations, while in-flight reports retain their original snapshot.

Store reports use database timezone rules for exact calendar membership and
an indexed UTC envelope for event timestamp scans. Organization totals use
UTC. History preserves event prices, costs and timestamps while product labels
come from the current catalogue.

## Consequences

Six reports reuse existing tables and indexes. Ranges, bucket counts and
product pages are bounded. Fact scan and grouping work can still grow with
transaction volume and listing count. Statement timeouts remain in effect.
Representative local PostgreSQL plans characterize fixture behavior and are
not production benchmarks. The reports require no additional schema objects
or dependencies. Source-labelled historical ingestion and ML data preparation
belong to Milestone 7.2. [Analytics API](../architecture/analytics-api.md) ·
[Metric definitions](../architecture/analytics-metrics.md)
