# ADR-010 Use synchronous SQLAlchemy and Psycopg

## Status

Accepted and implemented.

## Context

The API needs request-scoped persistence with explicit transaction ownership.

## Alternatives considered

Synchronous sessions and asynchronous sessions are the alternatives inferred from the selected stack. This record does not assert that all alternatives were formally evaluated.

## Decision

Use SQLAlchemy 2 synchronous sessions and Psycopg 3 with synchronous FastAPI handlers for blocking database operations.

## Rationale

Reconstructed from the project plan and current implementation. A synchronous unit of work makes boundaries and connection lifetimes straightforward. FastAPI runs blocking handlers in a worker pool.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Slow database calls occupy worker capacity. Pool, statement and connect timeouts bound distinct waits.
