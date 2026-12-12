"""UI is the functional baseline; CLI and MCP are generated from one catalog.

The test checks all four parity directions:

* every UI/HTTP route is registered in :mod:`operon.action_registry`;
* every catalogued action has a CLI entry and an MCP tool;
* every scanned route maps to a catalogued action (reverse of the first);
* every catalogued path exists in the real FastAPI route table.

Set ``OPERON_PARITY_SKIP_APP=1`` to skip the (slow) FastAPI app construction;
the static route assertions still run.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from operon import action_cli, action_mcp
from operon.action_registry import (
    ACTIONS,
    ActionError,
    BRIDGE_PREFIX,
    GENERATED_PATH,
    GROUPS,
    ROUTE_ACTIONS,
    _render_generated,
    check,
    derive_route_actions,
    parity_report,
    resolve,
    scanned_routes,
    ui_manifest_diff,
)

REPO = Path(__file__).resolve().parents[1]
MANIFEST = REPO / "docs/design/UI-ACTION-MANIFEST.json"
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
def app_route_paths() -> set[str]:
    """Paths registered on the real studio app (the UI's own route table)."""
    if os.environ.get("OPERON_PARITY_SKIP_APP") == "1":
        pytest.skip("OPERON_PARITY_SKIP_APP=1")
    pytest.importorskip("fastapi")
    from src.web.api import create_app
    from src.web.service import Settings

    tmp = Path(tempfile.mkdtemp(prefix="operon-parity-"))
    app = create_app(Settings(tmp, tmp / "studio", REPO / "frontend" / "dist",
                              testing=True, code_root=REPO, desktop=True))
    return {route.path for route in app.routes if hasattr(route, "path")}


@pytest.fixture(scope="session")
def gateway_route_paths(app_route_paths) -> set[str]:
    """Paths registered on the loopback gateway app (a second, smaller app)."""
    from operon.gateway_app import create_gateway_app

    root = Path(tempfile.mkdtemp(prefix="operon-gateway-parity-"))
    app = create_gateway_app(root=root / "pool")
    return {route.path for route in app.routes if hasattr(route, "path")}


def _scanned() -> list[dict]:
    return [row for row in scanned_routes()
            if row.get("path") and not row["path"].startswith(BRIDGE_PREFIX)]


def test_check_reports_clean_parity():
    report = check()
    assert report["ok"], report["errors"]
    assert report["unresolved_routes"] == 0
    assert report["parity"]["no_ui"] == []
    assert report["parity"]["no_cli"] == []
    assert report["parity"]["no_mcp"] == []


def test_every_http_route_is_catalogued():
    """(c) No route may exist without an action that names it."""
    covered = {(action.method, path)
               for action in ACTIONS.values() if not action.blocked
               for path in action.http_paths}
    missing = [row for row in _scanned() if (row["method"], row["path"]) not in covered]
    detail = "\n".join(f"{row['method']} {row['path']} ({row['file']}:{row.get('line')})"
                       for row in missing[:20])
    assert not missing, f"{len(missing)} routes have no catalogued action:\n{detail}"


def test_every_action_path_exists_on_the_app(app_route_paths, gateway_route_paths):
    """(d) Reverse direction: the catalog must not invent transport."""
    missing = [action.id for action in ACTIONS.values()
               if not action.blocked
               and action.path not in (gateway_route_paths
                                       if action.path.startswith("/api/gateway/")
                                       else app_route_paths)]
    assert not missing, f"catalogued paths absent from the FastAPI app: {missing}"


def test_ui_manifest_is_covered_when_present():
    """(a) Every UI action is in the registry, or derived parity is reported."""
    diff = ui_manifest_diff()
    if diff["present"]:
        assert diff["missing"] == [], (
            "UI actions missing from the action catalog: " + ", ".join(diff["missing"]))
    else:
        assert diff["source"] == "routes"
        assert diff["ui_routes"] > 0, "no src/web routes were scanned"
        assert MANIFEST.exists() is False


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
    if MANIFEST.exists():
        assert report["source"] == "manifest"
    else:
        assert report["source"] == "routes"


def test_registry_check_command_is_green():
    result = subprocess.run(
        [sys.executable, "-m", "operon.action_registry", "--check", "--json"],
        cwd=REPO, capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    assert '"ok": true' in result.stdout


def test_actions_list_outputs_the_catalog():
    from types import SimpleNamespace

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
