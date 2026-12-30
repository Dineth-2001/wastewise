# Architecture decision records

Accepted records document decisions already reflected in the implementation.
Rationale is reconstructed from the project plan and code where there is no
contemporaneous decision record.

| ADR | Decision | Status |
| --- | --- | --- |
| [ADR-001](001-fastapi.md) | Use FastAPI for the HTTP API | Accepted and implemented |
| [ADR-002](002-postgresql.md) | Use PostgreSQL for operational persistence | Accepted and implemented |
| [ADR-003](003-modular-monolith.md) | Keep a layered modular monolith | Accepted and implemented |
| [ADR-008](008-multi-tenant-relational-design.md) | Model organizations and stores in a shared relational schema | Accepted and implemented |
| [ADR-010](010-synchronous-sqlalchemy.md) | Use synchronous SQLAlchemy and Psycopg | Accepted and implemented |
| [ADR-011](011-docker-local-development.md) | Use Docker Compose for local PostgreSQL | Accepted and implemented |
| [ADR-012](012-postgresql-test-isolation.md) | Isolate PostgreSQL integration tests | Accepted and implemented |
| [ADR-013](013-composite-foreign-keys.md) | Enforce tenant consistency with composite foreign keys | Accepted and implemented |
| [ADR-014](014-decimal-values.md) | Use decimal values for money and quantities | Accepted and implemented |
| [ADR-015](015-alembic-migrations.md) | Use Alembic for schema changes | Accepted and implemented |
| [ADR-016](016-soft-deactivation.md) | Deactivate master data and restrict referenced deletion | Accepted and implemented |
| [ADR-017](017-stateful-authentication.md) | Database-backed authentication sessions and scoped grants | Accepted and implemented |
| [ADR-018](018-catalogue-write-serialization.md) | Serialize management writes within each organization | Accepted and implemented |
| [ADR-019](019-procurement-locking.md) | Coordinate procurement writes with catalogue lifecycle | Accepted and implemented |
| [ADR-020](020-inventory-receiving.md) | Receive submitted orders into batches and an append-only ledger | Accepted and implemented |
| [ADR-021](021-inventory-operations.md) | Extend inventory operations with immutable transition results and operational reads | Accepted |
| [ADR-022](022-sales-fefo.md) | Record sales and coordinate transactional FEFO through listing locks | Accepted |
| [ADR-023](023-waste-recording.md) | Record observed waste against an exact batch and ledger movement | Accepted |
| [ADR-024](024-operational-analytics.md) | Aggregate operational analytics in PostgreSQL with read-only snapshots | Accepted |
| [ADR-025](025-dataset-foundation.md) | Publish source-labelled analytical datasets as versioned local Parquet | Accepted |
| [ADR-026](026-operational-forecasting.md) | Forecast listing sales on demand using the independent ML inference package | Accepted |
| [ADR-027](027-expiry-waste-projection.md) | Simulate listing expiry waste using current batches and forecasts | Accepted |
| [ADR-028](028-advisory-replenishment.md) | Evaluate bounded supplier-aware replenishment on demand | Accepted |
| [ADR-029](029-advisory-discount-recommendations.md) | Recommend expiry-aware listing markdowns on demand | Accepted |
| [ADR-030](030-browser-authentication.md) | Use browser refresh cookies with bearer access | Accepted for backend |

Rationale in the ADRs is reconstructed from the project plan and implementation
where earlier records did not capture the discussion. Reserved identifiers remain
on the roadmap and do not record approval for those future decisions.

| Reserved ID | Subject |
| --- | --- |
| ADR-004 | Batch-level inventory |
| ADR-005 | Ledger and cached balance consistency |
| ADR-006 | FEFO allocation |
| ADR-007 | Pessimistic locking |
| ADR-009 | Operational vs ML data separation |
