"""Load canonical daily sales into forecasting histories."""

from collections import defaultdict
from pathlib import Path

from wastewise_ml.contracts import daily_sale
from wastewise_ml.paths import DatasetIdentity
from wastewise_ml.publish import open_version

from .contracts import SalesHistory, SalesObservation


def load_sales_histories(
    identity: DatasetIdentity,
    root: Path,
) -> tuple[SalesHistory, ...]:
    dataset = open_version(identity, root=root)

    grouped: dict[
        tuple[str, str, str],
        list[SalesObservation],
    ] = defaultdict(list)

    for batch in dataset.batches():
        for row in batch.to_pylist():
            observation = daily_sale(
                row,
                from_arrow=True,
            )

            if observation.sales_quantity is None:
                raise ValueError(
                    "Unavailable observations are not supported by the MVP forecasters"
                )

            key = (
                observation.source_store_id,
                observation.source_product_id,
                observation.quantity_unit,
            )

            grouped[key].append(
                SalesObservation(
                    observation_date=observation.observation_date,
                    quantity=float(observation.sales_quantity),
                )
            )

    return tuple(
        SalesHistory(
            store_id=store_id,
            product_id=product_id,
            quantity_unit=unit,
            observations=tuple(observations),
        )
        for (
            store_id,
            product_id,
            unit,
        ), observations in sorted(grouped.items())
    )
