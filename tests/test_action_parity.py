"""Audit historical HTTP adapters separately from the active command catalog."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from operon import action_cli, action_mcp
from test_studio_capsule_history import _snapshot, archive, studio
from operon.action_registry import (
    ACTIONS,
    ActionError,
    GENERATED_PATH,
    GROUPS,
    ROUTE_ACTIONS,
    _render_generated,
    check,
    derive_route_actions,
    parity_report,
    resolve,
    scanned_routes,
    route_owner,
    ui_route_diff,
)

REPO = Path(__file__).resolve().parents[1]
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.[a-z0-9_]+$")


def _flag(name: str) -> str:
    return "--" + name.replace("_", "-")


def _sample(action, param):
    if param.type == "integer":
        return "1"
    if param.type == "number":
        return "1.5"
    if param.type == "array":
        return "[]"
    if param.type == "object":
        return "{}"
    if param.type == "boolean":
        return True
    return f"sample-{param.name}"


def _tokens(action) -> list[str]:
    tokens: list[str] = []
    for param in action.params:
        if not param.required:
            continue
        value = _sample(action, param)
        if param.type == "boolean":
            tokens.append(_flag(param.name))
        else:
            tokens.extend([_flag(param.name), value])
    return tokens


@pytest.fixture(scope="session")
def app_route_paths(tmp_path_factory) -> set[tuple[str, str]]:
    """Paths registered on the real studio app (the UI's own route table)."""
    if os.environ.get("OPERON_PARITY_SKIP_APP") == "1":
        pytest.skip("OPERON_PARITY_SKIP_APP=1")
    pytest.importorskip("fastapi")
    from src.web.api import create_app
    from src.web.service import Settings

    tmp = tmp_path_factory.mktemp("operon-parity")
    app = create_app(Settings(tmp, tmp / "studio", REPO / "frontend" / "dist",
                              testing=True, code_root=REPO, desktop=True))
    return {(method, route.path) for route in app.routes for method in getattr(route, "methods", ())}


@pytest.fixture(scope="session")
def gateway_route_paths(app_route_paths, tmp_path_factory) -> set[tuple[str, str]]:
    """Paths registered on the loopback gateway app (a second, smaller app)."""
    from operon.gateway_app import create_gateway_app

    root = tmp_path_factory.mktemp("operon-gateway-parity")
    app = create_gateway_app(root=root / "pool")
    return {(method, route.path) for route in app.routes for method in getattr(route, "methods", ())}


def _scanned() -> list[dict]:
    return [row for row in scanned_routes() if row.get("path") and route_owner(row) == "action"]


def test_check_reports_clean_parity():
    report = check()
    assert report["ok"], report["errors"]
    assert report["unresolved_routes"] == 0
    assert report["parity"]["no_ui"] == []
    assert report["parity"]["no_cli"] == []
    assert report["parity"]["no_mcp"] == []


def test_every_http_route_is_catalogued():
    """Account for every eligible historical route, including aliases."""
    covered = {(action.method, path)
               for action in ACTIONS.values() if not action.blocked
               for path in action.http_paths}
    missing = [row for row in _scanned() if (row["method"], row["path"]) not in covered]
    detail = "\n".join(f"{row['method']} {row['path']} ({row['file']}:{row.get('line')})"
                       for row in missing[:20])
    assert not missing, f"{len(missing)} routes have no catalogued action:\n{detail}"


def test_every_action_path_exists_on_the_app(app_route_paths, gateway_route_paths):
    """(d) Reverse direction: the catalog must not invent transport."""
    for action in ACTIONS.values():
        for path in action.http_paths:
            key = (action.method, path)
            if path.startswith("/api/gateway/"):
                assert key in gateway_route_paths, action.id
            else:
                assert key in app_route_paths, action.id
                if action.permission == "pool:read":
                    assert key in gateway_route_paths, action.id


def test_current_root_and_retired_paths_never_become_generic_tools(tmp_path):
    from src.web.v0 import create_app

    routes = scanned_routes()
    current = {(row["method"], row["path"]) for row in routes if route_owner(row) == "root"}
    app = create_app(tmp_path, accept_capsules=True)
    assert current == {(method, route.path) for route in app.routes
                       for method in getattr(route, "methods", ()) if route.path not in
                       {app.openapi_url, app.docs_url, app.swagger_ui_oauth2_redirect_url, app.redoc_url}}
    assert ("POST", "/api/execute") in current
    historical = {(row["method"], row["path"]) for row in routes if route_owner(row) == "action"}
    retired = {(row["method"], row["path"]) for row in routes if route_owner(row) == "retired"}
    assert {("POST", "/api/jobs"), ("POST", "/api/v1/jobs"),
            ("POST", "/api/agent/sessions/{session}/run")} <= retired
    assert {("GET", "/api/jobs"), ("GET", "/api/v1/jobs")} <= historical
    assert {"run.submit_job", "run.job_post"}.isdisjoint(ACTIONS)
    assert {("POST", "/api/studio/plans"), ("POST", "/api/studio/plans/import"),
            ("PUT", "/api/studio/plans/{draft_id}"), ("PATCH", "/api/studio/plans/{draft_id}"),
            ("POST", "/api/studio/plans/{draft_id}/validate"), ("POST", "/api/studio/plans/{draft_id}/publish"),
            ("POST", "/api/v1/assets/plans"), ("PATCH", "/api/v1/assets/plans/{identifier}"),
            ("POST", "/api/v1/assets/plans/{identifier}/install")} <= retired
    assert {"assets.plan_publish", "assets.install_asset_plan", "assets.update_asset_plan",
            "studio.plan_create", "studio.plan_import", "studio.plan_save", "studio.plan_save_put",
            "studio.plan_validate", "studio.plan_publish"}.isdisjoint(ACTIONS)
    assert {"assets.plans_list", "assets.plan_show", "assets.delete_asset_plan", "assets.verify_asset_plan",
            "assets.preflight_asset_plan", "studio.plans", "studio.plan_show", "studio.published_show"} <= set(ACTIONS)
    assert {("POST", "/api/pool/plans"), ("POST", "/api/pool/plans/{tree_fp}/{scope}/{sha}/revoke"),
            ("POST", "/api/remote/{key}/install"), ("POST", "/api/v1/remotes/{key}/install")} <= retired
    for action in [*ACTIONS.values(), *derive_route_actions()]:
        for path in action.http_paths:
            key = (action.method, path)
            assert key not in retired
            assert key not in current - historical
    assert ui_route_diff()["ui_routes"] > 0
    assert ui_route_diff()["missing"] == []


def test_every_action_has_cli_and_mcp_entry():
    """(b) Both generated surfaces expose every action id."""
    tools = action_mcp.build_tools(lambda action_id, values: {})
    for action in ACTIONS.values():
        assert action_cli.resolve(action.id) is action
        assert "cli" in action.surfaces and "mcp" in action.surfaces
        parser = action_cli.build_action_parser(action)
        options = {option for item in parser._actions for option in item.option_strings}
        for param in action.params:
            assert _flag(param.name) in options, f"{action.id} lacks {_flag(param.name)}"
        assert action_mcp.tool_name(action) in tools, f"{action.id} has no MCP tool"
    assert len(tools) == len(ACTIONS)


def test_cli_parses_catalogued_parameters():
    action = next(item for item in ACTIONS.values()
                  if not item.blocked and any(param.required for param in item.params))
    values = action_cli.parse_action_args(action, _tokens(action))
    for param in action.params:
        if param.required:
            assert param.name in values

    required = next(param for param in action.params if param.required)
    with pytest.raises(action_cli.ActionError) as caught:
        action_cli.parse_action_args(action, [])
    assert caught.value.code == "missing_parameter"
    assert caught.value.details["parameter"] == required.name


def test_cli_aliases_are_registry_driven():
    from operon.cli import parser

    aliases = action_cli.alias_map()
    assert aliases, "no aliases declared"
    root = parser()
    for (group, verb), action_id in aliases.items():
        assert group in GROUPS
        assert resolve(action_id).id == action_id
        assert verb not in _group_verbs(root, group), (
            f"alias {group} {verb} would shadow an existing CLI command")


def test_mcp_schemas_match_the_catalog():
    calls: list[tuple[str, dict]] = []

    def invoke(action_id: str, values: dict) -> dict:
        calls.append((action_id, values))
        return {"ok": True}

    tools = action_mcp.build_tools(invoke)
    for action in ACTIONS.values():
        schema = action_mcp.input_schema(action)
        assert set(schema["properties"]) == {param.name for param in action.params}
        assert set(schema.get("required", [])) == {p.name for p in action.params if p.required}
        assert schema["additionalProperties"] is False
        name = action_mcp.tool_name(action)
        assert tools[name](**_required_values(action)) == {"ok": True}
        assert calls[-1][0] == action.id
        sent = {key for key, value in calls[-1][1].items() if value is not None}
        assert sent == {p.name for p in action.params if p.required}


def test_mcp_discovery_tool_finds_actions():
    tool = action_mcp.catalog_tool()
    listing = tool(group="library")
    assert listing["count"] >= 1
    assert all(row["group"] == "library" for row in listing["actions"])
    described = tool(query="library.install")
    assert described["id"] == "library.install"
    assert described["schema"]["required"] == ["path"]


def test_generated_layer_is_reproducible():
    content = _render_generated(derive_route_actions())
    assert GENERATED_PATH.read_text(encoding="utf-8") == content, (
        "operon/action_routes_generated.py is stale: "
        "run python -m operon.action_registry --sync-routes")
    assert len(ROUTE_ACTIONS) == len(derive_route_actions())


def test_ids_are_well_formed_and_unique():
    seen: set[str] = set()
    for action in ACTIONS.values():
        assert ID_PATTERN.match(action.id), action.id
        assert action.id not in seen
        seen.add(action.id)
        assert action.id.split(".", 1)[0] == action.group, action.id
        names = [param.name for param in action.params]
        assert len(names) == len(set(names)), action.id
        if action.blocked:
            assert action.blocked.strip()
            # A blocked action may keep its intended route as a plan, but it must
            # never reach the transport: dispatch fails fast with action_blocked.
            if action.method:
                assert action.path, action.id
                with pytest.raises(ActionError) as blocked_error:
                    action_cli.perform(action, {}, None)
                assert blocked_error.value.code == "action_blocked", action.id
    assert {action_mcp.tool_name(item) for item in ACTIONS.values()} == set(
        action_mcp.build_tools(lambda action_id, values: {}))


def test_parity_report_matches_catalog():
    report = parity_report()
    blocked = {item["id"] for item in report["blocked"]}
    assert blocked == {action.id for action in ACTIONS.values() if action.blocked}
    assert report["no_cli"] == [] and report["no_mcp"] == []
    assert report["source"] == "routes"


def test_registry_check_command_is_green():
    result = subprocess.run(
        [sys.executable, "-m", "operon.action_registry", "--check", "--json"],
        cwd=REPO, capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    assert '"ok": true' in result.stdout


def test_actions_list_outputs_the_catalog():
    payload = action_cli.prepare_actions(SimpleNamespace(list=True, group=None, json=True))
    assert payload["count"] == len(ACTIONS)
    assert {row["id"] for row in payload["actions"]} == set(ACTIONS)
    grouped = action_cli.prepare_actions(
        SimpleNamespace(list=True, group="library", json=True))
    assert all(row["group"] == "library" for row in grouped["actions"])
    with pytest.raises(action_cli.ActionError):
        action_cli.prepare_actions(
            SimpleNamespace(list=True, group="nope", json=True))


def _required_values(action) -> dict:
    return {param.name: _sample(action, param)
            for param in action.params if param.required}


def _group_verbs(root, group: str) -> set[str]:
    """Verbs an existing CLI group already handles (subcommands or --action)."""
    import argparse

    parser = None
    for item in root._actions:
        if isinstance(item, argparse._SubParsersAction):
            parser = item.choices.get(group)
            break
    if parser is None:
        return set()
    verbs: set[str] = set()
    for item in parser._actions:
        if isinstance(item, argparse._SubParsersAction):
            verbs |= set(item.choices)
        elif getattr(item, "dest", None) == "action" and item.choices:
            verbs |= set(item.choices)
    return verbs


def test_check_exit_code_is_nonzero_when_errors_exist(monkeypatch):
    """`--check` must fail the process whenever it reports an error."""
    from operon import action_registry as registry

    # Real check() path: a stale generated layer is an error, so the process fails.
    monkeypatch.setattr(registry, "_generated_is_stale", lambda root=None: True)
    assert registry.main(["--check", "--json"]) == 1

    # And a clean report must succeed (exit-code plumbing only, no filesystem scan).
    monkeypatch.setattr(registry, "check", lambda root=None: {"ok": True, "errors": []})
    assert registry.main(["--check", "--json"]) == 0


def test_scanner_recurses_into_new_web_packages(tmp_path):
    """A route package added under src/web/ joins the catalog without a scanner edit."""
    from operon import action_registry as registry

    nested = tmp_path / "src/web/nested/new_api.py"
    nested.parent.mkdir(parents=True)
    nested.write_text(
        "def build(app):\n"
        "    @app.post('/api/nested/ping')\n"
        "    def nested_ping():\n"
        "        return {}\n",
        encoding="utf-8")
    rows = registry.scanned_routes(tmp_path)
    assert [(row["method"], row["path"]) for row in rows] == [("POST", "/api/nested/ping")]
    assert registry._route_files(tmp_path) == [nested]


def test_every_route_module_under_src_web_is_scanned():
    from operon import action_registry as registry

    scanned = {path.resolve() for path in registry._route_files()}
    modules = [path for path in (REPO / "src/web").rglob("*.py")
               if "__pycache__" not in path.parts and path.name != "__init__.py"]
    assert modules
    for path in modules:
        assert path.resolve() in scanned, path


def test_route_accounting_reconciles_with_the_scanner(tmp_path):
    """Legacy duplicate paths are counted, not silently folded into actions."""
    from operon import action_registry as registry

    api = tmp_path / "src/web/dup_api.py"
    api.parent.mkdir(parents=True)
    api.write_text(
        "def build(app):\n"
        "    @app.get('/api/health')\n"
        "    @app.get('/api/v1/health')\n"
        "    def health_alias():\n"
        "        return {}\n"
        "    @app.get('/api/ping')\n"
        "    def ping():\n"
        "        return {}\n",
        encoding="utf-8")
    rows = registry.scanned_routes(tmp_path)
    handlers = {(row.get("file"), row.get("function"), row["method"]) for row in rows}
    assert len(rows) == 3
    assert len(handlers) == 2
    assert len(rows) - len(handlers) == 1

    report = check()
    assert report["route_handlers"] <= report["routes"]
    assert report["legacy_paths"] == report["routes"] - report["route_handlers"]
    assert report["generated"] >= 1
    assert report["root_routes"] >= 32
    assert report["retired_routes"] >= 4


def test_history_tools_use_real_studio_and_recheck_revoked_key(studio, archive, tmp_path, monkeypatch):
    from mcp.server.fastmcp import FastMCP
    from mcp.shared.memory import create_connected_server_and_client_session
    from pool_history import history, snapshot
    from test_studio_capsule_history import CAP, _login

    monkeypatch.delenv("OPERON_MCP_ACTIONS", raising=False)
    accounts = studio.app.state.accounts
    studio.headers.update(_login(studio, "admin"))
    admission = tmp_path / "admission"
    saved = history(admission, "tree-a", "asset", {"id": "sensitive"})
    before = _snapshot(archive), snapshot(admission / "pool")
    expected = {"studio.capsules", "studio.capsule_show", "studio.capsule_asset_plan", "studio.remote_jobs",
                "pool.plan_list", "pool.plan_get", "pool.instruction_issue"}
    issued = accounts.issue_mcp_key("admin", scope=",".join(sorted(expected)))
    client = SimpleNamespace(scopes=["context", "edit"], http=studio, mcp_key=issued["key"],
                             account={"username": "admin", "role": "admin", "status": "active"})
    server = FastMCP("operon-history")
    names = action_mcp.register_action_tools(server, client)
    assert set(names) == {name.replace(".", "_") for name in expected}

    async def journey():
        async with create_connected_server_and_client_session(server) as session:
            tools = {tool.name: tool.inputSchema for tool in (await session.list_tools()).tools}
            assert set(tools) == set(names) | {"operon_actions"}
            assert tools["pool_instruction_issue"]["properties"]["op"]["const"] == "asset.query"

            async def call(name, **args):
                reply = await session.call_tool(name, args)
                assert not reply.isError, reply.content
                assert "sensitive" not in str(reply.content)
                return json.loads(reply.content[0].text)

            assert {row["id"] for row in (await call("operon_actions"))["actions"]} == expected
            listing = (await call("studio_capsules"))["result"]
            assert listing["capsules"][0]["capsule_id"] == CAP
            assert not (await call("studio_capsule_show", capsule_id=CAP))["result"]["runnable"]
            assert (await call("studio_capsule_asset_plan", capsule_id=CAP))["result"]["bytes"] > 0
            assert (await call("studio_remote_jobs"))["result"]["jobs"][0]["job_id"] == "job-1"
            query = (await call("pool_plan_list", scope="asset", tree="tree-a"))["result"]
            assert query == action_cli.run_action("pool.plan_list", ["--scope", "asset", "--tree", "tree-a"], client)
            assert query["plans"][0]["plan_id"] == saved["plan_id"]
            document = (await call("pool_plan_get", tree_fp="tree-a", scope="asset", sha=saved["plan_sha256"]))["result"]
            assert document["plan_id"] == saved["plan_id"]
            answer = await call("pool_instruction_issue", op="asset.query", plan_id=saved["plan_id"])
            assert answer["result"]["result"]["count"] == 0
            for op in ("asset.install", "capsule.run", "run"):
                rejected = await session.call_tool("pool_instruction_issue", {"op": op, "plan_id": saved["plan_id"]})
                assert rejected.isError
            client.scopes = ["context"]
            assert (await call("operon_actions"))["count"] == len(expected) - 1
            assert (await session.call_tool("pool_instruction_issue", {
                "op": "asset.query", "plan_id": saved["plan_id"]})).isError
            accounts.revoke_mcp_key(issued["key_id"])
            assert (await call("operon_actions"))["actions"] == []
            for name in ("studio_capsules", "pool_plan_list"):
                rejected = await session.call_tool(name, {})
                assert rejected.isError and CAP not in str(rejected.content)

    asyncio.run(journey())
    assert before == (_snapshot(archive), snapshot(admission / "pool"))


def test_history_without_bound_admin_and_generated_aliases_deny_before_http(tmp_path, monkeypatch):
    from operon.accounts import Accounts

    monkeypatch.delenv("OPERON_ROOT", raising=False)
    monkeypatch.delenv("OPERON_MCP_KEY", raising=False)
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("viewer", "agent")
    accounts.create("owner", "owner")
    agent = accounts.issue_mcp_key("viewer")["key"]
    limited = accounts.issue_mcp_key("owner", scope="analysis.*")["key"]
    for key in (agent, limited, ""):
        client = SimpleNamespace(scopes=["context", "edit", "run", "plugins"], mcp_key=key, role="owner", root=tmp_path)
        for name in ("studio.capsules", "pool.plan_list", "pool.stop", "library.install_library", "remote.save_post"):
            assert action_mcp.handle_call(name, {}, client)["status"] == "error"
    client = SimpleNamespace(scopes=["context"], mcp_key=accounts.issue_mcp_key("owner")["key"])
    assert action_mcp.handle_call("studio.capsules", {}, client)["status"] == "error"


@pytest.mark.parametrize("name,values", [
    ("pool.plan_list", ["--scope", "asset", "--scope=capsule-run"]),
    ("pool.plan_list", ["--include-stale", "--no-include-stale"]),
    ("pool.instruction_issue", ["--op", "asset.install", "--plan-id", "old"]),
    ("pool.instruction_issue", ["--op", "asset.query", "--plan-id", "old", "--payload", '{"id":"a","id":"b"}']),
])
def test_history_cli_rejects_ambiguous_or_retired_actions(name, values):
    with pytest.raises(ActionError) as caught:
        action_cli.run_action(name, values, None)
    assert caught.value.code == "invalid_parameter"
