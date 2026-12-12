"""Catalog-driven MCP server for Operon 0.0.0.

There is exactly one tool list in the product: :mod:`operon.command_catalog`.
This adapter exposes the catalog entries the model marks as agent surfaces and
nothing else; it never keeps its own command names.

One call walks five gates:

1. the MCP token (``--mcp-token`` or ``OPERON_MCP_TOKEN``) is verified against
   the account store every time - a revoked or expired key stops working at
   the next call, not at the next server start;
2. the account role must appear in the catalog ``roles`` of that command;
3. a command whose catalog ``ticket`` is not ``none`` must carry a one-shot
   ticket in the ``ticket`` argument; the ticket is consumed here and the
   human who signed it is audited by :mod:`operon.accounts`;
4. the arguments are validated against the catalog, never against free text;
5. the command runs through the same CLI entry a terminal uses
   (``operon/root_cli.py:main``), in-process, and its JSON reply is returned.

The server is stdio-only.  It owns no model provider, no credentials and no
chat implementation.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from . import command_catalog
from .accounts import Accounts, AccountsError
from .paths import data_dir, secrets_dir
from .command_catalog import ArgSpec, Catalog, CommandSpec

TOKEN_ENV = "OPERON_MCP_TOKEN"
SERVER_NAME = "operon"
MAX_TOOL_NAME = 64
MAX_RESULT_BYTES = 256 * 1024

#: Ticket failures speak the catalog vocabulary; the account layer uses its own
#: codes (``elevated_*``) and both must not leak into two different error sets.
_TICKET_ERRORS = {
    "invalid_elevated": "ticket_unknown",
    "elevated_expired": "ticket_expired",
    "elevated_used": "ticket_consumed",
    "elevated_purpose_mismatch": "ticket_plan_mismatch",
    "purpose_invalid": "ticket_unknown",
}

#: Module owner -> CLI family.  The root shell spells the family shorter than
#: the module id (``slot install`` runs ``slot-installer.install``).
MODULE_FAMILIES = {
    "asset": "asset",
    "capsule": "capsule",
    "env": "env",
    "graph": "graph",
    "run": "run",
    "slot-build": "slot",
    "slot-installer": "slot",
    "library-build": "library",
    "library-installer": "library",
}

INSTRUCTIONS = (
    "Operon root tools. Every tool is one command from the root command catalog. "
    "Pass a valid MCP key with the server (--mcp-token or OPERON_MCP_TOKEN); the "
    "key's account and role decide what runs. Commands that need a human ticket "
    "take a 'ticket' argument issued by 'operon elevated issue --purpose <command>'."
)


class ToolError(ValueError):
    """A request that the catalog rejects before anything runs."""

    def __init__(self, code: str, message: str, details: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = dict(details) if details is not None else None


@dataclass(frozen=True)
class ToolSpec:
    """One exposed catalog command, ready to serve."""

    name: str
    command: CommandSpec
    description: str
    input_schema: dict[str, Any]

    @property
    def owner(self) -> str:
        return self.command.owner


def installation_root() -> Path:
    """The application tree this adapter was started from."""
    return Path(__file__).resolve().parents[1]


def require_installation(root: Path | None = None) -> Path:
    """Refuse to serve from an installation that no longer exists."""
    value = (root or installation_root()).resolve()
    if not (value / "operon" / "managed_pool.py").is_file():
        raise SystemExit(
            f"Operon MCP server: the installation at {value} was removed or replaced; "
            "restart the MCP client so it starts the current version."
        )
    return value


# -- exposure ----------------------------------------------------------------
def tool_name(command_id: str) -> str:
    """Return one stable MCP tool name for a catalog command id.

    Dots become double underscores because most MCP clients reject or rewrite
    dotted tool names: ``slot-installer.install`` -> ``slot_installer__install``.
    """
    family, _, verb = command_id.partition(".")
    raw = f"{family}__{verb}".lower()
    cleaned = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in raw)
    if len(cleaned) > MAX_TOOL_NAME:
        cleaned = cleaned[:MAX_TOOL_NAME]
    return cleaned


def is_exposed(command: CommandSpec) -> bool:
    """True when the agent surface owns this catalog entry (model 7.5).

    Module commands are all exposed; their dangerous ones carry a ticket in the
    catalog row.  Root-owned commands are exposed only when they are safe
    queries the ``agent`` role may run - never accounts, root settings, tokens,
    tickets or remote profiles.
    """
    if command.owner != command_catalog.CATALOG_MODULE:
        return True
    return command.kind == "query" and "agent" in command.roles


def _file_argument(command: CommandSpec) -> tuple[str, str, bool] | None:
    if not command.file_flag:
        return None
    name = command.file_flag[2:].replace("-", "_")
    return name, command.file_flag, bool(command.file_required)


def _argument_schema(arg: ArgSpec) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": arg.type}
    if arg.enum:
        schema["enum"] = list(arg.enum)
    if arg.help:
        schema["description"] = arg.help
    if arg.repeatable:
        schema = {"type": "array", "items": schema}
        if arg.help:
            schema["description"] = arg.help
    return schema


def input_schema(command: CommandSpec) -> dict[str, Any]:
    """JSON schema for one tool, derived only from the catalog row."""
    properties: dict[str, Any] = {}
    required: list[str] = []
    file_argument = _file_argument(command)
    if file_argument is not None:
        name, _flag, is_required = file_argument
        properties[name] = {
            "type": "string",
            "description": "Path to the JSON plan or artifact this command reads.",
        }
        if is_required:
            required.append(name)
    for arg in command.args:
        properties[arg.name] = _argument_schema(arg)
        if arg.required:
            required.append(arg.name)
    if command.ticket != "none":
        properties["ticket"] = {
            "type": "string",
            "description": (
                "Single-use human ticket from 'operon elevated issue --purpose %s'; "
                "it is consumed by this call." % command.id
            ),
        }
        required.append("ticket")
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = sorted(required)
    return schema


def tool_definitions(
    catalog: Catalog | None = None, module: str | None = None
) -> tuple[ToolSpec, ...]:
    """Return every tool this adapter serves, in catalog order."""
    loaded = catalog if catalog is not None else command_catalog.load_catalog()
    if module is not None and module not in loaded.manifests:
        raise ToolError(
            "module_unknown",
            "no core module named %r" % module,
            {"modules": sorted(loaded.manifests)},
        )
    specs: list[ToolSpec] = []
    for command in loaded.commands:
        if not is_exposed(command):
            continue
        if module is not None and command.owner != module:
            continue
        specs.append(
            ToolSpec(
                name=tool_name(command.id),
                command=command,
                description=f"{command.description} (command {command.id})".strip(),
                input_schema=input_schema(command),
            )
        )
    return tuple(specs)


# -- argument translation ----------------------------------------------------
def _scope_allows(scope, command_id):
    """Return True when a comma separated MCP token scope covers one command."""

    import fnmatch

    for part in str(scope or "*").split(","):
        pattern = part.strip()
        if pattern and (pattern == "*" or fnmatch.fnmatchcase(command_id, pattern)):
            return True
    return False


def _argument_names(command: CommandSpec) -> set[str]:
    names = {arg.name for arg in command.args}
    file_argument = _file_argument(command)
    if file_argument is not None:
        names.add(file_argument[0])
    if command.ticket != "none":
        names.add("ticket")
    return names


def _build_arguments(command: CommandSpec, arguments: Mapping[str, Any]) -> list[str]:
    """Translate validated JSON arguments into CLI tokens."""
    tail: list[str] = []
    file_argument = _file_argument(command)
    if file_argument is not None:
        name, flag, is_required = file_argument
        if name in arguments:
            value = arguments[name]
            if not isinstance(value, str) or not value.strip():
                raise ToolError("invalid_arguments", "%r must be a non-empty path" % name)
            tail.extend([flag, value])
        elif is_required:
            raise ToolError("invalid_arguments", "missing required argument %r" % name)
    for arg in command.args:
        if arg.name not in arguments:
            if arg.required:
                raise ToolError("invalid_arguments", "missing required argument %r" % arg.name)
            continue
        value = arguments[arg.name]
        if arg.type == "boolean":
            if not isinstance(value, bool):
                raise ToolError("invalid_arguments", "%r must be a boolean" % arg.name)
            if arg.flag is None:
                tail.append("true" if value else "false")
            elif value:
                tail.append(arg.flag)
            continue
        if arg.repeatable:
            if not isinstance(value, (list, tuple)):
                raise ToolError("invalid_arguments", "%r must be an array" % arg.name)
            for item in value:
                if not isinstance(item, str):
                    raise ToolError("invalid_arguments", "%r items must be strings" % arg.name)
                if arg.flag:
                    tail.extend([arg.flag, item])
                else:
                    tail.append(item)
            continue
        if arg.type == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ToolError("invalid_arguments", "%r must be an integer" % arg.name)
        elif not isinstance(value, str):
            raise ToolError("invalid_arguments", "%r must be a string" % arg.name)
        if arg.enum and str(value) not in arg.enum:
            raise ToolError(
                "invalid_arguments",
                "%r must be one of %s" % (arg.name, ", ".join(arg.enum)),
            )
        token = str(value)
        if arg.flag:
            tail.extend([arg.flag, token])
        else:
            tail.append(token)
    return tail


def _error(code: str, message: str, details: Mapping[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        body["details"] = dict(details)
    return {"error": body}


def _clip(text: str) -> str:
    if len(text) <= MAX_RESULT_BYTES:
        return text
    return text[:MAX_RESULT_BYTES] + "\n...[truncated]"


def _decode_json(text: str) -> Any:
    """Return the JSON reply from a CLI capture.

    The root shell pretty-prints with ``indent=2`` in some commands and streams
    one line in others, so the whole capture is tried first and then the last
    decodable JSON value.
    """
    stripped = text.strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except ValueError:
        pass
    for line in reversed([item for item in stripped.splitlines() if item.strip()]):
        try:
            return json.loads(line)
        except ValueError:
            continue
    decoder = json.JSONDecoder()
    for index in range(len(stripped) - 1, -1, -1):
        if stripped[index] != "{":
            continue
        try:
            value, _end = decoder.raw_decode(stripped[index:])
        except ValueError:
            continue
        return value
    return None


# -- execution ---------------------------------------------------------------
def _cli_target(command: CommandSpec) -> tuple[str, str]:
    """Return the CLI ``(family, verb)`` that implements a catalog command.

    Module-owned commands are reached through the flat family named after the
    module (``slot-installer install``), which is also the command prefix.
    """

    family, _, verb = command.id.partition(".")
    if command.owner != command_catalog.CATALOG_MODULE:
        family = command.owner
    return family, verb


def _run_cli(root: Path, token: str, command: CommandSpec, tail: list[str]) -> dict[str, Any]:
    """Run one command through the root CLI and return its JSON reply."""
    from . import root_cli

    family, verb = _cli_target(command)
    # Single-word catalog commands (``version.version``) are reached through a
    # verb-less CLI family: repeating the verb makes argparse reject it.
    words = [family] if verb == family else [family, verb]
    argv = ["--root", str(root), "--json", "--token", token, *words, *tail]
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            exit_code = root_cli.main(argv)
    except SystemExit as exc:  # argparse in the CLI can still call sys.exit
        exit_code = exc.code if isinstance(exc.code, int) else 1
    except Exception as exc:  # keep the transport alive; report the failure
        return _error("internal_error", str(exc))
    payload = _decode_json(out.getvalue())
    if payload is None:
        payload = _decode_json(err.getvalue())
    if isinstance(payload, dict):
        return payload
    return {
        "ok": False,
        "exit": exit_code,
        "stdout": _clip(out.getvalue()),
        "stderr": _clip(err.getvalue()),
    }


def dispatch_tool(
    root: str | Path,
    token: str | None,
    command_id: str,
    arguments: Mapping[str, Any] | None = None,
    *,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    """Run one catalog command for one MCP key and return structured JSON."""
    loaded = catalog if catalog is not None else command_catalog.load_catalog()
    command = loaded.by_id(command_id)
    if command is None or not is_exposed(command):
        return _error(
            "tool_unknown",
            "no exposed command %r" % command_id,
            {"commands": [spec.command.id for spec in tool_definitions(loaded)]},
        )
    root_path = Path(root).expanduser()
    accounts = Accounts(data_dir(root_path), secrets_dir(root_path))
    try:
        account = accounts.verify_mcp_key(str(token or ""))
    except AccountsError as exc:
        return _error("unauthorized", "MCP token rejected: %s" % exc)
    role = str(account.get("role") or "user")
    scope = str(account.get("scope") or "*")
    if not _scope_allows(scope, command.id):
        return _error(
            "scope_denied",
            "MCP token scope %r does not allow %s" % (scope, command.id),
            {"scope": scope},
        )
    if role not in command.roles:
        return _error(
            "permission_denied",
            "role %r may not run %s" % (role, command.id),
            {"roles": list(command.roles)},
        )
    payload = dict(arguments or {})
    unknown = sorted(set(payload) - _argument_names(command))
    if unknown:
        return _error(
            "invalid_arguments",
            "unknown argument(s): %s" % ", ".join(unknown),
            {"arguments": sorted(_argument_names(command))},
        )
    ticket: str | None = None
    if command.ticket != "none":
        raw = payload.pop("ticket", None)
        if not isinstance(raw, str) or not raw.strip():
            return _error(
                "ticket_required",
                "%s needs a one-shot ticket in the 'ticket' argument "
                "(operon elevated issue --purpose %s)" % (command.id, command.id),
            )
        ticket = raw.strip()
    try:
        tail = _build_arguments(command, payload)
    except ToolError as exc:
        return _error(exc.code, str(exc), exc.details)
    if ticket is not None:
        # The root CLI catalog gate consumes the ticket exactly once.
        tail = [*tail, "--ticket", ticket]
    session = accounts.issue_local_session(
        str(account.get("username")), source="mcp", channel="mcp"
    )
    try:
        result = _run_cli(root_path, session["token"], command, tail)
    finally:
        try:
            accounts.logout(session["token"])
        except Exception:
            pass
    try:
        accounts.record_audit(
            "mcp-call",
            account=str(account.get("username")),
            details={
                "command": command.id,
                "role": role,
                "ticket": bool(ticket),
                "result": "error" if "error" in result else "ok",
            },
        )
    except Exception:
        pass
    return result


# -- transport ---------------------------------------------------------------
def _product_version() -> str:
    try:
        from . import __version__ as value

        return str(value)
    except Exception:
        return "0.0.0"


def build_server(
    root: str | Path,
    token: str,
    *,
    catalog: Catalog | None = None,
    module: str | None = None,
):
    """Create the low-level MCP server that serves the catalog to stdio."""
    from .mcp_compat import require as require_mcp_sdk

    require_mcp_sdk()
    from mcp.server.lowlevel import Server
    from mcp.types import TextContent, Tool

    loaded = catalog if catalog is not None else command_catalog.load_catalog()
    specs = tool_definitions(loaded, module=module)
    by_name = {spec.name: spec for spec in specs}
    by_command = {spec.command.id: spec for spec in specs}
    root_path = Path(root).expanduser()

    server = Server(
        SERVER_NAME,
        version=_product_version(),
        instructions=INSTRUCTIONS,
    )

    def _text(payload: Mapping[str, Any]) -> list[Any]:
        return [
            TextContent(
                type="text",
                text=json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str),
            )
        ]

    @server.list_tools()
    async def _list_tools() -> list[Any]:
        return [
            Tool(
                name=spec.name,
                description=spec.description,
                inputSchema=spec.input_schema,
            )
            for spec in specs
        ]

    @server.call_tool()
    async def _call_tool(name: str, arguments: dict[str, Any] | None) -> list[Any]:
        spec = by_name.get(name) or by_command.get(name)
        if spec is None:
            return _text(_error("tool_unknown", "no tool named %r" % name))
        return _text(dispatch_tool(root_path, token, spec.command.id, arguments, catalog=loaded))

    return server


async def _serve_stdio(server: Any) -> None:
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def _serve_options(arguments: Any) -> dict[str, Any]:
    """Accept a legacy argparse namespace or an argv list."""
    if arguments is not None and not isinstance(arguments, (list, tuple)):
        return {
            "root": getattr(arguments, "root", None),
            "token": getattr(arguments, "mcp_token", None) or os.environ.get(TOKEN_ENV),
            "module": getattr(arguments, "module", None),
        }
    parser = argparse.ArgumentParser(prog="operon mcp", description="Operon MCP stdio server")
    parser.add_argument("--root", default=None, help="root data directory (default: OPERON_ROOT)")
    parser.add_argument("--mcp-token", default=None, help="MCP key; default: OPERON_MCP_TOKEN")
    parser.add_argument("--module", default=None, help="serve only this core module")
    options = parser.parse_args(list(arguments) if arguments is not None else None)
    return {
        "root": options.root,
        "token": options.mcp_token or os.environ.get(TOKEN_ENV),
        "module": options.module,
    }


def _default_root() -> Path:
    from .root_cli import DEFAULT_ROOT

    return Path(os.environ.get("OPERON_ROOT") or DEFAULT_ROOT)


def _fail(code: str, message: str) -> None:
    sys.stderr.write(json.dumps(_error(code, message), ensure_ascii=False) + "\n")
    sys.stderr.flush()


def serve(arguments: Any = None) -> int:
    """Serve the catalog over stdio; fail closed without a valid token."""
    options = _serve_options(arguments)
    token = options.get("token")
    if not isinstance(token, str) or not token.strip():
        _fail("mcp_token_required", "set %s or pass --mcp-token" % TOKEN_ENV)
        return 2
    root = Path(options["root"]).expanduser() if options.get("root") else _default_root()
    try:
        require_installation()
    except SystemExit as exc:
        _fail("installation_replaced", str(exc))
        return 2
    accounts = Accounts(data_dir(root), secrets_dir(root))
    try:
        accounts.verify_mcp_key(token.strip())
    except AccountsError as exc:
        _fail("invalid_mcp_token", "MCP token rejected: %s" % exc)
        return 3
    try:
        catalog = command_catalog.load_catalog()
        server = build_server(root, token.strip(), catalog=catalog, module=options.get("module"))
    except (ToolError, command_catalog.CatalogError) as exc:
        _fail("catalog_invalid", str(exc))
        return 2
    except Exception as exc:  # the MCP SDK or the catalog is unusable
        _fail("mcp_sdk_incompatible", str(exc))
        return 2
    try:
        asyncio.run(_serve_stdio(server))
    except KeyboardInterrupt:
        return 130
    return 0


def main(argv: list[str] | None = None) -> int:
    return serve(argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
