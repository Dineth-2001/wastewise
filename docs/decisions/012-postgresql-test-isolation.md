# ADR-012 Isolate PostgreSQL integration tests

## Status

Accepted and implemented.

## Context

Integration tests need actual PostgreSQL behavior and run schema changes. Development data needs protection.

## Alternatives considered

Reconstructed alternatives include shared development data, SQLite substitution and a dedicated PostgreSQL test database. This record does not assert that all alternatives were formally evaluated.

## Decision

Use a dedicated database and restricted owner role, explicit test settings, live identity and privilege assertions, and guarded Alembic execution.

## Rationale

Reconstructed from the project plan and current implementation. This exercises real SQL and schema behavior while denying the test role development CONNECT access.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Integration runs require provisioning. The development and test databases share a local server, and test configuration failures stop the suite.
