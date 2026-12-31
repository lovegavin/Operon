"""Real CLI, HTTP and MCP graph edits under docs/protocol/graph.md."""

import asyncio
from copy import deepcopy
import json
import subprocess
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from test_agent_canvas_loop import studio
from test_analysis_stdio_live import SOURCE, live_root
from test_mcp_agent_contracts import tool_json


def test_historical_canvas_selection_batch_and_undo(studio):
    ui, state, bootstrap = studio
    path = "/api/agent/sessions/" + state["id"]
    doc = state["workspace"]["active_id"]
    ui.post(path + "/presence", json={"document_id": doc, "nodes": ["pca"], "edges": []}).raise_for_status()
    context = ui.get(path + "/context").raise_for_status().json()
    assert context["selection"]["nodes"] == ["pca"]
    assert context["document_id"] == doc and context["name"] == bootstrap["demo"]["name"]
    params = {"dim": "feature", "n_components": 3, "output": "pcs"}
    payload = {"document_id": doc, "expected_revision": 0, "request_id": "canvas-test-batch", "commands": [
        {"op": "update_node", "id": "pca", "patch": {"params": params}},
        {"op": "configure", "patch": {"name": "Agent edited route"}},
    ]}
    ui.post(path + "/apply", json=payload).raise_for_status()
    changed = ui.get(path).raise_for_status().json()
    assert changed["revision"] == 1 and changed["history"][doc]["undo"] == 1
    graph = changed["workspace"]["documents"][0]["graph"]
    assert graph["name"] == "Agent edited route"
    assert next(node for node in graph["nodes"] if node["id"] == "pca")["params"] == params
    undo = {"document_id": doc, "expected_revision": 1}
    restored = ui.post(path + "/undo", json=undo).raise_for_status().json()
    assert restored["workspace"]["documents"][0]["graph"] == state["workspace"]["documents"][0]["graph"]
    conflict = ui.post(path + "/undo", json=undo)
    assert conflict.status_code == 409 and conflict.json()["code"] == "revision_conflict"


def test_cli_and_mcp_share_context_transactions_and_permissions(live_root):
    accounts, base, cli, api = live_root
    graph = cli("discover")["example"]["graph"]
    first = api("save", graph=json.dumps(graph))
    initial = first["revision"]
    edited = deepcopy(graph)
    edited["name"] = "收入复核"
    edited["nodes"][0]["params"] = {"group": "region", "value": "income"}
    scope = "analysis.discover,analysis.show,analysis.save"
    issued = accounts.issue_mcp_key("agent1", scope=scope)
    config = StdioServerParameters(command=sys.executable, cwd=str(SOURCE), args=[*base, "mcp", "serve"],
                                   env={"OPERONSI_MCP_TOKEN": issued["key"]})

    async def exercise_mcp():
        async with stdio_client(config) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = {tool.name for tool in (await client.list_tools()).tools}
            assert tools == {item.replace(".", "__") for item in scope.split(",")}
            assert (await tool_json(client, "analysis__discover"))["example"]["graph"] == graph
            assert await tool_json(client, "analysis__show", revision=initial) == first
            update = dict(graph=json.dumps(edited), base_revision=initial)
            changed = await tool_json(client, "analysis__save", **update)
            assert changed["graph"] == edited and changed["revision"] != initial
            assert await tool_json(client, "analysis__save", **update) == changed
            revision = changed["revision"]
            assert cli("show", revision=revision) == api("show", revision=revision) == changed
            assert len(api("list")["graphs"]) == 2
            capsule = api("build", revision=revision, inputs=json.dumps({"csv": "region,income\nEast,7\n"}))
            denied = await client.call_tool("analysis__run", {"capsule": capsule["capsule_id"]})
            assert denied.isError and json.loads(denied.content[0].text)["error"]["code"] == "scope_denied"
            assert cli("list")["capsules"][0]["runs"] == []

            def save(body):
                return subprocess.run([sys.executable, *base, "--json", "analysis", "save",
                                       "--graph-stdin", "--base-revision", revision], cwd=SOURCE,
                                      input=json.dumps(body).encode(), capture_output=True, timeout=30)

            restored = save(graph)
            assert restored.returncode == 0 and json.loads(restored.stdout) == first
            stale = save(dict(graph, name="Stale edit"))
            assert stale.returncode != 0
            error = json.loads(stale.stderr)["error"]
            assert error["code"] == "revision_conflict"
            assert error["details"] == {"graph_id": graph["graph_id"], "base_revision": revision,
                                        "current_revision": initial}
            assert {r["revision"]: r["current"] for r in api("list")["graphs"]} == {initial: True, revision: False}
            assert await tool_json(client, "analysis__show", revision=revision) == changed
            assert api("preview", capsule=capsule["capsule_id"])["revision"] == revision
            assert api("list")["capsules"][0]["runs"] == []

    try:
        asyncio.run(asyncio.wait_for(exercise_mcp(), timeout=75))
    finally:
        accounts.revoke_mcp_key(issued["key_id"])
