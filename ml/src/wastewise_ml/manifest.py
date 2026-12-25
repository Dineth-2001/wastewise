"""Strict, versioned metadata and deterministic dataset fingerprints."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit
from uuid import UUID

from .contracts import SCHEMA_ID, SCHEMA_VERSION, SOURCE_OBSERVATIONS, iso_date
from .paths import DatasetIdentity, Stage, portable_component, relative_path, slug, under

type JsonValue = None | bool | int | str | list[JsonValue] | dict[str, JsonValue]

MANIFEST_VERSION = 1
MAX_JSON_BYTES = 2 * 1024 * 1024
HASH = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
UTC_INSTANT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z")


def duplicate_keys(items: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON object key")
        result[key] = value
    return result


def reject_number(_: str) -> object:
    raise ValueError("JSON numbers must be integers; use strings for decimal configuration")


def decode_json(data: bytes) -> object:
    if len(data) > MAX_JSON_BYTES:
        raise ValueError("Metadata JSON exceeds the size limit")
    try:
        return cast(
            object,
            json.loads(
                data.decode("utf-8"),
                object_pairs_hook=duplicate_keys,
                parse_float=reject_number,
                parse_constant=reject_number,
            ),
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Invalid UTF-8 metadata JSON") from None


def read_json(path: Path) -> object:
    with path.open("rb") as file:
        return decode_json(file.read(MAX_JSON_BYTES + 1))


def canonical_json(value: object) -> bytes:
    return json.dumps(
        config(value, tuples=True),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def sha256_json(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def file_digest(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as file:
        while block := file.read(1024 * 1024):
            size += len(block)
            digest.update(block)
    return size, digest.hexdigest()


def implementation_digest(root: Path, paths: Iterable[str]) -> str:
    names = sorted(relative_path(name) for name in paths)
    if not names or len({name.casefold() for name in names}) != len(names):
        raise ValueError("Provide unique transformation file paths")
    return sha256_json(
        {
            "format": "wastewise-implementation-v1",
            "files": [[name, *file_digest(under(root, name))] for name in names],
        }
    )


def keys(value: object, fields: str) -> dict[str, object]:
    if type(value) is not dict or value.keys() != set(fields.split()):
        raise ValueError(f"Expected exactly these metadata fields: {fields}")
    return cast(dict[str, object], value)


def array(value: object) -> list[object]:
    if type(value) is not list:
        raise ValueError("Expected a JSON array")
    return cast(list[object], value)


def text(value: object, *, maximum: int = 2048) -> str:
    if type(value) is not str or not value.strip() or len(value) > maximum:
        raise ValueError("Invalid metadata text")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise ValueError("Invalid Unicode in metadata") from None
    if any(ord(char) < 32 for char in value):
        raise ValueError("Invalid control character in metadata")
    return value


def optional_text(value: object) -> str | None:
    return None if value is None else text(value)


def integer(value: object, minimum: int = 0) -> int:
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        raise ValueError("Invalid metadata integer")
    return value


def choice(value: object, options: tuple[str, ...]) -> str:
    value = text(value)
    if value not in options:
        raise ValueError("Unsupported metadata value")
    return value


def digest(value: object) -> str:
    value = text(value)
    if not HASH.fullmatch(value):
        raise ValueError("Expected a lowercase SHA-256 digest")
    return value


def location(value: object) -> str | None:
    if value is None:
        return None
    value = text(value)
    try:
        uri = urlsplit(value)
        _ = uri.port
    except ValueError:
        raise ValueError("Invalid source or terms URL") from None
    if (
        uri.scheme != "https"
        or not uri.hostname
        or uri.username is not None
        or uri.password is not None
        or uri.query
        or uri.fragment
        or "?" in value
        or "#" in value
        or "\\" in value
        or any(char.isspace() for char in value)
    ):
        raise ValueError("Use a credential-free HTTPS URL without query or fragment")
    return value


def config(value: object, depth: int = 0, *, tuples: bool = False) -> JsonValue:
    if depth > 32:
        raise ValueError("Transformation configuration is too deeply nested")
    if value is None or type(value) is bool:
        return value
    if type(value) is str:
        value.encode("utf-8")
        return value
    if type(value) is int:
        return integer(value, -(2**63))
    if type(value) is list or (tuples and type(value) is tuple):
        return [config(entry, depth + 1, tuples=tuples) for entry in value]
    if type(value) is dict:
        return {text(key): config(entry, depth + 1, tuples=tuples) for key, entry in value.items()}
    raise ValueError("Unsupported transformation configuration value")


def identity(value: object) -> DatasetIdentity:
    fields = keys(value, "stage source_id dataset_id version")
    return DatasetIdentity(
        cast(Stage, choice(fields["stage"], ("interim", "processed"))),
        text(fields["source_id"]),
        text(fields["dataset_id"]),
        text(fields["version"]),
    )


@dataclass(frozen=True)
class File:
    path: str
    size: int
    sha256: str

    @classmethod
    def parse(cls, value: object) -> File:
        fields = keys(value, "path size sha256")
        return cls(
            relative_path(text(fields["path"])), integer(fields["size"]), digest(fields["sha256"])
        )

    @classmethod
    def measure(cls, root: Path, name: str) -> File:
        return cls(name, *file_digest(under(root, name)))

    def verify(self, root: Path) -> None:
        if self.measure(root, self.path) != self:
            raise ValueError("Artifact size or checksum mismatch")


@dataclass(frozen=True)
class Part:
    file: File
    row_count: int

    @classmethod
    def parse(cls, value: object) -> Part:
        fields = keys(value, "file row_count")
        return cls(File.parse(fields["file"]), integer(fields["row_count"], 1))


@dataclass(frozen=True)
class Upstream:
    dataset: DatasetIdentity
    fingerprint: str
    role: str

    @classmethod
    def parse(cls, value: object) -> Upstream:
        fields = keys(value, "dataset fingerprint role")
        return cls(
            identity(fields["dataset"]),
            digest(fields["fingerprint"]),
            choice(fields["role"], ("observations", "parameters", "reference")),
        )


@dataclass(frozen=True)
class Source:
    source_type: str
    observation_type: str
    description: str
    location: str | None
    release_id: str
    date_policy: str

    @classmethod
    def parse(cls, value: object) -> Source:
        fields = keys(
            value, "source_type observation_type description location release_id date_policy"
        )
        kind, observation = text(fields["source_type"]), text(fields["observation_type"])
        if SOURCE_OBSERVATIONS.get(kind) != observation:
            raise ValueError("Unsupported source and observation combination")
        return cls(
            kind,
            observation,
            text(fields["description"]),
            location(fields["location"]),
            slug(text(fields["release_id"])),
            text(fields["date_policy"]),
        )


@dataclass(frozen=True)
class Transformation:
    version: str
    configuration: dict[str, JsonValue]
    implementation_sha256: str
    lock_sha256: str

    @classmethod
    def parse(cls, value: object) -> Transformation:
        fields = keys(value, "version configuration implementation_sha256 lock_sha256")
        configuration = config(fields["configuration"])
        if not isinstance(configuration, dict):
            raise ValueError("Transformation configuration must be a JSON object")
        return cls(
            slug(text(fields["version"])),
            configuration,
            digest(fields["implementation_sha256"]),
            digest(fields["lock_sha256"]),
        )


@dataclass(frozen=True)
class Usage:
    redistribution: str
    terms_url: str | None
    terms_revision: str | None
    notes: str

    @classmethod
    def parse(cls, value: object) -> Usage:
        fields = keys(value, "redistribution terms_url terms_revision notes")
        redistribution = choice(
            fields["redistribution"], ("undetermined", "prohibited", "permitted")
        )
        terms_url = location(fields["terms_url"])
        revision = optional_text(fields["terms_revision"])
        if redistribution == "permitted" and (terms_url is None or revision is None):
            raise ValueError(
                "Record the applicable terms before declaring redistribution permitted"
            )
        return cls(redistribution, terms_url, revision, text(fields["notes"]))


@dataclass(frozen=True)
class Recipe:
    dataset: DatasetIdentity
    source: Source
    raw_files: tuple[File, ...]
    upstream: tuple[Upstream, ...]
    transformation: Transformation
    usage: Usage

    @classmethod
    def parse(cls, value: object) -> Recipe:
        fields = keys(value, "dataset source raw_files upstream transformation usage")
        dataset = identity(fields["dataset"])
        if dataset.stage != "interim":
            raise ValueError("Only interim daily sales are supported")
        source = Source.parse(fields["source"])
        files = tuple(File.parse(entry) for entry in array(fields["raw_files"]))
        if len({entry.path.casefold() for entry in files}) != len(files):
            raise ValueError("Repeated raw file path")
        upstream = tuple(Upstream.parse(entry) for entry in array(fields["upstream"]))
        if len({(entry.dataset, entry.role) for entry in upstream}) != len(upstream):
            raise ValueError("Repeated upstream dataset and role")
        if dataset in {entry.dataset for entry in upstream}:
            raise ValueError("A dataset cannot be its own upstream input")
        if source.source_type != "synthetic" and not (files or upstream):
            raise ValueError("Observed sales require a raw artifact or upstream dataset")
        return cls(
            dataset,
            source,
            files,
            upstream,
            Transformation.parse(fields["transformation"]),
            Usage.parse(fields["usage"]),
        )

    def checked(self) -> Recipe:
        config(self.transformation.configuration)
        return self.parse(decode_json(canonical_json(asdict(self))))

    def fingerprint(self) -> str:
        return sha256_json(
            {
                "format": "wastewise-recipe-v1",
                "dataset": asdict(self.dataset),
                "schema": [SCHEMA_ID, SCHEMA_VERSION],
                "source_type": self.source.source_type,
                "observation_type": self.source.observation_type,
                "source_release": self.source.release_id,
                "date_policy": self.source.date_policy,
                "raw_files": [
                    asdict(entry) for entry in sorted(self.raw_files, key=lambda entry: entry.path)
                ],
                "upstream": [
                    asdict(entry)
                    for entry in sorted(
                        self.upstream,
                        key=lambda entry: (
                            entry.dataset.relative,
                            entry.role,
                            entry.fingerprint,
                        ),
                    )
                ],
                "transformation": asdict(self.transformation),
                "usage": [
                    self.usage.redistribution,
                    self.usage.terms_url,
                    self.usage.terms_revision,
                ],
            }
        )


def publication_fingerprint(recipe_digest: str, logical_digest: str) -> str:
    return sha256_json(
        {
            "format": "wastewise-dataset-v1",
            "recipe": recipe_digest,
            "logical": logical_digest,
        }
    )


@dataclass(frozen=True)
class Manifest:
    manifest_version: int
    data_schema: str
    data_schema_version: int
    recipe: Recipe
    run_id: str
    created_at: str
    git_commit: str | None
    git_dirty: bool | None
    parts: tuple[Part, ...]
    quality: File
    row_count: int
    date_min: str
    date_max: str
    limitations: tuple[str, ...]
    recipe_sha256: str
    logical_sha256: str
    fingerprint: str

    def to_bytes(self) -> bytes:
        return canonical_json(asdict(self)) + b"\n"

    @classmethod
    def parse(cls, value: object) -> Manifest:
        fields = keys(
            value,
            (
                "manifest_version data_schema data_schema_version recipe run_id created_at "
                "git_commit git_dirty parts quality row_count date_min date_max limitations "
                "recipe_sha256 logical_sha256 fingerprint"
            ),
        )
        if (
            integer(fields["manifest_version"]) != MANIFEST_VERSION
            or text(fields["data_schema"]) != SCHEMA_ID
            or integer(fields["data_schema_version"]) != SCHEMA_VERSION
        ):
            raise ValueError("Unsupported manifest or data schema version")
        recipe = Recipe.parse(fields["recipe"])
        run_id = text(fields["run_id"])
        try:
            parsed_run = UUID(run_id)
        except ValueError:
            raise ValueError("Invalid run UUID") from None
        if str(parsed_run) != run_id or parsed_run.int == 0:
            raise ValueError("Invalid run UUID")
        created = text(fields["created_at"])
        if not UTC_INSTANT.fullmatch(created):
            raise ValueError("Expected a UTC creation timestamp ending in Z")
        try:
            datetime.fromisoformat(created)
        except ValueError:
            raise ValueError("Invalid UTC creation timestamp") from None
        commit = optional_text(fields["git_commit"])
        dirty = fields["git_dirty"]
        if commit is not None and not COMMIT.fullmatch(commit):
            raise ValueError("Invalid Git commit")
        if dirty is not None and type(dirty) is not bool:
            raise ValueError("Expected a boolean Git dirty flag")
        parts = tuple(Part.parse(entry) for entry in array(fields["parts"]))
        if not parts or any(
            part.file.path != f"part-{index:05d}.parquet" or index > 99999
            for index, part in enumerate(parts)
        ):
            raise ValueError("Parts must be in contiguous canonical order")
        quality = File.parse(fields["quality"])
        if quality.path != "quality.json":
            raise ValueError("Unexpected quality report path")
        rows = integer(fields["row_count"], 1)
        if sum(part.row_count for part in parts) != rows:
            raise ValueError("Manifest row count disagrees with part counts")
        low, high = text(fields["date_min"]), text(fields["date_max"])
        if iso_date(low) > iso_date(high):
            raise ValueError("Invalid manifest date coverage")
        recipe_hash = digest(fields["recipe_sha256"])
        logical_hash = digest(fields["logical_sha256"])
        fingerprint = digest(fields["fingerprint"])
        if (
            recipe.fingerprint() != recipe_hash
            or publication_fingerprint(recipe_hash, logical_hash) != fingerprint
        ):
            raise ValueError("Manifest fingerprint mismatch")
        return cls(
            MANIFEST_VERSION,
            SCHEMA_ID,
            SCHEMA_VERSION,
            recipe,
            run_id,
            created,
            commit,
            dirty,
            parts,
            quality,
            rows,
            low,
            high,
            tuple(text(entry) for entry in array(fields["limitations"])),
            recipe_hash,
            logical_hash,
            fingerprint,
        )


def safe_manifest_path(folder: Path) -> Path:
    name = "manifest.json"
    portable_component(name)
    return under(folder, name)
