# ADR-011 Use Docker Compose for local PostgreSQL

## Status

Accepted and implemented.

## Context

Developers run the backend from Windows or Ubuntu WSL and need PostgreSQL 17 and persistent state.

## Alternatives considered

Reconstructed alternatives include a native PostgreSQL installation and Compose-managed PostgreSQL. This record does not assert that all alternatives were formally evaluated.

## Decision

Run local PostgreSQL in Docker Compose with a loopback port and a persistent named volume. Keep the host API the primary workflow.

## Rationale

Reconstructed from the project plan and current implementation. Compose makes version and volume configuration reproducible while letting developers use host tooling.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Windows and WSL use separate Python environments. The Compose API builds from
the repository root so it can install the sibling ML inference dependency.
[Forecasting ADR](026-operational-forecasting.md)
