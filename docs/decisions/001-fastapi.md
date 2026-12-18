# ADR-001 Use FastAPI for the HTTP API

## Status

Accepted and implemented.

## Context

The backend uses Python and needs typed validation and API documentation.

## Alternatives considered

Django and FastAPI are the alternatives named in the project plan. This record does not assert that all alternatives were formally evaluated.

## Decision

Use FastAPI with Pydantic at the HTTP boundary.

## Rationale

Reconstructed from the project plan and current implementation. Typed request and response contracts and generated OpenAPI fit a Python API that will support analytical features.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

FastAPI supplies HTTP infrastructure. Application modules own business workflows and permission semantics.
