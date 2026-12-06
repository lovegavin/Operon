"""Environment lookup paths that do not depend on an installed desktop profile."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from operon import environments


def _python(stem: str) -> Path:
    path = stem / ("python.exe" if os.name == "nt" else "bin/python")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    path.chmod(0o755)
    return path


def test_operon_environments_root_override_wins(tmp_path, monkeypatch):
    root = tmp_path / "managed-environments"
    expected = _python(root / "core")
    monkeypatch.setenv("OPERON_ENVIRONMENTS_ROOT", str(root))
    monkeypatch.delenv("OPERON_ENV_CORE", raising=False)

    assert environments.root() == root
    assert environments.resolve("core") == expected


def test_installed_library_layout_is_used_without_environment_variable(tmp_path, monkeypatch):
    library = tmp_path / "versions" / "5.12.59-abc" / "library"
    expected = _python(library / "environments" / "core")
    monkeypatch.delenv("OPERON_ENVIRONMENTS_ROOT", raising=False)
    monkeypatch.delenv("OPERON_ENV_CORE", raising=False)
    monkeypatch.setattr("operon.installation.library_root", lambda: library)

    assert environments.resolve("core") == expected
