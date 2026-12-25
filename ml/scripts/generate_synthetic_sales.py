"""Generate and publish the MVP synthetic daily sales dataset."""

import argparse
from datetime import date
from pathlib import Path

from wastewise_ml.manifest import (
    Recipe,
    Source,
    Transformation,
    Usage,
    file_digest,
    implementation_digest,
)
from wastewise_ml.paths import DatasetIdentity
from wastewise_ml.publish import open_version, publish_daily_sales
from wastewise_ml.synthetic.sales import (
    DEFAULT_PRODUCTS,
    DEFAULT_STORES,
    WEEKDAY_MULTIPLIERS,
    SimulationConfig,
    generate_daily_sales,
)


def build_recipe(
    config: SimulationConfig,
    ml_root: Path,
    version: str,
) -> Recipe:
    return Recipe(
        dataset=DatasetIdentity(
            stage="interim",
            source_id="wastewise-synthetic",
            dataset_id="mvp-daily-sales",
            version=version,
        ),
        source=Source(
            source_type="synthetic",
            observation_type="simulated_daily_sales",
            description="WasteWise MVP synthetic retail sales",
            location=None,
            release_id="mvp-synthetic-v1",
            date_policy="Fixed simulated calendar dates",
        ),
        raw_files=(),
        upstream=(),
        transformation=Transformation(
            version="synthetic-sales-v1",
            configuration={
                "start_date": config.start_date.isoformat(),
                "num_days": config.num_days,
                "noise_ratio": str(config.noise_ratio),
                "seed": config.seed,
                "weekday_multipliers": [str(value) for value in WEEKDAY_MULTIPLIERS],
                "products": [
                    {
                        "product_id": product.product_id,
                        "base_sales": product.base_sales,
                    }
                    for product in DEFAULT_PRODUCTS
                ],
                "stores": [
                    {
                        "store_id": store.store_id,
                        "sales_multiplier": str(store.sales_multiplier),
                    }
                    for store in DEFAULT_STORES
                ],
            },
            implementation_sha256=implementation_digest(
                ml_root,
                (
                    "scripts/generate_synthetic_sales.py",
                    "src/wastewise_ml/synthetic/sales.py",
                    "src/wastewise_ml/contracts.py",
                    "src/wastewise_ml/parquet.py",
                ),
            ),
            lock_sha256=file_digest(ml_root / "uv.lock")[1],
        ),
        usage=Usage(
            redistribution="undetermined",
            terms_url=None,
            terms_revision=None,
            notes="Original synthetic data for MVP development",
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        "--data-root",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--version",
        default="v1",
    )

    args = parser.parse_args()

    ml_root = Path(__file__).resolve().parents[1]

    config = SimulationConfig(
        start_date=date(2026, 1, 1),
        num_days=90,
        noise_ratio=0.15,
        seed=42,
    )

    recipe = build_recipe(
        config=config,
        ml_root=ml_root,
        version=args.version,
    )

    rows = generate_daily_sales(
        stores=DEFAULT_STORES,
        products=DEFAULT_PRODUCTS,
        config=config,
    )

    result = publish_daily_sales(
        recipe,
        rows,
        root=args.data_root,
        limitations=(
            "Synthetic sales, not observed supermarket sales",
            "No inventory availability or stockout simulation",
            "No promotions, prices or holiday effects",
            "Weekly seasonality is deliberately imposed",
            "Not suitable for claims of real-world forecast accuracy",
        ),
    )

    checked = open_version(
        recipe.dataset,
        root=args.data_root,
    )

    print("Status:", "Reused" if result.reused else "Published")
    print("Dataset:", recipe.dataset.relative)
    print("Location:", checked.path)
    print("Fingerprint:", checked.manifest.fingerprint)
    print("Observations:", checked.manifest.row_count)
    print("Start date:", checked.manifest.date_min)
    print("End date:", checked.manifest.date_max)

    verified_rows = sum(batch.num_rows for batch in checked.batches())

    print("Verified rows:", verified_rows)


if __name__ == "__main__":
    main()
