"""Project exact frozen implementations per docs/protocol/{graph,asset-plan}.md."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from operonsi import analysis, root_modules
from operonsi.accounts import Accounts
from operonsi.assets import AssetError, blob_store, inspection, local_files, plan, saved
from operonsi.capsules import frozen, interpreter
from operonsi.libraries import LibraryError, deploy_assets, install_library, uninstall_library
from sales_library import FILES, NAME, RUNTIME, RUNTIME_REF, _environment, _requirement, _source, asset_bytes, measured_sales_wheel
from scripts.build_operator_runtime import SIZE


OLD, NEW = NAME + "@2.0.0:count", NAME + "@3.0.0:count"
EMPTY = NAME + "@2.0.0:empty"


def _operator(version, operator="count"):
    return {"library_id": NAME, "library_version": version, "operator_id": operator}


def _frozen_versions(root, actor, *, assets=True):
    ws = analysis.Workspace(root / "data", actor)
    for release, second in [("2.0.0", "regions"), ("3.0.0", "totals")]:
        source = root / release
        manifest = _source(source, "https://example.invalid", version=release, separate=False)
        names = ["prices", second] if assets else []
        manifest["operators"][0].update(_environment(names))
        (source / "library.json").write_bytes(json.dumps(manifest).encode())
        install_library(ws.data, measured_sales_wheel(source))

    def node(key, operator, version):
        return {"id": key, "operator": _operator(version, operator),
                "params": {}, "inputs": {"csv": "input.csv"}}

    nodes = [node("new", "count", "3.0.0"), node("old", "count", "2.0.0"),
             node("repeat", "count", "3.0.0"), node("empty", "empty", "2.0.0")]
    graph = {"graph_id": "sales", "inputs": {"csv": {"file": "private.csv", "type": "text"}},
             "nodes": nodes, "outputs": {}}
    revision = ws.save(json.dumps(graph))["revision"]
    capsule = ws.build(revision, json.dumps({"csv": "private rows"}))["capsule_id"]
    for release in ("2.0.0", "3.0.0"):
        uninstall_library(ws.data, NAME, release)
    return ws, capsule


def _resolve(root, capsule, username="alice", persist=True):
    ctx = {"root": root, "data": root / "data", "account": username, "role": "agent"}
    return root_modules.handle({"module": "asset", "kind": "resolve", "capsule": capsule, "save": persist}, ctx)


def _ref(name):
    return name + "@any@" + _requirement(name)["selector"]["sha256"]


def test_extract_supply_and_recheck_two_versions_from_own_capsule(tmp_path, monkeypatch, record_property):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    alice = accounts.create("alice", "agent")["account"]
    accounts.create("bob", "agent")
    admin = accounts.create("supplier", "admin")["account"]
    access = saved.PlanAccess(accounts, alice, saved.local_identity(tmp_path, data))
    ws, capsule = _frozen_versions(tmp_path, alice)
    path = ws.capsules / capsule / "plan.json"
    before = path.read_bytes()
    _, _, operators = frozen.verify(json.loads(before))
    assert set(operators) == {(NAME, "2.0.0", "count"), (NAME, "3.0.0", "count"), (NAME, "2.0.0", "empty")}

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected catalog or interpreter access during requirement extraction")

    with monkeypatch.context() as guard:
        guard.setattr(analysis, "_catalog", forbidden)
        guard.setattr(interpreter, "check_trusted", forbidden)
        assert _resolve(tmp_path, capsule, "bob")["status"] == "failed"
        assert not plan._plan_files(data)
        preview = _resolve(tmp_path, capsule, persist=False)
        assert "plan" in preview and not plan._plan_files(data), preview
        result = _resolve(tmp_path, capsule)
    document, file = result["plan"], Path(result["plan_path"])
    assert document["capsule_id"] == capsule and document["created_by"] == access.creator()
    assert document["origin"]["kind"] == "capsule" and document["origin"]["publisher"] == "alice"
    assert document["source"] == preview["plan"]["source"] == {
        "type": "capsule", "implementations": {
            OLD: _operator("2.0.0"), NEW: _operator("3.0.0"), EMPTY: _operator("2.0.0", "empty")},
        "files": [_requirement(name) for name in sorted([*FILES, RUNTIME])]}
    assert document["operators"] == {OLD: [_ref("prices"), _ref("regions"), RUNTIME_REF],
                                     NEW: [_ref("prices"), _ref("totals"), RUNTIME_REF], EMPTY: [RUNTIME_REF]}
    assert not any(text in str(document) for text in ("private rows", "def run", "https://"))
    assert document["entries"] == preview["entries"] and len(document["entries"]) == len(FILES) + 1
    assert plan.load_plan(file) == _resolve(tmp_path, capsule)["plan"] == document
    reference = inspection.reference(document)
    assert inspection.verify(data, **reference, authorize=lambda: access)["verified_count"] == 0
    altered = deepcopy(document)
    altered["operators"][OLD], altered["operators"][NEW] = altered["operators"][NEW], altered["operators"][OLD]
    with pytest.raises(AssetError):
        saved.save_plan(data, altered, access)
    assert plan.load_plan(file) == document
    altered = deepcopy(document)
    altered["entries"][0]["sources"][0]["path"] = "商品/价格.csv"
    edited = saved.save_plan(data, altered, access)
    assert _resolve(tmp_path, capsule)["plan"] == edited
    assert edited["operators"] == document["operators"] and edited["source"] == document["source"]
    with pytest.raises(LibraryError) as changed:
        deploy_assets(data, plan=str(file), account=admin, expected_plan=reference)
    assert changed.value.code == "asset_plan_changed"
    reference = inspection.reference(edited)

    def supply(**options):
        return deploy_assets(data, plan=str(file), account=admin, expected_plan=reference, **options)

    directory = data / "workspaces/supplier"
    for entry in edited["entries"]:
        local = directory / entry["sources"][0]["path"]
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(asset_bytes(entry["id"]))
    limit = SIZE
    total = SIZE + sum(map(len, FILES.values()))
    assert document["bytes_total"] == total
    for limits in ({"max_bytes": limit - 1}, {"budget_bytes": total - 1}):
        with pytest.raises(LibraryError):
            supply(**limits)
        assert not blob_store.list_assets(data)
    supplied = supply(max_bytes=limit, budget_bytes=total)
    assert supplied["bytes_installed"] == total and supplied["network_downloads"] == 0
    assert {row["id"] for row in supplied["installed"]} == {*FILES, RUNTIME}
    for entry in edited["entries"]:
        assert (data / "assets/blobs" / entry["sha256"]).samefile(directory / entry["sources"][0]["path"])
    reused = supply(budget_bytes=0)
    assert not reused["installed"] and reused["bytes_skipped"] == total
    verified = inspection.verify(data, **reference, authorize=lambda: access)
    assert verified["verified_count"] == verified["entry_count"] == len(FILES) + 1
    assert {v["id"]: (v["sha256"], v["bytes"]) for v in verified["entries"]} == {
        key: (_requirement(key)["selector"]["sha256"], len(asset_bytes(key))) for key in [*FILES, RUNTIME]}
    with pytest.raises(analysis.AnalysisError) as rejected:
        ws.run(capsule)
    assert rejected.value.code == "invalid_plan"
    assert path.read_bytes() == before and not (path.parent / "runs").exists()
    record_property("frozen_versions", json.dumps({
        "capsule": capsule, "implementations": document["source"]["implementations"],
        "references": document["operators"], "bytes_installed": supplied["bytes_installed"],
        "bytes_reused": reused["bytes_skipped"], "verified": verified, "run_rejected": rejected.value.code}))


def test_frozen_versions_without_extra_assets_each_reference_the_same_runtime(tmp_path):
    actor = {"username": "reader", "created_at": "fixture"}
    ws, capsule = _frozen_versions(tmp_path, actor, assets=False)
    document = ws.asset_plan({"username": "reader"}, capsule=capsule)
    assert document["operators"] == {key: [RUNTIME_REF] for key in (OLD, NEW, EMPTY)}
    assert document["source"]["files"] == [_requirement(RUNTIME)]
    assert [item["id"] for item in document["entries"]] == [RUNTIME] and document["bytes_total"] == SIZE
    _, _, operators = frozen.verify(json.loads((ws.capsules / capsule / "plan.json").read_bytes()))
    reordered = dict(reversed(list(operators.items())))
    assert local_files.selection(reordered, document["created_by"], capsule=capsule)["plan_id"] == document["plan_id"]
    with pytest.raises(AssetError):
        local_files.selection(reordered, document["created_by"])


@pytest.mark.parametrize("versions", [
    {OLD: "1.2.0"},
    {OLD: {"name": "count", "version": "2.0.0"}},
    {OLD: {"operator_id": "count", "library_id": NAME}},
    {OLD: _operator("2.0.0"), "count": _operator("3.0.0")},
    {OLD: _operator("2.0.0"), NEW: _operator("2.0.0")},
    {OLD: _operator("3.0.0"), NEW: _operator("2.0.0")},
    {OLD: _operator("2.0.0"), NEW + "@3.0.0": _operator("3.0.0")},
    {OLD: _operator("bad/version")},
    {OLD: _operator("2.0.0", "empty")},
    {OLD: {**_operator("2.0.0"), "library_id": "other"}},
    {OLD: {**_operator("2.0.0"), "version": "2.0.0"}},
])
def test_checked_selection_rejects_inconsistent_or_ambiguous_implementation_keys(versions):
    with pytest.raises(AssetError) as invalid:
        plan.finalize_plan({"schema": "asset-plan", "capsule_id": "cap_" + "c" * 64, "entries": [],
                            "source": {"type": "capsule", "implementations": versions, "files": []},
                            "operators": dict.fromkeys(versions, [])})
    assert invalid.value.code == "asset_plan_invalid"


def test_only_frozen_graphs_disambiguate_operator_keys():
    versions = {OLD: _operator("2.0.0"), NEW: _operator("3.0.0")}
    with pytest.raises(AssetError) as invalid:
        plan.finalize_plan({"schema": "asset-plan", "entries": [], "operators": dict.fromkeys(versions, []),
                            "source": {"type": "library", "library_id": NAME, "library_version": "2.0.0", "packaged": True,
                                       "implementations": versions, "files": []}})
    assert invalid.value.code == "asset_plan_invalid"


def test_non_text_implementation_keys_are_rejected_before_sorting_or_splitting():
    versions = {42: _operator("2.0.0")}
    document = {"schema": "asset-plan", "capsule_id": "cap_" + "c" * 64, "entries": [],
                "source": {"type": "capsule", "implementations": versions, "files": []},
                "operators": dict.fromkeys(versions, [])}
    with pytest.raises(AssetError) as invalid:
        local_files.validate_selection(document)
    assert invalid.value.code == "asset_plan_invalid"
    with pytest.raises(AssetError) as invalid:
        plan.finalize_plan(document)
    assert invalid.value.code == "asset_schema_invalid"
