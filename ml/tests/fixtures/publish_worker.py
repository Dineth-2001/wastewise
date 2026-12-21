import sys
from os import rename
from pathlib import Path
from unittest.mock import patch

from wastewise_ml import publish
from wastewise_ml.manifest import Recipe, read_json


def main() -> None:
    arguments = sys.argv[1:]
    root, recipe_file, pause = arguments
    if pause == "pause":

        def pause_rename(source: Path, destination: Path) -> None:
            print("claim-held", flush=True)
            if input() != "continue":
                raise RuntimeError("Unexpected test signal")
            rename(source, destination)

        patch.object(publish, "promote", side_effect=pause_rename).start()
    recipe = Recipe.parse(read_json(Path(recipe_file)))
    try:
        result = publish.publish_daily_sales(
            recipe,
            [
                {
                    "source_store_id": "s",
                    "source_product_id": "p",
                    "observation_date": "2024-01-01",
                    "sales_quantity": "0",
                    "quantity_unit": "each",
                    "observation_status": "recorded",
                }
            ],
            root=root,
        )
    except publish.PublicationBusy:
        print("busy", flush=True)
    else:
        print("reused" if result.reused else "published", flush=True)


if __name__ == "__main__":
    main()
