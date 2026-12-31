"""Tests for the ``libraries`` product: deterministic wheels and installation."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import zipfile
from pathlib import Path

import pytest

from operonsi.accounts import Accounts
from operonsi.assets import blob_store, local_files
from operonsi.libraries.installer import (
    deploy_assets,
    fetch_library_assets,
    fetch_status,
    install_library,
    verify_library_assets,
    libraries_root,
    library_path,
    list_libraries,
    list_operators,
    resolve_library,
    show_operator,
    uninstall_library,
)
from operonsi.assets.plan import finalize_plan
from operonsi.libraries.manifest import (
    LibraryError,
    canonical_library,
    load_manifest,
)
from operonsi.libraries.package import (
    build_library_wheel,
    canonical_json_bytes,
    read_library_wheel,
    wheel_filename,
)
from library_fixtures import legacy_wheel
from runtime_assets import stage_runtime
from scripts.build_operator_runtime import FILENAME, SHA256, SIZE, runtime_declaration

NAME = "operonsi-core"
VERSION = "1.0.0"


def _manifest(name: str = NAME, version: str = VERSION, **overrides) -> dict:
    document = {
        "library": {"name": name, "version": version},
        "operators": [
            {
                "id": f"{name}.count",
                "title": "Count rows",
                "entry": "operators.count:run",
                "inputs": {"csv": "text"},
                "parameters": {"limit": {"type": "integer", "required": True}},
                "outputs": {"form": "form", "rows": "json"},
                **runtime_declaration(),
            }
        ],
    }
    document.update(overrides)
    return document


def _write_source(source: Path, document: dict) -> Path:
    source.mkdir(parents=True, exist_ok=True)
    operators = source / "operators"
    operators.mkdir(exist_ok=True)
    (operators / "__init__.py").write_bytes(b"")
    (operators / "count.py").write_bytes(
        b'def run(inputs, params):\n'
        b'    rows = min(len(inputs["csv"].splitlines()), params["limit"])\n'
        b'    return {"rows": rows, "form": {"dims": ["sample", "feature"], "data": [[rows]],\n'
        b'            "labels": {"sample": {"file": 0}, "feature": {"count": 0}},\n'
        b'            "info": {"missing_code": None}, "axis_info": {}}}\n'
    )
    (source / "library.json").write_text(json.dumps(document), encoding="utf-8")
    return source


def _make_source(path: Path, name: str = NAME, version: str = VERSION, **overrides) -> Path:
    return _write_source(path, _manifest(name, version, **overrides))


def _build(tmp_path: Path, name: str = NAME, version: str = VERSION, **overrides) -> Path:
    source = _make_source(tmp_path / f"src-{name}-{version}", name, version, **overrides)
    return Path(legacy_wheel(source))


def _install_versions(root: Path, tmp_path: Path, versions) -> None:
    for version in versions:
        install_library(root, _build(tmp_path, version=version))


def _library_ref(name: str, version: str) -> dict:
    return {"library_id": name, "library_version": version, "operator_id": f"{name}.count"}


def test_wheel_filename_and_paths() -> None:
    assert (
        wheel_filename(NAME, VERSION)
        == "operonsi_library-operonsi-core-1.0.0-py3-none-any.whl"
    )
    with pytest.raises(LibraryError) as caught:
        wheel_filename("OperonSI_Core", VERSION)
    assert caught.value.code == "library_name_invalid"
    with pytest.raises(LibraryError) as caught:
        wheel_filename(NAME, "1.0")
    assert caught.value.code == "library_version_invalid"
    root = Path("data")
    assert libraries_root(root) == root / "libraries"
    assert library_path(root, NAME, VERSION) == root / "libraries" / NAME / VERSION


def test_build_writes_next_to_source_and_is_deterministic(tmp_path: Path) -> None:
    source = _make_source(tmp_path / "src")
    wheel = Path(legacy_wheel(source))
    assert wheel == source.parent / wheel_filename(NAME, VERSION)
    first = wheel.read_bytes()
    again = Path(legacy_wheel(source))
    assert again == wheel
    assert again.read_bytes() == first
    assert not (Path.cwd() / wheel.name).exists()


def test_layouts_produce_identical_wheels(tmp_path: Path) -> None:
    source = _make_source(tmp_path / "flat")
    flat_bytes = Path(legacy_wheel(source)).read_bytes()
    packaged = tmp_path / "packaged"
    payload = packaged / "operonsi_library" / NAME
    payload.mkdir(parents=True)
    (payload / "library.json").write_bytes((source / "library.json").read_bytes())
    shutil.copytree(source / "operators", payload / "operators")
    assert Path(legacy_wheel(packaged)).read_bytes() == flat_bytes


def test_wheel_layout_is_reproducible(tmp_path: Path) -> None:
    wheel = _build(tmp_path)
    package = read_library_wheel(wheel)
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        assert names == sorted(names)
        assert all(name.startswith(f"operonsi_library/{NAME}/") for name in names)
        for info in archive.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert (info.external_attr >> 16) == 0o644
            assert info.compress_type == zipfile.ZIP_DEFLATED
        assert f"operonsi_library/{NAME}/library.json" in names
        assert f"operonsi_library/{NAME}/operators/count.py" in names
        raw = archive.read(f"operonsi_library/{NAME}/library.json")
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
        lambda d: d["library"].update(name="OperonSI Core"),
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
        "legacy_operator_name",
        lambda d: d["operators"][0].update(name="other.count"),
        "library_manifest_invalid",
        "operators[0].name",
    ),
    (
        "operator_id",
        lambda d: d["operators"][0].update(id=""),
        "library_manifest_invalid",
        "operators[0].id",
    ),
    ("duplicate_id", _duplicate_operator, "library_manifest_invalid", "operators[1].id"),
    ("missing_runtime", lambda d: d["operators"][0].pop("python_runtime"), "library_manifest_invalid", "operators[0]"),
    (
        "missing_environment",
        lambda d: d["operators"][0].pop("environment"),
        "library_manifest_invalid",
        "operators[0]",
    ),
    (
        "runtime_not_allowed",
        lambda d: d["operators"][0].update(runtime={}),
        "library_manifest_invalid",
        "operators[0].runtime",
    ),
    (
        "slot_not_allowed",
        lambda d: d["operators"][0].update(slot={"name": "python", "protocol": 1}),
        "library_manifest_invalid",
        "operators[0].slot",
    ),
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
        lambda d: d["operators"][0].update(parameters="string"),
        "library_manifest_invalid",
        "operators[0]",
    ),
    (
        "params_property",
        lambda d: d["operators"][0].update(
            parameters={"limit": {"type": "date", "required": True}}
        ),
        "library_manifest_invalid",
        "operators[0]",
    ),
    (
        "vendor_missing",
        lambda d: d.update(vendor=[{"name": "pyyaml", "version": "6.0.1"}]),
        "library_manifest_invalid",
        "vendor",
    ),
    (
        "requires_sdk",
        lambda d: d.update(requires={"sdk": "operator-sdk/1"}),
        "library_manifest_invalid",
        "requires",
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


def test_build_rejects_undeclared_vendored_dependency(tmp_path: Path) -> None:
    source = _make_source(tmp_path / "vendor-src")
    vendored = source / "vendor" / "pyyaml"
    vendored.mkdir(parents=True)
    (vendored / "__init__.py").write_bytes(b"# vendored\n")
    with pytest.raises(LibraryError) as caught:
        build_library_wheel(source)
    assert caught.value.code == "library_manifest_invalid"
    assert caught.value.field == "vendor"
    assert not list(tmp_path.glob("*.whl"))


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
    manifest_path = installed / "operonsi_library" / NAME / "library.json"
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
    assert "requires" not in listed[0]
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
        json.dumps({"nodes": [{"operator": _library_ref(NAME, VERSION)}]}),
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
    assert [(row["library_id"], row["operator_id"]) for row in rows] == [
        ("alpha-tools", "alpha-tools.count"),
        (NAME, f"{NAME}.count"),
    ]
    for row in rows:
        assert set(row) == {
            "library_id",
            "library_version",
            "operator_id",
            "form_counts",
            "title",
            "entry",
            "parameters",
        }
    assert [row["operator_id"] for row in list_operators(root, library=NAME)] == [
        f"{NAME}.count"
    ]
    detail = show_operator(root, NAME, f"{NAME}.count")
    assert detail["form_counts"] == {"inputs": 0, "outputs": 1}
    assert detail["title"] == "Count rows"
    assert detail["entry"] == "operators.count.run"
    assert "runtime" not in detail
    assert detail["library_version"] == VERSION
    assert detail["declaration"]["outputs"] == {"form": "form", "rows": "json"}
    assert detail["declaration"]["parameters"] == {"limit": {"type": "integer", "required": True}}
    with pytest.raises(LibraryError) as caught:
        show_operator(root, NAME, f"{NAME}.missing")
    assert caught.value.code == "library_not_installed"
    assert caught.value.detail["available"] == [f"{NAME}.count"]


def test_install_rejects_tampered_payload(tmp_path: Path) -> None:
    wheel = _build(tmp_path)
    tampered = tmp_path / "tampered.whl"
    member = f"operonsi_library/{NAME}/operators/count.py"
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


def _install_file_library(tmp_path: Path, files: dict[str, tuple[str, bytes]]) -> Path:
    """Pair every location with the operator's declaration per docs/protocol/operator-library.md."""
    manifest = _manifest()
    operator = manifest["operators"][0]
    entries = [local_files._entry(operator["assets"][0], FILENAME)]
    for name, (location, payload) in files.items():
        digest = hashlib.sha256(payload).hexdigest()
        selector = {"sha256": digest, "min_bytes": len(payload), "max_bytes": len(payload)}
        operator["assets"].append({"id": name, "kind": "file", "required": True,
                                   "mount": location.rsplit("/", 1)[-1], "selector": selector})
        operator["environment"].append(name)
        source = ({"kind": "https", "url": location} if location.startswith("https://")
                  else {"kind": "local", "path": location, "mode": "link"})
        entries.append({"id": name, "version": "1", "kind": "resource", "platform": "any",
                        "unpack": "none", "size": len(payload), "sha256": digest, "sources": [source]})
    folder = _write_source(tmp_path / "source", manifest)
    plan = finalize_plan({
        "schema": "asset-plan",
        "source": {"type": "library", "library_id": NAME, "library_version": VERSION},
        "operators": {operator["id"]: [entry["id"] + "@any@" + entry["version"] for entry in entries]},
        "entries": entries,
    })
    (folder / "asset-plan.json").write_text(json.dumps(plan), encoding="utf-8")
    root = tmp_path / "data"
    install_library(root, legacy_wheel(folder))
    return root


def test_deploy_assets_materialises_a_library_plan(tmp_path: Path) -> None:
    root = _install_file_library(tmp_path, {"weights": ("inputs/weights.bin", b"abc")})
    account = Accounts(root, tmp_path / "secrets").create("supplier", "admin")["account"]
    weights = Accounts.workspace_directory(root, "supplier") / "inputs/weights.bin"
    weights.parent.mkdir(parents=True)
    weights.write_bytes(b"abc")
    runtime = stage_runtime(weights.parent.parent)
    args = {"library": NAME, "version": VERSION}
    status = fetch_status(root, **args)
    assert status["link_files"] == 2 and status["files_expected"] == 0
    for extra, code in [({}, "permission_denied"), ({"account": account, "mode": "copy"}, "invalid_argument")]:
        with pytest.raises(LibraryError) as denied:
            deploy_assets(root, **args, **extra)
        assert denied.value.code == code
        assert not (root / "assets").exists()

    result = deploy_assets(root, **args, account=account, mode="link")
    assert result["plan_id"] == status["plan_id"] and result["plan_path"] is None
    assert result["library"] == NAME and result["library_version"] == VERSION
    assert result["store_kind"] == "root_files" and result["network_downloads"] == 0
    installed = {item["id"]: item for item in result["installed"]}
    assert set(installed) == {"weights", runtime_declaration()["python_runtime"]["asset"]}
    assert (root / "assets/blobs" / SHA256).samefile(runtime)
    item = installed["weights"]
    assert item["mode"] == "hardlink"
    assert item["size"] == 3 and result["bytes_installed"] == SIZE + 3
    digest = hashlib.sha256(b"abc").hexdigest()
    assert item["sha256"] == digest and (root / "assets/blobs" / digest).samefile(weights)
    assert blob_store.supply(root, {"sha256": digest}, None) == 3


@pytest.mark.parametrize("referenced", [False, True])
@pytest.mark.parametrize("include_runtime", [False, True])
def test_packaged_location_cannot_add_an_undeclared_file(tmp_path: Path, referenced: bool, include_runtime: bool) -> None:
    folder = _make_source(tmp_path / "source")
    runtime = local_files._entry(runtime_declaration()["assets"][0], FILENAME)
    refs = [runtime["id"] + "@any@" + runtime["version"]] if include_runtime else []
    if referenced:
        refs.append("extra@any@1")
    plan = finalize_plan({
        "schema": "asset-plan",
        "source": {"type": "library", "library_id": NAME},
        "operators": {f"{NAME}.count": refs},
        "entries": [*([runtime] if include_runtime else []),
                    {"id": "extra", "version": "1", "kind": "resource", "platform": "any",
                     "unpack": "none", "sources": [{"kind": "https", "url": "https://example.invalid/extra.bin"}]}],
    })
    (folder / "asset-plan.json").write_text(json.dumps(plan), encoding="utf-8")
    root = tmp_path / "data"
    install_library(root, legacy_wheel(folder))
    account = Accounts(root, tmp_path / "secrets").create("supplier", "admin")["account"]
    if include_runtime and not referenced:
        runtime_file = stage_runtime(Accounts.workspace_directory(root, "supplier"))
        with pytest.raises(LibraryError) as empty:
            fetch_library_assets(root, library=NAME, version=VERSION, dry_run=True)
        assert empty.value.code == "asset_plan_empty"
        status = fetch_status(root, library=NAME, version=VERSION)
        assert status["files_expected"] == 0 and status["link_files"] == 1
        deployed = deploy_assets(root, library=NAME, version=VERSION, account=account)
        assert [item["id"] for item in deployed["installed"]] == [runtime["id"]]
        assert deployed["network_downloads"] == 0 and (root / "assets/blobs" / SHA256).samefile(runtime_file)
        assert not (root / "asset-files").exists()
        return
    # Omitting the mandatory runtime and referencing an undeclared asset are both conflicts.
    for operation, options in [(fetch_library_assets, {"dry_run": True}), (deploy_assets, {"account": account})]:
        with pytest.raises(LibraryError) as denied:
            operation(root, library=NAME, version=VERSION, **options)
        assert denied.value.code == "asset_plan_conflict"
    assert not (root / "assets").exists() and not (root / "asset-files").exists()


def test_deploy_assets_budget_skips_entries(tmp_path: Path) -> None:
    from operonsi.assets.install import install_plan
    from operonsi.assets.plan import finalize_plan

    plan = finalize_plan({
        "schema": "asset-plan",
        "source": {"type": "library"},
        "manifest": None,
        "platform": "any",
        "bytes_total": 300,
        "entries": [
            {"id": "one", "version": "v1", "kind": "resource",
             "platform": "any", "unpack": "none", "size": 100,
             "sources": [{"type": "local", "path": "a.bin", "size": 100}]},
            {"id": "two", "version": "v1", "kind": "resource",
             "platform": "any", "unpack": "none", "size": 200,
             "sources": [{"type": "local", "path": "b.bin", "size": 200}]},
        ],
    }, created_at="2026-12-13T00:00:00Z")
    result = install_plan(plan, tmp_path / "store", dry_run=True,
                          budget_bytes=150)
    assert result["skipped"] == [
        {"id": "two", "version": "v1", "size": 200, "mode": "skipped",
         "code": "asset_over_budget"}]
    assert [entry["id"] for entry in result["entries"]] == ["one"]


def test_deploy_assets_allows_unverified_downloads_only_on_request(tmp_path: Path,
                                                                 monkeypatch) -> None:
    from operonsi.assets import install as install_module
    from operonsi.assets.plan import finalize_plan

    class FakeDownloader:
        last_digest = ""
        unverified: bool | None = None

        def __init__(self, *args, **kwargs):  # noqa: ANN002, ANN003
            pass

        def download(self, entry, destination, manifest=None, url=None,
                     unverified=False, **_kwargs):  # noqa: ANN001
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"payload!")
            self.last_digest = "f" * 64
            FakeDownloader.unverified = unverified
            return destination

    monkeypatch.setattr(install_module, "Downloader", FakeDownloader)
    plan = finalize_plan(
        {
            "schema": "asset-plan",
            "source": {"type": "library"},
            "manifest": None,
            "platform": "any",
            "bytes_total": 8,
            "entries": [
                {
                    "id": "remote-one",
                    "version": "v1",
                    "kind": "resource",
                    "platform": "any",
                    "unpack": "none",
                    "size": 8,
                    "sources": [{"type": "http", "url": "http://example.test/model.bin",
                                 "size": 8}],
                }
            ],
        },
        created_at="2026-12-13T00:00:00Z",
    )
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    root = tmp_path / "data"
    result = deploy_assets(root, plan=str(plan_file))
    assert result["unverified"] is True
    assert [item["id"] for item in result["installed"]] == ["remote-one"]
    assert FakeDownloader.unverified is True


def test_fetch_assets_dry_run_lists_plan_files(tmp_path: Path) -> None:
    root = _install_file_library(tmp_path, {
        "first": ("https://example.invalid/a.csv", b"abcde"),
        "second": ("https://example.invalid/b.csv", b"1234567"),
    })
    result = fetch_library_assets(root, library=NAME, version=VERSION, dry_run=True)
    assert result["library"] == NAME
    assert result["library_version"] == VERSION
    assert result["files_total"] == 2
    assert result["files_pending"] == 2
    assert result["bytes_pending"] == 12
    assert result["fetched"] == 0
    assert result["done"] is True
    one = fetch_library_assets(root, library=NAME, version=VERSION, dry_run=True, only=["second"])
    assert one["files_pending"] == 1 and one["bytes_pending"] == 7
    assert one["plan_id"] == result["plan_id"] and not (root / "asset-files").exists()


def test_verify_assets_reports_missing_and_size_mismatch(tmp_path: Path) -> None:
    root = _install_file_library(tmp_path, {
        "ok": ("https://example.invalid/ok.bin", b"data"),
        "short": ("https://example.invalid/short.bin", b"1234567890"),
        "gone": ("https://example.invalid/gone.bin", b"abc"),
    })
    dest = tmp_path / "fetched"
    (dest / "ok").mkdir(parents=True)
    (dest / "short").mkdir(parents=True)
    (dest / "ok" / "ok.bin").write_bytes(b"data")
    (dest / "short" / "short.bin").write_bytes(b"abc")
    result = verify_library_assets(root, library=NAME, version=VERSION, dest=dest, digest_limit=0)
    assert result["entries"] == 4 and result["link_files"] == 1
    assert not result["verified"] and result["digest_unchecked"] == 3
    assert result["counts"] == {
        "ok": 1, "missing": 1, "size_mismatch": 1, "digest_mismatch": 0, "no_source": 0,
    }
    assert {row["id"] for row in result["failures"]} == {"short", "gone"}


def _explicit_plan(tmp_path: Path, entries: list[dict]) -> Path:
    document = finalize_plan({"schema": "asset-plan", "source": {"type": "library", "name": NAME},
                              "entries": entries})
    file = tmp_path / "explicit-plan.json"
    file.write_text(json.dumps(document), encoding="utf-8")
    return file


def test_verify_assets_checks_every_file_in_a_multi_source_entry(tmp_path: Path) -> None:
    good = b"data"
    good_digest = hashlib.sha256(good).hexdigest()
    plan = _explicit_plan(tmp_path, [{
        "id": "multi", "version": "1", "kind": "resource", "platform": "any", "unpack": "none",
        "sources": [
            {"type": "http", "url": "https://example.invalid/first.bin", "size": 4, "sha256": good_digest},
            {"type": "http", "url": "https://example.invalid/second.bin", "size": 4,
             "sha256": hashlib.sha256(b"other").hexdigest()},
            {"type": "http", "url": "https://example.invalid/short.bin", "size": 10},
            {"type": "http", "url": "https://example.invalid/gone.bin", "size": 3},
        ],
    }])
    root = tmp_path / "data"
    dest = tmp_path / "fetched"
    (dest / "multi").mkdir(parents=True)
    (dest / "multi" / "first.bin").write_bytes(good)
    (dest / "multi" / "second.bin").write_bytes(good)
    (dest / "multi" / "short.bin").write_bytes(b"abc")

    result = verify_library_assets(root, plan=str(plan), dest=dest)
    assert result["entries"] == 1
    assert result["files"] == result["files_total"] == 4
    assert result["counts"] == {
        "ok": 1, "missing": 1, "size_mismatch": 1, "digest_mismatch": 1, "no_source": 0,
    }
    assert [row["path"] for row in result["results"]] == ["first.bin", "second.bin", "short.bin", "gone.bin"]
    assert [row["status"] for row in result["results"]] == ["ok", "digest_mismatch", "size_mismatch", "missing"]
    assert {row["path"] for row in result["failures"]} == {"second.bin", "short.bin", "gone.bin"}
    assert result["bytes_seen"] == 11
    assert result["bytes_expected"] == 21
    assert result["length_expected"] == 4
    assert result["length_checked"] == 3
    assert result["digest_expected"] == 2
    assert result["digest_checked"] == 2
    assert result["digest_unchecked"] == 0

    skipped = verify_library_assets(
        root, plan=str(plan), dest=dest, digest_limit=0
    )
    assert skipped["digest_expected"] == 2
    assert skipped["digest_checked"] == 0
    assert skipped["digest_unchecked"] == 2
    assert skipped["counts"] == {
        "ok": 2, "missing": 1, "size_mismatch": 1, "digest_mismatch": 0, "no_source": 0,
    }


@pytest.mark.parametrize("declared", [False, True], ids=["explicit-plan", "installed-library"])
def test_fetch_status_reads_durable_state(tmp_path: Path, declared: bool) -> None:
    if declared:
        root = _install_file_library(tmp_path, {
            "one": ("https://e.invalid/a.bin", b"data"),
            "two": ("https://e.invalid/b.bin", b"1234567890"),
        })
        args = {"library": NAME, "version": VERSION}
    else:
        root = tmp_path / "data"
        plan = _explicit_plan(tmp_path, [
            {"id": "one", "version": "1", "kind": "resource", "platform": "any",
             "unpack": "none", "sources": [{"type": "http", "url": "https://e.invalid/a.bin", "size": 4}]},
            {"id": "two", "version": "1", "kind": "resource", "platform": "any",
             "unpack": "none", "sources": [{"type": "http", "url": "https://e.invalid/b.bin", "size": 10}]},
        ])
        args = {"plan": str(plan)}
    dest = tmp_path / "fetched"
    dest.mkdir()
    (dest / "one").mkdir()
    (dest / "one/a.bin").write_bytes(b"data")
    state = {
        "plan_id": fetch_library_assets(root, dest=dest, dry_run=True, **args)["plan_id"],
        "files": {
            (dest / "one/a.bin").as_posix(): {"status": "done", "bytes": 4, "path": "a.bin",
                "sha256": hashlib.sha256(b"data").hexdigest(), "url": "https://e.invalid/a.bin"},
            str((dest / "two" / "b.bin").as_posix()): {"status": "partial", "bytes": 3, "path": "b.bin"},
        },
        "updated_at": "2026-12-13T01:02:03Z",
        "samples": [{"t": 1000, "bytes": 0}, {"t": 4600, "bytes": 4}],
    }
    (dest / ".fetch-state.json").write_text(json.dumps(state), encoding="utf-8")
    result = fetch_status(root, dest=dest, **args)
    assert result["files_done"] == 1
    assert result["files_partial"] == 1
    assert result["bytes_done"] == 4
    assert result["bytes_declared"] == 14
    assert result["remaining_bytes"] == 10
    assert result["bytes_per_second"] is not None
    assert result["eta_seconds"] == 9000
    assert result["files_verified"] == (1 if declared else 0)
    (dest / "one/a.bin").unlink()
    assert fetch_status(root, dest=dest, **args)["files_done"] == 0


def test_deploy_assets_uses_fetched_files(tmp_path: Path) -> None:
    plan = _explicit_plan(tmp_path, [
        {"id": "n1", "version": "1", "kind": "resource", "platform": "any",
         "unpack": "none", "sources": [{"type": "http", "url": "https://e.invalid/numbers.txt"}]},
    ])
    root = tmp_path / "data"
    fetched = tmp_path / "fetch"
    target = fetched / "n1" / "numbers.txt"
    target.parent.mkdir(parents=True)
    target.write_text("data", encoding="utf-8")
    result = deploy_assets(root, plan=str(plan), fetched_dir=fetched)
    assert result["plan_path"] == str(plan) and result["library"] is None
    assert result["installed"] and result["network_downloads"] == 0
    assert result["installed"][0]["sha256"] == hashlib.sha256(b"data").hexdigest()
    index = json.loads((root / "assets" / "index.json").read_text(encoding="utf-8"))
    record = next(row for row in index["entries"].values() if row["id"] == "n1")
    assert record["size"] == 4  # measured fetched bytes, not the plan's missing size


def test_search_asset_returns_registry_matches(tmp_path: Path, monkeypatch) -> None:
    from operonsi import libraries
    from operonsi.assets import download as download_mod

    root = tmp_path / "data"
    root.mkdir()
    (root / "asset-registries.json").write_text(
        '{"schema": "asset-registries/1", "registries": ['
        '{"name": "demo", "manifest_url": "https://example.org/manifest.json", "base_url": "https://example.org/files"}]}',
        encoding="utf-8",
    )

    class FakeDownloader:
        def __init__(self, *args, **kwargs):
            pass

        def download(self, url, target):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                '{"artifacts": [{"id": "demo-data", "version": "1", "platform": "any", '
                '"url": "demo-data.tar.gz", "size_bytes": 4, "sha256": "' + "a" * 64 + '"},'
                '{"id": "other-data", "version": "1", "platform": "linux", "url": "other.tar.gz"}]}',
                encoding="utf-8",
            )
            return target

    monkeypatch.setattr(download_mod, "Downloader", FakeDownloader)
    found = libraries.search_library_asset(root, query="demo")
    assert [row["id"] for row in found["results"]] == ["demo-data"]
    assert found["results"][0]["url"] == "https://example.org/files/demo-data.tar.gz"
    assert libraries.search_library_asset(root, id="other-data")["results"][0]["platform"] == "linux"


def test_search_command_is_exposed_by_argv(tmp_path: Path) -> None:
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-m", "operonsi.root_cli", "--root", str(tmp_path), "library-installer", "search", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "--registries" in proc.stdout


def test_fetch_assets_dedupes_identical_files(tmp_path: Path) -> None:
    from operonsi.assets.fetch import fetch_assets

    def entry(entry_id: str, url: str, size: int) -> dict:
        return {"id": entry_id, "kind": "resource",
                "sources": [{"type": "http", "url": url, "size": size}]}

    plan = {"schema": "asset-plan", "plan_id": "a" * 64,
            "entries": [entry("one", "https://example.invalid/model.pt", 566),
                        entry("two", "https://example.invalid/model.pt", 566)]}
    result = fetch_assets(plan, tmp_path / "dest", dry_run=True)
    assert result["files_total"] == 2
    assert result["files_pending"] == 1


def test_fetch_assets_keeps_mirrors_but_flags_declared_disagreement(tmp_path: Path) -> None:
    from operonsi.assets.fetch import _entry_files, fetch_assets

    def entry(*sources: dict) -> dict:
        return {"id": "resource", "kind": "resource",
                "sources": [{"type": "http", **source} for source in sources]}

    # Equal basename + equal declared size: one payload, second URL is a mirror.
    plan = {"schema": "asset-plan", "plan_id": "b" * 64, "entries": [
        entry({"url": "https://a.invalid/uniref90.fasta.gz", "size": 10},
              {"url": "https://b.invalid/uniref90.fasta.gz", "size": 10}),
    ]}
    assert fetch_assets(plan, tmp_path / "one", dry_run=True)["files_pending"] == 1

    # Equal basename but conflicting declared sizes: still one payload (do not
    # download one file twice), the disagreement is kept on the record so the
    # transfer can verify the served length before materialising the bytes.
    conflict = {"id": "resource", "kind": "resource", "sources": [
        {"type": "http", "url": "https://a.invalid/envdb.tar.gz", "size": 10},
        {"type": "http", "url": "https://b.invalid/envdb.tar.gz", "size": 12},
    ]}
    files = _entry_files(conflict)
    assert len(files) == 1 and files[0].get("mirror_size_mismatch") is True
    assert len(files[0]["mirrors"]) == 1

    # No digest and no size: equality is unknowable from metadata, so the
    # transfer must prove it (probe) before the mirror is used.
    unknown = {"schema": "asset-plan", "plan_id": "d" * 64, "entries": [
        entry({"url": "https://a.invalid/model.pt"},
              {"url": "https://b.invalid/model.pt"}),
    ]}
    assert fetch_assets(unknown, tmp_path / "three", dry_run=True)["files_pending"] == 1
