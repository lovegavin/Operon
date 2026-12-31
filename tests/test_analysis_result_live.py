"""Read successful and failed runs across processes under docs/protocol/capsule-run.md."""

import asyncio
import json
import ssl

import pytest

from operonsi import analysis
from test_analysis_http_mcp import _group_graph, _stage, connect, gateway
from test_analysis_surfaces import provisioned


@pytest.mark.parametrize("gateway", [("analysis.result", True)], indirect=True)
@pytest.mark.usefixtures("provisioned")
def test_result_inspection_cli_https_and_read_only_mcp(gateway, tmp_path, record_property):
    config, web, cli, _ = gateway
    verify = ssl.create_default_context(cafile=str(tmp_path / "data/tls/ca.pem"))
    login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
    headers = {"Authorization": "Bearer " + login.raise_for_status().json()["token"]}

    def post(verb, **args):
        return web.post("/api/execute", headers=headers, json={"command": "analysis." + verb, "args": args})

    removed = post("group", csv="team,total\nEast,7\n", group="team", value="total")
    assert removed.status_code == 404 and removed.json()["error"]["code"] == "unknown_command"
    graph = _group_graph(cli("analysis", "discover"), "team", "total")
    saved = cli("analysis", "save", graph=graph, create_only=True)

    def run(value):
        item = _stage(web, f"team,total\nEast,{value}\n", name=f"team-{value}.csv")
        packed = post("build-files", revision=saved["revision"], files={"csv": item}).raise_for_status().json()
        assert packed["ok"], packed.get("error")
        return post("run", capsule=packed["result"]["capsule_id"]).raise_for_status().json()

    failed = run("wrong")
    assert not failed["ok"] and failed["error"]["code"] == "step_failed"
    failure = failed["error"]["detail"]
    success = run("7")["result"]
    assert success["status"] == "succeeded"
    assert success["result"].keys() == {"chart", "report"}
    assert success["result_sha256"] == analysis._digest(success["result"])
    grouped, chart, report = success["steps"]
    assert grouped["outputs"] == {"groups": [{"group": "East", "count": 1, "sum": 7, "mean": 7}]}
    assert grouped["port_sha256"].keys() == {"groups", "form"}
    assert grouped["port_sha256"]["groups"] == analysis._digest(grouped["outputs"]["groups"])
    assert chart["outputs"] == {"svg": success["result"]["chart"]}
    assert report["outputs"] == {"report": success["result"]["report"]}
    assert cli("logout")["ok"]
    assert cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")["account"]["username"] == "alice"
    before = cli("analysis", "list")

    async def inspect():
        async with connect(config, verify) as (session, call):
            tool, = (await session.list_tools()).tools
            assert tool.name == "analysis__result"
            assert set(tool.inputSchema["required"]) == {"capsule", "run"}
            assert tool.inputSchema["properties"]["include_failed"]["type"] == "boolean"
            for item in (failure, success):
                lookup = {"capsule": item["capsule_id"], "run": item["run_id"]}
                args = ("analysis", "result", "--capsule", lookup["capsule"], "--run", lookup["run"])
                result = cli(*args, "--include-failed")
                body = post("result", **lookup, include_failed=True).raise_for_status().json()
                assert body["ok"] and body["exit_code"] == 0 and body["result"] == result
                assert await call("result", **lookup, include_failed=True) == result
                if item["status"] == "succeeded":
                    assert result == {"record": success}
                    assert cli(*args) == await call("result", **lookup, include_failed=False) == success
                    continue
                record = result["record"]
                assert record["status"] == "failed" and record["run_id"] == failure["run_id"]
                assert record["error"]["code"] == "step_failed" and "result" not in record
                for value in ("true", 1, None):
                    invalid = dict(lookup, include_failed=value)
                    response = post("result", **invalid)
                    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_argument"
                    denied = await session.call_tool(tool.name, invalid)
                    assert denied.isError and "steps" not in denied.content[0].text

    asyncio.run(asyncio.wait_for(inspect(), timeout=45))
    assert cli("analysis", "list") == before
    record_property("live_inspection", json.dumps({
        "failed": failure["run_id"], "succeeded": success["run_id"], "scope": "analysis.result",
        "result_sha256": success["result_sha256"], "reader_ports": grouped["port_sha256"],
        "surfaces": ["cli", "https", "mcp"], "history_unchanged": True,
    }))
