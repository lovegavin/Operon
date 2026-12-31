"""Protect historical resolutions without executing them. See docs/protocol/asset-plan.md."""

from __future__ import annotations

import copy
import hashlib
import io
import json

import pytest
from fastapi.testclient import TestClient

from operonsi.accounts import Accounts
from operonsi.assets import blob_store, plan as selections, requirements as req, resolver
from operonsi.assets.errors import AssetError
from operonsi.assets.plan import load_any_plan
from operonsi.libraries import LibraryError, deploy_assets
from operonsi.root_cli import CLIError, RootApp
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


def _historical(data, requirements, actor, capsule_id=None):
    """Synthesize an existing record without using a product writer."""
    matches = resolver.resolve(data, requirements, actor)
    digest = req.sha256(requirements)
    content = resolver.content_sha256(digest, matches["entries"], matches["unresolved"])
    document = {**matches, "schema": resolver.SCHEMA_ID, "plan_id": "asp1_" + content[:32],
                "requirements_sha256": digest, "content_sha256": content, "target": "local",
                "created_by": {"username": actor, "root_id": None}, "created_at": "2026-01-01T00:00:00Z"}
    if capsule_id:
        document["capsule_id"] = capsule_id
    return document


def _place_history(data, document):
    path = data / "plans" / (document["plan_id"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(document, stream)
    return path


def _resource_plan(*paths):
    return selections.finalize_plan({
        "schema": selections.SCHEMA_ID,
        "source": {"type": "library", "name": "tables"},
        "entries": [{"id": path.stem, "version": "1", "kind": "resource", "platform": "any",
                     "unpack": "none", "sources": [{"kind": "local", "path": str(path), "mode": "copy"}],
                     "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "size": path.stat().st_size}
                    for path in paths],
    })


def _resolved_plan(root):
    data = root / "data"
    workspace = data / "workspaces" / "alice"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "first.csv").write_bytes(b"a,b\n1,2\n")
    (workspace / "second.csv").write_bytes(b"second-plan-bytes\n")
    requirements = {
        "schema": "asset-requirements",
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
    plan = _historical(data, requirements, "alice", capsule_id="a" * 64)
    assert len(plan["entries"]) == 1
    _place_history(data, plan)
    return plan, workspace / "second.csv"


@pytest.mark.parametrize("key", ["interpreter", "required_slots", "environment_lock_sha256", "environment", "environments"])
def test_resolved_plan_rejects_runtime_selection_before_edit_save_or_install(tmp_path, key):
    from operonsi.assets.install import install_plan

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


def test_resolving_files_cannot_recreate_a_historical_plan(tmp_path):
    assert not hasattr(resolver, "finalize_plan") and not hasattr(resolver, "plan_id")
    assert resolver.resolve(tmp_path, req.empty(), "alice") == {"entries": [], "unresolved": []}
    assert not list(tmp_path.iterdir())


def _edit(plan, second):
    edited = copy.deepcopy(plan)
    # Try to change both the local source and server-owned provenance.
    edited["entries"][0]["sources"] = [{"kind": "local", "path": str(second)}]
    edited["created_by"] = {"username": "bob", "root_id": "attacker-root"}
    edited["capsule_id"] = "f" * 64
    edited["origin"] = {"kind": "library", "name": "forged"}
    edited["created_at"] = "1999-01-01T00:00:00+00:00"
    return edited


def test_historical_plan_is_visible_only_to_author_and_admin_and_stays_read_only(tmp_path):
    _accounts(tmp_path)
    client = TestClient(create_app(tmp_path))
    alice = _headers(client, "alice", "alice-pass-1")
    owner = _headers(client, "owner", "owner-pass-1")
    bob = _headers(client, "bob", "bob-pass-1")
    plan, second = _resolved_plan(tmp_path)
    data = tmp_path / "data"
    path = data / "plans" / (plan["plan_id"] + ".json")
    before = path.read_bytes()
    assert client.get("/api/asset-plans", headers=bob).json()["plans"] == []
    for headers in (alice, owner):
        listed = client.get("/api/asset-plans", headers=headers)
        row, = listed.raise_for_status().json()["plans"]
        assert row["plan_id"] == plan["plan_id"] and row["can_manage"] is False
        for url, args in (
            ("/api/asset-plans/save", {"plan": _edit(plan, second)}),
            ("/api/asset-plans/save", {"plan": plan, "upload": True}),
            ("/api/asset-plans/delete", {"plan_id": plan["plan_id"]}),
            ("/api/plans", {"document": plan}),
            ("/api/plans", {"document": {**plan, "schema": "operonsi.asset-plan/1"}}),
        ):
            denied = client.post(url, headers=headers, json=args)
            assert denied.status_code == 409, denied.text
            assert denied.json()["error"]["code"] == "asset_plan_read_only"
        assert client.get("/api/plans", headers=headers).json()["plans"] == []
    assert path.read_bytes() == before and load_any_plan(path) == plan
    assert not (data / "assets").exists()


def test_remote_history_cannot_be_copied_rewritten_deleted_or_deployed(tmp_path):
    _accounts(tmp_path)
    app = _root_app(tmp_path)
    plan, second = _resolved_plan(tmp_path)
    old_path = tmp_path / "data" / "plans" / (plan["plan_id"] + ".json")
    owner = app.accounts.issue_remote_session("owner")["session_token"]
    alice = app.accounts.issue_remote_session("alice")["session_token"]
    before = old_path.read_bytes()
    with pytest.raises(CLIError) as denied:
        app._remote_asset_deploy_plan({"remote_session": alice, "plan": plan})
    assert denied.value.code == "permission_denied"
    for method, args in (
        (app._remote_asset_plan_save, {"plan": _edit(plan, second)}),
        (app._remote_asset_plan_save, {"plan": {**plan, "plan_id": "asp1_" + "0" * 32}}),
        (app._remote_asset_plan_delete, {"plan_id": plan["plan_id"]}),
        (app._remote_asset_deploy_plan, {"plan": plan, "mode": "copy"}),
    ):
        with pytest.raises(CLIError) as error:
            method({"remote_session": owner, **args})
        assert error.value.code == "asset_plan_read_only"
    listed = app._remote_asset_plan_list({"remote_session": owner})["plans"]
    assert [row["plan_id"] for row in listed] == [plan["plan_id"]]
    assert old_path.read_bytes() == before and load_any_plan(old_path) == plan
    assert not (tmp_path / "data" / "assets").exists()


@pytest.mark.parametrize("legacy_digest", [False, True])
def test_historical_selection_keeps_its_asset_reference_and_installed_files(tmp_path, legacy_digest):
    from operonsi import command_tasks
    from operonsi.assets import fetch, install
    from operonsi.libraries.installer import fetch_library_assets, fetch_status, verify_library_assets

    data = tmp_path / "data"
    sample = tmp_path / "sample.csv"
    sample.write_bytes(b"a,b\n1,2\n")
    digest = blob_store.add_asset(data, str(sample))["sha256"]
    requirements = {**req.empty(), "requirements": [
        {"id": "rows", "kind": "file", "mount": "input", "required": True, "selector": {"sha256": digest}}]}
    doc = _historical(data, requirements, "alice")
    ref = {"plan_id": doc["plan_id"], "content_sha256": doc["content_sha256"]}
    assert not command_tasks.valid_plan_ref(ref) and command_tasks.valid_plan_ref(ref, historical=True)
    if legacy_digest:
        doc.pop("content_sha256")
    path = _place_history(data, doc)
    before = path.read_bytes()
    blob = data / "assets" / "blobs" / digest
    assert load_any_plan(path) == doc
    for action in (deploy_assets, fetch_library_assets, verify_library_assets, fetch_status):
        with pytest.raises(LibraryError) as denied:
            action(data, plan=str(path))
        assert denied.value.code == "asset_plan_read_only"
    for action, args in (
        (resolver.save_plan, (data, doc)), (selections.publish_plan, (data, doc)),
        (selections.finalize_plan, (doc,)), (selections.finalize_plan_edit, (doc, doc)),
        (install.install_plan, (doc, data / "assets")), (fetch.fetch_assets, (doc, data / "downloads")),
    ):
        with pytest.raises(AssetError) as error:
            action(*args)
        assert error.value.code == "asset_plan_read_only"
    assert blob_store.referencing_files(data, digest) == [str(path)]
    with pytest.raises(blob_store.BlobStoreError) as blocked:
        blob_store.remove_asset(data, digest)
    assert blocked.value.code == "asset_in_use"
    assert not (data / "downloads").exists() and path.read_bytes() == before
    assert blob.read_bytes() == sample.read_bytes()


def test_refusing_a_rewrite_preserves_readiness_and_rechecks_history_digest(tmp_path):
    _accounts(tmp_path)
    client = TestClient(create_app(tmp_path))
    owner = _headers(client, "owner", "owner-pass-1")
    plan, second = _resolved_plan(tmp_path)
    old_path = tmp_path / "data" / "plans" / (plan["plan_id"] + ".json")
    readiness = tmp_path / "data" / "asset-plans" / "readiness"
    readiness.mkdir(parents=True)
    pinned = []
    for suffix in (".json", ".plan.json"):
        cache = readiness / (plan["plan_id"] + suffix)
        cache.write_bytes(b"{}")
        pinned.append(cache)
    denied = client.post("/api/asset-plans/save", headers=owner, json={"plan": _edit(plan, second)})
    assert denied.json()["error"]["code"] == "asset_plan_read_only"
    assert all(cache.read_bytes() == b"{}" for cache in pinned)
    checked = load_any_plan(old_path)
    assert checked == plan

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
