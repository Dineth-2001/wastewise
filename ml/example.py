"""Round-trip the original fixture through the local dataset store."""

import argparse
from pathlib import Path
from typing import cast

from wastewise_ml.manifest import (
    Recipe,
    Source,
    Transformation,
    Usage,
    file_digest,
    implementation_digest,
    read_json,
)
from wastewise_ml.paths import DatasetIdentity
from wastewise_ml.publish import open_version, publish_daily_sales


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path)
    args = parser.parse_args()
    ml = Path(__file__).resolve().parent
    recipes = (
        "example.py",
        "src/wastewise_ml/contracts.py",
        "src/wastewise_ml/parquet.py",
        "tests/fixtures/daily-sales.json",
    )
    recipe = Recipe(
        DatasetIdentity("interim", "wastewise-fixture", "daily-sales-example", "v1"),
        Source(
            "synthetic",
            "simulated_daily_sales",
            "Original controlled test fixture",
            None,
            "fixture-v1",
            "Fixture calendar dates",
        ),
        (),
        (),
        Transformation(
            "fixture-v1", {}, implementation_digest(ml, recipes), file_digest(ml / "uv.lock")[1]
        ),
        Usage("undetermined", None, None, "Original fixture checked into the project"),
    )
    rows = cast(list[dict[str, object]], read_json(ml / "tests/fixtures/daily-sales.json"))
    result = publish_daily_sales(recipe, rows, root=args.data_root, limitations=("Fixture only",))
    checked = open_version(recipe.dataset, root=args.data_root)
    print("Reused" if result.reused else "Published", checked.manifest.fingerprint)
    print("Verified rows", sum(batch.num_rows for batch in checked.batches()))


if __name__ == "__main__":
    main()
