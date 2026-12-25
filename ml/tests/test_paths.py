import os
import subprocess
from pathlib import Path

import pytest

from wastewise_ml.paths import DatasetIdentity, data_root, relative_path, under


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "Upper",
        "-lead",
        "trail-",
        "CON",
        "aux",
        "com1",
        "lpt9",
        "a_b",
        ".",
        "..",
        "a" * 64,
        "abc ",
        "c:",
    ],
)
def test_invalid_dataset_id(bad: str) -> None:
    with pytest.raises(ValueError):
        DatasetIdentity("interim", "source", bad, "v1")


@pytest.mark.parametrize("bad", ["v0", "v01", "1", "V1", "v-1", "v1 ", "v" + "1" * 63])
def test_invalid_version(bad: str) -> None:
    with pytest.raises(ValueError):
        DatasetIdentity("interim", "source", "dataset", bad)


@pytest.mark.parametrize(
    "bad",
    [
        "/absolute",
        "a//b",
        "a/../b",
        "a/./b",
        "a\\b",
        "C:/a",
        "C:relative",
        "//host/share",
        "a/nul.csv",
        "a/COM¹.txt",
        "a/aux .csv",
        "a/x.",
        "a/x ",
        "a/x:y",
        "a/x\x00",
    ],
)
def test_reject_unsafe_artifact_path(bad: str) -> None:
    with pytest.raises(ValueError):
        relative_path(bad)


def test_relative_root_and_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("WASTEWISE_DATA_ROOT", raising=False)
    with pytest.raises(ValueError):
        data_root()
    monkeypatch.setenv("WASTEWISE_DATA_ROOT", "relative-env")
    assert data_root() == tmp_path / "relative-env"
    assert data_root(Path("explicit")) == tmp_path / "explicit"
    identity = DatasetIdentity("interim", "source", "dataset", "v923")
    assert identity.path(data_root()) == tmp_path / "relative-env/interim/source/dataset/v923"
    assert relative_path("subdir/Valid 名称.csv") == "subdir/Valid 名称.csv"


def test_reject_link_escaping_data_root(tmp_path: Path) -> None:
    root, other = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    other.mkdir()
    link = root / "escape"
    try:
        link.symlink_to(other, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        process = subprocess.run(
            ["cmd.exe", "/c", "mklink", "/J", str(link), str(other)],
            capture_output=True,
            check=False,
        )
        if process.returncode:
            pytest.skip("Workspace cannot create a symbolic link or junction")
    try:
        with pytest.raises(ValueError, match="escapes"):
            under(root, "escape/file.parquet")
    finally:
        if link.is_symlink():
            link.unlink()
        else:
            link.rmdir()
