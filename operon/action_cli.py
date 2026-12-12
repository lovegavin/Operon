"""Registry-driven CLI surface: ``operon actions <id>``.

Every command here is generated from :mod:`operon.action_registry`; this module
never declares an action of its own.  The same record also feeds the MCP tools
(:mod:`operon.action_mcp`) and the parity test, so a CLI flag can never drift
from the HTTP request the studio sends for the same action.

Usage::

    operon actions --list [--group library]
    operon actions --describe library.install
    operon actions library.install --path bundle.zip --json
    operon actions run.jobs --limit 20
    operon library package bundle.zip          # registry-declared alias

Parameters mirror the catalog: path parameters become positional flags, body
parameters become ``--name`` flags taking JSON (or ``@file``/``-``), and query
parameters become ``--name`` flags for GET actions.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Callable
from urllib.parse import quote

from .action_registry import (
    ACTIONS,
    GROUPS,
    Action,
    ActionError,
    Param,
    resolve,
)

__all__ = [
    "add_actions_parser",
    "alias_map",
    "build_action_parser",
    "execute_actions",
    "parse_action_args",
    "perform",
    "rewrite_aliases",
    "run_action",
]

# Permissions that are not plain read/write map onto agent scopes.
_SCOPE_BY_PERMISSION = {
    "read": (),
    "write": ("edit",),
    "edit": ("edit",),
    "run": ("run",),
    "plugins": ("plugins",),
    "assets:write": ("plugins",),
}


def scopes_for(action: Action | None) -> list[str]:
    """Agent scopes the CLI must request before this action can succeed."""
    if action is None:
        return []
    return list(_SCOPE_BY_PERMISSION.get(action.permission, ("edit",)))


# ------------------------------------------------------------------ parser ----

def add_actions_parser(commands) -> Any:
    """Register the ``actions`` command on the root subparsers."""
    actions = commands.add_parser(
        "actions",
        help="Call any catalogued action: operon actions <id> [--param value]",
        description=("Unified action surface generated from operon/action_registry.py. "
                     "Use --list to see ids and --describe <id> for the parameter schema."),
        epilog="Example: operon actions library.install --path bundle.zip --json",
    )
    actions.add_argument("id", nargs="?", help="Action id, e.g. library.install")
    actions.add_argument("--list", action="store_true", help="Print the action table")
    actions.add_argument("--describe", metavar="ID", help="Print one action schema")
    actions.add_argument("--group", help="Limit --list to one group")
    actions.add_argument("params", nargs=argparse.REMAINDER,
                         help="Action parameters, parsed from the catalog schema")
    actions.set_defaults(command="actions")
    return actions


def build_action_parser(action: Action, prog: str | None = None) -> argparse.ArgumentParser:
    """An argparse parser whose flags are exactly the catalogued parameters."""
    parser = argparse.ArgumentParser(
        prog=prog or f"operon actions {action.id}",
        description=action.description or action.title,
        epilog=("Blocked: " + action.blocked) if action.blocked else None,
        allow_abbrev=False,
    )
    for param in action.params:
        flag = "--" + param.name.replace("_", "-")
        help_text = param.description or param.type
        if param.choices:
            help_text += f" (one of: {', '.join(param.choices)})"
        kwargs: dict[str, Any] = {"dest": param.name, "help": help_text}
        if param.type == "integer":
            kwargs["type"] = int
        elif param.type == "number":
            kwargs["type"] = float
        elif param.type == "boolean":
            kwargs["action"] = "store_true"
            kwargs["default"] = None
            parser.add_argument(flag, **kwargs)
            parser.add_argument("--no-" + param.name.replace("_", "-"), dest=param.name,
                                action="store_false", help=argparse.SUPPRESS)
            continue
        else:
            kwargs["type"] = str
        if action.method == "GET" or param.type in ("object", "array") or param.location != "path":
            kwargs["default"] = None
        parser.add_argument(flag, **kwargs)
    return parser


# --------------------------------------------------------------- arguments ----

def _decode(param: Param, value: str) -> Any:
    if param.type == "boolean":
        if isinstance(value, bool):
            return value
        return str(value).lower() in ("1", "true", "yes", "on")
    if param.type in ("object", "array"):
        text = value
        if text == "-":
            text = sys.stdin.read()
        elif text.startswith("@"):
            from pathlib import Path
            text = Path(text[1:]).expanduser().read_text(encoding="utf-8")
        if param.type == "array" and not text.lstrip().startswith("["):
            return [item.strip() for item in text.split(",") if item.strip()]
        try:
            decoded = json.loads(text)
        except ValueError as error:
            raise ActionError(f"--{param.name} expects JSON: {error}", "invalid_parameter") from None
        if param.type == "object" and not isinstance(decoded, dict):
            raise ActionError(f"--{param.name} expects a JSON object", "invalid_parameter")
        if param.type == "array" and not isinstance(decoded, list):
            raise ActionError(f"--{param.name} expects a JSON array", "invalid_parameter")
        return decoded
    if param.type == "integer":
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ActionError(f"--{param.name} expects an integer", "invalid_parameter") from None
    if param.type == "number":
        try:
            return float(value)
        except (TypeError, ValueError):
            raise ActionError(f"--{param.name} expects a number", "invalid_parameter") from None
    return value


def parse_action_args(action: Action, tokens: list[str]) -> dict[str, Any]:
    """Parse and validate raw CLI tokens for one action."""
    parser = build_action_parser(action)
    namespace = parser.parse_args(tokens)
    values: dict[str, Any] = {}
    for param in action.params:
        value = getattr(namespace, param.name, None)
        if value is None:
            if param.required:
                raise ActionError(
                    f"{action.id} requires --{param.name.replace('_', '-')}",
                    "missing_parameter", {"parameter": param.name, "action": action.id})
            continue
        value = _decode(param, value)
        if param.choices and value not in param.choices:
            raise ActionError(f"--{param.name} must be one of {list(param.choices)}",
                              "invalid_parameter", {"parameter": param.name})
        if param.minimum is not None and value < param.minimum:
            raise ActionError(f"--{param.name} must be >= {param.minimum}", "invalid_parameter")
        if param.maximum is not None and value > param.maximum:
            raise ActionError(f"--{param.name} must be <= {param.maximum}", "invalid_parameter")
        values[param.name] = value
    return values


# ----------------------------------------------------------------- request ----

def _request_parts(action: Action, values: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    path = action.path
    query: dict[str, Any] = {}
    body: dict[str, Any] = {}
    for param in action.params:
        if param.name not in values:
            continue
        value = values[param.name]
        if param.location == "path":
            path = path.replace("{" + param.name + "}", quote(str(value), safe=""))
        elif param.location == "query":
            if param.name == "query" and isinstance(value, dict):
                query.update(value)
            else:
                query[param.name] = value
        else:
            if param.name == "body" and isinstance(value, dict):
                body.update(value)
            else:
                body[param.name] = value
    return path, query, body


def perform(action: Action, values: dict[str, Any], client: Any, *,
            timeout: float | None = None) -> Any:
    """Send the action's HTTP request through the authenticated client."""
    if action.blocked:
        raise ActionError(f"{action.id} is blocked: {action.blocked}", "action_blocked",
                          {"action": action.id, "reason": action.blocked})
    if not action.method:
        raise ActionError(f"{action.id} has no HTTP transport", "action_blocked",
                          {"action": action.id})
    path, query, body = _request_parts(action, values)
    if "{" in path:
        missing = [item.name for item in action.params
                   if item.location == "path" and "{" + item.name + "}" in path]
        if missing == ["session"]:
            path = path.replace("{session}", quote(client.session(), safe=""))
        else:
            raise ActionError(f"{action.id} is missing path parameters {missing}",
                              "missing_parameter", {"action": action.id})
    payload = body if body else None
    response = client.http.request(
        action.method, path, params=query or None, json=payload,
        timeout=timeout or 120)
    if not response.is_success:
        try:
            value = response.json()
        except ValueError:
            value = {}
        message = value.get("message") or str(value.get("detail") or response.status_code)
        raise ActionError(message, value.get("error") or value.get("code") or "request_failed",
                          {"status": response.status_code,
                           "action": action.id, "details": value.get("details")})
    if not bytes(getattr(response, "content", b"") or b"").strip():
        return {}
    return response.json()


def run_action(action_id: str, tokens: list[str], client: Any) -> Any:
    action = resolve(action_id)
    return perform(action, parse_action_args(action, tokens), client)


# ------------------------------------------------------------------ aliases ----

def alias_map() -> dict[tuple[str, str], str]:
    """``(group, verb) -> action id`` pairs declared by the catalog."""
    pairs: dict[tuple[str, str], str] = {}
    for action in ACTIONS.values():
        for pair in action.aliases:
            pairs[pair] = action.id
    return pairs


_GLOBAL_FLAGS = ("--json", "--compact")
_GLOBAL_VALUES = ("--profile-dir", "--workspace", "--data-dir", "--instance", "--session")


def rewrite_aliases(argv: list[str]) -> list[str]:
    """Turn ``operon <group> <verb> ...`` into ``operon actions <id> ...``.

    Aliases are read from the catalog, so they cannot exist for actions the
    registry does not know.  Global selectors may precede the alias.
    """
    pairs = alias_map()
    if not pairs:
        return list(argv)
    index = 0
    while index < len(argv):
        item = argv[index]
        if item in _GLOBAL_FLAGS:
            index += 1
            continue
        if item in _GLOBAL_VALUES and index + 1 < len(argv):
            index += 2
            continue
        break
    if index + 1 < len(argv) and (argv[index], argv[index + 1]) in pairs:
        return argv[:index] + ["actions", pairs[(argv[index], argv[index + 1])]] + argv[index + 2:]
    return list(argv)


# ----------------------------------------------------------------- dispatch ----

def _tool_payload(action: Action) -> dict[str, Any]:
    return {
        "id": action.id,
        "title": action.title,
        "description": action.description,
        "group": action.group,
        "permission": action.permission,
        "blocked": action.blocked or None,
        "http": action.http,
        "schema": action.to_dict()["params"],
    }


def _catalogue_rows(wanted: str | None) -> list[dict[str, Any]]:
    return [action.to_dict() for action in ACTIONS.values()
            if not wanted or action.group == wanted]


def prepare_actions(args: Any) -> Any:
    """Handle everything that needs no service: list, describe, validation.

    Returns a finished payload for catalogue calls, or ``None`` when a live
    request is required (the validated values are stashed on ``args`` so the
    service is started at most once, after the arguments are known good).
    """
    if getattr(args, "list", False):
        wanted = getattr(args, "group", None)
        if wanted and wanted not in GROUPS:
            raise ActionError(f"unknown group {wanted!r}", "invalid_parameter",
                              {"groups": list(GROUPS)})
        rows = _catalogue_rows(wanted)
        if not getattr(args, "json", False):
            lines = [f"{'ID':40} {'METHOD':6} {'PATH':56} GROUP"]
            for item in rows:
                http = item["http"] or {}
                lines.append(f"{item['id']:40} {http.get('method', '--'):6} "
                             f"{http.get('path', '(blocked)'):56} {item['group']}")
            print("\n".join(lines))
            return None
        return {"actions": rows, "count": len(rows), "groups": GROUPS}

    target = getattr(args, "describe", None) or getattr(args, "id", None)
    if not target:
        raise ActionError("actions requires an id, --list or --describe", "missing_parameter",
                          {"example": "operon actions library.install --path bundle.zip"})
    action = resolve(target)
    if getattr(args, "describe", None):
        args._action_described = True
        return _tool_payload(action)

    tokens = list(getattr(args, "params", []) or [])
    if tokens and tokens[0] == "--":
        tokens = tokens[1:]
    values = parse_action_args(action, tokens)
    if ("session" not in values and getattr(args, "session", None)
            and any(item.name == "session" for item in action.params)):
        values["session"] = args.session
    if action.blocked:
        raise ActionError(f"{action.id} is blocked: {action.blocked}", "action_blocked",
                          {"action": action.id, "reason": action.blocked})
    args._action_id = action.id
    args._action_values = values
    return None


def execute_actions(args: Any, client: Any | None = None) -> Any:
    """Run the ``actions`` command; ``client`` is None for catalogue calls."""
    if (getattr(args, "_action_described", False) or getattr(args, "list", False)
            or getattr(args, "describe", None)):
        return None if getattr(args, "list", False) else _tool_payload(
            resolve(getattr(args, "describe", None) or getattr(args, "id", "")))
    action = resolve(getattr(args, "_action_id", None) or getattr(args, "id", ""))
    values = getattr(args, "_action_values", None)
    if values is None:
        tokens = list(getattr(args, "params", []) or [])
        if tokens and tokens[0] == "--":
            tokens = tokens[1:]
        values = parse_action_args(action, tokens)
    if client is None:
        raise ActionError("no live Operon service to call", "not_connected")
    return perform(action, values, client)


def main(argv: list[str] | None = None) -> int:
    """Standalone ``python -m operon.action_cli`` (same dispatch as the CLI)."""
    tokens = list(sys.argv[1:] if argv is None else argv)
    commands = argparse.ArgumentParser(add_help=False)
    sub = commands.add_subparsers(dest="command", required=True)
    add_actions_parser(sub)
    args = commands.parse_args(tokens)
    args.json = "--json" in tokens
    try:
        result = execute_actions(args)
    except ActionError as error:
        print(json.dumps({"error": {"code": error.code, "message": str(error),
                                    "details": error.details}}, ensure_ascii=False))
        return 2
    if isinstance(result, str):
        print(result)
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
