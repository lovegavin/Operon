"""Verify personal workspace input bindings under docs/protocol/{capsule,capsule-run}.md."""

import hashlib
import json
import os

import pytest

from operonsi import analysis, analysis_files, analysis_queue, file_browse
from operonsi.accounts import Accounts
from operonsi.capsules import exchange, frozen
from test_analysis_files import COST, MARK, SALES, put, save
from test_analysis_queue import local
from test_analysis_surfaces import analysts


@pytest.fixture
def ws(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    return analysis.Workspace(accounts.data_root, accounts.create("alice")["account"], root=tmp_path)


@pytest.fixture
def external(tmp_path_factory):
    source = tmp_path_factory.mktemp("共享数据 2026") / "第 1 组.txt"
    source.write_bytes(SALES)
    return source


def select(workspace, path):
    return analysis_files.inspect_file(workspace, str(path), graph_inputs=True)


def personal(ws):
    return put(ws, "共享数据 2026/第 1 组.csv", SALES)


def address(ws, path):
    return file_browse.public_path(ws, path)


def test_virtual_and_relative_inputs_keep_host_addresses_private(ws):
    external = personal(ws)
    virtual = address(ws, external)
    with pytest.raises(analysis.AnalysisError) as invalid:
        select(ws, external)
    assert invalid.value.code == "permission_denied"
    selected = select(ws, virtual)
    assert selected == {"path": virtual, "bytes": len(SALES), "sha256": hashlib.sha256(SALES).hexdigest()}
    put(ws, "sales.csv", COST)
    put(ws, "cost.csv", COST)
    revision = save(ws, "sales", "cost")
    files = {"sales": selected, "cost": select(ws, "cost.csv")}
    expected = {"sales": SALES.decode(), "cost": COST.decode()}
    embedded = analysis_files.build(ws, revision, files)["capsule_id"]
    local_id = analysis_files.build(ws, revision, files, local_inputs=True)["capsule_id"]
    assert ws._runnable(local_id)[1] == ws._verified(embedded)[1] == expected
    assert json.loads((ws.graphs / "bindings" / local_id).read_bytes()) == {
        "sales": virtual, "cost": "cost.csv"}
    for capsule in (embedded, local_id):
        archive = ws.export_capsule(capsule, format="operonsi")["files"][exchange.NAME]
        plan = exchange.unpack(exchange.decode(archive["content"]))
        assert external.parent.name.encode() not in plan and external.name.encode() not in plan
        if capsule == local_id:
            assert MARK.encode() not in plan
            refs = json.loads(json.loads(plan)["files"][frozen.LOCAL_INPUTS])
            assert refs["inputs"]["sales"] == {k: selected[k] for k in ("bytes", "sha256")}
    other = external.parent / "另一份" / external.name
    other.parent.mkdir()
    other.write_bytes(SALES)
    alternate = {**files, "sales": select(ws, address(ws, other))}
    assert analysis_files.build(ws, revision, alternate)["capsule_id"] == embedded
    assert analysis_files.build(ws, revision, alternate, local_inputs=True)["capsule_id"] != local_id
    external.unlink()
    with pytest.raises(analysis.AnalysisError) as missing:
        ws._runnable(local_id)
    assert missing.value.code == "not_found"
    assert ws.preview(local_id)["local_only"]
    assert ws._runnable(embedded)[1] == expected


def test_virtual_bindings_recheck_access_but_inspection_never_opens_files(ws, monkeypatch):
    external = personal(ws)
    virtual = address(ws, external)
    revision = save(ws, "sales")
    files = {"sales": select(ws, virtual)}
    capsule = analysis_files.build(ws, revision, files, local_inputs=True)["capsule_id"]

    access = os.access
    denied_paths = {str(external), str(file_browse.io_path(external))}
    monkeypatch.setattr(file_browse.os, "access", lambda path, mode, *a, **kw:
                        False if str(path) in denied_paths else access(path, mode, *a, **kw))
    with monkeypatch.context() as patch:
        patch.setattr(file_browse, "pinned_file_parent", lambda *_: pytest.fail("inspection opened an input"))
        assert ws.preview(capsule, expanded=True)["local_only"]
    for action in (lambda: select(ws, virtual), lambda: analysis_files.build(ws, revision, files),
                   lambda: analysis_files.build(ws, revision, files, local_inputs=True)):
        with pytest.raises(analysis.AnalysisError) as denied:
            action()
        assert denied.value.code == "permission_denied"
    for admission_only in (True, False):
        with pytest.raises(analysis.AnalysisError) as unavailable:
            ws._runnable(capsule, admission_only=admission_only)
        assert unavailable.value.code == "input_unavailable"
        assert virtual not in str(unavailable.value)


def test_virtual_bindings_rechecked_at_queue_admission_and_dispatch(local):
    accounts, _, queue, workspace, existing = local
    external = personal(workspace)
    revision = save(workspace, "sales", base=workspace.preview(existing)["revision"])
    files = {"sales": select(workspace, address(workspace, external))}
    capsule = analysis_files.build(workspace, revision, files, local_inputs=True)["capsule_id"]
    first = queue.submit(capsule, "original")
    assert analysis_queue.work_once(accounts)
    assert queue.status(first["run_id"])["state"] == "succeeded"
    queued = queue.submit(capsule, "pending")
    stamp = external.stat()
    external.write_bytes(SALES.replace(b",8,", b",9,"))
    os.utime(external, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert analysis_queue.work_once(accounts)
    assert queue.status(queued["run_id"])["state"] == "failed"
    for action in (lambda: queue.submit(capsule, "changed"), lambda: workspace.run(capsule),
                   lambda: analysis_files.build(workspace, revision, files),
                   lambda: analysis_files.build(workspace, revision, files, local_inputs=True)):
        with pytest.raises(analysis.AnalysisError) as changed:
            action()
        assert changed.value.code == "input_changed"
    assert queue.status(first["run_id"])["state"] == "succeeded"


def test_absolute_input_selection_does_not_enable_workspace_writes_or_ambiguous_addresses(ws, external):
    csv = str(external.with_suffix(".csv"))
    for action in (lambda: analysis_files.import_csv(ws, csv, SALES.decode()),
                   lambda: analysis_files.inspect_file(ws, csv),
                   lambda: analysis_files.list_files(ws, str(external.parent), graph_inputs=True)):
        with pytest.raises(analysis.AnalysisError) as denied:
            action()
        assert denied.value.code in {"invalid_argument", "permission_denied"}
    assert not external.with_suffix(".csv").exists()
    path = str(external)
    parent = str(external.parent) + os.sep
    names = [path + os.sep, parent + ".." + os.sep + "alternate.txt", parent + "." + os.sep + external.name,
             parent + os.sep + external.name, path + "\x00", path + "\ud800", r"\\server\share\file.txt",
             "//server/share/file.txt", "/sample.txt" if os.name == "nt" else r"C:\sample.txt"]
    names += [str(external), "~/data/../file.csv", "@root/capsules/file.csv"]
    selected = select(ws, address(ws, personal(ws)))
    revision = save(ws, "sales")
    for name in names:
        for action in (lambda: select(ws, name),
                       lambda: analysis_files.build(ws, revision, {"sales": {**selected, "path": name}})):
            with pytest.raises(analysis.AnalysisError) as invalid:
                action()
            assert invalid.value.code in {"invalid_argument", "permission_denied"}
    assert not ws.capsules.exists()


def test_changed_personal_file_cannot_be_replaced_with_link(ws):
    external = personal(ws)
    revision = save(ws, "sales")
    files = {"sales": select(ws, address(ws, external))}
    capsule = analysis_files.build(ws, revision, files, local_inputs=True)["capsule_id"]
    alternate = external.with_name("second.txt")
    alternate.hardlink_to(external)
    for path in (alternate, external):
        with pytest.raises(analysis.AnalysisError):
            select(ws, address(ws, path))
    if os.name != "nt":
        external.unlink()
        external.symlink_to(alternate)
    with pytest.raises(analysis.AnalysisError):
        ws._runnable(capsule)


def test_visible_input_inspection_and_build_across_surfaces(analysts, external):
    alice, bob = analysts
    accounts = Accounts(alice.root / "data", alice.root / "secrets")
    workspace = analysis.Workspace(accounts.data_root, accounts._peer_account("alice"), root=alice.root)
    for analyst in (alice, bob):
        for call in (analyst.cli, analyst.http, analyst.mcp):
            error = call("inspect", path=str(external), graph_inputs=True, error="permission_denied")
            assert str(external) not in json.dumps(error)
    response = alice.client.post("/api/workspace/upload", headers={"Authorization": "Bearer " + alice.api_key},
                                 params={"name": "alice.csv", "directory": "~/data/"}, content=SALES)
    assert response.status_code == 201
    path = response.json()["path"]
    assert path == "~/data/alice.csv"
    source = analysis_files.directory(workspace) / "alice.csv"
    for call in (bob.cli, bob.http, bob.mcp):
        call("inspect", path=str(source), graph_inputs=True, error="permission_denied")
        call("inspect", path=path, graph_inputs=True, error="not_found")
    selected = alice.http("inspect", path=path, graph_inputs=True)
    assert selected == {"path": path, "bytes": len(SALES), "sha256": hashlib.sha256(SALES).hexdigest()}
    assert alice.cli("inspect", path=path, graph_inputs=True) == selected
    assert alice.mcp("inspect", path=path, graph_inputs=True) == selected
    graph = alice.http("discover")["example"]["graph"]
    revision = alice.http("save", graph=json.dumps(graph))["revision"]
    key, = graph["inputs"]
    files = {key: selected}
    for local_inputs in (False, True):
        args = dict(revision=revision, local_inputs=local_inputs)
        for call in (alice.http, alice.cli, alice.mcp):
            call("build-files", files={key: {**selected, "path": str(source)}}, **args, error="permission_denied")
        built = alice.http("build-files", files=files, **args)
        assert alice.mcp("build_files", files=files, **args) == built
        assert alice.cli("build-files", files=json.dumps(files), **args) == built
