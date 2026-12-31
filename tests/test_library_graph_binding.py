"""Local selection, exact graph revisions and freezing per docs/protocol/operator-library.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfile

import pytest

from operonsi import analysis, analysis_catalog as catalog, root_maintenance
from operonsi.accounts import Accounts
from operonsi.assets import AssetError, library_files, managed
from operonsi.assets.inspection import reference
from operonsi.capsules import frozen, interpreter
from operonsi.graphs.bindings import normalize
from operonsi.libraries import (
    build_library_wheel, install_library, list_operators, show_operator, uninstall_library,
)
from library_fixtures import counting_wheel, legacy_wheel, table_companions
from runtime_assets import install as install_runtime, runtime_path
from scripts.build_operator_runtime import FILENAME, SHA256
from test_analysis_surfaces import Analyst, _build, analysts
from test_fixed_library_package import declaration, make_package


RAW = {"csv": "\ufeffitem,value\r\nA,5\r\nA,7\r\n"}
TABLES = Path(__file__).resolve().parents[1] / "library/tables"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for key in ("OPERONSI_DATA", "OPERONSI_SECRETS", "OPERONSI_TICKET", "OPERONSI_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    return analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})


def _install(ws, release="2.0.0", *, changed=None):
    folder, doc = make_package(ws.data.parent, version=release)
    if changed == "metadata":
        doc["operators"][0]["parameters"]["limit"]["required"] = True
    (folder / "library.json").write_text(json.dumps(doc), encoding="utf-8")
    source = folder / "operators/count.py"
    body = b"# price count\r\n" + source.read_bytes()
    source.write_bytes(body + (b"# different implementation\n" if changed == "source" else b""))
    if changed == "package":
        module = source.with_suffix("")
        module.mkdir()
        source = source.rename(module / "__init__.py")
    install_library(ws.data, counting_wheel(folder))
    return source.read_bytes().decode("utf-8")


def _graph(version="2.0.0"):
    return {
        "graph_id": "count_items", "inputs": {"csv": {"file": "items.csv", "type": "text"}},
        "nodes": [{"id": "count", "operator": {"library_id": "prices", "library_version": version,
                                               "operator_id": "prices.count"},
                   "params": {"limit": 8}, "inputs": {"csv": "input.csv"}}],
        "outputs": {},
    }


def _legacy_review(ws, saved, inputs):
    from historical_capsule import historical_plan

    for call in (lambda: ws.check(saved["revision"]), lambda: ws.build(saved["revision"], json.dumps(inputs))):
        with pytest.raises(analysis.AnalysisError, match="validation evidence") as failure:
            call()
        assert failure.value.code == "build_failed" and not ws.capsules.exists()
    sources = {}
    graph = saved["graph"]
    catalog = analysis._graph_catalog(graph, data=ws.data, building=True, sources=sources)
    original = historical_plan(graph, inputs, catalog, sources=sources)
    capsule = original["capsule_id"]
    path = ws.capsules / capsule / "plan.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(analysis._encode(original))
    assert ws.preview(capsule)["revision"] == saved["revision"]
    return capsule


def _review_only(ws, saved):
    built = ws.build(saved["revision"], json.dumps(RAW))
    capsule = built["capsule_id"]
    preview = ws.preview(capsule)
    assert preview["unsupported_operators"] == [saved["graph"]["nodes"][0]["operator"]]
    assert preview["sent"] is False
    with pytest.raises(analysis.AnalysisError) as failure:
        ws.run(capsule)
    assert failure.value.code == "invalid_plan"
    assert not (ws.capsules / capsule / "runs").exists()
    assert not (ws.base / "cache").exists()
    return capsule


def _saved_graph(version="2.0.0"):
    graph = _graph(version)
    del graph["inputs"]["csv"]["file"]
    return graph


def test_discovery_matches_installed_library_releases_in_this_root_only(ws, analysts):
    from test_workspace_contract_review import active_gateway

    alice, _ = analysts
    other = ws.data.parent / "other"
    other.mkdir()
    accounts = Accounts(other / "data", other / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap("owner")
    _install(ws)
    _install(ws, "3.0.0", changed="source")
    selection = {"library_id": "prices", "operator_id": "prices.count"}
    with active_gateway(other) as client:
        reader = Analyst(other, accounts, client, "alice")
        assert not reader.cli("discover", **selection)["operators"]
    expected = {"2.0.0", "3.0.0"}
    assert {row["library_version"] for row in alice.cli("discover", **selection)["operators"]} == expected
    assert {row["library_version"] for row in root_maintenance.operator_list(ws.data, "prices")
            if row["operator_id"] == "prices.count"} == expected
    assert not alice.cli("discover", **selection, library_version="1.2.0")["operators"]
    for version in sorted(expected):
        found = alice.cli("discover", **selection, library_version=version)
        assert found["operators"] == [declaration(version=version)]
        assert found["unsupported_operators"] == [_graph(version)["nodes"][0]["operator"]]
        assert "source" not in found and "entry" not in found["operators"][0]
    uninstall_library(ws.data, "prices", "2.0.0")
    assert alice.cli("discover", **selection)["operators"] == [declaration(version="3.0.0")]


def test_two_saved_revisions_bind_library_versions_without_granting_execution(ws):
    _install(ws)
    _install(ws, "3.0.0", changed="source")
    first = ws.save(json.dumps(_graph()), create_only=True)
    second = ws.save(json.dumps(_graph("3.0.0")), base_revision=first["revision"])
    assert first["revision"] != second["revision"]
    for saved, version in ((first, "2.0.0"), (second, "3.0.0")):
        assert saved["graph"] == _saved_graph(version)
        _review_only(ws, saved)
    uninstall_library(ws.data, "prices", "2.0.0")
    with pytest.raises(analysis.AnalysisError) as failure:
        ws.build(first["revision"], json.dumps(RAW))
    assert failure.value.code == "build_failed"
    _review_only(ws, second)
    uninstall_library(ws.data, "prices", "3.0.0")
    assert ws.show(first["revision"]) == first
    assert ws.show(second["revision"]) == second


def test_verified_package_can_be_frozen_without_granting_execution(ws, monkeypatch):
    source = _install(ws)
    detail = show_operator(ws.data, "prices", "prices.count")
    key = ("prices", "2.0.0", "prices.count")
    assert detail["declaration"] == declaration()
    assert normalize(_graph(), {key: detail["declaration"]}) == _graph()
    mapping = {key: (detail["declaration"], source)}
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected execution or preparation during offline inspection")

    monkeypatch.setattr(interpreter, "_prepare", forbidden)
    monkeypatch.setattr(interpreter, "_run", forbidden)
    saved = ws.save(json.dumps(_graph()))
    capsule = _review_only(ws, saved)
    path = ws.capsules / capsule / "plan.json"
    before = path.read_bytes()
    uninstall_library(ws.data, "prices", "2.0.0")
    monkeypatch.setattr(analysis, "_catalog", forbidden)
    assert frozen.verify(json.loads(before)) == (_saved_graph(), RAW, mapping)
    assert ws.preview(capsule)["unsupported_operators"] == [_graph()["nodes"][0]["operator"]]
    assert ws.list()["capsules"] == [
        {"revision": saved["revision"], "capsule_id": capsule, "runs": [], "run_supported": False}]
    assert path.read_bytes() == before
    with pytest.raises(ValueError, match="unapproved operator"):
        interpreter.check_trusted(mapping)


@pytest.mark.parametrize("changed", ["metadata", "source"])
def test_different_library_version_cannot_silently_switch_an_earlier_revision(ws, changed):
    first = _install(ws)
    saved = ws.save(json.dumps(_graph()))
    _install(ws, "3.0.0", changed=changed)
    report = analysis.discover(data=ws.data, operator_id="prices.count")
    assert "ambiguous_operators" not in report
    assert [op["library_version"] for op in report["operators"]] == ["2.0.0", "3.0.0"]
    assert analysis.discover(data=ws.data, **_graph()["nodes"][0]["operator"])["operators"] == [declaration()]
    capsule = _review_only(ws, saved)
    plan = json.loads((ws.capsules / capsule / "plan.json").read_bytes())
    assert frozen.verify(plan)[2] == {("prices", "2.0.0", "prices.count"): (declaration(), first)}
    uninstall_library(ws.data, "prices", "2.0.0")
    with pytest.raises(analysis.AnalysisError) as failure:
        ws.build(saved["revision"], json.dumps(RAW))
    assert failure.value.code == "build_failed"
    assert ws.show(saved["revision"]) == saved


def _install_table_packages(ws, *, change=None, library="tables", version="1.4.2"):
    approved = {}
    folder = ws.data.parent / f"{library}-{version}"
    current = (library, version) == ("tables", "1.4.2")
    (folder / "operators").mkdir(parents=True)
    if change == "initializer":
        (folder / "operators/__init__.py").write_bytes(b"extra = True\n")
    declarations = []
    for identifier in ("table.group", "table.m49_region", "chart.bar", "report.summary"):
        name = identifier.split(".")[1]
        payload = TABLES / identifier
        meta = json.loads((payload / "operator.json").read_bytes())
        source = (payload / "operator.py").read_bytes()
        approved["tables", "1.4.2", identifier] = meta.copy(), source.decode("utf-8")
        assert meta.pop("library_id") == "tables" and meta.pop("library_version") == "1.4.2"
        assert meta.pop("operator_id") == identifier
        if identifier == "table.group":
            if change == "source":
                source += b"# different bytes\n"
            elif change == "metadata":
                meta["parameters"] = {**meta["parameters"], "additional": {"required": False, "type": "string"}}
        (folder / "operators" / f"{name}.py").write_bytes(source)
        if current:
            table_companions(folder, f"operators/{name}.py", identifier)
        declarations.append({**meta, "id": identifier, "title": identifier, "entry": f"operators.{name}:run"})
    manifest = {"library": {"name": library, "version": version}, "operators": declarations}
    (folder / "library.json").write_bytes(json.dumps(manifest).encode())
    wheel = build_library_wheel(folder) if current else legacy_wheel(folder)
    install_library(ws.data, wheel)
    interpreter.check_trusted(approved)
    assert {(row["library_id"], row["library_version"], row["operator_id"])
            for row in list_operators(ws.data, library=library, library_version=version)} == {
        (library, version, key[2]) for key in approved}
    return approved


@pytest.mark.parametrize("standalone_removed", ["before_save", "before_build", "after_build"])
def test_exact_approved_source_in_wheels_is_selectable_and_replays_after_uninstall(
        ws, monkeypatch, standalone_removed):
    example = analysis.discover()["example"]
    approved = _install_table_packages(ws)
    missing = ws.data.parent / "absent"
    if standalone_removed == "before_save":
        monkeypatch.setattr(analysis, "TABLES", missing)
    saved = ws.save(json.dumps(example["graph"]))
    if standalone_removed == "before_build":
        monkeypatch.setattr(analysis, "TABLES", missing)
    built = ws.build(saved["revision"], json.dumps(example["inputs"]))
    capsule = built["capsule_id"]
    path = ws.capsules / capsule / "plan.json"
    original = path.read_bytes()
    _, _, selected = frozen.verify(json.loads(original), check_operators=interpreter.check_trusted)
    assert selected == {k: v for k, v in approved.items() if k[2] != "table.m49_region"}
    install_runtime(ws.data)
    first = ws.run(capsule, "first")
    files = ws.export(capsule, first["run_id"])["files"]
    uninstall_library(ws.data, "tables", "1.4.2")
    monkeypatch.setattr(analysis, "TABLES", missing)
    assert not list_operators(ws.data)
    with pytest.raises(analysis.AnalysisError):
        ws.build(saved["revision"], json.dumps(example["inputs"]))
    assert ws.show(saved["revision"]) == saved
    replay = ws.run(capsule, "after")
    assert replay["run_id"] != first["run_id"]
    assert ws.export(capsule, replay["run_id"])["files"] == files
    assert ws.result(capsule, first["run_id"]) == first
    assert path.read_bytes() == original
    assert not list((ws.base / "cache").iterdir())


def test_identical_implementation_in_two_releases_preserves_distinct_pins(ws):
    source = _install(ws)
    assert _install(ws, "3.0.0") == source
    saved = ws.save(json.dumps(_graph()))
    assert analysis.discover(data=ws.data, operator_id="prices.count")["operators"] == [
        declaration(), declaration(version="3.0.0")]
    _review_only(ws, saved)
    uninstall_library(ws.data, "prices", "3.0.0")
    assert ws.save(json.dumps(_graph())) == saved
    _review_only(ws, saved)


def test_root_operator_catalog_merges_exact_table_copies_and_keeps_distinct_releases(ws, monkeypatch):
    rows = root_maintenance.operator_list(ws.data, "tables", library_version="1.4.2")
    assert len(rows) == 4 and not list_operators(ws.data)
    approved = _install_table_packages(ws)
    _install_table_packages(ws, library="table", version="7.0.0")
    assert root_maintenance.operator_list(ws.data, "tables") == rows
    assert [row["library_id"] for row in root_maintenance.operator_list(ws.data)] == ["table"] * 4 + ["tables"] * 4
    for (library, release, identifier), (declaration, _) in approved.items():
        selected = root_maintenance.operator_show(ws.data, identifier, library=library, library_version=release)
        assert selected["declaration"] == declaration
    with pytest.raises(root_maintenance.MaintenanceError) as unavailable:
        root_maintenance.operator_show(ws.data, "table.group", library="tables", library_version="7.0.0")
    assert unavailable.value.code == "library_version_unavailable"
    assert unavailable.value.details == {"available": ["1.4.2"]}
    monkeypatch.setattr(analysis, "TABLES", ws.data.parent / "absent")
    assert root_maintenance.operator_list(ws.data, "tables") == list_operators(ws.data, library="tables")
    detail = root_maintenance.operator_show(ws.data, "table.group", library="tables", library_version="1.4.2")
    assert "missing_code" in detail.pop("form_info")["en"]
    assert detail == show_operator(ws.data, "tables", "table.group", library_version="1.4.2")


def test_library_filter_rechecks_collections_and_returns_only_matching_identities(ws, monkeypatch, record_property):
    _install(ws)
    _install(ws, "3.0.0")
    _install_table_packages(ws)
    reads = []
    snapshot = catalog._snapshot

    def observed(directory, name, version):
        reads.append((name, version))
        return snapshot(directory, name, version)

    monkeypatch.setattr(catalog, "_snapshot", observed)
    all_rows = root_maintenance.operator_list(ws.data)
    installed = [("prices", "2.0.0"), ("prices", "3.0.0"), ("tables", "1.4.2")]
    assert reads == installed
    table_keys = {"library": "tables", "library_version": "1.4.2"}
    expected = [row for row in all_rows if row["library_id"] == "tables"]
    reads.clear()
    assert root_maintenance.operator_list(ws.data, **table_keys) == expected
    detail = root_maintenance.operator_show(ws.data, "table.group", **table_keys)
    assert detail["declaration"]["operator_id"] == "table.group"
    assert reads == installed * 2
    reads.clear()
    with pytest.raises(root_maintenance.MaintenanceError) as error:
        root_maintenance.operator_show(ws.data, "prices.count", library="prices", library_version="4.0.0")
    assert error.value.code == "library_version_unavailable"
    assert error.value.details == {"available": ["2.0.0", "3.0.0"]}
    assert reads == installed
    reads.clear()
    select = {"library_id": "prices", "library_version": "2.0.0"}
    before = analysis.discover(data=ws.data, **select)
    assert [v["operator_id"] for v in before["operators"]] == ["prices.count", "prices.length"]
    assert before["operators"][0] == declaration()
    source = {"name": "prices", "version": "2.0.0", "subset": False}
    assert before["operator_collections"] == [
        {**select, "operator_id": op["operator_id"], "collections": [source]} for op in before["operators"]]
    assert reads == installed
    module, = (ws.data / "libraries/prices/2.0.0").rglob("count.py")
    original = module.read_bytes()
    module.write_bytes(original + b"# changed after lookup\n")
    damaged = analysis.discover(data=ws.data, **select)
    assert not damaged["operators"] and "operator_collections" not in damaged
    with pytest.raises(root_maintenance.MaintenanceError) as invalid:
        root_maintenance.operator_show(ws.data, "prices.count", library="prices", library_version="2.0.0")
    assert invalid.value.details == {"available": ["3.0.0"]}
    module.write_bytes(original)
    assert analysis.discover(data=ws.data, **select) == before
    assert reads == installed * 4
    reads.clear()
    absent = analysis.discover(data=ws.data, library_id="absent")
    assert not absent["operators"] and "operator_collections" not in absent
    assert not root_maintenance.operator_list(ws.data, "absent")
    assert reads == installed * 2
    record_property("catalog_scope", json.dumps(dict(installed=installed, filtered_operators=len(before["operators"]),
        tampering_detected=True, restored=True, available=error.value.details["available"])))


@pytest.fixture
def managed_workspaces(ws):
    accounts = Accounts(ws.data, ws.root / "secrets", execution_root=ws.root)
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")["account"]
    reader = accounts.create("reader")["account"]
    return accounts, owner, analysis.Workspace(ws.data, reader, root=ws.root)


def test_explicit_tables_selection_does_not_follow_a_workspace_package(managed_workspaces, monkeypatch):
    accounts, owner, ws = managed_workspaces
    admin = analysis.Workspace(accounts.data_root, owner, root=ws.root)
    approved = _install_table_packages(ws)
    _install(ws)
    creator = {"username": owner["username"]}
    with pytest.raises(analysis.AnalysisError) as denied:
        ws.asset_plan(creator, names=["table.m49_region"], version="1.4.2")
    assert denied.value.code == "permission_denied"
    selected = admin.asset_plan(creator, names=["table.m49_region"], version="1.4.2")
    assert selected["source"]["files"] == approved["tables", "1.4.2", "table.m49_region"][0]["assets"]
    monkeypatch.setattr(analysis, "TABLES", ws.data.parent / "absent")
    report = analysis.discover(data=ws.data, library_id="tables", operator_id="table.m49_region", library_version="1.4.2")
    assert "unsupported_operators" not in report
    assert report["example"] and report["table_library"]["state"] == "absent"
    assert [row["mount"] for row in ws.assets()["files"]] == [FILENAME, "m49-regions.csv"]
    for version in (None, "1.0.0", "1.4.2"):
        with pytest.raises(analysis.AnalysisError) as error:
            admin.asset_plan(creator, names=["table.m49_region"], version=version)
        assert error.value.code == "operator_not_found"
    with pytest.raises(analysis.AnalysisError):
        admin.asset_plan(creator, names=["prices.count"], version="2.0.0")


@pytest.mark.parametrize("damaged", [False, True])
def test_stale_table_selection_can_only_use_a_matching_verified_release(managed_workspaces, monkeypatch, damaged):
    import shutil

    accounts, owner, ws = managed_workspaces
    args = (ws.root, accounts, owner)
    _install_table_packages(ws, library="table", version="7.0.0")
    name = "table.m49_region"
    standalone = ws.root / "standalone"
    shutil.copytree(TABLES, standalone)
    monkeypatch.setattr(analysis, "TABLES", standalone)
    selected = managed.generate(*args, "tables", "1.4.2", [name])
    path, document = managed.resolve(*args, **reference(selected))
    assert document["source"]["packaged"] is True
    before = path.read_bytes()

    def check_other_release():
        found = analysis.discover(data=ws.data, library_id="table", library_version="7.0.0", operator_id=name)
        assert [row["library_id"] for row in found["operators"]] == ["table"]
        # The homonym is a historical wheel without the required validation material.
        with pytest.raises(AssetError) as missing:
            managed.generate(*args, "table", "7.0.0", [name])
        assert missing.value.code == "operator_not_found"

    check_other_release()
    if damaged:
        (standalone / name / "operator.py").write_bytes(b"# damaged")
    else:
        (standalone / name).rename(ws.root / "removed")
    for names in ([name], ["table.group", name]):
        with pytest.raises(AssetError) as failed:
            managed.generate(*args, "tables", "1.4.2", names)
        assert failed.value.code == "operator_not_found"
    with pytest.raises(AssetError) as stale:
        managed.resolve(*args, **reference(selected))
    assert stale.value.code == "operator_not_found"
    check_other_release()
    assert path.read_bytes() == before
    assert managed.inventory(*args)["plans"] == [selected]
    _install_table_packages(ws)
    restored = managed.generate(*args, "tables", "1.4.2", [name])
    assert restored == selected
    assert managed.resolve(*args, **reference(restored)) == (path, document)
    assert [row["mount"] for row in ws.assets()["files"]] == [FILENAME, "m49-regions.csv"]


@pytest.mark.parametrize("change", ["source", "metadata", "initializer"])
def test_operator_cannot_change_after_its_evidence_is_recorded(ws, change):
    from operonsi.libraries import LibraryError

    with pytest.raises(LibraryError) as refused:
        _install_table_packages(ws, change=change)
    assert refused.value.code == "library_manifest_invalid" and refused.value.field == "operators"
    assert not list(ws.data.parent.glob("*.whl"))
    assert not list_operators(ws.data)


@pytest.mark.parametrize("version", ["1.2.0", "1.3.0"])
def test_historical_table_pins_are_for_inspection_only(version):
    # These releases used the same source and Form ports without a Python runtime.
    catalog = analysis._catalog()
    assert len(catalog) == 4
    for (_, _, name), (meta, source) in catalog.items():
        old = dict(meta, library_version=version)
        runtime = old.pop("python_runtime")["asset"]
        old["assets"] = [item for item in old["assets"] if item["id"] != runtime]
        old["environment"] = [item for item in old["environment"] if item != runtime]
        historical = {("tables", version, name): (old, source)}
        interpreter.check_trusted(historical, history=True)
        with pytest.raises(ValueError, match="python_runtime"):
            interpreter.check_trusted(historical)


@pytest.fixture
def pinned_snapshot(monkeypatch):
    # Isolate identity checks on a synthetic pre-evidence release with a declared runtime.
    catalog = analysis._catalog()
    interpreter.check_trusted(catalog)
    original = list(catalog.items())
    catalog.clear()
    catalog.companions.clear()
    for (_, _, name), (meta, source) in original:
        key = ("tables", "7.1.0", name)
        assert not interpreter.has_approved_identity(key)
        metadata = dict(meta, library_version=key[1])
        catalog[key] = metadata, source
        monkeypatch.setitem(interpreter._APPROVED, key, (analysis._digest(metadata), sha256(source.encode()).hexdigest()))
    interpreter.check_trusted(catalog)
    monkeypatch.setattr(analysis, "_TABLE_VERSION", "7.1.0")
    return catalog


def test_known_identity_cannot_gain_a_package_initializer(ws, pinned_snapshot):
    from operonsi.libraries import LibraryError

    with pytest.raises(LibraryError) as conflict:
        _install_table_packages(ws, change="initializer", version="7.1.0")
    assert conflict.value.code == "library_identity_conflict"
    assert not list_operators(ws.data)


@pytest.mark.parametrize("change", ["source", "metadata"])
def test_conflicting_known_identity_cannot_be_installed_or_selected(
        managed_workspaces, monkeypatch, change, pinned_snapshot):
    from operonsi.libraries import LibraryError

    accounts, owner, ws = managed_workspaces
    # Compare one changed field in a snapshot that lacks validation companions.
    current = analysis._catalog
    monkeypatch.setattr(analysis, "_catalog", lambda: pinned_snapshot)
    listing = analysis.discover()
    assert listing["example"] is None
    assert {v["operator_id"] for v in listing["missing_validation"]} == {k[2] for k in pinned_snapshot}
    graph = analysis._group_graph("item", "value")
    with pytest.raises(LibraryError) as conflict:
        _install_table_packages(ws, change=change, version="7.1.0")
    assert conflict.value.code == "library_identity_conflict"
    assert not list_operators(ws.data)
    # An out-of-band conflicting snapshot still cannot shadow a graph's selected release.
    from operonsi.libraries import installer, read_library_wheel

    package = read_library_wheel(legacy_wheel(ws.data.parent / "tables-7.1.0"))
    folder = ws.data / "libraries/tables/7.1.0"
    folder.mkdir(parents=True)
    installer._write_payload(folder, package)
    identity = {"library_id": "tables", "library_version": "7.1.0", "operator_id": "table.group"}
    report = analysis.discover(data=ws.data)
    assert report["ambiguous_operators"] == [identity] and report["example"] is None
    assert {row["operator_id"] for row in root_maintenance.operator_list(ws.data, "tables")} == {
        "chart.bar", "report.summary", "table.m49_region"}
    with pytest.raises(root_maintenance.MaintenanceError) as lookup:
        root_maintenance.operator_show(ws.data, "table.group", library="tables", library_version="7.1.0")
    assert lookup.value.code == "operator_ambiguous" and lookup.value.details == identity
    with pytest.raises(analysis.AnalysisError) as denied:
        ws.asset_plan({"username": ws.username}, names=["table.group"], version="7.1.0")
    assert denied.value.code == "permission_denied"
    admin = analysis.Workspace(accounts.data_root, owner, root=ws.root)
    with pytest.raises(analysis.AnalysisError) as error:
        admin.asset_plan({"username": admin.username}, names=["table.group"], version="7.1.0")
    assert error.value.code == "operator_ambiguous"
    with pytest.raises(analysis.AnalysisError) as error:
        ws.save(json.dumps(graph))
    assert error.value.code == "operator_ambiguous"
    monkeypatch.setattr(analysis, "_catalog", current)
    monkeypatch.setattr(analysis, "TABLES", ws.data.parent / "absent")
    report = analysis.discover(data=ws.data, **identity)
    assert report["unsupported_operators"] == [identity] and report["example"] is None
    assert report["missing_validation"] == [identity]
    saved = ws.save(json.dumps(graph))
    capsule = _legacy_review(ws, saved, RAW)
    assert ws.preview(capsule)["unsupported_operators"] == [identity]
    with pytest.raises(analysis.AnalysisError) as error:
        ws.run(capsule)
    assert error.value.code == "invalid_plan"
    assert not (ws.base / "cache").exists()


@pytest.mark.parametrize("entry", ["", "prices", "prices/2.0.0", "prices/2.0.0/operonsi_library",
                                   "prices/2.0.0/operonsi_library/prices",
                                   "prices/2.0.0/operonsi_library/prices/operators",
                                   "prices/2.0.0/operonsi_library/prices/operators/count.py",
                                   "prices/2.0.0/operonsi_library/prices/library.json"])
def test_no_redirected_package_or_shared_file_can_supply_an_implementation(ws, entry):
    _install(ws)
    path = ws.data / "libraries" / entry
    outside = path.rename(ws.data.parent / "outside")
    if outside.is_file():
        os.link(outside, path)
    elif os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(path))
    else:
        path.symlink_to(outside, target_is_directory=True)
    assert analysis.discover(data=ws.data, operator_id="prices.count")["operators"] == []
    with pytest.raises(analysis.AnalysisError):
        ws.save(json.dumps(_graph()))
    assert not ws.graphs.exists()
    assert outside.exists()


@pytest.mark.parametrize("changed", [None, "package"])
def test_entry_bytes_and_line_endings_are_retained_without_writing_a_cache(ws, changed):
    source = _install(ws, changed=changed)

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in ws.data.rglob("*")}

    before = snapshot()
    selected, _, conflicts = catalog.select(ws.data, {})
    assert not conflicts and "\r\n" in source
    assert selected["prices", "2.0.0", "prices.count"] == (declaration(), source)
    assert snapshot() == before


def test_source_is_not_reopened_after_its_package_is_verified(ws, monkeypatch):
    example = analysis.discover()["example"]
    approved = _install_table_packages(ws)
    monkeypatch.setattr(analysis, "TABLES", ws.data.parent / "absent")
    saved = ws.save(json.dumps(example["graph"]))
    source = ws.data / "libraries/tables/1.4.2/operonsi_library/tables/operators/group.py"
    validate = catalog.validate_manifest

    def update_after_snapshot(document, payload):
        manifest = validate(document, payload)
        if manifest["library"]["name"] == "tables":
            source.write_bytes(source.read_bytes() + b"# changed on disk\n")
        return manifest

    with monkeypatch.context() as patch:
        patch.setattr(catalog, "validate_manifest", update_after_snapshot)
        built = ws.build(saved["revision"], json.dumps(example["inputs"]))
    path = ws.capsules / built["capsule_id"] / "plan.json"
    _, _, selected = frozen.verify(json.loads(path.read_bytes()), check_operators=interpreter.check_trusted)
    assert selected["tables", "1.4.2", "table.group"] == approved["tables", "1.4.2", "table.group"]
    with pytest.raises(analysis.AnalysisError):
        ws.build(saved["revision"], json.dumps(example["inputs"]))
    assert analysis.discover(data=ws.data, operator_id="table.group")["operators"] == []


def test_cli_freezes_only_referenced_approved_operators_and_replays_without_the_catalog(
        ws, analysts, monkeypatch, record_property):
    reader, _ = analysts
    accounts = Accounts(ws.data, ws.root / "secrets")
    owner, = accounts.list(only="owner")
    call = reader.cli
    approved = _install_table_packages(ws)
    monkeypatch.setattr(analysis, "TABLES", ws.data.parent / "absent")

    discovery = call("discover", library_id="tables", operator_id="table.m49_region", library_version="1.4.2")
    assert discovery["table_library"]["state"] == "absent"
    example = discovery["example"]
    example["inputs"]["csv"] = "region,value\n002,2\n142,4\n002,3\n"
    saved = call("save", graph=json.dumps(example["graph"]))
    edited = call("save", graph=json.dumps({**saved["graph"], "name": "New name"}),
                  base_revision=saved["revision"])
    assert saved["revision"] != edited["revision"]
    built = _build(call, revision=saved["revision"], inputs=json.dumps(example["inputs"]))
    capsule = built["capsule_id"]
    path, = (ws.data / "analysis").glob(f"*/capsules/{capsule}/plan.json")
    before = path.read_bytes()
    assert frozen.verify(json.loads(before), check_operators=interpreter.check_trusted) == (
        saved["graph"], example["inputs"], {k: v for k, v in approved.items() if k[2] != "table.group"})
    runtime, requirement = call("assets", capsule=capsule)["files"]
    assert not runtime["verified"] and not requirement["verified"]
    assert runtime["mount"] == FILENAME and runtime["selector"]["sha256"] == SHA256
    assert requirement["id"] == "m49_regions"
    digest = requirement["selector"]["sha256"]
    sources = {SHA256: runtime_path(), digest: TABLES.parents[1] / "assets/tables/m49-regions.csv"}

    def offline_download(entry, urls, target, limit):
        source = sources[entry["sha256"]]
        assert source.stat().st_size == entry["size"] <= limit
        assert urls and all(url.startswith("https://") for url in urls)
        copyfile(source, target)

    monkeypatch.setattr(library_files, "_download", offline_download)
    plan = managed.generate(ws.root, accounts, owner, "tables", "1.4.2", ["table.m49_region"])
    outcome = managed.deploy(ws.root, accounts, owner, **reference(plan), confirm=True)
    assert {item["sha256"] for item in outcome["installed"]} == set(sources)
    uninstall_library(ws.data, "tables", "1.4.2")
    assert call("discover")["operators"] == []
    monkeypatch.setattr(catalog, "select", lambda *args, **kwargs: pytest.fail("unexpected installed library lookup"))
    assert call("show", revision=edited["revision"]) == edited
    monkeypatch.setattr(analysis, "_catalog", lambda *args: pytest.fail("unexpected standalone lookup"))
    assert call("list")["capsules"] == [{**built, "runs": []}]
    assert all(row["verified"] for row in call("assets", capsule=capsule)["files"])
    first = call("run", capsule=capsule, request_id="first")
    assert {row["group"]: row["sum"] for row in first["steps"][0]["outputs"]["groups"]} == {"Africa": 5, "Asia": 4}
    outputs = call("export", capsule=capsule, run=first["run_id"])["files"]
    assert call("result", capsule=capsule, run=first["run_id"]) == first
    again = call("run", capsule=capsule, request_id="again")
    assert again["run_id"] != first["run_id"]
    assert call("export", capsule=capsule, run=again["run_id"])["files"] == outputs
    assert path.read_bytes() == before
    assert not list((path.parents[2] / "cache").iterdir())
    record_property("approved_replay", json.dumps({
        "capsule": capsule, "revision": saved["revision"], "current": edited["revision"],
        "steps": [step["operator"] for step in first["steps"]], "asset": digest, "runtime": SHA256,
        "outputs": {k: v["sha256"] for k, v in outputs.items()},
        "catalog_removed_before_first_run": True,
        "runs": [first["run_id"], again["run_id"]],
    }))


def test_damaged_standalone_table_is_reported_but_verified_equivalent_package_is_usable(ws, monkeypatch):
    import shutil

    example = analysis.discover()["example"]
    _install_table_packages(ws)
    damaged = ws.data.parent / "damaged"
    shutil.copytree(TABLES, damaged)
    (damaged / "table.group/operator.py").write_bytes(b"# damaged\n")
    monkeypatch.setattr(analysis, "TABLES", damaged)
    report = analysis.discover(library_id="tables", operator_id="table.group", library_version="1.4.2", data=ws.data)
    assert report["table_library"]["invalid"] == ["table.group"]
    assert [op["operator_id"] for op in report["operators"]] == ["table.group"]
    assert report["example"] == example
    saved = ws.save(json.dumps(example["graph"]))
    built = ws.build(saved["revision"], json.dumps(example["inputs"]))
    assert ws.preview(built["capsule_id"])["revision"] == saved["revision"]
    uninstall_library(ws.data, "tables", "1.4.2")
    with pytest.raises(analysis.AnalysisError) as failure:
        ws.save(json.dumps(example["graph"]))
    assert failure.value.code == "library_invalid"


def test_declared_only_versions_have_the_same_limits_over_cli_http_and_mcp(ws, analysts):
    reader, _ = analysts
    _install(ws)
    identity = _graph()["nodes"][0]["operator"]
    found = reader.cli("discover", **identity)
    assert found["operators"] == [declaration()]
    assert found["unsupported_operators"] == [identity] and found["example"] is None
    saved = reader.http("save", graph=json.dumps(_graph()))
    for call in (reader.cli, reader.http, reader.mcp):
        assert call("discover", **identity) == found
        assert call("show", revision=saved["revision"]) == saved
        result = _build(call, revision=saved["revision"], inputs=json.dumps(RAW))
        capsule = result["capsule_id"]
        assert call("preview", capsule=capsule)["unsupported_operators"] == [identity]
        assert call("list")["capsules"] == [{**result, "runs": [], "run_supported": False}]
        call("run", capsule=capsule, error="invalid_plan")
    uninstall_library(ws.data, "prices", "2.0.0")
    assert reader.mcp("show", revision=saved["revision"]) == saved
    assert reader.http("discover", **identity)["operators"] == []


def test_unapproved_freeze_keeps_only_referenced_assets_and_cannot_enter_either_queue(
        tmp_path, monkeypatch, record_property):
    from operonsi.analysis_delegation import Outbox
    from operonsi.analysis_queue import LocalQueue
    from sales_library import RUNTIME, _requirement, _source

    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    queue = LocalQueue(accounts, accounts.create("reader")["account"])
    ws = queue.workspace
    folder = tmp_path / "source"
    _source(folder, "https://example.invalid")
    entry = folder / "operators/count.py"
    entry.write_bytes(b'raise RuntimeError("source was imported")\n' + entry.read_bytes())
    install_library(data, legacy_wheel(folder))
    graph = _graph()
    identity = {"library_id": "sample-sales", "library_version": "1.0.0", "operator_id": "count"}
    graph["nodes"][0].update(operator=identity, params={})
    saved = ws.save(json.dumps(graph))
    capsule = _legacy_review(ws, saved, RAW)
    plan = ws.capsules / capsule / "plan.json"
    before = plan.read_bytes()
    uninstall_library(data, "sample-sales", "1.0.0")
    with pytest.raises(ValueError, match="Incomplete operator evidence"):
        frozen.verify(json.loads(before))
    _, _, operators = frozen.inspect_history(json.loads(before))
    assert list(operators) == [("sample-sales", "1.0.0", "count")]
    assert operators["sample-sales", "1.0.0", "count"][1].encode() == entry.read_bytes()

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected library read or execution")

    monkeypatch.setattr(analysis, "_catalog", forbidden)
    monkeypatch.setattr(interpreter, "execute", forbidden)
    preview = ws.preview(capsule)
    assert preview["unsupported_operators"] == [identity]
    assert "source was imported" not in str(preview)
    required = operators["sample-sales", "1.0.0", "count"][0]["assets"]
    assert required == [_requirement(name) for name in ("prices", "regions", RUNTIME)]
    assert "asset-plan.json" not in json.loads(before)["files"]
    assert b"https://example.invalid" not in before
    with pytest.raises(analysis.AnalysisError) as unapproved:
        ws.assets(capsule)
    assert unapproved.value.code == "invalid_plan"
    with pytest.raises(analysis.AnalysisError) as denied:
        ws.asset_plan({"username": "reader"}, capsule=capsule)
    assert denied.value.code == "permission_denied"
    assert not (data / "assets/blobs").exists()
    outbox = Outbox(ws)
    target = {"root_id": "second", "account": "reader", "binding": "approved"}
    rejected = []
    with monkeypatch.context() as guard:
        guard.setattr(frozen, "_check_source", forbidden)
        for call in (lambda: ws.run(capsule, "first"), lambda: queue.submit(capsule, "second"),
                     lambda: outbox.prepare(capsule, target)):
            with pytest.raises(analysis.AnalysisError) as failure:
                call()
            assert failure.value.code == "invalid_plan"
            rejected.append(failure.value.code)
    assert not outbox.directory.exists()
    assert not (ws.base / "queue").exists() and not (ws.base / "cache").exists()
    assert not (plan.parent / "runs").exists() and plan.read_bytes() == before
    record_property("review_only", json.dumps({
        "revision": saved["revision"], "capsule": capsule, "unsupported": preview["unsupported_operators"],
        "assets": [a["id"] for a in required], "rejected": rejected,
    }))


@pytest.mark.parametrize("dependency", [
    "from . import helper", "from operators.helper import value", "import operators.helper",
])
@pytest.mark.parametrize("present", [False, True])
def test_entry_with_library_imports_requires_complete_source(ws, dependency, present):
    folder, _ = make_package(ws.data.parent)
    if present:
        (folder / "operators/helper.py").write_bytes(b"value = 1\r\n")
    source = folder / "operators/count.py"
    source.write_bytes((dependency + "\n").encode() + source.read_bytes())
    install_library(ws.data, counting_wheel(folder) if present else legacy_wheel(folder))
    saved = ws.save(json.dumps(_graph()))
    if present:
        capsule = _review_only(ws, saved)
        plan = json.loads((ws.capsules / capsule / "plan.json").read_bytes())
        assert sorted(v.encode() for n, v in plan["files"].items() if n.endswith(".py")) == sorted(
            [source.read_bytes(), b"value = 1\r\n"])
        assert frozen.freeze(*frozen.verify(plan)) == plan
    else:
        with pytest.raises(analysis.AnalysisError, match="incomplete or ambiguous library source") as failure:
            ws.build(saved["revision"], json.dumps(RAW))
        assert failure.value.code == "build_failed"
        assert not ws.capsules.exists()
    other = _graph()
    other["nodes"][0]["operator"]["operator_id"] = "prices.length"
    with pytest.raises(analysis.AnalysisError) as stale:
        ws.save(json.dumps(other))
    assert stale.value.code == "revision_conflict"
    sibling = ws.save(json.dumps(other), base_revision=saved["revision"])
    if present:
        assert ws.build(sibling["revision"], json.dumps(RAW))["capsule_id"]
    else:
        capsule = _legacy_review(ws, sibling, RAW)
        assert ws.preview(capsule)["unsupported_operators"] == [other["nodes"][0]["operator"]]


def test_review_only_local_capsule_does_not_break_restricted_peer_history(tmp_path, monkeypatch):
    from operonsi.workspace_actions import perform

    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    reader = analysis.Workspace(accounts.data_root, accounts.create("reader")["account"])
    example = analysis.discover()["example"]
    graph = reader.save(json.dumps(example["graph"]))
    normal = reader.build(graph["revision"], json.dumps(example["inputs"]))
    _install(reader)
    saved = reader.save(json.dumps(_graph()))
    other = reader.build(saved["revision"], json.dumps(RAW))
    assert any(item.get("run_supported") is False for item in reader.list()["capsules"])

    check = frozen._check_source

    def restricted(source):
        assert "# price count" not in source
        return check(source)

    monkeypatch.setattr(frozen, "_check_source", restricted)
    history = perform(accounts, "reader", "list", {})
    assert history["capsules"] == [{**normal, "runs": []}]
    assert history["unavailable_count"] == 1
    assert other["capsule_id"] not in json.dumps(history)
    assert history["jobs"] == []


def test_review_only_capsule_never_reaches_remote_access_check(ws, analysts, monkeypatch):
    from operonsi.root_remote import RemoteAdapter

    reader, _ = analysts
    _install(ws)
    revision = reader.http("save", graph=json.dumps(_graph()))["revision"]
    capsule = _build(reader.cli, revision=revision, inputs=json.dumps(RAW))["capsule_id"]
    assert reader.mcp("preview", capsule=capsule)["unsupported_operators"]
    attempts = []

    def unexpected(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("local approval must precede remote access checks")

    monkeypatch.setattr(RemoteAdapter, "check", unexpected)
    for read in (reader.cli, reader.http, reader.mcp):
        read("run", capsule=capsule, error="invalid_plan")
    args = dict(capsule=capsule, target="lab", expected_root_id="chosen", expected_account="worker")
    reader.cli("review", **args, error="unknown_command")
    reader.mcp("review", **args, error="tool_unknown")
    denied = reader.client.post("/api/execute", headers={"Authorization": "Bearer " + reader.api_key},
                                json={"command": "analysis.review", "args": args})
    assert denied.status_code == 404
    assert not attempts


def test_frozen_operator_source_keeps_the_installed_line_endings_across_releases(ws):
    from sales_library import NAME, VERSION, _source, measured_sales_wheel

    cases = {}
    previous = None
    for version, newline in ((VERSION, b"\n"), ("1.1.0", b"\r\n")):
        folder = ws.data.parent / ("line-endings-" + version)
        _source(folder, "https://example.invalid", version=version)
        identity = {"library_id": NAME, "library_version": version, "operator_id": "count"}
        graph = _graph()
        graph["nodes"][0].update(operator=identity, params={})
        path = folder / "operators/count.py"
        lf = path.read_bytes()
        assert b"\n" in lf and b"\r" not in lf
        source = lf.replace(b"\n", newline)
        path.write_bytes(source)
        install_library(ws.data, measured_sales_wheel(folder))
        saved = ws.save(json.dumps(graph), base_revision=previous)
        previous = saved["revision"]
        capsule = ws.build(saved["revision"], json.dumps(RAW))["capsule_id"]
        cases[capsule] = version, source
        uninstall_library(ws.data, NAME, version)
    assert len(cases) == 2
    for capsule, (version, expected) in cases.items():
        plan = json.loads((ws.capsules / capsule / "plan.json").read_bytes())
        _, inputs, operators = frozen.verify(plan)
        assert inputs == RAW
        assert operators[NAME, version, "count"][1].encode() == expected
