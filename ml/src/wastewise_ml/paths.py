"""Portable dataset identities and containment under a configured local root."""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Stage = Literal["interim", "processed"]
SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
VERSION = re.compile(r"v[1-9][0-9]{0,61}")
DEVICES = {"con", "prn", "aux", "nul", "conin$", "conout$"} | {
    f"{prefix}{digit}" for prefix in ("com", "lpt") for digit in "123456789¹²³"
}


def portable_component(value: str) -> str:
    if (
        type(value) is not str
        or value in ("", ".", "..")
        or value.endswith((".", " "))
        or any(ord(char) < 32 or char in '<>:"/\\|?*' for char in value)
        or value.split(".", 1)[0].rstrip(" ").casefold() in DEVICES
    ):
        raise ValueError("Unsafe portable path component")
    try:
        if len(value.encode("utf-8")) > 255:
            raise ValueError("Portable path component exceeds 255 UTF-8 bytes")
    except UnicodeError:
        raise ValueError("Invalid Unicode path component") from None
    return value


def slug(value: str) -> str:
    if not SLUG.fullmatch(portable_component(value)):
        raise ValueError("Expected a lowercase portable slug")
    return value


def relative_path(value: str) -> str:
    if type(value) is not str:
        raise ValueError("Expected a portable relative path")
    for part in value.split("/"):
        portable_component(part)
    return value


def under(root: Path, relative: str) -> Path:
    root = root.resolve()
    path = root.joinpath(*relative_path(relative).split("/"))
    if not path.resolve().is_relative_to(root):
        raise ValueError("Path escapes the dataset root")
    return path


def data_root(explicit: Path | str | None = None) -> Path:
    value = explicit if explicit is not None else os.environ.get("WASTEWISE_DATA_ROOT")
    if value is None or value == "":
        raise ValueError("Provide a data root or set WASTEWISE_DATA_ROOT")
    return Path(value).resolve()


@dataclass(frozen=True)
class DatasetIdentity:
    stage: Stage
    source_id: str
    dataset_id: str
    version: str

    def __post_init__(self) -> None:
        if self.stage not in ("interim", "processed"):
            raise ValueError("Unknown dataset stage")
        slug(self.source_id)
        slug(self.dataset_id)
        if not VERSION.fullmatch(portable_component(self.version)):
            raise ValueError("Expected a version such as v1")

    @property
    def relative(self) -> str:
        return f"{self.stage}/{self.source_id}/{self.dataset_id}/{self.version}"

    def path(self, root: Path) -> Path:
        return under(root, self.relative)


def raw_path(root: Path, source_id: str, release_id: str, name: str) -> Path:
    return under(root, f"raw/{slug(source_id)}/{slug(release_id)}/{relative_path(name)}")
