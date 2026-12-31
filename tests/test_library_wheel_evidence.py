"""Operator evidence at the public wheel boundary in docs/protocol/operator-library.md."""

from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from operonsi.assets.plan import finalize_plan
from operonsi.assets.local_files import _entry
from scripts.build_operator_runtime import runtime_declaration
from operonsi.libraries import (
    LibraryError, build_library_wheel, install_library, list_libraries,
    payload_digest, payload_files, read_library_wheel, show_operator, wheel_filename,
)
from operonsi.libraries.manifest import load_manifest
from library_fixtures import counter_entry, counting_wheel, csv_writer, legacy_wheel
from test_fixed_library_package import make_package


REQUIRED = ("operator.json", "operator.md", "validation.json")
FILES = (*REQUIRED, "asset-plan.json")


def _external_wheel(source):
    """Simulate an external packager that recalculates the payload digest after every edit."""
    manifest = load_manifest(source / "library.json")
    name, version = manifest["library"]["name"], manifest["library"]["version"]
    files = payload_files(source)
    manifest["package_sha256"] = payload_digest(manifest, files)
    files["library.json"] = json.dumps(manifest).encode()
    path = source.parent / wheel_filename(name, version)
    with ZipFile(path, "w") as archive:
        for filename, raw in files.items():
            archive.writestr(f"operonsi_library/{name}/{filename}", raw)
    return path


def _rejected(source):
    with pytest.raises(LibraryError) as build:
        build_library_wheel(source)
    assert build.value.code == "library_manifest_invalid" and build.value.field == "operators"
    assert not list(source.parent.glob("*.whl"))
    wheel = _external_wheel(source)
    data = source.parent / "data"
    for check in (read_library_wheel, lambda path: install_library(data, path)):
        with pytest.raises(LibraryError) as error:
            check(wheel)
        assert error.value.code == build.value.code and error.value.field == "operators"
    assert not list_libraries(data)


@pytest.fixture
def third_party(tmp_path):
    source = tmp_path / "numeric"
    library = {"name": "numeric-tools", "version": "4.1.0"}
    writer = {"id": "numbers.csv", "title": "Export integers", "entry": "operators.copies:run",
              "inputs": {"form": "form"}, "outputs": {"csv": "text"}, "parameters": {},
              **runtime_declaration()}
    target = csv_writer(source, library, writer)
    plan = finalize_plan({"schema": "asset-plan", "source": {"type": "operator", "operator": writer["id"]},
                          "entries": [_entry(asset, asset["mount"]) for asset in writer["assets"]]})
    (target / "asset-plan.json").write_bytes(json.dumps(plan).encode())
    (source / "library.json").write_bytes(json.dumps(dict(library=library, operators=[writer])).encode())
    return source


@pytest.mark.parametrize("legacy_plan", [False, True])
def test_third_party_writer_builds_reproducibly_with_its_own_files(third_party, tmp_path, legacy_plan):
    files = third_party / "operators/copies"
    if not legacy_plan:
        (files / "asset-plan.json").unlink()
    path = Path(build_library_wheel(third_party))
    original = path.read_bytes()
    package = read_library_wheel(path)
    assert package["files"] == payload_files(third_party)
    names = FILES if legacy_plan else REQUIRED
    assert set(package["files"]) == {"operators/copies.py", *("operators/copies/" + name for name in names)}
    data = tmp_path / "data"
    installed = install_library(data, path)
    assert Path(build_library_wheel(Path(installed["path"]), tmp_path / "again")).read_bytes() == original
    detail = show_operator(data, "numeric-tools", "numbers.csv", library_version="4.1.0")
    assert detail["documentation"].encode() == (files / "operator.md").read_bytes()
    for key, name in (("validation", "validation.json"), ("declaration", "operator.json")):
        assert detail[key] == json.loads((files / name).read_bytes())
    assert "asset_plan" not in detail
    assert detail["asset_requirements"] == detail["declaration"]["assets"] == runtime_declaration()["assets"]
    case, = detail["validation"]["cases"]
    assert case["reference"]["implementation"] == "csv.reader"
    assert case["expected"] == case["observed"] == [[-2, 3], [0, 4]]


@pytest.mark.parametrize("change", ["helper", "initializer", "other-operator"])
def test_multimodule_measurement_covers_exact_sources_and_each_sibling(tmp_path, change):
    source, _ = make_package(tmp_path)
    folder = source / "operators"
    (folder / "__init__.py").write_bytes(b"release = 1\n")
    (folder / "helper.py").write_bytes(b"def count(rows): return len(rows)\n")
    (folder / "count.py").write_bytes(counter_entry("from .helper import count", 'count(inputs["csv"].splitlines())'))
    wheel = Path(counting_wheel(source))
    package = read_library_wheel(wheel)
    wheel.unlink()
    for name in ("count", "length"):
        evidence = json.loads(package["files"][f"operators/{name}/validation.json"])
        case, = evidence["cases"]
        assert case["expected"] == case["observed"]
        assert case["observed"]["rows"]["data"] == [[2]]
        assert evidence["operator"]["operator_id"] == "prices." + name
    if change == "other-operator":
        for filename in FILES:
            (folder / "length" / filename).unlink()
    else:
        path = folder / ("helper.py" if change == "helper" else "__init__.py")
        path.write_bytes(path.read_bytes() + b"# new source bytes\n")
    _rejected(source)


def test_historical_wheel_is_readable_but_new_build_requires_evidence(tmp_path):
    source, _ = make_package(tmp_path)
    with pytest.raises(LibraryError) as error:
        build_library_wheel(source)
    assert error.value.code == "library_manifest_invalid" and error.value.field == "operators"
    path = Path(legacy_wheel(source))
    original = path.read_bytes()
    installed = install_library(tmp_path / "data", path)
    detail = show_operator(tmp_path / "data", "prices", "prices.count")
    assert detail["validation"] is None and "documentation" not in detail and "asset_plan" not in detail
    with pytest.raises(LibraryError) as error:
        build_library_wheel(installed["path"], out=path)
    assert error.value.field == "operators" and path.read_bytes() == original


def test_shared_review_and_apply_require_evidence_but_no_asset_plan(tmp_path, third_party):
    from operonsi.accounts import Accounts
    from test_workspace_contract_review import active_gateway

    source, _ = make_package(tmp_path)
    old = Path(legacy_wheel(source))
    (third_party / "operators/copies/asset-plan.json").unlink()
    current = Path(build_library_wheel(third_party))
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")
    with active_gateway(tmp_path) as client:
        login = client.post("/api/auth/login", json={"account": "owner", "password": owner["password"]})
        client.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
        for wheel in (old, current):
            raw = wheel.read_bytes()
            folder = "@root/operator-packages/"
            params = {"directory": folder, "name": wheel.name}
            assert client.post("/api/workspace/upload", params=params, content=raw).status_code == 201
            for command in ("library.review", "library.apply"):
                args = {"file": folder + wheel.name}
                if command == "library.apply":
                    args["sha256"] = sha256(raw).hexdigest()
                reply = client.post("/api/execute", json={"command": command, "args": args})
                if wheel == old:
                    assert reply.status_code == 400 and reply.json()["error"]["code"] == "invalid_material"
                    assert not list_libraries(data)
                    continue
                result = reply.raise_for_status().json()["result"]
                assert (result["name"], result["version"]) == ("numeric-tools", "4.1.0")
                assert result["sha256"] == sha256(raw).hexdigest()
                assert "asset_plan" not in result
                assert bool(list_libraries(data)) == (command == "library.apply")


@pytest.mark.parametrize("library,release", [
    ("operonsi-association", "1.0.1"),
    ("operonsi-classification", "1.0.2"),
    ("operonsi-influence", "1.0.1"),
    ("operonsi-matrix", "1.3.1"), ("operonsi-matrix", "1.3.2"),
    ("operonsi-partition", "1.1.1"),
    ("operonsi-seed", "2.7.1"),
    ("operonsi-spatial", "1.4.1"),
    ("operonsi-statistics", "1.5.1"),
    ("operonsi-twosample", "1.0.1"),
    ("tables", "1.4.2"),

    # These releases predate the rename. Their evidence pins retain the original identity.
    ("tables", "1.3.0"), ("operon-seed", "2.6.0"), ("operon-spatial", "1.3.0"),
    ("tables", "1.4.0"), ("operon-seed", "2.7.0"), ("operon-spatial", "1.4.0"),
    ("operon-statistics", "1.5.0"), ("operon-matrix", "1.3.0"), ("operon-partition", "1.1.0"),
    ("operon-classification", "1.0.1"), ("operon-influence", "1.0.0"), ("operon-twosample", "1.0.0"),
    ("operon-association", "1.0.0"),
    ("operonsi-calibration", "1.0.0"), ("operonsi-grayscale", "1.0.0"), ("operonsi-similarity", "1.0.0"),
    ("operonsi-partial", "1.0.0"), ("operonsi-probability", "1.0.0"), ("operonsi-posthoc", "1.0.0"),
    ("operonsi-binomial", "1.0.0"), ("operonsi-alignment", "1.0.0"), ("operonsi-annotation", "1.0.0"),
    ("operonsi-glm", "1.0.0"),
    ("operonsi-forecast", "1.0.0"),
    ("operonsi-agreement", "1.0.0"), ("operonsi-diagnostics", "1.0.0"),
])
def test_new_official_release_cannot_strip_all_companions(tmp_path, library, release):
    source, _ = make_package(tmp_path, library, release)
    _rejected(source)


@pytest.mark.parametrize("filename,only", [(name, False) for name in REQUIRED] + [(name, True) for name in FILES])
def test_partial_third_party_operator_files_are_rejected(third_party, filename, only):
    for name in FILES:
        if (name == filename) != only:
            (third_party / "operators/copies" / name).unlink()
    _rejected(third_party)


@pytest.mark.parametrize("change", ["implementation", "declaration", "comparison", "plan", "description", "extra"])
def test_recomputed_package_digest_does_not_hide_mismatched_evidence(third_party, change):
    target = third_party / "operators/copies"
    if change == "implementation":
        path = third_party / "operators/copies.py"
        path.write_bytes(path.read_bytes() + b"# revision\n")
    elif change == "declaration":
        path = target / "operator.json"
        metadata = json.loads(path.read_bytes())
        metadata["parameters"]["limit"] = {"required": False, "type": "integer"}
        path.write_bytes(json.dumps(metadata).encode())
    elif change == "comparison":
        path = target / "validation.json"
        evidence = json.loads(path.read_bytes())
        evidence["cases"][0]["observed"][0][0] = 99
        path.write_bytes(json.dumps(evidence).encode())
    elif change == "plan":
        plan = finalize_plan({"schema": "asset-plan", "source": {"type": "operator", "operator": "foreign.csv"},
                              "entries": []})
        (target / "asset-plan.json").write_bytes(json.dumps(plan).encode())
    elif change == "description":
        path = target / "operator.md"
        path.write_bytes(path.read_bytes().replace(b"numbers.csv", b"other.csv"))
    else:
        (third_party / "validation.json").write_bytes((target / "validation.json").read_bytes())
    _rejected(third_party)
