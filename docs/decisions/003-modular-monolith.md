# ADR-003 Keep a layered modular monolith

## Status

Accepted and implemented.

## Context

HTTP and transactional features share a backend and database. Long-running analytical work is planned.

## Alternatives considered

The project plan compares a modular monolith with microservices. This record does not assert that all alternatives were formally evaluated.

## Decision

Use one deployable backend with in-process module boundaries. Treat background scheduling as a future extension.

## Rationale

Reconstructed from the project plan and current implementation. Shared deployment and transaction boundaries reduce coordination overhead. Layer boundaries keep responsibilities explicit.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Modules share release cadence and runtime resources. Future workload isolation needs deliberate design.
