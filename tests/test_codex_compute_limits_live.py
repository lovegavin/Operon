"""Real Codex MCP allocation and readback against an isolated loopback gateway."""

import json

import pytest

from test_analysis_http_mcp import gateway
from test_codex_mcp_live import _codex, _payload, native_client


@native_client
@pytest.mark.parametrize("gateway", [("account.compute-usage", False)], indirect=True)
def test_codex_scoped_allocation_with_independent_owner_approval(gateway, tmp_path):
    reader, web, cli, key_id = gateway
    limits = dict(max_plan_bytes=999999, max_runs=7, max_running=1, step_budget=105)
    purpose = "account.set-compute-limits:alice:999999:7:1:105"

    def approve(label):
        reply = web.post("/api/elevated", json={"purpose": label, "password": "Owner-Test-12345"})
        return reply.raise_for_status().json()["ticket"]

    def change_grant(verb):
        cmd = "account." + verb + "-compute"
        result = web.post("/api/execute", json={"command": cmd, "args": {"name": "alice"},
                                               "ticket": approve(cmd + ":alice")}).raise_for_status().json()
        assert result["ok"] and result["receipt_id"].startswith("rcp1_")
        assert result["result"] == {"username": "alice", "compute_granted": verb == "grant"}

    def select(key):
        result = web.post("/api/mcp-service", json={"key_id": key}).raise_for_status().json()
        assert result["capability"]["effective_key_id"] == key

    change_grant("grant")
    issued = cli("mcp-token", "issue", "--account", "owner", "--scope", "account.set-compute-limits,account.list")
    writer = issued["mcp_config"]["mcpServers"]["operon"]
    select(issued["key_id"])
    with _codex(writer, tmp_path / "独立审批", family="account") as (tools, call):
        assert set(tools) == {"account__list", "account__set_compute_limits"}
        assert "ticket" in tools["account__set_compute_limits"]["inputSchema"]["required"]
        ticket = approve(purpose)
        args = dict(name="alice", ticket=ticket, **limits)

        def apply(**changes):
            reply = call("set_compute_limits", **{**args, **changes})
            if ticket in json.dumps(reply):
                pytest.fail("The MCP allocation returned its approval credential", pytrace=False)
            return reply

        denied = apply(max_runs=8)
        assert denied["isError"] and "ticket_binding_mismatch" in denied["content"][0]["text"]
        assert _payload(apply()) == {"username": "alice", "limits": limits, "cost": None, "analysis_submission": False}
        duplicate = apply()
        assert duplicate["isError"] and "ticket_consumed" in duplicate["content"][0]["text"]
        rows = {row["username"]: row for row in _payload(call("list"))["accounts"]}
        assert rows["alice"]["compute_limits"] == limits and rows["owner"]["compute_limits"] is None
    select(key_id)
    cli("mcp-token", "revoke", issued["key_id"])
    assert web.post("/mcp", headers=writer["headers"], json={}).status_code == 401
    with _codex(reader, tmp_path / "本人查询", family="account") as (tools, call):
        assert set(tools) == {"account__compute_usage"}
        usage = _payload(call("compute_usage"))
        assert usage == dict(username="alice", compute_granted=True, limits=limits, exceeded=[],
                             usage=dict(stored_plan_bytes=0, accepted_runs=0, queued=0, running=0,
                                        reserved_steps=0, recorded_steps=0, interrupted_steps=0),
                             cost=None, analysis_submission=False)
        cli("logout")
        cli("login", "--user", "alice", "--password-stdin", stdin="Alice-Test-12345\n")
        assert cli("account", "compute-usage") == usage
        change_grant("revoke")
        assert _payload(call("compute_usage")) == dict(username="alice", compute_granted=False,
                                                       limits=None, usage=None, exceeded=None,
                                                       cost=None, analysis_submission=False)
