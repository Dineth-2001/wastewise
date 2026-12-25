# Local dataset storage

Use this directory as a local data root or choose another using an explicit
path or WASTEWISE_DATA_ROOT. The application uses PostgreSQL for operational
records. The ML component publishes analytical files separately.

| Directory | Contents |
| --- | --- |
| raw/ | Unmodified source files under source and release identifiers |
| interim/ | Validated, immutable dataset versions with Parquet, manifest.json, and quality.json |
| processed/ | Reserved for future derived datasets and features |
| .staging/ | Private candidate outputs per run |
| .locks/ | Exclusive publication claims per version |

These generated directories are ignored by Git. A custom root inside the
repository can require an additional local ignore. Keep source credentials out
of the repository, including outside these directories. Commit only original
small fixtures and sanitized examples under ml/tests/fixtures.

See the [fixture workflow](../ml/README.md) and
[dataset architecture](../docs/architecture/dataset-foundation.md) for
validation, licensing and recovery.
