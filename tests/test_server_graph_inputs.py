"""Private server input selection under docs/protocol/{graph,capsule}.md."""

import hashlib
import json
import os

import pytest

from operonsi import analysis, analysis_files
from operonsi.accounts import Accounts
from test_analysis_files import put, ws
from test_analysis_json_stdin import _dual_graph
from test_analysis_surfaces import analysts


TEXT = "\ufeff门店,金额\r\n柜台,109\r\n"
NAME = "账本/冬季/收入.txt"


def _select(workspace, name):
    return analysis_files.inspect_file(workspace, name, graph_inputs=True)


def _revision(workspace):
    return workspace.save(json.dumps(_dual_graph()))["revision"]


def test_inspect_arbitrary_extensions_and_same_name_in_distinct_folders(ws, record_property):
    chosen = put(ws, NAME, TEXT.encode())
    other = put(ws, "其他/收入.txt", TEXT.encode())
    put(ws, "收入.txt", b"unrelated")
    put(ws, "收入.csv", b"unrelated")
    put(ws, "cost.tsv", b"a\tb\n1\t2\n")
    listing = analysis_files.list_files(ws, graph_inputs=True)
    assert listing == {"directories": ["其他", "账本"], "files": [
        {"path": "cost.tsv", "bytes": 8}, {"path": "收入.csv", "bytes": 9}, {"path": "收入.txt", "bytes": 9}]}
    assert analysis_files.list_files(ws)["files"] == [{"path": "收入.csv", "bytes": 9}]
    assert analysis_files.list_files(ws, "账本", graph_inputs=True) == {"directories": ["账本/冬季"], "files": []}
    selected = _select(ws, NAME)
    assert selected == {"path": NAME, "bytes": len(TEXT.encode()), "sha256": hashlib.sha256(TEXT.encode()).hexdigest()}
    assert analysis_files.list_files(ws, "账本/冬季", graph_inputs=True)["files"] == [
        {"path": NAME, "bytes": selected["bytes"]}]
    with pytest.raises(analysis.AnalysisError):
        analysis_files.inspect_file(ws, NAME)
    revision = _revision(ws)
    files = {"income": selected, "expense": _select(ws, "cost.tsv")}
    included = analysis_files.build(ws, revision, files)["capsule_id"]
    local = analysis_files.build(ws, revision, files, local_inputs=True)["capsule_id"]
    second = analysis_files.build(ws, revision, {**files, "income": _select(ws, "其他/收入.txt")},
                                  local_inputs=True)["capsule_id"]
    assert len({included, local, second}) == 3
    assert ws._runnable(local)[1] == ws._runnable(second)[1] == ws._verified(included)[1] == {
        "income": TEXT, "expense": "a\tb\n1\t2\n"}
    assert ws._verified(local)[1] == {}
    assert json.loads((ws.graphs / "bindings" / local).read_bytes()) == {"income": NAME, "expense": "cost.tsv"}
    for capsule in (included, local, second):
        assert "账本" not in (ws.capsules / capsule / "plan.json").read_text(encoding="utf-8")
    chosen.unlink()
    assert other.exists()
    for action in (lambda: ws._runnable(local), lambda: analysis_files.build(ws, revision, files),
                   lambda: analysis_files.build(ws, revision, files, local_inputs=True)):
        with pytest.raises(analysis.AnalysisError) as rejected:
            action()
        assert rejected.value.code == "not_found"
    assert ws._runnable(second)[1] == ws._verified(included)[1]
    record_property("server_input_ids", json.dumps({"embedded": included, "local": local, "other": second}))


def test_reject_mixed_file_and_browser_text(ws):
    put(ws, NAME, TEXT.encode())
    revision = _revision(ws)
    data = {"income": _select(ws, NAME), "expense": {"text": "门店,金额\r\n西,2\r\n"}}
    with pytest.raises(analysis.AnalysisError, match="Expected inspected"):
        analysis_files.build(ws, revision, data)
    for invalid in ("income.txt", {"text": ""}, {"text": "\x00"}, {"text": 1}, {"text": "a" * analysis._MAX_INPUT},
                    {"text": "b", **data["income"]}):
        with pytest.raises(analysis.AnalysisError) as rejected:
            analysis_files.build(ws, revision, {**data, "expense": invalid})
        assert rejected.value.code == "invalid_inputs"
    with pytest.raises(analysis.AnalysisError):
        analysis_files.build(ws, revision, data, local_inputs=True)
    with pytest.raises(analysis.AnalysisError):
        analysis_files.build(ws, revision, {"income": {"text": TEXT}, "expense": data["expense"]})


def test_large_file_selection_uses_incremental_metadata_without_upload(ws, monkeypatch, record_property):
    data = b"x" * (256 * 1024 - 1) + ("站\t海拔\r\n" * 120000).encode()
    assert len(data) > analysis._MAX_INPUT
    put(ws, NAME, data)
    put(ws, "other", TEXT.encode())
    observed = []
    scan = analysis_files._scan_local

    def verify(stream, *, metadata_only, **options):
        observed.append(metadata_only)
        return scan(stream, metadata_only=metadata_only, **options)

    monkeypatch.setattr(analysis_files, "_scan_local", verify)
    files = {"income": _select(ws, NAME), "expense": _select(ws, "other")}
    assert files["income"]["sha256"] == hashlib.sha256(data).hexdigest()
    revision = _revision(ws)
    cap = analysis_files.build(ws, revision, files, local_inputs=True)["capsule_id"]
    ws._runnable(cap, admission_only=True)
    assert observed == [True] * 6
    with pytest.raises(analysis.AnalysisError) as rejected:
        analysis_files.build(ws, revision, files)
    assert rejected.value.code == "invalid_inputs"
    record_property("streamed_input_bytes", len(data))


@pytest.mark.parametrize("name", ["../a", "nested/../test", "x\x00", "bad//path",
                                   "/root/file" if os.name == "nt" else r"C:\path"])
def test_graph_input_paths_keep_the_account_boundary(ws, name):
    for action in (_select, lambda w, n: analysis_files.list_files(w, n, graph_inputs=True)):
        with pytest.raises(analysis.AnalysisError) as rejected:
            action(ws, name)
        assert rejected.value.code == "invalid_argument"


def test_linked_and_nontext_inputs_are_rejected(ws):
    source = put(ws, NAME, TEXT.encode())
    folder = analysis_files.directory(ws)
    aliases = ["hard.txt"]
    (folder / "hard.txt").hardlink_to(source)
    if os.name != "nt":
        (folder / "soft.txt").symlink_to(source)
        (folder / "elsewhere").symlink_to(source.parent, target_is_directory=True)
        aliases += ["soft.txt", "elsewhere/收入.txt"]
    assert analysis_files.list_files(ws, graph_inputs=True) == {"directories": ["账本"], "files": []}
    for name in aliases:
        with pytest.raises(analysis.AnalysisError) as rejected:
            _select(ws, name)
        assert rejected.value.code == "input_unavailable"
    for data in (b"", b"\xff", b"\xef\xbb\xbf ", b"a\x00b"):
        put(ws, "not_text", data)
        with pytest.raises(analysis.AnalysisError) as rejected:
            _select(ws, "not_text")
        assert rejected.value.code == "invalid_inputs"


def test_unbound_exchange_placeholders_are_never_inferred(ws):
    portable = ws.export_graph(json.dumps(_dual_graph()))["document"]
    imported = ws.import_graph(portable)["graph"]
    revision = ws.save(json.dumps(imported))["revision"]
    selections = {}
    for key, spec in imported["inputs"].items():
        put(ws, spec["file"], TEXT.encode())
        selections[key] = _select(ws, spec["file"])
    with pytest.raises(analysis.AnalysisError) as rejected:
        analysis_files.build(ws, revision, {}, local_inputs=True)
    assert rejected.value.code == "invalid_inputs"
    cap = analysis_files.build(ws, revision, selections, local_inputs=True)["capsule_id"]
    assert ws._runnable(cap)[1] == {"income": TEXT, "expense": TEXT}


def test_graph_input_listing_cli_http_mcp_and_account_isolation(analysts):
    alice, bob = analysts
    accounts = Accounts(alice.root / "data", alice.root / "secrets")
    ws = analysis.Workspace(accounts.data_root, accounts._peer_account("alice"), root=alice.root)
    revision = _revision(ws)
    put(ws, NAME, TEXT.encode())
    put(ws, "cost", b"1")
    selected = _select(ws, NAME)
    for call in (alice.cli, alice.http, alice.mcp):
        assert call("files", graph_inputs=True, path="账本/冬季") == {
            "directories": [], "files": [{"path": NAME, "bytes": selected["bytes"]}]}
        assert call("inspect", graph_inputs=True, path=NAME) == selected
    for call in (bob.cli, bob.http, bob.mcp):
        assert call("files", graph_inputs=True) == {"files": [], "directories": []}
        call("inspect", graph_inputs=True, path=NAME, error="not_found")
    files = {"income": selected, "expense": _select(ws, "cost")}
    plan = alice.http("build-files", revision=revision, files=files, local_inputs=True)
    assert plan == alice.mcp("build_files", revision=revision, files=files, local_inputs=True)
    assert plan == alice.cli("build-files", revision=revision, files=json.dumps(files), local_inputs=True)
    mixed = {**files, "expense": {"text": "private-mixed-value"}}
    alice.http("build-files", revision=revision, files=mixed, error="invalid_inputs")
    alice.cli("build-files", revision=revision, files=json.dumps(mixed), error="invalid_inputs")
    alice.mcp("build_files", revision=revision, files=mixed, error="invalid_inputs")
    for path in ws.data.rglob("*"):
        if path.is_file() and path.name != "plan.json":
            assert b"private-mixed-value" not in path.read_bytes(), path.name
