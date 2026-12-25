import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from typing import cast

import pytest

from wastewise_ml import publish
from wastewise_ml.manifest import File, Recipe, canonical_json, read_json
from wastewise_ml.parquet import DatasetInvalid
from wastewise_ml.paths import raw_path

Row = Callable[..., dict[str, object]]


def assert_staging_empty(root: Path) -> None:
    stage = root / ".staging"
    assert not stage.exists() or list(stage.iterdir()) == []


def test_publish_reuse_conflict_and_identity(tmp_path: Path, recipe: Recipe, row: Row) -> None:
    first = publish.publish_daily_sales(recipe, [row()], root=tmp_path, compression="snappy")
    path = first.dataset.path
    before = (path / "manifest.json").read_bytes()
    second = publish.publish_daily_sales(recipe, [row()], root=tmp_path, compression="zstd")
    assert not first.reused and second.reused
    assert first.dataset.manifest == second.dataset.manifest
    assert (path / "manifest.json").read_bytes() == before
    checked = publish.open_version(recipe.dataset, root=tmp_path)
    assert sum(batch.num_rows for batch in checked.batches(size=1)) == 1
    with pytest.raises(publish.VersionConflict, match="different fingerprint"):
        publish.publish_daily_sales(recipe, [row(sales_quantity="1")], root=tmp_path)
    with pytest.raises(DatasetInvalid):
        publish.publish_daily_sales(recipe, [row(sales_quantity="NaN")], root=tmp_path)
    assert (path / "manifest.json").read_bytes() == before
    different_id = replace(recipe, dataset=replace(recipe.dataset, version="v2"))
    different = publish.publish_daily_sales(different_id, [row()], root=tmp_path)
    assert different.dataset.manifest.logical_sha256 == checked.manifest.logical_sha256
    assert different.dataset.manifest.fingerprint != checked.manifest.fingerprint
    assert_staging_empty(tmp_path)


@pytest.mark.parametrize(
    "damage",
    [
        "missing_part",
        "changed_part",
        "quality_schema",
        "quality_semantics",
        "manifest_coverage",
        "manifest_count",
    ],
)
def test_invalid_published_data_fails_closed(
    tmp_path: Path,
    recipe: Recipe,
    row: Row,
    damage: str,
) -> None:
    result = publish.publish_daily_sales(recipe, [row()], root=tmp_path)
    path = result.dataset.path
    report = path / "quality.json"
    manifest = path / "manifest.json"
    part = path / "part-00000.parquet"
    values = cast(dict[str, object], read_json(manifest))
    quality = cast(dict[str, object], read_json(report))
    if damage == "changed_part":
        with part.open("ab") as file:
            file.write(b"corruption")
    elif damage == "missing_part":
        part.unlink()
    elif damage in {"quality_schema", "quality_semantics"}:
        if damage == "quality_schema":
            quality["row_count"] = True
        else:
            quality["recorded_zero_count"] = 10
        report.write_bytes(canonical_json(quality))
        values["quality"] = asdict(File.measure(path, "quality.json"))
    elif damage == "manifest_coverage":
        values["date_max"] = "2024-02-02"
    else:
        values["row_count"] = 2
        cast(list[dict[str, object]], values["parts"])[0]["row_count"] = 2
    manifest.write_bytes(canonical_json(values))
    before = manifest.read_bytes()
    with pytest.raises(ValueError):
        publish.open_version(recipe.dataset, root=tmp_path)
    with pytest.raises(publish.VersionConflict, match="failed integrity"):
        publish.publish_daily_sales(recipe, [row()], root=tmp_path)
    assert manifest.read_bytes() == before
    assert_staging_empty(tmp_path)


def test_source_files_are_verified_before_publication_and_open(
    tmp_path: Path,
    recipe: Recipe,
    row: Row,
) -> None:
    raw = raw_path(tmp_path, recipe.dataset.source_id, recipe.source.release_id, "original.csv")
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"original")
    recipe = replace(recipe, raw_files=(File.measure(raw.parent, raw.name),))
    raw.write_bytes(b"changed!")
    with pytest.raises(ValueError, match="checksum"):
        publish.publish_daily_sales(recipe, [row()], root=tmp_path)
    raw.write_bytes(b"original")
    publish.publish_daily_sales(recipe, [row()], root=tmp_path)
    raw.unlink()
    with pytest.raises(ValueError, match="source artifact"):
        publish.open_version(recipe.dataset, root=tmp_path)
    assert_staging_empty(tmp_path)


def test_abandoned_claim_and_failed_rename(
    tmp_path: Path,
    recipe: Recipe,
    row: Row,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    previous = publish.publish_daily_sales(recipe, [row()], root=tmp_path)
    old_bytes = (previous.dataset.path / "manifest.json").read_bytes()
    new_recipe = replace(recipe, dataset=replace(recipe.dataset, version="v2"))
    claim = tmp_path / ".locks" / new_recipe.dataset.relative
    claim.mkdir(parents=True)
    owner = claim / "owner.json"
    owner.write_bytes(b'{"run_id":"interrupted"}')
    with pytest.raises(publish.PublicationBusy):
        publish.publish_daily_sales(new_recipe, [row()], root=tmp_path)
    assert owner.read_bytes() == b'{"run_id":"interrupted"}'
    owner.unlink()
    claim.rmdir()

    def denied(_stage: Path, _destination: Path) -> None:
        raise PermissionError("Simulated open handle")

    monkeypatch.setattr(publish, "promote", denied)
    with pytest.raises(PermissionError):
        publish.publish_daily_sales(new_recipe, [row()], root=tmp_path)
    assert not new_recipe.dataset.path(tmp_path).exists()
    assert not claim.exists()
    assert (previous.dataset.path / "manifest.json").read_bytes() == old_bytes
    assert_staging_empty(tmp_path)


def test_independent_publishers_and_unpublished_staging(
    tmp_path: Path,
    recipe: Recipe,
    fixture_dir: Path,
) -> None:
    root = tmp_path / "store"
    input_path = tmp_path / "recipe.json"
    input_path.write_bytes(canonical_json(asdict(recipe)))
    command = [sys.executable, str(fixture_dir / "publish_worker.py"), str(root), str(input_path)]
    with (
        subprocess.Popen(
            command + ["pause"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as first,
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        try:
            assert first.stdout is not None and first.stdin is not None
            assert executor.submit(first.stdout.readline).result(timeout=30).strip() == "claim-held"
            with pytest.raises(ValueError, match="missing or unreadable"):
                publish.open_version(recipe.dataset, root=root)
            busy = subprocess.run(
                command + ["normal"],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
            assert busy.stdout.strip() == "busy"
            first.stdin.write("continue\n")
            first.stdin.flush()
            assert executor.submit(first.stdout.readline).result(timeout=30).strip() == "published"
            assert first.wait(timeout=30) == 0
        finally:
            if first.poll() is None:
                first.kill()
    assert publish.open_version(recipe.dataset, root=root).manifest.row_count == 1
    assert_staging_empty(root)
