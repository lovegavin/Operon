"""Account changes during file acquisition and Studio deployment staging."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from operonsi import analysis, mcp_server
from operonsi.accounts import DEPLOY_ASSETS, Accounts, AccountsError
from operonsi.assets import AssetError, local_files
from src.web.v0 import create_app


@pytest.fixture
def site(tmp_path):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("chief")["account"]
    with TestClient(create_app(tmp_path)) as client:
        def register(username="alice"):
            accounts.create(username, password="FileTest-12345")
            account = accounts.set_role(owner, username, "admin")
            auth = client.post("/api/auth/login", json={"account": username, "password": "FileTest-12345"})
            return account, {"Authorization": "Bearer " + auth.raise_for_status().json()["token"]}

        yield accounts, client, register


def upload(client, headers, name, value, directory="~/data"):
    return client.post("/api/workspace/upload", headers=headers, params={"directory":directory, "name":name},
                       content=value)


def download(client, headers, path):
    return client.get("/api/workspace/download", headers=headers, params={"path":path})


def test_recreated_account_has_its_own_staging_and_file_selection(site):
    accounts, client, register = site
    old, auth = register()
    source = "地区.json"
    before = b'{"private":"old"}'
    first = upload(client, auth, source, before).raise_for_status().json()
    assert first["path"] == "~/data/" + source
    old_path = accounts.workspace_directory(accounts.data_root, "alice", created_at=old["created_at"]) / "data" / source
    workspace = analysis.Workspace(accounts.data_root, old)
    accounts.delete("alice", actor=accounts.list(only="chief")[0], created_at=old["created_at"])
    current, headers = register()
    assert download(client, auth, first["path"]).status_code == 401
    assert download(client, headers, first["path"]).status_code == 404
    second = upload(client, headers, source, b'{"new":true}').raise_for_status().json()
    path = accounts.workspace_directory(accounts.data_root, "alice", created_at=current["created_at"]) / "data" / source
    assert second["path"] == first["path"] and path != old_path
    assert json.loads(path.read_bytes()) == {"new":True}
    assert old_path.read_bytes() == before
    with pytest.raises(analysis.AnalysisError):
        workspace.link("{}")
    with pytest.raises(AssetError):
        local_files.link_plan(accounts.data_root, "alice", None, {}, created_at=current["created_at"])
    assert not (accounts.data_root / "assets/blobs").exists()
    for name in ("plan.json", "renamed.csv"):
        response = upload(client, headers, name, b'{"schema":"asset-plan","entries":[]}')
        assert response.status_code == 403
        assert not (path.parent / name).exists()
    assert upload(client, headers, "plan.json", b"{}", "@root/asset-plans").status_code == 403
    assert client.post("/api/plans", headers=headers, json={"name":"asset.json", "document":{}}).status_code in (404, 405)
    assert client.post("/api/asset-plans/save", headers=headers, json={"upload":True}).status_code in (404, 405)


def test_concurrent_material_upload_exposes_one_complete_document(site):
    accounts, client, register = site
    user, headers = register()
    start = Barrier(4)

    def put(i):
        value = json.dumps({"table":str(i) * 16384}).encode()
        start.wait(timeout=10)
        response = upload(client, headers, "review.json", value)
        return response.status_code, response.json(), value

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(put, range(4)))
    assert sorted(code for code, _, _ in results) == [201, 409, 409, 409]
    (receipt, expected), = [(res, doc) for code, res, doc in results if code == 201]
    path = accounts.workspace_directory(accounts.data_root, "alice", created_at=user["created_at"]) / "data/review.json"
    assert list(path.parent.iterdir()) == [path]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == receipt["sha256"]
    assert download(client, headers, receipt["path"]).raise_for_status().content == expected


def test_case_distinct_names_and_nonregular_files_are_isolated(site):
    accounts, client, register = site
    user, lower = register()
    _, mixed = register("Alice")
    value = b'{"data":"private"}'
    first = upload(client, lower, "table.json", value).raise_for_status().json()
    assert download(client, mixed, first["path"]).status_code == 404
    path = accounts.workspace_directory(accounts.data_root, "alice", created_at=user["created_at"]) / "data/table.json"
    alias = path.with_name("linked.json")
    os.link(path, alias)
    assert download(client, lower, "~/data/linked.json").status_code == 403
    assert download(client, lower, first["path"]).status_code == 403
    denied = client.post("/api/workspace/files", params={"action":"delete","path":"~/data/linked.json"}, headers=lower)
    assert denied.status_code == 403
    alias.unlink()
    assert download(client, lower, first["path"]).content == value
    assert upload(client, lower, "COM1.json", value).status_code == 400


def test_deployment_approval_is_single_use_local_and_account_bound(site):
    accounts, client, register = site
    actor, headers = register()
    other, _ = register("bob")
    accounts.create("ordinary", "agent")
    with pytest.raises(AccountsError):
        accounts.issue_elevated("ordinary", DEPLOY_ASSETS)
    denied = client.post("/api/elevated", headers=headers, json={
        "password": "Test-Only-12345", "purpose": DEPLOY_ASSETS, "target": "elsewhere"})
    assert denied.status_code == 403
    generic = accounts.issue_elevated("alice")["token"]
    with pytest.raises(AccountsError) as mismatch:
        accounts.consume_elevated(generic, DEPLOY_ASSETS, deploy_actor=actor)
    assert mismatch.value.code == "elevated_purpose_mismatch"
    ticket = accounts.issue_elevated("alice", DEPLOY_ASSETS)["token"]
    for wrong in (None, other, {**actor, "created_at": "stale"}):
        with pytest.raises(AccountsError) as mismatch:
            accounts.consume_elevated(ticket, DEPLOY_ASSETS, deploy_actor=wrong)
        assert mismatch.value.code == "elevated_purpose_mismatch"
    key = accounts.issue_mcp_key("bob", scope=DEPLOY_ASSETS)["key"]
    reject = mcp_server.dispatch_tool(accounts.data_root.parent, key, DEPLOY_ASSETS,
                                      {"plan": "unused.json", "ticket": ticket})
    assert mcp_server.payload_is_error(reject, command_id=DEPLOY_ASSETS)
    assert reject["error"]["code"] == "tool_unknown" and ticket not in str(reject)
    # An old purpose-bound ticket cannot authorize its replacement either.
    denied = mcp_server.dispatch_tool(accounts.data_root.parent, key, "asset.deploy",
                                     {"plan_id": "0" * 64, "content_sha256": "1" * 64, "ticket": ticket})
    assert mcp_server.payload_is_error(denied, command_id="asset.deploy")
    assert ticket not in str(denied)
    start = Barrier(6)

    def consume(_):
        start.wait(timeout=10)
        try:
            return accounts.consume_elevated(ticket, DEPLOY_ASSETS, deploy_actor=actor)["username"]
        except AccountsError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(consume, range(6)))
    assert results.count("alice") == 1 and results.count("elevated_used") == 5
