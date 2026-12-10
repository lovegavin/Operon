"""The installed build identity must be reproducible, not a random GUID."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_version_directory_comes_from_the_tree_fingerprint() -> None:
    source = (ROOT / "installer" / "InstallEngine.cs").read_text(encoding="utf-8-sig")
    assert 'Guid.NewGuid().ToString("N")[..12]' not in source
    assert "TreeFingerprint(root, installUuid)" in source
    assert "spec.Version + \"-\"" in source
