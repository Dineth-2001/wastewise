# ADR-014 Use decimal values for money and quantities

## Status

Accepted and implemented.

## Context

Prices and quantities must retain defined precision across Python and PostgreSQL.

## Alternatives considered

Reconstructed alternatives include binary floating point, scaled integers and fixed-precision decimals. This record does not assert that all alternatives were formally evaluated.

## Decision

Use Python Decimal with NUMERIC(14,4) for money and NUMERIC(14,3) for quantities. Store listing fields enforce nonnegative finite values and threshold consistency.

## Rationale

Reconstructed from the project plan and current implementation. The type preserves base-ten precision and allows fractional units with explicit storage scale.
[Project plan](../architecture/WasteWise_AI_Project_Plan_Updated.md)

## Consequences and trade-offs

Writers must handle the permitted scale. Packaging conversions and whole-unit rules belong to future workflows.
