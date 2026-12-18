# ADR-008 Model organizations and stores in a shared relational schema

## Status

Accepted and implemented.

## Context

Users may belong to several organizations and stores. A store grant must depend on membership in the store's organization.

## Alternatives considered

Reconstructed design alternatives include separate schemas or databases per tenant and shared tables with explicit tenant keys. This record does not assert that all alternatives were formally evaluated.

## Decision

Use shared foundation tables with organization/store ownership and separate scope-specific membership records.

## Rationale

Reconstructed from the project plan and current implementation. Explicit keys model multi-organization access and preserve a single migration path. Membership PKs prevent duplicate assignments.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Queries must scope access explicitly. The implemented authorization policy grants the `member` role `org.read` and `org.catalog.read`. Organization membership alone grants no individual store access. Store access requires an explicit store grant or the owning organization administrator's override. See the authoritative [permission matrix](../architecture/authentication.md#exact-permission-grants).
