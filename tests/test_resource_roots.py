"""Regression tests for resource download roots."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from web.resource_api import _ensure_directory


def test_ensure_directory_creates_nested_parents(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "proteinmpnn"
    assert _ensure_directory(target) == target
    assert target.is_dir()


def test_ensure_directory_replaces_dangling_link(tmp_path: Path) -> None:
    link = tmp_path / "resources"
    try:
        link.symlink_to(tmp_path / "gone", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available")
    assert not link.is_dir()
    target = _ensure_directory(link / "proteinmpnn")
    assert target.is_dir()
    (target / "marker.txt").write_text("ok", encoding="utf-8")
    assert not link.is_symlink()