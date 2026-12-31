"""Reproduce the legacy seed manifest and exercise the library packaging boundary."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.build_official_library import build, original_index
from operonsi.libraries.installer import (
    install_library,
    libraries_root,
    library_path,
    list_libraries,
    list_operators,
    resolve_library,
)
from operonsi.libraries.manifest import LibraryError, SCHEMA_ID, read_manifest_document, validate_manifest
from operonsi.libraries.package import build_library_wheel, read_library_wheel, wheel_filename

REPO_ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = REPO_ROOT / "library" / "seed"
MANIFEST_PATH = SEED_DIR / "library.json"
GENERATOR = REPO_ROOT / "scripts" / "gen_library_manifest.py"

NAME = "operonsi-seed"
VERSION = "1.0.0"
CURRENT = "2.6.0"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _operator_count() -> int:
    index = json.loads((SEED_DIR / "operator_index.json").read_text(encoding="utf-8"))
    return len(index)


@pytest.fixture(scope="module")
def wheels(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """Build the seed wheel twice so hashing and installation share the work."""

    directory = tmp_path_factory.mktemp("operonsi-seed-wheels")
    # Passing a directory as ``out`` keeps the canonical wheel filename; two
    # directories keep the two builds from overwriting each other.
    first_dir = directory / "first"
    second_dir = directory / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first = build(first_dir)
    second = build(second_dir)
    return first, second


def test_generator_is_idempotent_and_manifest_is_current(tmp_path: Path) -> None:
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    for destination in (first, second):
        completed = subprocess.run(
            [sys.executable, str(GENERATOR), "--out", str(destination)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr

    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes() == MANIFEST_PATH.read_bytes()


def test_historical_manifest_declares_every_operator() -> None:
    manifest = read_manifest_document(MANIFEST_PATH)

    assert manifest["schema"] == SCHEMA_ID
    assert manifest["library"] == {"name": NAME, "version": VERSION}
    assert manifest["requires"] == {"python": ">=3.10", "sdk": SCHEMA_ID}
    assert manifest["vendor"] == []

    index = {entry["id"]: entry for entry in json.loads((SEED_DIR / "operator_index.json").read_bytes())}
    operators = manifest["operators"]
    assert len(operators) == _operator_count()
    assert [operator["id"] for operator in operators] == sorted(
        operator["id"] for operator in operators
    )
    for operator in operators:
        assert operator["id"].startswith(f"{NAME}.")
        assert "." in operator["entry"]
        original = index[operator["id"].removeprefix(f"{NAME}.")]
        assert operator["entry"] == original["entry_point"].replace(":", ".")
        assert operator["title"] == original["title"]
        assert operator["params_schema"]["type"] == "object"
        assert operator["outputs"] == []
        assert operator["artifacts"] == []


def test_current_library_builder_rejects_historical_seed(tmp_path: Path) -> None:
    document = read_manifest_document(MANIFEST_PATH)
    with pytest.raises(LibraryError) as caught:
        validate_manifest(document)
    assert caught.value.code == "library_manifest_invalid" and caught.value.field == "requires"
    with pytest.raises(LibraryError) as caught:
        build_library_wheel(SEED_DIR, out=tmp_path)
    assert caught.value.code == "library_manifest_invalid" and caught.value.field == "requires"
    assert not list(tmp_path.glob("*.whl"))


@pytest.mark.parametrize("kind", ["operator", "reader"])
def test_generator_checks_indexed_source_and_entry(kind: str) -> None:
    from scripts.gen_library_manifest import _declaration

    entry = json.loads((SEED_DIR / f"{kind}_index.json").read_bytes())[0]
    with pytest.raises(SystemExit, match="index does not match"):
        _declaration(SEED_DIR, {**entry, "entry_point": entry["entry_point"] + "Missing"})
    with pytest.raises(SystemExit, match="cannot read declaration"):
        _declaration(SEED_DIR, {**entry, "doc": "missing.py"})
    with pytest.raises(SystemExit, match="inside the seed"):
        _declaration(SEED_DIR, {**entry, "doc": "../outside.py"})


def test_wheel_is_deterministic(wheels: tuple[Path, Path]) -> None:
    first, second = wheels

    expected = wheel_filename(NAME, CURRENT)
    assert first.name == expected
    assert second.name == expected
    assert _sha256(first) == _sha256(second)

    package = read_library_wheel(first)
    assert package["name"] == NAME
    assert package["version"] == CURRENT
    assert package["manifest"]["library"] == {"name": NAME, "version": CURRENT}
    assert len(package["manifest"]["operators"]) == 14
    index = json.loads(package["files"]["catalog/original.json"])
    assert index == original_index()
    assert len(index["operators"]) == _operator_count() == 1079 and len(index["readers"]) == 111


def test_install_list_and_resolve(tmp_path: Path, wheels: tuple[Path, Path]) -> None:
    wheel = wheels[0]
    root = tmp_path / "root"

    record = install_library(root, wheel)
    assert record["name"] == NAME
    assert record["version"] == CURRENT
    assert record["digest"] == _sha256(wheel)
    assert record["replaced"] is False
    assert Path(record["path"]) == library_path(root, NAME, CURRENT)
    assert Path(record["path"]).parent.parent == libraries_root(root)

    listed = list_libraries(root)
    assert len(listed) == 1
    row = listed[0]
    assert row["name"] == NAME
    assert row["version"] == CURRENT
    assert row["digest"] == record["digest"]
    assert row["package_sha256"] == record["package_sha256"]
    assert len(row["operators"]) == 14

    resolved = resolve_library(root, NAME)
    assert resolved["name"] == NAME
    assert resolved["version"] == CURRENT
    assert resolved["package_sha256"] == record["package_sha256"]
    assert resolved["operators"] == row["operators"]
    assert not {"requires", "slot", "interpreter"} & resolved.keys()

    operators = list_operators(root, library=NAME)
    assert len(operators) == len(row["operators"])
    assert operators[0]["library_id"] == NAME
    assert operators[0]["library_version"] == CURRENT
    assert operators[0]["operator_id"] in row["operators"]
