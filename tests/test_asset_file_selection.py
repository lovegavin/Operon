"""File selection and installation under docs/protocol/asset-plan.md."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from operon import analysis, mcp_server
from operon.accounts import Accounts
from operon.assets import AssetError, plan, saved
from operon.assets.install import install_plan
from operon.libraries import LibraryError, deploy_assets

NAME = "table.m49_region"
SOURCE = Path(__file__).parents[1] / "assets/tables/m49-regions.csv"


@pytest.fixture
def selection(tmp_path):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    owner = accounts.create("owner", "owner")["account"]
    user = accounts.create("alice", "agent")["account"]
    access = saved.PlanAccess(accounts, user, saved.local_identity(tmp_path, data))
    workspace = analysis.Workspace(data, user)
    doc = workspace.asset_plan(access.creator(), version="1.2.0", names=[NAME])
    return data, owner, workspace, access, doc


def test_extracted_capsule_survives_library_removal_and_rejects_damage(selection, monkeypatch):
    data, _, workspace, access, _ = selection
    graph = analysis.discover(library_id="tables", library_version="1.2.0", operator_id=NAME)["example"]["graph"]
    revision = workspace.save(json.dumps(graph))["revision"]
    capsule = workspace.build(revision, json.dumps({"csv": "a,b\nA,1\n"}))["capsule_id"]
    monkeypatch.setattr(analysis, "TABLES", data / "absent")
    with pytest.raises(analysis.AnalysisError, match="unavailable"):
        workspace.asset_plan(access.creator(), version="1.2.0", names=[NAME])
    document = workspace.asset_plan(access.creator(), capsule=capsule)
    assert document["capsule_id"] == capsule and len(document["operators"]) == 3
    assert "a,b" not in str(document) and "def run" not in str(document)
    with pytest.raises(analysis.AnalysisError) as denied:
        analysis.Workspace(data, {"username": "alice", "created_at": "other"}).asset_plan(
            access.creator(), capsule=capsule)
    assert denied.value.code == "not_found"
    path = workspace.capsules / capsule / "plan.json"
    path.chmod(0o600)
    path.write_bytes(path.read_bytes().replace(b"a,b", b"b,a"))
    with pytest.raises(analysis.AnalysisError) as invalid:
        workspace.asset_plan(access.creator(), capsule=capsule)
    assert invalid.value.code == "invalid_plan"
    assert not plan.list_plans(data)


def test_path_edit_only_and_same_selection_reloads_saved_source(selection):
    data, _, workspace, access, doc = selection
    imported = saved.import_plan(data, doc, access)
    changed = deepcopy(imported)
    changed["entries"][0]["sources"][0]["path"] = "新目录/地区.csv"
    current = saved.save_plan(data, changed, access)
    path = plan.publish_plan(data, workspace.asset_plan(access.creator(), version="1.2.0", names=[NAME]),
                             origin={"kind": "library", "name": "tables"}, publisher="alice")
    assert plan.load_plan(path) == current
    assert plan._plan_files(data) == [path]
    assert current["plan_id"] == doc["plan_id"] and current["content_sha256"] != doc["plan_id"]
    before = path.read_bytes()
    changes = [
        lambda p: p["entries"][0].update(size="NaN"),
        lambda p: p["entries"][0].update(size=True),
        lambda p: p["entries"][0].update(sha256="b" * 64),
        lambda p: p["entries"][0].update(placement="assets/other"),
        lambda p: p["entries"][0]["sources"][0].update(mode="copy"),
        lambda p: p["entries"][0]["sources"][0].update(path="../data"),
        lambda p: p["entries"][0]["sources"][0].update(path=12),
        lambda p: p["entries"][0]["sources"].append({"kind": "local", "path": "other.csv"}),
        lambda p: p["operators"].update({"tables@1.2.0:" + NAME: []}),
        lambda p: p["entries"].clear(),
        lambda p: p["entries"].append(p["entries"][0]),
        lambda p: p["source"]["implementations"]["tables@1.2.0:" + NAME].update(library_version="2.0.0"),
        lambda p: p["source"]["files"][0]["selector"].update(sha256="b" * 64),
        lambda p: p["source"].pop("files"),
        lambda p: p.update(source=None),
        lambda p: p.update(raw_inputs=["do not retain"]),
    ]
    for modify in changes:
        candidate = deepcopy(current)
        modify(candidate)
        with pytest.raises(AssetError):
            saved.save_plan(data, candidate, access)
        assert path.read_bytes() == before
    for extras in ({"name": "other"}, {"inputs": []}, {"implementations": {NAME: "../2"}},
                   {"files": None}, {"type": "capsule"}):
        with pytest.raises(AssetError):
            plan.finalize_plan({**doc, "source": {**doc["source"], **extras}})


def test_deploy_requires_verified_administrator_source_and_budget(selection):
    data, owner, workspace, access, doc = selection
    path = plan.publish_plan(data, doc)
    source = data / "workspaces/owner" / SOURCE.name
    source.parent.mkdir(parents=True)
    source.write_bytes(SOURCE.read_bytes())
    size = source.stat().st_size
    store = data / "assets"
    assert plan.prepare_store_plan(doc, store)["needs_assets"] == ["m49_regions"]
    with pytest.raises(AssetError, match="authenticated root"):
        install_plan(doc, store)
    for extra in ({"account": None}, {"account": {**owner, "status": "disabled"}},
                  {"account": {**owner, "locked": True}}, {"account": {**owner, "role": "agent"}},
                  {"max_bytes": size - 1}, {"budget_bytes": size - 1}, {"budget_bytes": True},
                  {"store": str(store)}, {"force": True}, {"mode": "copy"}):
        with pytest.raises(LibraryError):
            deploy_assets(data, plan=str(path), **{"account": owner, **extra})
    source.write_bytes(b"." * size)
    with pytest.raises(LibraryError) as corrupt:
        deploy_assets(data, plan=str(path), account=owner)
    assert corrupt.value.code == "asset_mismatch"
    source.write_bytes(SOURCE.read_bytes())
    dry = deploy_assets(data, plan=str(path), account=owner, dry_run=True)
    assert not dry["installed"] and dry["entries"][0]["size"] == size
    assert not (store / "store.json").exists() and not (store / "blobs").exists()
    result = deploy_assets(data, plan=str(path), account=owner, max_bytes=size, budget_bytes=size)
    assert result["bytes_installed"] == size and result["network_downloads"] == 0
    assert plan.prepare_store_plan(doc, store)["status"] == "plan_ready"
    from types import SimpleNamespace
    args = SimpleNamespace(plan_id=doc["plan_id"], store=data)
    assert plan._prepare_assets(args)["status"] == "plan_ready"
    again = deploy_assets(data, plan=str(path), account=owner, budget_bytes=0)
    assert not again["installed"] and again["bytes_skipped"] == size
    source.write_bytes(b"!" * size)
    assert plan.prepare_store_plan(doc, store)["status"] != "plan_ready"
    with pytest.raises(LibraryError) as damaged:
        deploy_assets(data, plan=str(path), account=owner)
    assert damaged.value.code == "asset_store_corrupt"
    empty = workspace.asset_plan(access.creator(), version="1.2.0", names=["table.group"])
    assert empty["entries"] == [] and empty["operators"] == {"tables@1.2.0:table.group": []}
    with pytest.raises(LibraryError) as nothing:
        deploy_assets(data, plan=str(plan.publish_plan(data, empty)), account=owner)
    assert nothing.value.code == "asset_plan_empty"


def test_mcp_deployment_cannot_issue_its_own_approval_or_reuse_one(selection):
    data, _, _, _, doc = selection
    root = data.parent
    accounts = Accounts(data, root / "secrets")
    key = accounts.issue_mcp_key("owner")["key"]
    command = "library-installer.deploy-assets"
    args = {"plan": str(plan.publish_plan(data, doc))}
    source = data / "workspaces/owner" / SOURCE.name
    source.parent.mkdir(parents=True)
    source.write_bytes(SOURCE.read_bytes())
    assert mcp_server.dispatch_tool(root, key, command, args)["error"]["code"] == "ticket_required"
    issue = mcp_server.dispatch_tool(root, key, "elevated.issue", {"purpose": command})
    assert issue["error"]["code"] == "permission_denied"
    other = accounts.issue_mcp_key("alice")["key"]
    assert mcp_server.dispatch_tool(root, other, command, args)["error"]["code"] == "permission_denied"
    assert not (data / "assets/blobs").exists()
    ticket = accounts.issue_elevated("owner", purpose=command)["token"]
    approved = {**args, "ticket": ticket}
    result = mcp_server.dispatch_tool(root, key, command, approved)
    assert ticket not in str(result)
    assert result["installed"][0]["sha256"] == doc["entries"][0]["sha256"]
    replay = mcp_server.dispatch_tool(root, key, command, approved)
    assert ticket not in str(replay) and mcp_server.payload_is_error(replay, command_id=command)


@pytest.mark.parametrize("dry", [True, False])
def test_equal_bytes_in_unregistered_file_are_not_a_verified_hardlink(selection, dry):
    data, owner, _, _, doc = selection
    entry, = doc["entries"]
    path = plan.publish_plan(data, doc)
    source = data / "workspaces/owner" / SOURCE.name
    target = data / "assets/blobs" / entry["sha256"]
    for file in (source, target):
        file.parent.mkdir(parents=True)
        file.write_bytes(SOURCE.read_bytes())
    assert not target.samefile(source)
    with pytest.raises(LibraryError) as rejected:
        deploy_assets(data, plan=str(path), account=owner, dry_run=dry)
    assert rejected.value.code == "asset_link_mismatch"
    assert str(source) not in str(rejected.value)
    assert not (data / "assets/store.json").exists()
    assert not target.samefile(source) and target.read_bytes() == source.read_bytes()
    target.unlink()
    target.hardlink_to(source)
    result = deploy_assets(data, plan=str(path), account=owner)
    assert target.samefile(source) and result["installed"][0]["sha256"] == entry["sha256"]
    assert plan.prepare_store_plan(doc, data / "assets")["status"] == "plan_ready"


def test_concurrent_approved_installers_count_a_new_blob_once(selection, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from operon.assets import blob_store

    data, owner, _, _, doc = selection
    path = plan.publish_plan(data, doc)
    source = data / "workspaces/owner" / SOURCE.name
    source.parent.mkdir(parents=True)
    source.write_bytes(SOURCE.read_bytes())
    gate = Barrier(4)
    link = blob_store.link_assets

    def together(*args, **kwargs):
        gate.wait(timeout=15)
        return link(*args, **kwargs)

    monkeypatch.setattr(blob_store, "link_assets", together)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: deploy_assets(data, plan=str(path), account=owner), range(4)))
    assert sum(r["bytes_installed"] for r in results) == source.stat().st_size
    assert sum(r["bytes_skipped"] for r in results) == 3 * source.stat().st_size
    assert sorted(len(r["installed"]) for r in results) == [0, 0, 0, 1]
    assert all(len(r["installed"]) + len(r["skipped"]) == 1 for r in results)
    assert source.samefile(data / "assets/blobs" / doc["entries"][0]["sha256"])
    assert len(blob_store.list_assets(data)) == 1
