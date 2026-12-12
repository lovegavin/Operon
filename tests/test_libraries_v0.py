"""Tests for the ``libraries`` product: deterministic wheels and installation."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import zipfile
from pathlib import Path

import pytest

from operon.libraries.installer import (
    install_library,
    libraries_root,
    library_path,
    list_libraries,
    list_operators,
    resolve_library,
    show_operator,
    uninstall_library,
)
from operon.libraries.manifest import (
    SCHEMA_ID,
    LibraryError,
    canonical_library,
    load_manifest,
)
from operon.libraries.package import (
    build_library_wheel,
    canonical_json_bytes,
    read_library_wheel,
    wheel_filename,
)

NAME = "operon-core"
VERSION = "1.0.0"


def _manifest(name: str = NAME, version: str = VERSION, **overrides) -> dict:
    document = {
        "schema": SCHEMA_ID,
        "library": {"name": name, "version": version},
        "operators": [
            {
                "id": f"{name}.count",
                "title": "Count rows",
                "entry": "operators.count:run",
                "params_schema": {
                    "type": "object",
                    "properties": {"limit": {"type": "integer"}},
                    "required": ["limit"],
                },
                "outputs": [{"name": "rows", "type": "table"}],
                "artifacts": [],
                "runtime": {},
            }
        ],
        "vendor": [],
        "requires": {"python": ">=3.10", "sdk": SCHEMA_ID},
        "extra": "ignored",
    }
    document.update(overrides)
    return document


def _write_source(source: Path, document: dict) -> Path:
    source.mkdir(parents=True, exist_ok=True)
    operators = source / "operators"
    operators.mkdir(exist_ok=True)
    (operators / "__init__.py").write_bytes(b"")
    (operators / "count.py").write_bytes(
        b"def run(context, params):\n    return []\n"
    )
    (source / "library.json").write_text(json.dumps(document), encoding="utf-8")
    return source


def _make_source(path: Path, name: str = NAME, version: str = VERSION, **overrides) -> Path:
    return _write_source(path, _manifest(name, version, **overrides))


def _build(tmp_path: Path, name: str = NAME, version: str = VERSION, **overrides) -> Path:
    source = _make_source(tmp_path / f"src-{name}-{version}", name, version, **overrides)
    return Path(build_library_wheel(source))


def _install_versions(root: Path, tmp_path: Path, versions) -> None:
    for version in versions:
        install_library(root, _build(tmp_path, version=version))


def _library_ref(name: str, version: str) -> dict:
    return {"library": name, "version": version}


def test_wheel_filename_and_paths() -> None:
    assert (
        wheel_filename(NAME, VERSION)
        == "operon_library-operon-core-1.0.0-py3-none-any.whl"
    )
    with pytest.raises(LibraryError) as caught:
        wheel_filename("Operon_Core", VERSION)
    assert caught.value.code == "library_name_invalid"
    with pytest.raises(LibraryError) as caught:
        wheel_filename(NAME, "1.0")
    assert caught.value.code == "library_version_invalid"
    root = Path("data")
    assert libraries_root(root) == root / "libraries"
    assert library_path(root, NAME, VERSION) == root / "libraries" / NAME / VERSION


def test_build_writes_next_to_source_and_is_deterministic(tmp_path: Path) -> None:
    source = _make_source(tmp_path / "src")
    wheel = Path(build_library_wheel(source))
    assert wheel == source.parent / wheel_filename(NAME, VERSION)
    first = wheel.read_bytes()
    again = Path(build_library_wheel(source))
    assert again == wheel
    assert again.read_bytes() == first
    assert not (Path.cwd() / wheel.name).exists()


def test_layouts_produce_identical_wheels(tmp_path: Path) -> None:
    source = _make_source(tmp_path / "flat")
    flat_bytes = Path(build_library_wheel(source)).read_bytes()
    packaged = tmp_path / "packaged"
    payload = packaged / "operon_library" / NAME
    payload.mkdir(parents=True)
    (payload / "library.json").write_bytes((source / "library.json").read_bytes())
    shutil.copytree(source / "operators", payload / "operators")
    assert Path(build_library_wheel(packaged)).read_bytes() == flat_bytes


def test_wheel_layout_is_reproducible(tmp_path: Path) -> None:
    wheel = _build(tmp_path)
    package = read_library_wheel(wheel)
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        assert names == sorted(names)
        assert all(name.startswith(f"operon_library/{NAME}/") for name in names)
        for info in archive.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert (info.external_attr >> 16) == 0o644
            assert info.compress_type == zipfile.ZIP_DEFLATED
        assert f"operon_library/{NAME}/library.json" in names
        assert f"operon_library/{NAME}/operators/count.py" in names
        raw = archive.read(f"operon_library/{NAME}/library.json")
    document = canonical_library(
        package["manifest"], package_sha256=package["package_sha256"]
    )
    assert raw == canonical_json_bytes(document)
    assert json.loads(raw)["package_sha256"] == package["package_sha256"]
    assert package["digest"] == hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert package["manifest"]["library"] == {"name": NAME, "version": VERSION}


def _duplicate_operator(document: dict) -> None:
    document["operators"].append(dict(document["operators"][0]))


_MANIFEST_CASES = [
    ("schema", lambda d: d.update(schema="operator-sdk/2"), "library_manifest_invalid", "schema"),
    (
        "library_name",
        lambda d: d["library"].update(name="Operon Core"),
        "library_name_invalid",
        "library.name",
    ),
    (
        "library_version",
        lambda d: d["library"].update(version="1.0"),
        "library_version_invalid",
        "library.version",
    ),
    (
        "operator_id",
        lambda d: d["operators"][0].update(id="other.count"),
        "library_manifest_invalid",
        "operators[0].id",
    ),
    (
        "operator_id_case",
        lambda d: d["operators"][0].update(id="operon-core.Count"),
        "library_manifest_invalid",
        "operators[0].id",
    ),
    ("duplicate_id", _duplicate_operator, "library_manifest_invalid", "operators[1].id"),
    (
        "entry_module",
        lambda d: d["operators"][0].update(entry="operators.missing:run"),
        "library_manifest_invalid",
        "operators[0].entry",
    ),
    (
        "entry_attribute",
        lambda d: d["operators"][0].update(entry="operators.count:nope"),
        "library_manifest_invalid",
        "operators[0].entry",
    ),
    (
        "params_type",
        lambda d: d["operators"][0].update(params_schema={"type": "string"}),
        "library_manifest_invalid",
        "operators[0].params_schema.type",
    ),
    (
        "params_property",
        lambda d: d["operators"][0].update(
            params_schema={"type": "object", "properties": {"limit": {"type": "date"}}}
        ),
        "library_manifest_invalid",
        "operators[0].params_schema.properties.limit.type",
    ),
    (
        "vendor_missing",
        lambda d: d.update(vendor=[{"name": "pyyaml", "version": "6.0.1"}]),
        "library_manifest_invalid",
        "vendor[0].name",
    ),
    (
        "requires_sdk",
        lambda d: d["requires"].update(sdk="operator-sdk/2"),
        "library_manifest_invalid",
        "requires.sdk",
    ),
]


@pytest.mark.parametrize("label,mutate,code,field", _MANIFEST_CASES)
def test_build_rejects_invalid_manifest(
    tmp_path: Path, label, mutate, code: str, field: str
) -> None:
    document = _manifest()
    mutate(document)
    source = _write_source(tmp_path / label, document)
    with pytest.raises(LibraryError) as caught:
        build_library_wheel(source)
    assert caught.value.code == code
    assert caught.value.field == field
    assert not list(tmp_path.glob("*.whl"))


def test_build_rejects_unreadable_manifest(tmp_path: Path) -> None:
    source = tmp_path / "broken"
    source.mkdir()
    with pytest.raises(LibraryError) as caught:
        build_library_wheel(source)
    assert caught.value.code == "library_manifest_invalid"
    assert caught.value.field == "library.json"
    (source / "library.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(LibraryError) as caught:
        build_library_wheel(source)
    assert caught.value.code == "library_manifest_invalid"
    assert caught.value.field == "library.json"


def test_build_includes_vendored_dependency(tmp_path: Path) -> None:
    source = _make_source(
        tmp_path / "vendor-src", vendor=[{"name": "pyyaml", "version": "6.0.1"}]
    )
    vendored = source / "vendor" / "pyyaml"
    vendored.mkdir(parents=True)
    (vendored / "__init__.py").write_bytes(b"# vendored\n")
    wheel = Path(build_library_wheel(source))
    package = read_library_wheel(wheel)
    assert package["manifest"]["vendor"] == [{"name": "pyyaml", "version": "6.0.1"}]
    with zipfile.ZipFile(wheel) as archive:
        assert f"operon_library/{NAME}/vendor/pyyaml/__init__.py" in archive.namelist()
    root = tmp_path / "data"
    result = install_library(root, wheel)
    payload = Path(result["path"]) / "operon_library" / NAME
    assert (payload / "vendor" / "pyyaml" / "__init__.py").is_file()


def test_install_uninstall_and_index(tmp_path: Path) -> None:
    wheel = _build(tmp_path)
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    root = tmp_path / "data"
    result = install_library(root, wheel)
    assert result["name"] == NAME
    assert result["version"] == VERSION
    assert result["digest"] == digest
    assert result["replaced"] is False
    installed = Path(result["path"])
    assert installed == root / "libraries" / NAME / VERSION
    manifest_path = installed / "operon_library" / NAME / "library.json"
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert document["package_sha256"] == result["package_sha256"]
    assert (installed / "wheel.sha256").read_text(encoding="utf-8").strip() == digest
    index_path = libraries_root(root) / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert index["schema"] == "library-index/1"
    assert [entry["name"] for entry in index["libraries"]] == [NAME]
    assert set(index["libraries"][0]) == {
        "name",
        "version",
        "digest",
        "package_sha256",
        "installed_at",
    }
    assert index["libraries"][0]["digest"] == digest
    listed = list_libraries(root)
    assert len(listed) == 1
    assert listed[0]["operators"] == [f"{NAME}.count"]
    assert listed[0]["requires"] == {"python": ">=3.10", "sdk": SCHEMA_ID}
    removed = uninstall_library(root, NAME, VERSION)
    assert removed["path"] == str(installed)
    assert not installed.exists()
    assert list_libraries(root) == []
    assert json.loads(index_path.read_text(encoding="utf-8"))["libraries"] == []


def test_install_requires_replace(tmp_path: Path) -> None:
    wheel = _build(tmp_path)
    root = tmp_path / "data"
    first = install_library(root, wheel)
    with pytest.raises(LibraryError) as caught:
        install_library(root, wheel)
    assert caught.value.code == "library_exists"
    replaced = install_library(root, wheel, replace=True)
    assert replaced["replaced"] is True
    assert replaced["digest"] == first["digest"]
    assert replaced["path"] == first["path"]
    assert len(list_libraries(root)) == 1
    base = libraries_root(root)
    assert list((base / ".staging").iterdir()) == []
    assert list((base / ".trash").iterdir()) == []
    assert len(json.loads((base / "index.json").read_text(encoding="utf-8"))["libraries"]) == 1


def test_install_checks_expected_sha256(tmp_path: Path) -> None:
    wheel = _build(tmp_path)
    root = tmp_path / "data"
    with pytest.raises(LibraryError) as caught:
        install_library(root, wheel, expected_sha256="0" * 64)
    assert caught.value.code == "library_digest_mismatch"
    assert caught.value.field == "sha256"
    assert caught.value.detail["computed"] == hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert not (root / "libraries").exists()
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert install_library(root, wheel, expected_sha256=digest)["digest"] == digest


def test_uninstall_refuses_in_use_from_journal(tmp_path: Path) -> None:
    root = tmp_path / "data"
    install_library(root, _build(tmp_path))
    journal = root / "runs" / "run-1" / "journal.json"
    journal.parent.mkdir(parents=True)
    journal.write_text(
        json.dumps({"steps": [{"op": _library_ref(NAME, VERSION)}]}),
        encoding="utf-8",
    )
    with pytest.raises(LibraryError) as caught:
        uninstall_library(root, NAME, VERSION)
    assert caught.value.code == "library_in_use"
    assert caught.value.detail == {"name": NAME, "version": VERSION}
    assert library_path(root, NAME, VERSION).is_dir()
    uninstall_library(root, NAME, VERSION, force=True)
    assert not library_path(root, NAME, VERSION).exists()
    assert journal.is_file()


def test_uninstall_refuses_in_use_from_capsule(tmp_path: Path) -> None:
    root = tmp_path / "data"
    install_library(root, _build(tmp_path))
    capsule = root / "capsules" / "cap-1" / "manifest.json"
    capsule.parent.mkdir(parents=True)
    capsule.write_text(
        json.dumps({"requires": {"libraries": [_library_ref(NAME, VERSION)]}}),
        encoding="utf-8",
    )
    with pytest.raises(LibraryError) as caught:
        uninstall_library(root, NAME, VERSION)
    assert caught.value.code == "library_in_use"
    with pytest.raises(LibraryError) as caught:
        uninstall_library(root, NAME, "9.9.9")
    assert caught.value.code == "library_not_installed"

    node = root / "capsules" / "cap-2" / "manifest.json"
    node.parent.mkdir(parents=True)
    node.write_text(
        json.dumps({"nodes": [{"library": NAME, "library_version": VERSION}]}),
        encoding="utf-8",
    )
    with pytest.raises(LibraryError):
        uninstall_library(root, NAME, VERSION)
    uninstall_library(root, NAME, VERSION, force=True)
    assert not library_path(root, NAME, VERSION).exists()


def test_list_libraries_sorted_and_filtered(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _install_versions(root, tmp_path, ["1.10.0", "1.2.0", "1.0.0"])
    install_library(root, _build(tmp_path, name="alpha-tools", version="0.1.0"))
    rows = list_libraries(root)
    assert [(row["name"], row["version"]) for row in rows] == [
        ("alpha-tools", "0.1.0"),
        (NAME, "1.0.0"),
        (NAME, "1.2.0"),
        (NAME, "1.10.0"),
    ]
    filtered = list_libraries(root, name=NAME)
    assert [row["version"] for row in filtered] == ["1.0.0", "1.2.0", "1.10.0"]
    assert list_libraries(root, name="missing") == []
    for row in rows:
        assert set(row) == {
            "name",
            "version",
            "digest",
            "package_sha256",
            "operators",
            "requires",
        }


def test_resolve_library_constraints(tmp_path: Path) -> None:
    root = tmp_path / "data"
    _install_versions(root, tmp_path, ["1.0.0", "1.2.0", "1.10.0"])
    assert resolve_library(root, NAME)["version"] == "1.10.0"
    assert resolve_library(root, NAME, version="1.2.0")["version"] == "1.2.0"
    assert resolve_library(root, NAME, constraint="1.0")["version"] == "1.0.0"
    assert resolve_library(root, NAME, constraint="1.*")["version"] == "1.10.0"
    assert resolve_library(root, NAME, constraint=">=1.2,<2")["version"] == "1.10.0"
    with pytest.raises(LibraryError) as caught:
        resolve_library(root, NAME, version="9.9.9")
    assert caught.value.code == "library_version_unavailable"
    assert caught.value.detail["available"] == ["1.0.0", "1.2.0", "1.10.0"]
    with pytest.raises(LibraryError) as caught:
        resolve_library(root, "missing")
    assert caught.value.code == "library_version_unavailable"
    assert caught.value.detail["available"] == []
    with pytest.raises(LibraryError) as caught:
        resolve_library(root, NAME, constraint="banana")
    assert caught.value.code == "library_version_invalid"
    assert caught.value.field == "constraint"


def test_operators_listing_and_show(tmp_path: Path) -> None:
    root = tmp_path / "data"
    install_library(root, _build(tmp_path))
    install_library(root, _build(tmp_path, name="alpha-tools", version="0.1.0"))
    rows = list_operators(root)
    assert [(row["library"], row["id"]) for row in rows] == [
        ("alpha-tools", "alpha-tools.count"),
        (NAME, f"{NAME}.count"),
    ]
    for row in rows:
        assert set(row) == {
            "library",
            "version",
            "id",
            "title",
            "entry",
            "params_schema",
        }
    assert [row["id"] for row in list_operators(root, library=NAME)] == [
        f"{NAME}.count"
    ]
    detail = show_operator(root, NAME, f"{NAME}.count")
    assert detail["title"] == "Count rows"
    assert detail["entry"] == "operators.count.run"
    assert detail["runtime"] == {}
    assert detail["outputs"] == [{"name": "rows", "type": "table"}]
    with pytest.raises(LibraryError) as caught:
        show_operator(root, NAME, f"{NAME}.missing")
    assert caught.value.code == "library_not_installed"
    assert caught.value.detail["available"] == [f"{NAME}.count"]


def test_install_rejects_tampered_payload(tmp_path: Path) -> None:
    wheel = _build(tmp_path)
    tampered = tmp_path / "tampered.whl"
    member = f"operon_library/{NAME}/operators/count.py"
    with zipfile.ZipFile(wheel) as archive:
        entries = [(info, archive.read(info)) for info in archive.infolist()]
    with zipfile.ZipFile(tampered, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for info, data in entries:
            archive.writestr(info, b"def run(context, params):\n    return None\n" if info.filename == member else data)
    os.replace(tampered, wheel)
    root = tmp_path / "data"
    with pytest.raises(LibraryError) as caught:
        install_library(root, wheel)
    assert caught.value.code == "library_digest_mismatch"
    assert caught.value.field == "package_sha256"
    assert not (root / "libraries").exists()


def test_install_rejects_wrong_wheel_name(tmp_path: Path) -> None:
    wheel = _build(tmp_path)
    renamed = tmp_path / "renamed.whl"
    shutil.copyfile(wheel, renamed)
    with pytest.raises(LibraryError) as caught:
        install_library(tmp_path / "data", renamed)
    assert caught.value.code == "library_wheel_invalid"
    assert caught.value.field == "wheel"


def test_show_operator_of_missing_library(tmp_path: Path) -> None:
    with pytest.raises(LibraryError) as caught:
        show_operator(tmp_path / "data", NAME, f"{NAME}.count")
    assert caught.value.code == "library_not_installed"
    assert caught.value.field == "library"
