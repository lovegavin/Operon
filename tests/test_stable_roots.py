"""6.0 stable-root guarantees: library, workspace and one-time migration."""
import json
from pathlib import Path

import pytest

from operon import installation


def _legacy_library(version: Path, name: str = "imported-1") -> Path:
    library = version / "library"
    (library / "libraries" / name).mkdir(parents=True)
    (library / "libraries" / name / "code.py").write_text("VALUE = 1\n", encoding="utf-8")
    (library / "registry.json").write_text(json.dumps({"operators": [name]}), encoding="utf-8")
    return library


def test_desktop_version_tree_uses_the_stable_data_root(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERON_STABLE_ROOT", raising=False)
    app = tmp_path / "Operon Studio"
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
              "profile_id": "a" * 32, "product": "Operon"}
    if product is not None:
        record["product"] = product
    path = root / "operon-install.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_locator_product_names_are_normalized(tmp_path):
    app = tmp_path / "Operon Studio"
    app.mkdir()
    locator = _locator(app)
    assert installation.profile_namespace(app) == ".operon"
    assert installation.profile_id(app) == "a" * 32

    locator.unlink()
    _locator(app, "Operon")
    assert installation.profile_namespace(app) == ".operon"

    locator.unlink()
    _locator(app, "something-else")
    with pytest.raises(ValueError, match="Unknown installation product"):
        installation.profile_namespace(app)


def test_managed_code_tree_uses_managed_data(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERON_STABLE_ROOT", raising=False)
    managed = tmp_path / "Operon" / "managed-v1"
    code = managed / "code-1234"
    _legacy_library(code, "remote-1")

    assert installation.installed_root(code) == managed
    assert installation.stable_root(code) == managed / "data"
    assert installation.library_root(code) == managed / "data" / "library"
    assert (managed / "data" / "library" / "libraries" / "remote-1").is_dir()


def test_explicit_stable_root_override(tmp_path, monkeypatch):
    stable = tmp_path / "stable-data"
    monkeypatch.setenv("OPERON_STABLE_ROOT", str(stable))
    version = tmp_path / "app" / "versions" / "6.0.0-abc"
    (version / "runtime").mkdir(parents=True)
    _legacy_library(version, "override-1")

    assert installation.stable_root(version) == stable.resolve()
    assert installation.library_root(version) == stable.resolve() / "library"


def test_workspace_lives_in_the_stable_root(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERON_STABLE_ROOT", raising=False)
    version = tmp_path / "app" / "versions" / "6.0.0-abc"
    version.mkdir(parents=True)

    workspace = installation.workspace_root(version)
    assert workspace == tmp_path / "app" / "data" / "workspace"
    workspace.mkdir(parents=True)
    assert workspace.is_dir()


def test_failed_library_migration_keeps_both_trees(tmp_path, monkeypatch):
    monkeypatch.delenv("OPERON_STABLE_ROOT", raising=False)
    app = tmp_path / "Operon Studio"
    version = app / "versions" / "6.0.0-abc"
    legacy = _legacy_library(version)
    stable = app / "data" / "library"
    stable.mkdir(parents=True)
    if not hasattr(stable, "chmod"):  # Windows has no POSIX mode
        pytest.skip("POSIX permissions required to force a migration failure")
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
    monkeypatch.delenv("OPERON_STABLE_ROOT", raising=False)
    version = tmp_path / "app" / "versions" / "6.0.0-abc"
    _legacy_library(version)
    stable = tmp_path / "app" / "data" / "library"

    assert installation.library_root(version) == stable
    (stable / "registry.json").write_text('{"operators": []}', encoding="utf-8")
    assert installation.library_root(version) == stable
    assert json.loads((stable / "registry.json").read_text(encoding="utf-8")) == {"operators": []}
