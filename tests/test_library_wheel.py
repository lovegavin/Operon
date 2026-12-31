"""Contract tests for the v1 OperonSI library wheel format.

The wheel is the only supported library import format.  These tests exercise a
real miniature library (the seed ACF operator renamed to ``synthetic_scale``
plus a declaration-only Reader) end to end:

* whole-library and single-operator packaging,
* deterministic bytes for the same input,
* inspect/extract round trips with RECORD verification,
* RECORD tampering, path traversal and duplicate operator rejection,
* installation through the ordinary ``install_library`` entry point,
* the ``wheel_required`` / ``library_format_unsupported`` boundaries.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_library_install_500 import (  # noqa: E402
    LIBRARY_VERSION,
    OPERATOR,
    READER,
    _library_wheel,
    _synthetic_library_root,
    historical_studio_201,
)

from operonsi.library_install import install_library  # noqa: E402
from operonsi.library_wheel import (  # noqa: E402
    LibraryWheelError,
    build_library_wheel,
    extract_library_wheel,
    inspect_library_wheel,
)
from operonsi.plugins import PluginManager  # noqa: E402


def _entries(wheel: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(wheel) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _write_wheel(path: Path, entries: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)


def test_whole_library_wheel_round_trips_through_inspect_and_extract(tmp_path):
    root = _synthetic_library_root(tmp_path)
    built = build_library_wheel(root, tmp_path / "dist", name="main", version=LIBRARY_VERSION)
    wheel = Path(built["path"])

    assert wheel.name == f"lib-main-{LIBRARY_VERSION}-py3-none-any.whl"
    assert built["scope"] == "library"
    assert built["operators"] == [OPERATOR]
    assert built["readers"] == [READER]
    assert built["size"] == wheel.stat().st_size
    assert built["sha256"] == hashlib.sha256(wheel.read_bytes()).hexdigest()

    inspected = inspect_library_wheel(wheel)
    for key in ("name", "version", "scope", "operators", "readers", "sha256",
                "library_sha256", "protocol_version", "distribution"):
        assert inspected[key] == built[key], key

    extracted = extract_library_wheel(wheel, tmp_path / "extracted")
    directory = Path(extracted["directory"])
    payload = Path(extracted["payload"])
    manifest = json.loads((directory / "operonsi-library.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "main"
    assert manifest["version"] == LIBRARY_VERSION
    assert manifest["scope"] == "library"
    assert manifest["summary"]["operators"] == 1
    assert manifest["summary"]["readers"] == 1
    assert manifest["payload"] == f"operonsi_library/main/{LIBRARY_VERSION}"
    assert (payload / "descriptors" / f"{OPERATOR}.json").is_file()
    assert (payload / "descriptors" / f"{READER}.json").is_file()
    assert (payload / "operators" / f"{OPERATOR}.py").is_file()
    assert (payload / "sources" / "src" / "task" / "step" / "steps" / f"{OPERATOR}.py").is_file()
    assert (payload / "sources" / "src" / "reader" / "readers" / f"{READER}.py").is_file()
    assert (payload / "manifest.json").is_file()
    dist_info = next(directory.glob("*.dist-info"))
    record = (dist_info / "RECORD").read_text(encoding="utf-8")
    assert record.count("\n") >= len(_entries(wheel)) - 1


def test_single_operator_wheel_contains_exactly_one_operator(tmp_path):
    root = _synthetic_library_root(tmp_path)
    whole = build_library_wheel(root, tmp_path / "whole", name="main", version=LIBRARY_VERSION)
    single = build_library_wheel(root, tmp_path / "single", name="main",
                                 version=LIBRARY_VERSION, operator=OPERATOR)
    wheel = Path(single["path"])

    assert wheel.name == f"{OPERATOR}-{LIBRARY_VERSION}-py3-none-any.whl"
    assert wheel.parent.name == "operators"
    assert single["scope"] == "operator"
    assert single["operator"] == OPERATOR
    assert single["operators"] == [OPERATOR]
    assert single["readers"] == []
    assert single["sha256"] != whole["sha256"]

    extracted = extract_library_wheel(wheel, tmp_path / "single-extracted")
    payload = Path(extracted["payload"])
    assert (payload / "operators" / f"{OPERATOR}.py").is_file()
    assert not (payload / "descriptors" / f"{READER}.json").exists()
    assert not (payload / "sources" / "src" / "reader").exists()
    inspected = inspect_library_wheel(wheel)
    assert inspected["scope"] == "operator"
    assert inspected["operators"] == [OPERATOR]


def test_packaging_a_bare_operator_root_matches_the_library_root_result(tmp_path):
    root = _synthetic_library_root(tmp_path)
    steps = root / "src" / "task" / "step" / "steps"
    from_root = build_library_wheel(root, tmp_path / "a", name="main",
                                    version=LIBRARY_VERSION, operator=OPERATOR)
    from_steps = build_library_wheel(steps, tmp_path / "b", name="main",
                                     version=LIBRARY_VERSION, operator=OPERATOR)
    from_file = build_library_wheel(steps / f"{OPERATOR}.py", tmp_path / "c",
                                    name="main", version=LIBRARY_VERSION, operator=OPERATOR)

    assert from_root["sha256"] == from_steps["sha256"] == from_file["sha256"]
    assert from_root["library_sha256"] == from_steps["library_sha256"] == from_file["library_sha256"]


def test_two_builds_from_the_same_input_are_byte_identical(tmp_path):
    root = _synthetic_library_root(tmp_path)
    first = build_library_wheel(root, tmp_path / "one", name="main", version=LIBRARY_VERSION)
    second = build_library_wheel(root, tmp_path / "two", name="main", version=LIBRARY_VERSION)

    assert first["sha256"] == second["sha256"]
    assert Path(first["path"]).read_bytes() == Path(second["path"]).read_bytes()

    meta_first = json.loads(Path(first["path"]).read_text("latin-1")) if False else None
    wheel_entries = _entries(Path(first["path"]))
    assert wheel_entries == _entries(Path(second["path"]))
    assert all(name.endswith("/") is False for name in wheel_entries)


def test_record_tampering_is_detected(tmp_path):
    wheel = _library_wheel(tmp_path)
    entries = _entries(wheel)
    target = next(name for name in entries if name.endswith(f"operators/{OPERATOR}.py"))
    entries[target] += b"\n# tampered after RECORD\n"
    tampered = tmp_path / "tampered" / wheel.name
    _write_wheel(tampered, entries)

    with pytest.raises(LibraryWheelError) as error:
        inspect_library_wheel(tampered)
    assert error.value.code == "library_wheel_record_mismatch"

    with pytest.raises(LibraryWheelError):
        extract_library_wheel(tampered, tmp_path / "tampered-out")


def test_path_traversal_members_are_rejected(tmp_path):
    wheel = _library_wheel(tmp_path)
    entries = _entries(wheel)
    entries["../escape.txt"] = b"escaped\n"
    hostile = tmp_path / f"lib-hostile-{LIBRARY_VERSION}-py3-none-any.whl"
    _write_wheel(hostile, entries)

    with pytest.raises(LibraryWheelError) as error:
        inspect_library_wheel(hostile)
    assert error.value.code == "library_wheel_unsafe_member"

    destination = tmp_path / "safe" / "extracted"
    with pytest.raises(LibraryWheelError):
        extract_library_wheel(hostile, destination)
    assert not (tmp_path / "safe" / "escape.txt").exists()
    assert not destination.exists()


def test_duplicate_operator_names_within_one_library_are_rejected(tmp_path):
    root = _synthetic_library_root(tmp_path)
    duplicate = tmp_path / "duplicate-library"
    shutil.copytree(root, duplicate)
    manifest_path = duplicate / "operonsi" / "builtin_packages.json"
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    descriptors = document["packages"][0]["descriptors"]
    operator = next(item for item in descriptors if item.get("kind") == "operator")
    descriptors.append(dict(operator))
    manifest_path.write_text(json.dumps(document), encoding="utf-8")
    output = tmp_path / "duplicate-out"

    with pytest.raises(LibraryWheelError) as error:
        build_library_wheel(duplicate, output, name="main", version=LIBRARY_VERSION)
    assert error.value.code == "duplicate_operator_in_library"
    assert OPERATOR in str(error.value)
    assert list(output.glob("**/*.whl")) == []


def test_wheel_installs_through_the_regular_library_entry_point(tmp_path, historical_studio_201):
    wheel = _library_wheel(tmp_path)
    manager = PluginManager(tmp_path / "data")

    first = install_library(manager, wheel)
    assert first["installed"] is True
    assert first["idempotent"] is False
    assert first["packages"] == 1
    assert first["descriptors"] == 1
    state = manager.state()
    assert [item["id"] for item in state["descriptors"]] == [OPERATOR]
    assert state["library_release"]["sha256"] == hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert state["library_release"]["format"] == "operonsi.library"

    second = install_library(manager, wheel)
    assert second["installed"] is False
    assert second["idempotent"] is True


def test_whole_library_wheel_installs_operator_and_reader(tmp_path, historical_studio_201):
    root = _synthetic_library_root(tmp_path)
    built = build_library_wheel(root, tmp_path / "dist", name="main", version=LIBRARY_VERSION)
    manager = PluginManager(tmp_path / "data")

    result = install_library(manager, Path(built["path"]))
    assert result["descriptors"] == 2
    assert result["packages"] == 1
    installed = {item["id"]: item for item in manager.state()["descriptors"]}
    assert set(installed) == {OPERATOR, READER}


def test_zip_archives_are_not_an_import_format(tmp_path):
    archive = tmp_path / "OperonSI-Library-v2.0.0.operon-library.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("library.json", "{}")
    manager = PluginManager(tmp_path / "data")

    with pytest.raises(ValueError) as error:
        install_library(manager, archive)
    assert getattr(error.value, "code", "") == "wheel_required"
    assert ".whl" in str(error.value)

    with pytest.raises(LibraryWheelError) as inspect_error:
        inspect_library_wheel(archive)
    assert inspect_error.value.code == "library_format_unsupported"
    assert list(Path(manager.directory).glob("packages/*")) == []

def test_wheel_install_registers_the_asset_plan_it_ships(tmp_path, historical_studio_201):
    """Publication carries the plan; installation must publish it, not drop it."""
    wheel = _library_wheel(tmp_path)
    manager = PluginManager(tmp_path / "data")

    result = install_library(manager, wheel)

    plan = result.get("asset_plan") or {}
    assert plan.get("injected") is True, plan
    published = Path(plan["path"])
    assert published.is_file()
    document = json.loads(published.read_text(encoding="utf-8"))
    origin = document["origin"]
    assert origin["kind"] == "library"
    assert origin.get("library_version") == LIBRARY_VERSION
    assert OPERATOR in (document.get("operators") or {})
