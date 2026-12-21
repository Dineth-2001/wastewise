from collections.abc import Callable
from pathlib import Path

import pytest

from wastewise_ml.manifest import Recipe, Source, Transformation, Usage
from wastewise_ml.paths import DatasetIdentity


@pytest.fixture
def recipe() -> Recipe:
    return Recipe(
        DatasetIdentity("interim", "original-fixture", "daily-sales", "v1"),
        Source(
            "synthetic",
            "simulated_daily_sales",
            "Synthetic fixture",
            None,
            "r1",
            "Local fixture dates",
        ),
        (),
        (),
        Transformation("r1", {"seed": 42}, "1" * 64, "2" * 64),
        Usage("undetermined", None, None, "Original test data"),
    )


@pytest.fixture
def row() -> Callable[..., dict[str, object]]:
    def make(day: str = "2024-01-01", **values: object) -> dict[str, object]:
        return {
            "source_store_id": "001",
            "source_product_id": "Áb-01",
            "observation_date": day,
            "sales_quantity": "0",
            "quantity_unit": "each",
            "observation_status": "recorded",
        } | values

    return make


@pytest.fixture
def fixture_dir() -> Path:
    return Path(__file__).parent / "fixtures"
