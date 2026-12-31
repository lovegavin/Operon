"""6.0 stable-root guarantees: library, workspace and one-time migration."""
import json
import os
from pathlib import Path

import pytest

from operonsi import installation


def _legacy_library(version: Path, name: str = "imported-1") -> Path:
    library = version / "library"
    (library / "libraries" / name).mkdir(parents=True)
    (library / "libraries" / name / "code.py").write_text("VALUE = 1\n", encoding="utf-8")
    (library / "registry.json").write_text(json.dumps({"operators": [name]}), encoding="utf-8")
    return library


def test_desktop_version_tree_uses_the_stable_data_root(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    app = tmp_path / "OperonSI Studio"
    version = app / "versions" / "6.0.0-abc"
    legacy = _legacy_library(version)

    assert installation.installed_root(version) == app
    assert installation.stable_root(version) == app / "data"
    assert installation.library_root(version) == app / "data" / "library"
    # Migration copies and keeps the replaced version directory readable.
    assert (legacy / "registry.json").is_file()
    assert (app / "data" / "library" / ".migrated-from").read_text(encoding="utf-8") == str(legacy)


def _locator(root: Path, product=None) -> Path:
    record = {"schema_version": 1, "isolated": True,
              "profile_id": "a" * 32, "product": "OperonSI"}
    if product is not None:
        record["product"] = product
    path = root / "operonsi-install.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_locator_product_names_are_normalized(tmp_path):
    app = tmp_path / "OperonSI Studio"
    app.mkdir()
    locator = _locator(app)
    assert installation.profile_namespace(app) == ".operonsi"
    assert installation.profile_id(app) == "a" * 32

    locator.unlink()
    _locator(app, "OperonSI")
    assert installation.profile_namespace(app) == ".operonsi"

    locator.unlink()
    _locator(app, "something-else")
    with pytest.raises(ValueError, match="Unknown installation product"):
        installation.profile_namespace(app)


def test_managed_code_tree_uses_managed_data(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    managed = tmp_path / "OperonSI" / "managed-v1"
    code = managed / "code-1234"
    _legacy_library(code, "remote-1")

    assert installation.installed_root(code) == managed
    assert installation.stable_root(code) == managed / "data"
    assert installation.library_root(code) == managed / "data" / "library"
    assert (managed / "data" / "library" / "libraries" / "remote-1").is_dir()


def test_explicit_stable_root_override(tmp_path, monkeypatch):
    stable = tmp_path / "stable-data"
    monkeypatch.setenv("OPERONSI_STABLE_ROOT", str(stable))
    version = tmp_path / "app" / "versions" / "6.0.0-abc"
    (version / "runtime").mkdir(parents=True)
    _legacy_library(version, "override-1")

    assert installation.stable_root(version) == stable.resolve()
    assert installation.library_root(version) == stable.resolve() / "library"


def test_workspace_defaults_to_the_sibling_of_the_app_root(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    version = tmp_path / "app" / "versions" / "6.0.0-abc"
    version.mkdir(parents=True)
    sibling = tmp_path / "workspace"
    sibling.mkdir()

    # D-1: the workspace is a sibling of APP_ROOT (design section 14).
    assert installation.workspace_root(version) == sibling
    assert sibling.is_dir()


def test_sibling_workspace_resolves(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    app = tmp_path / "OperonSI Studio"
    version = app / "versions" / "6.0.0-abc"
    version.mkdir(parents=True)
    (app / "data").mkdir()
    sibling = tmp_path / "workspace"
    sibling.mkdir()
    (app / "data" / "installation.json").write_text(
        json.dumps({"workspace": str(sibling)}), encoding="utf-8"
    )

    # Red until M2.5: installation.py still rejects paths outside the app root.
    assert installation.workspace_root(version) == sibling


def test_workspace_outside_the_installation_parent_is_rejected(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    app = tmp_path / "app"
    version = app / "versions" / "6.0.0-abc"
    version.mkdir(parents=True)
    (app / "data").mkdir()
    outside = (tmp_path.parent / "outside-workspace").resolve()
    (app / "data" / "installation.json").write_text(
        json.dumps({"workspace": str(outside)}), encoding="utf-8"
    )

    with pytest.raises((ValueError, OSError)):
        installation.workspace_root(version)


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions required to force a migration failure")
def test_failed_library_migration_keeps_both_trees(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    app = tmp_path / "OperonSI Studio"
    version = app / "versions" / "6.0.0-abc"
    legacy = _legacy_library(version)
    stable = app / "data" / "library"
    stable.mkdir(parents=True)
    stable.chmod(0o555)
    try:
        with pytest.raises(OSError):
            installation.library_root(version)
        # The legacy copy stays readable and no completion marker is claimed.
        assert (legacy / "registry.json").is_file()
        assert not (stable / ".migrated-from").exists()
    finally:
        stable.chmod(0o755)


def test_repeated_resolution_does_not_recopy_the_library(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERONSI_STABLE_ROOT", raising=False)
    version = tmp_path / "app" / "versions" / "6.0.0-abc"
    _legacy_library(version)
    stable = tmp_path / "app" / "data" / "library"

    assert installation.library_root(version) == stable
    (stable / "registry.json").write_text('{"operators": []}', encoding="utf-8")
    assert installation.library_root(version) == stable
    assert json.loads((stable / "registry.json").read_text(encoding="utf-8")) == {"operators": []}
