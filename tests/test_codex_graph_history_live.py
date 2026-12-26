"""Real Codex access to historical graphs and current revisions (docs/protocol/graph.md)."""

import json
from pathlib import Path

import httpx
import pytest

from legacy_graph_fixture import seed_graph
from test_analysis_http_mcp import gateway
from test_codex_mcp_live import CSV, _codex, _payload, _read_groups, native_client
from test_codex_queue_live import _select
from test_graphs_v0 import graph_document


def _snapshot(data, directories=("graphs",)):
    return {path.relative_to(data): (path.read_bytes(), path.stat().st_mtime_ns)
            for directory in directories for path in (data / directory).rglob("*") if path.is_file()}


_QUERY_OUTPUTS = ("mailbox", "receipts", "logs", "environment-plans")


def _api(web, command, **args):
    return web.post("/api/execute", json={"command": command, "args": args}).raise_for_status().json()


def _compare_queries(reply, http, shell):
    assert http["ok"] and not http["receipt_id"]
    assert _payload(reply) == shell == {"status": "ok", "receipt": {"detail": http["result"]}}
    assert "console_path" not in http["result"]
    return http["result"]


def _retired(reply, name):
    assert reply["isError"]
    error = json.loads(reply["content"][0]["text"])["error"]
    assert error["code"] == "tool_unknown" and name in error["message"]


@native_client
@pytest.mark.parametrize("gateway", [("graph.list,graph.show", False)], indirect=True)
def test_codex_historical_revisions_are_read_only_and_scoped(gateway, tmp_path, tmp_path_factory, record_property):
    config, owner, cli, key = gateway
    data = tmp_path / "data"
    clients = tmp_path_factory.mktemp("graph-history")
    first = seed_graph(data, graph_document(name="旧表一"), created_by="alice")
    latest = seed_graph(data, graph_document(name="旧表二"), created_by="alice")
    private = seed_graph(data, graph_document(graph_id="private", name="管理员存档"), created_by="owner")
    damaged = seed_graph(data, graph_document(graph_id="damaged", name="损坏存档"), created_by="alice")
    Path(damaged["path"]).write_bytes(b"bad")
    before = _snapshot(data)
    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    with httpx.Client(base_url=owner.base_url, trust_env=False) as web, _codex(
        config, clients / "历史图", family="graph"
    ) as (tools, call):
        assert set(tools) == {"graph__list", "graph__show"}
        assert tools["graph__show"]["inputSchema"]["required"] == ["graph_id"]
        assert web.post("/api/execute", json={"command": "graph.list", "args": {}}).status_code == 401
        login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
        outputs = _snapshot(data, _QUERY_OUTPUTS)
        listing = _compare_queries(call("list"), _api(web, "graph.list"), cli("graph", "list"))
        row, = listing["graphs"]
        assert row["graph_id"] == "demo" and row["revisions"] == [1, 2] and row["latest_revision"] == 2
        assert row["graph_sha256"] == latest["graph_sha256"]
        for args, expected in (({"revision": 1}, first), ({}, latest)):
            flags = ["--revision", "1"] if args else []
            shown = _compare_queries(
                call("show", graph_id="demo", **args), _api(web, "graph.show", graph_id="demo", **args),
                cli("graph", "show", "--graph-id", "demo", *flags),
            )
            assert shown["graph"] == expected["document"]
        errors = []
        for graph_id in ("private", "damaged", "absent"):
            refused = call("show", graph_id=graph_id)
            assert refused["isError"]
            body = json.loads(refused["content"][0]["text"])
            assert body["error"]["code"] == "graph_not_found"
            assert private["graph_sha256"] not in json.dumps(body)
            assert _api(web, "graph.show", graph_id=graph_id)["error"] == body["error"]
            errors.append(body["error"])
        assert errors[0] == errors[1] == errors[2]
        assert _api(owner, "graph.show", graph_id="private")["result"]["graph"] == private["document"]
        assert _snapshot(data, _QUERY_OUTPUTS) == outputs
        cli("logout")
        cli("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n")
        cli("mcp-token", "revoke", key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("show", graph_id="demo")
        assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401
        assert _api(web, "graph.show", graph_id="demo")["result"]["graph"] == latest["document"]

    admin, admin_key = _select(cli, owner, "*", account="owner")
    outputs = _snapshot(data, _QUERY_OUTPUTS)
    with _codex(admin, clients / "管理员", family="graph") as (tools, call):
        assert "account__create" in tools
        assert {name for name in tools if name.startswith(("graph__", "env__"))} == {
            "graph__list", "graph__show", "env__status"}
        _retired(call("save", file=first["path"]), "graph__save")
        _retired(call("delete", graph_id="demo"), "graph__delete")
        rows = _payload(call("list"))["receipt"]["detail"]["graphs"]
        assert {row["graph_id"]: row["created_by"] for row in rows} == {"demo": "alice", "private": "owner"}
    with _codex(admin, clients / "主机", family="env") as (_, call):
        _retired(call("resolve", lock=first["path"], save=True), "env__resolve")
        status = _compare_queries(call("status"), _api(owner, "env.status"), cli("env", "status"))
        assert status["platform"] and status["kind"] == "status"
    assert _snapshot(data, _QUERY_OUTPUTS) == outputs
    cli("mcp-token", "revoke", admin_key)
    assert not (data / "environment-plans").exists()
    assert _snapshot(data) == before
    record_property("unchanged_files", len(before))


_ANALYSIS = ("discover", "list", "show", "save", "build", "run", "result", "export")


@native_client
@pytest.mark.parametrize("gateway", [(",".join("analysis." + name for name in _ANALYSIS), False)], indirect=True)
def test_codex_current_graph_with_same_id_can_be_saved_and_run_independently(
        gateway, tmp_path, tmp_path_factory, record_property):
    config, owner, cli, key = gateway
    data = tmp_path / "data"
    clients = tmp_path_factory.mktemp("same-graph-id")
    historical = seed_graph(data, graph_document(name="历史版"), created_by="alice")
    before = _snapshot(data)
    with _codex(config, clients / "编图") as (tools, call):
        assert set(tools) == {"analysis__" + verb for verb in _ANALYSIS}
        assert _payload(call("list")) == {"graphs": [], "capsules": []}
        rejected = call("save", graph=json.dumps(historical["document"]), create_only=True)
        assert rejected["isError"]
        assert json.loads(rejected["content"][0]["text"])["error"]["code"] == "invalid_graph"
        graph = _payload(call("discover"))["example"]["graph"]
        graph.update(graph_id=historical["graph_id"], name="门店实收")
        group, = [node for node in graph["nodes"] if node["operator"]["operator_id"] == "table.group"]
        group["params"] = {"group": "门店", "value": "实收"}
        saved = _payload(call("save", graph=json.dumps(graph), create_only=True))
        revision = saved["revision"]
        assert _payload(call("show", revision=revision)) == saved
        plan = _payload(call("build", revision=revision, inputs=json.dumps({"csv": CSV})))
        record = _payload(call("run", capsule=plan["capsule_id"]))
        ids = _read_groups(record)
        assert record["revision"] == revision and ids["capsule"] == plan["capsule_id"]
    assert _api(owner, "analysis.show", revision=revision)["error"]["code"] == "not_found"
    assert _api(owner, "analysis.result", **ids)["error"]["code"] == "not_found"
    assert _api(owner, "analysis.list")["result"] == {"graphs": [], "capsules": []}
    cli("mcp-token", "revoke", key)
    readonly, read_key = _select(cli, owner, "@results")
    with _codex(readonly, clients / "只读接续") as (tools, call):
        assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
        assert _payload(call("result", **ids)) == record
        bundle = _payload(call("export", **ids))
        assert bundle["result_sha256"] == record["result_sha256"]
        assert record["steps"][0]["outputs"]["groups"] == [
            {"group": "杭州", "count": 2, "sum": 44, "mean": 22},
            {"group": "苏州", "count": 1, "sum": 33, "mean": 33},
        ]
        assert set(bundle["files"]) == {"chart.svg", "report.txt"}
        assert "groups.json" not in bundle["files"]
        assert bundle["files"]["chart.svg"]["content"] == record["result"]["chart"]
        assert bundle["files"]["report.txt"]["content"] == record["result"]["report"]
        cli("mcp-token", "revoke", read_key)
        with pytest.raises(RuntimeError, match="401|Unauthorized"):
            call("result", **ids)

    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    assert cli("graph", "show", "--graph-id", "demo")["receipt"]["detail"]["graph"] == historical["document"]
    assert cli("analysis", "show", "--revision", revision) == saved
    assert cli("analysis", "export", "--capsule", ids["capsule"], "--run", ids["run"]) == bundle
    assert _snapshot(data) == before
    for field in ("revision", "capsule_id", "run_id", "result_sha256"):
        record_property(field, record[field])
