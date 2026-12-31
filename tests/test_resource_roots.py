"""Regression tests for resource download roots."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from src.web.resource_api import _ensure_directory


def test_ensure_directory_creates_nested_parents(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "proteinmpnn"
    assert _ensure_directory(target) == target
    assert target.is_dir()


def test_ensure_directory_recreates_a_dangling_link_target(tmp_path: Path) -> None:
    link = tmp_path / "resources"
    gone = tmp_path / "gone"
    try:
        link.symlink_to(gone, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available")
    assert not link.is_dir()
    target = _ensure_directory(link / "proteinmpnn")
    assert target.is_dir()
    assert gone.is_dir()
    (target / "marker.txt").write_text("ok", encoding="utf-8")
    assert (gone / "proteinmpnn" / "marker.txt").read_text(encoding="utf-8") == "ok"


@pytest.mark.skipif(os.name != "nt", reason="junctions are Windows-only")
def test_ensure_directory_recreates_a_dangling_junction_target(tmp_path: Path) -> None:
    target = tmp_path / "relocated" / "operonsi-resources"
    link = tmp_path / "resources"
    created = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        cwd=tmp_path, capture_output=True)
    if created.returncode != 0:
        pytest.skip(f"junctions are not available: {created.stderr}")
    assert not link.is_dir()
    repaired = _ensure_directory(link)
    assert repaired.is_dir()
    assert target.is_dir()
    (repaired / "marker.txt").write_text("ok", encoding="utf-8")
    assert (target / "marker.txt").read_text(encoding="utf-8") == "ok"
