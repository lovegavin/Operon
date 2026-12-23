"""Ownership/provenance enforcement for asset-plan lists and saves."""

from __future__ import annotations

import copy
import io
import json

import pytest
from fastapi.testclient import TestClient

from operon.accounts import Accounts
from operon.assets import plan as asset_plan
from operon.root_cli import CLIError, RootApp
from src.web.v0 import create_app


CREATED_AT = "2026-12-16T04:00:00+00:00"


def _plan(root, username=None, capsule_id=None, *, origin=None):
    from operon.root_remote import RemoteAdapter
    document = {
        "schema": "asset-plan/1",
        "source": {"type": "library", "name": "demo", "library_version": "1.0.0"},
        "entries": [],
    }
    if username is not None:
        document["created_by"] = {
            "username": username,
            "root_id": RemoteAdapter(root, root / "data").local_root_id(),
        }
    if capsule_id is not None:
        document["capsule_id"] = capsule_id
    document = asset_plan.finalize_plan(document, created_at=CREATED_AT)
    if origin is not None:
        path = asset_plan.publish_plan(root / "data", document, origin=origin, publisher="owner")
        return json.loads(path.read_text(encoding="utf-8"))
    directory = root / "data" / "asset-plans"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (document["plan_id"] + ".json")).write_text(
        json.dumps(document), encoding="utf-8"
    )
    return document


def _root_app(root):
    return RootApp(
        root,
        json_output=True,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    )


def _remote_token(app, username):
    return app.accounts.issue_remote_session(username)["session_token"]


def test_remote_asset_plan_list_applies_local_account_visibility(tmp_path):
    app = _root_app(tmp_path)
    app.accounts.create("boss", "owner", password="boss-pass-1")
    app.accounts.create("ada", "admin", password="ada-pass-1")
    app.accounts.create("viewer", "agent", password="viewer-pass-1")
    app.accounts.create("other", "agent", password="other-pass-1")

    own = _plan(tmp_path, "viewer", "a" * 64)
    other = _plan(tmp_path, "other", "b" * 64)
    pinned_library = _plan(
        tmp_path, "viewer", "c" * 64,
        origin={"kind": "library", "name": "demo", "library_version": "1.0.0"},
    )
    global_library = _plan(
        tmp_path, None, None,
        origin={"kind": "library", "name": "global-demo", "library_version": "1.0.0"},
    )
    legacy_unowned = _plan(tmp_path, None, "d" * 64)

    viewer_token = _remote_token(app, "viewer")
    visible = app._remote_asset_plan_list({"remote_session": viewer_token})["plans"]
    assert {row["plan_id"] for row in visible} == {own["plan_id"], pinned_library["plan_id"]}
    assert all(row["created_by"]["username"] == "viewer" for row in visible)
    assert all(row["complete"] is True and row["unresolved_count"] == 0 for row in visible)

    other_token = _remote_token(app, "other")
    other_visible = app._remote_asset_plan_list({"remote_session": other_token})["plans"]
    assert [row["plan_id"] for row in other_visible] == [other["plan_id"]]

    admin_token = _remote_token(app, "ada")
    all_visible = app._remote_asset_plan_list({"remote_session": admin_token})["plans"]
    assert {row["plan_id"] for row in all_visible} == {
        own["plan_id"], other["plan_id"], pinned_library["plan_id"],
        global_library["plan_id"], legacy_unowned["plan_id"],
    }
    assert all_visible  # admin/owner remains the only role with the unfiltered view.

    # Asset-plan visibility is also editability: own plans can be saved and
    # deleted by their ordinary owner, while another account's plan cannot.
    assert app._remote_asset_plan_save({"remote_session": viewer_token, "plan": own})["plan"]["plan_id"] == own["plan_id"]
    with pytest.raises(CLIError) as denied:
        app._remote_asset_plan_save({"remote_session": viewer_token, "plan": other})
    assert denied.value.code == "permission_denied"
    with pytest.raises(CLIError) as denied_delete:
        app._remote_asset_plan_delete({"remote_session": viewer_token, "plan_id": other["plan_id"]})
    assert denied_delete.value.code == "permission_denied"


def test_remote_asset_plan_save_preserves_server_owned_metadata(tmp_path):
    app = _root_app(tmp_path)
    app.accounts.create("boss", "owner", password="boss-pass-1")
    app.accounts.create("ada", "admin", password="ada-pass-1")
    app.accounts.create("viewer", "agent", password="viewer-pass-1")
    original = _plan(
        tmp_path, "viewer", "e" * 64,
        origin={"kind": "capsule", "capsule_id": "e" * 64},
    )
    old_id = original["plan_id"]
    target = next(
        path for path in (tmp_path / "data" / "asset-plans").glob("*.json")
        if json.loads(path.read_text(encoding="utf-8")).get("plan_id") == old_id
    )
    forged = copy.deepcopy(original)
    forged["source"]["name"] = "renamed-library"
    forged["created_by"] = {"username": "ada", "root_id": "attacker-root"}
    forged["capsule_id"] = "f" * 64
    forged["origin"] = {"kind": "library", "name": "forged-library"}
    forged["created_at"] = "1999-01-01T00:00:00+00:00"

    token = _remote_token(app, "ada")
    checked = app._remote_asset_plan_save(
        {"remote_session": token, "plan": forged}
    )["plan"]
    assert checked["plan_id"] == old_id
    assert checked["content_sha256"] != old_id
    assert checked["content_sha256"] == asset_plan.validate_plan(checked)["content_sha256"]
    assert checked["source"]["name"] == "renamed-library"
    assert checked["created_by"] == original["created_by"]
    assert checked["capsule_id"] == original["capsule_id"]
    assert checked["created_at"] == original["created_at"]
    assert checked["origin"] == original["origin"]

    stored = json.loads(target.read_text(encoding="utf-8"))
    assert stored == checked
    visible = app._remote_asset_plan_list({"remote_session": _remote_token(app, "viewer")})["plans"]
    assert [row["plan_id"] for row in visible] == [checked["plan_id"]]
    assert visible[0]["created_by"]["username"] == "viewer"
    assert visible[0]["origin"]["kind"] == "capsule"


def test_remote_asset_plan_upload_assigns_native_owner_and_reports_completeness(tmp_path):
    from operon.assets import resolver

    app = _root_app(tmp_path)
    app.accounts.create("boss", "owner", password="boss-pass-1")
    app.accounts.create("ada", "admin", password="ada-pass-1")
    app.accounts.create("viewer", "agent", password="viewer-pass-1")
    app.accounts.create("other", "agent", password="other-pass-1")
    data = tmp_path / "data"
    workspace = data / "workspaces" / "viewer"
    workspace.mkdir(parents=True)
    (workspace / "input.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    plan = resolver.resolve(
        data,
        {"schema": "asset-requirements/1", "requirements": [
            {"id": "rows", "kind": "file", "mount": "input", "required": True,
             "selector": {"path_hint": "input.csv"}}
        ]},
        "viewer",
    )
    forged = dict(plan)
    forged["created_by"] = {"username": "ada", "root_id": "forged-root"}
    viewer_token = _remote_token(app, "viewer")
    saved = app._remote_asset_plan_save({"remote_session": viewer_token, "plan": forged})["plan"]
    assert saved["created_by"] == {
        "username": "viewer", "root_id": app.remote_adapter.local_root_id(),
        "account_created_at": app.accounts.list(only="viewer")[0]["created_at"],
    }
    assert (data / "plans" / (saved["plan_id"] + ".json")).is_file()
    viewer_rows = app._remote_asset_plan_list({"remote_session": viewer_token})["plans"]
    assert len(viewer_rows) == 1
    row = viewer_rows[0]
    assert row["plan_id"] == saved["plan_id"]
    assert row["created_by"] == saved["created_by"]
    assert row["complete"] is True and row["unresolved_count"] == 0
    assert row["entry_count"] == 1
    other_token = _remote_token(app, "other")
    assert app._remote_asset_plan_list({"remote_session": other_token})["plans"] == []

    missing = resolver.resolve(
        data,
        {"schema": "asset-requirements/1", "requirements": [
            {"id": "absent", "kind": "file", "mount": "input", "required": True,
             "selector": {"sha256": "0" * 64}}
        ]},
        "viewer",
    )
    uploaded = app._remote_asset_plan_save({"remote_session": viewer_token, "plan": missing})["plan"]
    rows = app._remote_asset_plan_list({"remote_session": viewer_token})["plans"]
    incomplete = next(row for row in rows if row["plan_id"] == uploaded["plan_id"])
    assert incomplete["complete"] is False
    assert incomplete["unresolved_count"] == 1
    assert incomplete["created_by"]["username"] == "viewer"

    admin_token = _remote_token(app, "ada")
    assert {row["plan_id"] for row in app._remote_asset_plan_list({"remote_session": admin_token})["plans"]} >= {
        saved["plan_id"], uploaded["plan_id"]
    }


def _client_and_accounts(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("viewer", "agent", password="viewer-pass-1")
    return TestClient(create_app(root)), accounts


def _headers(client, username, password):
    response = client.post(
        "/api/auth/login", json={"account": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


@pytest.mark.parametrize("forbidden", [
    {"environment": {"python": "3.11"}}, {"environments": {}}, {"requirements": ["tool"]},
])
def test_environment_edits_are_rejected_before_save_upload_fetch_and_deploy(tmp_path, forbidden):
    from operon.assets.fetch import fetch_assets
    from operon.libraries import LibraryError, deploy_assets, fetch_library_assets

    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")
    app = _root_app(tmp_path)
    viewer_token = _remote_token(app, "viewer")
    owner_token = _remote_token(app, "owner")
    plan = _plan(tmp_path, "viewer")
    data = tmp_path / "data"
    folder = data / "asset-plans"
    original = {path.name: path.read_bytes() for path in folder.iterdir()}
    bad = {**plan, **forbidden}
    response = client.post("/api/asset-plans/save", headers=viewer, json={"plan": bad})
    assert response.status_code == 422 and "asset_schema_invalid" in response.text, response.text
    for candidate in (bad, {**bad, "plan_id": "f" * 64}):
        with pytest.raises(CLIError) as denied:
            app._remote_asset_plan_save({"remote_session": viewer_token, "plan": candidate})
        assert denied.value.code == "asset_schema_invalid"
    with pytest.raises(CLIError) as denied:
        app._remote_asset_deploy_plan({"remote_session": owner_token, "plan": bad})
    assert denied.value.code == "asset_schema_invalid"
    source = tmp_path / "upload.json"
    source.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(asset_plan.AssetError):
        fetch_assets(bad, tmp_path / "fetch", dry_run=True)
    for action in (deploy_assets, fetch_library_assets):
        with pytest.raises(LibraryError) as rejected:
            action(data, plan=str(source), dry_run=True)
        assert rejected.value.code == "asset_schema_invalid"
    assert not (tmp_path / "fetch").exists()
    assert not (data / "asset-files").exists()
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == original


def test_edit_cannot_reassign_or_drop_referenced_artifacts(tmp_path):
    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")
    plan = asset_plan.finalize_plan({
        "schema": "asset-plan/1", "source": {"type": "library"},
        "created_by": {"username": "viewer"}, "operators": {"join": ["codes@any@1"]},
        "entries": [{"id": "codes", "kind": "resource", "version": "1",
                     "platform": "any", "unpack": "none"}],
    })
    target = asset_plan.publish_plan(tmp_path / "data", plan)
    before = target.read_bytes()
    for change in ({"operators": {}}, {"operators": {"other": ["codes@any@1"]}}, {"entries": []}):
        response = client.post("/api/asset-plans/save", headers=viewer, json={"plan": {**plan, **change}})
        assert response.status_code == 422 and target.read_bytes() == before, response.text


def test_local_asset_plan_save_recomputes_digest_and_keeps_creator(tmp_path):
    client, _ = _client_and_accounts(tmp_path)
    viewer = _headers(client, "viewer", "viewer-pass-1")
    original = _plan(tmp_path, "viewer", "a" * 64)
    old_id = original["plan_id"]
    target = tmp_path / "data" / "asset-plans" / (old_id + ".json")
    forged = copy.deepcopy(original)
    forged["source"]["name"] = "renamed-library"
    forged["created_by"] = {"username": "owner", "root_id": "attacker-root"}
    forged["capsule_id"] = "f" * 64
    forged["origin"] = {"kind": "library", "name": "forged-library"}
    forged["created_at"] = "1999-01-01T00:00:00+00:00"

    response = client.post(
        "/api/asset-plans/save", headers=viewer,
        json={"target": "local", "plan": forged},
    )
    assert response.status_code == 200, response.text
    checked = response.json()["plan"]
    assert checked["plan_id"] == old_id
    assert checked["content_sha256"] != old_id
    assert checked["content_sha256"] == asset_plan.validate_plan(checked)["content_sha256"]
    assert checked["source"]["name"] == "renamed-library"
    assert checked["created_by"] == original["created_by"]
    assert checked["capsule_id"] == original["capsule_id"]
    assert checked["created_at"] == original["created_at"]
    assert "origin" not in checked
    assert json.loads(target.read_text(encoding="utf-8")) == checked

    listed = client.get("/api/asset-plans", headers=viewer)
    assert listed.status_code == 200
    assert [row["plan_id"] for row in listed.json()["plans"]] == [checked["plan_id"]]


def test_local_asset_plan_edit_keeps_id_records_digest_and_rejects_forgery(tmp_path):
    client, _ = _client_and_accounts(tmp_path)
    admin = _headers(client, "owner", "owner-pass-1")
    original = _plan(tmp_path, "viewer", "a" * 64)
    old_id = original["plan_id"]
    target = tmp_path / "data" / "asset-plans" / (old_id + ".json")
    readiness = tmp_path / "data" / "asset-plans" / "readiness"
    readiness.mkdir(parents=True)
    (readiness / (old_id + ".json")).write_text("{}", encoding="utf-8")

    changed_id = copy.deepcopy(original)
    changed_id["plan_id"] = "b" * 64
    with pytest.raises(asset_plan.AssetError) as identity_error:
        asset_plan.finalize_plan_edit(changed_id, original)
    assert identity_error.value.code == "asset_plan_id_mismatch"
    (readiness / (old_id + ".plan.json")).write_text("{}", encoding="utf-8")

    # An administrator edits another account's non-resolver plan. The author
    # and the plan's stable name stay the same; only the content digest moves.
    edited = copy.deepcopy(original)
    edited["source"]["name"] = "renamed-library"
    response = client.post(
        "/api/asset-plans/save", headers=admin,
        json={"target": "local", "plan": edited},
    )
    assert response.status_code == 200, response.text
    checked = response.json()["plan"]
    assert checked["plan_id"] == old_id
    assert checked["content_sha256"] != old_id
    assert checked["content_sha256"] == asset_plan.validate_plan(checked)["content_sha256"]
    assert checked["created_by"] == original["created_by"]
    assert checked["created_at"] == original["created_at"]
    assert checked["source"]["name"] == "renamed-library"
    assert json.loads(target.read_text(encoding="utf-8")) == checked
    assert not (readiness / (old_id + ".json")).exists()
    assert not (readiness / (old_id + ".plan.json")).exists()
    rows = client.get("/api/asset-plans", headers=admin).json()["plans"]
    assert [row["plan_id"] for row in rows] == [old_id]

    # A second edit advances the digest again but never the identity. A stale
    # content digest supplied by the caller is derived data and is replaced.
    edited_again = copy.deepcopy(checked)
    edited_again["source"]["name"] = "renamed-library-again"
    edited_again["content_sha256"] = checked["content_sha256"]
    response = client.post(
        "/api/asset-plans/save", headers=admin,
        json={"target": "local", "plan": edited_again},
    )
    assert response.status_code == 200, response.text
    changed = response.json()["plan"]
    assert changed["plan_id"] == old_id
    assert changed["content_sha256"] not in (old_id, checked["content_sha256"])
    assert changed["content_sha256"] == asset_plan.validate_plan(changed)["content_sha256"]
    assert json.loads(target.read_text(encoding="utf-8")) == changed

    # Caller-changed identity is not an edit: with no saved plan at that id the
    # endpoint refuses, leaving the original bytes untouched.
    forged_id = copy.deepcopy(changed)
    forged_id["plan_id"] = "b" * 64
    response = client.post(
        "/api/asset-plans/save", headers=admin,
        json={"target": "local", "plan": forged_id},
    )
    assert response.status_code == 404, response.text
    assert "asset_plan_not_found" in response.text
    assert json.loads(target.read_text(encoding="utf-8")) == changed

    # The persisted digest is checked on load, so tampering outside the API is
    # detected even though the stable id does not change.
    tampered = copy.deepcopy(changed)
    tampered["source"]["name"] = "tampered-with-old-digest"
    with pytest.raises(asset_plan.AssetError) as mismatch:
        asset_plan.validate_plan(tampered)
    assert mismatch.value.code == "asset_plan_id_mismatch"


def test_asset_plan_ownership_is_root_qualified_with_legacy_fallback():
    from operon.assets.saved import visible_to as _asset_plan_visible_to

    foreign = {"created_by": {"username": "viewer", "root_id": "root-b"}}
    assert _asset_plan_visible_to(foreign, "viewer", "agent", root_id="root-b")
    assert not _asset_plan_visible_to(foreign, "viewer", "agent", root_id="root-a")
    assert _asset_plan_visible_to(foreign, "viewer", "owner", root_id="root-a")
    legacy = {"created_by": {"username": "viewer"}}
    assert _asset_plan_visible_to(legacy, "viewer", "agent", root_id="root-a")
    assert not _asset_plan_visible_to(legacy, "other", "agent", root_id="root-a")


def _external():
    return asset_plan.finalize_plan({
        "schema": "asset-plan/1", "source": {"type": "library", "name": "demo"},
        "entries": [], "created_by": {"username": "owner", "root_id": "outside"},
    })


def _upload(client, headers, document):
    return client.post("/api/asset-plans/save", headers=headers, json={"upload": True, "plan": document})


def test_first_upload_serializes_identical_files_and_recovers_after_failed_write(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from operon.assets import saved
    from operon.root_state import root_fingerprint

    client, accounts = _client_and_accounts(tmp_path)
    headers = _headers(client, "viewer", "viewer-pass-1")
    source = _external()
    invalid = {**source, "plan_id": "a" * 64}
    assert _upload(client, headers, invalid).status_code == 422
    assert client.post("/api/plans", headers=headers, json={"document": invalid}).status_code == 422
    assert root_fingerprint(tmp_path) is None
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda _: _upload(client, headers, source), range(4)))
    assert sorted(r.status_code for r in replies) == [200, 409, 409, 409], [r.text for r in replies]
    document, = [r.json()["plan"] for r in replies if r.status_code == 200]
    assert document["created_by"] == {
        "username": "viewer", "root_id": root_fingerprint(tmp_path),
        "account_created_at": accounts.list(only="viewer")[0]["created_at"],
    }
    assert document["plan_id"] != source["plan_id"]
    folder = tmp_path / "data/asset-plans"
    target, = folder.iterdir()
    assert asset_plan.load_plan(target) == document
    before = target.read_bytes(), target.stat().st_mode

    def fail_replace(src, dst):
        assert dst == target
        raise OSError("simulated disk failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(saved.os, "replace", fail_replace)
        with pytest.raises(OSError, match="disk failure"):
            saved.edit_plan(tmp_path / "data", target, document, document)
    assert list(folder.iterdir()) == [target]
    assert (target.read_bytes(), target.stat().st_mode) == before
    edit = {**document, "source": {"type": "library", "name": "changed"}}
    res = _upload(client, headers, edit)
    assert res.status_code == 422 and "asset_plan_id_mismatch" in res.text
    assert target.read_bytes() == before[0]
    updated = client.post("/api/asset-plans/save", headers=headers, json={"plan": edit})
    assert updated.status_code == 200, updated.text
    assert asset_plan.load_plan(target)["source"]["name"] == "changed"
    stale = client.post("/api/asset-plans/save", headers=headers, json={"plan": document})
    assert stale.status_code == 409 and "asset_plan_changed" in stale.text
    assert asset_plan.load_plan(target) == updated.json()["plan"]


def test_existing_id_upload_keeps_author_and_account_recreation_does_not_inherit_plans(tmp_path):
    client, accounts = _client_and_accounts(tmp_path)
    accounts.create("other", "agent", password="other-pass-1")
    owner = _headers(client, "owner", "owner-pass-1")
    viewer = _headers(client, "viewer", "viewer-pass-1")
    other = _headers(client, "other", "other-pass-1")
    app = _root_app(tmp_path)
    old_token = _remote_token(app, "viewer")
    legacy = _plan(tmp_path, "viewer", "d" * 64)
    source = _external()
    original = _upload(client, viewer, source).json()["plan"]
    edited = asset_plan.finalize_plan_edit({
        **original, "created_by": source["created_by"], "source": {"type": "library", "name": "changed"},
    }, original)
    assert _upload(client, other, edited).status_code == 403
    response = _upload(client, owner, edited)
    assert response.status_code == 200, response.text
    result = response.json()["plan"]
    for key in ("created_by", "created_at", "plan_id"):
        assert result[key] == original[key]
    assert result["source"]["name"] == "changed"
    ids = {result["plan_id"], legacy["plan_id"]}
    assert {r["plan_id"] for r in app._remote_asset_plan_list({"remote_session": old_token})["plans"]} == ids
    accounts.delete("viewer")
    accounts.create("viewer", "agent", password="new-viewer-pass")
    assert client.get("/api/asset-plans", headers=viewer).status_code == 401
    with pytest.raises(CLIError):
        app._remote_asset_plan_list({"remote_session": old_token})
    fresh = _headers(client, "viewer", "new-viewer-pass")
    token = _remote_token(app, "viewer")
    assert client.get("/api/asset-plans", headers=fresh).json()["plans"] == []
    assert app._remote_asset_plan_list({"remote_session": token})["plans"] == []
    for doc in (legacy, result):
        assert _upload(client, fresh, doc).status_code == 403
        with pytest.raises(CLIError) as denied:
            app._remote_asset_plan_delete({"remote_session": token, "plan_id": doc["plan_id"]})
        assert denied.value.code == "permission_denied"
    new = _upload(client, fresh, source).json()["plan"]
    assert new["plan_id"] not in ids
    assert new["created_by"]["account_created_at"] != result["created_by"]["account_created_at"]
    assert [row["plan_id"] for row in app._remote_asset_plan_list({"remote_session": token})["plans"]] == [new["plan_id"]]
    path = tmp_path / "data/asset-plans/readiness" / (new["plan_id"] + ".json")
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"{}")
    assert app._remote_asset_plan_delete({"remote_session": token, "plan_id": new["plan_id"]})["removed"] == 1
    assert not path.exists()
    assert {r["plan_id"] for r in client.get("/api/asset-plans", headers=owner).json()["plans"]} == ids


def test_unresolved_plans_are_independent_for_each_account_and_safe_to_list(tmp_path):
    from operon import root_modules
    from operon.assets import resolver
    from operon.assets.index import AssetIndex

    client, accounts = _client_and_accounts(tmp_path)
    accounts.create("other", "agent", password="other-pass-1")
    data = tmp_path / "data"
    requirements = {"schema": "asset-requirements/1", "requirements": [
        {"id": "absent", "kind": "file", "mount": "input", "required": True, "selector": {"sha256": "0" * 64}},
    ]}
    source = resolver.resolve(data, requirements, "viewer")
    first, second = [_upload(client, _headers(client, name, name + "-pass-1"), source).json()["plan"]
                     for name in ("viewer", "other")]
    assert first["plan_id"] != second["plan_id"]
    assert source["content_sha256"] == first["content_sha256"] == second["content_sha256"]
    with pytest.raises(asset_plan.AssetError) as conflict:
        resolver.save_plan(data, {**first, "created_by": second["created_by"]})
    assert conflict.value.code == "asset_plan_exists"
    index = AssetIndex(data / "assets")
    index.register({"kind": "resource", "id": "x", "version": "1", "size": 3},
                   data / "private", "a" * 64, {"link_target": "private"})
    ctx = {"root": tmp_path, "data": data, "account": "viewer", "role": "agent"}
    for kind in ("list", "status"):
        response = root_modules.handle({"module": "asset", "kind": kind}, ctx)
        assert response["status"] == "succeeded", response
        assert response["plans"] == ([first["plan_id"] + ".json"] if kind == "list" else 1)
        assert "private" not in json.dumps(response) and "assets_root" not in response
    admin = {**ctx, "account": "owner", "role": "owner"}
    query = {"module": "asset", "kind": "resolve", "requirements": requirements, "save": True}
    saved = root_modules.handle(query, admin)
    assert saved["code"] == "asset_unresolved", saved
    record, = [row for row in asset_plan.list_plans(data) if row["created_by"]["username"] == "owner"]
    assert record["created_by"]["account_created_at"] == accounts.list(only="owner")[0]["created_at"]
    assert record["created_by"]["root_id"] == first["created_by"]["root_id"]
    assert root_modules.handle(query, admin)["code"] == "asset_unresolved"
    assert len(asset_plan.list_plans(data)) == 3
