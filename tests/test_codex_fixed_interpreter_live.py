"""Real Codex and MCP coverage for docs/protocol/README.md and capsule-run.md."""

import asyncio
from hashlib import sha256
import json
import zipfile

import httpx
import pytest

from test_analysis_http_mcp import connect, gateway
from test_codex_mcp_live import CSV, _codex, _payload, _read_groups, native_client


def _check_catalog(tools):
    assert {"analysis__group", "analysis__result", "analysis__export"} <= tools.keys()
    assert not any(name.startswith(("slot_installer__", "slot_build__", "slot_pack__", "slot__"))
                   for name in tools)


def _check_unknown(name, text):
    error = json.loads(text)["error"]
    assert error["code"] == "tool_unknown" and name in error["message"]


@native_client
@pytest.mark.parametrize("gateway", [("*", False)], indirect=True)
def test_codex_retired_slot_calls_leave_no_install_and_analysis_remains_readable(
        gateway, tmp_path, tmp_path_factory, record_property):
    agent, admin, cli, agent_key = gateway
    clients = tmp_path_factory.mktemp("fixed-client")
    issued = cli("mcp-token", "issue", "--account", "owner", "--scope", "*")
    owner = issued["mcp_config"]["mcpServers"]["operon"]
    admin.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()

    source = tmp_path / "source"
    source.mkdir()
    package = source / "example.zip"
    with zipfile.ZipFile(package, "x") as archive:
        archive.writestr("example.txt", b"fixture")
    original = package.read_bytes()
    destination = tmp_path / "output"
    retired = {
        "slot-installer": {"list": {}, "install": {"file": str(package)},
                           "uninstall": {"name": "example", "version": "1.0.0"}},
        "slot-build": {"build": {"source": str(source), "out": str(destination)}},
    }

    for module, commands in retired.items():
        family = module.replace("-", "_")
        with _codex(owner, clients / module, family=family) as (tools, call):
            _check_catalog(tools)
            assert "account__create" in tools
            for verb, args in commands.items():
                name = family + "__" + verb
                reply = call(verb, **args)
                assert reply["isError"]
                _check_unknown(name, reply["content"][0]["text"])
                record_property(name, "tool_unknown")

    # Exercise both the tool spelling and the gateway's dotted command alias.
    async def verify_gateway():
        async with connect(owner) as (session, _):
            for module, commands in retired.items():
                for verb, args in commands.items():
                    for name in (module.replace("-", "_") + "__" + verb, module + "." + verb):
                        reply = await session.call_tool(name, args)
                        assert reply.isError
                        _check_unknown(name, reply.content[0].text)

    asyncio.run(asyncio.wait_for(verify_gateway(), timeout=30))
    assert not list((tmp_path / "data" / "mailbox").rglob("*.json"))
    assert list(source.iterdir()) == [package] and package.read_bytes() == original
    assert not destination.exists()
    for path in ("data/slots", "slots", "staging", "trees.json", "trees"):
        assert not (tmp_path / path).exists()

    admin.post("/api/mcp-service", json={"key_id": agent_key}).raise_for_status()
    cli("mcp-token", "revoke", issued["key_id"])
    with _codex(agent, clients / "analysis") as (tools, call):
        _check_catalog(tools)
        assert "account__create" not in tools
        record = _payload(call("group", csv=CSV, group="门店", value="实收"))
        ids = _read_groups(record)
        bundle = _payload(call("export", **ids))
        assert bundle["result_sha256"] == record["result_sha256"]
    cli("mcp-token", "revoke", agent_key)

    plan_path, = (tmp_path / "data" / "analysis").glob("*/capsules/*/plan.json")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["capsule_id"] == ids["capsule"]
    assert set(plan) == {"capsule_id", "files", "manifest"}
    files = plan["files"]
    assert {path.split("/")[0] for path in files} == {"asset-plan.json", "graph.json", "operators", "inputs"}
    assert plan["manifest"] == {path: sha256(value.encode()).hexdigest() for path, value in files.items()}
    graph = json.loads(files["graph.json"])
    refs = [node["operator"] for node in graph["nodes"]]
    implementations = {"{library_id}@{library_version}:{operator_id}".format(**ref): ref for ref in refs}
    assets = json.loads(files["asset-plan.json"])
    assert assets["source"]["type"] == "capsule"
    assert assets["source"]["implementations"] == implementations
    assert assets["entries"] == [] and assets["bytes_total"] == 0
    assert assets["operators"] == {name: [] for name in implementations}
    notes = [text for path, text in files.items() if path.endswith("/operator.md")]
    assert len(notes) == len(implementations) == 3
    assert {note.splitlines()[0] for note in notes} == {f"# `{name}`" for name in implementations}
    record_property("asset_plan_sha256", plan["manifest"]["asset-plan.json"])
    record_property("operator_descriptions", len(notes))

    cli("logout")
    cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
    with httpx.Client(base_url=agent["url"].removesuffix("/mcp"), trust_env=False) as web:
        login = web.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
        for verb, expected in (("result", record), ("export", bundle)):
            assert cli("analysis", verb, "--capsule", ids["capsule"], "--run", ids["run"]) == expected
            response = web.post("/api/execute", json={"command": "analysis." + verb, "args": ids})
            assert response.raise_for_status().json()["result"] == expected
    for key in ("capsule_id", "run_id", "result_sha256"):
        record_property(key, record[key])
