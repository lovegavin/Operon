"""Contracts for the thin module-mcp entry (C1.9).

The old 11 tests pinned the deleted static module tools; this file pins the new
behaviour: one catalog-driven tool list, the module view, and the delegation to
the unified server.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from operon import mcp_server, module_cli, module_mcp
from operon.accounts import Accounts


def test_serve_without_module_prints_usage(capsys):
    assert module_mcp.serve([]) == module_cli.EXIT_USAGE
    assert "usage: operon module-mcp --module NAME" in capsys.readouterr().err


def test_tool_definitions_filter_by_module():
    specs = module_mcp.tool_definitions("graph")
    assert {spec.command.id for spec in specs} == {"graph.list", "graph.save", "graph.delete"}


def test_unknown_module_raises_module_unknown():
    with pytest.raises(mcp_server.ToolError) as raised:
        module_mcp.tool_definitions("nope")
    assert raised.value.code == "module_unknown"


def test_call_module_command_requires_a_token(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    result = module_mcp.call_module_command(root, None, "graph", "list")
    assert result["error"]["code"] == "unauthorized"


def test_call_module_command_reaches_the_cli(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap()
    key = accounts.issue_mcp_key("admin")["key"]
    result = module_mcp.call_module_command(root, key, "graph", "list")
    assert isinstance(result, dict)
    assert "error" not in result
