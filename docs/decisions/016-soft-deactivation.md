# ADR-016 Deactivate master data and restrict referenced deletion

## Status

Accepted and implemented.

## Context

Catalog and organizational identities must remain available to related records when retired.

## Alternatives considered

Reconstructed alternatives include hard deletion, cascading deletion and an active flag with restrictive foreign keys. This record does not assert that all alternatives were formally evaluated.

## Decision

Retire master rows with is_active and use RESTRICT for updates and deletes of referenced keys. Membership records represent current assignments.

## Rationale

Reconstructed from the project plan and current implementation. Existing references and uniqueness survive retirement. Explicit grant removal reflects the current membership model.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Catalogue management accounts for inactive parents and preserves stored descendant flags on retirement. The database can delete unreferenced rows. Membership history needs a separate design if required. [Catalogue lifecycle](../architecture/catalogue-api.md#lifecycle-and-effective-availability)
