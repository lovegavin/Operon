"""Local CLI files for the graph exchange in docs/protocol/graph.md."""

import hashlib
import io
import json
import os

from operonsi import analysis, command_catalog, mcp_server, root_cli
from operonsi.graphs import exchange
from test_analysis_json_stdin import BOM, _dual_graph, _json, _pipe
from test_analysis_stdio_live import live_root
from test_analysis_surfaces import analysts


def test_native_opgraph_delivery_and_unbound_import(live_root, tmp_path, record_property):
    _, base, cli, api = live_root
    original = _dual_graph()
    source = _json(original)
    dest = tmp_path / "交换 图"
    args = ("export-graph", "--graph-stdin", "--output-dir", str(dest))
    saved = _pipe(base, *args, data=source.encode())
    assert saved.returncode == 0, saved.stderr
    summary = json.loads(saved.stdout)
    name = "accounts.opgraph"
    path = dest / name
    assert list(dest.iterdir()) == [path]
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert summary == {"filename": name, "output_dir": str(dest),
                       "files": {name: {"media_type": "application/json", "bytes": len(raw), "sha256": digest}}}
    assert api("export-graph", graph=source) == {"filename": name, "document": raw.decode()}
    portable = {**original, "inputs": {key: {"type": "text"} for key in original["inputs"]}}
    assert json.loads(raw) == portable
    assert all(item["file"].encode() not in raw for item in original["inputs"].values())
    stamp = path.stat().st_mtime_ns
    assert cli("export-graph", graph=source, **{"output-dir": str(dest)}) == summary
    assert path.stat().st_mtime_ns == stamp
    conflict = _pipe(base, *args, data=_json({**original, "name": "其他图"}).encode())
    assert conflict.returncode and json.loads(conflict.stderr)["error"]["code"] == "output_conflict"
    assert path.read_bytes() == raw

    imported = cli("import-graph", **{"graph-file": str(path)})
    assert imported["inputs"] == {}
    rebound = {key: {"type": "text", "file": f"unbound-{i}.txt"}
               for i, key in enumerate(sorted(original["inputs"]), 1)}
    assert imported["graph"] == {**original, "inputs": rebound}
    assert api("import-graph", document=raw.decode()) == imported
    assert cli("export-graph", graph=_json(imported["graph"]))["document"].encode() == raw
    assert api("list") == {"graphs": [], "capsules": []}
    record_property("opgraph_cli", _json({"filename": name, "sha256": digest, "bytes": len(raw),
                                         "unbound_inputs": sorted(rebound)}))


def test_graph_file_and_pipe_limits_sources_and_encoding(live_root, tmp_path):
    _, base, cli, _ = live_root
    raw = exchange.export_document(_dual_graph())
    data = (BOM + raw).ljust(exchange.MAX_GRAPH)
    path = tmp_path / "图.OPGRAPH"
    path.write_bytes(data)
    args = ("import-graph", "--graph-file", str(path))
    pipe = ("import-graph", "--document-stdin")
    expected = cli("import-graph", document=raw.decode())
    for source in (args, pipe):
        proc = _pipe(base, *source, data=data)
        assert proc.returncode == 0 and json.loads(proc.stdout) == expected
        for bad in (data + b" ", b"\xff", BOM + BOM + raw):
            path.write_bytes(bad)
            proc = _pipe(base, *source, data=bad)
            assert proc.returncode and json.loads(proc.stderr)["error"]["code"] == "invalid_graph"
    for extra in (("--document-stdin",), ("--document", raw.decode())):
        proc = _pipe(base, *args, *extra, data=raw)
        assert proc.returncode == root_cli.EXIT_USAGE
    assert cli("list") == {"graphs": [], "capsules": []}


def test_graph_paths_reject_nonfiles_and_protect_storage(analysts, tmp_path):
    alice, _ = analysts
    graph = _dual_graph()
    path = tmp_path / "valid.opgraph"
    path.write_bytes(exchange.export_document(graph))
    wrong = tmp_path / "wrong.opcapsule"
    wrong.write_bytes(path.read_bytes())
    folder = tmp_path / "folder.opgraph"
    folder.mkdir()
    invalid = [wrong, folder, tmp_path / "missing.opgraph"]
    if os.name == "posix":
        link = tmp_path / "link.opgraph"
        link.symlink_to(path)
        invalid.append(link)
    hardlink = tmp_path / "hard.opgraph"
    os.link(path, hardlink)
    for item in [*invalid, hardlink]:
        alice.cli("import-graph", graph_file=str(item), error="invalid_graph")
    for area in ("data", "secrets"):
        dest = tmp_path / area / "exports"
        alice.cli("export-graph", graph=_json(graph), output_dir=str(dest), error="invalid_output_dir")
        assert not dest.exists()
    assert alice.cli("list") == {"graphs": [], "capsules": []}


def test_graph_delivery_checks_filename_and_document(analysts, tmp_path, monkeypatch):
    alice, _ = analysts
    dest = tmp_path / "graph"
    graph = {**_dual_graph(), "graph_id": "CON"}
    source = _json(graph)
    bundle = alice.cli("export-graph", graph=source)
    saved = alice.cli("export-graph", graph=source, output_dir=str(dest))
    name = saved["filename"]
    assert name == "graph-" + hashlib.sha256(b"CON").hexdigest() + ".opgraph"
    assert json.loads((dest / name).read_bytes())["graph_id"] == "CON"
    for bad in ({"filename": "../other.opgraph"}, {"filename": "another.opgraph"}, {"document": source}):
        monkeypatch.setattr(analysis.Workspace, "export_graph", lambda self, graph: {**bundle, **bad})
        alice.cli("export-graph", graph=source, output_dir=str(dest), error="integrity_error")
    assert list(dest.iterdir()) == [dest / name] and not (tmp_path / "other.opgraph").exists()


def test_graph_local_paths_are_exclusive_to_the_console(analysts, tmp_path):
    alice, _ = analysts
    target = tmp_path / "never"
    for verb, option, fields in (
        ("export-graph", "output_dir", {"graph": _json(_dual_graph())}),
        ("import-graph", "graph_file", {"document": exchange.export_document(_dual_graph()).decode()}),
    ):
        command = "analysis." + verb
        spec = command_catalog.load_catalog().by_id(command)
        assert set(mcp_server.input_schema(spec)["properties"]) == fields.keys()
        args = {**fields, option: str(target)}
        response = alice.client.post("/api/execute", headers={"Authorization": "Bearer " + alice.token},
                                     json={"command": command, "args": args})
        assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_argument"
        key = root_cli.Accounts(tmp_path / "data", tmp_path / "secrets").issue_mcp_key("alice", scope=command)["key"]
        reply = mcp_server.dispatch_tool(tmp_path, key, command, args)
        assert reply["error"]["code"] == "invalid_arguments"
        argv = ["analysis", verb, "--" + option.replace("_", "-"), str(target)]
        if verb == "export-graph":
            argv.extend(["--graph", fields["graph"]])
        assert root_cli.main(argv, stdout=io.StringIO(), stderr=io.StringIO()) == root_cli.EXIT_USAGE
    assert not target.exists()
