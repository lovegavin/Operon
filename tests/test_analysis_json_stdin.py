"""Native CLI pipes for docs/protocol/{graph,capsule}.md."""

import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from operonsi import root_cli
from src.web.v0 import create_app
from test_analysis_stdio_live import SOURCE, live_root, stdio
from test_analysis_surfaces import provisioned


BOM = b"\xef\xbb\xbf"


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _document(obj, size):
    data = BOM + _json(obj).encode("utf-8")
    return data.ljust(size - 2) + b"\r\n"


def _pipe(base, *args, data):
    return subprocess.run([sys.executable, *base, "--json", "analysis", *args],
                          cwd=SOURCE, input=data, capture_output=True, timeout=30)


def _dual_graph():
    def group(column):
        return {"id": column, "operator": {"library_id": "tables", "library_version": "1.4.2", "operator_id": "table.group"},
                "inputs": {"csv": "input." + column}, "params": {"group": "门店", "value": "金额"}}

    return {"graph_id": "accounts", "name": "分店收支",
            "inputs": {"income": {"type": "text", "file": "收入.csv"},
                       "expense": {"type": "text", "file": "支出.csv"}},
            "nodes": [group("expense"), group("income")],
            "outputs": {}}


@pytest.mark.usefixtures("provisioned")
def test_two_large_csvs_through_native_pipes_then_run_and_reconnect(live_root, record_property):
    accounts, base, cli, api = live_root
    graph = _dual_graph()
    first = cli("save", graph=_json(graph))
    graph["name"] = "按门店核对收支"
    document = _document(graph, 65536)
    assert len(document) == 65536
    save = ("save", "--graph-stdin", "--base-revision", first["revision"])
    refused = _pipe(base, *save, data=document + b" ")
    assert refused.returncode and json.loads(refused.stderr)["error"]["code"] == "invalid_graph"
    assert [row["revision"] for row in api("list")["graphs"]] == [first["revision"]]
    saved = _pipe(base, *save, data=document)
    assert saved.returncode == 0, saved.stderr
    revision = json.loads(saved.stdout)["revision"]
    assert revision != first["revision"] and cli("show", revision=revision)["graph"] == graph
    stale = _pipe(base, *save, data=_json({**graph, "name": "另一个修订"}).encode())
    assert stale.returncode and json.loads(stale.stderr)["error"]["code"] == "revision_conflict"
    assert api("save", graph=_json(graph))["revision"] == revision

    header = "\ufeff门店,金额,备注\r\n"
    inputs = {"income": header + ("西店,7," + "甲" * 330 + "\r\n") * 510,
              "expense": header + ("北店,3," + "乙" * 330 + "\r\n") * 510}
    limit = 1024 * 1024
    inputs["income"] += "西店,8,"
    padding = limit - len(BOM + _json(inputs).encode() + b"\r\n")
    assert 0 < padding < 32_768
    inputs["income"] += "x" * padding
    payload = _document(inputs, limit)
    assert len(payload) == limit
    record_property("stdin_graph_bytes", len(document))
    record_property("stdin_inputs_bytes", len(payload))
    build = ("build", "--revision", revision, "--inputs-stdin")
    refused = _pipe(base, *build, data=payload + b" ")
    assert refused.returncode and json.loads(refused.stderr)["error"]["code"] == "invalid_inputs"
    assert api("list")["capsules"] == []
    built = _pipe(base, *build, data=payload)
    assert built.returncode == 0, built.stderr
    capsule = json.loads(built.stdout)["capsule_id"]
    assert api("build", revision=revision, inputs=_json(inputs))["capsule_id"] == capsule
    preview = cli("preview", capsule=capsule)
    assert preview["inputs"] == [{"id": name, "bytes": len(value.encode())} for name, value in sorted(inputs.items())]
    path, = (accounts.data_root / "analysis").glob(f"*/capsules/{capsule}/plan.json")
    files = json.loads(path.read_bytes())["files"]
    assert sorted(text for name, text in files.items() if name.startswith("inputs/")) == sorted(inputs.values())
    record = cli("run", capsule=capsule)
    assert record["result"] == {}
    assert {step["id"]: step["outputs"]["groups"] for step in record["steps"]} == {
        "income": [{"group": "西店", "count": 511, "sum": 3578, "mean": 3578 / 511}],
        "expense": [{"group": "北店", "count": 510, "sum": 1530, "mean": 3}],
    }
    ids = {"capsule": capsule, "run": record["run_id"]}
    assert api("result", **ids) == record

    async def recover():
        key = accounts.issue_mcp_key("agent1", scope="analysis.*")["key"]
        async with stdio(base, key) as (session, call):
            tools = {spec.name: spec.inputSchema for spec in (await session.list_tools()).tools}
            for verb, field in (("save", "graph"), ("build", "inputs")):
                schema = tools["analysis__" + verb]
                assert field in schema["required"]
                assert not {"graph_stdin", "inputs_stdin", "csv_stdin"}.intersection(schema["properties"])
                args = {"graph": _json(graph)} if verb == "save" else {
                    "revision": revision, "inputs": _json({"income": "x", "expense": "y"})}
                rejected = await session.call_tool("analysis__" + verb, {**args, field + "_stdin": True})
                assert rejected.isError
            assert await call("build", revision=revision, inputs=_json(inputs)) == json.loads(built.stdout)
            assert await call("result", **ids) == record

    asyncio.run(asyncio.wait_for(recover(), timeout=60))
    assert cli("list")["capsules"] == [{"capsule_id": capsule, "revision": revision, "runs": [ids["run"]]}]


def test_invalid_json_and_exclusive_sources_never_change_analysis(live_root):
    accounts, _, cli, _ = live_root
    graph = _dual_graph()
    revision = cli("save", graph=_json(graph))["revision"]
    build = ("build", "--revision", revision)
    workspace = accounts.data_root / "analysis"

    def snapshot():
        return {p.relative_to(workspace): (p.stat().st_mtime_ns, p.read_bytes())
                for p in workspace.rglob("*") if p.is_file()}

    def invoke(*args, stream):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            argv = ["--root", str(accounts.data_root.parent), "--json", "analysis", *args]
            code = root_cli.main(argv, stdin=stream)
        assert code
        return err.getvalue()

    before = snapshot()
    for args in [("save",), ("save", "--graph", "{}", "--graph-stdin"),
                 build, (*build, "--inputs", "{}", "--inputs-stdin"),
                 (*build, "--inputs-stdin", "--csv-stdin"), ("save", "--inputs-stdin")]:
        assert "usage:" in invoke(*args, stream=io.BytesIO(b"{}"))
    for args, code, limit in [(("save", "--graph-stdin"), "invalid_graph", 65536),
                               ((*build, "--inputs-stdin"), "invalid_inputs", 1048576)]:
        stream = io.BytesIO()
        stream.close()
        assert json.loads(invoke(*args, stream=stream))["error"]["code"] == code
        for bad in (b"", BOM + b"\r\n", b"\xff", b"{}\0", b"[", b"[]", b'{"a":1,"a":2}', BOM + BOM + b"{}"):
            message = invoke(*args, stream=io.BytesIO(bad))
            assert json.loads(message)["error"]["code"] == code
        source = io.BytesIO(b" " * (limit * 2))
        error = json.loads(invoke(*args, stream=source))["error"]
        assert source.tell() == limit + 1 and error["code"] == code and str(limit) in error["message"]
        multibyte = io.StringIO('"' + "甲" * (limit // 3 + 1) + '"')
        error = json.loads(invoke(*args, stream=multibyte))["error"]
        assert error["code"] == code and str(limit) in error["message"]
    assert snapshot() == before


def test_http_never_selects_cli_stdin_sources(live_root):
    accounts, _, cli, _ = live_root
    graph = _json(_dual_graph())
    revision = cli("save", graph=graph)["revision"]
    session = accounts.issue_local_session("agent1", source="local", channel="cli")
    with TestClient(create_app(accounts.data_root.parent)) as client:
        client.headers["Authorization"] = "Bearer " + session["token"]
        for verb, field, args in (("save", "graph", {}), ("build", "inputs", {"revision": revision})):
            request = {"command": "analysis." + verb, "stdin": graph if verb == "save" else "{}"}
            flag = "--" + field + "-stdin"
            for key in (field + "_stdin", flag):
                response = client.post("/api/execute", json={**request, "args": {**args, key: True}})
                assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_argument"
            literal = client.post("/api/execute", json={**request, "args": {**args, field: flag}})
            assert literal.json()["error"]["code"] == "invalid_" + field
    assert cli("list")["capsules"] == []
