# ADR-013 Enforce tenant consistency with composite foreign keys

## Status

Accepted and implemented.

## Context

IDs are UUIDs, but independent references to a store, category, product or membership would allow inconsistent tenant combinations.

## Alternatives considered

The plan allows composite constraints or transactional service checks where database enforcement is impractical. This record does not assert that all alternatives were formally evaluated.

## Decision

Carry organization IDs into dependent rows and reference tenant-scoped unique keys through composite FKs.

## Rationale

Reconstructed from the project plan and current implementation. PostgreSQL can reject mismatched references from every writer and check that a store member also belongs to its organization.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Supporting unique keys and indexes consume space. Future policies still need scoped reads and writes.
