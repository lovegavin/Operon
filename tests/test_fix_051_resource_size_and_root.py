"""FIX-051: report real on-disk bytes and never crash on an occupied root."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.web import resource_api


class _Fetch:
    def __init__(self, target: Path):
        self.target = target

    def _target_root(self, resource, root):
        return self.target


def test_directory_tree_bytes_are_counted(tmp_path: Path):
    root = tmp_path / "esm2"
    (root / "weights").mkdir(parents=True)
    (root / "weights" / "a.pt").write_bytes(b"a" * 100)
    (root / "b.txt").write_bytes(b"b" * 20)
    assert resource_api._size_bytes(root, ["weights", "b.txt"]) == 120


def test_in_flight_partial_download_is_counted(tmp_path: Path):
    root = tmp_path / "ccd"
    root.mkdir()
    (root / "components.cif.part").write_bytes(b"x" * 4096)
    assert resource_api._size_bytes(root, ["components.cif"]) == 4096


def test_missing_declared_file_reports_zero(tmp_path: Path):
    root = tmp_path / "proteinmpnn"
    root.mkdir()
    assert resource_api._size_bytes(root, ["vanilla_model_weights/v_48_020.pt"]) == 0


def test_empty_names_measure_the_whole_tree(tmp_path: Path):
    root = tmp_path / "tree"
    (root / "x").mkdir(parents=True)
    (root / "x" / "one.bin").write_bytes(b"1" * 7)
    (root / "two.bin").write_bytes(b"2" * 3)
    assert resource_api._size_bytes(root, []) == 10


def test_occupied_fallback_root_is_reported_precisely(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"file")
    fallback = tmp_path / ".local" / "share" / "operonsi" / "resources" / "ccd"
    fallback.parent.mkdir(parents=True)
    fallback.write_bytes(b"occupied by a dangling junction or a file")
    with pytest.raises(FileExistsError) as error:
        resource_api._writable_root(_Fetch(blocker / "child"),
                                    SimpleNamespace(id="ccd"), None, lambda _m: None)
    assert "exists and is not a directory" in str(error.value)


def test_writable_fallback_directory_is_used(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"file")
    messages = []
    chosen = resource_api._writable_root(_Fetch(blocker / "child"),
                                        SimpleNamespace(id="ccd"), None, messages.append)
    assert chosen == tmp_path / ".local" / "share" / "operonsi" / "resources" / "ccd"
    assert chosen.is_dir()
    assert messages and messages[0].startswith("ROOT ")
