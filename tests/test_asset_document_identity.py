"""Asset selection has one fixed contract under docs/protocol/README.md and asset-plan.md."""

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from operonsi.assets import AssetError, inspection, manifest, plan, requirements
from operonsi.assets.canonical import canonical_bytes
from operonsi.assets.install import install_plan
from src.web.v0 import create_app
from test_asset_resolver_plan_v0 import _accounts, _headers, _resource_plan


def _archived(document):
    frozen = {k: v for k, v in document.items() if k not in ("created_at", "content_sha256", "plan_id")}
    frozen["schema"] = "asset-plan/1"
    return {**frozen, "plan_id": hashlib.sha256(canonical_bytes(frozen)).hexdigest(),
            "created_at": document["created_at"]}


def test_operator_implementation_and_resource_versions_do_not_choose_the_contract(tmp_path):
    source = tmp_path / "rates.csv"
    source.write_bytes(b"id,total\nA,123\n")
    doc = _resource_plan(source)
    assert doc["entries"][0]["version"] == "1"
    assert doc["schema"] == "asset-plan"
    assert manifest.SCHEMA_ID == "asset-manifest"
    assert requirements.empty() == {"schema": "asset-requirements", "requirements": []}
    with pytest.raises(AssetError):
        requirements.validate({"schema": "asset-requirements/1", "requirements": []})


@pytest.mark.parametrize("marker", ["asset-plan/1", "asset-plan/2", "operonsi.asset-plan/1", None])
def test_payload_cannot_select_a_protocol(tmp_path, marker):
    source = tmp_path / "local.csv"
    source.write_bytes(b"1,2\n")
    doc = {**_resource_plan(source), "schema": marker}
    with pytest.raises(AssetError):
        plan.finalize_plan(doc)
    assert not (tmp_path / "asset-plans").exists()


@pytest.mark.parametrize("where", ["body", "source", "entry", "origin"])
@pytest.mark.parametrize("field", ["protocol_version", "schema_version", "protocol"])
def test_version_requests_do_not_survive_resealing(tmp_path, field, where):
    source = tmp_path / "rates.csv"
    source.write_bytes(b"id,total\nA,123\n")
    doc = _resource_plan(source)
    target = {"body": doc, "source": doc["source"], "entry": doc["entries"][0],
              "origin": doc["entries"][0]["sources"][0]}[where]
    target[field] = "1"
    with pytest.raises(AssetError):
        plan.finalize_plan(doc)


@pytest.mark.parametrize("edited", [True, False])
def test_old_saved_body_is_inspectable_but_never_used_for_new_work(tmp_path, edited, record_property):
    _accounts(tmp_path)
    data = tmp_path / "data"
    source = tmp_path / "local.csv"
    source.write_bytes(b"1,2\n")
    new = _resource_plan(source)
    old = _archived({**new, "created_by": {"username": "alice"}})
    if edited:
        old.update(content_sha256=old["plan_id"], plan_id="f" * 64)
    directory = data / "asset-plans"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (old["plan_id"] + ".json")
    original = json.dumps(old).encode()
    path.write_bytes(original)
    assert plan.load_any_plan(path) == old
    assert inspection.saved_inventory(data) == ([old], False)
    for fn, args in [(plan.finalize_plan, (old,)), (plan.load_plan, (path,)),
                     (plan.finalize_plan_edit, (new, old)), (plan.publish_plan, (data, old)),
                     (plan.resolve_plan, (data, old["plan_id"])), (install_plan, (old, data / "assets")),
                     (plan.remove_plan, (data, old["plan_id"]))]:
        with pytest.raises(AssetError) as error:
            fn(*args)
        assert error.value.code == "asset_plan_read_only"
    with TestClient(create_app(tmp_path)) as client:
        owner = _headers(client, "owner", "owner-pass-1")
        other = _headers(client, "bob", "bob-pass-1")
        assert client.get("/api/asset-plans", headers=other).raise_for_status().json()["plans"] == []
        row, = client.get("/api/asset-plans", headers=owner).raise_for_status().json()["plans"]
        assert row["plan_id"] == old["plan_id"] and not row["can_manage"]
        for route, payload in (("/api/asset-plans/save", {"plan": old, "upload": True}),
                               ("/api/asset-plans/delete", {"plan_id": old["plan_id"]}),
                               ("/api/plans", {"document": old})):
            denied = client.post(route, headers=owner, json=payload)
            assert denied.status_code == 409 and denied.json()["error"]["code"] == "asset_plan_read_only"
    assert path.read_bytes() == original and not (data / "assets").exists()
    assert plan.validate_plan(new) == new
    record_property("saved_file", json.dumps({"sha256": hashlib.sha256(original).hexdigest(),
                                              "unchanged": True, "current": new["schema"], "edited": edited}))
    old["entries"][0]["size"] += 1
    path.write_text(json.dumps(old))
    assert inspection.saved_inventory(data) == ([], True)


def test_archived_library_plan_protects_registered_files_and_is_excluded_from_supply(tmp_path, record_property):
    from operonsi.assets import blob_store
    from operonsi.libraries import LibraryError, deploy_assets
    from operonsi.libraries.installer import fetch_library_assets, fetch_status, verify_library_assets
    from operonsi.root_cli import CLIError
    from test_asset_resolver_plan_v0 import _root_app
    from test_library_supply_routes import _invoke

    _accounts(tmp_path)
    data = tmp_path / "data"
    src = tmp_path / "rates.csv"
    src.write_bytes(b"id,total\nA,123\n")
    sha = blob_store.add_asset(data, str(src))["sha256"]
    old = _archived({**_resource_plan(src), "created_by": {"username": "alice"}})
    path = data / "asset-plans" / (old["plan_id"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(old).encode()
    path.write_bytes(raw)
    assert blob_store.referencing_files(data, sha) == [str(path)]
    with pytest.raises(blob_store.BlobStoreError) as blocked:
        blob_store.remove_asset(data, sha)
    assert blocked.value.code == "asset_in_use"
    assert _invoke(tmp_path, "login", "--user", "owner", "--password-stdin", stdin="owner-pass-1\n")["logged_in"]
    view = _invoke(tmp_path, "asset", "list", "--plans")["receipt"]["detail"]
    assert view["plans"] == [path.name] and view["verification_refs"] == view["library_plans"] == []
    app = _root_app(tmp_path)
    session = app.accounts.issue_remote_session("owner")["session_token"]
    rows = app._remote_asset_plan_list({"remote_session": session})["plans"]
    assert [row["plan_id"] for row in rows] == [old["plan_id"]]
    refused = []
    for action in (deploy_assets, fetch_library_assets, verify_library_assets, fetch_status):
        with pytest.raises(LibraryError) as denied:
            action(data, plan=str(path))
        assert denied.value.code == "asset_plan_read_only"
        refused.append(action.__name__)
    for method, args in ((app._remote_asset_plan_save, {"plan": old}),
                         (app._remote_asset_plan_delete, {"plan_id": old["plan_id"]}),
                         (app._remote_asset_deploy_plan, {"plan": old})):
        with pytest.raises(CLIError) as denied:
            method({"remote_session": session, **args})
        assert denied.value.code == "asset_plan_read_only"
        refused.append(method.__name__)
    assert path.read_bytes() == raw and (data / "assets" / "blobs" / sha).read_bytes() == src.read_bytes()
    record_property("archived_selection", json.dumps({"blocked": refused, "asset": sha, "id": old["plan_id"],
                    "file": hashlib.sha256(raw).hexdigest(), "verification_refs": view["verification_refs"]}))


def test_workspace_upload_distinguishes_unrelated_materials_and_asset_payloads(tmp_path):
    _accounts(tmp_path)
    source = tmp_path / "input.csv"
    source.write_bytes(b"a,b\n")
    current = _resource_plan(source)
    with TestClient(create_app(tmp_path)) as client:
        owner = _headers(client, "owner", "owner-pass-1")
        for schema in ("asset-plan/2", "operonsi.asset-plan/1"):
            doc = {**current, "schema": schema}
            result = client.post("/api/plans", headers=owner, json={"document": doc})
            assert result.status_code == 422 and result.json()["error"]["code"] == "asset_schema_invalid"
        assert client.get("/api/plans", headers=owner).json()["plans"] == []
        for doc in ({"schema": "other", "requirements_sha256": "a" * 64}, current):
            result = client.post("/api/plans", headers=owner, json={"document": doc})
            assert result.status_code == 201, result.text


@pytest.mark.parametrize("schema", ["asset-plan/1", "asset-plan/2", "operonsi.asset-plan/1"])
def test_no_download_or_replacement_from_noncurrent_asset_headers(tmp_path, schema):
    from operonsi.assets import fetch
    from test_assets_union import _library

    root = _library(tmp_path)
    plan.sync_operator_plans(root)
    union = plan.write_library_plan(root)
    path = root / "asset-plan.json"
    original = json.dumps({**_archived(union["plan"]), "schema": schema}).encode()
    path.write_bytes(original)
    with pytest.raises(AssetError):
        fetch.fetch_assets(json.loads(original), tmp_path / "downloads", dry_run=True)
    with pytest.raises(AssetError):
        plan.write_library_plan(root)
    assert not (tmp_path / "downloads").exists() and path.read_bytes() == original
    operator = root / "seed" / "src" / "steps" / "acf.asset-plan.json"
    stored = json.dumps({**_archived(plan.load_plan(operator)), "schema": schema}).encode()
    operator.write_bytes(stored)
    with pytest.raises(AssetError):
        plan.build_library_plan(root)
    with pytest.raises(AssetError):
        plan.sync_operator_plans(root)
    assert operator.read_bytes() == stored and path.read_bytes() == original


@pytest.mark.parametrize("contents", [b"null", b"{}", b'{"schema":"asset-plan/1","schema":"asset-plan"}'])
def test_operator_sync_does_not_replace_invalid_saved_metadata(tmp_path, contents):
    from test_assets_union import _library

    root = _library(tmp_path)
    plan.sync_operator_plans(root)
    path = root / "seed" / "src" / "steps" / "acf.asset-plan.json"
    path.write_bytes(contents)
    with pytest.raises(AssetError):
        plan.sync_operator_plans(root)
    assert path.read_bytes() == contents
