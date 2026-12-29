"""Administrator copies for a failed remote preparation (docs/protocol/asset-plan.md)."""

from copy import deepcopy
import json
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest

from operon import analysis, mcp_server, root_modules, root_state, tree_registry
from operon.accounts import Accounts
from operon.assets import AssetError, inspection, saved
from operon.libraries import LibraryError, deploy_assets
from operon.root_remote import RemoteAdapter
from src.web.v0 import create_app
from runtime_assets import select_links, stage_runtime
from test_analysis_surfaces import Analyst
from test_compute_asset_requests import _build, _job, pending
from test_compute_receive import receiver


def _headers(user):
    return {"Authorization": "Bearer " + user.token}


def _post(user, path, **body):
    return user.client.post("/api/" + path, headers=_headers(user), json=body)


def _listed(user):
    return user.client.get("/api/asset-plans", headers=_headers(user)).json()["plans"]


def _save(row):
    return {"asset_request": row["request_id"], "asset_plan_sha256": row["asset_plan_sha256"]}


@pytest.fixture
def delivered(pending):
    out, peer, request, material = pending
    assert peer.execute(request)["state"] == "failed"
    peer.request_assets(request)
    root = peer.accounts.data_root.parent
    with TestClient(create_app(root)) as client:
        admin = Analyst(root, peer.accounts, client, "curator", role="admin")
        yield admin, peer, request, material


def test_request_identity_and_explicit_admin_scopes(delivered):
    admin, peer, request, material = delivered
    user = Analyst(admin.root, peer.accounts, admin.client, "reader")
    user.cli("asset-requests", error="forbidden")
    user.mcp("asset_requests", error="permission_denied")
    assert _post(user, "execute", command="analysis.asset-requests", args={}).status_code == 403
    commands = {"analysis.request-assets", "analysis.asset-requests", "analysis.save-asset-request"}
    for scope, expected in [
        ("analysis.*,remote.check", set()),
        ("analysis.request-assets", set()),
        ("analysis.request-assets,remote.check", {"analysis.request-assets"}),
        ("analysis.asset-requests", {"analysis.asset-requests"}),
        ("analysis.save-asset-request", {"analysis.save-asset-request"}),
        ("*", commands),
    ]:
        key = peer.accounts.issue_mcp_key("curator", scope=scope)["key"]
        tools = mcp_server.tool_definitions(account=peer.accounts.verify_mcp_key(key))
        assert {t.command.id for t in tools} & commands == expected
        for name in commands - expected:
            assert mcp_server.dispatch_tool(admin.root, key, name, {})["error"]["code"] == "scope_denied"
    listing = admin.cli("asset-requests")
    assert admin.http("asset-requests") == admin.mcp("asset_requests") == listing
    row, = listing["requests"]
    assert listing == {"requests": [row], "incomplete": False}
    assert re.fullmatch("[a-f0-9]{64}", row["request_id"])
    digest = material["manifest"]["asset-plan.json"]
    assert row == dict(request_id=row["request_id"], capsule_id=request["capsule_id"],
                       run_id=request["run_id"], account="worker", asset_plan_sha256=digest)
    args = {"asset_request": row["request_id"]}
    detail = admin.mcp("asset_requests", **args)
    assert detail == admin.http("asset-requests", **args) == admin.cli("asset-requests", **args)
    assert detail == dict(request=row, frozen_asset_plan=dict(
        content=material["files"]["asset-plan.json"], sha256=digest))
    assert not any(value in str(detail) for value in (peer.session, peer.target["binding"], "142,7", "def run"))
    admin.http("asset-requests", asset_request="../jobs", error="invalid_argument")
    admin.cli("asset-requests", asset_request="0" * 64, error="not_found")
    admin.http("save-asset-request", **args, asset_plan_sha256="0" * 64, error="asset_plan_changed")
    assert not _listed(admin)
    assert not (peer.accounts.data_root / "analysis").exists()


def test_repeat_save_edit_revalidation_and_account_generation(delivered):
    admin, peer, request, _ = delivered
    data = peer.accounts.data_root
    other = Analyst(admin.root, peer.accounts, admin.client, "second", role="admin")
    row, = admin.http("asset-requests")["requests"]
    args = _save(row)
    saved_copy = admin.mcp("save_asset_request", **args)
    original = saved_copy["plan"]
    assert saved_copy == dict(request=row, plan_id=original["plan_id"], plan=original, local_edits=False)
    assert original["asset_request_id"] == row["request_id"] and original["capsule_id"] == request["capsule_id"]
    assert original["created_by"]["username"] == "curator"
    assert admin.cli("save-asset-request", **args) == saved_copy
    assert not (data / "analysis").exists() and not (data / "assets/store.json").exists()
    actor, = peer.accounts.list(only="curator")
    for blocked in (dict(actor, locked=True), dict(actor, status="disabled")):
        access = saved.PlanAccess(peer.accounts, blocked, peer.target["root_id"])
        assert not access.allows(original)
        assert access.allows({"created_by": {"username": "another"}})
        with pytest.raises(AssetError):
            saved.validate_upload(original, staging=access)
        with pytest.raises(AssetError):
            saved.save_plan(data, original, access)
        with pytest.raises(AssetError):
            saved.delete_plan(data, original["plan_id"], access)
    assert not _listed(other)
    assert _post(other, "plans", document=original).status_code >= 400
    assert _post(other, "asset-plans/save", plan=original).status_code >= 400
    assert _post(other, "asset-plans/delete", plan_id=original["plan_id"]).status_code >= 400
    assert _post(admin, "asset-plans/save", plan=original, upload=True).status_code >= 400
    for new_id in (None, "0" * 64):
        altered = dict(original)
        if new_id:
            altered["asset_request_id"] = new_id
        else:
            del altered["asset_request_id"]
        assert _post(admin, "asset-plans/save", plan=altered).status_code >= 400
    edited = select_links(original)
    edited["entries"][1]["sources"][0]["path"] = "changed.csv"
    response = _post(admin, "asset-plans/save", plan=edited)
    assert response.status_code == 200, response.text
    checked = response.json()["plan"]
    assert checked["plan_id"] == original["plan_id"] != checked["content_sha256"]
    assert admin.http("save-asset-request", **args) == dict(saved_copy, plan=checked, local_edits=True)
    assert _post(admin, "plans", document=original).status_code >= 400
    staged = _post(admin, "plans", document=checked)
    assert staged.status_code == 201, staged.text
    path = staged.json()["path"]
    second = other.http("save-asset-request", **args)
    assert not second["local_edits"] and second["plan_id"] != original["plan_id"]
    current, = peer.accounts.list(only="curator")
    other_admin, = peer.accounts.list(only="second")
    source = data / "workspaces" / "curator" / "changed.csv"
    stage_runtime(source.parent)
    source.write_bytes((Path(__file__).parents[1] / "assets/tables/m49-regions.csv").read_bytes())
    ref = inspection.reference(checked)
    for actor, approval in ((other_admin, ref), (current, None), (current, inspection.reference(original))):
        with pytest.raises(LibraryError):
            deploy_assets(data, plan=path, account=actor, expected_plan=approval)
    assert not (data / "assets/store.json").exists()
    peer.accounts.delete("curator")
    replacement = Analyst(admin.root, peer.accounts, admin.client, "curator", role="admin")
    assert not _listed(replacement)
    with pytest.raises(LibraryError):
        deploy_assets(data, plan=path, account=current, expected_plan=ref)
    third = replacement.http("save-asset-request", **args)
    assert third["plan_id"] not in (saved_copy["plan_id"], second["plan_id"]) and not third["local_edits"]


def test_damaged_pointer_blocks_deployment_and_is_not_a_complete_empty_list(delivered):
    admin, peer, request, _ = delivered
    data = peer.accounts.data_root
    row, = admin.cli("asset-requests")["requests"]
    args = _save(row)
    doc = admin.cli("save-asset-request", **args)["plan"]
    current, = peer.accounts.list(only="curator")
    path, _ = inspection.saved_match(data, doc["plan_id"])
    source = data / "workspaces" / "curator" / doc["source"]["files"][1]["mount"]
    stage_runtime(source.parent)
    source.write_bytes((Path(__file__).parents[1] / "assets/tables/m49-regions.csv").read_bytes())
    approval = inspection.reference(doc)
    assert deploy_assets(data, account=current, plan=str(path), expected_plan=approval, dry_run=True)["dry_run"]
    marker = _job(peer, request) / "asset-request.json"
    marker.write_bytes(b"{}")
    assert admin.http("asset-requests") == {"requests": [], "incomplete": True}
    admin.http("asset-requests", asset_request=row["request_id"], error="integrity_error")
    admin.http("save-asset-request", **args, error="integrity_error")
    with pytest.raises(LibraryError) as exc:
        deploy_assets(data, account=current, plan=str(path), expected_plan=approval)
    assert exc.value.code == "permission_denied"
    assert not (data / "assets/store.json").exists()


def test_only_verified_remote_history_carries_the_target(pending):
    out, peer, request, material = pending
    cap, run = request["capsule_id"], request["run_id"]
    peer.execute(request)
    with pytest.raises(analysis.AnalysisError):
        out.collect(run, peer.target, peer.fetch(request))
    for read in (out.workspace.result, out.workspace.export):
        with pytest.raises(analysis.AnalysisError) as exc:
            read(cap, run)
        details = exc.value.details
        assert details["reason"] == "asset_not_found" and details["remote"] is True
        assert details["asset_plan_sha256"] == material["manifest"]["asset-plan.json"]
        assert details["root_id"] == peer.target["root_id"] and details["account"] == "worker"
        assert peer.target["binding"] not in str(details)
    with pytest.raises(analysis.AnalysisError) as exc:
        out.workspace.run(cap)
    assert exc.value.details["reason"] == "asset_not_found" and "remote" not in exc.value.details


def test_detached_data_uses_the_active_installation_without_writing_an_identity(tmp_path, monkeypatch):
    root = tmp_path / "install"
    data = tmp_path / "detached" / "store"
    secrets = tmp_path / "private"
    monkeypatch.setenv("OPERON_DATA", str(data))
    monkeypatch.setenv("OPERON_SECRETS", str(secrets))
    default = root / "data/root_id"
    default.parent.mkdir(parents=True)
    default.write_text("different")
    assert root_state.runtime_fingerprint(root, data) is None
    assert not (data / "root_id").exists()
    accounts = Accounts(data, secrets)
    admin = accounts.create("curator", "admin")["account"]
    ws = analysis.Workspace(data, admin)
    cap = _build(ws)
    ctx = dict(root=root, data=data, account="curator", role="admin")
    result = root_modules.handle(dict(module="asset", kind="resolve", capsule=cap, save=True), ctx)
    doc = result["plan"]
    expected = tree_registry.root_fingerprint(root)
    assert root_state.root_fingerprint(root) != expected
    assert expected == RemoteAdapter(root, data).local_root_id() == doc["created_by"]["root_id"]
    assert expected == root_state.runtime_fingerprint(root, data)
    assert root_state.runtime_fingerprint(root, root / "data") is None
    access = saved.PlanAccess(accounts, admin, expected, root=root)
    doc = saved.save_plan(data, select_links(doc), access)
    path = data / "workspaces" / "curator" / doc["entries"][1]["sources"][0]["path"]
    stage_runtime(path.parent)
    path.write_bytes((Path(__file__).parents[1] / "assets/tables/m49-regions.csv").read_bytes())
    kwargs = dict(account=admin, plan=result["plan_path"], expected_plan=inspection.reference(doc),
                  accounts=accounts, install_root=root)
    assert deploy_assets(data, **kwargs)["installed"]
    with pytest.raises(LibraryError):
        deploy_assets(data, **dict(kwargs, install_root=data.parent))
    assert default.read_text() == "different"


def test_missing_and_invalid_incoming_directory(tmp_path):
    from operon.analysis_asset_requests import _locations

    incoming = tmp_path / "incoming"
    issues = []
    assert list(_locations(tmp_path, "root", issues)) == []
    assert not issues and not incoming.exists()
    incoming.write_bytes(b"bad directory")
    assert list(_locations(tmp_path, "root", issues)) == []
    assert issues and incoming.read_bytes() == b"bad directory"


@pytest.mark.parametrize("level", ["jobs", "run"])
def test_invalid_job_directory_keeps_other_requests_readable(delivered, level):
    admin, peer, _, _ = delivered
    row, = admin.http("asset-requests")["requests"]
    other = peer.directory.parent / ("8" * 64)
    other.mkdir()
    jobs = other / "jobs"
    assert admin.http("asset-requests") == {"requests": [row], "incomplete": False}
    assert not jobs.exists()
    invalid = jobs
    if level == "run":
        jobs.mkdir()
        invalid = jobs / ("run_" + "8" * 32)
    invalid.write_bytes(b"bad directory")
    assert admin.http("asset-requests") == {"requests": [row], "incomplete": True}
    assert admin.cli("asset-requests", asset_request=row["request_id"])["request"] == row
    assert invalid.read_bytes() == b"bad directory"


def test_unrelated_json_and_incomplete_request_directory(delivered):
    admin, peer, request, _ = delivered
    document = {"operation": "example", "asset_request_id": "unrelated"}
    response = _post(admin, "plans", document=document)
    assert response.status_code == 201, response.text
    assert json.loads(Path(response.json()["path"]).read_bytes()) == document
    row, = admin.cli("asset-requests")["requests"]
    invalid = peer.directory.parent / ("7" * 64)
    invalid.write_bytes(b"bad directory")
    assert admin.http("asset-requests") == {"requests": [row], "incomplete": True}
    assert admin.cli("asset-requests", asset_request=row["request_id"])["request"] == row
    (_job(peer, request) / "asset-request.json").unlink()
    admin.http("save-asset-request", **_save(row), error="not_found")
    assert not _listed(admin)


@pytest.mark.parametrize("event", ["logout", "revoke"])
def test_lost_access_during_request_does_not_return_a_plan(delivered, monkeypatch, event):
    from operon import analysis_asset_requests

    admin, peer, _, material = delivered
    row, = admin.cli("asset-requests")["requests"]
    account = peer.accounts
    key = account.issue_mcp_key("curator", scope="analysis.asset-requests")
    original = analysis_asset_requests.read_asset_request
    seen = []

    def change(*args, **kwargs):
        reply = original(*args, **kwargs)
        if event == "logout":
            account.logout(admin.token)
        else:
            account.revoke_mcp_key(key["key_id"])
        seen.append(event)
        return reply

    monkeypatch.setattr(analysis_asset_requests, "read_asset_request", change)
    if event == "logout":
        response = _post(admin, "execute", command="analysis.save-asset-request", args=_save(row))
        assert response.status_code in (200, 401, 403)
        result = response.json()
    else:
        result = mcp_server.dispatch_tool(admin.root, key["key"], "analysis.asset-requests",
                                          {"asset_request": row["request_id"]})
        assert result["error"]["code"] == "unauthorized"
    assert seen == [event] and result.get("error") and not result.get("result")
    assert "frozen_asset_plan" not in str(result) and material["files"]["asset-plan.json"] not in str(result)
    assert inspection.saved_inventory(account.data_root) == ([], False)


def test_anonymous_access_cannot_open_or_save_requests(delivered):
    admin, peer, request, _ = delivered
    row, = admin.cli("asset-requests")["requests"]
    before = (_job(peer, request) / "asset-request.json").read_bytes()
    for command, args in (("asset-requests", {}), ("save-asset-request", _save(row))):
        response = admin.client.post("/api/execute", json={"command": "analysis." + command, "args": args})
        assert response.status_code in (401, 403)
        assert "frozen_asset_plan" not in response.text
    assert (_job(peer, request) / "asset-request.json").read_bytes() == before
    assert not _listed(admin)


def test_admin_can_read_and_deploy_a_request_with_separate_data(tmp_path, monkeypatch):
    from operon.analysis_delegation import Inbox, Outbox

    sender = Outbox(analysis.Workspace(tmp_path / "sender", {"username": "writer", "created_at": "test"}))
    capsule = _build(sender.workspace)
    root, data, secrets = tmp_path / "app", tmp_path / "volume" / "store", tmp_path / "secrets"
    monkeypatch.setenv("OPERON_DATA", str(data))
    monkeypatch.setenv("OPERON_SECRETS", str(secrets))
    accounts = Accounts(data, secrets)
    accounts.create("owner", "owner")
    accounts.create("worker")
    pin = RemoteAdapter(root, data).local_root_id()
    accounts.set_compute_grant("worker", pin, granted=True, actor="owner")
    peer = Inbox(accounts, pin, accounts.issue_remote_session("worker")["session_token"])
    accounts.set_compute_limits("worker", pin, actor="owner", binding=peer.target["binding"],
                                limits=dict(max_plan_bytes=4194304, max_runs=2, max_running=1, step_budget=16))
    run = sender.prepare(capsule, peer.target)
    request, material = sender.submission(run, peer.target)
    peer.submit(request, material)
    assert peer.execute(request)["state"] == "failed"
    peer.request_assets(request)
    with TestClient(create_app(root)) as client:
        admin = Analyst(root, accounts, client, "curator", role="admin")
        row, = admin.mcp("asset_requests")["requests"]
        copy = admin.http("save-asset-request", **_save(row))["plan"]
        assert copy["created_by"]["root_id"] == pin
        assert _listed(admin)[0]["plan_id"] == copy["plan_id"]
        edited = _post(admin, "asset-plans/save", plan=select_links(copy))
        copy = edited.raise_for_status().json()["plan"]
        staged = _post(admin, "plans", document=copy)
        assert staged.status_code == 201, staged.text
        path = data / "workspaces" / "curator" / copy["entries"][1]["sources"][0]["path"]
        stage_runtime(path.parent)
        path.write_bytes((Path(__file__).parents[1] / "assets/tables/m49-regions.csv").read_bytes())
        account, = accounts.list(only="curator")
        kwargs = dict(account=account, accounts=accounts, plan=staged.json()["path"],
                      expected_plan=inspection.reference(copy), install_root=root)
        assert deploy_assets(data, **kwargs)["installed"]
        assert not (root / "data").exists() and not (root / "secrets").exists()
