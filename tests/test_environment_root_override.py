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
    monkeypatch.setattr(environments, "_install_root", lambda prefix: None)

    assert environments.resolve("core") == expected


def test_stable_root_beside_installation_json_survives_upgrades(tmp_path, monkeypatch):
    install = tmp_path / "Operon Studio" / "Operon"
    (install / "versions").mkdir(parents=True)
    (install / "installation.json").write_text("{}", encoding="utf-8")
    prefix = install / "versions" / "5.13.2-abc" / "runtime" / "python"
    prefix.mkdir(parents=True)
    expected = _python(install / "environments" / "core")
    library = install / "versions" / "5.13.2-abc" / "library"
    _python(library / "environments" / "core")
    monkeypatch.delenv("OPERON_ENVIRONMENTS_ROOT", raising=False)
    monkeypatch.delenv("OPERON_ENV_CORE", raising=False)
    monkeypatch.setattr(environments, "_install_root", lambda value: install)
    monkeypatch.setattr("operon.installation.library_root", lambda: library)

    # A new version replaces the version directory, so interpreters kept there
    # would vanish on upgrade; the stable root beside installation.json wins.
    assert environments.root() == install / "environments"
    assert environments.resolve("core") == expected


def test_upgrade_reads_interpreters_from_the_previous_version_tree(tmp_path, monkeypatch):
    install = tmp_path / "Operon Studio" / "Operon"
    (install / "versions").mkdir(parents=True)
    (install / "installation.json").write_text("{}", encoding="utf-8")
    # The stable root exists on upgraded installs but only holds the package
    # cache until the installer migrates interpreters into it.
    (install / "environments" / "mamba").mkdir(parents=True)
    (install / "environments" / "packages").mkdir()
    old_library = install / "versions" / "5.13.2-abc" / "library"
    expected = _python(old_library / "environments" / "core")
    monkeypatch.delenv("OPERON_ENVIRONMENTS_ROOT", raising=False)
    monkeypatch.delenv("OPERON_ENV_CORE", raising=False)
    monkeypatch.setattr(environments, "_install_root", lambda value: install)
    monkeypatch.setattr("operon.installation.library_root", lambda: old_library)

    assert environments.root() == old_library / "environments"
    assert environments.resolve("core") == expected


def test_stable_root_wins_once_the_version_tree_is_gone(tmp_path, monkeypatch):
    install = tmp_path / "Operon Studio" / "Operon"
    (install / "versions").mkdir(parents=True)
    (install / "installation.json").write_text("{}", encoding="utf-8")
    expected = _python(install / "environments" / "core")
    monkeypatch.delenv("OPERON_ENVIRONMENTS_ROOT", raising=False)
    monkeypatch.delenv("OPERON_ENV_CORE", raising=False)
    monkeypatch.setattr(environments, "_install_root", lambda value: install)
    monkeypatch.setattr("operon.installation.library_root", lambda: install / "versions" / "5.13.3-def" / "library")

    assert environments.root() == install / "environments"
    assert environments.resolve("core") == expected
