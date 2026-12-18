# ADR-015 Use Alembic for schema changes

## Status

Accepted and implemented.

## Context

The project needs reproducible development and test schemas and controlled upgrades.

## Alternatives considered

Reconstructed alternatives include startup metadata creation, manual DDL and versioned migrations. This record does not assert that all alternatives were formally evaluated.

## Decision

Apply reviewed Alembic revisions explicitly, discover models through shared metadata and verify round trips through guarded test connections.

## Rationale

Reconstructed from the project plan and current implementation. Versioned transitions make schema history reviewable and testable.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Applied revisions are immutable. Autogenerate needs review, including checks it does not compare. Production migration approval and backup workflow remain open.
