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

Milestone 7.2.2 handles authorized M5 ingestion, representative scale
measurements and EDA. Milestone 7.2.3 handles forecasting dataset
preparation and temporal validation. [Dataset reference](../architecture/dataset-foundation.md)
