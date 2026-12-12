"""Registry-driven MCP tools: one tool per catalogued action.

Every tool is generated from :mod:`operon.action_registry`.  The parameter
schema, the tool name and the transport call all come from the same record the
CLI uses, so the MCP surface cannot drift from ``operon actions <id>`` or from
the HTTP route the studio calls.

Tool names are the action id with ``.`` replaced by ``_`` (``library.install``
becomes ``library_install``).  A read-only MCP client (``context`` scope only)
receives only read tools; write, run and plugin tools appear when the client
holds the matching scope, mirroring the existing CLI/MCP permission model.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable, Iterable

from .action_cli import perform, scopes_for
from .action_registry import ACTIONS, GROUPS, Action, ActionError
from .authorization import (
    CODE_PERMISSION_DENIED,
    action_capability,
    is_admin,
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
        if param.required:
            parts.append(f"{param.name}: {annotation}")
        else:
            parts.append(f"{param.name}: {annotation} | None = None")
    body = (f"def __action_tool({', '.join(parts)}) -> dict:\n"
            f"    return __invoke({action.id!r}, locals())\n")
    return body


def build_tool(action: Action, invoke: Callable[[str, dict[str, Any]], Any]) -> Callable[..., dict]:
    """Create a typed callable whose signature mirrors the action schema."""
    namespace: dict[str, Any] = {"__invoke": invoke, "__name__": tool_name(action)}
    exec(compile(_tool_source(action), f"<action {action.id}>", "exec"), namespace)  # noqa: S102
    function = namespace["__action_tool"]
    function.__doc__ = action.description or action.title
    function.__name__ = tool_name(action)
    return function


def _clean(values: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in values.items() if value is not None}


#: The installation owner when nothing identifies the MCP caller.  The stdio
#: transport has no login of its own, so a client that presents no account
#: behaves exactly as before (local operator).  ``account``/``role`` on the
#: client or ``OPERON_MCP_KEY`` bind a real account and enable the role gate.
OWNER_PRINCIPAL = {"username": "local-owner", "role": "admin", "status": "active"}


def principal_for(client: Any, account: Any = None) -> dict[str, Any]:
    """Resolve the account behind one MCP client call.

    Precedence: an explicit account argument, then the client attributes
    account/role (embedders and tests), then OPERON_MCP_KEY.  A present but
    invalid key denies instead of falling back to the owner.
    """

    if isinstance(account, dict) and account.get("username"):
        return dict(account)
    bound = getattr(client, "account", None)
    if isinstance(bound, dict) and bound.get("username"):
        return dict(bound)
    role = getattr(client, "role", None)
    if isinstance(role, str) and role:
        return {"username": str(getattr(client, "name", "mcp") or "mcp"),
                "role": role, "status": "active"}
    key = getattr(client, "mcp_key", None) or os.environ.get("OPERON_MCP_KEY", "")
    key = str(key or "").strip()
    if not key:
        return dict(OWNER_PRINCIPAL)
    try:
        return _account_store(client).verify_mcp_key(key)
    except Exception:  # invalid, expired or revoked key: deny, never escalate
        return {"username": "mcp-key-invalid", "role": "user", "status": "inactive"}


def _account_store(client: Any):
    """Accounts store for this client: an explicit binding, else the root."""

    bound = getattr(client, "accounts", None)
    if bound is not None and hasattr(bound, "verify_mcp_key"):
        return bound
    from .module_mcp import default_root
    from .root_cli import RootApp
    return RootApp(root=default_root()).accounts


def _deny(action: Action, principal: dict[str, Any], capability: str,
          client: Any) -> dict[str, Any]:
    try:
        accounts = _account_store(client)
    except Exception:  # pragma: no cover - audit must never break the call
        accounts = None
    if accounts is not None:
        record_denial(accounts, principal, capability, surface="mcp",
                      detail={"action": action.id})
    return {
        "status": "error",
        "action": action.id,
        "error": {
            "code": CODE_PERMISSION_DENIED,
            "message": (
                "administrator required for {0}; account {1} (role {2}) "
                "is not allowed".format(capability,
                                        principal.get("username") or "?",
                                        principal.get("role") or "user")
            ),
        },
    }


def handle_call(action_id: str, arguments: dict[str, Any], client: Any,
                *, account: Any = None) -> dict[str, Any]:
    """Execute one action and wrap the result in a stable envelope."""
    action = ACTIONS.get(action_id)
    if action is None:
        raise ActionError(f"unknown action {action_id!r}", "action_unknown")
    capability = action_capability(action.id)
    if capability:
        principal = principal_for(client, account)
        if not is_admin(principal):
            return _deny(action, principal, capability, client)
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


def catalog_tool(invoke: Callable[[str, dict[str, Any]], Any] | None = None) -> Callable[..., dict]:
    """Discovery tool: list or describe actions without calling them."""

    def operon_actions(query: str | None = None, group: str | None = None,
                       limit: int = 50) -> dict:
        """List catalogued actions or describe one by id.

        Args:
            query: Action id, or a substring to search ids, titles and groups.
            group: Restrict the listing to one group.
            limit: Maximum rows returned.
        """
        if query and query in ACTIONS:
            action = ACTIONS[query]
            payload = action.to_dict()
            payload["schema"] = input_schema(action)
            return payload
        needle = (query or "").lower()
        rows = []
        for action in ACTIONS.values():
            if group and action.group != group:
                continue
            if needle and not (needle in action.id.lower() or needle in action.title.lower()
                               or needle in action.group.lower()):
                continue
            rows.append({"id": action.id, "group": action.group,
                         "title": action.title, "http": action.http,
                         "blocked": action.blocked or None})
        rows = rows[:max(1, int(limit))]
        return {"count": len(rows), "actions": rows, "groups": GROUPS,
                "usage": "Call the tool named after the id with dots replaced by underscores."}

    return operon_actions


def _transport_invoke(client: Any) -> Callable[[str, dict[str, Any]], dict]:
    def invoke(action_id: str, values: dict[str, Any]) -> dict:
        return handle_call(action_id, _clean(values), client)
    return invoke


def _mode() -> str:
    return os.environ.get("OPERON_MCP_ACTIONS", "all").strip().lower()


def register_action_tools(server: Any, client: Any, *,
                          groups: Iterable[str] | None = None,
                          include_generated: bool = True) -> list[str]:
    """Attach the catalog to a FastMCP server; returns the registered names."""
    mode = _mode()
    if mode in ("0", "off", "none", "false"):
        return []
    wanted = set(groups) if groups else None
    allowed = set(getattr(client, "scopes", ["context", "edit"]) or [])
    privileged = is_admin(principal_for(client))
    invoke = _transport_invoke(client)
    registered: list[str] = []
    for action in ACTIONS.values():
        if wanted and action.group not in wanted:
            continue
        if action.generated and not include_generated:
            continue
        if mode == "curated" and action.generated:
            continue
        if not privileged and action_capability(action.id):
            continue
        if not set(scopes_for(action)).issubset(allowed):
            continue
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
        discovery = catalog_tool(invoke)
        try:
            server.add_tool(discovery, name="operon_actions",
                            description="List or describe registry-driven Operon actions")
        except Exception:  # pragma: no cover - duplicate registration
            pass
    return registered
