"""Environments live in the stable root and survive an upgrade."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from operonsi import environments


def _python(stem: Path) -> Path:
    path = stem / ("python.exe" if os.name == "nt" else "bin/python")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    path.chmod(0o755)
    return path


@pytest.fixture(autouse=True)
def _clean_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_ENVIRONMENTS_ROOT", raising=False)
    monkeypatch.delenv("OPERONSI_ENV_CORE", raising=False)
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    environments._ADOPTED.clear()
    yield
    environments._ADOPTED.clear()


def _desktop_layout(monkeypatch, tmp_path):
    """A desktop install: ``<app>/versions/<ver>`` and ``<app>/data``."""
    app = tmp_path / "OperonSI Studio"
    (app / "versions" / "5.13.5-abc" / "runtime" / "python").mkdir(parents=True)
    monkeypatch.setattr("operonsi.installation.installed_root", lambda code_root=None: app)
    monkeypatch.setattr("operonsi.installation.stable_root", lambda code_root=None: app / "data")
    return app


def _managed_layout(monkeypatch, tmp_path):
    """A managed server install: ``<root>/managed-v1/code-<id>``."""
    root = tmp_path / "OperonSI"
    (root / "managed-v1" / "code-abc" / "runtime").mkdir(parents=True)
    monkeypatch.setattr("operonsi.installation.installed_root",
                        lambda code_root=None: root / "managed-v1")
    monkeypatch.setattr("operonsi.installation.stable_root",
                        lambda code_root=None: root / "managed-v1" / "data")
    return root


def test_operonsi_environments_root_override_wins(tmp_path, monkeypatch):
    root = tmp_path / "managed-environments"
    expected = _python(root / "core")
    monkeypatch.setenv("OPERONSI_ENVIRONMENTS_ROOT", str(root))

    assert environments.root() == root
    assert environments.resolve("core") == expected


def test_desktop_layout_moves_environments_into_the_stable_root(tmp_path, monkeypatch):
    app = _desktop_layout(monkeypatch, tmp_path)
    legacy = _python(app / "versions" / "5.13.5-abc" / "library" / "environments" / "core")
    target = app / "data" / "environments"

    assert environments.root() == target
    assert environments.resolve("core") == target / "core" / ("python.exe" if os.name == "nt" else "bin/python")
    # The old tree stays readable until the next successful upgrade.
    assert legacy.is_file()
    marker = json.loads((target / "core" / "operonsi-environment.json").read_text(encoding="utf-8"))
    assert marker["schema"] == 1
    assert marker["installed"] is True
    assert marker["interpreter"] == "bin/python" if os.name != "nt" else "python.exe"
    assert marker["migrated_from"].endswith(str(Path("library") / "environments" / "core"))
    assert len(marker["fingerprint"]) == 64


def test_managed_layout_keeps_data_when_the_code_tree_is_replaced(tmp_path, monkeypatch):
    root = _managed_layout(monkeypatch, tmp_path)
    legacy_dir = root / "managed-v1" / "code-abc" / "library" / "environments" / "core"
    _python(legacy_dir)
    target = root / "managed-v1" / "data" / "environments"

    assert environments.root() == target
    assert environments.resolve("core") == target / "core" / ("python.exe" if os.name == "nt" else "bin/python")

    # Replacing code-abc must not take the environment with it.
    import shutil
    shutil.rmtree(root / "managed-v1" / "code-abc")
    environments._ADOPTED.clear()
    assert environments.root() == target
    assert environments.resolve("core") == target / "core" / ("python.exe" if os.name == "nt" else "bin/python")


def test_migration_is_idempotent_across_repeated_resolution(tmp_path, monkeypatch):
    app = _desktop_layout(monkeypatch, tmp_path)
    legacy = _python(app / "versions" / "5.13.5-abc" / "library" / "environments" / "core")
    target = app / "data" / "environments"

    assert environments.root() == target
    first = (target / "core" / "operonsi-environment.json").read_text(encoding="utf-8")
    assert environments.root() == target
    assert (target / "core" / "operonsi-environment.json").read_text(encoding="utf-8") == first

    # Even with the source gone a fresh process resolves from the stable root.
    legacy.unlink()
    environments._ADOPTED.clear()
    assert environments.root() == target
    assert environments.resolve("core") == target / "core" / ("python.exe" if os.name == "nt" else "bin/python")


def test_migration_failure_keeps_the_legacy_layout_readable(tmp_path, monkeypatch):
    app = _desktop_layout(monkeypatch, tmp_path)
    legacy = _python(app / "versions" / "5.13.5-abc" / "library" / "environments" / "core")
    target = app / "data" / "environments"

    def fail(*args, **kwargs):
        raise OSError("copy failed")

    monkeypatch.setattr(environments.shutil, "copytree", fail)
    assert environments.root() == target
    assert not (target / "core").exists()
    assert json.loads((target / ".migration-pending").read_text(encoding="utf-8")) == ["core"]
    # The old interpreter stays reachable and nothing is reported installed.
    assert environments.resolve("core") == legacy
    assert environments.environment_marker(target / "core").get("installed") is not True

    # A later start retries the copy and clears the pending marker.
    monkeypatch.undo()
    monkeypatch.setattr("operonsi.installation.installed_root", lambda code_root=None: app)
    monkeypatch.setattr("operonsi.installation.stable_root", lambda code_root=None: app / "data")
    environments._ADOPTED.clear()
    assert environments.root() == target
    assert (target / "core" / "operonsi-environment.json").is_file()
    assert not (target / ".migration-pending").exists()


def test_directories_without_an_interpreter_are_not_adopted(tmp_path, monkeypatch):
    app = _desktop_layout(monkeypatch, tmp_path)
    partial = app / "versions" / "5.13.5-abc" / "library" / "environments" / "core"
    partial.mkdir(parents=True)
    (partial / "operonsi-environment.json").write_text(
        json.dumps({"schema": 1, "installed": True}), encoding="utf-8")
    target = app / "data" / "environments"

    assert environments.root() == target
    assert not (target / "core").exists()
    assert environments.resolve("core") is None


def test_marker_records_the_interpreter_identity(tmp_path):
    directory = tmp_path / "core"
    _python(directory)
    (directory / "pyvenv.cfg").write_text("home = /python\n", encoding="utf-8")

    marker = environments.mark_environment(directory)

    assert marker["installed"] is True
    assert marker["schema"] == 1
    assert len(marker["fingerprint"]) == 64
    assert environments.environment_marker(directory)["fingerprint"] == marker["fingerprint"]
