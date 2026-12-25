# ADR-025 — Dataset foundation and source provenance

Use a separate Python 3.12 uv project with PyArrow and a local analytical
store. Retain PostgreSQL for live transactions. The local store publishes
canonical daily sales as versioned Parquet with strict JSON manifests,
quality reports and source lineage. The backend dependency lock, database
schema, permissions and APIs stay independent.

Store raw files unchanged and distinguish canonical interim datasets from
future processed features. Source origin describes the observations and
is independent of upstream calibration inputs. Version immutable datasets
and record artifact, recipe and logical fingerprints separately. Logical
content fingerprints survive changes in Parquet file boundaries and
compression. File digests protect stored integrity.

Validate incrementally, then publish a closed staging directory under an
exclusive per-version claim on the same local filesystem. Reuse equal
validated versions and fail closed on conflicts. A cooperating local
filesystem and separate environments keep the foundation small. A shared
registry, ingestion service or distributed store can be evaluated when a
workflow requires one.

MVP-BE-01 adds an inference-only backend dependency on the ML package and
continues to keep analytical data files local. Authorized M5 ingestion,
scale measurements, EDA, and advanced dataset preparation are deferred until
after the MVP. [Forecasting ADR](026-operational-forecasting.md) ·
[Dataset reference](../architecture/dataset-foundation.md)
