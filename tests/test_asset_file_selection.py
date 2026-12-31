"""File selection and installation under docs/protocol/asset-plan.md."""

from copy import deepcopy
import json
import shutil
from pathlib import Path

import pytest

from operonsi import analysis, mcp_server
from operonsi.accounts import Accounts
from operonsi.assets import AssetError, library_files, local_files, managed, plan, saved
from operonsi.assets.inspection import reference
from operonsi.assets.install import install_plan
from operonsi.libraries import LibraryError, deploy_assets
from runtime_assets import runtime_path, select_links
from test_analysis_queue import build
from scripts.build_operator_runtime import SHA256, SIZE

NAME = "table.m49_region"
SOURCE = Path(__file__).parents[1] / "assets/tables/m49-regions.csv"


@pytest.fixture
def selection(tmp_path):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets", execution_root=tmp_path)
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")["account"]
    user = accounts.create("alice")["account"]
    access = saved.PlanAccess(accounts, user, saved.local_identity(tmp_path, data), root=tmp_path)
    workspace = analysis.Workspace(data, user, root=tmp_path)
    issued = managed.generate(tmp_path, accounts, owner, "tables", analysis._TABLE_VERSION, [NAME])
    _, doc = managed.resolve(tmp_path, accounts, owner, **reference(issued))
    return data, owner, workspace, access, doc


@pytest.fixture
def downloads(monkeypatch):
    runtime = runtime_path()
    requests = []

    def copy(entry, urls, target, limit):
        assert urls == [item["url"] for item in entry["sources"]]
        assert all(item["kind"] == "https" for item in entry["sources"])
        source = runtime if entry["sha256"] == SHA256 else SOURCE
        assert source.stat().st_size == entry["size"] <= limit
        shutil.copyfile(source, target)
        requests.append(entry["sha256"])

    monkeypatch.setattr(library_files, "_download", copy)
    return requests


def test_only_installed_library_may_issue_even_if_capsule_is_intact(selection, monkeypatch):
    data, owner, workspace, access, doc = selection
    capsule = build(workspace, name=NAME)
    admin = analysis.Workspace(data, owner, root=data.parent)
    args = (data.parent, access.accounts, owner)
    issued = managed.inventory(*args)["plans"]
    assert len(issued) == 1 and reference(issued[0]) == reference(doc)

    def rejected():
        for ws in (workspace, admin):
            for method in (ws.asset_plan, ws.capsule_asset_plan):
                with pytest.raises(analysis.AnalysisError) as denied:
                    method(access.creator(), capsule=capsule)
                assert denied.value.code == "permission_denied"
        assert managed.inventory(*args)["plans"] == issued

    rejected()
    with pytest.raises(analysis.AnalysisError) as denied:
        workspace.asset_plan(access.creator(), version=analysis._TABLE_VERSION, names=[NAME])
    assert denied.value.code == "permission_denied"
    monkeypatch.setattr(analysis, "TABLES", data / "absent")
    with pytest.raises(AssetError) as absent:
        managed.generate(*args, "tables", analysis._TABLE_VERSION, [NAME])
    assert absent.value.code == "operator_not_found"
    with pytest.raises(AssetError) as removed:
        managed.deploy(*args, **reference(doc), confirm=True)
    assert removed.value.code == "operator_not_found"
    rejected()
    path = workspace.capsules / capsule / "plan.json"
    path.chmod(0o600)
    path.write_bytes(path.read_bytes()[:100])
    rejected()


def test_import_link_and_edit_denied_even_to_admin_and_same_selection_reuses_issuance(selection):
    data, owner, _, access, doc = selection
    args = (data.parent, access.accounts, owner)
    path, current = managed.resolve(*args, **reference(doc))
    assert current == doc
    before = path.read_bytes()
    admin = saved.PlanAccess(access.accounts, owner, access.root_id, root=data.parent)
    for actor in (access, admin):
        for method in (saved.import_plan, saved.save_plan, saved.edit_plan, saved.validate_upload):
            for payload in (doc, select_links(doc)):
                with pytest.raises(AssetError) as denial:
                    method(data, payload, actor)
                assert denial.value.code == "permission_denied"
    issued = managed.generate(*args, "tables", analysis._TABLE_VERSION, [NAME])
    assert issued == managed.inventory(*args)["plans"][0] and reference(issued) == reference(doc)
    assert list(path.parent.iterdir()) == [path] and path.read_bytes() == before
    changes = [
        lambda p: p["entries"][0].update(size="NaN"),
        lambda p: p["entries"][0].update(size=True),
        lambda p: p["entries"][0].update(sha256="b" * 64),
        lambda p: p["entries"][0].update(placement="assets/other"),
        lambda p: p["entries"][0]["sources"][0].update(mode="copy"),
        lambda p: p["entries"][0]["sources"][0].update(path="../data"),
        lambda p: p["entries"][0]["sources"][0].update(path=12),
        lambda p: p["entries"][0]["sources"].append({"kind": "local", "path": "other.csv"}),
        lambda p: p["operators"].update({"tables@1.4.2:" + NAME: []}),
        lambda p: p["entries"].clear(),
        lambda p: p["entries"].append(p["entries"][0]),
        lambda p: p["source"]["implementations"]["tables@1.4.2:" + NAME].update(library_version="2.0.0"),
        lambda p: p["source"]["files"][0]["selector"].update(sha256="b" * 64),
        lambda p: p["source"].pop("files"),
        lambda p: p.update(source=None),
        lambda p: p.update(raw_inputs=["do not retain"]),
    ]
    for modify in changes:
        candidate = deepcopy(current)
        modify(candidate)
        with pytest.raises(AssetError):
            saved.save_plan(data, candidate, admin)
        assert path.read_bytes() == before
        path.write_bytes(json.dumps(candidate).encode())
        with pytest.raises(AssetError) as denied:
            managed.resolve(*args, **reference(doc))
        assert denied.value.code == "asset_plan_invalid"
        path.write_bytes(before)
    for extras in ({"name": "other"}, {"inputs": []}, {"implementations": {NAME: "../2"}},
                   {"files": None}, {"type": "capsule"}):
        with pytest.raises(AssetError):
            plan.finalize_plan({**doc, "source": {**doc["source"], **extras}})


def test_deploy_requires_verified_administrator_source_and_budget(selection, downloads):
    data, owner, _, access, doc = selection
    args = (data.parent, access.accounts, owner)
    path, _ = managed.resolve(*args, **reference(doc))
    size = SOURCE.stat().st_size
    total = size + SIZE
    store = data / "assets"
    assert set(plan.prepare_store_plan(doc, store)["needs_assets"]) == {"cpython_3_12_16_x86_64", "m49_regions"}
    with pytest.raises(AssetError, match="authenticated root"):
        install_plan(doc, store)
    for account in (None, {**owner, "status": "disabled"}, {**owner, "locked": True},
                    {**owner, "role": "user"}, {**owner, "created_at": "stale"}):
        with pytest.raises(AssetError) as denied:
            managed.deploy(*args[:2], account, **reference(doc), confirm=True)
        assert denied.value.code == "permission_denied"
    for extra in ({"max_bytes": SIZE - 1}, {"budget_bytes": total - 1}, {"budget_bytes": True}):
        with pytest.raises(AssetError) as over:
            managed.deploy(*args, **reference(doc), confirm=True, **extra)
        assert over.value.code == ("invalid_argument" if extra.get("budget_bytes") is True else "asset_over_budget")
    for extra in ({"store": str(store)}, {"force": True}, {"mode": "copy"}, {"fetched_dir": data}):
        with pytest.raises(LibraryError):
            deploy_assets(data, plan=str(path), account=owner, expected_plan=reference(doc),
                          accounts=access.accounts, install_root=data.parent, **extra)
    dry = managed.deploy(*args, **reference(doc))
    assert dry["dry_run"] and not dry["installed"] and not downloads
    assert {row["id"]: row["size"] for row in dry["entries"]} == {"cpython_3_12_16_x86_64": SIZE, "m49_regions": size}
    assert not (store / "store.json").exists() and not (store / "blobs").exists()
    result = managed.deploy(*args, **reference(doc), confirm=True, max_bytes=SIZE, budget_bytes=total)
    assert sum(row["size"] for row in result["installed"]) == total
    assert result["network_downloads"] == len(downloads) == 2
    assert plan.prepare_store_plan(doc, store)["status"] == "plan_ready"
    again = managed.deploy(*args, **reference(doc), confirm=True, budget_bytes=0)
    assert not again["installed"] and sum(row["size"] for row in again["skipped"]) == total
    target = store / "blobs" / doc["entries"][1]["sha256"]
    target.write_bytes(b"!" * size)
    assert plan.prepare_store_plan(doc, store)["status"] != "plan_ready"
    with pytest.raises(AssetError) as damaged:
        managed.deploy(*args, **reference(doc), confirm=True)
    assert damaged.value.code == "asset_store_corrupt"
    only = managed.generate(*args, "tables", analysis._TABLE_VERSION, ["table.group"])
    _, selected = managed.resolve(*args, **reference(only))
    assert selected["entries"] == [doc["entries"][0]]
    assert selected["operators"] == {"tables@1.4.2:table.group": ["cpython_3_12_16_x86_64@any@" + SHA256]}
    reused = managed.deploy(*args, **reference(only), confirm=True, budget_bytes=0)
    assert not reused["installed"] and sum(row["size"] for row in reused["skipped"]) == SIZE
    assert not reused["network_downloads"] and len(downloads) == 2


def test_mcp_deployment_requires_scope_current_admin_and_explicit_digest_confirmation(selection, downloads):
    data, _, _, access, doc = selection
    accounts = access.accounts
    root = data.parent
    command = "asset.deploy"
    key = accounts.issue_mcp_key("owner", scope=command)["key"]
    restricted = accounts.issue_mcp_key("owner", scope="asset.inventory")["key"]
    other = accounts.issue_mcp_key("alice", scope=command)["key"]
    ref = reference(doc)
    for old in ("library-installer.deploy-assets", "elevated.issue", "asset.resolve"):
        assert mcp_server.dispatch_tool(root, key, old, {})["error"]["code"] == "tool_unknown"
    confirmed = {**ref, "confirm": True}
    assert mcp_server.dispatch_tool(root, restricted, command, confirmed)["error"]["code"] == "scope_denied"
    assert mcp_server.dispatch_tool(root, other, command, confirmed)["error"]["code"] == "permission_denied"
    dry = mcp_server.dispatch_tool(root, key, command, ref)
    assert dry["dry_run"] and not dry["installed"]
    for extra in ({"ticket": "not-approved"}, {"confirm": 1}, {"plan": str(root)}, {"urls": ["unapproved"]},
                  {"content_sha256": "0" * 64}):
        denied = mcp_server.dispatch_tool(root, key, command, {**confirmed, **extra})
        assert mcp_server.payload_is_error(denied, command_id=command)
        assert key not in str(denied)
    assert not downloads and not (data / "assets/blobs").exists()
    result = mcp_server.dispatch_tool(root, key, command, confirmed)
    assert {item["sha256"] for item in result["installed"]} == {item["sha256"] for item in doc["entries"]}
    replay = mcp_server.dispatch_tool(root, key, command, confirmed)
    assert not replay["installed"] and len(replay["skipped"]) == len(downloads) == 2
    assert not replay["network_downloads"] and key not in str(replay)


@pytest.mark.parametrize("linked", [True, False])
def test_equal_unregistered_bytes_never_authorize_a_private_source(selection, downloads, linked):
    data, owner, _, access, doc = selection
    args = (data.parent, access.accounts, owner)
    runtime, entry = doc["entries"]
    assert runtime["sha256"] == SHA256 and entry["id"] == "m49_regions"
    source = data / "private" / SOURCE.name
    source.parent.mkdir()
    source.write_bytes(SOURCE.read_bytes())
    target = data / "assets/blobs" / entry["sha256"]
    target.parent.mkdir(parents=True)
    if linked:
        target.hardlink_to(source)
    else:
        target.write_bytes(source.read_bytes())
    dry = managed.deploy(*args, **reference(doc))
    assert dry["network_downloads"] == 2 and not dry["skipped"] and not downloads
    with pytest.raises(AssetError) as rejected:
        managed.deploy(*args, **reference(doc), confirm=True)
    assert rejected.value.code == "asset_link_mismatch"
    assert str(source) not in str(rejected.value)
    assert not (data / "assets/store.json").exists() and not (target.parent / SHA256).exists()
    assert target.samefile(source) == linked and target.read_bytes() == source.read_bytes()


def test_concurrent_approved_installers_count_a_new_blob_once(selection, downloads, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from operonsi.assets import blob_store

    data, owner, _, access, doc = selection
    args = (data.parent, access.accounts, owner)
    gate = Barrier(4)
    link = blob_store.link_assets

    def together(*args, **kwargs):
        gate.wait(timeout=30)
        return link(*args, **kwargs)

    monkeypatch.setattr(blob_store, "link_assets", together)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: managed.deploy(*args, **reference(doc), confirm=True), range(4)))
    total = SOURCE.stat().st_size + SIZE
    assert len(downloads) == 8
    assert sum(row["size"] for r in results for row in r["installed"]) == total
    assert sum(row["size"] for r in results for row in r["skipped"]) == 3 * total
    assert sorted(len(r["installed"]) for r in results) == [0, 0, 0, 2]
    assert all({row["sha256"] for row in r["installed"] + r["skipped"]} ==
               {entry["sha256"] for entry in doc["entries"]} for r in results)
    assert len(blob_store.list_assets(data)) == 2
    checks = local_files.verify_selection(data / "assets", doc, measure=True)
    assert all(row["state"] == plan.STATUS_READY and row["observed"]["pinned"] for row in checks)
    assert not list(data.glob(".acquire-*"))
