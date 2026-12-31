"""Application authorization under docs/protocol/identity.md.

Two error codes are part of the contract:

* ``forbidden`` - CLI and root-loop surfaces (a stable machine code);
* ``permission_denied`` - the MCP adapter maps the same denial onto the MCP
  error envelope.

Both are carried by :class:`AuthorizationError`, which is a
:class:`PermissionError` so an adapter that catches broad exceptions still
sees a recognizable denial instead of a crash.
"""

from __future__ import annotations

from typing import Any, Mapping

__all__ = [
    "ADMIN_ONLY",
    "AuthorizationError",
    "CODE_FORBIDDEN",
    "CODE_PERMISSION_DENIED",
    "action_capability",
    "allows_capability",
    "cli_capability",
    "is_admin",
    "plan_capability",
    "record_denial",
    "require_admin",
    "retired_slot_request",
    "retired_history_request",
    "HISTORY_MODULES",
]

#: Operations that require the shared maintenance check.
#:
#: The dotted spelling is the public contract; the CLI/MCP/plan maps below
#: translate their own names onto these values.
ADMIN_ONLY = frozenset(
    {
        # account table
        "account.bootstrap",
        "account.create",
        "account.disable",
        "account.enable",
        "account.delete",
        "account.set-storage",
        "account.passwd-reset",
        # the installation itself
        "root.upgrade",
        "root.uninstall",
        "root.lifecycle",
        # operator library
        "library.install",
        "library.remove",
        "library.import",
        # root modules
        "module.install",
        "module.remove",
        "module.enable",
        # assets
        "asset.install",
        "asset.remove",
        "asset.publish",
        "asset.link",
        # housekeeping shared by every account
        "log.purge",
        "service.port-change",
    }
)

CODE_FORBIDDEN = "forbidden"
CODE_PERMISSION_DENIED = "permission_denied"


class AuthorizationError(PermissionError):
    """A resolved account is not allowed to run ``action``.

    ``code`` is ``forbidden`` by default; the MCP adapter passes
    ``permission_denied`` so its envelope keeps one stable error code.
    """

    def __init__(
        self,
        action: str,
        message: str | None = None,
        *,
        code: str = CODE_FORBIDDEN,
    ) -> None:
        self.action = str(action or "")
        self.code = str(code or CODE_FORBIDDEN)
        self.message = message or (
            "administrator required for " + (self.action or "this action")
        )
        super().__init__(self.message)


def is_admin(record: Any) -> bool:
    """True for an active owner or administrator.

    A missing or unknown role is never an administrator.  A disabled account
    is not one either, even if its stored role says admin, so a disable takes
    effect on the next call instead of waiting for the session to expire.
    """

    if not isinstance(record, Mapping):
        return False
    role = str(record.get("role") or "").strip().lower()
    if role != "admin":
        return False
    status = str(record.get("status") or "active").strip().lower()
    return status in ("", "active")


def is_owner(record: Any) -> bool:
    """True when ``record`` is the active owner account."""
    return is_admin(record) and record.get("is_owner") is True


def role_allows(record: Any, roles) -> bool:
    """True when an account's role may run a command with those roles."""
    if not isinstance(record, Mapping):
        return False
    status = str(record.get("status") or "active").strip().lower()
    if status not in ("", "active"):
        return False
    role = str(record.get("role") or "").strip().lower()
    if role in ("user", "agent"):
        return "user" in roles or "agent" in roles
    return role == "admin" and role in roles


_INSTALL_CAPABILITIES = frozenset({
    "library.install", "library.remove", "library.import", "asset.install",
    "asset.remove", "asset.publish", "root.upgrade",
    "account.create", "account.disable", "account.enable", "account.unlock",
    "account.delete", "account.set-storage", "account.passwd-reset", "root.service",
})


def allows_capability(record: Any, action: str) -> bool:
    if action in {"account.set-role", "account.transfer-owner"}:
        return is_owner(record)
    return action in _INSTALL_CAPABILITIES and is_admin(record)


def require_admin(
    record: Any,
    action: str,
    *,
    code: str = CODE_FORBIDDEN,
) -> Mapping[str, Any]:
    """Return ``record`` when it is an administrator, else raise.

    Callers resolve the account through their normal authentication path
    first (session, MCP key, mailbox actor); this function never reads the
    store itself, so it cannot accidentally trust an unverified envelope.
    """

    if allows_capability(record, action):
        return record  # type: ignore[return-value]
    username = ""
    role = ""
    if isinstance(record, Mapping):
        username = str(record.get("username") or "")
        role = str(record.get("role") or "")
    who = ("account " + username) if username else "this account"
    if role:
        who += " (role " + role + ")"
    if action == "root.uninstall":
        raise AuthorizationError(action, "Only the local system installer may schedule removal", code=code)
    required = "administrator"
    raise AuthorizationError(
        str(action or ""),
        required + " required for " + (str(action or "") or "this action")
        + "; " + who + " is not allowed",
        code=code,
    )


# -- root-loop plans ---------------------------------------------------------

# Retired names are never grantable, even through a runtime manifest.
_RETIRED_SLOT_NAMES = frozenset({
    "slot", "slots", "slot-installer", "slot-build", "slot-pack", "slot-run",
    "slot-install", "slot-uninstall", "slot-query", "slot-upgrade",
})


def retired_slot_request(module: Any, plan_type: Any = None, payload: Any = None) -> bool:
    """Check routing fields only. See docs/protocol/README.md."""
    fields = [module, plan_type]
    if isinstance(payload, Mapping):
        fields.extend(payload.get(key) for key in ("module", "plan_type", "kind", "action", "command"))
    return any(
        isinstance(value, str) and value.strip().lower().partition(".")[0] in _RETIRED_SLOT_NAMES
        for value in fields
    )


# The mailbox must still be able to settle requests written by earlier roots.
# Only these local history queries may reach the reserved module handlers.
_HISTORY_QUERIES = {
    "run-status": ("run", "status"),
    "run-journal": ("run", "journal"),
    "capsule-query": ("capsule", "list"),
    "graph-list": ("graph", "list"),
    "graph-show": ("graph", "show"),
    "env-status": ("env", "status"),
}
HISTORY_MODULES = frozenset(module for module, _ in _HISTORY_QUERIES.values())
_RETIRED_HISTORY_PLANS = frozenset({
    "graph", "graph-save", "graph-delete", "env-resolve",
    "run-remote", "run-resume", "run-cancel", "run-start",
    "capsule-build", "capsule-import", "capsule-export", "capsule-remove", "capsule-verify",
})


def retired_history_request(module: str, plan_type: Any, payload: Any) -> bool:
    """Keep historical operations and host diagnostics read-only. See docs/protocol/capsule-run.md."""
    fields = payload if isinstance(payload, Mapping) else {}
    routes = [str(fields.get(k) or "").strip() for k in ("kind", "action", "command")]
    declared = str(fields.get("plan_type") or "").strip()
    nested = str(fields.get("module") or "").strip()
    plan = str(plan_type or "").strip()
    if module in HISTORY_MODULES:
        if nested and nested != module:
            return True
        if plan:
            expected = _HISTORY_QUERIES.get(plan)
        else:
            # In-process callers may dispatch an explicit module and kind.
            kind = routes[0] or routes[1]
            expected = _HISTORY_QUERIES.get(kind, (module, kind))
        if expected not in _HISTORY_QUERIES.values() or expected[0] != module:
            return True
        kind = expected[1]
        command = module + "." + kind
        if module in ("env", "graph"):
            # Only routing and the historical graph reference may be supplied.
            keys = {"kind", "action", "command", "plan_type", "module", "version", "schema"}
            if module == "graph" and kind == "show":
                keys.update(("graph", "graph_id", "revision"))
                if "graph_id" in fields and "graph" in fields:
                    return True
            if fields.get("schema") == "envelope/1" and fields.get("payload") == {}:
                keys.add("payload")
            if fields.keys() - keys:
                return True
        return (
            any(v and v != kind and _HISTORY_QUERIES.get(v) != expected for v in routes[:2])
            or routes[2] not in ("", kind, command)
            or (declared not in ("", command) and _HISTORY_QUERIES.get(declared) != expected)
        )

    if module.lower() in HISTORY_MODULES or nested.lower() in HISTORY_MODULES:
        return True
    if "remote" in (module.lower(), nested.lower()) and any(route.lower() == "run" for route in routes):
        return True
    # Extension commands may use an unqualified verb such as demo.run.
    for value in (module, plan, declared, nested, *routes):
        name = value.lower()
        if name.startswith(("run.", "capsule.", "env.", "graph.")) or name == "remote.run":
            return True
        if name in _HISTORY_QUERIES or name in _RETIRED_HISTORY_PLANS:
            return True
    return plan.lower() == "run" or declared.lower() == "run"


#: Plan types that name an administrator-only capability directly.
_PLAN_TYPE_CAPABILITIES = {
    "root-upgrade": "root.upgrade",
    "root-update": "root.upgrade",
    "root-rollback": "root.upgrade",
    "root-uninstall": "root.uninstall",
    "root-lifecycle": "root.lifecycle",
    "library-install": "library.install",
    "library-uninstall": "library.remove",
    "library-import": "library.import",
    "module-install": "module.install",
    "module-remove": "module.remove",
    "module-enable": "module.enable",
    "asset-install": "asset.install",
    "asset-remove": "asset.remove",
    "asset-publish": "asset.publish",
    "asset-link": "asset.link",
    "log-purge": "log.purge",
    "service-port": "service.port-change",
}

#: ``(module, kind)`` pairs from the mailbox dispatch table.
_PLAN_MODULE_CAPABILITIES = {
    "library-installer": {
        "install": "library.install",
        "uninstall": "library.remove",
        "build": "library.import",
    },
    "module": {
        "install": "module.install",
        "remove": "module.remove",
        "enable": "module.enable",
    },
    "module-installer": {
        "install": "module.install",
        "remove": "module.remove",
        "enable": "module.enable",
    },
    "asset": {
        "install": "asset.install",
        "add": "asset.install",
        "remove": "asset.remove",
        "publish": "asset.publish",
        "link": "asset.link",
    },
    "root": {
        "upgrade": "root.upgrade",
        "update": "root.upgrade",
        "rollback": "root.upgrade",
        "uninstall": "root.uninstall",
        "lifecycle": "root.lifecycle",
    },
}


def plan_capability(
    plan_type: Any = None,
    module: Any = None,
    kind: Any = None,
) -> str | None:
    """Capability a root-loop plan needs, or ``None`` for a normal plan.

    ``plan_type`` is checked first because it is the explicit instruction
    header; ``(module, kind)`` covers older envelopes and the module MCP path.
    An unknown pair is deliberately *not* admin-only: the dispatcher rejects
    it as ``unknown_plan`` and that is not an authorization decision.
    """

    text = str(plan_type or "").strip().lower()
    if text in _PLAN_TYPE_CAPABILITIES:
        return _PLAN_TYPE_CAPABILITIES[text]
    module_name = str(module or "").strip().lower()
    kind_name = str(kind or "").strip().lower()
    by_module = _PLAN_MODULE_CAPABILITIES.get(module_name)
    if by_module is not None:
        capability = by_module.get(kind_name)
        if capability is not None:
            return capability
    if kind_name in _PLAN_TYPE_CAPABILITIES:
        return _PLAN_TYPE_CAPABILITIES[kind_name]
    return None


# -- root CLI -----------------------------------------------------------------

#: ``(command, subcommand)`` from the root CLI dispatch table.
_CLI_CAPABILITIES = {
    ("root", "update"): "root.upgrade",
    ("account", "bootstrap"): "account.bootstrap",
    ("account", "create"): "account.create",
    ("account", "disable"): "account.disable",
    ("account", "enable"): "account.enable",
    ("account", "delete"): "account.delete",
    ("account", "set-storage"): "account.set-storage",
    ("account", "reset"): "account.passwd-reset",
    ("root", "mode"): "service.port-change",
    ("root", "gc"): "root.gc",
    ("root", "backup"): "root.backup",
    ("root", "restore"): "root.restore",
    ("root", "uninstall"): "root.uninstall",
    ("root", "shared-mount"): "root.shared-mount",
    ("root", "tls"): "tls.rotate",
    ("host", "run"): "root.lifecycle",
    ("host", "service"): "root.lifecycle",
}


def cli_capability(command: Any, subcommand: Any = None) -> str | None:
    """Capability a root CLI command needs, or ``None`` for a normal one."""

    return _CLI_CAPABILITIES.get(
        (str(command or "").strip().lower(), str(subcommand or "").strip().lower())
    )


# -- MCP / registry actions ----------------------------------------------------

#: Catalogued action ids that expose an administrator-only capability.  The
#: action registry also carries read/list actions for the same groups; those
#: stay open to every account.
_ACTION_CAPABILITIES = {
    **{f"account.{verb}": f"account.{verb}" for verb in (
        "set-role", "transfer-owner", "create", "disable", "enable", "unlock", "delete")},
    "account.reset": "account.passwd-reset",
    "asset.remove": "asset.remove",
    "library-installer.uninstall": "library.remove",
    "account.set-storage": "account.set-storage",
    "root.update": "root.upgrade",
    "host.start": "root.service",
    "host.stop": "root.service",
    "root.rollback": "root.upgrade",
    "root.uninstall": "root.uninstall",
    "diagnostic.updates_apply": "root.upgrade",
    "update.apply": "root.upgrade",
    "update.download": "root.upgrade",
    "update.updates_download": "root.upgrade",
    "library.install": "library.install",
    "library.catalog_install": "library.install",
    "library.restore": "library.install",
    "library.manage": "library.install",
    "library.remove": "library.remove",
    "library.collection_delete": "library.remove",
    "library.import_collection": "library.import",
    "library.import_archive": "library.import",
    "assets.plan_publish": "asset.publish",
}


def action_capability(action_id: Any) -> str | None:
    """Capability an action id needs, or ``None`` for a normal action."""

    return _ACTION_CAPABILITIES.get(str(action_id or "").strip())


# -- audit ---------------------------------------------------------------------


def record_denial(
    accounts: Any,
    account: Any,
    action: Any,
    *,
    surface: str,
    detail: Mapping[str, Any] | None = None,
) -> bool:
    """Best-effort audit entry for a denied administrator-only action.

    Authorization must not fail because the audit log is unwritable: the
    denial itself is the security outcome.  Returns ``True`` when the entry
    was appended, ``False`` when the audit chain was unavailable.
    """

    username = ""
    if isinstance(account, Mapping):
        username = str(account.get("username") or "")
    elif account:
        username = str(account)
    details: dict[str, Any] = {
        "capability": str(action or ""),
        "surface": str(surface or ""),
        "role": str(account.get("role") or "") if isinstance(account, Mapping) else "",
    }
    if detail:
        for key, value in detail.items():
            if value is not None:
                details[str(key)] = value
    try:
        accounts.record_audit("authorization-denied", account=username, details=details)
    except Exception:  # noqa: BLE001 - audit is evidence, not a gate
        return False
    return True
