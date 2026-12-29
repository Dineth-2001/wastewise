# WasteWise ML

The standalone ML package validates and publishes local interim daily sales
datasets from ordered input records. It uses PyArrow for typed Parquet,
standard-library dataclasses and hashing for metadata, and its own uv
environment. The [dataset architecture](../docs/architecture/dataset-foundation.md)
defines the contract and recovery procedure.

## Inference

From the repository root, install the inference-only project and run the
standalone demonstration.

```text
uv sync --project ml --locked --no-dev
uv run --project ml --locked --no-dev python ml/scripts/demo_forecast_service.py
```

Import `ForecastService`, `SalesHistory` and `SalesObservation` from
`wastewise_ml.forecasting`. The default model is Seasonal Naive (7) and needs at
least seven consecutive daily observations. Horizons are integer values 1–14
and default to 14. A valid zero is an observation. The service validates model
metadata and the resulting daily prediction sequence and accepts a replacement
implementation of `Forecaster`. Inference requires only Python.

See the [evaluation report](reports/mvp_forecast_evaluation.md) for the default
model selection and reproduction commands.

## Dataset and fixture workflow

Run from the repository root in Windows PowerShell, or run the same uv
commands from a WSL shell using a separate Linux environment. Use Python 3.12 and uv 0.10.x.

```text
uv sync --project ml --locked --python 3.12 --extra dataset
uv run --project ml --locked --extra dataset python ml/example.py --data-root data
uv run --project ml --locked --extra dataset python ml/example.py --data-root data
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

To run the ML test suite from the repository root, use
`uv run --directory ml --locked --extra dataset pytest`. This starts pytest in
`ml/` and installs the PyArrow dependency used by the dataset tests.

Run all quality checks from `ml/`.

```text
uv lock --check
uv run --locked --extra dataset pytest
uv run --locked --extra dataset ruff check .
uv run --locked --extra dataset ruff format --check .
uv run --locked --extra dataset mypy
uv run --locked --extra dataset mypy scripts
```

For the baseline forecasting exploration, select the Python kernel from the
ML virtual environment after running `uv sync --locked --extra dataset --group exploration`
from this directory. Run the cells in
[`03_baseline_forecasting.py`](exploration/03_baseline_forecasting.py). The
kernel imports the installed `wastewise_ml.forecasting` package. Set
`PROJECT_ROOT` in the exploration to your checkout if it differs from the
default, and publish the synthetic dataset before running the dataset cell.

The dataset extra adds PyArrow. The exploration group contains analytical and
visualization tools. The independent package has no database client. Authorized
M5 ingestion, EDA and advanced forecasting resume after the platform MVP.
