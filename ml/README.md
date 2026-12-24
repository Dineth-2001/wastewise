# WasteWise dataset foundation

The standalone ML package validates and publishes local interim daily sales
datasets from ordered input records. It uses PyArrow for typed Parquet,
standard-library dataclasses and hashing for metadata, and its own uv
environment. The [dataset architecture](../docs/architecture/dataset-foundation.md)
defines the contract and recovery procedure.

## Setup and fixture workflow

Run from the repository root in Windows PowerShell, or run the same uv
commands from a WSL shell using a separate Linux environment. Use Python 3.12 and uv 0.10.x.

```text
uv sync --project ml --locked --python 3.12
uv run --project ml --locked python ml/example.py --data-root data
uv run --project ml --locked python ml/example.py --data-root data
```

The example validates and publishes four original, synthetic observations,
opens the final version, verifies its manifest and artifacts, and reads the
Parquet batches. The second run prints Reused and the same fingerprint
while the fixture, transformation files, and ML lock match. If developing
changes to the example, use a fresh root to keep the earlier example version.
The command reads the checked-in fixture and requires no database, credentials,
or downloads after the environment is installed.

Use an explicit path or set WASTEWISE_DATA_ROOT for local runs. Relative
paths resolve from the invoking directory. Use distinct native Windows and
WSL copies of .venv. One option is to set UV_PROJECT_ENVIRONMENT to a dedicated
Linux directory in WSL, for example with
`export UV_PROJECT_ENVIRONMENT="$HOME/.cache/wastewise-ml-venv"`.

Quality checks run from ml/ so test discovery and formatting stay within
this component.

```text
uv lock --check
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
```

For the baseline forecasting exploration, select the Python kernel from the
ML virtual environment and run the cells in
[`03_baseline_forecasting.py`](exploration/03_baseline_forecasting.py). The
kernel imports the installed `wastewise_ml.forecasting` package. Set
`PROJECT_ROOT` in the exploration to your checkout if it differs from the
default, and publish the synthetic dataset before running the dataset cell.

PyArrow is the sole direct runtime dependency. uv_build installs the
src package. Pytest, Ruff and mypy are development tools. The package has
no database client. M5 ingestion and EDA belong to 7.2.2. Forecasting dataset
preparation belongs to 7.2.3.
