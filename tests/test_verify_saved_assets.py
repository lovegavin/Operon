"""Installed bytes and saved selections, per docs/protocol/asset-library.md."""

from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile

import pytest

from operonsi import analysis, mcp_server, root_modules, root_state
from operonsi.accounts import Accounts
from operonsi.assets import blob_store, plan, saved
from operonsi.assets.install import install_plan
from operonsi.assets.materialize import tree_sha256
from operonsi.assets.store import AssetStore
from operonsi.libraries import deploy_assets
from runtime_assets import select_links, stage_runtime
from scripts.build_operator_runtime import SHA256, SIZE
from test_analysis_surfaces import Analyst, analysts
from test_asset_publication import _entry, _plan

RAW = (Path(__file__).parents[1] / "assets/tables/m49-regions.csv").read_bytes()
DIGEST = hashlib.sha256(RAW).hexdigest()
COMMAND = "verify-assets"


@pytest.fixture
def library(analysts, tmp_path):
    alice, bob = analysts
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    account, = accounts.list(only="alice")
    access = saved.PlanAccess(accounts, account, saved.local_identity(tmp_path, data))
    ws = analysis.Workspace(data, account)
    official = ws.asset_plan(access.creator(), names=["table.m49_region"], version="1.4.2")
    original = plan.finalize_plan(select_links(official))
    return alice, bob, accounts, access, original


def ref(doc):
    return {"plan_id": doc["plan_id"], "content_sha256": doc.get("content_sha256", doc["plan_id"])}


def visible(root, username="alice", role="agent"):
    ctx = {"root": root, "data": root / "data", "account": username, "role": role}
    return root_modules.handle({"module": "asset", "kind": "list"}, ctx)["verification_refs"]


def inventory(folder):
    return {str(path.relative_to(folder)): (path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
            for path in folder.rglob("*") if path.is_file()}


def test_recheck_exact_bytes_across_surfaces_and_credentials(library, tmp_path, monkeypatch, record_property):
    alice, bob, accounts, access, doc = library
    data = accounts.data_root
    supplier = Analyst(tmp_path, accounts, alice.client, "Supplier", "admin")
    file = plan.publish_plan(data, doc)
    admin, = accounts.list(only="Supplier")
    own = saved.import_plan(data, doc, saved.PlanAccess(accounts, admin, access.root_id))
    original = inventory(file.parent)
    keys = ref(doc)
    assert keys != ref(own)
    assert visible(tmp_path) == [keys] and visible(tmp_path, "Supplier", "admin") == [ref(own)]
    assert not visible(tmp_path, "bob")
    runtime = {"id": "cpython_3_12_16_x86_64", "kind": "resource", "version": SHA256, "platform": "any"}
    row = {"id": "m49_regions", "kind": "resource", "version": DIGEST, "platform": "any"}
    expected = {**keys, "entry_count": 2, "verified_count": 0,
                "entries": [{**item, "state": "missing"} for item in (runtime, row)]}
    for read in (alice.cli, alice.http):
        assert read(COMMAND, **keys) == expected
    assert alice.mcp("verify_assets", **keys) == expected
    assert supplier.http(COMMAND, **ref(own)) == {**expected, **ref(own)}
    assert not (data / "assets").exists() and not (data / "workspaces").exists()
    for account in (bob, supplier):
        for read, verb in ((account.cli, COMMAND), (account.http, COMMAND), (account.mcp, "verify_assets")):
            read(verb, **keys, error="asset_plan_not_found")

    path = doc["entries"][1]["sources"][0]["path"]
    assert supplier.cli("stage-file", path=path, csv=RAW.decode(), sha256=DIGEST)["created"]
    stage_runtime(Accounts.workspace_directory(data, "Supplier"))
    assert alice.http(COMMAND, **keys) == expected  # a workspace source is not installed
    deploy_assets(data, plan=str(plan.plan_path(data, own["plan_id"])), account=admin)
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "uninstalled")
    assert not supplier.http("assets")["files"]
    seen = inventory(data / "assets")
    verified_runtime = {**runtime, "state": "verified", "artifact_type": "file", "bytes": SIZE, "sha256": SHA256}
    good = {**expected, "verified_count": 2, "entries": [verified_runtime,
        {**row, "state": "verified", "artifact_type": "file", "bytes": len(RAW), "sha256": DIGEST}]}
    for actor, pair in ((alice, keys), (supplier, ref(own))):
        assert (actor.cli(COMMAND, **pair) == actor.http(COMMAND, **pair)
                == actor.mcp("verify_assets", **pair) == {**good, **pair})
    assert inventory(data / "assets") == seen
    source = Accounts.workspace_directory(data, "Supplier") / path
    source.write_bytes(b"!" + RAW[1:])
    damaged = {**expected, "verified_count": 1, "entries": [verified_runtime, {**row, "state": "changed"}]}
    assert alice.http(COMMAND, **keys) == alice.mcp("verify_assets", **keys) == damaged
    assert source.read_bytes() != RAW
    source.write_bytes(RAW)
    assert alice.http(COMMAND, **keys) == good
    assert inventory(file.parent) == original
    assert not alice.cli("list")["capsules"]
    assert str(tmp_path) not in str(good) and "Supplier" not in str(good) and path not in str(good)
    record_property("verification", json.dumps([expected, good, damaged, good]))


@pytest.mark.parametrize("scope", ["@analysis", "@results", "analysis.*", "analysis.v*", "asset.*",
                                   "analysis.assets", "analysis.verify-assets", "*"])
def test_verification_needs_explicit_scope(library, tmp_path, scope):
    _, _, accounts, _, doc = library
    plan.publish_plan(accounts.data_root, doc)
    issued = accounts.issue_mcp_key("alice", scope=scope)
    key = issued["key"]
    names = {spec.name for spec in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
    allowed = scope in ("analysis.verify-assets", "*")
    assert ("analysis__verify_assets" in names) == allowed
    result = mcp_server.dispatch_tool(tmp_path, key, "analysis.verify-assets", ref(doc))
    if not allowed:
        assert result["error"]["code"] == "scope_denied"
    else:
        assert result["entries"][0]["state"] == "missing"
        if scope != "*":
            assert names == {"analysis__verify_assets"}


def test_client_gets_the_exact_current_pair_and_original_state(library, tmp_path):
    alice, _, accounts, access, source = library
    data = accounts.data_root
    doc = saved.import_plan(data, source, access)
    selected = deepcopy(doc)
    selected["entries"][1]["sources"][0]["path"] = "业务材料/大区.csv"
    edited = saved.save_plan(data, selected, access)
    pair, = visible(tmp_path)
    assert pair == ref(edited) and pair["content_sha256"] != pair["plan_id"]
    issued = accounts.issue_mcp_key("alice", scope="asset.list,analysis.verify-assets")
    key = issued["key"]
    tools = {t.name: t for t in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
    listing = tools["asset__list"].description
    verification = tools["analysis__verify_assets"]
    assert "verification_refs" in listing and "content_sha256" in listing and "plan_id" in listing
    for name in pair:
        assert "verification_refs" in verification.input_schema["properties"][name]["description"]
    assert "entries[].state" in verification.description
    assert "Omit kind and version unless requested" in verification.description
    assert "Only state=verified" in verification.description
    sha = pair["content_sha256"]
    typo = "a" if sha[26] != "a" else "b"
    wrong = {**pair, "content_sha256": sha[:26] + typo + sha[27:]}
    result = mcp_server.dispatch_tool(tmp_path, key, "analysis.verify-assets", wrong)
    assert result["error"]["code"] == "asset_plan_changed" and "entries" not in result
    correct = mcp_server.dispatch_tool(tmp_path, key, "analysis.verify-assets", pair)
    assert correct == alice.cli(COMMAND, **pair)
    assert [item["version"] for item in correct["entries"]] == [SHA256, DIGEST]
    for item in correct["entries"]:
        assert item["state"] == "missing" and item["kind"] == "resource"
        assert "bytes" not in item and "sha256" not in item


def test_edited_declaration_requires_current_content_and_current_owner(library, tmp_path):
    alice, _, accounts, access, source = library
    data = accounts.data_root
    original = saved.import_plan(data, source, access)
    old = ref(original)
    changed = deepcopy(original)
    changed["entries"][1]["sources"][0]["path"] = "业务材料/大区.csv"
    updated = saved.save_plan(data, changed, access)
    current = ref(updated)
    assert old["plan_id"] == current["plan_id"] and old["content_sha256"] != current["content_sha256"]
    assert visible(tmp_path) == [current]
    alice.http(COMMAND, **old, error="asset_plan_changed")
    assert alice.cli(COMMAND, **current)["entries"][0]["state"] == "missing"
    accounts.delete("alice")
    replacement = Analyst(tmp_path, accounts, alice.client, "alice")
    assert not visible(tmp_path)
    replacement.http(COMMAND, **current, error="asset_plan_not_found")
    replacement.mcp("verify_assets", **current, error="asset_plan_not_found")
    assert not visible(tmp_path, "owner", "owner")


@pytest.mark.parametrize("event", ["edit", "delete", "logout", "revoke", "disable", "other-root"])
def test_changes_during_read_never_release_the_old_report(library, tmp_path, monkeypatch, event):
    alice, _, accounts, access, doc = library
    data = accounts.data_root
    plan.publish_plan(data, doc)
    key = accounts.issue_mcp_key("alice", scope="analysis.verify-assets")
    previous = blob_store.supply
    changed = []

    def change(*args, **kwargs):
        if args[1]["sha256"] != DIGEST:
            return previous(*args, **kwargs)
        changed.append(event)
        if event == "edit":
            updated = deepcopy(doc)
            updated["entries"][1]["sources"][0]["path"] = "updated.csv"
            saved.save_plan(data, updated, access)
        elif event == "delete":
            saved.delete_plan(data, doc["plan_id"], access)
        elif event == "logout":
            accounts.logout(alice.token)
        elif event == "revoke":
            accounts.revoke_mcp_key(key["key_id"])
        elif event == "disable":
            accounts.disable("alice")
        elif event == "other-root":
            monkeypatch.setattr(root_state, "root_fingerprint", lambda root: "root:" + "b" * 32)
        return previous(*args, **kwargs)

    monkeypatch.setattr(blob_store, "supply", change)
    if event == "revoke":
        result = mcp_server.dispatch_tool(tmp_path, key["key"], "analysis.verify-assets", ref(doc))
        assert result["error"]["code"] == "unauthorized" and "entries" not in result
    else:
        reply = alice.client.post("/api/execute", headers={"Authorization": "Bearer " + alice.token},
                                  json={"command": "analysis.verify-assets", "args": ref(doc)})
        assert reply.status_code in (200, 401, 403)
        body = reply.json()
        assert not body.get("ok") and not body.get("result")
        assert "m49_regions" not in str(body)
    assert changed == [event]


@pytest.mark.parametrize("value", ["../../plan.json", "a" * 16, "asp1_" + "b" * 32, "z" * 64, "A" * 64])
@pytest.mark.parametrize("field", ["plan_id", "content_sha256"])
def test_only_exact_saved_references_can_be_selected(library, value, field):
    alice, _, accounts, _, doc = library
    plan.publish_plan(accounts.data_root, doc)
    args = {**ref(doc), field: value}
    failure = alice.http(COMMAND, **args, error="invalid_argument")
    assert value not in str(failure)
    assert not (accounts.data_root / "assets").exists()


@pytest.mark.parametrize("mode", ["duplicate", "link", "directory", "damaged", "other-root"])
def test_reads_only_unambiguous_intact_local_plan_files(library, tmp_path, mode):
    from test_analysis_sync_recovery import directory_link

    alice, _, accounts, _, doc = library
    data = accounts.data_root
    if mode == "other-root":
        doc = plan.finalize_plan({**doc, "created_by": {**doc["created_by"], "root_id": "root:" + "e" * 32}})
    target = plan.publish_plan(data, doc)
    if mode == "duplicate":
        copy = data / "plans" / (doc["plan_id"] + ".json")
        copy.parent.mkdir(exist_ok=True)
        copy.write_bytes(target.read_bytes())
    elif mode == "link":
        os.link(target, tmp_path / "alias.json")
    elif mode == "directory":
        parent = target.parent
        parent.rename(tmp_path / "outside")
        directory_link(parent, tmp_path / "outside")
    elif mode == "damaged":
        target.chmod(0o600)
        target.write_bytes(target.read_bytes().replace(b"m49_regions", b"broken_file"))
    error = "asset_plan_not_found" if mode == "other-root" else "asset_plan_invalid"
    result = alice.http(COMMAND, **ref(doc), error=error)
    assert str(tmp_path) not in str(result) and "broken_file" not in str(result)
    assert not (data / "assets").exists()


def test_empty_selection_and_absent_root_identity_do_not_initialize_storage(analysts, tmp_path):
    alice, _ = analysts
    data = tmp_path / "data"
    assert root_state.root_fingerprint(tmp_path) is None
    doc = plan.finalize_plan({"schema": "asset-plan", "created_by": "alice",
                              "source": {"type": "library", "name": "tables"}, "entries": []})
    plan.publish_plan(data, doc)
    assert alice.cli(COMMAND, **ref(doc)) == {**ref(doc), "entries": [], "entry_count": 0, "verified_count": 0}
    assert root_state.root_fingerprint(tmp_path) is None
    assert not (data / "assets").exists()


def test_distinguish_each_platform_and_installed_tree_from_zip(library, tmp_path, record_property):
    alice, _, accounts, access, _ = library
    data = accounts.data_root
    store = AssetStore(data / "assets")
    entries = []
    for platform in ("win-x64", "linux-x64", "darwin-arm64", "any"):
        entry, = _plan(tmp_path / platform, "rows", platform.encode())["entries"]
        entries.append({**entry, "platform": platform})
    raw = b"city,amount\nA,3\n"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zip_file:
        zip_file.writestr("members/region.csv", raw)
    zipped = tmp_path / "ref.zip"
    zipped.write_bytes(archive.getvalue())
    entries.append({**_entry("bundle", archive.getvalue()), "unpack": "zip",
                    "sources": [{"kind": "local", "path": str(zipped)}]})
    doc = plan.finalize_plan({"schema": "asset-plan", "source": {"type": "library", "name": "labels"},
                              "created_by": access.creator(), "entries": entries})
    plan.publish_plan(data, doc)
    before = alice.cli(COMMAND, **ref(doc))
    assert before["entry_count"] == 5 and not before["verified_count"]
    assert {e["state"] for e in before["entries"]} == {"missing"}
    assert not store.root.exists()
    install_plan(doc, store.root, mode="copy")
    zipped.unlink()
    initial = inventory(store.root)
    checked = alice.http(COMMAND, **ref(doc))
    assert checked == alice.mcp("verify_assets", **ref(doc))
    assert checked["entry_count"] == checked["verified_count"] == 5
    assert inventory(store.root) == initial
    assert str(tmp_path) not in str(checked)
    for expected, row in zip(entries[:-1], checked["entries"][:-1], strict=True):
        assert row["id"] == "rows" and row["platform"] == expected["platform"]
        assert row["state"] == "verified" and row["artifact_type"] == "file"
        assert row["sha256"] == expected["sha256"] and row["bytes"] == expected["size"]
    tree = checked["entries"][-1]
    assert tree["state"] == "verified" and tree["artifact_type"] == "tree"
    assert tree["bytes"] == len(raw) and tree["sha256"] == tree_sha256(store.entry_path(entries[-1]))
    assert tree["recorded_source_sha256"] == entries[-1]["sha256"] != tree["sha256"]
    assert tree["recorded_source_bytes"] == len(archive.getvalue())
    for path in [store.entry_path(entries[1]), store.entry_path(entries[-1]) / "members/region.csv"]:
        path.chmod(0o600)
        path.write_bytes(b"X" * path.stat().st_size)
    changed = alice.cli(COMMAND, **ref(doc))
    assert changed["verified_count"] == 3
    assert [r["state"] for r in changed["entries"]] == ["verified", "changed", "verified", "verified", "changed"]
    assert all("sha256" not in r and "bytes" not in r for r in changed["entries"] if r["state"] == "changed")
    record_property("platforms", json.dumps([before, checked, changed]))


def test_missing_digest_does_not_convert_index_agreement_to_verified(library, tmp_path):
    alice, _, accounts, access, _ = library
    data = accounts.data_root
    entry, = _plan(tmp_path, "rows", RAW)["entries"]
    store = AssetStore(data / "assets")
    install_plan(_plan(tmp_path, "rows", RAW), store.root, mode="copy")
    for row in [entry, *entry["sources"]]:
        row.pop("sha256")
    doc = plan.finalize_plan({"schema": "asset-plan", "source": {"type": "library", "name": "labels"},
                              "created_by": access.creator(), "entries": [entry]})
    plan.publish_plan(data, doc)
    result = alice.cli(COMMAND, **ref(doc))
    assert result["verified_count"] == 0
    assert result["entries"][0]["state"] == "unconfirmed"
    assert result["entries"][0]["sha256"] == DIGEST


@pytest.mark.parametrize("case", ["bad-file", "changed-index", "removed-index", "unreadable-index",
                                  "other-platform", "moved-file", "reused-location"])
def test_cannot_report_success_on_changed_or_ambiguous_installation(library, tmp_path, monkeypatch, case):
    from operonsi.assets import integrity

    alice, _, accounts, access, _ = library
    store = AssetStore(accounts.data_root / "assets")
    source = _plan(tmp_path, "labels", RAW)
    doc = plan.finalize_plan({**source, "created_by": access.creator()})
    plan.publish_plan(accounts.data_root, doc)
    install_plan(doc, store.root, mode="copy")
    entry, = doc["entries"]
    target = store.entry_path(entry)
    index = store.index.path
    records = store.load_index()
    record, = records["entries"].values()
    if case == "unreadable-index":
        index.write_bytes(b"{")
    elif case == "other-platform":
        record["platform"] = "win-x64"
        store.index.save(records)
    elif case == "reused-location":
        records["entries"]["resource:second:1:any"] = {**record, "id": "second"}
        store.index.save(records)
    else:
        original = integrity._measure_file

        def changed(path):
            measured = original(path)
            if case == "removed-index":
                index.unlink()
            elif case == "changed-index":
                record["sha256"] = "b" * 64
                store.index.save(records)
            else:
                target.chmod(0o600)
                if case == "moved-file":
                    target.rename(tmp_path / "moved")
                target.write_bytes(b"!" + RAW[1:])
            return measured

        monkeypatch.setattr(integrity, "_measure_file", changed)
    checked = alice.http(COMMAND, **ref(doc))
    assert checked["verified_count"] == 0
    row, = checked["entries"]
    assert row["state"] in {"unavailable", "changed", "mismatch"}
    assert set(row) == {"kind", "id", "version", "platform", "state"}


@pytest.mark.parametrize("pinned", [True, False])
def test_file_set_verifies_every_member_and_requires_all_digests(library, tmp_path, pinned):
    alice, _, accounts, access, _ = library
    store = AssetStore(accounts.data_root / "assets")
    source = _plan(tmp_path / "inputs", "labels", RAW, files=True)
    install_plan(source, store.root, mode="copy", file_set=True)
    if not pinned:
        source["entries"][0]["sources"][1].pop("sha256")
    doc = plan.finalize_plan({**source, "created_by": access.creator()})
    plan.publish_plan(accounts.data_root, doc)
    checked = alice.http(COMMAND, **ref(doc))
    assert checked["verified_count"] == int(pinned)
    row, = checked["entries"]
    assert row["artifact_type"] == "tree" and row["bytes"] == len(RAW) + len(b"side")
    assert row["state"] == ("verified" if pinned else "unconfirmed")
    assert "recorded_source_sha256" not in row
    item = store.entry_path(doc["entries"][0]) / "rows-1.csv"
    item.chmod(0o600)
    item.write_bytes(b"xxxx")
    assert alice.cli(COMMAND, **ref(doc))["entries"][0]["state"] == "changed"


@pytest.mark.parametrize("change", ["content", "registration"])
def test_blob_recheck_includes_the_registered_file_after_supply(library, monkeypatch, change):
    alice, _, accounts, access, doc = library
    data = accounts.data_root
    plan.publish_plan(data, doc)
    actor, = accounts.list(only="owner")
    own = saved.import_plan(data, doc, saved.PlanAccess(accounts, actor, access.root_id))
    file = plan.plan_path(data, own["plan_id"])
    path = data / "workspaces/owner" / own["entries"][1]["sources"][0]["path"]
    stage_runtime(path.parent)
    path.write_bytes(RAW)
    deploy_assets(data, plan=str(file), account=actor)
    verify = blob_store.supply

    def changed(*args, **kwargs):
        size = verify(*args, **kwargs)
        if args[1]["sha256"] != DIGEST:
            return size
        if change == "content":
            path.write_bytes(b"!" + RAW[1:])
        else:
            (data / "assets/store.json").unlink()
        return size

    monkeypatch.setattr(blob_store, "supply", changed)
    result = alice.cli(COMMAND, **ref(doc))
    runtime, regions = result["entries"]
    assert result["verified_count"] == int(change == "content")
    assert runtime["state"] == ("verified" if change == "content" else "unavailable")
    assert regions["state"] in {"unavailable", "changed"}
    assert "bytes" not in regions and "sha256" not in regions
