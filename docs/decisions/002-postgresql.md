# ADR-002 Use PostgreSQL for operational persistence

## Status

Accepted and implemented.

## Context

The operational model has tenant, store, catalog and membership relationships. Future inventory writes span several rows.

## Alternatives considered

PostgreSQL and MongoDB are the alternatives named in the project plan. This record does not assert that all alternatives were formally evaluated.

## Decision

Use PostgreSQL as the operational database.

## Rationale

Reconstructed from the project plan and current implementation. Relational constraints and transactions directly support tenant consistency and atomic writes. PostgreSQL also supplies exact numeric types.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Schema changes need reviewed migrations. Applications must manage query paths, indexes and transaction boundaries.
