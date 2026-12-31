"""The imported library lives in the stable root, never in a version directory."""
import json
from pathlib import Path

from operonsi.installation import installed_root, library_root, stable_root


def _legacy_library(version: Path, name: str = "imported-1") -> Path:
    library = version / "library"
    (library / "libraries" / name).mkdir(parents=True)
    (library / "libraries" / name / "code.py").write_text("VALUE = 1\n", encoding="utf-8")
    (library / "registry.json").write_text(json.dumps({"operators": [name]}), encoding="utf-8")
    return library


def test_desktop_layout_moves_the_imported_library_into_the_stable_root(tmp_path):
    version = tmp_path / "versions" / "5.1.9-abc"
    legacy = _legacy_library(version)
    stable = tmp_path / "data" / "library"

    assert installed_root(version) == tmp_path
    assert stable_root(version) == tmp_path / "data"
    assert library_root(version) == stable
    assert json.loads((stable / "registry.json").read_text(encoding="utf-8")) == {"operators": ["imported-1"]}
    assert (stable / "libraries" / "imported-1" / "code.py").is_file()
    assert (stable / ".migrated-from").read_text(encoding="utf-8") == str(legacy)
    # Migration copies: the replaced version directory keeps its original tree.
    assert (legacy / "registry.json").is_file()


def test_managed_layout_moves_the_imported_library_into_managed_data(tmp_path):
    code = tmp_path / "managed-v1" / "code-1234"
    _legacy_library(code, "remote-1")
    layout = tmp_path / "managed-v1"

    assert installed_root(code) == layout
    assert stable_root(code) == layout / "data"
    assert library_root(code) == layout / "data" / "library"
    assert (layout / "data" / "library" / "libraries" / "remote-1").is_dir()


def test_existing_stable_library_is_never_overwritten(tmp_path):
    version = tmp_path / "versions" / "5.1.9-abc"
    _legacy_library(version)
    stable = tmp_path / "data" / "library"
    (stable / "libraries" / "newer").mkdir(parents=True)
    (stable / "registry.json").write_text('{"operators": ["newer"]}', encoding="utf-8")

    assert library_root(version) == stable
    assert json.loads((stable / "registry.json").read_text(encoding="utf-8")) == {"operators": ["newer"]}
    assert not (stable / "libraries" / "imported-1").exists()
    assert not (stable / ".migrated-from").exists()


def test_migration_is_idempotent_across_repeated_resolution(tmp_path):
    version = tmp_path / "versions" / "5.1.9-abc"
    _legacy_library(version)
    stable = tmp_path / "data" / "library"
    first = library_root(version)
    (stable / "registry.json").write_text('{"operators": []}', encoding="utf-8")

    assert library_root(version) == first
    assert json.loads((stable / "registry.json").read_text(encoding="utf-8")) == {"operators": []}
