from collections.abc import Callable
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from wastewise_ml.contracts import RowError, daily_sale
from wastewise_ml.parquet import SCHEMA, DatasetInvalid, scan_parts, write_parts


@pytest.mark.parametrize(
    "values",
    [
        {"source_store_id": ""},
        {"source_store_id": " \t"},
        {"source_store_id": None},
        {"source_store_id": "a\x00b"},
        {"source_product_id": "界" * 86},
        {"source_store_id": 123},
        {"sales_quantity": "NaN"},
        {"sales_quantity": "Infinity"},
        {"sales_quantity": "-0.001"},
        {"sales_quantity": 0.25},
        {"sales_quantity": "0.0000"},
        {"sales_quantity": "100000000000000000.000"},
        {"sales_quantity": "0.125"},
        {"sales_quantity": None},
        {"observation_status": "unavailable"},
        {"quantity_unit": "EA"},
    ],
)
def test_invalid_observations(
    row: Callable[..., dict[str, object]], values: dict[str, object]
) -> None:
    with pytest.raises(RowError):
        daily_sale(row(**values))


@pytest.mark.parametrize(
    "invalid", ["2024-2-01", "2023-02-29", "0000-01-01", "2024-01-01T00:00:00"]
)
def test_reject_invalid_dates(row: Callable[..., dict[str, object]], invalid: str) -> None:
    with pytest.raises(RowError, match="invalid_date"):
        daily_sale(row(invalid))


def test_exact_decimal_boundaries_and_opaque_identifiers(
    row: Callable[..., dict[str, object]],
) -> None:
    original = "  e\u0301-001 "
    observation = daily_sale(
        row(
            source_store_id=original,
            source_product_id="Áb-0001",
            sales_quantity="99999999999999999.999",
            quantity_unit="kg",
        )
    )
    assert observation.source_store_id == original
    assert observation.source_product_id == "Áb-0001"
    assert observation.sales_quantity == Decimal("99999999999999999.999")
    assert daily_sale(row(sales_quantity="0.000")).sales_quantity == Decimal("0.000")


def test_logical_hash_is_independent_of_parquet_layout(
    tmp_path: Path,
    row: Callable[..., dict[str, object]],
) -> None:
    rows = [
        row("2024-02-01"),
        row("2024-02-03", sales_quantity=None, observation_status="unavailable"),
        row("2024-02-04", sales_quantity="1"),
        row("2024-02-02", source_product_id="名"),
    ]
    hashes = set()
    for index, (compression, size, parts) in enumerate(
        [
            ("zstd", 2, 1),
            ("snappy", 1, 8),
            ("none", 3, 2),
        ]
    ):
        directory = tmp_path / str(index)
        directory.mkdir()
        names = write_parts(
            directory, rows, compression=compression, row_group_size=size, row_groups_per_part=parts
        )
        scan = scan_parts(directory, names, validation_batch_size=index + 1)
        hashes.add(scan.logical_sha256)
        assert scan.quality.row_count == 4
        assert scan.quality.recorded_zero_count == 2
        assert scan.quality.unavailable_observation_count == 1
        assert scan.quality.internal_gap_days == 1
        with closing(pq.ParquetFile(directory / names[0])) as parquet:
            assert parquet.schema_arrow.equals(SCHEMA)
            data = parquet.read().to_pylist()
        assert data[0]["source_store_id"] == "001" and data[0]["source_product_id"] == "Áb-01"
        assert data[0]["sales_quantity"] == Decimal("0.000")
        assert data[1]["sales_quantity"] is None
        assert data[1]["observation_date"] == date(2024, 2, 3)
    assert len(hashes) == 1


@pytest.mark.parametrize(
    ("kind", "row_groups"),
    [
        ("duplicate_key", 1),
        ("duplicate_key", 8),
        ("out_of_order_key", 1),
        ("inconsistent_series_unit", 1),
    ],
)
def test_order_and_units_across_batches_and_files(
    tmp_path: Path,
    row: Callable[..., dict[str, object]],
    kind: str,
    row_groups: int,
) -> None:
    first = row("2024-01-02")
    other = {
        "duplicate_key": first.copy(),
        "out_of_order_key": row("2024-01-01"),
        "inconsistent_series_unit": row("2024-01-03", quantity_unit="kg"),
    }[kind]
    names = write_parts(tmp_path, [first, other], row_group_size=1, row_groups_per_part=row_groups)
    with pytest.raises(DatasetInvalid) as error:
        scan_parts(tmp_path, names, validation_batch_size=1)
    assert error.value.quality.issue_counts == {kind: 1}


def test_bad_schema_part_order_actual_null_and_diagnostics(
    tmp_path: Path,
    row: Callable[..., dict[str, object]],
) -> None:
    with pytest.raises(DatasetInvalid) as bad_input:
        write_parts(tmp_path, [row(source_product_id=None)] * 40, row_group_size=20)
    quality = bad_input.value.quality
    assert quality.issue_counts == {"invalid_identifier": 40}
    assert len(quality.examples["invalid_identifier"]) == 10
    assert quality.examples["invalid_identifier"][9].row == 10

    # Arrow can construct arrays with actual nulls despite a non-null declaration.
    arrow = pa.Table.from_pylist(
        [
            {
                **row(source_product_id=None),
                "observation_date": date(2024, 1, 1),
                "sales_quantity": Decimal("0.000"),
            }
        ],
        schema=SCHEMA,
    )
    assert arrow.schema.field("source_product_id").nullable is False
    assert arrow.column("source_product_id").null_count == 1
    with pytest.raises(RowError, match="invalid_identifier"):
        daily_sale(arrow.to_pylist()[0], from_arrow=True)

    pq.write_table(pa.table({"bad": [1]}), tmp_path / "part-00000.parquet")
    with pytest.raises(DatasetInvalid) as bad_schema:
        scan_parts(tmp_path, ["part-00000.parquet"])
    assert "incompatible_schema" in bad_schema.value.quality.issue_counts
    with pytest.raises(ValueError, match="canonical order"):
        scan_parts(tmp_path, ["part-00001.parquet", "part-00000.parquet"])
    with pytest.raises(ValueError, match="integer"):
        scan_parts(tmp_path, [], validation_batch_size=True)
    with pytest.raises(DatasetInvalid, match="validation failed"):
        write_parts(tmp_path, [])
