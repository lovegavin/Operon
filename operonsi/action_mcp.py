"""Historical action tools. The active root server lives in operonsi.mcp_server."""

from __future__ import annotations

import os
from typing import Any, Callable, Iterable, Literal

from .action_cli import perform, scopes_for
from .action_registry import ACTIONS, GROUPS, Action, ActionError
from .authorization import (
    CODE_PERMISSION_DENIED,
    action_capability,
    allows_capability,
    record_denial,
)

__all__ = [
    "build_tool",
    "build_tools",
    "catalog_tool",
    "handle_call",
    "input_schema",
    "register_action_tools",
    "tool_name",
]

_PY_TYPE = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "object": "dict",
    "array": "list",
}


def tool_name(action: Action) -> str:
    return action.id.replace(".", "_")


def input_schema(action: Action) -> dict[str, Any]:
    """JSON Schema for one action, shared by MCP and the documentation."""
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in action.params:
        item: dict[str, Any] = {"type": param.type}
        if param.description:
            item["description"] = param.description
        if param.choices:
            item["enum"] = list(param.choices)
        if param.default is not None:
            item["default"] = param.default
        if param.minimum is not None:
            item["minimum"] = param.minimum
        if param.maximum is not None:
            item["maximum"] = param.maximum
        properties[param.name] = item
        if param.required:
            required.append(param.name)
    schema: dict[str, Any] = {"type": "object", "properties": properties,
                              "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def _tool_source(action: Action) -> str:
    parts: list[str] = []
    # Python requires parameters without defaults first, whatever the schema order.
    ordered = [item for item in action.params if item.required]
    ordered += [item for item in action.params if not item.required]
    for param in ordered:
        annotation = _PY_TYPE[param.type]
        if param.choices:
            annotation = "Literal[" + ", ".join(map(repr, param.choices)) + "]"
        if param.required:
            parts.append(f"{param.name}: {annotation}")
        else:
            parts.append(f"{param.name}: {annotation} | None = None")
    body = (f"def __action_tool({', '.join(parts)}) -> dict:\n"
            f"    return __invoke({action.id!r}, locals())\n")
    return body


def build_tool(action: Action, invoke: Callable[[str, dict[str, Any]], Any]) -> Callable[..., dict]:
    """Create a typed callable whose signature mirrors the action schema."""
    namespace: dict[str, Any] = {"__invoke": invoke, "__name__": tool_name(action), "Literal": Literal}
    exec(compile(_tool_source(action), f"<action {action.id}>", "exec"), namespace)  # noqa: S102
    function = namespace["__action_tool"]
    function.__doc__ = action.description or action.title
    function.__name__ = tool_name(action)
    return function


def _clean(values: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in values.items() if value is not None}


def principal_for(client: Any, account: Any = None) -> dict[str, Any]:
    """A supplied MCP key must remain valid even when account details are cached."""
    key = getattr(client, "mcp_key", None) or os.environ.get("OPERONSI_MCP_KEY", "")
    if key:
        try:
            return _account_store(client).verify_mcp_key(str(key).strip())
        except Exception:
            return {"username": "mcp-key-invalid", "role": "user", "status": "inactive"}
    for bound in (account, getattr(client, "account", None)):
        if isinstance(bound, dict) and bound.get("username"):
            return dict(bound)
    return {}


# Generated routes must use the same capability as their curated equivalents.
_ADMIN_ALIASES = {
    "library.install_library": "library.install",
    "library.remove_library": "library.remove",
    "library.manage_library": "library.manage",
    "routes.import_collection": "library.import_collection",
    "routes.import_route_archive": "library.import_archive",
    "routes.remove_route_collection": "library.collection_delete",
    "remote.save_post": "remote.save",
    "assets.delete_asset_plan": "assets.plan_publish",
    "assets.update_asset_plan": "assets.plan_publish",
    "studio.plan_publish": "assets.plan_publish",
}


def _capability(action: Action) -> str | None:
    if action.permission == "pool:read":
        return "pool.history"
    if action.permission == "history:read":
        return "studio.history"
    if action.id in ("gateway.drain", "pool.stop", "remote.pool_stop"):
        return action.id
    if action.id == "assets.install_asset_plan":
        return "asset.install"
    if action.id in ("remote.remove", "remote.remove_remote"):
        return "remote.remove"
    return action_capability(_ADMIN_ALIASES.get(action.id, action.id))


def _allowed(action: Action, principal: dict[str, Any], client: Any) -> bool:
    if action.id.startswith("remote."):
        return False
    scopes = set(getattr(client, "scopes", ()) or ())
    if not set(scopes_for(action)).issubset(scopes):
        return False
    if principal.get("status") != "active" or principal.get("locked"):
        return False
    # A grant for the root command catalog is not a wildcard for old actions.
    if "scope" in principal and not {"*", action.id}.intersection(
            item.strip() for item in str(principal["scope"]).split(",")):
        return False
    if action.permission in {"history:read", "pool:read"}:
        if not (getattr(client, "mcp_key", None) or os.environ.get("OPERONSI_MCP_KEY")):
            return False
        if principal.get("locked") is not False or "scope" not in principal:
            return False
    return not _capability(action) or allows_capability(principal, _capability(action))


def _account_store(client: Any):
    """Use a bound store or an explicitly configured root only."""

    bound = getattr(client, "accounts", None)
    if bound is not None and hasattr(bound, "verify_mcp_key"):
        return bound
    from .accounts import Accounts
    from .paths import data_dir, default_root, secrets_dir

    root = getattr(client, "root", None)
    if not root and os.environ.get("OPERONSI_ROOT"):
        root = default_root()
    if not root:
        raise ValueError("No account store is bound to this action client")
    return Accounts(data_dir(root), secrets_dir(root))


def _deny(action: Action, principal: dict[str, Any], capability: str,
          client: Any) -> dict[str, Any]:
    accounts = getattr(client, "accounts", None)
    if accounts is not None:
        record_denial(accounts, principal, capability, surface="mcp",
                      detail={"action": action.id})
    return {
        "status": "error",
        "action": action.id,
        "error": {
            "code": CODE_PERMISSION_DENIED,
            "message": (
                f"administrator required for {capability}"
                if _capability(action) and not allows_capability(principal, _capability(action))
                else f"Permission denied for {action.id}"
            ),
        },
    }


def handle_call(action_id: str, arguments: dict[str, Any], client: Any,
                *, account: Any = None) -> dict[str, Any]:
    """Execute one action and wrap the result in a stable envelope."""
    action = ACTIONS.get(action_id)
    if action is None:
        raise ActionError(f"unknown action {action_id!r}", "action_unknown")
    principal = principal_for(client, account)
    if not _allowed(action, principal, client):
        return _deny(action, principal, _capability(action) or action.id, client)
    result = perform(action, dict(arguments or {}), client)
    return {"action": action.id, "result": result}


def build_tools(invoke: Callable[[str, dict[str, Any]], Any],
                actions: Iterable[Action] | None = None) -> dict[str, Callable[..., dict]]:
    """Every tool callable, keyed by MCP tool name."""
    tools: dict[str, Callable[..., dict]] = {}
    for action in actions if actions is not None else ACTIONS.values():
        name = tool_name(action)
        if name in tools:
            raise ActionError(f"two actions share the MCP tool name {name!r}",
                              "duplicate_tool_name")
        tools[name] = build_tool(action, invoke)
    return tools


def catalog_tool(*, visible: Callable[[], dict[str, Action]] | None = None) -> Callable[..., dict]:
    """Discovery tool: list or describe actions without calling them."""

    def operonsi_actions(query: str | None = None, group: str | None = None,
                       limit: int = 50) -> dict:
        """List catalogued actions or describe one by id.

        Args:
            query: Action id, or a substring to search ids, titles and groups.
            group: Restrict the listing to one group.
            limit: Maximum rows returned.
        """
        actions = visible() if visible is not None else ACTIONS
        if query and query in actions:
            action = actions[query]
            payload = action.to_dict()
            payload["schema"] = input_schema(action)
            return payload
        needle = (query or "").lower()
        rows = []
        for action in actions.values():
            if group and action.group != group:
                continue
            if needle and not (needle in action.id.lower() or needle in action.title.lower()
                               or needle in action.group.lower()):
                continue
            rows.append({"id": action.id, "group": action.group,
                         "title": action.title, "http": action.http,
                         "blocked": action.blocked or None})
        rows = rows[:max(1, int(limit))]
        groups = {action.group: GROUPS[action.group] for action in actions.values()}
        return {"count": len(rows), "actions": rows, "groups": groups,
                "usage": "Call the tool named after the id with dots replaced by underscores."}

    return operonsi_actions


def _transport_invoke(client: Any) -> Callable[[str, dict[str, Any]], dict]:
    def invoke(action_id: str, values: dict[str, Any]) -> dict:
        response = handle_call(action_id, _clean(values), client)
        if response.get("status") == "error":
            error = response["error"]
            raise ActionError(error["message"], error["code"])
        return response
    return invoke


def _mode() -> str:
    return os.environ.get("OPERONSI_MCP_ACTIONS", "all").strip().lower()


def register_action_tools(server: Any, client: Any, *,
                          groups: Iterable[str] | None = None,
                          include_generated: bool = True) -> list[str]:
    """Attach the catalog to a FastMCP server; returns the registered names."""
    mode = _mode()
    if mode in ("0", "off", "none", "false"):
        return []
    wanted = set(groups) if groups else None
    principal = principal_for(client)
    invoke = _transport_invoke(client)
    registered: list[str] = []
    selected: dict[str, Action] = {}
    for action in ACTIONS.values():
        if wanted and action.group not in wanted:
            continue
        if action.generated and (not include_generated or mode == "curated"):
            continue
        if not _allowed(action, principal, client):
            continue
        selected[action.id] = action
        function = build_tool(action, invoke)
        description = action.description or action.title
        if action.blocked:
            description = f"{description} [BLOCKED: {action.blocked}]"
        try:
            server.add_tool(function, name=tool_name(action), description=description)
        except TypeError:  # pragma: no cover - older SDK without keyword support
            server.add_tool(function, name=tool_name(action))
        registered.append(tool_name(action))
    if wanted is None or "diagnostic" in wanted:
        def visible():
            current = principal_for(client)
            return {key: action for key, action in selected.items() if _allowed(action, current, client)}

        discovery = catalog_tool(visible=visible)
        try:
            server.add_tool(discovery, name="operonsi_actions",
                            description="List or describe registry-driven OperonSI actions")
        except Exception:  # pragma: no cover - duplicate registration
            pass
    return registered
