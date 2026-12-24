"""Account changes during file acquisition and Studio deployment staging."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from operon import analysis, mcp_server
from operon.accounts import DEPLOY_ASSETS, Accounts, AccountsError
from operon.assets import AssetError, local_files
from src.web.v0 import create_app


@pytest.fixture
def site(tmp_path):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    accounts.create("owner", "owner")
    with TestClient(create_app(tmp_path)) as client:
        def register(username="alice"):
            account = accounts.create(username, "admin", password="FileTest-12345")["account"]
            auth = client.post("/api/auth/login", json={"account": username, "password": "FileTest-12345"})
            return account, {"Authorization": "Bearer " + auth.raise_for_status().json()["token"]}

        yield accounts, client, register


def test_recreated_account_has_its_own_staging_and_file_selection(site):
    accounts, client, register = site
    old, auth = register()
    data = accounts.data_root
    body = {"name": "asset.json", "document": {"private": "old"}}
    first = client.post("/api/plans", headers=auth, json=body).raise_for_status().json()
    old_path = Path(first["path"])
    before = old_path.read_bytes()
    workspace = analysis.Workspace(data, old)
    source = old_path.parent.parent / "地区.csv"
    source.write_bytes((Path(__file__).parents[1] / "assets/tables/m49-regions.csv").read_bytes())
    requirements = workspace._requirements(None)
    mapping = {hashlib.sha256(source.read_bytes()).hexdigest(): source.name}
    original = local_files.link_plan(data, "alice", requirements, mapping, created_at=old["created_at"])
    accounts.delete("alice")
    current, headers = register()
    assert client.get("/api/plans", headers=auth).status_code == 401
    assert client.get("/api/plans", headers=headers).json()["plans"] == []
    assert client.get("/api/plans/asset.json", headers=headers).status_code == 404
    assert client.delete("/api/plans/asset.json", headers=headers).status_code == 404
    second = client.post("/api/plans", headers=headers, json={**body, "document": {"new": True}})
    path = Path(second.raise_for_status().json()["path"])
    assert path != old_path and json.loads(path.read_bytes()) == {"new": True}
    assert old_path.read_bytes() == before
    updated = analysis.Workspace(data, current)
    with pytest.raises(analysis.AnalysisError):
        updated.link(json.dumps(mapping))
    with pytest.raises(AssetError):
        local_files.link(data, "alice", requirements, original)
    with pytest.raises(AssetError):
        local_files.link_plan(data, "alice", requirements, mapping, created_at=old["created_at"])
    new_source = path.parent.parent / source.name
    new_source.write_bytes(source.read_bytes())
    with pytest.raises(analysis.AnalysisError):
        workspace.link(json.dumps(mapping))
    assert not (data / "assets/blobs").exists()
    row, = updated.link(json.dumps(mapping))["files"]
    blob = data / "assets/blobs" / row["sha256"]
    assert blob.samefile(new_source) and not blob.samefile(source)
    accounts.delete("alice")
    _, third = register()
    assert client.get("/api/plans", headers=third).json()["plans"] == []
    assert path.is_file() and old_path.read_bytes() == before


def test_concurrent_material_upload_exposes_one_complete_document(site):
    _, client, register = site
    _, headers = register()
    start = Barrier(4)

    def upload(i):
        body = {"name": "review.json", "document": {"table": str(i) * 16384}}
        start.wait(timeout=10)
        response = client.post("/api/plans", headers=headers, json=body)
        return response.status_code, response.json(), body["document"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(upload, range(4)))
    assert sorted(code for code, _, _ in results) == [201, 409, 409, 409]
    (receipt, expected), = [(res, doc) for code, res, doc in results if code == 201]
    path = Path(receipt["path"])
    assert list(path.parent.iterdir()) == [path]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == receipt["sha256"]
    assert client.get("/api/plans/review.json", headers=headers).json()["document"] == expected


def test_case_distinct_names_and_nonregular_files_are_isolated(site):
    _, client, register = site
    _, lower = register()
    _, mixed = register("Alice")
    body = {"name": "table.json", "document": {"data": "private"}}
    first = client.post("/api/plans", headers=lower, json=body).raise_for_status().json()
    assert not client.get("/api/plans", headers=mixed).json()["plans"]
    path = Path(first["path"])
    alias = path.with_name("linked.json")
    os.link(path, alias)
    assert client.get("/api/plans/linked.json", headers=lower).status_code == 404
    assert client.delete("/api/plans/linked.json", headers=lower).status_code == 404
    assert not client.get("/api/plans", headers=lower).json()["plans"]
    alias.unlink()
    assert client.get("/api/plans/table.json", headers=lower).json()["document"] == body["document"]
    refused = client.post("/api/plans", headers=lower, json={**body, "name": "COM1.json"})
    assert refused.status_code == 400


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
    assert "ticket_binding_mismatch" in str(reject) and ticket not in str(reject)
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
