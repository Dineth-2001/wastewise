from dataclasses import asdict, replace
from pathlib import Path

import pytest

from wastewise_ml.manifest import (
    File,
    Manifest,
    Recipe,
    Source,
    Upstream,
    canonical_json,
    decode_json,
    file_digest,
    implementation_digest,
    read_json,
)
from wastewise_ml.paths import DatasetIdentity


@pytest.mark.parametrize(
    "invalid",
    [
        b'{"configuration":{"k":1,"k":2}}',
        b'{"k":NaN}',
        b'{"k":Infinity}',
        b'{"k":-Infinity}',
        b'{"k":[1.0]}',
        b"\xff",
    ],
)
def test_reject_ambiguous_json(invalid: bytes) -> None:
    with pytest.raises(ValueError):
        decode_json(invalid)


def recipe_data(recipe: Recipe) -> dict[str, object]:
    return asdict(recipe)


def test_source_observation_matrix_and_strict_fields(recipe: Recipe) -> None:
    for kind, observation in (
        ("external", "transaction_derived_daily_sales"),
        ("operational", "observed_daily_sales"),
        ("synthetic", "observed_daily_sales"),
    ):
        altered = replace(
            recipe, source=replace(recipe.source, source_type=kind, observation_type=observation)
        )
        with pytest.raises(ValueError, match="combination"):
            altered.checked()
    with pytest.raises(ValueError, match="exactly"):
        Recipe.parse(recipe_data(recipe) | {"unknown": 3})
    for url in (
        "https://someone:secret@example.test/path",
        "https://example.test/x?token=y",
        "file:///tmp/input",
        "https://example.test/#fragment",
    ):
        with pytest.raises(ValueError, match="credential-free"):
            replace(recipe, source=replace(recipe.source, location=url)).checked()
    assert (
        replace(
            recipe,
            source=Source(
                "external", "observed_daily_sales", "External", None, "r1", "Local dates"
            ),
            raw_files=(File("retail.csv", 1, "a" * 64),),
        )
        .checked()
        .source.source_type
        == "external"
    )
    for files in (
        (File("a.csv", True, "a" * 64),),
        (File("Foo.csv", 1, "a" * 64), File("foo.csv", 1, "b" * 64)),
    ):
        with pytest.raises(ValueError):
            replace(recipe, raw_files=files).checked()


def test_fingerprints_are_canonical_and_track_relevant_inputs(
    recipe: Recipe, tmp_path: Path
) -> None:
    assert canonical_json({"b": 2, "a": "ä"}) == '{"a":"ä","b":2}'.encode()
    ordered = replace(
        recipe, transformation=replace(recipe.transformation, configuration={"b": 2, "a": "0.1"})
    )
    reverse = replace(
        ordered, transformation=replace(ordered.transformation, configuration={"a": "0.1", "b": 2})
    )
    assert ordered.fingerprint() == reverse.fingerprint()
    assert ordered.fingerprint() != recipe.fingerprint()
    assert (
        recipe.fingerprint()
        == replace(
            recipe,
            source=replace(recipe.source, description="Another description"),
            usage=replace(recipe.usage, notes="Editorial change"),
        ).fingerprint()
    )
    for updated in (
        replace(recipe, usage=replace(recipe.usage, redistribution="prohibited")),
        replace(recipe, source=replace(recipe.source, release_id="r2")),
        replace(
            recipe, transformation=replace(recipe.transformation, implementation_sha256="b" * 64)
        ),
        replace(recipe, transformation=replace(recipe.transformation, lock_sha256="b" * 64)),
    ):
        assert updated.fingerprint() != recipe.fingerprint()
    path = tmp_path / "code.py"
    path.write_bytes(b"first")
    first = implementation_digest(tmp_path, ["code.py"])
    path.write_bytes(b"second")
    assert first != implementation_digest(tmp_path, ["code.py"])
    with pytest.raises(ValueError):
        implementation_digest(tmp_path, ["code.py", "CODE.PY"])


def test_upstream_references_preserve_synthetic_outcome(recipe: Recipe) -> None:
    upstream = Upstream(
        DatasetIdentity("interim", "external-input", "observations", "v6"),
        "a" * 64,
        "parameters",
    )
    synthetic = replace(recipe, upstream=(upstream,)).checked()
    assert synthetic.source.source_type == "synthetic"
    assert synthetic.upstream[0].fingerprint == "a" * 64
    assert synthetic.fingerprint() != recipe.fingerprint()
    with pytest.raises(ValueError, match="Repeated upstream"):
        replace(recipe, upstream=(upstream, upstream)).checked()


def test_artifact_checksum_and_missing_source(tmp_path: Path) -> None:
    path = tmp_path / "original.csv"
    path.write_bytes(b"hello")
    checksum = file_digest(path)
    assert checksum == (5, "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824")
    artifact = File.measure(tmp_path, path.name)
    artifact.verify(tmp_path)
    path.write_bytes(b"world")
    with pytest.raises(ValueError, match="checksum"):
        artifact.verify(tmp_path)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        artifact.verify(tmp_path)


def test_example_manifest_and_volatile_fields(fixture_dir: Path) -> None:
    original = Manifest.parse(read_json(fixture_dir / "example-manifest.json"))
    changed = replace(
        original,
        run_id="12345678-0000-4000-8000-000000000000",
        created_at="2026-01-02T10:20:30Z",
        git_commit="c" * 40,
        git_dirty=True,
    )
    parsed = Manifest.parse(decode_json(changed.to_bytes()))
    assert parsed.fingerprint == original.fingerprint
    for replacement in (
        {"manifest_version": 2},
        {"data_schema_version": True},
        {"row_count": True},
        {"created_at": "2026-01-02T10:20:30+01:00"},
        {"unexpected": 0},
    ):
        with pytest.raises(ValueError):
            Manifest.parse(asdict(original) | replacement)
