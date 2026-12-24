"""Stage a declared reference before linking under docs/protocol/asset-library.md."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
from threading import Barrier

import pytest

from operon import analysis, analysis_files, mcp_server
from operon.accounts import Accounts
from test_analysis_surfaces import Analyst, analysts
from test_workspace_materials import site

SOURCE = Path(__file__).parents[1] / "assets/tables/m49-regions.csv"
RAW = SOURCE.read_bytes()
DIGEST = hashlib.sha256(RAW).hexdigest()
PATH = "基础数据/大区.csv"
FIELDS = {"path": PATH, "sha256": DIGEST, "csv": RAW.decode()}
RECEIPT = {"path": PATH, "sha256": DIGEST, "bytes": len(RAW)}


def test_staging_keeps_analyst_inputs_assets_and_approval_separate(analysts, tmp_path, monkeypatch):
    alice, _ = analysts
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    supplier = Analyst(tmp_path, accounts, alice.client, "Supplier", "admin")
    file, = alice.http("assets")["files"]
    assert file["selector"]["sha256"] == DIGEST and not file["verified"]
    alice.cli("stage-file", error="forbidden", **FIELDS)
    alice.mcp("stage_file", error="permission_denied", **FIELDS)
    reply = alice.client.post("/api/execute", headers={"Authorization": "Bearer " + alice.token},
                              json={"command": "analysis.stage-file", "args": FIELDS})
    assert reply.status_code == 403
    assert not (data / "workspaces").exists()
    assert supplier.http("stage-file", **FIELDS) == {**RECEIPT, "created": True}
    folder = Accounts.workspace_directory(data, "Supplier")
    assert folder.parent.name == ".accounts"
    path = folder / PATH
    before = path.stat().st_mtime_ns
    assert path.read_bytes() == RAW and not path.samefile(SOURCE)
    assert supplier.mcp("stage_file", **FIELDS) == {**RECEIPT, "created": False}
    assert supplier.cli("stage-file", **FIELDS) == {**RECEIPT, "created": False}
    assert path.stat().st_mtime_ns == before
    assert supplier.http("files") == {"directories": [], "files": []}
    assert alice.cli("assets")["files"] == [file]
    assert not (data / "assets/blobs").exists()
    assert supplier.cli("list") == {"graphs": [], "capsules": []}
    example = supplier.cli("discover", name="table.m49_region")["example"]
    revision = supplier.cli("save", graph=json.dumps(example["graph"]))["revision"]
    capsule = supplier.cli("build", revision=revision, inputs=json.dumps(example["inputs"]))["capsule_id"]
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "uninstalled")
    assert not supplier.cli("assets")["files"]
    assert supplier.http("stage-file", **FIELDS) == {**RECEIPT, "created": False}
    links = supplier.http("link", sources=json.dumps({DIGEST: PATH}), capsule=capsule)
    assert links["files"][0]["sha256"] == DIGEST
    assert path.samefile(data / "assets/blobs" / DIGEST)
    assert supplier.cli("assets", capsule=capsule)["files"][0]["verified"]
    assert supplier.http("stage-file", **FIELDS) == {**RECEIPT, "created": False}
    assert path.stat().st_mtime_ns == before
    result = supplier.mcp("run", capsule=capsule)
    assert [(row["group"], row["sum"]) for row in result["result"]["groups"]] == [("Africa", 4), ("Asia", 4)]


def post(client, headers, **changed):
    return client.post("/api/execute", headers=headers, json={
        "command": "analysis.stage-file", "args": {**FIELDS, **changed},
    })


@pytest.mark.parametrize("changed", [
    {"sha256": "0" * 64}, {"csv": RAW.decode().replace("Asia", "ASIA")},
    {"csv": RAW.decode().replace("\n", "\r\n")}, {"csv": "x" * 69},
    {"csv": "my,private\ndata,text\n", "sha256": hashlib.sha256(b"my,private\ndata,text\n").hexdigest()},
])
def test_only_exact_published_bytes_may_be_staged(site, changed):
    accounts, client, register = site
    _, headers = register()
    reply = post(client, headers, **changed).raise_for_status().json()
    assert not reply["ok"] and reply["error"]["code"] == "asset_mismatch"
    assert "private" not in str(reply)
    assert not (accounts.data_root / "workspaces").exists()
    assert not (accounts.data_root / "assets/blobs").exists()
    for path in accounts.data_root.rglob("*"):
        if path.is_file():
            assert b"my,private" not in path.read_bytes()


@pytest.mark.parametrize("value", ["../a.csv", "x/../a.csv", "a//b.csv", "C:/source.csv", "/a.csv",
                                   "a.csv:more", "dir/b.txt", "nul.csv", "x\\y.csv", "d/" * 1024 + "b.csv"])
def test_staging_rejects_nonlocal_or_invalid_paths(site, value):
    accounts, client, register = site
    _, headers = register()
    reply = post(client, headers, path=value).raise_for_status().json()
    assert not reply["ok"] and reply["error"]["code"] == "invalid_argument"
    assert not (accounts.data_root / "workspaces").exists()


@pytest.mark.parametrize("conflict", ["other", "sized", "parent", "link", "folder", "hardlink"])
def test_staging_never_replaces_an_entry_or_follows_links(site, conflict, tmp_path):
    from test_analysis_sync_recovery import directory_link

    accounts, client, register = site
    _, headers = register()
    path = accounts.data_root / "workspaces/alice" / PATH
    outside = tmp_path / "outside"
    outside.mkdir()
    source = outside / "other.csv"
    source.write_bytes(RAW)
    if conflict == "parent":
        path.parent.parent.mkdir(parents=True)
        directory_link(path.parent, outside)
    else:
        path.parent.mkdir(parents=True)
        if conflict == "folder":
            path.mkdir()
        elif conflict == "link":
            directory_link(path, outside)
        elif conflict == "hardlink":
            os.link(source, path)
        elif conflict == "sized":
            path.write_bytes(b"!" + RAW[1:])
        else:
            path.write_bytes(b"other")
    original = path.read_bytes() if path.is_file() else None
    reply = post(client, headers).raise_for_status().json()
    assert not reply["ok"] and reply["error"]["code"] == "asset_source_conflict"
    assert str(tmp_path) not in str(reply)
    assert not (accounts.data_root / "assets/blobs").exists()
    if original is not None:
        assert path.read_bytes() == original
    assert source.read_bytes() == RAW and list(outside.iterdir()) == [source]


def test_same_named_replacement_cannot_inherit_staged_files(site):
    accounts, client, register = site
    _, headers = register()
    first = post(client, headers).raise_for_status().json()["result"]
    assert first == {**RECEIPT, "created": True}
    original = Accounts.workspace_directory(accounts.data_root, "alice") / PATH
    accounts.delete("alice")
    _, next_headers = register()
    assert post(client, headers).status_code == 401
    assert post(client, next_headers).raise_for_status().json()["result"] == first
    rebuilt = Accounts.workspace_directory(accounts.data_root, "alice") / PATH
    assert not original.samefile(rebuilt) and original.read_bytes() == rebuilt.read_bytes() == RAW


@pytest.mark.parametrize("scope", ["@analysis", "@results", "analysis.*", "analysis.s*", "analysis.link",
                                   "analysis.import-csv", "analysis.stage-file", "*"])
def test_stage_file_is_an_independent_administrator_permission(site, tmp_path, scope):
    accounts, _, register = site
    register()
    key = accounts.issue_mcp_key("alice", scope=scope)["key"]
    tools = {spec.name for spec in mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))}
    allowed = scope in ("*", "analysis.stage-file")
    assert ("analysis__stage_file" in tools) == allowed
    if not allowed:
        result = mcp_server.dispatch_tool(tmp_path, key, "analysis.stage-file", FIELDS)
        assert result["error"]["code"] == "scope_denied"
        assert not (accounts.data_root / "workspaces").exists()
    if scope == "analysis.stage-file":
        assert tools == {"analysis__stage_file"}


def test_concurrent_staging_reuses_a_single_completed_file(site, record_property):
    from operon.table_data import stage

    accounts, _, register = site
    account, _ = register("BuildAdmin")
    target = Accounts.workspace_directory(accounts.data_root, "BuildAdmin") / PATH
    barrier = Barrier(6, timeout=10)

    def save(_):
        ws = analysis.Workspace(accounts.data_root, account)
        barrier.wait()
        return stage(ws, **FIELDS, authorize=lambda: None)

    with ThreadPoolExecutor(max_workers=6) as workers:
        results = list(workers.map(save, range(6)))
    assert results.count({**RECEIPT, "created": True}) == 1
    assert results.count({**RECEIPT, "created": False}) == 5
    assert list(target.parent.iterdir()) == [target] and target.read_bytes() == RAW
    assert target.stat().st_nlink == 1 and not (accounts.data_root / "assets/blobs").exists()
    record_property("concurrent_preparation", json.dumps({**RECEIPT, "created": 1, "reused": 5}))


@pytest.mark.parametrize("event", ["logout", "disable", "recreate"])
def test_administrator_must_still_be_signed_in_at_publication(site, monkeypatch, event):
    accounts, client, register = site
    _, headers = register()
    original = analysis_files._write_staged
    called = []

    def change_account(*args, **kwargs):
        result = original(*args, **kwargs)
        if event == "logout":
            accounts.logout(headers["Authorization"].split()[1])
        elif event == "recreate":
            accounts.delete("alice")
            accounts.create("alice", "admin")
        else:
            accounts.disable("alice")
        called.append(event)
        return result

    monkeypatch.setattr(analysis_files, "_write_staged", change_account)
    reply = post(client, headers)
    assert called == [event]
    assert reply.status_code == 401 or not reply.raise_for_status().json()["ok"]
    assert not [p for p in (accounts.data_root / "workspaces").rglob("*") if p.is_file()]


def test_staging_reads_back_the_published_bytes_and_keeps_edits(site, monkeypatch):
    accounts, client, register = site
    _, headers = register()
    original = analysis_files._publish_csv

    def changed(*args, **kwargs):
        original(*args, **kwargs)
        (accounts.data_root / "workspaces/alice" / PATH).write_bytes(b"!" + RAW[1:])

    monkeypatch.setattr(analysis_files, "_publish_csv", changed)
    reply = post(client, headers).raise_for_status().json()
    assert not reply["ok"] and reply["error"]["code"] == "asset_source_conflict"
    assert (accounts.data_root / "workspaces/alice" / PATH).read_bytes() == b"!" + RAW[1:]
    assert not (accounts.data_root / "assets/blobs").exists()


def test_staging_cli_stdin_preserves_line_endings_and_stops_at_the_declared_limit(site, tmp_path):
    from operon import root_cli

    accounts, _, register = site
    _, headers = register()
    command = ["--root", str(tmp_path), "--json", "--token", headers["Authorization"].split()[1],
               "analysis", "stage-file", "--path", PATH, "--sha256", DIGEST, "--csv-stdin"]
    for raw in [b"\xff", RAW + b" " * 10000, RAW.replace(b"\n", b"\r\n"), RAW]:
        stream = io.BytesIO(raw)
        out, err = io.StringIO(), io.StringIO()
        status = root_cli.main(command, stdin=stream, stdout=out, stderr=err)
        assert (status == 0) == (raw == RAW)
        assert stream.tell() <= len(RAW) + 1
        if not status:
            assert json.loads(out.getvalue()) == {**RECEIPT, "created": True}
        else:
            assert json.loads(err.getvalue())["error"]["code"] == "asset_mismatch"
            assert not (accounts.data_root / "workspaces").exists()


def test_disk_full_is_reported_without_leaving_a_partial_reference(site, monkeypatch):
    import errno

    accounts, client, register = site
    _, headers = register()

    def disk_full(stream, temp, content):
        stream.write(content[:10])
        raise OSError(errno.ENOSPC, "simulated full volume")

    with monkeypatch.context() as patch:
        patch.setattr(analysis_files, "_write_staged", disk_full)
        reply = post(client, headers).raise_for_status().json()
        assert not reply["ok"] and reply["error"]["code"] == "asset_disk_full"
    assert not [p for p in (accounts.data_root / "workspaces").rglob("*") if p.is_file()]
    assert post(client, headers).raise_for_status().json()["result"] == {**RECEIPT, "created": True}
