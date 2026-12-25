"""Verified local publication over a cooperating filesystem."""

import os
import shutil
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from os import rename as promote
from pathlib import Path
from socket import gethostname
from typing import Any
from uuid import uuid4

from .contracts import SCHEMA_ID, SCHEMA_VERSION
from .manifest import (
    MANIFEST_VERSION,
    File,
    Manifest,
    Recipe,
    canonical_json,
    decode_json,
    publication_fingerprint,
    read_json,
    safe_manifest_path,
)
from .parquet import DEFAULT_BATCH_SIZE, batch_size, read_batches, scan_parts, write_parts
from .paths import DatasetIdentity, data_root, under


class PublicationBusy(ValueError):
    """The version already has an exclusive publication claim."""


class VersionConflict(ValueError):
    """The destination already contains a different or invalid dataset."""


@dataclass(frozen=True)
class PublishedDataset:
    path: Path
    manifest: Manifest

    def batches(self, *, size: int = DEFAULT_BATCH_SIZE) -> Iterator[Any]:
        return read_batches(self.path, self.manifest.parts, validation_batch_size=size)


@dataclass(frozen=True)
class Publication:
    dataset: PublishedDataset
    reused: bool


def verify_sources(root: Path, recipe: Recipe) -> None:
    if not recipe.raw_files:
        return
    raw = under(root, f"raw/{recipe.dataset.source_id}/{recipe.source.release_id}")
    try:
        for artifact in recipe.raw_files:
            artifact.verify(raw)
    except OSError:
        raise ValueError("A source artifact is missing or unreadable") from None


def verify_version(
    root: Path,
    folder: Path,
    identity: DatasetIdentity,
    validation_batch_size: int,
) -> PublishedDataset:
    manifest = Manifest.parse(read_json(safe_manifest_path(folder)))
    if manifest.recipe.dataset != identity:
        raise ValueError("Manifest identity disagrees with the requested dataset")
    expected = {
        "manifest.json",
        manifest.quality.path,
        *(part.file.path for part in manifest.parts),
    }
    if {entry.name for entry in folder.iterdir()} != expected:
        raise ValueError("Unexpected or missing dataset artifacts")
    verify_sources(root, manifest.recipe)
    scan = scan_parts(
        folder,
        [part.file.path for part in manifest.parts],
        validation_batch_size=validation_batch_size,
    )
    if (
        scan.parts != manifest.parts
        or scan.logical_sha256 != manifest.logical_sha256
        or scan.quality.row_count != manifest.row_count
        or scan.quality.date_min != manifest.date_min
        or scan.quality.date_max != manifest.date_max
    ):
        raise ValueError("Manifest disagrees with dataset integrity, row count, or coverage")
    manifest.quality.verify(folder)
    actual = canonical_json(read_json(under(folder, manifest.quality.path)))
    if actual != canonical_json(scan.quality.to_data()):
        raise ValueError("Quality report disagrees with dataset validation")
    return PublishedDataset(folder, manifest)


def open_version(
    identity: DatasetIdentity,
    *,
    root: Path | str | None = None,
    validation_batch_size: int = DEFAULT_BATCH_SIZE,
) -> PublishedDataset:
    """Open a final dataset after verifying its manifest, inputs, and published artifacts."""
    resolved = data_root(root)
    batch_size(validation_batch_size)
    try:
        return verify_version(resolved, identity.path(resolved), identity, validation_batch_size)
    except OSError:
        raise ValueError("A published dataset or artifact is missing or unreadable") from None


@contextmanager
def claim_version(root: Path, identity: DatasetIdentity, run_id: str) -> Iterator[None]:
    claim = under(root, f".locks/{identity.relative}")
    claim.parent.mkdir(parents=True, exist_ok=True)
    try:
        claim.mkdir(exist_ok=False)
    except FileExistsError:
        raise PublicationBusy("Dataset version already has a publication claim") from None
    owner = under(claim, "owner.json")
    try:
        with owner.open("xb") as file:
            file.write(
                canonical_json(
                    {
                        "run_id": run_id,
                        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                        "pid": os.getpid(),
                        "host": gethostname(),
                        "dataset": identity.relative,
                    }
                )
                + b"\n"
            )
        yield
    finally:
        owner.unlink(missing_ok=True)
        claim.rmdir()


def publish_daily_sales(
    recipe: Recipe,
    rows: Iterable[Mapping[str, object]],
    *,
    root: Path | str | None = None,
    limitations: tuple[str, ...] = (),
    git_commit: str | None = None,
    git_dirty: bool | None = None,
    validation_batch_size: int = DEFAULT_BATCH_SIZE,
    row_group_size: int = DEFAULT_BATCH_SIZE,
    row_groups_per_part: int = 8,
    compression: str = "zstd",
) -> Publication:
    """Publish one immutable validated interim daily sales version."""
    resolved = data_root(root)
    recipe = recipe.checked()
    identity = recipe.dataset
    batch_size(validation_batch_size)
    verify_sources(resolved, recipe)
    run_id = str(uuid4())
    temporary = f".staging/{run_id}"
    stage = under(resolved, temporary)
    stage.mkdir(parents=True, exist_ok=False)
    owned_stage = stage.resolve()
    try:
        names = write_parts(
            stage,
            rows,
            row_group_size=row_group_size,
            row_groups_per_part=row_groups_per_part,
            compression=compression,
        )
        result = scan_parts(stage, names, validation_batch_size=validation_batch_size)
        quality = result.quality
        assert quality.date_min is not None and quality.date_max is not None
        under(stage, "quality.json").write_bytes(canonical_json(quality.to_data()) + b"\n")
        recipe_hash = recipe.fingerprint()
        candidate = Manifest(
            MANIFEST_VERSION,
            SCHEMA_ID,
            SCHEMA_VERSION,
            recipe,
            run_id,
            datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            git_commit,
            git_dirty,
            result.parts,
            File.measure(stage, "quality.json"),
            quality.row_count,
            quality.date_min,
            quality.date_max,
            limitations,
            recipe_hash,
            result.logical_sha256,
            publication_fingerprint(recipe_hash, result.logical_sha256),
        )
        encoded = candidate.to_bytes()
        candidate = Manifest.parse(decode_json(encoded))
        safe_manifest_path(stage).write_bytes(encoded)
        with claim_version(resolved, identity, run_id):
            destination = identity.path(resolved)
            if destination.exists() or destination.is_symlink():
                try:
                    published = open_version(
                        identity,
                        root=resolved,
                        validation_batch_size=validation_batch_size,
                    )
                except ValueError:
                    raise VersionConflict(
                        "Existing dataset version failed integrity verification"
                    ) from None
                if published.manifest.fingerprint != candidate.fingerprint:
                    raise VersionConflict("Dataset version already has a different fingerprint")
                return Publication(published, reused=True)
            destination.parent.mkdir(parents=True, exist_ok=True)
            # The claim serializes cooperating publishers. Rename a complete closed directory
            # on this filesystem. Never use os.replace for publication.
            promote(stage, destination)
            return Publication(PublishedDataset(destination, candidate), reused=False)
    finally:
        if stage.exists():
            if (
                under(resolved, temporary).resolve() != owned_stage
                or stage.is_symlink()
                or stage.is_junction()
            ):
                raise ValueError("Staging directory moved outside publisher ownership")
            shutil.rmtree(stage)
