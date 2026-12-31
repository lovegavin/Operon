"""Shared URL command dispatch. See docs/protocol/{identity,remote-connection,security}.md."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from importlib import import_module
from typing import Mapping

from .accounts import AccountsError, _ACCOUNT_APPROVALS
from .authorization import role_allows
from . import transfer_dispatch

# Withdrawn local or delegated operations cannot reappear through the catalog.
_RETIRED = {
    "analysis.build", "analysis.import-csv", "library-installer.install",
    "asset.resolve", "library-installer.deploy-assets",
    "analysis.review", "analysis.delegate", "analysis.collect", "analysis.cancel-remote",
    "analysis.link", "analysis.stage-file", "analysis.request-assets", "analysis.request-plan",
    "analysis.asset-requests", "analysis.save-asset-request", "analysis.verify-assets",
    "root.update", "root.uninstall", "mailbox.put", "asset.add",
    "library-installer.fetch-assets", "library-installer.fetch-status", "library-installer.verify-assets",
    "library-installer.search", "mcp.serve", "host.status",
}
SOURCE_FIELDS = {
    "analysis.import-graph": "document",
    "analysis.inspect-capsule": "plan",
    "analysis.import-capsule": "plan",
    "analysis.compare": "reference",
}
EXPORTS = {"analysis.export", "analysis.export-graph", "analysis.export-capsule"}
_INTERACTIVE = ContextVar("operonsi_verified_credential", default=None)
_SESSION_ONLY = {"mail.bind", "mail.verify", "mail.unbind", "account.password", "auth.logout", "elevated.issue"}
_OWNER_ONLY = {"account.set-role", "account.transfer-owner"}


@contextmanager
def command_credential(token, kind):
    """Let internal handlers recheck the original scoped key without minting a login."""
    marker = _INTERACTIVE.set((token, kind))
    try:
        yield
    finally:
        _INTERACTIVE.reset(marker)


def credential_kind(token):
    active = _INTERACTIVE.get()
    return active[1] if active and active[0] == token else None


def external_args(spec):
    field = SOURCE_FIELDS.get(spec.id)
    return tuple(replace(arg, name="source_path", flag="--source-path", required=True,
                         help="Choose an existing personal workspace file")
                 if arg.name == field else arg for arg in spec.args)


def charge_export(root, account, command, result, verify):
    """Count the file payload once regardless of its JSON or base64 transport encoding."""
    if command not in EXPORTS or not isinstance(result, dict):
        return
    from .analysis import AnalysisError, Workspace
    from .paths import data_dir
    from .transfer_usage import charge
    from src.web.v0.errors import ApiError

    count = (len(result["document"].encode("utf-8")) if command == "analysis.export-graph"
             else sum(file["bytes"] for file in result["files"].values()))
    try:
        def connected():
            transfer_dispatch.check_connection()
            verify()

        charge(Workspace(data_dir(root), account, root=root), "download", count, verify=connected)
    except AnalysisError as error:
        raise ApiError(error.code, str(error), status=413 if error.code == "transfer_quota_exceeded" else 403) from None
    except AccountsError:
        raise ApiError("unauthorized", "The credential is invalid or expired", status=401) from None


def public_metadata(command, value):
    """Project internal paths out of service metadata without mutating any sealed receipt."""
    if not command.startswith(("receipt.", "module.", "asset.", "env.", "library-installer.")):
        return value

    def project(item):
        if isinstance(item, list):
            return [project(entry) for entry in item]
        if not isinstance(item, dict):
            return item
        result = {}
        for name, field in item.items():
            if name in {"mailbox", "console_path", "plan_path", "plans_root", "assets_root",
                        "origin_note", "references_at_removal"}:
                continue
            if name in ("root", "data", "manifest") and isinstance(field, str):
                continue
            if name in ("path", "source_path", "target_path", "file_path", "directory") and isinstance(field, str):
                if not field.startswith(("~/", "@root/")):
                    continue
            if name in ("plans", "library_plans", "verification_refs") and isinstance(field, list):
                continue
            result[name] = project(field)
        if isinstance(item.get("references_at_removal"), list):
            result["ref_count"] = None if item.get("references_incomplete") else len(item["references_at_removal"])
        return result

    return project(value)


def retired(command):
    return command.startswith("remote.") or command in _RETIRED


def session_only(command):
    return command in _SESSION_ONLY or command.startswith(("api-token.", "mcp-token."))


def modules():
    for name in ("access_operations", "workspace_operations", "capsule_operations"):
        try:
            yield import_module("." + name, __package__)
        except ModuleNotFoundError as error:
            if error.name != __package__ + "." + name:
                raise


def handler(command):
    return next((module for module in modules() if command in module.COMMANDS), None)


def may_attach_files(account):
    if not account or not account.get("credential_kind"):
        return True
    from .mcp_server import _scope_allows
    return _scope_allows(account.get("scope", ""), "workspace.download")


def schema(command, account=None):
    """Describe the permitted inputs without mutating the shared command catalog."""
    module = handler(command.id)
    if module is None:
        return None
    spec = dict(getattr(module, "SCHEMAS", {}).get(command.id, {"type": "object", "properties": {}}))
    fields = spec["properties"] = dict(spec["properties"])
    if command.id in ("mail.draft", "mail.send", "mail.submit") and not may_attach_files(account):
        fields.pop("attachments", None)
        fields.pop("confirm_private", None)
    if command.id == "transfer.start":
        directions = [direction for direction in ("upload", "download")
                      if account is None or allowed(account, command, {"direction": direction})]
        fields["direction"] = {**fields["direction"], "enum": directions}
        if "upload" not in directions:
            fields.pop("bytes")
            fields.pop("sha256")
        elif "download" not in directions:
            spec["required"] = [*spec["required"], "bytes", "sha256"]
    if command.ticket == "command":
        fields["ticket"] = {"type": "string", "description": "Personal one-use approval"}
        spec["required"] = [*spec.get("required", ()), "ticket"]
    return spec


def catalog_commands(builtin):
    from .command_catalog import CommandSpec, CatalogError

    commands = {}
    for command in builtin:
        if retired(command.id):
            continue
        roles = tuple(role for role in command.roles if role != "owner")
        if command.id.startswith("library-installer.") and command.id != "library-installer.list":
            roles = ("admin",)
        args = command.args
        if command.id == "asset.list":
            args = tuple(arg for arg in args if arg.name != "plans")
            command = replace(command, description="List stored assets")
        if command.id == "analysis.jobs":
            args = tuple(arg for arg in args if arg.name != "local_only")
            command = replace(command, description="List this account's local run queue and progress")
        commands[command.id] = replace(command, roles=roles, args=args)
    for module in modules():
        for command, (description, kind, role) in module.COMMANDS.items():
            if (role not in ("user", "admin") or kind not in ("query", "invoke")
                    or retired(command) or command in commands and module.__name__ != "operonsi.access_operations"):
                raise CatalogError(f"Invalid URL command {command}")
            commands[command] = CommandSpec(
                id=command, owner="url", name=command, kind=kind, description=description,
                roles=("admin", "user") if role == "user" else ("admin",),
                mutates=kind == "invoke", requires_receipt=False,
                ticket="command" if command in _ACCOUNT_APPROVALS else "none")
    return tuple(commands.values())


# A different delivery method must not bypass the authority for its source.
_ADDITIONAL_SCOPES = {
    "mail.submit": ("mail.send", "mail.read"),
    "mail.save": ("mail.read",),
    "mail.review": ("mail.read",),
    "workspace.save-graph": ("analysis.export-graph",),
    "workspace.save-capsule": ("analysis.export-capsule",),
    "workspace.receipt": ("analysis.result",),
    "capsule.receipts": ("analysis.list",),
    "capsule.save-record": ("analysis.result",),
    "capsule.extract": ("analysis.result", "analysis.export"),
}


def allowed(account: Mapping, spec, args=None):
    if retired(spec.id) or not role_allows(account, spec.roles):
        return False
    if spec.id in _OWNER_ONLY and not account.get("is_owner"):
        return False
    if spec.id in {"account.bootstrap", "account.recover", "auth.login", "mailbox.ls", "host.serve",
                   "elevated.issue", "auth.logout"}:
        return False
    if not account.get("credential_kind"):
        return True
    from .mcp_server import _scope_allows
    scope = account.get("scope")
    if not scope or session_only(spec.id) or not _scope_allows(scope, spec.id):
        return False
    if any(not _scope_allows(scope, key) for key in _ADDITIONAL_SCOPES.get(spec.id, ())):
        return False
    if (spec.id in ("mail.draft", "mail.send") and args and args.get("attachments")
            and not may_attach_files(account)):
        return False
    if spec.id.startswith("transfer."):
        direction = {"transfer.get": "download", "transfer.put": "upload"}.get(spec.id)
        if spec.id == "transfer.start" and args is not None:
            direction = args.get("direction")
        choices = (direction,) if direction is not None else ("upload", "download")
        if not any(d in ("upload", "download") and _scope_allows(scope, "workspace." + d) for d in choices):
            return False
    if args is not None:
        if ((spec.id == "analysis.show" and args.get("graph_inputs") or spec.id == "analysis.save" and "files" in args)
                and not _scope_allows(scope, "analysis.inspect")):
            return False
        if (spec.id == "analysis.preview" and args.get("expanded") and not _scope_allows(scope, "analysis.show")):
            return False
        if (("resume_from" in args or spec.id == "analysis.export-capsule" and "run" in args
             or spec.id == "analysis.list" and args) and not _scope_allows(scope, "analysis.result")):
            return False
        if spec.id == "analysis.jobs" and args.get("expanded") and not all(
                _scope_allows(scope, key) for key in ("analysis.status", "analysis.show", "analysis.result")):
            return False
    return True


def execute(root, accounts, token, spec, args, ticket=None, *, mcp=False):
    from src.web.v0.errors import ApiError

    def verify():
        try:
            if mcp:
                return accounts.verify_mcp_key(token)
            return accounts.verify_http(token)
        except AccountsError as error:
            raise ApiError("unauthorized", "The credential is invalid or expired", status=401) from error

    account = verify()

    def authorize():
        if transfer_dispatch.scheduled(spec.id):
            transfer_dispatch.check_connection()
        active = verify()
        if (active["username"] != account["username"] or active["created_at"] != account["created_at"]
                or not allowed(active, spec, args)):
            raise ApiError("permission_denied", "Account or command permission changed", status=403)
        return active

    actor = authorize()
    try:
        if spec.id == "studio.package":
            forward = getattr(getattr(accounts, "studio_update", None), "forward_package", None)
            if forward is not None:
                import asyncio

                # The original listener owns the switch and validates this credential again.
                call = forward(token, args, mcp)
                return asyncio.run_coroutine_threadsafe(call, accounts.service_loop).result()
        if spec.ticket == "command":
            if not ticket:
                raise ApiError("ticket_required", "Confirm with your current password", status=403)
            accounts.consume_elevated(ticket, spec.id, root_actor=actor)
        return handler(spec.id).execute(root, accounts, actor, spec.id, args, authorize=authorize)
    except AccountsError as error:
        raise ApiError(error.code, str(error)) from error
