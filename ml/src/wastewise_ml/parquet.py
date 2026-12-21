"""Streaming Parquet writing, verification and quality reports."""

import hashlib
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from itertools import islice
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .contracts import COLUMNS, SCHEMA_ID, SCHEMA_VERSION, DailySale, RowError, daily_sale
from .manifest import File, Part, canonical_json, integer
from .paths import under

SCHEMA = pa.schema(
    [
        pa.field(COLUMNS[0], pa.string(), nullable=False),
        pa.field(COLUMNS[1], pa.string(), nullable=False),
        pa.field(COLUMNS[2], pa.date32(), nullable=False),
        pa.field(COLUMNS[3], pa.decimal128(20, 3), nullable=True),
        pa.field(COLUMNS[4], pa.string(), nullable=False),
        pa.field(COLUMNS[5], pa.string(), nullable=False),
    ]
)
DEFAULT_BATCH_SIZE = 65_536
MAX_BATCH_SIZE = 1_048_576
EPOCH = date(1970, 1, 1)
MIN_ARROW_DATE = (date.min - EPOCH).days
MAX_ARROW_DATE = (date.max - EPOCH).days


def batch_size(value: int) -> int:
    if not 1 <= integer(value, 1) <= MAX_BATCH_SIZE:
        raise ValueError("Unsupported record batch or row group size")
    return value


@dataclass(frozen=True)
class Example:
    file: str
    row: int | None


@dataclass
class Quality:
    row_count: int = 0
    issue_counts: dict[str, int] = field(default_factory=dict)
    examples: dict[str, list[Example]] = field(default_factory=dict)
    date_min: str | None = None
    date_max: str | None = None
    recorded_zero_count: int = 0
    unavailable_observation_count: int = 0
    internal_gap_days: int = 0

    def issue(self, code: str, file: str, row: int | None = None) -> None:
        self.issue_counts[code] = self.issue_counts.get(code, 0) + 1
        examples = self.examples.setdefault(code, [])
        if len(examples) < 10:
            examples.append(Example(file, row))

    def to_data(self) -> dict[str, object]:
        warnings = []
        if self.internal_gap_days:
            warnings.append("internal_series_gaps")
        if self.unavailable_observation_count:
            warnings.append("unavailable_observations")
        return {"quality_version": 1, "warning_codes": warnings, **asdict(self)}


class DatasetInvalid(ValueError):
    def __init__(self, quality: Quality) -> None:
        super().__init__("Daily sales validation failed")
        self.quality = quality


@dataclass(frozen=True)
class ScanResult:
    parts: tuple[Part, ...]
    quality: Quality
    logical_sha256: str


def write_parts(
    folder: Path,
    rows: Iterable[Mapping[str, object]],
    *,
    row_group_size: int = DEFAULT_BATCH_SIZE,
    row_groups_per_part: int = 8,
    compression: str = "zstd",
) -> tuple[str, ...]:
    """Write ordered input mappings to numbered parts in a caller-owned staging directory."""
    batch_size(row_group_size)
    if not 1 <= integer(row_groups_per_part, 1) <= 64:
        raise ValueError("Use between 1 and 64 row groups per part")
    if compression not in {"zstd", "snappy", "none"}:
        raise ValueError("Unsupported Parquet compression")
    iterator = iter(rows)
    files: list[str] = []
    quality = Quality()
    while first := list(islice(iterator, row_group_size)):
        if len(files) > 99999:
            raise ValueError("Too many Parquet parts")
        filename = f"part-{len(files):05d}.parquet"
        files.append(filename)
        with pq.ParquetWriter(
            under(folder, filename),
            SCHEMA,
            compression=compression,
            use_dictionary=list(COLUMNS[:2] + COLUMNS[4:]),
        ) as writer:
            records = first
            for group in range(row_groups_per_part):
                typed = []
                for row in records:
                    quality.row_count += 1
                    try:
                        typed.append(asdict(daily_sale(row)))
                    except RowError as exc:
                        quality.issue(exc.code, "input", quality.row_count)
                if typed and not quality.issue_counts:
                    table = pa.Table.from_pylist(typed, schema=SCHEMA)
                    writer.write_table(table, row_group_size=row_group_size)
                if group == row_groups_per_part - 1:
                    break
                records = list(islice(iterator, row_group_size))
                if not records:
                    break
    if not files:
        quality.issue("empty_dataset", "input")
    if quality.issue_counts:
        raise DatasetInvalid(quality)
    return tuple(files)


def scan_parts(
    folder: Path, names: Sequence[str], *, validation_batch_size: int = DEFAULT_BATCH_SIZE
) -> ScanResult:
    """Validate physical schema and values, retaining only the previous key and current batch."""
    batch_size(validation_batch_size)
    quality = Quality()
    parts = []
    logical = hashlib.sha256(
        canonical_json(["wastewise-logical-v1", SCHEMA_ID, SCHEMA_VERSION]) + b"\n"
    )
    last: DailySale | None = None
    for index, name in enumerate(names):
        if name != f"part-{index:05d}.parquet" or index > 99999:
            raise ValueError("Parquet parts must be in contiguous canonical order")
        count = 0
        try:
            artifact = File.measure(folder, name)
            with closing(pq.ParquetFile(under(folder, name))) as parquet:
                if not parquet.schema_arrow.equals(SCHEMA, check_metadata=False):
                    quality.issue("incompatible_schema", name)
                    continue
                expected = parquet.metadata.num_rows
                for batch in parquet.iter_batches(batch_size=validation_batch_size):
                    first_row = count + 1
                    count += batch.num_rows
                    quality.row_count += batch.num_rows
                    try:
                        columns = [
                            batch.column(i).to_pylist()
                            if i != 2
                            else pc.cast(batch.column(i), pa.int32()).to_pylist()
                            for i in range(len(COLUMNS))
                        ]
                    except (UnicodeError, pa.ArrowException):
                        quality.issue("invalid_arrow_value", name, first_row)
                        continue
                    for row_number, values in enumerate(
                        zip(*columns, strict=True), start=first_row
                    ):
                        row = dict(zip(COLUMNS, values, strict=True))
                        day = row[COLUMNS[2]]
                        if type(day) is not int or not MIN_ARROW_DATE <= day <= MAX_ARROW_DATE:
                            quality.issue("invalid_date", name, row_number)
                            continue
                        row[COLUMNS[2]] = EPOCH + timedelta(days=day)
                        try:
                            observation = daily_sale(row, from_arrow=True)
                        except RowError as exc:
                            quality.issue(exc.code, name, row_number)
                            continue
                        if last is not None:
                            if observation.key == last.key:
                                quality.issue("duplicate_key", name, row_number)
                            elif observation.key < last.key:
                                quality.issue("out_of_order_key", name, row_number)
                            elif observation.key[:2] == last.key[:2]:
                                if observation.quantity_unit != last.quantity_unit:
                                    quality.issue("inconsistent_series_unit", name, row_number)
                                quality.internal_gap_days += (
                                    observation.observation_date - last.observation_date
                                ).days - 1
                        last = observation
                        day_text = observation.observation_date.isoformat()
                        quality.date_min = min(quality.date_min or day_text, day_text)
                        quality.date_max = max(quality.date_max or day_text, day_text)
                        quality.recorded_zero_count += observation.sales_quantity == 0
                        quality.unavailable_observation_count += observation.sales_quantity is None
                        logical.update(canonical_json(observation.canonical_values()) + b"\n")
                if count != expected:
                    quality.issue("parquet_row_count_mismatch", name)
        except (OSError, pa.ArrowException):
            quality.issue("unreadable_artifact", name)
            continue
        if not count:
            quality.issue("empty_part", name)
        parts.append(Part(artifact, count))
    if not quality.row_count:
        quality.issue("empty_dataset", "dataset")
    if quality.issue_counts:
        raise DatasetInvalid(quality)
    return ScanResult(tuple(parts), quality, logical.hexdigest())


def read_batches(
    folder: Path, parts: Sequence[Part], *, validation_batch_size: int = DEFAULT_BATCH_SIZE
) -> Iterator[Any]:
    """Read batches from a version that the publication reader has verified."""
    batch_size(validation_batch_size)
    for part in parts:
        with closing(pq.ParquetFile(under(folder, part.file.path))) as parquet:
            yield from parquet.iter_batches(batch_size=validation_batch_size)
