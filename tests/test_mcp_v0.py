"""Contracts for the catalog-driven MCP server (C1.9).

The tests walk the five gates in order: token, role, ticket, arguments, and the
CLI dispatch itself, plus the catalog-derived tool surface.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from operon import command_catalog, mcp_server
from operon.accounts import Accounts


def _root(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap()
    key = accounts.issue_mcp_key("admin")["key"]
    return root, accounts, key


def _inbox(root: Path) -> list[Path]:
    path = root / "data" / "mailbox" / "inbox"
    return sorted(path.glob("*.json")) if path.is_dir() else []


def _spec(command_id: str) -> mcp_server.ToolSpec:
    return next(spec for spec in mcp_server.tool_definitions() if spec.command.id == command_id)


def _ticket(accounts: Accounts, purpose: str) -> str:
    issued = accounts.issue_elevated("admin", purpose)
    return issued["token"] if isinstance(issued, dict) else issued


# -- tool surface -------------------------------------------------------------
def test_tool_surface_is_derived_from_the_catalog():
    catalog = command_catalog.load_catalog()
    specs = mcp_server.tool_definitions()
    expected = {command.id for command in catalog.commands if mcp_server.is_exposed(command)}
    assert {spec.command.id for spec in specs} == expected
    assert len(specs) == len(expected)
    assert len({spec.name for spec in specs}) == len(specs)
    for spec in specs:
        assert spec.name == mcp_server.tool_name(spec.command.id)
        if spec.command.ticket != "none":
            assert "ticket" in spec.input_schema["properties"]
            assert "ticket" in spec.input_schema["required"]


def test_root_surface_exposes_only_agent_queries():
    for spec in mcp_server.tool_definitions():
        if spec.command.owner != command_catalog.CATALOG_MODULE:
            continue
        assert spec.command.kind == "query", spec.command.id
        assert "agent" in spec.command.roles, spec.command.id


def test_dangerous_root_commands_are_not_tools():
    ids = {spec.command.id for spec in mcp_server.tool_definitions()}
    for command_id in (
        "account.create",
        "account.delete",
        "account.disable",
        "root.update",
        "mcp-token.issue",
        "elevated.issue",
        "remote.add",
        "auth.login",
    ):
        assert command_id not in ids


def test_schema_marks_ticket_and_file_requirements():
    install = _spec("slot-installer.install")
    required = set(install.input_schema["required"])
    assert {"file", "ticket"} <= required
    assert install.input_schema["properties"]["ticket"]["type"] == "string"

    run = _spec("run.run")
    assert "ticket" not in run.input_schema["properties"]
    assert "capsule" in run.input_schema["required"]


def test_build_server_lists_the_same_tools(tmp_path):
    from mcp.types import ListToolsRequest

    root, _accounts, key = _root(tmp_path)
    server = mcp_server.build_server(root, key)
    handler = server.request_handlers[ListToolsRequest]
    result = asyncio.run(handler(ListToolsRequest(method="tools/list")))
    tools = result.root.tools
    assert len(tools) == len(mcp_server.tool_definitions())
    assert {tool.name for tool in tools} == {spec.name for spec in mcp_server.tool_definitions()}


# -- token gate ---------------------------------------------------------------
def test_missing_token_is_unauthorized(tmp_path):
    root, _accounts, _key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, None, "root.status")
    assert result["error"]["code"] == "unauthorized"
    assert _inbox(root) == []


def test_invalid_token_is_unauthorized(tmp_path):
    root, _accounts, _key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, "mcp.deadbeef.not-a-secret", "root.status")
    assert result["error"]["code"] == "unauthorized"


def test_query_round_trip_through_the_cli(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "root.status")
    assert "error" not in result
    assert result["data_root"] == str(root / "data")
    assert result["mode"]


def test_version_tool_reaches_a_verbless_family(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "version.version")
    assert "error" not in result, result
    assert result.get("product") == "0.0.0"
    assert result.get("protocols", {}).get("capsule") == 1
def test_serve_requires_a_token(tmp_path, capsys):
    assert mcp_server.serve([]) == 2
    assert "mcp_token_required" in capsys.readouterr().err


# -- role gate ----------------------------------------------------------------
def test_role_without_capability_is_denied(tmp_path):
    root, accounts, _key = _root(tmp_path)
    # The account store only knows admin/user today; the catalog's agent role
    # is not storable yet, so the denial is proven with a user account.
    accounts.create("user1", role="user")
    user_key = accounts.issue_mcp_key("user1")["key"]
    plan = tmp_path / "plan.json"
    plan.write_text("{}", encoding="utf-8")
    result = mcp_server.dispatch_tool(
        root, user_key, "library-installer.install", {"file": str(plan)}
    )
    assert result["error"]["code"] == "permission_denied"


# -- ticket gate --------------------------------------------------------------
def test_ticket_required_before_any_side_effect(tmp_path):
    root, _accounts, key = _root(tmp_path)
    plan = tmp_path / "plan.json"
    plan.write_text("{}", encoding="utf-8")
    result = mcp_server.dispatch_tool(root, key, "slot-installer.install", {"file": str(plan)})
    assert result["error"]["code"] == "ticket_required"
    assert _inbox(root) == []


def test_ticket_is_consumed_once(tmp_path):
    root, accounts, key = _root(tmp_path)
    ticket = _ticket(accounts, "slot-installer.install")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"tree": str(tmp_path / "missing-tree")}), encoding="utf-8")
    first = mcp_server.dispatch_tool(
        root, key, "slot-installer.install", {"file": str(plan), "ticket": ticket}
    )
    assert isinstance(first, dict)
    # The ticket passed; the file itself is rejected by the slot installer.
    assert first["error"]["code"] == "slot_package_invalid"
    second = mcp_server.dispatch_tool(
        root, key, "slot-installer.install", {"file": str(plan), "ticket": ticket}
    )
    assert second["error"]["code"] == "ticket_consumed"


def test_ticket_bound_to_another_command_is_refused(tmp_path):
    root, accounts, key = _root(tmp_path)
    ticket = _ticket(accounts, "run.run")
    plan = tmp_path / "plan.json"
    plan.write_text("{}", encoding="utf-8")
    result = mcp_server.dispatch_tool(
        root, key, "slot-installer.install", {"file": str(plan), "ticket": ticket}
    )
    assert result["error"]["code"] == "ticket_binding_mismatch"


# -- argument gate ------------------------------------------------------------
def test_unknown_argument_is_rejected(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "run.run", {"bogus": 1})
    assert result["error"]["code"] == "invalid_arguments"


def test_missing_required_argument_is_rejected(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "run.run", {})
    assert result["error"]["code"] == "invalid_arguments"


def test_unknown_tool_is_refused(tmp_path):
    root, _accounts, key = _root(tmp_path)
    result = mcp_server.dispatch_tool(root, key, "operon.noop")
    assert result["error"]["code"] == "tool_unknown"


# -- module view --------------------------------------------------------------
def test_module_filter_limits_the_tool_list():
    specs = mcp_server.tool_definitions(module="graph")
    assert specs
    assert all(spec.command.id.startswith("graph.") for spec in specs)


def test_unknown_module_is_refused():
    with pytest.raises(mcp_server.ToolError) as raised:
        mcp_server.tool_definitions(module="nope")
    assert raised.value.code == "module_unknown"
