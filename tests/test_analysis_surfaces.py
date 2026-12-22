"""Cross-surface checks for docs/protocol/graph.md and docs/protocol/capsule-run.md."""

import asyncio
import io
import json
import re
from contextlib import redirect_stderr, redirect_stdout
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session

from operon import entry, mcp_server
from operon.accounts import Accounts
from src.web.v0 import create_app


class Analyst:
    def __init__(self, root, accounts, client, username):
        self.root = root
        self.client = client
        password = f"{username}-Test-12345"
        accounts.create(username, "agent", password=password)
        login = client.post("/api/auth/login", json={"account": username, "password": password})
        assert login.status_code == 200
        self.token = login.json()["token"]
        self.server = mcp_server.build_server(root, accounts.issue_mcp_key(username)["key"])

    def cli(self, verb, *, error=None, **args):
        argv = ["--root", str(self.root), "--json", "--token", self.token, "analysis", verb]
        for key, value in args.items():
            argv.extend(["--" + key, value])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = entry.main(argv)
        assert (code == 0) == (error is None), (out.getvalue(), err.getvalue())
        if error:
            failure = json.loads(err.getvalue())["error"]
            assert failure["code"] == error, failure
            return failure
        return json.loads(out.getvalue())

    def http(self, verb, *, error=None, **args):
        response = self.client.post(
            "/api/execute", headers={"Authorization": "Bearer " + self.token},
            json={"command": "analysis." + verb, "args": args},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is (error is None), body
        assert (body["exit_code"] == 0) == (error is None), body
        if error:
            assert body["result"] is None
            assert body["error"]["code"] == error, body
            return body["error"]
        return body["result"]

    def mcp(self, verb, *, error=None, **args):
        async def call():
            async with create_connected_server_and_client_session(self.server) as session:
                return await session.call_tool("analysis__" + verb, args)

        reply = asyncio.run(call())
        assert reply.isError is (error is not None), reply.content
        body = json.loads(reply.content[0].text)
        if error:
            assert body["error"]["code"] == error, body
            return body["error"]
        return body


@pytest.fixture
def analysts(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("owner", "owner", password="Owner-Test-12345")
    with TestClient(create_app(tmp_path)) as client:
        yield tuple(Analyst(tmp_path, accounts, client, user) for user in ("alice", "bob"))


def test_discover_edit_freeze_run_and_reopen_across_surfaces(analysts):
    alice, _ = analysts
    discovery = alice.mcp("discover")
    assert {op["name"] for op in discovery["operators"]} >= {
        "table.group", "chart.bar", "report.summary",
    }
    graph = discovery["example"]["graph"]
    assert set(graph["outputs"]) == {"groups", "chart", "report"}
    group = next(n for n in graph["nodes"] if n["operator"]["name"] == "table.group")
    assert group["params"] == {"group": "group", "value": "value"}
    first = alice.http("save", graph=json.dumps(graph))
    group["params"] = {"group": "区域", "value": "金额"}
    edited = alice.cli("save", graph=json.dumps(graph, ensure_ascii=False))
    revision = edited["revision"]
    assert re.fullmatch("[0-9a-f]{64}", revision)
    assert revision != first["revision"]
    assert alice.mcp("show", revision=first["revision"])["graph"] == first["graph"]
    assert alice.http("show", revision=revision)["graph"] == edited["graph"]

    csv = '区域,金额\r\n"A&B",2\r\n东,-4\r\nA&B,\r\nA&B,8\r\n'
    built = alice.mcp("build", revision=revision, inputs=json.dumps({"csv": csv}, ensure_ascii=False))
    assert built["revision"] == revision
    capsule = built["capsule_id"]
    assert re.fullmatch("cap_[0-9a-f]{64}", capsule)
    run = alice.http("run", capsule=capsule)
    assert run["capsule_id"] == capsule and run["status"] == "succeeded"
    assert re.fullmatch("run_[0-9a-f]{32}", run["run_id"])
    result = run["result"]
    assert result["groups"] == [
        {"group": "A&B", "count": 2, "sum": 10, "mean": 5},
        {"group": "东", "count": 1, "sum": -4, "mean": -4},
    ]
    chart = ElementTree.fromstring(result["chart"])
    assert chart.tag == "{http://www.w3.org/2000/svg}svg"
    assert {"A&B", "东"} <= set(chart.itertext())
    assert '"A&B"' in result["report"] and '"东"' in result["report"]
    again = alice.cli("run", capsule=capsule)
    assert again["run_id"] != run["run_id"] and again["result"] == result
    for read, record in ((alice.mcp, run), (alice.cli, again)):
        opened = read("result", capsule=capsule, run=record["run_id"])
        assert opened["run_id"] == record["run_id"]
        assert opened["capsule_id"] == capsule and opened["result"] == result
    index = alice.http("list")
    assert {row["revision"] for row in index["graphs"]} == {first["revision"], revision}
    saved, = index["capsules"]
    assert saved["capsule_id"] == capsule and saved["revision"] == revision
    assert sorted(saved["runs"]) == sorted([run["run_id"], again["run_id"]])


def test_agent_cannot_list_or_use_another_agents_analysis(analysts):
    alice, bob = analysts
    example = alice.cli("discover")["example"]
    revision = alice.mcp("save", graph=json.dumps(example["graph"]))["revision"]
    inputs = json.dumps(example["inputs"])
    capsule = alice.http("build", revision=revision, inputs=inputs)["capsule_id"]
    run = alice.mcp("run", capsule=capsule)["run_id"]
    bob.http("show", revision=revision, error="not_found")
    bob.cli("build", revision=revision, inputs=inputs, error="not_found")
    bob.mcp("run", capsule=capsule, error="not_found")
    bob.http("result", capsule=capsule, run=run, error="not_found")
    for read in (bob.http, bob.cli, bob.mcp):
        read("export", capsule=capsule, run=run, error="not_found")
    index = bob.mcp("list")
    assert index["graphs"] == [] and index["capsules"] == []
    assert alice.cli("list")["capsules"][0]["runs"] == [run]


def test_invalid_graph_and_failed_runs_remain_errors_across_surfaces(analysts):
    alice, _ = analysts
    graph = alice.http("discover")["example"]["graph"]
    revision = alice.cli("save", graph=json.dumps(graph))["revision"]
    chart = next(n for n in graph["nodes"] if n["operator"]["name"] == "chart.bar")
    chart["inputs"]["groups"] = "input.csv"  # Text is not the group records port.
    alice.mcp("save", graph=json.dumps(graph), error="invalid_graph")
    inputs = json.dumps({"csv": "group,value\nA,1\nB,oops\n"})
    capsule = alice.cli("build", revision=revision, inputs=inputs)["capsule_id"]
    failure = alice.http("run", capsule=capsule, error="step_failed")["detail"]
    assert failure["status"] == "failed" and failure["capsule_id"] == capsule
    assert "result" not in failure and "outputs" not in failure
    run = failure["run_id"]
    for read in (alice.cli, alice.mcp):
        error = read("result", capsule=capsule, run=run, error="step_failed")
        assert error["details"] == failure
    for read in (alice.cli, alice.http, alice.mcp):
        read("export", capsule=capsule, run=run, error="step_failed")
    index = alice.http("list")
    assert [row["revision"] for row in index["graphs"]] == [revision]
    assert index["capsules"][0]["runs"] == [run]


def test_group_uses_only_explicit_inputs_and_keeps_real_failures(analysts):
    alice, bob = analysts
    for surface in (alice.cli, alice.http, alice.mcp):
        for csv in ("", "file.csv", "x,y,y\nA,1,2", "x,z\nA,1", " ,y\nA,2", "x,y\n" + "a" * 1048576):
            surface("group", csv=csv, group="x", value="y", error="invalid_inputs")
        surface("group", csv="x,y\nA,1", group="x", value="x", error="invalid_inputs")
    assert alice.cli("list") == {"graphs": [], "capsules": []}
    failure = alice.mcp("group", csv="x,y\nA,wrong", group="x", value="y", error="step_failed")["details"]
    assert failure["status"] == "failed" and failure["failed_step"] == "grouped"
    lookup = dict(capsule=failure["capsule_id"], run=failure["run_id"])
    assert alice.http("result", **lookup, error="step_failed")["detail"] == failure
    bob.cli("result", **lookup, error="not_found")
    args = dict(csv="--group,--value\nA,-4\nA,8", group="--group", value="--value")
    for surface in (alice.http, alice.mcp):
        assert surface("group", **args)["result"]["groups"] == [{"group": "A", "count": 2, "sum": 4, "mean": 2}]
