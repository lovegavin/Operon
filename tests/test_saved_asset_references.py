"""Saved file requirements and actual library contents, docs/protocol/asset-library.md."""

import hashlib
import json
import os

import pytest

from operonsi import analysis, root_modules
from operonsi.assets import blob_store, plan, saved
from operonsi.libraries import deploy_assets
from test_asset_file_selection import NAME, SOURCE, selection
from test_stage_table_file import RAW, DIGEST


def _supply(data, owner, path):
    source = data / "workspaces" / owner["username"] / SOURCE.name
    source.parent.mkdir(parents=True, exist_ok=True)
    if not source.exists():
        source.write_bytes(RAW)
    deployed = deploy_assets(data, plan=str(path), account=owner)
    assert deployed["bytes_installed"] == len(RAW) and deployed["network_downloads"] == 0
    blob = data / "assets/blobs" / DIGEST
    assert source.samefile(blob)
    return source, blob


def _assert_held(data, paths, blob, source):
    before = (data / "assets/store.json").read_bytes()
    entry, = blob_store.list_assets(data)
    assert entry["ref_count"] == len(paths) and not entry.get("references_incomplete")
    assert set(blob_store.referencing_files(data, DIGEST)) == {str(path) for path in paths}
    with pytest.raises(blob_store.BlobStoreError) as held:
        blob_store.remove_asset(data, DIGEST)
    assert held.value.code == "asset_in_use" and str(data) not in held.value.message
    assert blob.samefile(source) and source.read_bytes() == RAW and (data / "assets/store.json").read_bytes() == before


@pytest.mark.parametrize("origin", ["published", "imported", "earlier"])
def test_each_saved_selection_counts_once_until_the_last_is_deleted(selection, origin, record_property):
    data, owner, workspace, access, document = selection
    if origin == "published":
        first = plan.publish_plan(data, document)
    else:
        saved.import_plan(data, document, access)
        first = plan.plan_path(data, document["plan_id"])
        if origin == "earlier":
            old = data / plan.PLAN_DIR / first.name
            old.parent.mkdir()
            first.rename(old)
            first = old
    source, blob = _supply(data, owner, first)
    _assert_held(data, [first], blob, source)
    group = workspace.asset_plan(access.creator(), version="1.3.0", names=[NAME, "table.group"])
    second = plan.publish_plan(data, group)
    other = plan.load_plan(first)
    other["entries"][0]["sources"][0]["path"] = "改后/同一件.csv"
    changed = saved.save_plan(data, other, access)
    assert changed["plan_id"] == document["plan_id"] != changed["content_sha256"]
    _assert_held(data, [first, second], blob, source)
    assert saved.delete_plan(data, changed["plan_id"], access) == 1
    _assert_held(data, [second], blob, source)
    assert plan.remove_plan(data, group["plan_id"])
    assert blob_store.list_assets(data)[0]["ref_count"] == 0
    result = blob_store.remove_asset(data, DIGEST)
    assert result["removed_blob"] and not result["forced"] and not result["references_at_removal"]
    assert source.read_bytes() == RAW and not blob.exists()
    record_property("hold_" + origin, json.dumps({"counts": [1, 2, 1, 0], "sha256": DIGEST,
                                                   "retained_source": True, "removed": result["removed"]}))


def test_plan_and_capsule_each_retain_the_asset_after_library_removal(selection, monkeypatch, record_property):
    data, owner, workspace, access, document = selection
    first = plan.publish_plan(data, document)
    source, blob = _supply(data, owner, first)
    example = analysis.discover(library_id="tables", library_version="1.3.0", operator_id=NAME)["example"]
    revision = workspace.save(json.dumps(example["graph"]))["revision"]
    capsule = workspace.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    path = workspace.capsules / capsule / "plan.json"
    initial = path.read_bytes()
    frozen = workspace.asset_plan(access.creator(), capsule=capsule)
    second = plan.publish_plan(data, frozen)
    monkeypatch.setattr(analysis, "TABLES", data / "absent")
    _assert_held(data, [path, first, second], blob, source)
    assert saved.delete_plan(data, document["plan_id"], access) == 1
    _assert_held(data, [path, second], blob, source)
    ready = workspace.run(capsule)
    removed = blob_store.remove_asset(data, DIGEST, force=True)
    assert removed["forced"] and set(removed["references_at_removal"]) == {str(second), str(path)}
    assert not blob.exists() and source.read_bytes() == RAW and second.is_file()
    with pytest.raises(analysis.AnalysisError) as failure:
        workspace.run(capsule)
    assert failure.value.code == "environment_failed" and failure.value.details["failed_step"] is None
    assert workspace.result(capsule, ready["run_id"]) == ready
    assert _supply(data, owner, second) == (source, blob)
    _assert_held(data, [path, second], blob, source)
    assert saved.delete_plan(data, frozen["plan_id"], access) == 1
    _assert_held(data, [path], blob, source)
    replay = workspace.run(capsule)
    assert ready["run_id"] != replay["run_id"] and replay["result"] == ready["result"]
    assert initial == path.read_bytes() and not list((workspace.base / "cache").iterdir())
    record_property("held_replay", json.dumps({"counts": [3, 2, 2, 1], "result": ready["result_sha256"],
                    "plan": hashlib.sha256(initial).hexdigest(), "run": ready["run_id"],
                    "failed": failure.value.details["run_id"], "replay": replay["run_id"]}))


@pytest.mark.parametrize("problem", ["truncated", "duplicate", "directory", "alias", "folder-link"])
def test_unknown_references_are_distinct_from_zero(selection, tmp_path, problem):
    from test_analysis_sync_recovery import directory_link

    data, owner, _, _, doc = selection
    held = plan.publish_plan(data, doc)
    source, blob = _supply(data, owner, held)
    if problem == "truncated":
        held.chmod(0o600)
        held.write_bytes(b'{"private":"never-show-this-7709"')
    elif problem == "duplicate":
        extra = data / plan.PLAN_DIR / held.name
        extra.parent.mkdir()
        extra.write_bytes(held.read_bytes())
    elif problem == "directory":
        held.rename(tmp_path / "intact")
        held.mkdir()
    elif problem == "alias":
        os.link(held, tmp_path / "other.json")
    else:
        held.parent.rename(tmp_path / "other")
        directory_link(held.parent, tmp_path / "other")
    before = (data / "assets/store.json").read_bytes()
    entry, = blob_store.list_assets(data)
    assert entry["ref_count"] is None and entry["references_incomplete"] is True
    with pytest.raises(blob_store.BlobStoreError) as denial:
        blob_store.remove_asset(data, DIGEST)
    assert denial.value.code == "asset_references_incomplete"
    assert "never-show-this-7709" not in str(denial.value) and str(data) not in str(denial.value)
    assert blob.samefile(source) and (data / "assets/store.json").read_bytes() == before
    result = blob_store.remove_asset(data, DIGEST, force=True)
    assert result["forced"] and result["references_incomplete"] and not blob.exists()
    assert source.read_bytes() == RAW


def test_only_administrators_see_global_reference_counts(selection):
    data, owner, _, _, document = selection
    target = plan.publish_plan(data, document)
    _supply(data, owner, target)

    def read(username, role):
        return root_modules.handle({"module": "asset", "kind": "list"},
                                   {"root": data.parent, "data": data, "account": username, "role": role})

    for row in [read("owner", "owner"), read("owner", "admin")]:
        assert row["store"][0]["ref_count"] == 1
    agent = read("alice", "agent")
    assert len(agent["verification_refs"]) == 1
    assert agent["store"][0]["sha256"] == DIGEST
    assert not {"ref_count", "references_incomplete", "origin_note"} & set(agent["store"][0])
    assert str(data.parent) not in str(agent)


def test_prior_observations_are_ignored_and_admin_lists_scan_only_once(selection, monkeypatch):
    from operonsi.assets import inspection

    data, owner, _, _, document = selection
    anchor = plan.publish_plan(data, document)
    source, blob = _supply(data, owner, anchor)
    other = data.parent / "other.csv"
    other.write_bytes(b"example\n")
    another = blob_store.add_asset(data, str(other))
    store = data / "assets/store.json"
    raw = json.loads(store.read_bytes())
    for record in raw["assets"]:
        record.update(ref_count=999, references_incomplete=True)
    store.write_text(json.dumps(raw), encoding="utf-8")
    before = store.read_bytes()
    reads = []
    read = inspection._read

    def record_read(path, parent):
        if path == anchor:
            reads.append(path)
        return read(path, parent)

    monkeypatch.setattr(inspection, "_read", record_read)
    without = blob_store.list_assets(data, include_references=False)
    assert not reads and not any({"ref_count", "references_incomplete"} & row.keys() for row in without)
    current = blob_store.list_assets(data)
    assert reads == [anchor]
    assert {row["sha256"]: row["ref_count"] for row in current} == {DIGEST: 1, another["sha256"]: 0}
    assert not any("references_incomplete" in row for row in current)
    assert store.read_bytes() == before and blob.samefile(source)
    assert blob_store.remove_asset(data, another["sha256"])["removed"]
    assert source.read_bytes() == RAW and other.read_bytes() == b"example\n"


def test_raw_csv_and_paths_are_not_asset_requirements(selection):
    data, owner, workspace, access, doc = selection
    first = plan.publish_plan(data, doc)
    source, blob = _supply(data, owner, first)
    assert saved.delete_plan(data, doc["plan_id"], access) == 1
    example = analysis.discover(library_id="tables", library_version="1.3.0", operator_id="table.group")["example"]
    revision = workspace.save(json.dumps(example["graph"]))["revision"]
    inputs = {name: "team,score\n" + DIGEST + ",2\n" for name in example["graph"]["inputs"]}
    capsule = workspace.build(revision, json.dumps(inputs))["capsule_id"]
    path = workspace.capsules / capsule / "plan.json"
    assert DIGEST.encode() in path.read_bytes()
    item = {"id": "unrelated", "version": "1", "kind": "resource", "platform": "any",
            "unpack": "none", "sources": [{"type": "local", "path": DIGEST}]}
    other = plan.finalize_plan({"schema": plan.SCHEMA_ID, "source": {"type": "operator", "operator": "demo"},
                                "entries": [item]})
    published = plan.publish_plan(data, other)
    assert DIGEST.encode() in published.read_bytes()
    assert blob_store.list_assets(data)[0]["ref_count"] == 0
    assert blob_store.remove_asset(data, DIGEST)["removed"]
    assert source.read_bytes() == RAW and not blob.exists()


@pytest.mark.parametrize("problem", ["truncated", "no-file", "changed-declaration", "renamed", "linked", "foreign"])
def test_incomplete_frozen_references_do_not_count_as_zero(selection, tmp_path, problem):
    from test_analysis_sync_recovery import directory_link

    data, owner, workspace, access, document = selection
    first = plan.publish_plan(data, document)
    source, blob = _supply(data, owner, first)
    assert saved.delete_plan(data, document["plan_id"], access) == 1
    example = analysis.discover(library_id="tables", library_version="1.3.0", operator_id=NAME)["example"]
    revision = workspace.save(json.dumps(example["graph"]))["revision"]
    capsule = workspace.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    path = workspace.capsules / capsule / "plan.json"
    content = path.read_bytes()
    if problem == "linked":
        path.parent.rename(tmp_path / "other")
        directory_link(path.parent, tmp_path / "other")
    elif problem == "renamed":
        path.parent.rename(path.parent.with_name("cap_" + "a" * 64))
    elif problem == "foreign":
        workspace.base.rename(tmp_path / "other")
        directory_link(workspace.base, tmp_path / "other")
    elif problem == "no-file":
        path.unlink()
    elif problem == "truncated":
        path.write_bytes(content[:150])
    else:
        value = json.loads(content)
        for name, text in value["files"].items():
            if name.endswith("operator.json"):
                value["files"][name] = text.replace(DIGEST, "0" * 64)
        path.write_text(json.dumps(value), encoding="utf-8")
    assert blob_store.list_assets(data)[0].get("references_incomplete") is True
    with pytest.raises(blob_store.BlobStoreError) as err:
        blob_store.remove_asset(data, DIGEST)
    assert err.value.code == "asset_references_incomplete" and blob.samefile(source)


@pytest.mark.parametrize("publication", ["plan", "capsule"])
def test_removal_waits_for_pending_publication(selection, monkeypatch, publication):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    data, owner, workspace, access, document = selection
    first = plan.publish_plan(data, document)
    source, blob = _supply(data, owner, first)
    assert saved.delete_plan(data, document["plan_id"], access) == 1
    entered, release, deleting = Event(), Event(), Event()
    if publication == "capsule":
        module, name = analysis, "_publish"
        example = analysis.discover(library_id="tables", library_version="1.3.0", operator_id=NAME)["example"]
        revision = workspace.save(json.dumps(example["graph"]))["revision"]

        def publish():
            return workspace.build(revision, json.dumps(example["inputs"]))
    else:
        module, name = saved, "_write"

        def publish():
            return saved.import_plan(data, document, access)

    original = getattr(module, name)

    def block(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)

    def remove():
        deleting.set()
        try:
            return blob_store.remove_asset(data, DIGEST)
        except blob_store.BlobStoreError as err:
            return err.code

    monkeypatch.setattr(module, name, block)
    with ThreadPoolExecutor(max_workers=2) as pool:
        writer = pool.submit(publish)
        try:
            assert entered.wait(6)
            reader = pool.submit(remove)
            assert deleting.wait(6)
            with pytest.raises(TimeoutError):
                reader.result(timeout=.25)
        finally:
            release.set()
        assert writer.result(timeout=6)
        assert reader.result(timeout=6) == "asset_in_use"
    assert blob.samefile(source) and blob_store.list_assets(data)[0]["ref_count"] == 1


@pytest.mark.parametrize("command", ["asset.list", "asset.status"])
def test_revoked_mcp_session_gets_no_inventory_after_a_long_read(selection, tmp_path, monkeypatch, command):
    from operonsi import mcp_server
    from operonsi.accounts import Accounts

    data, owner, _, _, document = selection
    target = plan.publish_plan(data, document)
    _supply(data, owner, target)
    accounts = Accounts(data, tmp_path / "secrets")
    key = accounts.issue_mcp_key("owner", scope=command)
    read = mcp_server._run_cli
    completed = []

    def change_account(*args, **kwargs):
        reply = read(*args, **kwargs)
        completed.append(reply["receipt"]["detail"]["status"])
        accounts.revoke_mcp_key(key["key_id"])
        return reply

    monkeypatch.setattr(mcp_server, "_run_cli", change_account)
    result = mcp_server.dispatch_tool(tmp_path, key["key"], command, {})
    assert completed == ["succeeded"]
    assert result["error"]["code"] == "unauthorized" and "receipt" not in result
    assert DIGEST not in str(result) and document["plan_id"] not in str(result)


def test_asset_list_and_removal_keep_filesystem_paths_local(selection, tmp_path):
    from operonsi import mcp_server
    from operonsi.accounts import Accounts
    from operonsi.assets.index import AssetIndex

    data, owner, _, _, document = selection
    target = plan.publish_plan(data, document)
    source, blob = _supply(data, owner, target)
    index = AssetIndex(data / "assets")
    index.register({"kind": "resource", "id": "table", "version": "1", "platform": "any",
                    "sha256": "a" * 64, "size": 1},
                   data / "assets" / "resources" / "nondisclosed-path-370", "b" * 64, {"mode": "copy"})
    accounts = Accounts(data, tmp_path / "secrets")
    key = accounts.issue_mcp_key("owner", scope="asset.list,asset.remove")
    try:
        records = mcp_server.dispatch_tool(tmp_path, key["key"], "asset.list", {})
        row, = records["receipt"]["detail"]["materialized"]
        assert row["id"] == "table" and row["sha256"] == "a" * 64 and "path" not in row
        assert str(tmp_path) not in str(records) and "nondisclosed-path-370" not in str(records)
        removed = mcp_server.dispatch_tool(tmp_path, key["key"], "asset.remove", {"sha256": DIGEST, "force": True})
        report = removed["receipt"]["detail"]
        assert report["forced"] and report["removed_blob"] and report["ref_count"] == 1
        assert "references_at_removal" not in report and str(tmp_path) not in str(removed)
        assert not blob.exists() and source.read_bytes() == RAW and target.exists()
    finally:
        accounts.revoke_mcp_key(key["key_id"])


def test_capsule_reference_check_only_reads_declarations(selection, monkeypatch):
    from operonsi.capsules import frozen, interpreter

    data, owner, workspace, access, doc = selection
    saved_path = plan.publish_plan(data, doc)
    source, blob = _supply(data, owner, saved_path)
    example = analysis.discover(library_id="tables", library_version="1.3.0", operator_id=NAME)["example"]
    revision = workspace.save(json.dumps(example["graph"]))["revision"]
    capsule = workspace.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    assert saved.delete_plan(data, doc["plan_id"], access) == 1
    for module, name in [(analysis, "_catalog"), (frozen, "_check_source"), (interpreter, "_run")]:
        monkeypatch.setattr(module, name, lambda *a, **k: pytest.fail("unexpected operator lookup or execution"))
    _assert_held(data, [workspace.capsules / capsule / "plan.json"], blob, source)
