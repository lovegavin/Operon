"""Server-side link selections under docs/protocol/{asset-plan,identity}.md."""

from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from operonsi import analysis, root_modules
from operonsi.accounts import Accounts, DEPLOY_ASSETS
from operonsi.assets import AssetError, blob_store, library_files, local_files, plan, saved
from operonsi.libraries import deploy_assets
from operonsi.receipts import ReceiptStore
from runtime_assets import select_links, stage_runtime
from scripts.build_operator_runtime import SHA256
from test_deployment_requests import approve, submit
from test_stage_table_file import DIGEST, RAW
from test_web_tasks import _wait
from test_workspace_materials import site


@pytest.fixture
def external(site, tmp_path, monkeypatch):
    accounts, _, register = site
    actor, auth = register("curator")
    data = accounts.data_root
    workspace = analysis.Workspace(data, actor)
    from operonsi.file_browse import workspace_root
    folder = workspace_root(workspace) / "共享文件"
    folder.mkdir(mode=0o700, parents=True)
    source = folder / "地区 表.csv"
    source.write_bytes(RAW)
    access = os.access
    def allow(enabled):
        monkeypatch.setattr(os, "access", lambda path, mode, *a, **kw:
                            False if not enabled and Path(path).parent == folder else access(path, mode, *a, **kw))
    return actor, workspace, auth, source, allow


def _requirements(workspace):
    original = workspace._requirements(None)
    item, = [item for item in original["requirements"] if item["id"] == "m49_regions"]
    return {**original, "requirements": [item]}


def _bind(workspace, source):
    return local_files.link_plan(workspace.data, workspace.username, _requirements(workspace), {DIGEST: str(source)},
                                 created_at=workspace.created_at, workspace=workspace)


def _link(workspace, binding):
    return local_files.link(workspace.data, workspace.username, _requirements(workspace), binding,
                            workspace=workspace)


@pytest.fixture
def selection(site, external):
    accounts, _, _ = site
    actor, workspace, _, source, _ = external
    data = accounts.data_root
    access = saved.PlanAccess(accounts, actor, saved.local_identity(data.parent, data))
    original = workspace.asset_plan(access.creator(), names=["table.m49_region"], version="1.4.2")
    original = saved.import_plan(data, original, access)
    edited = select_links(original)
    edited["entries"][1]["sources"][0]["path"] = str(source)
    return access, original, edited


def test_absolute_source_approved_and_deployed_alongside_relative_runtime(site, external, selection, record_property):
    accounts, client, _ = site
    actor, _, auth, source, _ = external
    data = accounts.data_root
    _, original, edited = selection
    response = client.post("/api/asset-plans/save", headers=auth, json={"plan": edited, "target": "local"})
    selected = response.raise_for_status().json()["plan"]
    assert selected["plan_id"] == original["plan_id"] and selected["content_sha256"] != selected["plan_id"]
    for entry, initial in zip(selected["entries"], original["entries"], strict=True):
        assert entry["sources"][1:] == initial["sources"]
    assert selected["entries"][1]["sources"][0]["path"] == str(source)
    staged = client.post("/api/plans", headers=auth, json={"document": selected}).raise_for_status().json()
    path = Path(staged["path"])
    runtime = stage_runtime(path.parent.parent)
    assert not (runtime.parent / source.name).exists()
    dry = deploy_assets(data, plan=str(path), account=actor, dry_run=True)
    assert not dry["installed"] and dry["network_downloads"] == 0
    assert not (data / "assets/blobs").exists()
    ref = {"plan_id": selected["plan_id"], "content_sha256": selected["content_sha256"]}
    request = {"command": DEPLOY_ASSETS, "args": {"plan": str(path)}, "request_id": "c" * 32, "plan_ref": ref}
    job = submit(client, auth, approve(site, request, auth))
    result = _wait(client, auth, job["task_id"], timeout=30)
    assert result["state"] == "succeeded", result.get("error")
    assert result["result"]["network_downloads"] == 0
    assert {r["sha256"] for r in result["result"]["installed"]} == {SHA256, DIGEST}
    assert runtime.samefile(data / "assets/blobs" / SHA256)
    assert source.samefile(data / "assets/blobs" / DIGEST)
    receipt = ReceiptStore(data).get(result["receipt_id"])
    assert receipt["plan_sha256"] == selected["content_sha256"] and str(source) not in str(receipt)
    registry = (data / "assets/store.json").read_text(encoding="utf-8")
    assert "origin_note" not in registry and source.name not in registry
    for name, role in (("owner", "owner"), ("curator", "admin")):
        context = {"data": data, "root": data.parent, "account": name, "role": role}
        listing = root_modules.handle({"module": "asset", "kind": "list"}, context)
        assert {item["sha256"] for item in listing["store"]} == {SHA256, DIGEST}
        assert source.name not in str(listing) and "origin_note" not in str(listing["store"])
        assert (selected["plan_id"] in str(listing)) == (name == "curator")
    assert plan.load_plan(path) == selected
    again = deploy_assets(data, plan=str(path), account=actor)
    assert not again["installed"] and {item["sha256"] for item in again["skipped"]} == {SHA256, DIGEST}
    assert client.post("/api/plans", headers=auth, json={"document": selected}).is_success
    record_property("server_link", json.dumps(dict(plan=ref, files=receipt["artifacts"], status=result["state"],
                                                   network_downloads=result["result"]["network_downloads"],
                                                   absolute_source=True, relative_runtime=True)))


def test_workspace_link_checks_current_account_and_preserves_receipt_privacy(site, external):
    accounts = site[0]
    _, workspace, _, source, _ = external
    runtime = stage_runtime(Accounts.workspace_directory(workspace.data, workspace.username))
    sources = json.dumps({DIGEST: str(source), SHA256: runtime.name})
    reader = analysis.Workspace(workspace.data, accounts.create("reader", "agent")["account"])
    with pytest.raises(analysis.AnalysisError) as denied:
        reader.link(sources)
    assert denied.value.code == "forbidden"
    assert not (workspace.data / "assets/blobs").exists()
    receipt = workspace.link(sources)
    assert {r["sha256"] for r in receipt["files"]} == {SHA256, DIGEST}
    assert str(source) not in str(receipt)
    assert source.samefile(workspace.data / "assets/blobs" / DIGEST)
    assert workspace.link(sources) == receipt and source.stat().st_nlink == 2


@pytest.mark.parametrize("change", ["revoked", "missing", "other_link", "directory"])
def test_denied_new_link_cannot_replace_import_or_stage_a_plan(site, external, selection, change):
    _, client, _ = site
    _, workspace, auth, source, allow = external
    _, original, edited = selection
    saved_path = plan.plan_path(workspace.data, original["plan_id"])
    before = saved_path.read_bytes()
    if change == "revoked":
        allow(False)
    elif change == "missing":
        source.unlink()
    elif change == "other_link":
        os.link(source, source.with_suffix(".alias"))
    else:
        source.unlink()
        source.mkdir()
    incoming = plan.finalize_plan(edited)
    for url, body in [("/api/asset-plans/save", {"plan": edited}),
                      ("/api/asset-plans/save", {"plan": incoming, "upload": True}),
                      ("/api/plans", {"document": incoming})]:
        result = client.post(url, headers=auth, json=body)
        assert result.is_client_error and result.json()["error"]["code"] == "asset_path_denied", result.text
        assert str(source) not in result.text
    assert saved_path.read_bytes() == before
    assert list(saved_path.parent.glob("*.json")) == [saved_path]
    assert not (workspace.data / "assets/blobs").exists()


def test_unchanged_link_is_preserved_but_replacement_and_deployment_recheck_access(external, selection):
    actor, workspace, _, source, allow = external
    access, _, edited = selection
    data = workspace.data
    replacement = source.with_name("new.csv")
    replacement.write_bytes(RAW)
    selected = saved.save_plan(data, edited, access)
    allow(False)
    assert saved.save_plan(data, selected, access) == selected
    updated = deepcopy(selected)
    updated["entries"][1]["sources"][0]["path"] = str(replacement)
    with pytest.raises(AssetError, match="asset_path_denied"):
        saved.save_plan(data, updated, access)
    assert plan.load_plan(plan.plan_path(data, selected["plan_id"])) == selected
    stage_runtime(Accounts.workspace_directory(data, actor["username"]))
    options = dict(dry_run=False, max_bytes=None, budget_bytes=None)
    with pytest.raises(AssetError, match="asset_path_denied"):
        local_files.deploy_selection(data, actor, selected, **options)
    assert not (data / "assets/blobs").exists()
    allow(True)
    restored = saved.save_plan(data, updated, access)
    assert len(local_files.deploy_selection(data, actor, restored, **options)["installed"]) == 2
    assert replacement.samefile(data / "assets/blobs" / DIGEST) and source.stat().st_nlink == 1


@pytest.mark.parametrize("case", ["wrong_author", "disabled", "recreated", "other_root"])
def test_save_rechecks_current_account_instead_of_using_document_author(site, external, selection, case):
    accounts, _, register = site
    actor, workspace, _, source, _ = external
    access, _, edited = selection
    if case == "wrong_author":
        other, _ = register("other")
        current = analysis.Workspace(workspace.data, other)
        target = Accounts.workspace_directory(current.data, current.username)
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        (target / source.name).write_bytes(RAW)
        edited["entries"][1]["sources"][0]["path"] = str(target / source.name)
        edited["created_by"] = saved.PlanAccess(accounts, other, access.root_id).creator()
    elif case == "disabled":
        accounts.disable(actor["username"])
    elif case == "other_root":
        access.root = workspace.data.parent / "other-root"
    else:
        accounts.delete(actor["username"])
        register(actor["username"])
    with pytest.raises(AssetError, match="asset_path_denied"):
        saved.save_plan(workspace.data, edited, access)


@pytest.mark.parametrize("change", ["revoked", "different_account", "changed_file", "other_workspace"])
def test_publication_rechecks_source_authority_and_digest(site, external, change):
    _, workspace, _, source, allow = external
    data = workspace.data
    if change == "other_workspace":
        other = site[0].create("other", "agent")["account"]
        path = Accounts.workspace_directory(data, other["username"]) / source.name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(RAW)
        with pytest.raises(AssetError, match="asset_path_denied"):
            _bind(workspace, path)
    else:
        binding = _bind(workspace, source)
        if change == "revoked":
            allow(False)
        elif change == "changed_file":
            source.write_bytes(b"!" * len(RAW))
        else:
            owner, = site[0].list(only="owner")
            workspace = analysis.Workspace(data, owner)
        with pytest.raises(AssetError) as error:
            _link(workspace, binding)
        assert error.value.code == {"revoked": "asset_path_denied", "different_account": "asset_plan_invalid",
                                    "changed_file": "asset_mismatch"}[change]
    assert not (data / "assets/blobs").exists()


def test_visible_selection_cannot_be_reused_as_a_published_source(external):
    _, workspace, _, source, _ = external
    item, = _requirements(workspace)["requirements"]
    entry = local_files._entry(item, str(source))
    with pytest.raises(AssetError, match="asset_path_denied"):
        library_files.validate_sources(item, entry, frozen=True)
    operators = analysis._table_assets(workspace.data, ["table.m49_region"], "1.4.2")
    sources = {item["id"]: {"sources": entry["sources"]}}
    with pytest.raises(AssetError, match="asset_path_denied"):
        local_files.selection_body(operators, frozen=False, library={"name": "tables", "version": "1.4.2"},
                                    sources=sources)
    with pytest.raises(AssetError, match="asset_path_denied"):
        local_files.selection_body(operators, frozen=True, sources=sources)


def test_across_volumes_never_copies_an_external_link(external, record_property):
    peer = os.environ.get("OPERONSI_TEST_SECOND_VOLUME")
    if not peer:
        pytest.skip("a second writable test volume is required")
    _, workspace, _, _, _ = external
    with TemporaryDirectory(dir=peer, prefix="operonsi-asset-") as folder:
        source = Path(folder) / "view.csv"
        source.write_bytes(RAW)
        assert source.stat().st_dev != workspace.data.stat().st_dev
        with pytest.raises(AssetError) as rejected:
            _bind(workspace, source)
        assert rejected.value.code == "asset_path_denied"
        assert str(source) not in rejected.value.message
        assert source.stat().st_nlink == 1 and source.read_bytes() == RAW
        assert not (workspace.data / "assets/blobs" / DIGEST).exists()
        assert not (workspace.data / "assets/store.json").exists()
        record_property("cross_volume", json.dumps({"different_devices": True, "error": rejected.value.code,
                                                     "sha256": DIGEST, "copied": False}))


@pytest.mark.parametrize("location", ["external", "workspace", "relative"])
def test_parent_change_at_hardlink_is_blocked_or_rolls_back_publication(external, monkeypatch, location):
    _, workspace, _, source, _ = external
    if location != "external":
        base = Accounts.workspace_directory(workspace.data, workspace.username, created_at=workspace.created_at)
        source = base / "files" / source.name
        source.parent.mkdir(parents=True)
        source.write_bytes(RAW)
    binding = _bind(workspace, source.relative_to(base).as_posix() if location == "relative" else source)
    real_link = os.link
    events = []

    def move_parent(name, target, **options):
        events.append(Path(name).name)
        if os.name == "nt":
            with pytest.raises(PermissionError):
                source.parent.rename(source.parent.with_name("prior"))
            return real_link(name, target, **options)
        assert options.get("src_dir_fd") is not None
        source.parent.rename(source.parent.with_name("prior"))
        source.parent.mkdir()
        source.write_bytes(RAW)
        return real_link(name, target, **options)

    monkeypatch.setattr(blob_store.os, "link", move_parent)
    if os.name == "nt":
        _link(workspace, binding)
        assert events == [source.name]
        assert source.samefile(workspace.data / "assets/blobs" / DIGEST)
        return
    with pytest.raises(AssetError, match="asset_path_denied"):
        _link(workspace, binding)
    assert events == [source.name]
    assert not (workspace.data / "assets/store.json").exists()
    assert not (workspace.data / "assets/blobs" / DIGEST).exists()
