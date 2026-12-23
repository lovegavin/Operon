"""Edit/save lifecycle for resolved capsule asset plans (asp1_ dialect)."""

from __future__ import annotations

import copy
import hashlib
import io
import json

import pytest
from fastapi.testclient import TestClient

from operon.accounts import Accounts
from operon.assets import resolver
from operon.assets.errors import AssetError
from operon.assets.plan import load_any_plan
from operon.libraries import deploy_assets
from operon.root_cli import CLIError, RootApp
from src.web.v0 import create_app


def _accounts(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("alice", "agent", password="alice-pass-1")
    accounts.create("bob", "agent", password="bob-pass-1")
    return accounts


def _root_app(root):
    return RootApp(root, json_output=True, stdout=io.StringIO(), stderr=io.StringIO())


def _headers(client, username, password):
    response = client.post(
        "/api/auth/login", json={"account": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def _resolved_plan(root):
    data = root / "data"
    workspace = data / "workspaces" / "alice"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "first.csv").write_bytes(b"a,b\n1,2\n")
    (workspace / "second.csv").write_bytes(b"second-plan-bytes\n")
    requirements = {
        "schema": "asset-requirements/1",
        "requirements": [
            {
                "id": "rows",
                "kind": "file",
                "mount": "input",
                "required": True,
                "selector": {"path_hint": "first.csv"},
            }
        ],
    }
    plan = resolver.resolve(data, requirements, "alice", capsule_id="a" * 64)
    assert len(plan["entries"]) == 1
    resolver.save_plan(data, plan)
    return plan, workspace / "second.csv"


@pytest.mark.parametrize("key", ["interpreter", "required_slots", "environment_lock_sha256", "environment", "environments"])
def test_resolved_plan_rejects_runtime_selection_before_edit_save_or_install(tmp_path, key):
    from operon.assets.install import install_plan

    plan, _ = _resolved_plan(tmp_path)
    data = tmp_path / "data"
    path = data / "plans" / (plan["plan_id"] + ".json")
    before = path.read_bytes()
    for document in ({**plan, key: "3.11"}, {**plan, "entries": [{**plan["entries"][0], key: "3.11"}]}):
        with pytest.raises(AssetError):
            resolver.finalize_plan_edit(document, plan, data_root=data, actor="alice")
        with pytest.raises(AssetError):
            resolver.save_plan(data, document)
        with pytest.raises(AssetError):
            install_plan(document, data / "assets")
        assert path.read_bytes() == before
        assert not (data / "assets").exists()


def _edit(plan, second):
    edited = copy.deepcopy(plan)
    # The saved-plan editor posts ``sources``; the resolver finalizer must
    # accept this local override and recompute digest-bound entry fields.
    edited["entries"][0]["sources"] = [{"kind": "local", "path": str(second)}]
    edited["created_by"] = {"username": "bob", "root_id": "attacker-root"}
    edited["capsule_id"] = "f" * 64
    edited["origin"] = {"kind": "library", "name": "forged"}
    edited["created_at"] = "1999-01-01T00:00:00+00:00"
    return edited


def _assert_saved_edit(tmp_path, plan, checked, second, old_path, new_path):
    assert checked["plan_id"] == plan["plan_id"]
    assert checked["plan_id"].startswith("asp1_")
    assert checked["content_sha256"] != plan["content_sha256"]
    assert len(checked["content_sha256"]) == 64
    assert checked["content_sha256"] == resolver.content_sha256(
        checked["requirements_sha256"], checked["entries"], checked["unresolved"]
    )
    assert checked["plan_id"] != "asp1_" + checked["content_sha256"][:32]
    assert resolver.validate_resolved(checked)["plan_id"] == checked["plan_id"]
    entry = checked["entries"][0]
    assert entry["path"] == str(second.resolve())
    assert entry["sha256"] == hashlib.sha256(second.read_bytes()).hexdigest()
    assert entry["size"] == second.stat().st_size
    assert checked["created_by"] == plan["created_by"]
    assert checked["capsule_id"] == plan["capsule_id"]
    assert checked["created_at"] == plan["created_at"]
    assert "origin" not in checked
    assert old_path == new_path
    assert new_path.is_file()
    stored = json.loads(new_path.read_text(encoding="utf-8"))
    assert stored["plan_id"] == checked["plan_id"]
    assert stored["content_sha256"] == checked["content_sha256"]
    assert [path.name for path in (tmp_path / "data" / "plans").glob("*.json")] == [new_path.name]


def test_local_personal_resolver_plan_edit_list_read_and_deploy(tmp_path):
    _accounts(tmp_path)
    client = TestClient(create_app(tmp_path))
    alice = _headers(client, "alice", "alice-pass-1")
    owner = _headers(client, "owner", "owner-pass-1")
    bob = _headers(client, "bob", "bob-pass-1")

    plan, second = _resolved_plan(tmp_path)
    old_path = tmp_path / "data" / "plans" / (plan["plan_id"] + ".json")
    for headers in (alice, owner):
        listed = client.get("/api/asset-plans", headers=headers)
        assert listed.status_code == 200, listed.text
        assert [row["plan_id"] for row in listed.json()["plans"]] == [plan["plan_id"]]
    assert client.get("/api/asset-plans", headers=bob).json()["plans"] == []

    response = client.post(
        "/api/asset-plans/save",
        headers=alice,
        json={"target": "local", "plan": _edit(plan, second)},
    )
    assert response.status_code == 200, response.text
    checked = response.json()["plan"]
    new_path = tmp_path / "data" / "plans" / (checked["plan_id"] + ".json")
    _assert_saved_edit(tmp_path, plan, checked, second, old_path, new_path)

    for headers in (alice, owner):
        listed = client.get("/api/asset-plans", headers=headers)
        assert listed.status_code == 200, listed.text
        assert [row["plan_id"] for row in listed.json()["plans"]] == [checked["plan_id"]]
    assert client.get("/api/asset-plans", headers=bob).json()["plans"] == []

    data = tmp_path / "data"
    loaded = load_any_plan(new_path)
    assert loaded["plan_id"] == checked["plan_id"]
    assert loaded["content_sha256"] == checked["content_sha256"]

    deployed = deploy_assets(data, plan=str(new_path), mode="copy")
    assert deployed["plan_id"] == checked["plan_id"]
    assert [item["id"] for item in deployed["installed"]] == ["rows"]
    assert json.loads(new_path.read_text(encoding="utf-8"))["plan_id"] == checked["plan_id"]


def test_remote_admin_save_preserves_resolver_identity_and_accepts_for_deploy(tmp_path):
    _accounts(tmp_path)
    app = _root_app(tmp_path)
    plan, second = _resolved_plan(tmp_path)
    old_path = tmp_path / "data" / "plans" / (plan["plan_id"] + ".json")
    owner_token = app.accounts.issue_remote_session("owner")["session_token"]
    alice_token = app.accounts.issue_remote_session("alice")["session_token"]

    checked = app._remote_asset_plan_save(
        {"remote_session": owner_token, "plan": _edit(plan, second)}
    )["plan"]
    new_path = tmp_path / "data" / "plans" / (checked["plan_id"] + ".json")
    _assert_saved_edit(tmp_path, plan, checked, second, old_path, new_path)
    listed = app._remote_asset_plan_list({"remote_session": owner_token})["plans"]
    assert [row["plan_id"] for row in listed] == [checked["plan_id"]]
    assert load_any_plan(new_path) == checked

    with pytest.raises(CLIError) as denied:
        app._remote_asset_deploy_plan({"remote_session": alice_token, "plan": checked})
    assert denied.value.code == "permission_denied"
    deployed = app._remote_asset_deploy_plan(
        {"remote_session": owner_token, "plan": checked, "mode": "copy"}
    )
    assert deployed["plan_id"] == checked["plan_id"]
    assert [item["id"] for item in deployed["installed"]] == ["rows"]



def test_resolver_admin_edit_other_stable_identity_and_tamper_rejection(tmp_path):
    _accounts(tmp_path)
    client = TestClient(create_app(tmp_path))
    owner = _headers(client, "owner", "owner-pass-1")
    alice = _headers(client, "alice", "alice-pass-1")

    plan, second = _resolved_plan(tmp_path)
    old_path = tmp_path / "data" / "plans" / (plan["plan_id"] + ".json")
    readiness = tmp_path / "data" / "asset-plans" / "readiness"
    readiness.mkdir(parents=True, exist_ok=True)
    pinned = []
    for suffix in (".json", ".plan.json"):
        cache = readiness / (plan["plan_id"] + suffix)
        cache.write_text("{}", encoding="utf-8")
        pinned.append(cache)

    # A caller cannot rename an existing plan: the new id has no saved plan,
    # and the direct finalizer also rejects a changed id before computing.
    forged = _edit(plan, second)
    forged["plan_id"] = "asp1_" + "0" * 32
    response = client.post(
        "/api/asset-plans/save",
        headers=owner,
        json={"target": "local", "plan": forged},
    )
    assert response.status_code == 404, response.text
    assert "asset_plan_not_found" in response.text
    with pytest.raises(AssetError) as changed_id:
        resolver.finalize_plan_edit(forged, plan, data_root=tmp_path / "data")
    assert changed_id.value.code == "asset_plan_id_mismatch"
    assert all(cache.exists() for cache in pinned)

    # An administrator edits another account's resolver plan. Identity and
    # provenance stay fixed while the separate digest follows the new content.
    response = client.post(
        "/api/asset-plans/save",
        headers=owner,
        json={"target": "local", "plan": _edit(plan, second)},
    )
    assert response.status_code == 200, response.text
    checked = response.json()["plan"]
    assert checked["plan_id"] == plan["plan_id"]
    assert checked["created_by"] == plan["created_by"]
    assert checked["created_by"]["username"] == "alice"
    assert checked["created_at"] == plan["created_at"]
    assert checked["content_sha256"] != plan["content_sha256"]
    assert checked["entries"][0]["path"] == str(second.resolve())
    assert resolver.validate_resolved(checked)["plan_id"] == plan["plan_id"]
    assert json.loads(old_path.read_text(encoding="utf-8")) == checked
    assert [item.name for item in (tmp_path / "data" / "plans").glob("*.json")] == [old_path.name]
    assert all(not cache.exists() for cache in pinned)

    rows = client.get("/api/asset-plans", headers=owner).json()["plans"]
    assert [row["plan_id"] for row in rows] == [plan["plan_id"]]
    assert [row["plan_id"] for row in client.get("/api/asset-plans", headers=alice).json()["plans"]] == [plan["plan_id"]]

    # The stored digest, not the now-stable id, gates the edited content.
    tampered = copy.deepcopy(checked)
    tampered["entries"][0]["size"] += 1
    with pytest.raises(AssetError) as digest_error:
        resolver.validate_resolved(tampered)
    assert digest_error.value.code == "asset_plan_id_mismatch"
    forged_digest = copy.deepcopy(checked)
    forged_digest["content_sha256"] = "0" * 64
    with pytest.raises(AssetError) as forged_error:
        resolver.validate_resolved(forged_digest)
    assert forged_error.value.code == "asset_plan_id_mismatch"

    # The shared plan reader also rejects a digest mismatch on disk.
    old_path.chmod(0o600)
    on_disk = json.loads(old_path.read_text(encoding="utf-8"))
    on_disk["entries"][0]["size"] += 1
    old_path.write_text(json.dumps(on_disk), encoding="utf-8")
    with pytest.raises(AssetError) as load_error:
        load_any_plan(old_path)
    assert load_error.value.code == "asset_plan_id_mismatch"
