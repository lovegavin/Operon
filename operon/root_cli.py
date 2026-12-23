"""Root command line for an Operon root.

``python -m operon.root_cli <command>`` exposes only the root's built-in
commands: local accounts, module catalog discovery, mailbox submission,
receipts, root status/mode/audit, remote profiles and help.

Business operators, slots and libraries are always reached through the
mailbox.  This module never imports or executes them directly.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import sys
import time
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .version import build_int as _product_build
from .accounts import (COMPUTE_COMMANDS, DEFAULT_MCP_KEY_TTL_DAYS, LIMIT_FIELDS, SET_COMPUTE_LIMITS,
                       Accounts, AccountsError, compute_limit_target)
from .authorization import (
    AuthorizationError,
    cli_capability,
    is_admin,
    is_owner,
    record_denial,
    role_allows,
)
from .mailbox import Mailbox, MailboxError
from .receipts import ReceiptError, ReceiptStore, iso_utc as _receipt_timestamp
from .root_remote import RemoteAdapter, RemoteError, public_profile
from .root_loop import DEFAULT_INTERVAL
from .data_schema import DataSchemaError, ensure_data_schema
from . import paths
from . import root_maintenance as maintenance
from .mcp_service import client_config as _mcp_client_config, client_endpoint

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_TARGET = 4
EXIT_UNIMPLEMENTED = 5
EXIT_REMOTE = 5

DEFAULT_ROOT = "~/.operon"
SESSION_SCHEMA = "operon-root-session/1"
MODE_SCHEMA = "operon-root-mode/1"
AUDIT_LIMIT = 20
RECEIPT_POLL_SECONDS = 0.25

# Cross-root transport is compute-execution only.  Keep these retired command
# names explicit so an old script gets a deterministic explanation instead of
# an argparse syntax error.
_REMOVED_REMOTE_VERBS = frozenset(
    {
        "build-capsule",
        "deploy-assets",
        "deploy-plan",
        "install",
        "inventory",
        "remove-capsule",
        "uninstall-library",
        "uninstall-slot",
    }
)
_REMOVED_REMOTE_COMMANDS = frozenset("remote." + verb for verb in _REMOVED_REMOTE_VERBS)
_ALLOWED_REMOTE_COMMANDS = frozenset(
    {
        "remote.add",
        "remote.check",
        "remote.connect",
        "remote.list",
        "remote.login",
        "remote.remove",
        "remote.run",
        "remote.show",
        "remote.use",
    }
)

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

# Minimal catalog used when operon.root_modules cannot be imported.  These are
# root built-ins, not business operators; the mailbox remains the only route
# to the latter.
FALLBACK_MODULES = (
    {
        "module": "root",
        "version": "1.0",
        "description": "Root identity, mode and audit",
        "help": "Built-in commands: root status, root mode, root audit.",
    },
    {
        "module": "accounts",
        "version": "1.0",
        "description": "Local accounts, sessions and lockouts",
        "help": "Built-in commands: account bootstrap|list|create|disable|enable|delete|reset|unlock|password.",
    },
    {
        "module": "mailbox",
        "version": "1.0",
        "description": "Plan mailbox for business modules",
        "help": "Built-in commands: mailbox put, mailbox ls.",
    },
    {
        "module": "receipts",
        "version": "1.0",
        "description": "Execution receipt index",
        "help": "Built-in commands: receipt ls, receipt show, receipt wait.",
    },
    {
        "module": "remote",
        "version": "1.0",
        "description": "Remote root profiles and their SSH/loopback transport",
        "help": "Built-in commands: remote add|connect|list|login|remove|run|show|use.",
    },
)

_ACCOUNTS_EXIT_CODES = {
    "invalid_credentials": EXIT_AUTH,
    "account_disabled": EXIT_AUTH,
    "account_locked": EXIT_AUTH,
    "invalid_token": EXIT_AUTH,
    "invalid_password": EXIT_AUTH,
    "username_invalid": EXIT_USAGE,
    "role_invalid": EXIT_USAGE,
    "password_invalid": EXIT_USAGE,
    "password_reserved": EXIT_USAGE,
    "already_initialized": EXIT_TARGET,
    "account_exists": EXIT_TARGET,
    "account_unknown": EXIT_TARGET,
    "state_corrupt": EXIT_TARGET,
    "secrets_unavailable": EXIT_TARGET,
    "secrets_invalid": EXIT_TARGET,
    "audit_corrupt": EXIT_TARGET,
}

_MAILBOX_USAGE_CODES = {
    "invalid_module",
    "invalid_version",
    "invalid_plan_id",
    "invalid_kind",
    "invalid_plan_type",
    "invalid_payload",
    "invalid_state",
    "invalid_actor",
    "invalid_channel",
    "invalid_remote",
    "invalid_origin",
}


class CLIError(Exception):
    """A command failure with a stable code and process exit status."""

    def __init__(self, code, message, exit_code=EXIT_TARGET, details=None):
        self.code = str(code)
        self.message = str(message or "")
        self.exit_code = int(exit_code)
        self.details = details
        super().__init__(self.message)


def _map_accounts_error(error):
    code = getattr(error, "code", "accounts_error")
    message = getattr(error, "message", "") or str(error)
    details = getattr(error, "details", None)
    return CLIError(code, message, _ACCOUNTS_EXIT_CODES.get(code, EXIT_TARGET), details)


def _map_mailbox_error(error):
    code = getattr(error, "code", "mailbox_error")
    message = getattr(error, "message", "") or str(error)
    exit_code = EXIT_USAGE if code in _MAILBOX_USAGE_CODES else EXIT_TARGET
    return CLIError(code, message, exit_code)


def _map_remote_error(error):
    code = getattr(error, "code", "remote_error")
    message = getattr(error, "message", "") or str(error)
    details = getattr(error, "details", None)
    exit_code = getattr(error, "exit_code", EXIT_REMOTE)
    return CLIError(code, message, exit_code, details)


def _remote_name(args):
    positional = getattr(args, "name", None)
    option = getattr(args, "name_option", None)
    if positional and option:
        raise CLIError(
            "usage_error",
            "pass the remote name once, positionally or as --name",
            EXIT_USAGE,
        )
    name = option or positional
    if not name:
        raise CLIError("usage_error", "a remote name is required", EXIT_USAGE)
    return name


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _default_root():
    return paths.default_root()


def _os_user():
    try:
        return getpass.getuser()
    except Exception:  # pragma: no cover - unusual hosts without a user name
        return os.environ.get("USER") or os.environ.get("USERNAME") or "unknown"


def _json_text(value):
    return json.dumps(value, indent=2, sort_keys=True)


_KIND_ALIASES = {
    ("slot-installer", "install"): "slot-install",
    ("slot-installer", "uninstall"): "slot-uninstall",
    ("slot-build", "build"): "slot-build",
    ("library-installer", "install"): "library-install",
    ("library-installer", "uninstall"): "library-uninstall",
    ("graph", "save"): "graph",
    ("graph", "delete"): "graph-delete",
    ("capsule", "build"): "capsule-build",
}


def _canonical_kind(module, kind):
    return _KIND_ALIASES.get((module, kind), kind)


def _cell(value):
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, sort_keys=True)
    else:
        text = str(value)
    return " ".join(text.split())


def _table(headers, rows):
    headers = [str(item) for item in headers]
    cells = [[_cell(value) for value in row] for row in rows]
    widths = [len(item) for item in headers]
    for row in cells:
        for index, value in enumerate(row):
            if index < len(widths):
                widths[index] = max(widths[index], len(value))

    def render(values):
        parts = []
        for index, value in enumerate(values):
            if index < len(widths):
                parts.append(value.ljust(widths[index]))
            else:
                parts.append(value)
        return "  ".join(parts).rstrip()

    lines = [render(headers), render(["-" * width for width in widths])]
    if cells:
        lines.extend(render(row) for row in cells)
    else:
        lines.append("(none)")
    return "\n".join(lines)


def _write_stream(stream, text):
    try:
        stream.write(text + "\n")
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "ascii"
        safe = text.encode(encoding, "replace").decode(encoding, "replace")
        stream.write(safe + "\n")


def _removed_remote_error(command_id):
    return CLIError(
        "remote_management_removed",
        "%s was removed: cross-root transport is run-only; manage the target root "
        "locally or start a capsule with remote.run" % command_id,
        EXIT_USAGE,
        {
            "command": command_id,
            "allowed": sorted(_ALLOWED_REMOTE_COMMANDS),
        },
    )


def _report_bootstrap_error(error, json_output, stderr):
    if json_output:
        body = {"code": error.code, "message": str(error)}
        if error.details is not None:
            body["details"] = error.details
        _write_stream(stderr, _json_text({"error": body}))
    else:
        line = "error: %s" % error.code
        if str(error):
            line += ": " + str(error)
        _write_stream(stderr, line)


def _ensure_private_dir(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _write_private_json(path, value):
    path = Path(path)
    _ensure_private_dir(path.parent)
    text = _json_text(value) + "\n"
    temp = path.with_name("%s.tmp-%d-%d" % (path.name, os.getpid(), time.time_ns()))
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except BaseException:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def _read_json_document(path):
    path = Path(path)
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise
    except (OSError, ValueError) as error:
        raise CLIError("state_corrupt", "cannot read %s: %s" % (path.name, error), EXIT_TARGET)


def _field(item, *names):
    for name in names:
        if isinstance(item, dict):
            value = item.get(name)
        else:
            value = getattr(item, name, None)
        if value is not None:
            return value
    return None


def _normalize_module(item):
    name = _field(item, "module", "name", "id")
    if not isinstance(name, str) or not name.strip():
        return None
    version = _field(item, "version", "module_version", "api_version")
    if version is None:
        version = "1.0"
    description = _field(item, "description", "summary", "title") or ""
    help_text = _field(item, "help", "help_text", "usage", "details") or ""
    return {
        "module": name.strip(),
        "version": str(version),
        "description": str(description),
        "help": str(help_text),
    }


def load_module_catalog():
    """Return (entries, source); fall back to the built-in minimal list."""
    try:
        from . import root_modules

        raw = getattr(root_modules, "MODULES", None)
    except Exception:
        return [dict(entry) for entry in FALLBACK_MODULES], "fallback"
    if raw is None:
        return [dict(entry) for entry in FALLBACK_MODULES], "fallback"

    if isinstance(raw, dict):
        candidates = []
        for name, value in raw.items():
            if isinstance(value, dict):
                merged = dict(value)
                merged.setdefault("module", name)
            else:
                merged = {"module": name, "description": value}
            candidates.append(merged)
    else:
        try:
            candidates = list(raw)
        except TypeError:
            return [dict(entry) for entry in FALLBACK_MODULES], "fallback"

    entries = []
    for item in candidates:
        entry = _normalize_module(item)
        if entry is not None:
            entries.append(entry)
    if not entries:
        return [dict(entry) for entry in FALLBACK_MODULES], "fallback"
    entries.sort(key=lambda item: (item["module"], item["version"]))
    return entries, "root_modules"


def _split_globals(argv):
    """Pull the global options out of argv so they may appear anywhere."""
    root = None
    json_output = False
    token = None
    ticket = None
    rest = []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == "--json":
            json_output = True
        elif item == "--token":
            if index + 1 >= len(argv):
                raise CLIError("usage_error", "--token requires a value", EXIT_USAGE)
            token = argv[index + 1]
            index += 1
        elif item == "--root":
            if index + 1 >= len(argv):
                raise CLIError("usage_error", "--root requires a PATH", EXIT_USAGE)
            root = argv[index + 1]
            index += 1
            if not root:
                raise CLIError("usage_error", "--root requires a non-empty PATH", EXIT_USAGE)
        elif item.startswith("--token="):
            token = item.split("=", 1)[1]
        elif item == "--ticket":
            if index + 1 >= len(argv):
                raise CLIError("usage_error", "--ticket requires a value", EXIT_USAGE)
            ticket = argv[index + 1]
            index += 1
        elif item.startswith("--ticket="):
            ticket = item.split("=", 1)[1]
        elif item.startswith("--root="):
            root = item.split("=", 1)[1]
            if not root:
                raise CLIError("usage_error", "--root requires a non-empty PATH", EXIT_USAGE)
        else:
            rest.append(item)
        index += 1
    return root, json_output, token, ticket, rest


def _pid_alive(pid):
    # True when a process with this pid still exists on this machine.
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED
        if not handle:
            return False
        kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


COMMAND_TREE = """Operon root commands:

  version [--json]
  analysis discover [--query TERMS] [--name OPERATOR] [--version VERSION]
  analysis assets [--capsule ID]
  analysis link --sources JSON [--capsule ID]
  analysis group (--csv TEXT | --csv-stdin) --group COLUMN --value COLUMN [--request-id ID]
  analysis save (--graph JSON | --graph-stdin) [--create-only | --base-revision REVISION]
  analysis show --revision REVISION
  analysis build --revision REVISION (--inputs JSON | --inputs-stdin | --csv-stdin)
  analysis preview --capsule ID
  analysis review --capsule ID --target NAME --expected-root-id ID --expected-account ACCOUNT
  analysis run --capsule ID [--request-id ID]
  analysis submit --capsule ID --request-id ID  (local queue, processed by host serve)
  analysis jobs
  analysis status --run ID
  analysis cancel --run ID
  analysis result --capsule ID --run ID
  analysis export --capsule ID --run ID [--format json]
  analysis list [--group COLUMN --value COLUMN]
  account bootstrap [--user USER] [--token-file FILE]
  account bootstrap-token [--token-file FILE]
  account list
  account create USER [--role admin|agent]
  account disable USER
  account enable USER
  account delete USER
  account reset USER
  account unlock USER
  account grant-compute USER
  account revoke-compute USER
  account compute-usage
  account set-compute-limits USER --max-plan-bytes BYTES --max-runs N --max-running N --step-budget N
  account password [--user USER]
  login --user USER [--password-stdin]
  logout
  profile
  auth login --user USER [--password-stdin]
  auth logout
  auth profile
  elevated issue [--purpose PURPOSE] [--password-stdin]
  elevated list
  elevated revoke TICKET_ID
  mcp-token issue --account USER [--scope @results|@analysis|SCOPE] [--expires 7d]
  mcp-token list [--user USER] [--all]
  mcp-token revoke KEY_ID
  module list
  module help [MODULE] [--version VERSION]
  module describe MODULE
  mailbox put --file PLAN.json [--module M] [--version V] [--kind KIND] [--remote NAME]
  mailbox ls --module M --version V [--state inbox|running|done]
  receipt ls [--plan-id PLAN_ID]
  receipt show PLAN_ID
  receipt wait PLAN_ID [--timeout SECONDS]
  root status
  root mode [loopback|public] [--confirm-external]
  root audit
  host status [--json]
  host run [--interval SECONDS] [--once]
  host serve [--host HOST] [--port PORT] [--tls-cert FILE --tls-key FILE] [--public-url HTTPS_ORIGIN]
             [--mcp-token TOKEN] [--releases DIR] [--open]
  host service install|uninstall|start|stop
  slot-build build --source DIR [--out FILE]
  slot-installer install --file FILE [--replace]
  slot-installer uninstall NAME VERSION
  slot-installer list
  library-build build --source DIR [--out FILE]
  library-installer install --file FILE [--replace]
  library-installer deploy-assets [--library L] [--version V] [--plan F] [--max-bytes N] [--budget-bytes N] [--dry-run]
  library-installer fetch-assets [--library L] [--version V] [--plan F] [--dest D] [--concurrency N] [--only ID] [--dry-run]
  library-installer verify-assets [--library L] [--version V] [--plan F] [--dest D] [--digest-limit N]
  library-installer fetch-status [--library L] [--version V] [--plan F] [--dest D]
  library-installer search [--name N] [--query TEXT] [--id ID] [--registries P] [--limit N]
  library-installer uninstall NAME VERSION
  library-installer list
  remote add --name NAME --channel https --target HTTPS_ORIGIN  (browser only)
  remote add --name NAME --channel ssh|loopback|vpn ...
  remote list
  remote show [NAME]
  remote remove NAME
  remote connect NAME
  remote check NAME
  remote login NAME [--username USER] [--password-stdin]
  remote use NAME --account ACCOUNT
  remote run NAME --capsule CAPSULE_ID [--compute-node NODE]
  help

Global options:
  --root PATH   root directory (default: OPERON_ROOT or ~/.operon)
  --json        machine-readable output (never contains passwords or tokens)

Exit codes:
  0 success, 2 usage, 3 not logged in or authentication failed,
  4 target/state error, 5 remote transport or unimplemented channel
"""


def _verify_audit_sequence(entries):
    """Check that audit sequence numbers are contiguous starting at one."""
    expected = 1
    for item in entries:
        seq = item.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq != expected:
            return {"ok": False, "expected": expected, "found": seq}
        expected += 1
    return {"ok": True, "entries": len(entries)}


def _write_audit_bundle(data_root, audit_path, destination):
    """Write a small support bundle with the audit log and root metadata."""
    import zipfile

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as bundle:
        if audit_path.exists():
            bundle.write(audit_path, "audit/audit.jsonl")
        mode_path = data_root / "mode.json"
        if mode_path.exists():
            bundle.write(mode_path, "mode.json")
        root_id = data_root / "root_id"
        if root_id.exists():
            bundle.write(root_id, "root_id")
    return destination


def _serve_arguments(parser):
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--mcp-token", default=None)
    parser.add_argument("--releases", default=None)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--tls-cert", help="PEM server certificate chain; required outside loopback")
    parser.add_argument("--tls-key", help="PEM private key matching --tls-cert")
    parser.add_argument("--public-url", help="HTTPS origin for clients, e.g. https://lab.example.org:8765")


def _build_parser(stdout=None, stderr=None):
    class CommandParser(argparse.ArgumentParser):
        # Subparsers inherit this class. Route usage and parse errors to the same caller.
        def _print_message(self, message, file=None):
            if file is sys.stdout and stdout is not None:
                file = stdout
            elif file is sys.stderr and stderr is not None:
                file = stderr
            super()._print_message(message, file)

    parser = CommandParser(
        prog="python -m operon.root_cli",
        description="Operon root command line (accounts, mailbox and root state).",
        epilog=COMMAND_TREE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--root",
        metavar="PATH",
        default=None,
        help="root directory (default: OPERON_ROOT or ~/.operon)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--token", default=None, help=argparse.SUPPRESS)
    parser.add_argument(
        "--version", action="version", version="operon root " + str(__version__)
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    analysis = subparsers.add_parser("analysis", help="work with local frozen analyses")
    actions = analysis.add_subparsers(dest="analysis_command", required=True)
    for verb, fields in _ANALYSIS_ARGS.items():
        action = actions.add_parser(verb)
        for field in fields:
            if field in ("csv", "inputs", "graph"):
                source = action.add_mutually_exclusive_group(required=True)
                source.add_argument("--" + field)
                if field in ("graph", "inputs"):
                    size = "65536 bytes" if field == "graph" else "1 MiB"
                    source.add_argument(f"--{field}-stdin", action="store_true",
                                        help=f"read UTF-8 {field} JSON from stdin (up to {size} including BOM)")
                if field in ("csv", "inputs"):
                    source.add_argument("--csv-stdin", action="store_true",
                                        help="read UTF-8 CSV from stdin as the csv input (1 MiB as inputs JSON)")
            elif field == "create_only":
                action.add_argument("--create-only", action="store_true",
                                    help="reject an existing graph ID, incompatible with --base-revision")
            elif field == "format":
                action.add_argument("--format", help="use json for all named outputs in outputs.json")
            elif field == "request_id":
                action.add_argument("--request-id", required=verb == "submit",
                                    help="reuse on retry only, choose a new ID to rerun")
            else:
                required = (verb not in ("list", "discover", "assets")
                            and (verb, field) not in (("link", "capsule"), ("save", "base_revision")))
                action.add_argument("--" + field.replace("_", "-"), required=required)

    account = subparsers.add_parser("account", help="manage local accounts")
    account_sub = account.add_subparsers(dest="account_command", metavar="<action>")
    account_sub.required = True
    bootstrap = account_sub.add_parser("bootstrap", help="create the first administrator")
    bootstrap.add_argument("--user", default="admin", help="administrator name (default: admin)")
    bootstrap.add_argument(
        "--token-file",
        nargs="?",
        default=None,
        help="install token file (default: <data>/root/bootstrap-token)",
    )
    bootstrap.add_argument(
        "--recovery-file",
        default=None,
        help="file holding the initial recovery secret (default: generated)",
    )
    bootstrap_token = account_sub.add_parser(
        "bootstrap-token", help="mint the one-time install token"
    )
    bootstrap_token.add_argument(
        "--token-file",
        nargs="?",
        default=None,
        help="where to write the install token (default: <data>/root/bootstrap-token)",
    )
    recover = account_sub.add_parser(
        "recover", help="set the recovery secret or recover an account"
    )
    recover.add_argument("username")
    recover.add_argument("--set", action="store_true", help="set a new recovery secret")
    recover.add_argument("--secret-file", required=True, help="file holding the recovery secret")
    recover.add_argument(
        "--new-password-stdin",
        action="store_true",
        help="read the new password from stdin instead of prompting",
    )
    account_sub.add_parser("list", help="list accounts")
    create = account_sub.add_parser("create", help="create an account")
    create.add_argument("username")
    create.add_argument(
        "--role", choices=("admin", "agent", "user"), default="agent",
        help="agent (read-only) or admin; user is accepted as the legacy name of agent",
    )
    for name, text in (
        ("disable", "disable an account"),
        ("enable", "enable an account"),
        ("delete", "delete an account"),
        ("reset", "reset an account password"),
        ("unlock", "clear an account lockout"),
        ("grant-compute", "allow delegated computation on this root"),
        ("revoke-compute", "revoke delegated computation on this root"),
    ):
        command = account_sub.add_parser(name, help=text)
        command.add_argument("username")
    account_sub.add_parser("compute-usage", help="show current user's compute allocation and usage")
    limits = account_sub.add_parser("set-compute-limits", help="set a granted account's compute limits",
                                   allow_abbrev=False)
    limits.add_argument("username")
    for field in LIMIT_FIELDS:
        limits.add_argument("--" + field.replace("_", "-"), required=True, type=int)
    password = account_sub.add_parser("password", help="change a password")
    password.add_argument("--user", default=None, help="account (default: current session)")
    password.add_argument("--old", action="store_true", help="read the current password from stdin")
    password.add_argument("--new", action="store_true", help="read the new password from stdin")

    login = subparsers.add_parser("login", help="start a local session")
    login.add_argument("--user", required=True)
    login.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the password from stdin instead of prompting",
    )
    subparsers.add_parser("logout", help="end the local session")
    subparsers.add_parser("profile", help="show the current session")

    auth = subparsers.add_parser("auth", help="sign in and inspect the session")
    auth_sub = auth.add_subparsers(dest="auth_command", metavar="<action>")
    auth_sub.required = True
    auth_login = auth_sub.add_parser("login", help="start a local session")
    auth_login.add_argument("--user", required=True)
    auth_login.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the password from stdin instead of prompting",
    )
    auth_sub.add_parser("logout", help="end the local session")
    auth_sub.add_parser("profile", help="show the current session")

    elevated = subparsers.add_parser(
        "elevated", help="issue and revoke one-shot privileged tickets"
    )
    elevated_sub = elevated.add_subparsers(dest="elevated_command", metavar="<action>")
    elevated_sub.required = True
    elevated_issue = elevated_sub.add_parser(
        "issue", help="issue a ticket after a password step-up"
    )
    elevated_issue.add_argument(
        "--purpose", default=None, help="bind the ticket to one operation name"
    )
    elevated_issue.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the password from stdin instead of prompting",
    )
    elevated_sub.add_parser("list", help="list issued tickets")
    elevated_revoke = elevated_sub.add_parser("revoke", help="revoke a ticket")
    elevated_revoke.add_argument("ticket_id")

    mcp_token = subparsers.add_parser(
        "mcp-token", help="issue and revoke scoped MCP keys"
    )
    mcp_token_sub = mcp_token.add_subparsers(dest="mcp_token_command", metavar="<action>")
    mcp_token_sub.required = True
    mcp_issue = mcp_token_sub.add_parser("issue", help="issue a scoped MCP key")
    mcp_issue.add_argument(
        "--account",
        "--user",
        dest="account",
        required=True,
        default=None,
        help="account the key acts for",
    )
    mcp_issue.add_argument(
        "--scope",
        default="*",
        help="@results (list, read and export this account's analysis results), "
             "@analysis (also discover and run local CSV grouping), or comma-separated "
             "command patterns; default: * (all commands allowed by the role)",
    )
    mcp_issue.add_argument(
        "--expires", default="7d", help="key lifetime: 7d, 12h, 30m, 3600, or never"
    )
    mcp_issue.add_argument(
        "--days", type=float, default=None, help="key lifetime in days (legacy alias)"
    )
    mcp_list = mcp_token_sub.add_parser("list", help="list scoped MCP keys")
    mcp_list.add_argument("--user", default=None)
    mcp_list.add_argument("--all", action="store_true", dest="include_revoked")
    mcp_revoke = mcp_token_sub.add_parser("revoke", help="revoke a scoped MCP key")
    mcp_revoke.add_argument("key_id")

    module = subparsers.add_parser("module", help="inspect the module catalog")
    module_sub = module.add_subparsers(dest="module_command", metavar="<action>")
    module_sub.required = True
    module_sub.add_parser("list", help="list modules")
    module_sub.add_parser("pages", help="list declarative module pages")
    module_help = module_sub.add_parser("help", help="show module help")
    module_help.add_argument("module", nargs="?", default=None)
    module_help.add_argument("--version", default=None)
    module_describe = module_sub.add_parser("describe", help="describe a module")
    module_describe.add_argument("module")

    mailbox = subparsers.add_parser("mailbox", help="submit and inspect plans")
    mailbox_sub = mailbox.add_subparsers(dest="mailbox_command", metavar="<action>")
    mailbox_sub.required = True
    mailbox_put = mailbox_sub.add_parser("put", help="submit a plan object")
    mailbox_put.add_argument(
        "--module",
        default=None,
        help="module that owns the command; derived from plan_type when omitted",
    )
    mailbox_put.add_argument("--version", default=None, help="module version")
    mailbox_put.add_argument("--file", required=True)
    mailbox_put.add_argument("--kind", default=None, help="plan kind; inferred from the payload when omitted")
    mailbox_put.add_argument(
        "--remote",
        default=None,
        help="submit through a remote profile instead of this mailbox",
    )
    mailbox_ls = mailbox_sub.add_parser("ls", help="list plans in a mailbox state")
    mailbox_ls.add_argument("--module", default=None)
    mailbox_ls.add_argument("--version", default=None)
    mailbox_ls.add_argument("--state", choices=("inbox", "running", "done"), default="inbox")

    receipt = subparsers.add_parser("receipt", help="inspect receipts")
    receipt_sub = receipt.add_subparsers(dest="receipt_command", metavar="<action>")
    receipt_sub.required = True
    receipt_ls = receipt_sub.add_parser("ls", help="list receipts")
    receipt_ls.add_argument("--plan-id", dest="plan_id", default=None)
    receipt_show = receipt_sub.add_parser("show", help="show one receipt")
    receipt_show.add_argument("plan_id")
    receipt_wait = receipt_sub.add_parser("wait", help="wait for a receipt")
    receipt_wait.add_argument("plan_id")
    receipt_wait.add_argument("--timeout", type=float, default=60.0)

    root = subparsers.add_parser("root", help="root status, mode and audit")
    root_sub = root.add_subparsers(dest="root_command", metavar="<action>")
    root_sub.required = True
    root_sub.add_parser("status", help="show root status")
    root_sub.add_parser("targets", help="list this workspace, HTTPS links and compute targets without connecting")
    mode = root_sub.add_parser("mode", help="show or set the exposure mode")
    mode.add_argument("target", nargs="?", choices=("loopback", "public"), default=None)
    mode.add_argument(
        "--confirm-external",
        action="store_true",
        help="required to switch to public mode",
    )
    audit = root_sub.add_parser("audit", help="show recent audit entries")
    audit.add_argument("--limit", type=int, default=AUDIT_LIMIT, help="entries to show (default %d)" % AUDIT_LIMIT)
    audit.add_argument("--verify", action="store_true", help="verify the audit sequence numbers")
    audit.add_argument("--bundle", default=None, help="write a support bundle zip to this path")
    update = root_sub.add_parser("update", help="check for or apply a root upgrade")
    update.add_argument("--check", action="store_true", help="only check for an update (default)")
    update.add_argument("--apply", action="store_true", help="install the verified setup package")
    update.add_argument("--installer", default=None, help="absolute path to a setup package")
    update.add_argument("--file", dest="release_file", default=None,
                        help="release archive to check or apply (alias of --installer)")
    update.add_argument("--ticket", default=None,
                        help="one-shot ticket for root update (or OPERON_TICKET)")
    update.add_argument("--version", default=None, help="version declared by the installer")
    update.add_argument("--channel", default="stable", choices=("stable", "beta"))
    update.add_argument("--refresh", action="store_true", help="ignore the cached release index")
    update.add_argument("--offline", action="store_true", help="use the cached release index only")
    update.add_argument("--close-jobs", action="store_true", help="stop running jobs before applying")
    update.add_argument("--status", action="store_true", help="show the remembered update state")
    update.add_argument("--rollback", action="store_true", help="roll back an interrupted update")

    gc = root_sub.add_parser("gc", help="delete expired local files")
    gc.add_argument("--retention", type=int, default=None, help="retention in days")

    backup = root_sub.add_parser("backup", help="back up the local data directory")
    backup.add_argument("--out", dest="backup_out", required=True,
                        help="empty destination directory")
    backup.add_argument("--verify", action="store_true", help="re-read and verify the backup")
    backup.add_argument("--allow-running", action="store_true",
                        help="back up while plans are running (inconsistent)")

    restore = root_sub.add_parser("restore", help="restore data from a backup directory")
    restore.add_argument("--from", dest="source_directory", required=True,
                         help="backup directory")
    restore.add_argument("--adopt-identity", action="store_true",
                         help="replace this root's identity with the backup identity")

    uninstall = root_sub.add_parser("uninstall", help="remove this installation")
    uninstall.add_argument("--purge-data", action="store_true",
                           help="also delete data and secrets")
    uninstall.add_argument("--keep-data", action="store_true", help="keep data and secrets")
    uninstall.add_argument("--yes", action="store_true", help="confirm; required")

    shared = root_sub.add_parser("shared-mount", help="map one shared directory")
    shared.add_argument("action", choices=("add", "list", "remove"), help="operation")
    shared.add_argument("path", nargs="?", help="existing shared directory")
    shared.add_argument("--name", dest="mount_name", help="stable name for the mapping")

    tls = root_sub.add_parser("tls", help="inspect or rotate the local TLS material")
    tls.add_argument("action", choices=("status", "rotate"), help="operation")

    operator = subparsers.add_parser("operator", help="list or show installed operators")
    operator_sub = operator.add_subparsers(dest="operator_command", metavar="<action>")
    operator_sub.required = True
    operator_list = operator_sub.add_parser(
        "list", help="list installed operators, optionally for one library"
    )
    operator_list.add_argument("--library", default=None)
    operator_show = operator_sub.add_parser("show", help="show one installed operator")
    operator_show.add_argument("identifier", nargs="?")
    operator_show.add_argument("--library", default=None)
    operator_show.add_argument("--operator", default=None)

    operator_readers = operator_sub.add_parser(
        "readers", help="list installed readers, optionally for one library"
    )
    operator_readers.add_argument("--library", default=None)

    host = subparsers.add_parser("host", help="run or inspect the local host")
    host_sub = host.add_subparsers(dest="host_command", metavar="<action>")
    host_sub.required = True
    host_status = host_sub.add_parser("status", help="show the local host state")
    host_status.add_argument("--json", action="store_true", dest="host_json")
    host_run = host_sub.add_parser("run", help="run the foreground executor")
    host_run.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL,
        help="idle poll interval in seconds (default: %(default)s)",
    )
    host_run.add_argument(
        "--once", action="store_true", help="process one round and exit"
    )
    host_serve = host_sub.add_parser(
        "serve", help="serve Studio, the HTTP API and MCP from one process"
    )
    _serve_arguments(host_serve)
    host_service = host_sub.add_parser(
        "service", help="install, start or stop the OS service"
    )
    host_service.add_argument("action", choices=("install", "uninstall", "start", "stop"))

    slot_build = subparsers.add_parser("slot-build", help="build a slot package")
    slot_build_sub = slot_build.add_subparsers(
        dest="slot_build_command", metavar="<action>"
    )
    slot_build_sub.required = True
    slot_build_build = slot_build_sub.add_parser(
        "build", help="build a deterministic .opslot package"
    )
    slot_build_build.add_argument("--source", required=True)
    slot_build_build.add_argument("--out")

    slot_installer = subparsers.add_parser(
        "slot-installer", help="install and inspect slot packages"
    )
    slot_installer_sub = slot_installer.add_subparsers(
        dest="slot_installer_command", metavar="<action>"
    )
    slot_installer_sub.required = True
    slot_installer_install = slot_installer_sub.add_parser(
        "install", help="install a slot package (admin ticket)"
    )
    slot_installer_install.add_argument("--file", required=True)
    slot_installer_install.add_argument("--replace", action="store_true")
    slot_installer_uninstall = slot_installer_sub.add_parser(
        "uninstall", help="remove one installed slot version (admin ticket)"
    )
    slot_installer_uninstall.add_argument("name")
    slot_installer_uninstall.add_argument("version")
    slot_installer_sub.add_parser("list", help="list installed slots")

    library_build = subparsers.add_parser(
        "library-build", help="build a deterministic library wheel"
    )
    library_build_sub = library_build.add_subparsers(
        dest="library_build_command", metavar="<action>"
    )
    library_build_sub.required = True
    library_build_build = library_build_sub.add_parser(
        "build", help="build a deterministic library wheel"
    )
    library_build_build.add_argument("--source", required=True)
    library_build_build.add_argument("--out")

    library_installer = subparsers.add_parser(
        "library-installer", help="install and inspect library wheels"
    )
    library_installer_sub = library_installer.add_subparsers(
        dest="library_installer_command", metavar="<action>"
    )
    library_installer_sub.required = True
    library_installer_install = library_installer_sub.add_parser(
        "install", help="install a library wheel (admin ticket)"
    )
    library_installer_install.add_argument("--file", required=True)
    library_installer_install.add_argument("--replace", action="store_true")
    library_installer_deploy = library_installer_sub.add_parser(
        "deploy-assets", help="materialise one library's asset plan (admin ticket)"
    )
    library_installer_deploy.add_argument("--library", default=None)
    library_installer_deploy.add_argument("--version", default=None)
    library_installer_deploy.add_argument("--plan", default=None)
    library_installer_deploy.add_argument("--store", default=None)
    library_installer_deploy.add_argument(
        "--mode", choices=("auto", "link", "copy"), default="auto"
    )
    library_installer_deploy.add_argument("--max-bytes", dest="max_bytes", type=int, default=None)
    library_installer_deploy.add_argument("--budget-bytes", dest="budget_bytes", type=int, default=None)
    library_installer_deploy.add_argument("--fetched-dir", dest="fetched_dir", default=None)
    library_installer_deploy.add_argument("--force", action="store_true")
    library_installer_deploy.add_argument("--dry-run", dest="dry_run", action="store_true")
    library_installer_deploy.add_argument(
        "--allow-unverified", dest="allow_unverified", action="store_true"
    )
    library_installer_fetch = library_installer_sub.add_parser(
        "fetch-assets", help="download every file a library's asset plan declares"
    )
    library_installer_fetch.add_argument("--library", default=None)
    library_installer_fetch.add_argument("--version", default=None)
    library_installer_fetch.add_argument("--plan", default=None)
    library_installer_fetch.add_argument("--dest", default=None)
    library_installer_fetch.add_argument("--concurrency", type=int, default=8)
    library_installer_fetch.add_argument("--no-resume", dest="resume", action="store_false")
    library_installer_fetch.set_defaults(resume=True)
    library_installer_fetch.add_argument("--dry-run", dest="dry_run", action="store_true")
    library_installer_fetch.add_argument("--only", action="append", default=None)
    library_installer_fetch.add_argument("--max-entries", dest="max_entries", type=int, default=None)
    library_installer_verify = library_installer_sub.add_parser(
        "verify-assets", help="check fetched plan files without the network"
    )
    library_installer_verify.add_argument("--library", default=None)
    library_installer_verify.add_argument("--version", default=None)
    library_installer_verify.add_argument("--plan", default=None)
    library_installer_verify.add_argument("--dest", default=None)
    library_installer_verify.add_argument("--digest-limit", dest="digest_limit", type=int, default=None)
    library_installer_status = library_installer_sub.add_parser(
        "fetch-status", help="summarise a fetch loop state file (no network)"
    )
    library_installer_status.add_argument("--library", default=None)
    library_installer_status.add_argument("--version", default=None)
    library_installer_status.add_argument("--plan", default=None)
    library_installer_status.add_argument("--dest", default=None)
    library_installer_uninstall = library_installer_sub.add_parser(
        "uninstall", help="remove one installed library version (admin ticket)"
    )
    library_installer_uninstall.add_argument("name")
    library_installer_uninstall.add_argument("version")
    library_installer_sub.add_parser("list", help="list installed libraries")
    library_installer_search = library_installer_sub.add_parser(
        "search", help="search configured asset registries"
    )
    library_installer_search.add_argument("--name", default=None)
    library_installer_search.add_argument("--query", default=None)
    library_installer_search.add_argument("--id", default=None)
    library_installer_search.add_argument("--version", default=None)
    library_installer_search.add_argument("--platform", default="any")
    library_installer_search.add_argument("--registries", default=None)
    library_installer_search.add_argument("--limit", type=int, default=20)


    remote = subparsers.add_parser("remote", help="manage remote root profiles")
    remote_sub = remote.add_subparsers(dest="remote_command", metavar="<action>")
    remote_sub.required = True
    remote_add = remote_sub.add_parser("add", help="add a remote profile")
    remote_add.add_argument("--name", required=True)
    remote_add.add_argument(
        "--channel", required=True, choices=("ssh", "loopback", "https", "vpn")
    )
    remote_add.add_argument("--ssh-host", dest="ssh_host", default=None)
    remote_add.add_argument("--ssh-user", dest="ssh_user", default=None)
    remote_add.add_argument("--identity", default=None)
    remote_add.add_argument("--target", help="HTTPS workspace origin, e.g. https://lab.example:8443 (browser only)")
    remote_add.add_argument("--account", default=None)
    remote_add.add_argument(
        "--remote-root",
        dest="remote_root",
        default=None,
        help="root directory on the remote host (default: the remote ~/.operon)",
    )
    remote_add.add_argument(
        "--exec",
        dest="exec_command",
        default=None,
        help="test-only local command that runs 'operon __remote-exec' "
        "(loopback channel)",
    )
    remote_login = remote_sub.add_parser("login", help="sign in to an RPC peer. Open HTTPS workspaces in a browser")
    remote_login.add_argument("name")
    remote_login.add_argument("--username", default=None, help="peer account to sign in")
    remote_login.add_argument(
        "--password-stdin", action="store_true", help="read the password from stdin"
    )
    remote_use = remote_sub.add_parser("use", help="switch the active signed-in account")
    remote_use.add_argument("name")
    remote_use.add_argument("--account", required=True)
    remote_sub.add_parser("list", help="list remote profiles")
    remote_show = remote_sub.add_parser("show", help="show a remote profile")
    remote_show.add_argument("name", nargs="?", default=None)
    remote_show.add_argument("--name", dest="name_option", default=None)
    remote_remove = remote_sub.add_parser("remove", help="remove a remote profile")
    remote_remove.add_argument("name", nargs="?", default=None)
    remote_remove.add_argument("--name", dest="name_option", default=None)
    remote_connect = remote_sub.add_parser("connect", help="probe a remote root")
    remote_connect.add_argument("name", nargs="?", default=None)
    remote_connect.add_argument("--name", dest="name_option", default=None)
    remote_check = remote_sub.add_parser("check", help="check sign-in and compute access without sending a plan")
    remote_check.add_argument("name")
    remote_run = remote_sub.add_parser(
        "run", help="delegate a local capsule to a compute target"
    )
    remote_run.add_argument("name")
    remote_run.add_argument("--capsule", required=True)
    remote_run.add_argument("--expected-root-id", help="require the reviewed target identity")
    remote_run.add_argument("--expected-account", help="require the reviewed execution account")
    remote_run.add_argument("--compute-node", dest="compute_node", default=None)

    subparsers.add_parser(
        "__remote-exec", help=argparse.SUPPRESS
    )

    subparsers.add_parser("version", help="print product version, build and protocols")
    subparsers.add_parser("help", help="show the command tree")
    return parser


_ANALYSIS_ARGS = {
    "discover": ("query", "name", "version"),
    "assets": ("capsule",),
    "link": ("sources", "capsule"),
    "group": ("csv", "group", "value", "request_id"),
    "save": ("graph", "base_revision", "create_only"),
    "show": ("revision",),
    "build": ("revision", "inputs"),
    "preview": ("capsule",),
    "review": ("capsule", "target", "expected_root_id", "expected_account"),
    "run": ("capsule", "request_id"),
    "submit": ("capsule", "request_id"),
    "jobs": (),
    "status": ("run",),
    "cancel": ("run",),
    "result": ("capsule", "run"),
    "export": ("capsule", "run", "format"),
    "list": ("group", "value"),
}

_HANDLERS = {
    **{("analysis", verb): "cmd_analysis" for verb in _ANALYSIS_ARGS},
    ("account", "bootstrap"): "cmd_account_bootstrap",
    ("account", "bootstrap-token"): "cmd_account_bootstrap_token",
    ("account", "recover"): "cmd_account_recover",
    ("account", "list"): "cmd_account_list",
    ("account", "create"): "cmd_account_create",
    ("account", "disable"): "cmd_account_disable",
    ("account", "enable"): "cmd_account_enable",
    ("account", "delete"): "cmd_account_delete",
    ("account", "reset"): "cmd_account_reset",
    ("account", "unlock"): "cmd_account_unlock",
    ("account", "grant-compute"): "cmd_account_compute",
    ("account", "revoke-compute"): "cmd_account_compute",
    ("account", "compute-usage"): "cmd_compute_usage",
    ("account", "set-compute-limits"): "cmd_set_compute_limits",
    ("account", "password"): "cmd_account_password",
    ("auth", "login"): "cmd_login",
    ("auth", "logout"): "cmd_logout",
    ("auth", "profile"): "cmd_profile",
    ("elevated", "issue"): "cmd_elevated_issue",
    ("elevated", "list"): "cmd_elevated_list",
    ("elevated", "revoke"): "cmd_elevated_revoke",
    ("mcp-token", "issue"): "cmd_mcp_token_issue",
    ("mcp-token", "list"): "cmd_mcp_token_list",
    ("mcp-token", "revoke"): "cmd_mcp_token_revoke",
    ("login", None): "cmd_login",
    ("logout", None): "cmd_logout",
    ("profile", None): "cmd_profile",
    ("module", "list"): "cmd_module_list",
    ("module", "pages"): "cmd_module_pages",
    ("version", None): "cmd_version",
    ("module", "help"): "cmd_module_help",
    ("module", "describe"): "cmd_module_describe",
    ("mailbox", "put"): "cmd_mailbox_put",
    ("mailbox", "ls"): "cmd_mailbox_ls",
    ("receipt", "ls"): "cmd_receipt_ls",
    ("receipt", "show"): "cmd_receipt_show",
    ("receipt", "wait"): "cmd_receipt_wait",
    ("root", "status"): "cmd_root_status",
    ("root", "targets"): "cmd_root_targets",
    ("root", "update"): "cmd_root_update",
    ("root", "mode"): "cmd_root_mode",
    ("root", "audit"): "cmd_root_audit",
    ("root", "gc"): "cmd_root_gc",
    ("root", "backup"): "cmd_root_backup",
    ("root", "restore"): "cmd_root_restore",
    ("root", "uninstall"): "cmd_root_uninstall",
    ("root", "shared-mount"): "cmd_root_shared_mount",
    ("root", "tls"): "cmd_root_tls",
    ("operator", "list"): "cmd_operator_list",
    ("operator", "show"): "cmd_operator_show",
    ("operator", "readers"): "cmd_operator_readers",
    ("host", "status"): "cmd_host_status",
    ("host", "run"): "cmd_host_run",
    ("host", "service"): "cmd_host_service",
    ("slot-build", "build"): "cmd_slot_build_build",
    ("slot-installer", "install"): "cmd_slot_installer_install",
    ("slot-installer", "uninstall"): "cmd_slot_installer_uninstall",
    ("slot-installer", "list"): "cmd_slot_installer_list",
    ("library-build", "build"): "cmd_library_build_build",
    ("library-installer", "install"): "cmd_library_installer_install",
    ("library-installer", "deploy-assets"): "cmd_library_installer_deploy_assets",
    ("library-installer", "fetch-assets"): "cmd_library_installer_fetch_assets",
    ("library-installer", "verify-assets"): "cmd_library_installer_verify_assets",
    ("library-installer", "fetch-status"): "cmd_library_installer_fetch_status",
    ("library-installer", "search"): "cmd_library_installer_search",
    ("library-installer", "uninstall"): "cmd_library_installer_uninstall",
    ("library-installer", "list"): "cmd_library_installer_list",
    ("remote", "add"): "cmd_remote_add",
    ("remote", "login"): "cmd_remote_login",
    ("remote", "use"): "cmd_remote_use",
    ("remote", "list"): "cmd_remote_list",
    ("remote", "show"): "cmd_remote_show",
    ("remote", "remove"): "cmd_remote_remove",
    ("remote", "connect"): "cmd_remote_connect",
    ("remote", "check"): "cmd_remote_check",
    ("remote", "run"): "cmd_remote_run",
    ("__remote-exec", None): "cmd_remote_exec",
    ("help", None): "cmd_help",
}


def _asset_plan_visible_to(document, username, role, root_id=None):
    """Whether this root identity may see, use, edit or delete a saved plan.

    Asset plans are account-scoped: ordinary accounts are limited to their own
    plans, while any active root owner/admin may inspect and edit every plan.
    This is also the management predicate (visibility == editability).  When
    a recorded root id is present, it must match the current root as well;
    legacy plans that only recorded a username remain readable at that root.
    """

    if str(role or "") in ("owner", "admin"):
        return True
    if not isinstance(document, dict):
        return False
    created_by = document.get("created_by")
    owner_root = None
    if isinstance(created_by, dict):
        owner = created_by.get("username") or created_by.get("account")
        owner_root = created_by.get("root_id")
    else:
        owner = created_by
    if not (isinstance(owner, str) and owner and owner == str(username or "")):
        return False
    if root_id is not None and owner_root not in (None, ""):
        return str(owner_root) == str(root_id)
    return True


class RootApp:
    """One invocation bound to one root directory."""

    def __init__(
        self,
        root,
        json_output=False,
        stdin=None,
        stdout=None,
        stderr=None,
        token=None,
        ticket=None,
    ):
        self.root = Path(root).expanduser()
        self.data = paths.data_dir(self.root)
        self.secrets = paths.secrets_dir(self.root)
        self.json_output = bool(json_output)
        self.stdin = stdin if stdin is not None else sys.stdin
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self.accounts = Accounts(self.data, self.secrets)
        self.mailbox = Mailbox(self.data)
        self.receipts_store = ReceiptStore(self.data)
        self.session_path = self.data / "root" / "session.json"
        self.mode_path = self.data / "root" / "mode.json"
        try:
            ensure_data_schema(self.data)
        except DataSchemaError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        self.remote_adapter = RemoteAdapter(self.root, self.data)
        self.explicit_token = token
        self.ticket = ticket
        self._sync_remote_actor()

    # -- output -------------------------------------------------------
    def _print(self, text=""):
        _write_stream(self.stdout, text)

    def _error(self, text):
        _write_stream(self.stderr, text)

    def emit(self, payload, text=None, error=False):
        if self.json_output:
            self._print(_json_text(payload))
        elif text is not None:
            self._print(text)

    def report_error(self, error):
        if self.json_output:
            body = {"code": error.code, "message": str(error)}
            if error.details is not None:
                body["details"] = error.details
            self._error(_json_text({"error": body}))
        else:
            line = "error: %s" % error.code
            if str(error):
                line += ": " + str(error)
            self._error(line)

    # -- session ------------------------------------------------------
    def _stdin_is_tty(self):
        try:
            return bool(self.stdin.isatty())
        except Exception:
            return False

    def _read_password_line(self, prompt, explicit_stdin=False):
        if explicit_stdin:
            line = self.stdin.readline()
            if not line:
                raise CLIError("password_required", "no password on stdin", EXIT_USAGE)
            return line.rstrip("\r\n")
        if self._stdin_is_tty():
            try:
                return getpass.getpass(prompt)
            except (EOFError, KeyboardInterrupt):
                raise CLIError("password_required", "password input was aborted", EXIT_USAGE)
        line = self.stdin.readline()
        if not line:
            raise CLIError("password_required", "no password on stdin", EXIT_USAGE)
        return line.rstrip("\r\n")

    def load_session(self):
        if self.explicit_token:
            account = self.accounts.verify(self.explicit_token)
            return {
                "username": account["username"],
                "role": account["role"],
                "token": self.explicit_token,
                "expires_at": None,
                "os_user": _os_user(),
            }
        try:
            document = _read_json_document(self.session_path)
        except FileNotFoundError:
            return None
        if not isinstance(document, dict):
            raise CLIError("state_corrupt", "session.json is not a JSON object", EXIT_TARGET)
        if document.get("os_user") != _os_user():
            return None
        if not document.get("token") or not document.get("username"):
            return None
        try:
            account = self.accounts.verify(document["token"])
        except AccountsError:
            # The key that signed this session is gone (for example after a
            # backup/restore); drop the stale record and act as signed out.
            self.clear_session()
            return None
        document["username"] = account.get("username", document["username"])
        document["role"] = account.get("role", document.get("role"))
        document["expires_at"] = None
        return document

    def save_session(self, username, role, token, expires_at):
        document = {
            "schema": SESSION_SCHEMA,
            "username": username,
            "role": role,
            "token": token,
            "expires_at": expires_at,
            "os_user": _os_user(),
            "created_at": _now_iso(),
        }
        _write_private_json(self.session_path, document)
        self.remote_adapter.actor = username or ""

    def _sync_remote_actor(self):
        """Bind remote credentials to the signed-in local account."""
        try:
            username = self.session_username()
        except AccountsError:
            username = None
        self.remote_adapter.actor = username or ""
        return self.remote_adapter.actor

    def clear_session(self):
        try:
            self.session_path.unlink()
        except FileNotFoundError:
            pass
        self.remote_adapter.actor = ""

    def session_username(self):
        try:
            record = self.load_session()
        except CLIError:
            return None
        return record.get("username") if record else None

    def require_session(self):
        record = self.load_session()
        if record is None:
            raise CLIError(
                "not_logged_in",
                "not logged in; run 'login --user USER' first",
                EXIT_AUTH,
            )
        try:
            account = self.accounts.verify(record["token"])
        except AccountsError as error:
            if getattr(error, "code", "") in ("invalid_token", "account_unknown"):
                self.clear_session()
            raise _map_accounts_error(error)
        return record, account

    def _command_ticket(self):
        """Return the one-shot ticket for this invocation, if any."""
        if self.ticket:
            return self.ticket
        return os.environ.get("OPERON_TICKET") or None

    def _command_ticket_spec(self, command_id):
        """Return the catalog ticket kind for one command (none/command/plan)."""

        command = _catalog_command(command_id)
        if command is None:
            return "none"
        return str(getattr(command, "ticket", "none") or "none")

    def _consume_command_ticket(self, ticket, command_id, *, actor=None, target=None):
        """Consume the one-shot ticket the catalog requires for this command."""

        spec = self._command_ticket_spec(command_id)
        if command_id in COMPUTE_COMMANDS:
            if not actor or not target or spec != "command":
                raise CLIError("ticket_binding_mismatch", "compute approval required", EXIT_AUTH)
            if not ticket:
                raise CLIError("ticket_required", "owner ticket required: --purpose %s:%s" %
                               (command_id, target), EXIT_AUTH)
        if spec == "plan":
            # Plan-scoped tickets are consumed by the command that materialises
            # the plan (mailbox.put), not by this generic gate.
            return
        if spec != "command":
            # Commands that need no ticket ignore a supplied one so older
            # clients that still send a ticket keep working.
            return
        if not ticket:
            raise CLIError(
                "ticket_required",
                "%s requires a one-shot ticket: --ticket TOKEN" % command_id,
                EXIT_AUTH,
            )
        try:
            if command_id in COMPUTE_COMMANDS:
                return self.accounts.consume_elevated(ticket, command_id + ":" + target, compute_owner=actor)
            self.accounts.consume_elevated(ticket, command_id)
        except AccountsError as error:
            raise CLIError(
                _TICKET_ERROR_CODES.get(error.code, error.code), str(error), EXIT_AUTH
            ) from None

    def _authorize_command(self, args, subcommand, ticket=None):
        """Enforce the catalog's role list and capability for one command.

        A root with no accounts is not yet claimed: the local operator acts as
        the future owner, which is what lets first-run ``account bootstrap``
        work.  Once an account exists, the session account decides; catalog
        entries that list ``anonymous`` remain reachable without a session.
        """

        command_id = _command_identifier(getattr(args, "command", None), subcommand)
        capability = cli_capability(getattr(args, "command", None), subcommand)
        roles = _command_roles(command_id)
        if capability is None and roles is None:
            return
        if capability == "service.port-change" and getattr(args, "target", None) is None:
            # A bare "root mode" only reports the current mode.
            return
        claimed = (self.data / "accounts" / "accounts.json").exists()
        if self.load_session() is None:
            if not claimed:
                return
            if "anonymous" in (roles or ()):
                return
            raise CLIError(
                "not_logged_in",
                "sign in before running %s" % (command_id or "this command"),
                EXIT_AUTH,
            )
        _, account = self.require_session()
        if roles is not None and "anonymous" not in roles and not role_allows(account, roles):
            record_denial(
                self.accounts,
                account,
                command_id or "unknown",
                surface="cli",
                detail={
                    "required_roles": list(roles),
                    "role": str(account.get("role") or ""),
                },
            )
            raise CLIError(
                "forbidden",
                "%s requires one of: %s" % (command_id, ", ".join(roles)),
                EXIT_AUTH,
            )
        if capability is not None and not is_admin(account):
            record_denial(
                self.accounts,
                account,
                capability,
                surface="cli",
                detail={
                    "command": str(getattr(args, "command", "") or ""),
                    "subcommand": str(subcommand or ""),
                },
            )
            raise CLIError(
                "forbidden",
                "account is not allowed to change the installation",
                EXIT_AUTH,
            )
        if command_id == "root.update" and not (
            getattr(args, "apply", False) or getattr(args, "rollback", False)
        ):
            # root update --status/--check are read-only: only an applying
            # update consumes the one-shot ticket.
            if ticket:
                raise CLIError(
                    "ticket_not_required",
                    "%s does not accept a ticket" % command_id,
                    EXIT_USAGE,
                )
            return
        if command_id == SET_COMPUTE_LIMITS:
            args.limits = {field: getattr(args, field) for field in LIMIT_FIELDS}
            target = compute_limit_target(args.username, args.limits)
            args.approved_grant = self._consume_command_ticket(
                ticket, command_id, actor=account["username"], target=target
            )
        elif command_id in COMPUTE_COMMANDS:
            args.approved_generation = self._consume_command_ticket(
                ticket, command_id, actor=account["username"], target=args.username
            )
        else:
            self._consume_command_ticket(ticket, command_id)

    # -- maintenance --------------------------------------------------

    def _maintenance(self, method, action, text, **kwargs):
        """Run one maintenance operation and print its outcome."""

        try:
            result = method(**kwargs)
        except maintenance.MaintenanceError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from None
        payload = {"action": action}
        if isinstance(result, dict):
            payload.update(result)
        self.emit(payload, text(result) if callable(text) else text)
        return EXIT_OK










    # -- host ---------------------------------------------------------




    # -- help ---------------------------------------------------------

    # -- accounts -----------------------------------------------------













    # -- privileged tickets and MCP keys -----------------------------







    # -- session commands --------------------------------------------



    # -- modules ------------------------------------------------------




    # -- mailbox ------------------------------------------------------


    # -- receipts -----------------------------------------------------





    # -- root ---------------------------------------------------------


    def cmd_root_gc(self, args):
        return self._maintenance(
            maintenance.gc,
            "root_gc",
            lambda result: "Removed %s file(s), %s byte(s); retention %s day(s)."
            % (
                result.get("removed_files", 0),
                result.get("removed_bytes", 0),
                result.get("retention_days", ""),
            ),
            data=self.data,
            retention_days=args.retention,
        )

    def _require_ticket(self, command_id):
        """Ticket admission lives in the catalog gate; this is a no-op."""
        return None

    def _actor_name(self):
        return self.session_username() or _os_user()

    def cmd_root_backup(self, args):
        self._require_ticket("root.backup")
        return self._maintenance(
            maintenance.backup,
            "root_backup",
            lambda result: "Backed up %s file(s) to %s."
            % (result.get("files", 0), result.get("out", "")),
            data=self.data,
            out=args.backup_out,
            verify=args.verify,
            allow_running=args.allow_running,
            actor=self._actor_name(),
        )

    def cmd_root_restore(self, args):
        # A fresh installation can restore before any account exists; only an
        # initialised root asks a human for a one-shot ticket.
        if (self.data / "accounts" / "accounts.json").is_file():
            self._require_ticket("root.restore")
        return self._maintenance(
            maintenance.restore,
            "root_restore",
            lambda result: "Restored %s file(s) from %s."
            % (result.get("files", 0), result.get("source", "")),
            root=self.root,
            data=self.data,
            from_dir=args.source_directory,
            adopt_identity=args.adopt_identity,
            actor=self._actor_name(),
        )

    def cmd_root_uninstall(self, args):
        self._require_ticket("root.uninstall")
        return self._maintenance(
            maintenance.uninstall,
            "root_uninstall",
            lambda result: "Uninstalled %s (data removed: %s)."
            % (result.get("root", self.root), result.get("data_removed", False)),
            root=self.root,
            data=self.data,
            secrets=self.secrets,
            purge_data=args.purge_data,
            keep_data=args.keep_data,
            yes=args.yes,
            actor=self._actor_name(),
        )

    def cmd_root_shared_mount(self, args):
        if args.action == "list":
            try:
                rows = maintenance.shared_mount_list(self.data)
            except maintenance.MaintenanceError as error:
                raise CLIError(error.code, str(error), EXIT_TARGET) from None
            payload = {"action": "root_shared_mount", "mounts": rows}
            text = "\n".join(
                "%s -> %s" % (row.get("name", ""), row.get("path", "")) for row in rows
            ) or "No shared mounts."
            self.emit(payload, text)
            return EXIT_OK
        if args.action == "add":
            self._require_ticket("root.shared-mount")
            if not args.path or not args.mount_name:
                raise CLIError(
                    "usage_error", "shared-mount add needs PATH and --name", EXIT_USAGE
                )
            return self._maintenance(
                maintenance.shared_mount_add,
                "root_shared_mount",
                lambda result: "Mounted '%s' at %s."
                % (result.get("name", ""), result.get("path", "")),
                data=self.data,
                name=args.mount_name,
                path=args.path,
                actor=self._actor_name(),
            )
        self._require_ticket("root.shared-mount")
        if not args.mount_name:
            raise CLIError(
                "usage_error", "shared-mount remove needs --name", EXIT_USAGE
            )
        return self._maintenance(
            maintenance.shared_mount_remove,
            "root_shared_mount",
            lambda result: "Removed '%s'." % result.get("name", args.mount_name),
            data=self.data,
            name=args.mount_name,
        )

    def cmd_root_tls(self, args):
        if args.action == "status":
            try:
                result = maintenance.tls_status(self.data)
            except maintenance.MaintenanceError as error:
                raise CLIError(error.code, str(error), EXIT_TARGET) from None
            self.emit(
                dict(action="root_tls", **result),
                "TLS material: %s%s"
                % (
                    result.get("status"),
                    " (CA sha256 %s)" % str(result.get("ca_sha256"))[:16]
                    if result.get("ca_sha256")
                    else "",
                ),
            )
            return EXIT_OK
        self._require_ticket("tls.rotate")
        return self._maintenance(
            maintenance.tls_rotate,
            "root_tls",
            lambda result: "TLS material rotated; CA sha256 %s."
            % str(result.get("ca_sha256", ""))[:16],
            data=self.data,
        )

    def cmd_operator_list(self, args):
        try:
            rows = maintenance.operator_list(self.data, library=getattr(args, "library", None))
        except maintenance.MaintenanceError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from None
        payload = {"action": "operator_list", "operators": rows}
        text = _table(
            ["OPERATOR", "LIBRARY", "VERSION", "ENTRY"],
            [
                [
                    row.get("id", ""),
                    row.get("library", ""),
                    row.get("library_version", ""),
                    row.get("entry_point", ""),
                ]
                for row in rows
            ],
        )
        self.emit(payload, text)
        return EXIT_OK

    def cmd_operator_readers(self, args):
        try:
            rows = maintenance.list_readers(self.data, library=getattr(args, "library", None))
        except maintenance.MaintenanceError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from None
        payload = {"action": "reader_list", "readers": rows}
        self.emit(payload, _json_text(payload))
        return EXIT_OK

    def cmd_operator_show(self, args):
        identifier = args.identifier
        if not identifier and getattr(args, "library", None) and getattr(
            args, "operator", None
        ):
            identifier = "%s.%s" % (args.library, args.operator)
        if not identifier:
            raise CLIError(
                "usage_error",
                "operator show needs an id: `operator show <library>.<operator>` "
                "or `operator show --library NAME --operator NAME`",
                EXIT_USAGE,
            )
        try:
            row = maintenance.operator_show(self.data, identifier)
        except maintenance.MaintenanceError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from None
        self.emit(row, _json_text(row))
        return EXIT_OK
    # -- host ---------------------------------------------------------

    def cmd_host_status(self, args):
        from .root_loop import HOST_SCHEMA

        state_path = self.data / "root" / "host.json"
        document = None
        try:
            raw = _read_json_document(state_path)
        except FileNotFoundError:
            raw = None
        if isinstance(raw, dict) and raw.get("schema") == HOST_SCHEMA:
            document = raw
        # A closed record keeps its pid for history; a pid can be reused, so
        # the recorded state wins over liveness.
        running = (
            bool(document)
            and document.get("state") != "stopped"
            and _pid_alive(document.get("pid"))
        )
        pending = []
        for module, version in self.mailbox.pending_modules():
            inbox = self.data / "mailbox" / module / version / "inbox"
            pending.append(
                {
                    "module": module,
                    "version": version,
                    "count": len(list(inbox.glob("*"))) if inbox.is_dir() else 0,
                }
            )
        state = document.get("state") if isinstance(document, dict) else None
        payload = {
            "root": str(self.root),
            "version": str(__version__),
            "state": str(state or ("running" if running else "stopped")),
            "running": running,
            "pid": document.get("pid") if document else None,
            "started_at": document.get("started_at") if document else None,
            "finished_at": document.get("finished_at") if document else None,
            "executed": document.get("executed") if document else None,
            "interval": document.get("interval") if document else None,
            "pending": pending,
        }
        if getattr(args, "host_json", False) or self.json_output:
            self.emit(payload)
        else:
            rows = [
                ["root", payload["root"]],
                ["version", payload["version"]],
                ["running", "yes" if running else "no"],
                ["pid", str(payload["pid"] or "-")],
                ["started_at", str(payload["started_at"] or "-")],
                ["pending", str(sum(item["count"] for item in pending))],
            ]
            self._print(_table(["FIELD", "VALUE"], rows))
        return EXIT_OK

    def cmd_host_run(self, args):
        from .root_loop import RootLoop

        loop = RootLoop(self.root, interval=args.interval, once=args.once)
        total = loop.run_forever()
        payload = {"executed": total, "once": bool(args.once), "root": str(self.root)}
        if self.json_output:
            self.emit(payload)
        else:
            self._print("executed %d plan(s)" % total)
        return EXIT_OK

    def cmd_host_service(self, args):
        from . import host_service

        action = args.action
        try:
            result = getattr(host_service, action)(self.root)
        except host_service.HostServiceError as error:
            raise CLIError(error.code, error.message, EXIT_TARGET) from None
        payload = {"action": "host_service", "request": action}
        payload.update(result)
        verb = {
            "install": "installed",
            "uninstall": "uninstalled",
            "start": "started",
            "stop": "stopped",
        }[action]
        backend = {
            "windows": "schtasks",
            "darwin": "launchctl",
            "linux": "systemctl",
        }.get(result.get("platform"), "service")
        self.emit(
            payload,
            "host service %s (%s %s)" % (verb, backend, result.get("unit")),
        )
        return EXIT_OK

    # -- help ---------------------------------------------------------
    def cmd_help(self, args):
        if self.json_output:
            commands = [
                line.strip()
                for line in COMMAND_TREE.splitlines()
                if line.strip() and line.strip() != "Operon root commands:"
            ]
            self.emit({"commands": commands, "tree": COMMAND_TREE.rstrip()})
        else:
            self._print(COMMAND_TREE.rstrip())
        return EXIT_OK

    # -- accounts -----------------------------------------------------
    def _print_new_password(self, account, password, verb):
        if self.json_output:
            self._print(
                _json_text(
                    {
                        "account": account,
                        "password_created": True,
                        "password_delivery": "stderr",
                    }
                )
            )
            self._error("one-time password for '%s': %s" % (account["username"], password))
            self._error("Store it now; it is not shown again.")
        else:
            self._print("%s account '%s'." % (verb, account["username"]))
            self._print("One-time password: %s" % password)
            self._print("Store it now; it is not shown again.")

    def cmd_account_bootstrap(self, args):
        recovery_secret = None
        if args.recovery_file:
            try:
                recovery_secret = (
                    Path(args.recovery_file)
                    .expanduser()
                    .read_text(encoding="utf-8")
                    .strip()
                )
            except OSError as error:
                raise CLIError("recovery_invalid", str(error), EXIT_USAGE) from error
        try:
            result = self.accounts.bootstrap(
                args.user, token_file=args.token_file, recovery_secret=recovery_secret
            )
        except AccountsError as error:
            raise _map_accounts_error(error)
        account = result["account"]
        self._print_new_password(account, result["password"], "Created administrator")
        if self.json_output:
            self._error("recovery secret: %s" % result["recovery_secret"])
        else:
            self._print("Recovery secret: %s" % result["recovery_secret"])
            self._print("Store it now; recovery needs it.")
        return EXIT_OK

    def cmd_account_bootstrap_token(self, args):
        try:
            minted = self.accounts.mint_bootstrap_token(args.token_file)
        except AccountsError as error:
            raise _map_accounts_error(error)
        self.emit(
            minted,
            "Bootstrap token written to %s (valid until %s)."
            % (minted["path"], minted["expires_at"]),
        )
        return EXIT_OK

    def cmd_account_recover(self, args):
        try:
            secret = (
                Path(args.secret_file)
                .expanduser()
                .read_text(encoding="utf-8")
                .strip()
            )
        except OSError as error:
            raise CLIError("recovery_invalid", str(error), EXIT_USAGE) from error
        try:
            if args.set:
                account = self.accounts.set_recovery(args.username, secret, actor="cli")
                self.emit(
                    {"action": "recovery_set", "account": account},
                    "Recovery secret set for '%s'." % args.username,
                )
                return EXIT_OK
            new = self._read_password_line(
                "New password: ", explicit_stdin=args.new_password_stdin
            )
            repeat = self._read_password_line(
                "Repeat new password: ", explicit_stdin=args.new_password_stdin
            )
            if new != repeat:
                raise CLIError("password_mismatch", "new passwords do not match", EXIT_USAGE)
            account = self.accounts.recover(
                args.username, secret, new, source="local", channel="cli"
            )
        except AccountsError as error:
            raise _map_accounts_error(error)
        self.emit(
            {"action": "account_recovered", "account": account},
            "Recovered '%s'; every session was revoked." % args.username,
        )
        return EXIT_OK

    def cmd_account_compute(self, args):
        from .root_state import root_fingerprint

        _, caller = self.require_session()
        granted = args.account_command == "grant-compute"
        try:
            root_id = self.remote_adapter.local_root_id() if granted else root_fingerprint(self.root)
            result = self.accounts.set_compute_grant(
                args.username, root_id, granted=granted, actor=caller["username"],
                approved_generation=args.approved_generation,
            )
        except RemoteError as error:
            raise _map_remote_error(error) from error
        except AccountsError as error:
            raise _map_accounts_error(error)
        action = "granted" if granted else "revoked"
        self.emit(result, "Delegated compute %s for '%s'." % (action, result["username"]))
        return EXIT_OK

    def cmd_compute_usage(self, args):
        from .analysis import AnalysisError
        from .analysis_delegation import compute_usage
        from .root_state import root_fingerprint

        _, caller = self.require_session()
        try:
            result = compute_usage(self.accounts, root_fingerprint(self.root), caller["username"])
        except AnalysisError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        if not result["compute_granted"]:
            text = "No compute grant"
        elif result["limits"] is None:
            text = "Compute granted. No allocation configured"
        else:
            text = "Compute granted. Limits exceeded: " + (", ".join(result["exceeded"]) or "none")
        for key in ("limits", "usage"):
            for name, value in (result[key] or {}).items():
                text += f"\n{name}: {value}"
        self.emit(result, text + "\nCost unknown. Network submission unavailable.")
        return EXIT_OK

    def cmd_set_compute_limits(self, args):
        from .root_state import root_fingerprint

        _, caller = self.require_session()
        grant = args.approved_grant
        result = self.accounts.set_compute_limits(
            args.username, root_fingerprint(self.root), actor=caller["username"],
            binding=grant.partition(":")[0], limits=args.limits, approved_grant=grant,
        )
        result.update(cost=None, analysis_submission=False)
        self.emit(result, f"Set limits for '{args.username}'. Cost unknown. Network submission unavailable.")
        return EXIT_OK

    def cmd_account_list(self, args):
        from .root_state import root_fingerprint

        _, caller = self.require_session()
        try:
            accounts = self.accounts.list(
                compute_root=root_fingerprint(self.root) or "",
                only=None if is_owner(caller) else caller["username"],
                include_limits=is_owner(caller),
            )
        except AccountsError as error:
            raise _map_accounts_error(error)
        rows = [
            [
                item.get("username", ""),
                item.get("role", ""),
                item.get("status", ""),
                item.get("locked", False),
                item["compute_granted"],
                item.get("created_at", ""),
            ]
            for item in accounts
        ]
        text = _table(["USERNAME", "ROLE", "STATUS", "LOCKED", "COMPUTE", "CREATED"], rows)
        self.emit({"accounts": accounts}, text)
        return EXIT_OK

    def cmd_account_create(self, args):
        try:
            result = self.accounts.create(args.username, role=args.role)
        except AccountsError as error:
            raise _map_accounts_error(error)
        account = result["account"]
        self._print_new_password(account, result["password"], "Created")
        return EXIT_OK

    def _account_state_change(self, args, method, action):
        try:
            account = method(args.username)
        except AccountsError as error:
            raise _map_accounts_error(error)
        if action in ("disabled", "deleted") and self.session_username() == args.username:
            self.clear_session()
        if account is None:
            account = {"username": args.username}
        self.emit(
            {"action": action, "account": account},
            "Account '%s' %s." % (args.username, action),
        )
        return EXIT_OK

    def cmd_account_disable(self, args):
        return self._account_state_change(args, self.accounts.disable, "disabled")

    def cmd_account_enable(self, args):
        return self._account_state_change(args, self.accounts.enable, "enabled")

    def cmd_account_delete(self, args):
        def delete(username):
            self.accounts.delete(username)
            return {"username": username}

        return self._account_state_change(args, delete, "deleted")

    def cmd_account_reset(self, args):
        try:
            result = self.accounts.reset(args.username)
        except AccountsError as error:
            raise _map_accounts_error(error)
        password = result.get("password") if isinstance(result, dict) else result
        if self.session_username() == args.username:
            self.clear_session()
        account = {"username": args.username}
        if self.json_output:
            self._print(
                _json_text(
                    {
                        "account": account,
                        "password_created": True,
                        "password_delivery": "stderr",
                    }
                )
            )
            self._error("new one-time password for '%s': %s" % (args.username, password))
            self._error("Store it now; it is not shown again.")
        else:
            self._print("Reset password for account '%s'." % args.username)
            self._print("One-time password: %s" % password)
            self._print("Store it now; it is not shown again.")
        return EXIT_OK

    def cmd_account_unlock(self, args):
        try:
            account = self.accounts.unlock(args.username, by="cli")
        except AccountsError as error:
            raise _map_accounts_error(error)
        self.emit(
            {"action": "unlocked", "account": account},
            "Account '%s' unlocked." % args.username,
        )
        return EXIT_OK

    def cmd_account_password(self, args):
        record = self.load_session()
        username = args.user or (record.get("username") if record else None)
        if not username:
            raise CLIError(
                "not_logged_in",
                "no --user given and no active session",
                EXIT_AUTH,
            )
        current = self._read_password_line("Current password: ")
        new = self._read_password_line("New password: ")
        repeat = self._read_password_line("Repeat new password: ")
        if new != repeat:
            raise CLIError("password_mismatch", "new passwords do not match", EXIT_USAGE)
        try:
            account = self.accounts.change_password(username, current, new)
        except AccountsError as error:
            raise _map_accounts_error(error)
        if record and record.get("username") == username:
            self.clear_session()
        self.emit(
            {"action": "password_changed", "account": account, "sessions_revoked": True},
            "Password changed for '%s'; all sessions were revoked." % username,
        )
        return EXIT_OK

    # -- privileged tickets and MCP keys -----------------------------

    def cmd_elevated_issue(self, args):
        record, account = self.require_session()
        password = self._read_password_line(
            "Password: ", explicit_stdin=args.password_stdin
        )
        try:
            self.accounts.verify_password(account["username"], password)
            options = {}
            if (args.purpose or "").strip().partition(":")[0] == SET_COMPUTE_LIMITS:
                from .root_state import root_fingerprint

                options["compute_root"] = root_fingerprint(self.root) or ""
            issued = self.accounts.issue_elevated(account["username"], args.purpose, **options)
        except AccountsError as error:
            raise _map_accounts_error(error)
        self.emit(
            dict({"action": "elevated_issued"}, **issued),
            "Elevated ticket issued (expires %s): %s"
            % (issued["expires_at"], issued["token"]),
        )
        return EXIT_OK

    def cmd_elevated_list(self, args):
        rows = [
            [item["token_id"], item["sub"], str(item["purpose"] or "-"), item["created_at"], item["expires_at"], item["used_at"] or ("revoked" if item["revoked"] else "-")]
            for item in self.accounts.list_elevated()
        ]
        self.emit(
            {"tickets": self.accounts.list_elevated()},
            _table(["TOKEN", "ACCOUNT", "PURPOSE", "CREATED", "EXPIRES", "USED"], rows),
        )
        return EXIT_OK

    def cmd_elevated_revoke(self, args):
        try:
            self.accounts.revoke_elevated(args.ticket_id)
        except AccountsError as error:
            raise _map_accounts_error(error)
        self.emit({"action": "elevated_revoked", "token_id": args.ticket_id}, "Ticket revoked.")
        return EXIT_OK

    def cmd_mcp_token_issue(self, args):
        target = args.account
        ttl_days = args.days
        if ttl_days is None:
            if str(args.expires or "").strip().lower() in ("never", "permanent"):
                ttl_days = None
            else:
                ttl_days = _parse_expiry(args.expires)
        try:
            endpoint = client_endpoint(root=self.root)
        except ValueError:
            raise CLIError("invalid_mcp_endpoint", "Check the gateway address before issuing a key", EXIT_TARGET) from None
        try:
            issued = self.accounts.issue_mcp_key(
                target, ttl_days=ttl_days, scope=args.scope
            )
        except AccountsError as error:
            raise _map_accounts_error(error)
        payload = dict({"action": "mcp_key_issued", "account": target}, **issued)
        payload["mcp_config"] = _mcp_client_config(issued["key"], endpoint=endpoint)
        self.emit(
            payload,
            "MCP key issued for '%s' (scope %s, expires %s): %s\n\n"
            "MCP client configuration (copy to your MCP client; shown only once):\n%s"
            % (
                target,
                issued.get("scope", "*"),
                issued["expires_at"],
                issued["key"],
                json.dumps(payload["mcp_config"], ensure_ascii=False, indent=2),
            ),
        )
        return EXIT_OK

    def cmd_mcp_token_list(self, args):
        rows = [
            [item["key_id"], item["sub"], item["created_at"], item["expires_at"], "revoked" if item["revoked"] else "active"]
            for item in self.accounts.list_mcp_keys(args.user, include_revoked=args.include_revoked)
        ]
        self.emit(
            {"keys": self.accounts.list_mcp_keys(args.user, include_revoked=args.include_revoked)},
            _table(["KEY", "ACCOUNT", "CREATED", "EXPIRES", "STATE"], rows),
        )
        return EXIT_OK

    def cmd_mcp_token_revoke(self, args):
        try:
            self.accounts.revoke_mcp_key(args.key_id)
        except AccountsError as error:
            raise _map_accounts_error(error)
        self.emit({"action": "mcp_key_revoked", "key_id": args.key_id}, "MCP key revoked.")
        return EXIT_OK

    # -- session commands --------------------------------------------
    def cmd_login(self, args):
        password = self._read_password_line("Password: ", explicit_stdin=args.password_stdin)
        try:
            result = self.accounts.login(
                args.user, password, source="local", channel="cli"
            )
        except AccountsError as error:
            raise _map_accounts_error(error)
        account = result["account"]
        self.save_session(account["username"], account["role"], result["token"], result["expires_at"])
        self.emit(
            {
                "logged_in": True,
                "username": account["username"],
                "role": account["role"],
                "expires_at": result["expires_at"],
            },
            "Logged in as '%s' (%s); session expires %s."
            % (account["username"], account["role"], result["expires_at"]),
        )
        return EXIT_OK

    def cmd_logout(self, args):
        record = self.load_session()
        if record is None:
            raise CLIError("not_logged_in", "no active session", EXIT_AUTH)
        try:
            self.accounts.logout(record["token"])
        except AccountsError as error:
            if getattr(error, "code", "") != "invalid_token":
                raise _map_accounts_error(error)
        self.clear_session()
        self.emit({"logged_out": True}, "Logged out.")
        return EXIT_OK

    def cmd_profile(self, args):
        record, account = self.require_session()
        payload = {
            "username": account.get("username"),
            "role": account.get("role"),
            "status": account.get("status"),
            "locked": account.get("locked", False),
            "expires_at": record.get("expires_at"),
            "created_at": account.get("created_at"),
            "session_path": str(self.session_path),
        }
        text = "\n".join(
            [
                "user: %s" % _cell(payload["username"]),
                "role: %s" % _cell(payload["role"]),
                "status: %s" % _cell(payload["status"]),
                "expires: %s" % _cell(payload["expires_at"]),
            ]
        )
        self.emit(payload, text)
        return EXIT_OK

    # -- modules ------------------------------------------------------
    def cmd_version(self, args):
        from .version import DATA_SCHEMA, PRODUCT, build_int, identity

        document = identity()
        payload = {
            "product": PRODUCT,
            "build": int(build_int()),
            "protocols": document.get("protocols", {}),
            "data_schema": DATA_SCHEMA,
        }
        self.emit(
            payload,
            "Operon %s (build %d, data schema %s, %d protocols)"
            % (PRODUCT, payload["build"], DATA_SCHEMA, len(payload["protocols"])),
        )
        return EXIT_OK

    def cmd_module_pages(self, args):
        from .module_pages import load_module_pages

        record = self.load_session()
        role = (record or {}).get("role")
        document = load_module_pages(self.data, actor_role=role)
        rows = []
        for item in document["pages"]:
            page = item.get("page") or {}
            title = (page.get("page") or {}).get("title") if page else ""
            error = (item.get("error") or {}).get("code", "")
            rows.append([item["module"], title or "", error])
        text = _table(["MODULE", "PAGE", "ERROR"], rows)
        self.emit(document, text)
        return EXIT_OK

    def cmd_module_list(self, args):
        modules, source = load_module_catalog()
        rows = [[item["module"], item["version"], item["description"]] for item in modules]
        text = _table(["MODULE", "VERSION", "DESCRIPTION"], rows)
        self.emit({"source": source, "modules": modules}, text)
        return EXIT_OK

    def _module_matches(self, name, version=None):
        modules, _source = load_module_catalog()
        matches = [item for item in modules if item["module"] == name]
        if version is not None:
            matches = [item for item in matches if item["version"] == version]
        return matches

    def cmd_module_help(self, args):
        from . import module_cli

        if args.module is None:
            if self.json_output:
                self.emit({"modules": module_cli.catalog_entries(self.root)})
            else:
                module_cli.help_manifest(self.root)
            return EXIT_OK
        if self.json_output:
            matches = self._module_matches(args.module, args.version)
            if not matches:
                raise CLIError(
                    "module_unknown",
                    "no catalog entry for module %r" % args.module,
                    EXIT_TARGET,
                )
            self.emit({"module": args.module, "entries": matches})
            return EXIT_OK
        try:
            self._print(module_cli.help_text(self.root, args.module, args.version))
            return EXIT_OK
        except module_cli.ModuleError as error:
            if error.code != "module_not_found":
                raise CLIError(error.code, str(error), EXIT_TARGET) from error
        matches = self._module_matches(args.module, args.version)
        if not matches:
            raise CLIError(
                "module_unknown",
                "no catalog entry for module %r" % args.module,
                EXIT_TARGET,
            )
        blocks = []
        for item in matches:
            lines = ["module %s %s" % (item["module"], item["version"])]
            if item["description"]:
                lines.append(item["description"])
            if item["help"]:
                lines.append(item["help"])
            blocks.append("\n".join(lines))
        self._print("\n\n".join(blocks))
        return EXIT_OK

    def cmd_module_describe(self, args):
        matches = self._module_matches(args.module)
        if not matches:
            raise CLIError(
                "module_unknown",
                "no catalog entry for module %r" % args.module,
                EXIT_TARGET,
            )
        entry = matches[-1]
        text = "\n".join(
            [
                "module: %s" % entry["module"],
                "version: %s" % entry["version"],
                "description: %s" % (entry["description"] or "-"),
            ]
        )
        self.emit(entry, text)
        return EXIT_OK

    # -- mailbox ------------------------------------------------------
    def cmd_mailbox_put(self, args):
        _record, account = self.require_session()
        path = Path(args.file).expanduser()
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise CLIError("invalid_file", "cannot read %s: %s" % (args.file, error), EXIT_USAGE)
        try:
            payload = json.loads(text)
        except ValueError as error:
            raise CLIError("invalid_payload", "plan file is not valid JSON: %s" % error, EXIT_USAGE)
        if not isinstance(payload, dict):
            raise CLIError("invalid_payload", "plan file must contain a JSON object", EXIT_USAGE)
        plan_type = payload.get("plan_type") if isinstance(payload.get("plan_type"), str) else ""
        module = args.module or (plan_type.split(".", 1)[0] if "." in plan_type else None)
        if not module:
            raise CLIError(
                "invalid_plan",
                "plan needs a plan_type or --module so the mailbox can route it",
                EXIT_USAGE,
            )
        version = args.version or "0"
        requested_kind = args.kind
        if requested_kind is None:
            payload_kind = payload.get("kind")
            if isinstance(payload_kind, str) and payload_kind.strip():
                requested_kind = payload_kind
            elif plan_type:
                requested_kind = plan_type.split(".", 1)[1] if "." in plan_type else plan_type
        if not requested_kind:
            requested_kind = "run" if module == "run" else ""
        if not requested_kind:
            raise CLIError(
                "invalid_plan",
                "plan needs a kind or --kind so the mailbox can route it",
                EXIT_USAGE,
            )
        kind = _canonical_kind(module, requested_kind)
        ticket = self._command_ticket()
        if ticket:
            self._consume_command_ticket(ticket, "mailbox.put")
        remote_name = getattr(args, "remote", None)
        if remote_name:
            try:
                profile = self.remote_adapter.require_transport(remote_name)
            except RemoteError as error:
                raise _map_remote_error(error)
            if not profile.get("account"):
                raise CLIError(
                    "invalid_account",
                    "remote %r has no account; add it with "
                    "'remote add --account'" % remote_name,
                    EXIT_USAGE,
                )
            capsule_id = payload.get("capsule_id")
            if not isinstance(capsule_id, str) or not capsule_id.strip():
                capsule_id = None
            try:
                local_root_id = self.remote_adapter.local_root_id()
            except RemoteError as error:
                raise _map_remote_error(error)
            origin = {
                "channel": "remote",
                "remote": remote_name,
                "account": profile.get("account"),
                "root_id": local_root_id,
            }
            if capsule_id:
                origin["capsule_id"] = capsule_id
            params = {
                "module": args.module,
                "version": args.version,
                "kind": kind,
                "payload": payload,
                "origin": origin,
            }
            try:
                result = self.remote_adapter.execute(profile, "mailbox.put", params)
            except RemoteError as error:
                raise _map_remote_error(error)
            summary = dict(result)
            summary["remote"] = remote_name
            text = "\n".join(
                [
                    "Submitted plan %s to remote '%s'"
                    % (_cell(summary.get("plan_id")), remote_name),
                    "  module: %s %s"
                    % (summary.get("module"), summary.get("module_version")),
                    "  kind: %s" % _cell(summary.get("kind")),
                    "  account: %s"
                    % _cell((summary.get("actor") or {}).get("account")),
                    "  origin: %s @ %s" % (profile.get("account"), local_root_id),
                ]
            )
            self.emit(summary, text)
            return EXIT_OK
        actor = {"account": account.get("username"), "role": account.get("role")}
        try:
            envelope = self.mailbox.submit(
                module,
                version,
                kind,
                payload,
                actor=actor,
                channel="cli",
            )
        except MailboxError as error:
            raise _map_mailbox_error(error)
        summary = {
            "plan_id": envelope.get("plan_id"),
            "module": envelope.get("module"),
            "module_version": envelope.get("module_version"),
            "kind": envelope.get("plan_type"),
            "actor": envelope.get("actor"),
            "submitted_at": envelope.get("submitted_at"),
            "payload_sha256": envelope.get("payload_sha256"),
        }
        text = "\n".join(
            [
                "Submitted plan %s" % _cell(summary["plan_id"]),
                "  module: %s %s" % (summary["module"], summary["module_version"]),
                "  kind: %s" % _cell(summary["kind"]),
                "  actor: %s" % _cell((summary["actor"] or {}).get("account")),
            ]
        )
        self.emit(summary, text)
        return EXIT_OK

    def cmd_mailbox_ls(self, args):
        try:
            if args.module and args.version:
                envelopes = self.mailbox.list(args.module, args.version, state=args.state)
            else:
                envelopes = self.mailbox.list_all(state=args.state)
        except MailboxError as error:
            raise _map_mailbox_error(error)
        plans = []
        rows = []
        for envelope in envelopes:
            actor = envelope.get("actor") or {}
            plans.append(
                {
                    "plan_id": envelope.get("plan_id"),
                    "kind": envelope.get("plan_type"),
                    "actor": actor,
                    "submitted_at": envelope.get("submitted_at"),
                    "payload_sha256": envelope.get("payload_sha256"),
                }
            )
            rows.append(
                [
                    envelope.get("plan_id", ""),
                    envelope.get("plan_type", ""),
                    actor.get("account", ""),
                    envelope.get("submitted_at", ""),
                ]
            )
        text = _table(["PLAN ID", "KIND", "ACCOUNT", "SUBMITTED"], rows)
        self.emit(
            {
                "module": args.module,
                "version": args.version,
                "state": args.state,
                "plans": plans,
            },
            text,
        )
        return EXIT_OK

    # -- receipts -----------------------------------------------------
    def _receipts(self):
        try:
            return self.receipts_store.list()
        except ReceiptError as error:
            raise CLIError("receipt_corrupt", str(error), EXIT_TARGET)

    def cmd_receipt_ls(self, args):
        receipts = [self.receipts_store.view(item) for item in self._receipts()]
        if args.plan_id:
            receipts = [item for item in receipts if item.get("plan_id") == args.plan_id]
        rows = [
            [
                _cell(item.get("receipt_id")),
                _cell(item.get("command")),
                _cell(item.get("state")),
                _cell(item.get("plan_id")),
                _cell(item.get("seq")),
                _cell(item.get("created_at") or item.get("started_at")),
            ]
            for item in receipts
        ]
        text = _table(
            ["RECEIPT ID", "COMMAND", "STATE", "PLAN ID", "SEQ", "CREATED"], rows
        )
        self.emit({"receipts": receipts}, text)
        return EXIT_OK

    def _find_receipt(self, value):
        try:
            receipt = self.receipts_store.get(value)
        except ReceiptError:
            receipt = None
        if receipt is not None:
            return self.receipts_store.view(receipt)
        matches = [
            item
            for item in (self.receipts_store.view(entry) for entry in self._receipts())
            if item.get("plan_id") == value
        ]
        return matches[-1] if matches else None

    def cmd_receipt_show(self, args):
        receipt = self._find_receipt(args.plan_id)
        if receipt is None:
            raise CLIError(
                "receipt_unknown",
                "no receipt or plan %r was found" % args.plan_id,
                EXIT_TARGET,
            )
        text = "\n".join(
            [
                "receipt: %s" % _cell(receipt.get("receipt_id")),
                "plan: %s" % _cell(receipt.get("plan_id")),
                "command: %s" % _cell(receipt.get("command")),
                "state: %s" % _cell(receipt.get("state")),
                "seq: %s" % _cell(receipt.get("seq")),
                "started: %s" % _cell(receipt.get("started_at")),
                "finished: %s" % _cell(receipt.get("finished_at")),
                "detail: %s" % _cell(receipt.get("detail")),
            ]
        )
        self.emit(receipt, text)
        return EXIT_OK

    def cmd_receipt_wait(self, args):
        timeout = args.timeout
        if timeout is None or timeout < 0:
            raise CLIError("invalid_timeout", "--timeout must be >= 0", EXIT_USAGE)
        try:
            receipt = self.receipts_store.wait(
                plan_id=args.plan_id,
                timeout=timeout,
                interval=RECEIPT_POLL_SECONDS,
            )
        except ReceiptError as error:
            raise CLIError("receipt_corrupt", str(error), EXIT_TARGET)
        if receipt is None:
            raise CLIError(
                "receipt_timeout",
                "no receipt for plan %r within %s seconds" % (args.plan_id, timeout),
                EXIT_TARGET,
            )
        view = self.receipts_store.view(receipt)
        self.emit(
            view,
            "Receipt %s for plan %s is %s."
            % (_cell(view.get("receipt_id")), args.plan_id, _cell(view.get("state"))),
        )
        return EXIT_OK

    # -- root ---------------------------------------------------------
    def _read_mode(self):
        try:
            document = _read_json_document(self.mode_path)
        except FileNotFoundError:
            return "loopback"
        if not isinstance(document, dict) or document.get("mode") not in (
            "loopback",
            "public",
        ):
            raise CLIError("state_corrupt", "mode.json has no valid mode", EXIT_TARGET)
        return document["mode"]

    def cmd_root_status(self, args):
        try:
            accounts = self.accounts.list()
        except AccountsError as error:
            raise _map_accounts_error(error)
        modules, source = load_module_catalog()
        pending = self.mailbox.pending_modules()
        backlog = 0
        for module, version in pending:
            try:
                backlog += len(self.mailbox.list(module, version))
            except MailboxError as error:
                raise _map_mailbox_error(error)
        if self.load_session() is None:
            payload = {
                "version": str(__version__),
                "build": int(_product_build()),
                "mode": self._read_mode(),
                "public": True,
            }
            self.emit(payload, "Operon root %s (mode %s)" % (payload["version"], payload["mode"]))
            return EXIT_OK
        payload = {
            "version": str(__version__),
            "build": int(_product_build()),
            "root": str(self.root),
            "data_root": str(self.data),
            "secrets_root": str(self.secrets),
            "accounts": len(accounts),
            "account_count": len(accounts),
            "modules": len(modules),
            "module_count": len(modules),
            "module_source": source,
            "mailbox_backlog": backlog,
            "mailbox_pending": backlog,
            "pending_modules": len(pending),
            "mode": self._read_mode(),
        }
        text = "\n".join(
            [
                "Operon root %s" % payload["version"],
                "  root: %s" % payload["root"],
                "  data: %s" % payload["data_root"],
                "  secrets: %s" % payload["secrets_root"],
                "  accounts: %s" % payload["accounts"],
                "  modules: %s" % payload["modules"],
                "  mailbox: %s plan(s) in inbox across %s module(s)"
                % (payload["mailbox_backlog"], payload["pending_modules"]),
                "  mode: %s" % payload["mode"],
            ]
        )
        self.emit(payload, text)
        return EXIT_OK

    def cmd_root_update(self, args):
        """Check for or apply a root upgrade through the installer contract.

        The installer remains the only component that replaces the
        application: this command resolves the archive, asks the installed
        ``scripts/install_server.py`` to stage/verify/switch it, and records the
        outcome so an interrupted update is always recoverable (model §10.3).
        """

        from . import release_update, updates

        archive = getattr(args, "release_file", None) or args.installer
        if args.status:
            result = release_update.status(self.root)
            lines = [
                "current build: %s" % result.get("current"),
                "interrupted: %s" % bool(result.get("interrupted")),
            ]
            if result.get("marker"):
                marker = result["marker"]
                lines.append("interrupted update: build %s -> %s (%s)"
                             % (marker.get("previous_build"), marker.get("target_build"), marker.get("stage")))
                lines.append("rollback: operon root update --rollback")
            self.emit(result, "\n".join(lines))
            return EXIT_OK
        if args.rollback:
            try:
                result = release_update.rollback(self.root)
            except release_update.UpdateError as error:
                raise CLIError(error.code, error.message, error.exit_code)
            self.emit(result, "rolled back to build %s; restart the host to load it"
                      % result.get("current"))
            return EXIT_OK
        if args.apply:
            if not archive:
                raise CLIError("usage_error", "root update --apply needs --installer PATH", EXIT_USAGE)
            try:
                result = release_update.update(self.root, archive)
            except release_update.UpdateError as error:
                raise CLIError(error.code, error.message, error.exit_code)
            lines = [
                "state: applied",
                "build: %s" % result.get("build"),
                "previous: %s" % result.get("previous_build"),
            ]
            if result.get("restart_required"):
                lines.append("message: restart the API host to load the new release")
            self.emit(result, "\n".join(lines))
            return EXIT_OK
        if archive:
            try:
                result = release_update.check(self.root, archive)
            except release_update.UpdateError as error:
                raise CLIError(error.code, error.message, error.exit_code)
            lines = [
                "installed build: %s" % result.get("installed_build"),
                "package build: %s" % result.get("target_build"),
                "upgrade: %s" % bool(result.get("upgrade")),
            ]
            if result.get("downgrade"):
                lines.append("message: package build is older than the installed build (update_downgrade)")
            self.emit(result, "\n".join(lines))
            return EXIT_OK
        try:
            result = updates.check(
                channel=args.channel, refresh=args.refresh, offline=args.offline
            )
        except updates.UpdateError as error:
            raise CLIError("update_check_failed", str(error), 1)
        lines = [
            "state: %s" % result.get("state"),
            "installed: %s" % result.get("installed_version"),
        ]
        if result.get("latest_version"):
            lines.append("latest: %s" % result["latest_version"])
        lines.append("message: %s" % result.get("message"))
        self.emit(result, "\n".join(lines))
        return EXIT_OK

    def cmd_root_mode(self, args):
        current = self._read_mode()
        if args.target is None:
            firewall = (
                "public mode is active; the host firewall still needs a system administrator"
                if current == "public"
                else "loopback only; no external listener is enabled"
            )
            self.emit(
                {"mode": current, "path": str(self.mode_path), "firewall": firewall},
                "mode: %s\n%s" % (current, firewall),
            )
            return EXIT_OK
        if args.target == "public" and not args.confirm_external:
            raise CLIError(
                "confirmation_required",
                "refusing public mode without --confirm-external; the host firewall "
                "still needs a system administrator to open and protect the port",
                EXIT_USAGE,
            )
        document = {
            "schema": MODE_SCHEMA,
            "mode": args.target,
            "previous": current,
            "updated_at": _now_iso(),
            "updated_by": _os_user(),
        }
        _write_private_json(self.mode_path, document)
        firewall = (
            "public mode requested; the host firewall still needs a system administrator"
            if args.target == "public"
            else "loopback only; no external listener is enabled"
        )
        self.emit(
            {
                "mode": args.target,
                "previous": current,
                "path": str(self.mode_path),
                "firewall": firewall,
            },
            "mode: %s -> %s\n%s" % (current, args.target, firewall),
        )
        return EXIT_OK

    def cmd_root_audit(self, args):
        path = self.data / "audit" / "audit.jsonl"
        entries = []
        skipped = 0
        try:
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except ValueError:
                        skipped += 1
                        continue
                    if isinstance(item, dict):
                        entries.append(item)
                    else:
                        skipped += 1
        except FileNotFoundError:
            entries = []
        except OSError as error:
            raise CLIError("audit_unreadable", "cannot read audit log: %s" % error, EXIT_TARGET)
        limit = args.limit if getattr(args, "limit", None) is not None else AUDIT_LIMIT
        recent = entries[-limit:] if limit > 0 else []
        verified = None
        if getattr(args, "verify", False):
            verified = _verify_audit_sequence(entries)
        bundle = None
        if getattr(args, "bundle", None):
            bundle = _write_audit_bundle(Path(self.data), path, getattr(args, "bundle"))
        rows = [
            [
                item.get("seq", ""),
                item.get("at", ""),
                item.get("event", ""),
                item.get("account", ""),
            ]
            for item in recent
        ]
        text = _table(["SEQ", "AT", "EVENT", "ACCOUNT"], rows)
        document = {
            "path": str(path),
            "total": len(entries),
            "skipped": skipped,
            "entries": recent,
        }
        if verified is not None:
            document["verified"] = verified
        if bundle is not None:
            document["bundle"] = str(bundle)
        self.emit(
            document,
            text,
        )
        return EXIT_OK

    # -- remote profiles ---------------------------------------------
    def cmd_slot_build_build(self, args):
        from .slots import SlotError, build_slot_package

        out = Path(args.out) if args.out else None
        if out is not None and not out.suffix and not (out.exists() and out.is_file()):
            out.mkdir(parents=True, exist_ok=True)
        try:
            package = build_slot_package(Path(args.source), out=out)
        except SlotError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("slot_io_error", str(error), EXIT_TARGET) from error
        self.emit({"action": "slot_build", "package": str(package)})
        return EXIT_OK

    def cmd_slot_installer_install(self, args):
        from .slots import SlotError, install_slot

        try:
            result = install_slot(
                Path(self.data), Path(args.file), replace=bool(args.replace)
            )
        except SlotError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("slot_io_error", str(error), EXIT_TARGET) from error
        payload = {"action": "slot_install"}
        payload.update({key: result[key] for key in result})
        text = "slot installed: %s %s" % (result.get("name"), result.get("version"))
        self.emit(payload, text)
        return EXIT_OK

    def cmd_slot_installer_uninstall(self, args):
        from .slots import SlotError, uninstall_slot

        try:
            uninstall_slot(Path(self.data), args.name, args.version)
        except SlotError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("slot_io_error", str(error), EXIT_TARGET) from error
        self.emit(
            {"action": "slot_uninstall", "name": args.name, "version": args.version},
            "slot uninstalled: %s %s" % (args.name, args.version),
        )
        return EXIT_OK

    def cmd_slot_installer_list(self, args):
        from .slots import SlotError, list_slots

        try:
            rows = list_slots(Path(self.data))
        except SlotError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("slot_io_error", str(error), EXIT_TARGET) from error
        table = _table(
            ["NAME", "VERSION", "PROTOCOL", "SDK", "DIGEST"],
            [
                [
                    str(item.get("name") or ""),
                    str(item.get("version") or ""),
                    str(item.get("protocol") or ""),
                    str(item.get("sdk") or ""),
                    str(item.get("digest") or "")[:16],
                ]
                for item in rows
            ],
        )
        self.emit({"action": "slot_list", "slots": rows}, table)
        return EXIT_OK

    def cmd_library_build_build(self, args):
        from .libraries import LibraryError, build_library_wheel

        out = Path(args.out) if args.out else None
        try:
            wheel = build_library_wheel(Path(args.source), out=out)
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("library_io_error", str(error), EXIT_TARGET) from error
        self.emit({"action": "library_build", "wheel": str(wheel)})
        return EXIT_OK

    def cmd_library_installer_install(self, args):
        from .libraries import LibraryError, install_library

        try:
            result = install_library(
                Path(self.data), Path(args.file), replace=bool(args.replace)
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("library_io_error", str(error), EXIT_TARGET) from error
        payload = {"action": "library_install"}
        payload.update(result)
        text = "library installed: %s %s" % (result.get("name"), result.get("version"))
        self.emit(payload, text)
        return EXIT_OK

    def cmd_library_installer_fetch_assets(self, args):
        from .libraries import LibraryError, fetch_library_assets

        def progress(event):
            if event.get("event") == "done":
                print("[fetch] done %s/%s %s %d bytes" % (
                    event.get("fetched"), event.get("total"), event.get("path"), event.get("bytes", 0)),
                    file=self.stderr, flush=True)
            elif event.get("event") == "failed":
                print("[fetch] FAILED %s: %s" % (event.get("path"), event.get("error")),
                      file=self.stderr, flush=True)
            elif event.get("event") == "bytes":
                print("[fetch] %s %d bytes" % (event.get("path"), event.get("bytes_done", 0)),
                      file=self.stderr, flush=True)

        try:
            result = fetch_library_assets(
                Path(self.data),
                library=args.library,
                version=args.version,
                plan=args.plan,
                dest=args.dest,
                concurrency=max(1, int(args.concurrency or 8)),
                resume=bool(args.resume),
                dry_run=bool(args.dry_run),
                only=args.only,
                max_entries=args.max_entries,
                on_progress=progress,
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        payload = {"action": "library_assets_fetch"}
        payload.update(result)
        text = "fetched %d/%d files from %s %s into %s (%d skipped, %d failed)" % (
            result.get("fetched", 0),
            result.get("files_pending", 0),
            result.get("library") or "<plan>",
            result.get("library_version") or "",
            result.get("dest"),
            result.get("skipped", 0),
            result.get("failed", 0),
        )
        self.emit(payload, text)
        return 0

    def cmd_library_installer_verify_assets(self, args):
        from .libraries import LibraryError, verify_library_assets

        try:
            result = verify_library_assets(
                Path(self.data),
                library=args.library,
                version=args.version,
                plan=args.plan,
                dest=args.dest,
                digest_limit=args.digest_limit,
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        payload = {"action": "library_assets_verify"}
        payload.update(result)
        counts = result.get("counts") or {}
        text = (
            "verified %d files: %d ok, %d missing, %d size mismatch, %d digest mismatch (%s)"
            % (
                result.get("files", 0),
                counts.get("ok", 0),
                counts.get("missing", 0),
                counts.get("size_mismatch", 0),
                counts.get("digest_mismatch", 0),
                result.get("dest"),
            )
        )
        self.emit(payload, text)
        return 0

    def cmd_library_installer_search(self, args):
        from .libraries import LibraryError, search_library_asset

        try:
            result = search_library_asset(
                Path(self.data),
                name=args.name,
                query=args.query,
                id=args.id,
                version=args.version,
                platform=args.platform,
                registries_path=Path(args.registries) if args.registries else None,
                limit=int(args.limit),
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        payload = {"action": "library_asset_search"}
        payload.update(result)
        found = [row for row in result.get("results") or [] if "id" in row]
        text = "%d artifacts from %s" % (len(found), result.get("registries"))
        self.emit(payload, text)
        return 0

    def cmd_library_installer_fetch_status(self, args):
        from .libraries import LibraryError, fetch_status

        try:
            result = fetch_status(
                Path(self.data),
                library=args.library,
                version=args.version,
                plan=args.plan,
                dest=args.dest,
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        payload = {"action": "library_assets_status"}
        payload.update(result)
        text = "assets %d/%d files done, %d partial, %d failed, %s bytes (%s)" % (
            result.get("files_done", 0),
            result.get("files_expected", 0),
            result.get("files_partial", 0),
            result.get("files_failed", 0),
            result.get("bytes_done", 0),
            result.get("dest"),
        )
        self.emit(payload, text)
        return 0

    def cmd_library_installer_deploy_assets(self, args):
        from .libraries import LibraryError, deploy_assets

        try:
            result = deploy_assets(
                Path(self.data),
                fetched_dir=args.fetched_dir,
                library=args.library,
                version=args.version,
                plan=args.plan,
                store=args.store,
                mode=args.mode,
                max_bytes=args.max_bytes,
                budget_bytes=getattr(args, "budget_bytes", None),
                force=bool(args.force),
                dry_run=bool(args.dry_run),
                record_sha256=bool(args.allow_unverified),
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("library_io_error", str(error), EXIT_TARGET) from error
        payload = {"action": "library_assets_deploy"}
        payload.update(result)
        installed = len(result.get("installed") or [])
        skipped = len(result.get("skipped") or [])
        text = "deployed %d assets from %s %s (%d skipped)" % (
            installed,
            result.get("library") or "<plan>",
            result.get("library_version") or "",
            skipped,
        )
        self.emit(payload, text.strip())
        return EXIT_OK

    def cmd_library_installer_uninstall(self, args):
        from .libraries import LibraryError, uninstall_library

        try:
            uninstall_library(Path(self.data), args.name, args.version)
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("library_io_error", str(error), EXIT_TARGET) from error
        self.emit(
            {"action": "library_uninstall", "name": args.name, "version": args.version},
            "library uninstalled: %s %s" % (args.name, args.version),
        )
        return EXIT_OK

    def cmd_library_installer_list(self, args):
        from .analysis import table_library
        from .libraries import LibraryError, list_libraries

        try:
            rows = list_libraries(Path(self.data))
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("library_io_error", str(error), EXIT_TARGET) from error
        table = _table(
            ["NAME", "VERSION", "OPERATORS", "DIGEST"],
            [
                [
                    str(item.get("name") or ""),
                    str(item.get("version") or ""),
                    str(len(item.get("operators") or [])),
                    str(item.get("digest") or "")[:16],
                ]
                for item in rows
            ],
        )
        tables = table_library()
        summary = "Standalone CSV library (read only): %s, %d verified operators" % (
            tables["state"], len(tables["operators"])
        )
        self.emit({"action": "library_list", "libraries": rows, "table_library": tables},
                  summary + "\nWorkspace libraries\n" + table)
        return EXIT_OK

    def _public_remote(self, profile):
        return public_profile(profile, can_connect=is_admin(self.load_session() or {}))

    def cmd_remote_add(self, args):
        account = args.account or (self.session_username() if args.channel != "https" else "")
        try:
            profile = self.remote_adapter.add(
                args.name,
                args.channel,
                ssh_host=args.ssh_host,
                ssh_user=args.ssh_user,
                identity=args.identity,
                target=args.target,
                account=account,
                exec=args.exec_command,
                remote_root=args.remote_root,
                created_by=self.session_username() or "cli",
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        profile = self._public_remote(profile)
        lines = [
            "Added remote '%s' (%s, %s)"
            % (
                profile["name"],
                profile["channel"],
                profile["display_target"],
            )
        ]
        if profile.get("workspace_url"):
            lines.append("  Verify %s before opening it in your browser. Sign in there separately. "
                         "No delegation." % profile["workspace_url"])
        elif profile.get("root_id"):
            lines.append("  root_id: %s" % profile["root_id"])
        else:
            lines.append(
                "  probe: deferred (%s transport is not implemented)"
                % profile["channel"]
            )
        self.emit(profile, "\n".join(lines))
        return EXIT_OK

    def cmd_remote_login(self, args):
        try:
            self.remote_adapter.require_transport(args.name)
            password = self._read_password_line(
                "Password: ", explicit_stdin=args.password_stdin
            )
            result = self.remote_adapter.login(
                args.name, password, username=getattr(args, "username", None)
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        self.emit(
            result,
            "Remote '%s' signed in as '%s'; session expires %s."
            % (result["name"], result["account"], result["expires_at"] or "unknown"),
        )
        return EXIT_OK

    def cmd_remote_use(self, args):
        try:
            result = self.remote_adapter.use_account(args.name, args.account)
        except RemoteError as error:
            raise _map_remote_error(error)
        self.emit(result, "Remote '%s' now uses account '%s'." % (result["name"], result["account"]))
        return EXIT_OK

    def cmd_remote_list(self, args):
        try:
            profiles = self.remote_adapter.list()
        except RemoteError as error:
            raise _map_remote_error(error)
        can_connect = is_admin(self.load_session() or {})
        profiles = [public_profile(p, can_connect=can_connect) for p in profiles]
        rows = [
            [
                profile["name"],
                profile["channel"],
                profile.get("workspace_url") or profile["display_target"],
                profile.get("account") or "",
                profile.get("root_id") or "-",
                profile.get("last_connected") or "-",
                profile["state"],
                profile["next_action"] or "-",
            ]
            for profile in profiles
        ]
        text = _table(
            ["NAME", "CHANNEL", "TARGET", "ACCOUNT", "ROOT ID", "LAST CONNECTED", "STATE", "NEXT"],
            rows,
        )
        self.emit({"profiles": profiles}, text if rows else "no remote profiles")
        return EXIT_OK

    def cmd_remote_show(self, args):
        name = _remote_name(args)
        try:
            profile = self.remote_adapter.get(name)
        except RemoteError as error:
            raise _map_remote_error(error)
        profile = self._public_remote(profile)
        lines = [
            "name: %s" % profile["name"],
            "channel: %s" % profile["channel"],
            "target: %s" % (profile.get("workspace_url") or profile["display_target"]),
            "account: %s" % (profile.get("account") or "-"),
            "state: %s" % profile["state"],
            "next: %s" % (profile["next_action"] or "-"),
            "root_id: %s" % (profile.get("root_id") or "-"),
            "version: %s" % (profile.get("version") or "-"),
            "created_at: %s" % (profile.get("created_at") or "-"),
            "created_by: %s" % (profile.get("created_by") or "-"),
            "last_connected: %s" % (profile.get("last_connected") or "-"),
        ]
        self.emit(profile, "\n".join(lines))
        return EXIT_OK

    def cmd_remote_remove(self, args):
        name = _remote_name(args)
        try:
            profile = self.remote_adapter.remove(name)
        except RemoteError as error:
            raise _map_remote_error(error)
        self.emit(
            {"removed": name, "profile": self._public_remote(profile)}, "Removed remote '%s'." % name
        )
        return EXIT_OK

    def cmd_remote_check(self, args):
        self.require_session()
        try:
            result = self.remote_adapter.check(args.name)
        except RemoteError as error:
            raise _map_remote_error(error) from error
        grant = "granted" if result["compute_granted"] else "not granted"
        self.emit(result, f"Signed in to {result['name']} ({result['root_id']}) as {result['account']}. "
                  f"Compute access: {grant}. Remote analysis submission unavailable. "
                  "Quota and cost unknown. No plan sent.")
        return EXIT_OK

    def cmd_remote_connect(self, args):
        name = _remote_name(args)
        try:
            profile = self.remote_adapter.connect(name)
        except RemoteError as error:
            raise _map_remote_error(error)
        text = "\n".join(
            [
                "Verified identity of remote '%s'" % name,
                "  root_id: %s" % profile["root_id"],
                "  version: %s" % (profile.get("version") or "-"),
                "  channel: %s" % profile["channel"],
                "  account: %s" % (profile.get("account") or "-"),
            ]
        )
        self.emit(self._public_remote(profile), text)
        return EXIT_OK

    def cmd_remote_deploy_assets(self, args):
        name = _remote_name(args)
        params = {}
        for key in ("library", "version", "fetched_dir", "mode"):
            value = getattr(args, key, None)
            if value is not None:
                params[key] = value
        for key in ("max_bytes", "budget_bytes"):
            value = getattr(args, key, None)
            if value is not None:
                params[key] = int(value)
        for key in ("force", "dry_run", "allow_unverified"):
            if getattr(args, key, False):
                params[key] = True
        try:
            result = self.remote_adapter.execute_named(
                name, "library.deploy_assets", params, timeout=3600
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        payload = {"action": "remote_assets_deploy", "remote": name}
        payload.update(result)
        installed = len(result.get("installed") or [])
        skipped = len(result.get("skipped") or [])
        text = "remote '%s': deployed %d assets (%d skipped)" % (
            name,
            installed,
            skipped,
        )
        self.emit(payload, text)
        return EXIT_OK



    def cmd_remote_inventory(self, args):
        name = _remote_name(args)
        try:
            result = self.remote_adapter.execute_named(
                name, "root.inventory", {}, timeout=120
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        payload = {"action": "remote_inventory", "remote": name}
        payload.update(result)
        self.emit(
            payload,
            "remote '%s': %d libraries, %d slots, %d capsules"
            % (
                name,
                len(result.get("libraries") or []),
                len(result.get("slots") or []),
                len(result.get("capsules") or []),
            ),
        )
        return EXIT_OK

    def cmd_remote_install(self, args):
        name = _remote_name(args)
        source = Path(args.file_path).expanduser()
        try:
            content = source.read_bytes()
        except OSError as error:
            raise CLIError("file_unreadable", str(error), EXIT_USAGE) from None
        method = "library.install" if args.kind == "library" else "slot.install"
        params = {
            "filename": source.name,
            "content_base64": base64.b64encode(content).decode("ascii"),
            "replace": bool(args.replace),
        }
        try:
            result = self.remote_adapter.execute_named(name, method, params, timeout=600)
        except RemoteError as error:
            raise _map_remote_error(error)
        payload = {"action": "remote_package_install", "remote": name, "kind": args.kind}
        payload.update(result)
        self.emit(
            payload,
            "remote '%s': installed %s %s"
            % (name, result.get("name") or "", result.get("version") or ""),
        )
        return EXIT_OK

    def _local_delegation_identity(self):
        account = self.session_username() or "owner"
        try:
            root_id = self.remote_adapter.local_root_id()
        except Exception:
            root_id = ""
        return str(account), str(root_id or "")

    def cmd_remote_build_capsule(self, args):
        name = _remote_name(args)
        from .graphs import store as graph_store

        try:
            graph = graph_store.load_graph(self.data, args.graph)
        except Exception as error:
            raise CLIError(
                getattr(error, "code", "graph_not_found"), str(error), EXIT_TARGET
            ) from error
        lock = None
        if args.lock:
            try:
                lock = json.loads(Path(args.lock).expanduser().read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                raise CLIError("lock_invalid", str(error), EXIT_USAGE) from None
        initiator, initiator_root_id = self._local_delegation_identity()
        delegation_id = "deleg_" + uuid.uuid4().hex
        params = {
            "graph": graph,
            "lock": lock,
            "_initiator": initiator,
            "_initiator_root_id": initiator_root_id,
            "_delegation_id": delegation_id,
        }
        try:
            result = self.remote_adapter.execute_named(name, "capsule.build", params, timeout=3600)
        except RemoteError as error:
            raise _map_remote_error(error)
        payload = {"action": "remote_capsule_build", "remote": name}
        payload.update({k: v for k, v in result.items() if k not in ("delegation",)})
        payload["local_sync"] = self._sync_remote_capsule(
            name,
            str(result.get("capsule_id") or ""),
            delegation_id=delegation_id,
            initiator=initiator,
            initiator_root_id=initiator_root_id,
        )
        self.emit(
            payload,
            "remote '%s': built capsule %s"
            % (name, result.get("capsule_id") or ""),
        )
        return EXIT_OK

    def _sync_remote_capsule(
        self, name, capsule_id, *, delegation_id, initiator, initiator_root_id
    ):
        """Store this root's native record and link it to the executor's record."""
        from .capsules import build as capsule_build, provenance
        try:
            result = self.remote_adapter.execute_named(
                name, "capsule.document", {"capsule_id": capsule_id}, timeout=120
            )
            document = result.get("capsule") if isinstance(result, dict) else None
            if not isinstance(document, dict):
                return {"synced": False, "error": "remote capsule document unavailable"}
            # Keep the immutable document and content address unchanged.  Its
            # created_by is the root-qualified initiator, not the executor.
            record = capsule_build.import_capsule(self.data, document)
            relation = (result.get("delegation") if isinstance(result, dict) else None) or {}
            executor = relation.get("executor") if isinstance(relation.get("executor"), dict) else {}
            local_relation = provenance.record_delegation(
                self.data,
                "capsule",
                record["capsule_id"],
                delegation_id=delegation_id,
                initiator=initiator,
                initiator_root_id=initiator_root_id,
                executor=str(executor.get("account") or name),
                executor_root_id=executor.get("root_id"),
                revision=document.get("revision"),
                receipt=relation.get("receipt"),
                source_id=str(document.get("capsule_id") or capsule_id),
            )
            return {
                "synced": True,
                "local_capsule_id": record["capsule_id"],
                "delegation_id": delegation_id,
                "provenance": local_relation,
                "remote": name,
            }
        except Exception as error:
            return {"synced": False, "error": str(error)}

    def _sync_remote_run(
        self, name, result, *, delegation_id, initiator, initiator_root_id
    ):
        """Keep this root's native run, receipt and result linked to the executor's run."""
        from . import run_service
        from .capsules import provenance

        try:
            if not isinstance(result, dict):
                return {"synced": False, "error": "remote run record unavailable"}
            run_id = run_service.validate_run_id(result.get("run_id"))
            relation = result.get("delegation") if isinstance(result.get("delegation"), dict) else {}
            executor = relation.get("executor") if isinstance(relation.get("executor"), dict) else {}
            initiator_ref = {"root_id": initiator_root_id, "account": initiator}
            executor_ref = {
                "root_id": str(executor.get("root_id") or relation.get("executor_root_id") or ""),
                "account": str(executor.get("account") or name),
            }
            # Each root seals its own receipt. Never copy the executor's receipt id
            # into this root's native ledger: it names an object on another root.
            record = {
                key: value
                for key, value in result.items()
                if key not in ("delegation", "receipt_id", "receipt", "delegation_id", "correlation_id", "requester", "initiator", "executor", "owner")
            }
            record["run_id"] = run_id
            record["actor"] = initiator
            record["owner"] = initiator
            record["delegation_id"] = delegation_id
            record["correlation_id"] = delegation_id
            record["requester"] = initiator_ref
            record["initiator"] = initiator_ref
            record["executor"] = executor_ref
            directory = run_service.run_dir(self.data, run_id)
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "artifacts").mkdir(parents=True, exist_ok=True)
            path = directory / "run.json"
            if path.exists():
                existing = run_service._read_json(path)
                if not isinstance(existing, dict) or existing.get("capsule_id") != record.get("capsule_id"):
                    return {"synced": False, "error": "run id conflict in local ledger"}
            receipt_id = run_service.mint_delegated_receipt(self.data, record)
            if not receipt_id:
                return {"synced": False, "error": "native receipt could not be sealed"}
            def link(kind, item_id):
                return provenance.record_delegation(
                    self.data,
                    kind,
                    item_id,
                    delegation_id=delegation_id,
                    initiator=initiator,
                    initiator_root_id=initiator_root_id,
                    executor=executor_ref["account"],
                    executor_root_id=executor_ref["root_id"],
                    receipt=receipt_id,
                    source_id=item_id,
                )
            local_relation = link("run", run_id)
            link("receipt", receipt_id)
            link("result", run_id)
            record["delegation"] = local_relation
            record["initiator"] = local_relation.get("initiator")
            record["executor"] = local_relation.get("executor")
            run_service._write_json(path, record)
            return {
                "synced": True,
                "local_run_id": run_id,
                "receipt_id": receipt_id,
                "delegation_id": delegation_id,
                "provenance": local_relation,
                "remote": name,
            }
        except Exception as error:
            return {"synced": False, "error": str(error)}

    def cmd_remote_remove_capsule(self, args):
        name = _remote_name(args)
        try:
            result = self.remote_adapter.execute_named(
                name, "capsule.remove", {"capsule": args.capsule}, timeout=120
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        payload = {"action": "remote_capsule_remove", "remote": name}
        payload.update(result)
        self.emit(
            payload,
            "remote '%s': removed capsule %s"
            % (name, result.get("capsule_id") or args.capsule),
        )
        return EXIT_OK

    def cmd_remote_uninstall_slot(self, args):
        name = _remote_name(args)
        try:
            result = self.remote_adapter.execute_named(
                name,
                "slot.uninstall",
                {"slot": args.slot, "version": args.version},
                timeout=120,
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        payload = {"action": "remote_slot_uninstall", "remote": name, "kind": "slot"}
        payload.update(result)
        self.emit(
            payload,
            "remote '%s': uninstalled slot %s %s"
            % (name, result.get("name") or args.slot, result.get("version") or args.version),
        )
        return EXIT_OK

    def cmd_remote_uninstall_library(self, args):
        name = _remote_name(args)
        try:
            result = self.remote_adapter.execute_named(
                name,
                "library.uninstall",
                {"library": args.library, "version": args.version},
                timeout=120,
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        payload = {"action": "remote_library_uninstall", "remote": name, "kind": "library"}
        payload.update(result)
        self.emit(
            payload,
            "remote '%s': uninstalled library %s %s"
            % (name, result.get("name") or args.library, result.get("version") or args.version),
        )
        return EXIT_OK

    def cmd_remote_run(self, args):
        from . import operation_log

        name = _remote_name(args)
        if not isinstance(args.capsule, str) or not args.capsule.strip():
            raise CLIError("usage_error", "remote run needs a capsule id", EXIT_USAGE)
        capsule_ref = args.capsule.strip()
        session, account = self.require_session()
        initiator = session["username"]
        try:
            initiator_root_id = self.remote_adapter.local_root_id()
        except RemoteError as error:
            raise _map_remote_error(error) from error
        if not initiator_root_id:
            raise CLIError("root_identity_missing", "cannot identify this workspace", EXIT_TARGET)
        delegation_id = "deleg_" + uuid.uuid4().hex
        log = operation_log.new_log(
            delegation_id=delegation_id,
            command="run.start",
            capsule_id=capsule_ref,
            origin_root_id=initiator_root_id,
            origin_account=initiator,
        )

        def remember(kind, detail=None):
            nonlocal log
            log = operation_log.append_event(
                self.data,
                log["receipt_id"],
                root_id=initiator_root_id,
                account=initiator,
                kind=kind,
                detail=detail or {},
            )
            return log

        def detailed(details=None):
            if isinstance(details, dict):
                merged = dict(details)
            elif details is None:
                merged = {}
            else:
                merged = {"detail": details}
            merged["operation_log"] = log
            return merged

        try:
            operation_log.save_new(self.data, log)
        except operation_log.OperationLogError as error:
            raise CLIError(error.code, str(error), EXIT_USAGE, {"operation_log": log}) from error
        remember("initiator.preflight.started", {"target": name, "capsule_id": capsule_ref})
        if getattr(args, "asset_plan", None):
            remember(
                "initiator.preflight.failed",
                {"check": "asset_plan", "code": "remote_asset_plan_unsupported"},
            )
            raise CLIError(
                "remote_asset_plan_unsupported",
                "an initiating root cannot select or transmit an asset plan for a remote run",
                EXIT_USAGE,
                detailed(),
            )
        from .capsules.build import load_capsule
        try:
            local_capsule = load_capsule(self.data, capsule_ref)
        except Exception as error:
            code = str(getattr(error, "code", "capsule_invalid"))
            message = str(getattr(error, "message", "") or error)
            remember("initiator.preflight.failed", {"check": "local_capsule", "code": code})
            raise CLIError(code, message, EXIT_USAGE, detailed()) from error
        from .root_modules import _owner_value, _visible_owner
        ctx = {"data": self.data, "account": initiator, "root_id": initiator_root_id,
               "role": account["role"]}
        if not _visible_owner(_owner_value(local_capsule.get("created_by"), ctx), ctx):
            remember("initiator.preflight.failed", {"check": "local_capsule", "code": "permission_denied"})
            raise CLIError("permission_denied", "cannot delegate this capsule", EXIT_AUTH, detailed())
        remember("initiator.preflight.succeeded", {"check": "local_capsule", "capsule_id": capsule_ref})
        remember("initiator.preflight.completed", {"target": name, "capsule_id": capsule_ref})
        params = {
            "capsule": capsule_ref,
            "capsule_document": local_capsule["document"],
            "_initiator": initiator,
            "_initiator_root_id": initiator_root_id,
            "_delegation_id": delegation_id,
            "operation_log": log,
        }
        if args.compute_node:
            params["compute_node"] = args.compute_node
        try:
            result = self.remote_adapter.execute_named(
                name, "run.start", params, timeout=3600,
                expected_root_id=args.expected_root_id, expected_account=args.expected_account,
            )
        except RemoteError as error:
            mapped = _map_remote_error(error)
            candidate = mapped.details.get("operation_log") if isinstance(mapped.details, dict) else None
            if candidate is not None:
                try:
                    log = operation_log.accept_extension(
                        self.data,
                        candidate,
                        receipt_id=log["receipt_id"],
                        delegation_id=delegation_id,
                        strict=True,
                    )
                except operation_log.OperationLogError as invalid:
                    raise CLIError(
                        invalid.code,
                        str(invalid),
                        EXIT_TARGET,
                        detailed({"remote_code": mapped.code}),
                    ) from error
            raise CLIError(mapped.code, mapped.message, mapped.exit_code, detailed(mapped.details)) from error
        remote_log = result.get("operation_log")
        if not isinstance(remote_log, Mapping):
            raise CLIError(
                "operation_log_missing",
                "the remote run result did not include its operation log",
                EXIT_TARGET,
                detailed({"target": name}),
            )
        try:
            log = operation_log.accept_extension(
                self.data,
                remote_log,
                receipt_id=log["receipt_id"],
                delegation_id=delegation_id,
                strict=True,
            )
        except operation_log.OperationLogError as invalid:
            raise CLIError(invalid.code, str(invalid), EXIT_TARGET, detailed({"target": name})) from None
        remember(
            "initiator.result_received",
            {
                "target": name,
                "run_id": str(result.get("run_id") or ""),
                "status": str(result.get("status") or ""),
            },
        )
        payload = {"action": "remote_run", "remote": name}
        payload.update({k: v for k, v in result.items() if k not in ("delegation",)})
        # The initiating root already owns its original capsule.  A remote run
        # uploads a transient execution copy; there is nothing to "pull back"
        # and no remote management RPC is needed after the run.
        payload["local_sync"] = {
            "synced": False,
            "reason": "initiating_root_original",
            "delegation_id": delegation_id,
        }
        payload["local_run_sync"] = {
            "synced": False,
            "reason": "run_only_transport",
            "delegation_id": delegation_id,
            "initiator": initiator,
            "initiator_root_id": initiator_root_id,
            "executor_root_id": str(result.get("executor_root_id") or "") or None,
        }
        payload["operation_log"] = log
        self.emit(
            payload,
            "remote '%s': run %s %s"
            % (name, result.get("run_id") or "", result.get("status") or ""),
        )
        return EXIT_OK

    def cmd_remote_deploy_plan(self, args):
        name = _remote_name(args)
        try:
            plan = json.loads(Path(args.plan).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise CLIError("plan_unreadable", str(error), EXIT_USAGE) from None
        params = {"plan": plan}
        if args.fetched_dir:
            params["fetched_dir"] = args.fetched_dir
        if args.mode:
            params["mode"] = args.mode
        if args.force:
            params["force"] = True
        if args.allow_unverified:
            params["allow_unverified"] = True
        for key in ("max_bytes", "budget_bytes"):
            value = getattr(args, key, None)
            if value is not None:
                params[key] = int(value)
        try:
            result = self.remote_adapter.execute_named(
                name, "asset.deploy_plan", params, timeout=3600
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        payload = {"action": "remote_assets_deploy", "remote": name}
        payload.update(result)
        self.emit(payload, "remote '%s': deployed asset plan" % name)
        return EXIT_OK

    def cmd_analysis(self, args):
        from .analysis import AnalysisError, Workspace, discover, read_csv_stream

        _, account = self.require_session()
        verb = args.analysis_command
        try:
            workspace = Workspace(self.data, account)
            fields = {field: getattr(args, field) for field in _ANALYSIS_ARGS[verb]}
            if getattr(args, "graph_stdin", False) or getattr(args, "inputs_stdin", False):
                from .analysis import _MAX_GRAPH, _MAX_INPUT

                field, limit = ("graph", _MAX_GRAPH) if verb == "save" else ("inputs", _MAX_INPUT)
                try:
                    raw = getattr(self.stdin, "buffer", self.stdin).read(limit + 1)
                    data = raw.encode("utf-8") if isinstance(raw, str) else raw
                    if len(data) > limit:
                        raise AnalysisError("invalid_" + field, f"JSON exceeds {limit} bytes")
                    # Strip only a leading JSON BOM, preserving BOMs and CRLF inside CSV values.
                    fields[field] = data.decode("utf-8-sig")
                except (OSError, ValueError) as error:
                    raise AnalysisError("invalid_" + field, f"Cannot read UTF-8 {field} JSON from stdin") from error
            elif getattr(args, "csv_stdin", False):
                csv = read_csv_stream(self.stdin)
                if verb == "group":
                    fields["csv"] = csv
                else:
                    fields["inputs"] = json.dumps({"csv": csv}, ensure_ascii=False, separators=(",", ":"))
            if verb in ("submit", "jobs", "status", "cancel"):
                from .analysis_queue import LocalQueue

                payload = getattr(LocalQueue(self.accounts, account), verb)(**fields)
            elif verb == "review":
                # Verify ownership and frozen bytes locally before contacting the selected peer.
                payload = workspace.preview(args.capsule)
                access = self.remote_adapter.check(args.target, expected_root_id=args.expected_root_id,
                                                   expected_account=args.expected_account)
                payload.update(target={key: access[key] for key in ("name", "root_id", "account")},
                               signed_in=access["signed_in"], compute_granted=access["compute_granted"],
                               analysis_submission=access["analysis_submission"], quota=access["quota"],
                               cost=access["cost"], sent=access["plan_sent"])
            else:
                payload = discover(**fields) if verb == "discover" else getattr(workspace, verb)(**fields)
        except RemoteError as error:
            raise _map_remote_error(error) from error
        except AnalysisError as error:
            raise CLIError(error.code, str(error), details=error.details) from error
        except OSError as error:
            raise CLIError("analysis_io_error", "Cannot read or write local analysis storage") from error
        self.emit(payload, text=_json_text(payload))
        return EXIT_OK

    def cmd_root_targets(self, args):
        from .analysis import table_library
        from .root_inventory import inventory

        session = self.load_session()
        role = (session or {}).get("role") or "anonymous"
        account = (session or {}).get("username") or ""
        try:
            root_id = self.remote_adapter.local_root_id()
        except RemoteError:
            root_id = ""
        try:
            local_doc = inventory(self.data, account=account, role=role, root_id=root_id)
        except Exception as error:
            local_doc = {
                "libraries": [],
                "capsules": [],
                "error": str(error),
            }
        local = {
            "target": "local",
            "name": "local",
            "label": "This workspace",
            "state": "local",
            "selectable": True,
            "next_action": "run.run",
            "local": True,
            "channel": "local",
            "account": account,
            "role": role,
            "admin": role in ("owner", "admin"),
            "ok": True,
            "version": str(__version__),
        }
        local["root_id"] = root_id
        local.update(local_doc)
        if not account or not local["root_id"] or local.get("error"):
            local.update(ok=False, selectable=False, next_action=None,
                         state="sign_in_required" if not account else "unavailable")
        else:
            local["table_library"] = table_library()
            if not local.get("capsules"):
                local["next_action"] = "graph.list" if local.get("libraries") else "analysis.discover"
        rows = [local]
        try:
            profiles = self.remote_adapter.list()
        except RemoteError as error:
            profiles = []
            local["profile_error"] = str(error)
        for profile in profiles:
            row = public_profile(profile, can_connect=local["admin"])
            # Only nested target rows use ok as a selection hint. At the command
            # boundary MCP interprets ok=false as a tool failure.
            row.update(target=row["name"], label=row["name"], local=False,
                       admin=False, ok=row["selectable"])
            rows.append(row)
        payload = {"schema": "root-targets/1", "targets": rows}
        lines = []
        for row in rows:
            if row.get("workspace_url"):
                lines.append("%s: open %s in your browser (separate sign-in, no delegation)"
                             % (row["target"], row["workspace_url"]))
            elif not row.get("local"):
                lines.append(
                    "%s (%s): %s; account: %s; next: %s"
                    % (row["target"], row["channel"], row["state"],
                       row["account"] or "-", row["next_action"] or "-")
                )
            else:
                lines.append(
                    "local: this workspace (%s); account: %s; %d workspace libraries, %d capsules; "
                    "CSV library: %s; next: %s"
                    % (row["state"], row["account"] or "-", len(row.get("libraries") or []),
                       len(row.get("capsules") or []), row.get("table_library", {}).get("state", "-"),
                       row["next_action"] or "-")
                )
        self.emit(payload, "\n".join(lines))
        return EXIT_OK

    # -- remote execution endpoint -----------------------------------
    def cmd_remote_exec(self, args):
        """Answer one JSON request from another root on stdin.

        The transport treats this endpoint as machine-only: it always prints
        one ``{"ok": ...}`` document and exits 0, so a caller can tell a
        protocol answer from a broken transport.
        """

        try:
            request = json.load(self.stdin)
        except ValueError as error:
            answer = {
                "ok": False,
                "error": {
                    "code": "invalid_request",
                    "message": "stdin is not JSON: %s" % error,
                    "exit_code": EXIT_USAGE,
                },
            }
        else:
            if not isinstance(request, dict):
                answer = {
                    "ok": False,
                    "error": {
                        "code": "invalid_request",
                        "message": "request must be a JSON object",
                        "exit_code": EXIT_USAGE,
                    },
                }
            else:
                method = request.get("method")
                params = request.get("params")
                if params is None:
                    params = {}
                try:
                    result = self._remote_dispatch(method, params)
                except (CLIError, RemoteError, MailboxError) as error:
                    error_doc = {
                        "code": getattr(error, "code", "remote_error"),
                        "message": getattr(error, "message", "")
                        or str(error),
                        "exit_code": getattr(
                            error, "exit_code", EXIT_TARGET
                        ),
                    }
                    details = getattr(error, "details", None)
                    if details is not None:
                        error_doc["details"] = details
                    answer = {"ok": False, "error": error_doc}
                except BaseException as error:  # noqa: BLE001 - answer, no traceback
                    answer = {
                        "ok": False,
                        "error": {
                            "code": "remote_internal_error",
                            "message": "%s: %s" % (type(error).__name__, error),
                            "exit_code": EXIT_TARGET,
                        },
                    }
                else:
                    answer = {"ok": True, "result": result}
        self._print(_json_text(answer))
        return EXIT_OK

    def _remote_dispatch(self, method, params):
        """Serve the run-only cross-root protocol.

        A remote peer is a compute executor, never an administration surface.
        Management RPCs (inventory, asset plans, libraries, slots, graphs and
        capsule pools) are intentionally absent even for an administrator of
        the receiving root.  The root-local CLI/Studio still uses those local
        commands directly; only the cross-root transport is restricted here.
        """
        if not isinstance(method, str) or not method:
            raise CLIError(
                "invalid_request", "method must be a non-empty string", EXIT_USAGE
            )
        if not isinstance(params, dict):
            raise CLIError(
                "invalid_request", "params must be a JSON object", EXIT_USAGE
            )
        handlers = {
            "root.info": self._remote_root_info,
            "auth.login": self._remote_auth_login,
            "compute.access": self._remote_compute_access,
            "run.start": self._remote_run_start,
            "task.progress": self._remote_task_progress,
        }
        handler = handlers.get(method)
        if handler is None:
            raise CLIError(
                "remote_method_forbidden",
                "cross-root transport only accepts capsule run requests: %r" % method,
                EXIT_AUTH,
                {"method": method},
            )
        if method == "run.start":
            return self._remote_tracked_task(
                "run.start", "capsule-run", handler, params, progress=True
            )
        return handler(params)

    def _delegated_actor(self, params):
        """Resolve the logical initiator for delegated remote work."""
        username, record = self._remote_session_account(params)
        role = str(record.get("role") or "")
        requested = params.get("_initiator")
        initiator = username
        if isinstance(requested, str) and requested.strip() and requested.strip() != username:
            if role not in ("owner", "admin"):
                raise CLIError(
                    "permission_denied",
                    "only an administrator of this root may delegate for another account",
                    EXIT_AUTH,
                )
            initiator = requested.strip()
        root_value = params.get("_initiator_root_id")
        initiator_root_id = root_value.strip() if isinstance(root_value, str) else ""
        if not initiator_root_id:
            try:
                initiator_root_id = str(self.remote_adapter.local_root_id() or "")
            except Exception:
                initiator_root_id = ""
        delegation_id = params.get("_delegation_id")
        if not isinstance(delegation_id, str) or not delegation_id.strip():
            delegation_id = "deleg_" + uuid.uuid4().hex
        return username, record, initiator, initiator_root_id, delegation_id

    def _remote_tracked_task(self, method, kind, handler, params, *, progress=False):
        from . import command_tasks

        username, _record, initiator, _initiator_root_id, _delegation_id = self._delegated_actor(params)
        correlation = params.get("_client_task_id")
        if not isinstance(correlation, str) or not command_tasks._ID.match(correlation):
            correlation = ""
        task = command_tasks.create(
            self.data, command=method, kind=kind, target="local", account=initiator,
            correlation=correlation,
        )
        task_id = task["task_id"]
        command_tasks.update(self.data, task_id, state="running")
        command_tasks.add_step(
            self.data, task_id, key="execute", label="在目标根执行命令", detail=method
        )
        callback = None
        if progress:
            def callback(event):
                command_tasks.progress_event(self.data, task_id, event)
                if isinstance(event, dict) and isinstance(event.get("operation_log"), dict):
                    command_tasks.update(self.data, task_id, operation_log=event["operation_log"])
        try:
            result = handler(params, progress=callback) if progress else handler(params)
        except Exception as error:
            details = getattr(error, "details", None)
            snapshot = details.get("operation_log") if isinstance(details, dict) else None
            fields = {
                "state": "failed",
                "error": {
                    "code": str(getattr(error, "code", "remote_task_failed")),
                    "message": str(getattr(error, "message", "") or error),
                },
            }
            if isinstance(snapshot, dict):
                fields["operation_log"] = snapshot
            command_tasks.update(self.data, task_id, **fields)
            raise
        document = command_tasks.read(self.data, task_id) or {}
        execute_step = next((step for step in document.get("steps", []) if step.get("key") == "execute"), None)
        if execute_step and execute_step.get("status") == "running":
            command_tasks.finish_step(self.data, task_id, int(execute_step["index"]), status="succeeded", detail=method)
        command_tasks.update(self.data, task_id, state="succeeded", result=result)
        return result

    def _remote_task_progress(self, params):
        from . import command_tasks

        username, _record = self._remote_session_account(params)
        kind = params.get("kind")
        rows = command_tasks.list_tasks(
            self.data,
            limit=50,
            account=username,
            kind=kind if isinstance(kind, str) and kind else None,
        )
        correlation = params.get("_client_task_id")
        if isinstance(correlation, str) and command_tasks._ID.match(correlation):
            rows = [row for row in rows if row.get("correlation") == correlation]
        payload = {
            "task": command_tasks.public(rows[0]) if rows else None,
            "tasks": [command_tasks.public(row) for row in rows[:5]],
            "operation_log": rows[0].get("operation_log") if rows else None,
        }
        return payload

    def _remote_auth_login(self, params):
        account = params.get("account")
        password = params.get("password")
        if not isinstance(account, str) or not account.strip():
            raise CLIError("bad_request", "auth.login needs an account", EXIT_USAGE)
        if not isinstance(password, str) or not password:
            raise CLIError("bad_request", "auth.login needs a password", EXIT_USAGE)
        try:
            result = self.accounts.login_remote(account.strip(), password)
        except AccountsError as error:
            raise CLIError(error.code, str(error), EXIT_AUTH) from None
        return {
            "session_token": result["session_token"],
            "account": result["account"],
            "expires_at": result["expires_at"],
        }

    def _remote_compute_access(self, params):
        from .root_state import root_fingerprint

        if set(params) - {"remote_session"}:
            raise CLIError("invalid_request", "Only the current sign-in can be checked", EXIT_USAGE)
        try:
            token = params.get("remote_session")
            user = self.accounts.verify_remote_session(token)["sub"]
            root_id = root_fingerprint(self.root)
            if not root_id:
                raise CLIError("root_identity_unavailable", "Cannot verify this root", EXIT_STATE)
            granted = self.accounts.compute_binding(user, root_id) is not None
            if self.accounts.verify_remote_session(token)["sub"] != user:
                raise CLIError("remote_session_invalid", "Account changed", EXIT_AUTH)
        except AccountsError as error:
            raise CLIError(error.code, "Cannot verify access", EXIT_AUTH) from None
        return {"root_id": root_id, "account": user, "compute_granted": granted,
                "analysis_submission": False}

    def _remote_root_info(self, params):
        try:
            root_id = self.remote_adapter.local_root_id()
        except RemoteError as error:
            raise _map_remote_error(error)
        return {"root_id": root_id, "version": str(__version__)}

    def _remote_mailbox_put(self, params):
        module = params.get("module")
        version = params.get("version")
        kind = params.get("kind") or params.get("plan_type") or "run"
        payload = params.get("payload")
        origin = params.get("origin")
        if not isinstance(origin, dict):
            raise CLIError(
                "bad_request",
                "mailbox.put requires an origin object from the client root",
                EXIT_USAGE,
            )
        if not isinstance(payload, dict):
            raise CLIError(
                "invalid_payload", "payload must be a JSON object", EXIT_USAGE
            )
        if (
            not isinstance(module, str)
            or not module
            or not isinstance(version, str)
            or not version
        ):
            raise CLIError(
                "invalid_plan", "module and version are required", EXIT_USAGE
            )
        if not isinstance(kind, str) or not kind:
            kind = "run"
        account_name = origin.get("account")
        client_root_id = origin.get("root_id")
        session_token = params.get("remote_session")
        try:
            session = self.accounts.verify_remote_session(session_token)
        except AccountsError as error:
            raise CLIError(
                error.code,
                str(error),
                EXIT_AUTH,
            ) from None
        if session.get("sub") != account_name:
            raise CLIError(
                "remote_session_mismatch",
                "remote session does not belong to account %r" % (account_name,),
                EXIT_AUTH,
            )
        capsule_id = params.get("capsule_id")
        if not isinstance(capsule_id, str) or not capsule_id.strip():
            capsule_id = payload.get("capsule_id")
        if not isinstance(capsule_id, str) or not capsule_id.strip():
            capsule_id = None
        else:
            capsule_id = capsule_id.strip()
        record = None
        for candidate in self.accounts.list():
            if candidate.get("username") == account_name:
                record = candidate
                break
        if record is None:
            raise CLIError(
                "unknown_account", "no such account: %r" % (account_name,), EXIT_TARGET
            )
        if str(record.get("status") or "") != "active":
            raise CLIError(
                "account_inactive",
                "account %r is not active" % (account_name,),
                EXIT_TARGET,
            )
        origin_extra = {"account": account_name, "root_id": client_root_id}
        if capsule_id:
            origin_extra["capsule_id"] = capsule_id
        try:
            envelope = self.mailbox.submit(
                module,
                version,
                kind,
                payload,
                actor={"account": account_name, "role": record.get("role")},
                channel="remote",
                remote=str(origin.get("remote") or ""),
                origin_extra=origin_extra,
            )
        except MailboxError as error:
            raise _map_mailbox_error(error)
        return {
            "plan_id": envelope.get("plan_id"),
            "module": envelope.get("module"),
            "module_version": envelope.get("module_version"),
            "kind": envelope.get("plan_type"),
            "actor": envelope.get("actor"),
            "origin": envelope.get("origin"),
            "submitted_at": envelope.get("submitted_at"),
            "payload_sha256": envelope.get("payload_sha256"),
        }

    def _remote_receipt_get(self, params):
        receipt_id = params.get("receipt_id") or params.get("id")
        if isinstance(receipt_id, str) and receipt_id:
            record = self.mailbox.receipt(receipt_id)
            if record is None:
                raise CLIError(
                    "receipt_unknown", "no such receipt: " + receipt_id, EXIT_TARGET
                )
            return record
        plan_id = params.get("plan_id")
        if isinstance(plan_id, str) and plan_id:
            matches = [
                receipt
                for receipt in self.mailbox.receipts()
                if receipt.get("plan_id") == plan_id
            ]
            if not matches:
                raise CLIError(
                    "receipt_unknown",
                    "no receipt for plan " + plan_id,
                    EXIT_TARGET,
                )
            matches.sort(key=lambda item: str(item.get("created_at", "")))
            return matches[-1]
        raise CLIError(
            "invalid_request", "receipt.get needs receipt_id or plan_id", EXIT_USAGE
        )

    def _remote_module_list(self, params):
        modules, source = load_module_catalog()
        return {"modules": modules, "source": source}

    def _remote_session_account(self, params, *, admin=False):
        try:
            session = self.accounts.verify_remote_session(params.get("remote_session"))
        except AccountsError as error:
            raise CLIError(error.code, str(error), EXIT_AUTH) from None
        username = str(session.get("sub") or "")
        record = next(
            (item for item in self.accounts.list() if item.get("username") == username),
            None,
        )
        if record is None:
            raise CLIError("unknown_account", "no such account: %r" % (username,), EXIT_TARGET)
        if str(record.get("status") or "") != "active":
            raise CLIError(
                "account_inactive",
                "account %r is not active" % (username,),
                EXIT_TARGET,
            )
        if admin and record.get("role") not in ("owner", "admin"):
            raise CLIError(
                "permission_denied",
                "remote account %r may not run this operation" % (username,),
                EXIT_AUTH,
            )
        return username, record

    def _remote_inventory(self, params):
        from .root_inventory import inventory

        username, record = self._remote_session_account(params)
        document = inventory(
            Path(self.data), account=username, role=str(record.get("role") or "")
        )
        document["root_id"] = self.remote_adapter.local_root_id()
        document["version"] = str(__version__)
        document["account"] = record.get("username")
        document["role"] = record.get("role")
        document["admin"] = record.get("role") in ("owner", "admin")
        return document

    def _remote_library_install(self, params):
        username, record = self._remote_session_account(params, admin=True)
        from .libraries.installer import LibraryError, install_library
        import shutil

        folder = Path(self.data) / "package-uploads" / ("remote-" + uuid.uuid4().hex)
        try:
            blob = params.get("content_base64")
            if not isinstance(blob, str) or not blob:
                raise CLIError("invalid_request", "library.install needs content_base64", EXIT_USAGE)
            raw = base64.b64decode(blob, validate=True)
            filename = Path(str(params.get("filename") or "package.whl")).name or "package.whl"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / filename
            target.write_bytes(raw)
            return install_library(
                Path(self.data), target, replace=bool(params.get("replace"))
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except (ValueError, OSError) as error:
            raise CLIError("library_install_failed", str(error), EXIT_TARGET) from error
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _remote_slot_install(self, params):
        username, record = self._remote_session_account(params, admin=True)
        from .slots.manifest import SlotError
        from .slots.installer import install_slot
        import shutil

        folder = Path(self.data) / "package-uploads" / ("remote-" + uuid.uuid4().hex)
        try:
            blob = params.get("content_base64")
            if not isinstance(blob, str) or not blob:
                raise CLIError("invalid_request", "slot.install needs content_base64", EXIT_USAGE)
            raw = base64.b64decode(blob, validate=True)
            filename = Path(str(params.get("filename") or "package.opslot")).name or "package.opslot"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / filename
            target.write_bytes(raw)
            return install_slot(
                Path(self.data), target, replace=bool(params.get("replace"))
            )
        except SlotError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except (ValueError, OSError) as error:
            raise CLIError("slot_install_failed", str(error), EXIT_TARGET) from error
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _remote_slot_uninstall(self, params):
        _username, _record = self._remote_session_account(params, admin=True)
        from .slots.manifest import SlotError
        from .slots.installer import list_slots, uninstall_slot

        slot = params.get("slot")
        version = params.get("version")
        if not isinstance(slot, str) or not slot.strip():
            raise CLIError(
                "invalid_request", "slot.uninstall needs a slot name", EXIT_USAGE
            )
        if not isinstance(version, str) or not version.strip():
            raise CLIError(
                "invalid_request", "slot.uninstall needs a version", EXIT_USAGE
            )
        slot = slot.strip()
        version = version.strip()
        root = Path(self.data)
        try:
            result = uninstall_slot(root, slot, version)
        except SlotError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("slot_uninstall_failed", str(error), EXIT_TARGET) from error
        still_present = any(
            row.get("name") == slot and row.get("version") == version
            for row in list_slots(root)
        )
        if still_present:
            raise CLIError(
                "slot_uninstall_unverified",
                "slot %s %s is still installed after removal" % (slot, version),
                EXIT_TARGET,
            )
        result.update(
            {"ok": True, "kind": "slot", "deleted": True, "verified_absent": True}
        )
        return result

    def _remote_library_uninstall(self, params):
        _username, _record = self._remote_session_account(params, admin=True)
        from .libraries.installer import LibraryError, list_libraries, uninstall_library

        library = params.get("library")
        version = params.get("version")
        if not isinstance(library, str) or not library.strip():
            raise CLIError(
                "invalid_request", "library.uninstall needs a library name", EXIT_USAGE
            )
        if not isinstance(version, str) or not version.strip():
            raise CLIError(
                "invalid_request", "library.uninstall needs a version", EXIT_USAGE
            )
        library = library.strip()
        version = version.strip()
        root = Path(self.data)
        try:
            result = uninstall_library(root, library, version)
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except (ValueError, OSError) as error:
            raise CLIError("library_uninstall_failed", str(error), EXIT_TARGET) from error
        still_present = any(
            row.get("name") == library and row.get("version") == version
            for row in list_libraries(root)
        )
        if still_present:
            raise CLIError(
                "library_uninstall_unverified",
                "library %s %s is still installed after removal" % (library, version),
                EXIT_TARGET,
            )
        result.update(
            {"ok": True, "kind": "library", "deleted": True, "verified_absent": True}
        )
        return result

    def _remote_capsule_build(self, params, progress=None):
        from .capsules import build as capsule_build
        from .capsules import provenance

        username, record, initiator, initiator_root_id, delegation_id = self._delegated_actor(params)
        executor_root_id = str(self.remote_adapter.local_root_id() or "")
        graph = params.get("graph")
        if not isinstance(graph, dict):
            raise CLIError("invalid_request", "capsule.build needs a graph document", EXIT_USAGE)
        if "slot" in params or "slots" in params:
            raise CLIError(
                "invalid_request",
                "slot requirements are declared by operator manifests and cannot be supplied by a caller",
                EXIT_USAGE,
            )
        try:
            document = capsule_build.build_capsule(
                Path(self.data),
                graph,
                lock=params.get("lock"),
                created_by={
                    "root_id": initiator_root_id or executor_root_id,
                    "account": initiator,
                },
                on_progress=progress,
            )
            # Both roots keep native records.  This neutral sidecar links the
            # initiator's capsule to the executor root that produced it.
            provenance.record_delegation(
                self.data,
                "capsule",
                document["capsule_id"],
                delegation_id=delegation_id,
                initiator=initiator,
                initiator_root_id=initiator_root_id or executor_root_id,
                executor=username,
                executor_root_id=executor_root_id,
                revision=document.get("revision"),
                source_id=str(document.get("capsule_id") or ""),
            )
            return document
        except CLIError:
            raise
        except Exception as error:
            raise CLIError(
                getattr(error, "code", "capsule_build_failed"), str(error), EXIT_TARGET
            ) from error

    def _remote_capsule_remove(self, params):
        from . import root_modules
        from .capsules import build as capsule_build

        username, record = self._remote_session_account(params)
        capsule_id = params.get("capsule")
        if not isinstance(capsule_id, str) or not capsule_id.strip():
            raise CLIError(
                "invalid_request", "capsule.remove needs a capsule id", EXIT_USAGE
            )
        capsule_id = capsule_id.strip()
        data = Path(self.data)
        try:
            document = capsule_build.load_capsule(data, capsule_id)
            ctx = {
                "data": data,
                "account": username,
                "role": str(record.get("role") or ""),
                "root_id": str(self.remote_adapter.local_root_id() or ""),
            }
            owner = root_modules._capsule_owner(ctx, capsule_id)
            if not root_modules._visible_owner(owner, ctx):
                raise CLIError(
                    "permission_denied",
                    "remote account %r may not remove capsule %s" % (username, capsule_id),
                    EXIT_AUTH,
                )
            result = capsule_build.remove_capsule(data, capsule_id)
            result["owner"] = str(owner) if owner is not None else None
            result["account"] = username
            return result
        except CLIError:
            raise
        except capsule_build.CapsuleError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("capsule_remove_failed", str(error), EXIT_TARGET) from error

    def _remote_run_start(self, params, progress=None):
        from . import operation_log, run_service
        from .capsules import provenance

        username, record, initiator, initiator_root_id, delegation_id = self._delegated_actor(params)
        executor_root_id = str(self.remote_adapter.local_root_id() or "")
        incoming = params.get("operation_log")
        if not isinstance(incoming, Mapping):
            raise CLIError(
                "operation_log_required",
                "run.start requires the initiating root's operation_log",
                EXIT_USAGE,
            )
        try:
            document = operation_log.validate(dict(incoming))
            if document.get("command") != "run.start":
                raise operation_log.OperationLogError(
                    "operation_log_identity_mismatch", "operation log command is not run.start"
                )
            if document.get("origin_account") != initiator:
                raise operation_log.OperationLogError(
                    "operation_log_identity_mismatch",
                    "operation log origin account does not match the delegated initiator",
                )
            if document.get("origin_root_id") != initiator_root_id:
                raise operation_log.OperationLogError(
                    "operation_log_identity_mismatch",
                    "operation log origin root does not match the delegated initiator",
                )
            requested_capsule = params.get("capsule")
            if (
                not isinstance(requested_capsule, str)
                or document.get("capsule_id") != requested_capsule.strip()
            ):
                raise operation_log.OperationLogError(
                    "operation_log_identity_mismatch",
                    "operation log capsule id does not match the requested capsule",
                )
            log = operation_log.accept_extension(
                self.data,
                document,
                receipt_id=document["receipt_id"],
                delegation_id=delegation_id,
                strict=True,
            )
        except operation_log.OperationLogError as error:
            raise CLIError(error.code, str(error), EXIT_USAGE) from error

        def record_event(kind, detail=None):
            nonlocal log
            log = operation_log.append_event(
                self.data,
                log["receipt_id"],
                root_id=executor_root_id,
                account=username,
                kind=kind,
                detail=detail or {},
            )
            return log

        def publish_snapshot():
            if progress is not None:
                try:
                    progress({"operation_log": log})
                except Exception:
                    pass

        def reject(code, message, exit_code=EXIT_USAGE, detail=None):
            record_event(
                "target.preflight.failed",
                {"code": code, "message": message[:500], **(detail or {})},
            )
            publish_snapshot()
            raise CLIError(code, message, exit_code, {"operation_log": log})

        record_event("target.preflight.started", {"account": username})
        capsule = params.get("capsule")
        if not isinstance(capsule, str) or not capsule.strip():
            reject("invalid_request", "run.start needs a capsule id")
        capsule = capsule.strip()
        uploaded = params.get("capsule_document")
        if not isinstance(uploaded, Mapping):
            reject(
                "capsule_required",
                "run.start requires a capsule_document supplied by the initiating root",
            )
        asset_plan = params.get("asset_plan")
        if asset_plan is not None and not isinstance(asset_plan, str):
            reject("invalid_request", "asset_plan must be a string")
        compute_node = params.get("compute_node")
        if compute_node is not None and not isinstance(compute_node, str):
            reject("invalid_request", "compute_node must be a string")
        if asset_plan not in (None, ""):
            reject(
                "remote_asset_plan_unsupported",
                "an initiating root cannot select or transmit an asset plan for a remote run",
            )
        record_event("target.request.accepted", {"capsule": capsule, "account": username})

        phase = "preflight"

        def on_progress(event):
            nonlocal phase
            if not isinstance(event, Mapping):
                return
            snapshot = dict(event)
            if snapshot.get("phase") == "run_start":
                if phase == "preflight":
                    record_event("target.preflight.succeeded", {"capsule": capsule, "account": username})
                phase = "run"
            detail = {
                key: snapshot[key]
                for key in ("phase", "status", "run_id", "index", "total", "id", "label", "version")
                if isinstance(snapshot.get(key), (str, int, float, bool))
            }
            record_event("target.progress", detail)
            if progress is not None:
                progress({**snapshot, "operation_log": log})

        try:
            result = run_service.start(
                Path(self.data),
                capsule,
                asset_plan=(asset_plan or None),
                target="local",
                actor=initiator,
                compute_node=(compute_node or None),
                on_progress=on_progress,
                uploaded_capsule=uploaded,
                delegation={
                    "delegation_id": delegation_id,
                    "requester": {"root_id": initiator_root_id or executor_root_id, "account": initiator},
                    "initiator": {"root_id": initiator_root_id or executor_root_id, "account": initiator},
                    "executor": {"root_id": executor_root_id, "account": username},
                },
            )
            relation = provenance.record_delegation(
                self.data,
                "run",
                result["run_id"],
                delegation_id=delegation_id,
                initiator=initiator,
                initiator_root_id=initiator_root_id or executor_root_id,
                executor=username,
                executor_root_id=executor_root_id,
                revision=None,
                receipt=result.get("receipt_id") or result.get("receipt"),
            )
            for related_kind, related_id in (("receipt", result.get("receipt_id")), ("result", result["run_id"])):
                if related_id:
                    provenance.record_delegation(
                        self.data,
                        related_kind,
                        str(related_id),
                        delegation_id=delegation_id,
                        initiator=initiator,
                        initiator_root_id=initiator_root_id or executor_root_id,
                        executor=username,
                        executor_root_id=executor_root_id,
                        receipt=result.get("receipt_id"),
                        source_id=str(related_id),
                    )
            result["delegation"] = relation
            result["initiator"] = relation["initiator"]
            result["executor"] = relation["executor"]
            run_file = run_service.run_dir(self.data, result["run_id"]) / "run.json"
            try:
                stored = json.loads(run_file.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    stored["delegation"] = relation
                    stored["initiator"] = relation["initiator"]
                    stored["executor"] = relation["executor"]
                    run_file.write_text(json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except (OSError, ValueError):
                pass
            record_event(
                "target.result",
                {
                    "run_id": str(result.get("run_id") or ""),
                    "status": str(result.get("status") or ""),
                    "receipt_id": str(result.get("receipt_id") or ""),
                },
            )
            result["operation_log"] = log
            publish_snapshot()
            return result
        except Exception as error:
            code = str(getattr(error, "code", "run_failed"))
            message = str(getattr(error, "message", "") or error)
            exit_code = getattr(error, "exit_code", EXIT_TARGET)
            if not isinstance(exit_code, int):
                exit_code = EXIT_TARGET
            kind = "target.preflight.failed" if phase == "preflight" else "target.run.failed"
            try:
                record_event(kind, {"code": code, "message": message[:500]})
                publish_snapshot()
            except Exception:
                pass
            details = {"operation_log": log}
            original_detail = getattr(error, "detail", None)
            if isinstance(original_detail, Mapping) and original_detail:
                details["detail"] = dict(original_detail)
            elif isinstance(getattr(error, "details", None), Mapping):
                details.update(dict(error.details))
                details["operation_log"] = log
            raise CLIError(code, message, exit_code, details) from error

    def _saved_asset_plan_file(self, plan_id):
        for directory in (Path(self.data) / "asset-plans", Path(self.data) / "plans"):
            if not directory.is_dir():
                continue
            for candidate in sorted(directory.glob("*.json")):
                try:
                    document = json.loads(candidate.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(document, dict) and document.get("plan_id") == plan_id:
                    return candidate
        return None

    def _remote_asset_plan_list(self, params):
        username, record = self._remote_session_account(params)
        from .assets import plan as asset_plan

        executor_root_id = str(self.remote_adapter.local_root_id() or "")
        plans = asset_plan.list_plans(Path(self.data))
        plans = [
            {**plan, **asset_plan.completeness(plan)}
            for plan in plans
            if _asset_plan_visible_to(plan, username, record.get("role"), root_id=executor_root_id)
        ]
        return {"plans": plans}

    def _remote_graph_list(self, params):
        from . import root_modules
        username, record = self._remote_session_account(params)
        ctx = {"data": Path(self.data), "account": username, "role": str(record.get("role") or ""), "root_id": str(self.remote_adapter.local_root_id() or "")}
        return root_modules._graph_list({}, ctx)

    def _remote_graph_show(self, params):
        from . import root_modules
        username, record = self._remote_session_account(params)
        payload = {"graph_id": params.get("graph_id") or params.get("graph")}
        if params.get("revision") is not None: payload["revision"] = params["revision"]
        ctx = {"data": Path(self.data), "account": username, "role": str(record.get("role") or ""), "root_id": str(self.remote_adapter.local_root_id() or "")}
        return root_modules._graph_show(payload, ctx)

    def _remote_capsule_rows(self, params, document=False):
        from . import root_modules
        from .capsules import build as capsule_build
        username, record = self._remote_session_account(params)
        ctx = {
            "data": Path(self.data),
            "account": username,
            "role": str(record.get("role") or ""),
            "root_id": str(self.remote_adapter.local_root_id() or ""),
        }
        admin = str(record.get("role") or "") in ("owner", "admin")
        if not document: return username, record, ctx, admin
        capsule_id = params.get("capsule_id") or params.get("capsule") or params.get("id")
        if not isinstance(capsule_id, str) or not capsule_id.strip():
            raise CLIError("invalid_request", "capsule.document needs a capsule id", EXIT_USAGE)
        try:
            record_doc = capsule_build.load_capsule(self.data, capsule_id.strip())
        except Exception as error:
            raise CLIError("capsule_not_found", str(error), EXIT_TARGET) from error
        doc = record_doc["document"]
        owner = root_modules._capsule_owner(ctx, capsule_id.strip())
        return username, record, ctx, admin, doc, owner

    def _remote_capsule_list(self, params):
        from . import root_modules
        username, record, ctx, admin = self._remote_capsule_rows(params)
        result = root_modules._capsule_list({}, ctx)
        rows=[]
        for row in result.get("capsules", []):
            item=dict(row)
            owner=item.get("owner") or item.get("created_by")
            item["owner"]=str(owner) if owner else None
            item["can_manage"]=admin or root_modules._visible_owner(owner, ctx)
            rows.append(item)
        result["capsules"]=rows; result["count"]=len(rows)
        return result

    def _remote_capsule_document(self, params):
        username, record, ctx, admin, doc, owner = self._remote_capsule_rows(params, document=True)
        from . import root_modules
        if not root_modules._visible_owner(owner, ctx):
            raise CLIError("permission_denied", "capsule belongs to another account", EXIT_AUTH)
        from .capsules import provenance
        delegation = provenance.load_delegation(self.data, "capsule", doc.get("capsule_id") or "")
        payload = {
            "capsule": doc,
            "capsule_id": doc.get("capsule_id"),
            "created_by": str(owner) if owner is not None else None,
            "owner": str(owner) if owner is not None else None,
        }
        if delegation:
            payload["delegation"] = delegation
        return payload

    def _remote_file_list(self, params):
        self._remote_session_account(params, admin=True)
        from .file_browse import FileBrowseError, list_directory

        path = params.get("path")
        if path is not None and not isinstance(path, str):
            raise CLIError("invalid_argument", "path must be a string", EXIT_USAGE)
        try:
            return list_directory(path or str(Path(self.data).parent))
        except FileBrowseError as error:
            raise CLIError(error.code, error.message, EXIT_TARGET) from None

    def _remote_asset_plan_save(self, params):
        username, record = self._remote_session_account(params)
        import stat
        from .assets import plan as asset_plan
        from .assets import resolver as asset_resolver

        original = params.get("plan")
        if not isinstance(original, dict):
            raise CLIError("invalid_argument", "plan must be an object", EXIT_USAGE)
        requested_id = str(original.get("plan_id") or "")
        target = self._saved_asset_plan_file(requested_id) if requested_id else None
        existing = None
        if target is not None:
            try:
                existing = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                existing = None
            if not isinstance(existing, dict):
                raise CLIError("asset_plan_not_found", "no saved asset plan with that id", EXIT_TARGET)
            if not _asset_plan_visible_to(
                existing, username, record.get("role"),
                root_id=str(self.remote_adapter.local_root_id() or ""),
            ):
                raise CLIError(
                    "permission_denied",
                    "an account may only edit its own asset plans",
                    EXIT_AUTH,
                )
        try:
            candidate = dict(original)
            if existing is not None:
                # Ownership and provenance are server-owned metadata.  Restore
                # them before finalizing because created_by and capsule_id are
                # covered by the plan digest; finalize_plan drops origin, so put
                # the stored origin back on the checked result afterwards.
                for key in ("created_by", "capsule_id", "origin", "created_at"):
                    if key in existing:
                        candidate[key] = existing[key]
                    else:
                        candidate.pop(key, None)
            else:
                # Uploading a new plan is allowed for every signed-in local
                # account.  The target root stamps its own owner, time and plan
                # identity; client-supplied creation metadata is never trusted.
                for key in ("plan_id", "created_at", "origin", "created_by"):
                    candidate.pop(key, None)
                candidate["created_by"] = {
                    "username": username,
                    "root_id": str(self.remote_adapter.local_root_id() or ""),
                }
            if existing is not None:
                # Saved library and resolver plans both keep their identity;
                # finalize_plan_edit records the new content digest.
                checked = asset_plan.finalize_plan_edit(
                    candidate, existing, data_root=Path(self.data)
                )
            elif asset_resolver.is_resolver_plan(original):
                checked = asset_plan.finalize_plan(
                    candidate,
                    created_at=(existing or {}).get("created_at"),
                    data_root=Path(self.data),
                )
            else:
                checked = asset_plan.finalize_plan(candidate)
            if existing is not None and existing.get("origin") is not None:
                checked["origin"] = existing["origin"]
        except Exception as error:
            code = str(getattr(error, "code", "") or "asset_plan_invalid")
            raise CLIError(code, str(error), EXIT_TARGET) from None
        try:
            payload_text = json.dumps(checked, ensure_ascii=False, indent=2) + "\n"
            is_resolver = asset_resolver.is_resolver_plan(checked)
            if existing is not None:
                destination = target
            else:
                folder = Path(self.data) / ("plans" if is_resolver else "asset-plans")
                folder.mkdir(parents=True, exist_ok=True)
                destination = folder / (str(checked["plan_id"]) + ".json")
            if existing is None and destination.exists():
                raise CLIError(
                    "asset_plan_exists",
                    "an asset plan with that id already exists",
                    EXIT_TARGET,
                )
            temporary = destination.with_name(
                "." + destination.name + "." + os.urandom(6).hex() + ".tmp"
            )
            temporary.write_text(payload_text, encoding="utf-8")
            os.chmod(temporary, stat.S_IREAD)
            if destination.exists():
                try:
                    os.chmod(destination, stat.S_IREAD | stat.S_IWRITE)
                except OSError:
                    pass
            os.replace(temporary, destination)
            from .assets.install import forget_readiness
            forget_readiness(Path(self.data), str(checked["plan_id"]))
        except CLIError:
            raise
        except OSError as error:
            raise CLIError("asset_plan_save_failed", str(error), EXIT_TARGET) from None
        return {"plan": checked}

    def _remote_asset_plan_delete(self, params):
        username, record = self._remote_session_account(params)
        import stat

        plan_id = str(params.get("plan_id") or "").strip()
        if not plan_id:
            raise CLIError("invalid_argument", "plan_id is required", EXIT_USAGE)
        removed = 0
        for directory in (Path(self.data) / "asset-plans", Path(self.data) / "plans"):
            if not directory.is_dir():
                continue
            for candidate in sorted(directory.glob("*.json")):
                try:
                    document = json.loads(candidate.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(document, dict) and document.get("plan_id") == plan_id:
                    if not _asset_plan_visible_to(
                        document, username, record.get("role"),
                        root_id=str(self.remote_adapter.local_root_id() or ""),
                    ):
                        raise CLIError(
                            "permission_denied",
                            "an account may only delete its own asset plans",
                            EXIT_AUTH,
                        )
                    try:
                        os.chmod(candidate, stat.S_IREAD | stat.S_IWRITE)
                        candidate.unlink()
                        removed += 1
                    except OSError:
                        pass
        return {"removed": removed, "plan_id": plan_id}

    def _remote_asset_deploy_plan(self, params, progress=None):
        username, record = self._remote_session_account(params, admin=True)
        from .libraries import LibraryError, deploy_assets

        plan = params.get("plan")
        if not isinstance(plan, dict) or plan.get("schema") != "asset-plan/1":
            raise CLIError(
                "invalid_request", "asset.deploy_plan needs an asset-plan/1 document", EXIT_USAGE
            )
        fetched_dir = params.get("fetched_dir")
        if fetched_dir is not None and not isinstance(fetched_dir, str):
            raise CLIError("invalid_request", "fetched_dir must be a string", EXIT_USAGE)
        mode = str(params.get("mode") or "auto")
        if mode not in ("auto", "link", "copy"):
            raise CLIError("invalid_request", "mode must be auto, link or copy", EXIT_USAGE)
        folder = Path(self.data) / "asset-plans"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / ("remote-" + uuid.uuid4().hex + ".json")
        path.write_text(json.dumps(plan, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        try:
            return deploy_assets(
                Path(self.data),
                plan=str(path),
                fetched_dir=fetched_dir or None,
                mode=mode,
                max_bytes=params.get("max_bytes"),
                budget_bytes=params.get("budget_bytes"),
                force=bool(params.get("force")),
                dry_run=False,
                record_sha256=bool(params.get("allow_unverified")),
                on_progress=progress,
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except (OSError, ValueError) as error:
            raise CLIError("asset_deploy_failed", str(error), EXIT_TARGET) from error

    def _remote_library_deploy_assets(self, params, progress=None):
        username, record = self._remote_session_account(params, admin=True)
        fetched_dir = params.get("fetched_dir")
        if not isinstance(fetched_dir, str) or not fetched_dir.strip():
            raise CLIError(
                "invalid_request",
                "library.deploy_assets needs fetched_dir",
                EXIT_USAGE,
            )
        mode = str(params.get("mode") or "link")
        if mode not in ("auto", "link", "copy"):
            raise CLIError(
                "invalid_request", "mode must be auto, link or copy", EXIT_USAGE
            )

        def _optional_int(name):
            value = params.get(name)
            if value is None:
                return None
            try:
                return int(value)
            except (TypeError, ValueError):
                raise CLIError(
                    "invalid_request",
                    "%s must be an integer" % name,
                    EXIT_USAGE,
                ) from None

        from .libraries import LibraryError, deploy_assets

        library = params.get("library")
        version = params.get("version")
        try:
            return deploy_assets(
                Path(self.data),
                fetched_dir=fetched_dir,
                library=library if isinstance(library, str) and library else None,
                version=version if isinstance(version, str) and version else None,
                mode=mode,
                max_bytes=_optional_int("max_bytes"),
                budget_bytes=_optional_int("budget_bytes"),
                force=bool(params.get("force")),
                dry_run=bool(params.get("dry_run")),
                record_sha256=bool(params.get("allow_unverified")),
                on_progress=progress,
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("library_io_error", str(error), EXIT_TARGET) from error

    # -- dispatch -----------------------------------------------------
    def _record_command_receipt(self, command_id, *, state, started_at, error=None):
        try:
            from .tree_registry import root_id as installation_root_id

            root_identifier = installation_root_id(self.root)
        except Exception:
            root_identifier = ""
        try:
            build = str(__version__)
        except Exception:
            build = ""
        try:
            account = self.session_username() or ""
        except Exception:
            account = ""
        try:
            self.receipts_store.write(
                command=command_id,
                target="local",
                state=state,
                plan_id="",
                plan_sha256="",
                steps=[],
                artifacts=[],
                console={"path": "", "bytes": 0, "truncated": False, "tail_sha256": ""},
                error=error,
                executor={
                    "root_id": root_identifier,
                    "account": account,
                    "build": build,
                },
                started_at=started_at,
                finished_at=_receipt_timestamp(),
            )
        except (ReceiptError, OSError):
            # ``root audit`` reports a missing or unwritable receipt later; a
            # receipt failure must not turn a succeeded command into an error.
            pass

    def run(self, args):
        if args.command is None:
            self._print(COMMAND_TREE.rstrip())
            return EXIT_USAGE
        attribute = args.command.replace("-", "_") + "_command"
        subcommand = getattr(args, attribute, None)
        if args.command == "remote" and subcommand in _REMOVED_REMOTE_VERBS:
            raise _removed_remote_error("remote." + subcommand)
        handler = _HANDLERS.get((args.command, subcommand))
        if handler is None:
            raise CLIError("usage_error", "unknown command", EXIT_USAGE)
        self._sync_remote_actor()
        command_id = _command_identifier(args.command, subcommand)
        mutating = _command_mutates(command_id)
        started_at = _receipt_timestamp()
        try:
            self._authorize_command(args, subcommand, ticket=self._command_ticket())
            result = getattr(self, handler)(args)
        except AuthorizationError as error:
            if mutating:
                self._record_command_receipt(
                    command_id,
                    state="failed",
                    started_at=started_at,
                    error={
                        "code": getattr(error, "code", "") or "permission_denied",
                        "message": str(error),
                    },
                )
            raise
        except CLIError as error:
            if mutating:
                self._record_command_receipt(
                    command_id,
                    state="failed",
                    started_at=started_at,
                    error={"code": error.code, "message": str(error)},
                )
            raise
        except (AccountsError, MailboxError, RemoteError) as error:
            if mutating:
                self._record_command_receipt(
                    command_id,
                    state="failed",
                    started_at=started_at,
                    error={
                        "code": getattr(error, "code", "") or "command_failed",
                        "message": str(error),
                    },
                )
            raise
        except Exception as error:
            if mutating:
                self._record_command_receipt(
                    command_id,
                    state="failed",
                    started_at=started_at,
                    error={"code": "internal_error", "message": str(error)},
                )
            raise
        if mutating:
            if result == EXIT_OK:
                self._record_command_receipt(
                    command_id, state="succeeded", started_at=started_at
                )
            else:
                self._record_command_receipt(
                    command_id,
                    state="failed",
                    started_at=started_at,
                    error={
                        "code": "command_failed",
                        "message": "command exited with %r" % (result,),
                    },
                )
        return result


#: Command ids that never change state even when they are absent from the
#: generated catalog.  Everything else defaults to "mutating" so a command
#: added without a catalog entry still produces a receipt.
_READ_ONLY_COMMANDS = frozenset(
    {
        "help",
        "account.list",
        "account.compute-usage",
        "analysis.jobs",
        "analysis.status",
        "asset.list",
        "asset.status",
        "capsule.list",
        "elevated.list",
        "env.status",
        "graph.list",
        "host.status",
        "library-installer.list",
        "mailbox.ls",
        "mcp-token.list",
        "module.describe",
        "module.help",
        "module.list",
        "operator.list",
        "operator.show",
        "receipt.ls",
        "receipt.show",
        "receipt.wait",
        "remote.check",
        "remote.list",
        "remote.show",
        "root.audit",
        "root.status",
        "run.status",
        "slot-installer.list",
    }
)
_MUTATING_TABLE = {}


def _catalog_mutations():
    if "table" in _MUTATING_TABLE:
        return _MUTATING_TABLE["table"]
    table = {}
    try:
        from .command_catalog import load_catalog

        for command in load_catalog().commands:
            table[command.id] = bool(command.mutates)
    except Exception:
        table = {}
    _MUTATING_TABLE["table"] = table
    return table


def _parse_expiry(text):
    """Translate ``7d``/``12h``/``30m``/``3600`` into a float day count."""

    value = str(text or "").strip().lower()
    if not value:
        raise CLIError("ttl_invalid", "expires must not be empty", EXIT_USAGE)
    units = {"d": 1.0, "h": 1.0 / 24.0, "m": 1.0 / 1440.0, "s": 1.0 / 86400.0}
    if value[-1] in units:
        number, factor = value[:-1], units[value[-1]]
    else:
        number, factor = value, units["s"]
    try:
        amount = float(number)
    except ValueError:
        raise CLIError(
            "ttl_invalid", "expires must look like 7d, 12h, 30m or 3600", EXIT_USAGE
        ) from None
    if not amount > 0:
        raise CLIError("ttl_invalid", "expires must be positive", EXIT_USAGE)
    return amount * factor


_TICKET_ERROR_CODES = {
    "elevated_used": "ticket_consumed",
    "elevated_expired": "ticket_expired",
    "elevated_purpose_mismatch": "ticket_binding_mismatch",
    "invalid_elevated": "ticket_unknown",
    "elevated_purpose_invalid": "ticket_unknown",
}


def _command_identifier(command, subcommand):
    if command in ("login", "logout", "profile"):
        return "auth." + command
    if subcommand:
        return command + "." + subcommand
    return command


def _command_mutates(command_id):
    table = _catalog_mutations()
    if command_id in table:
        return table[command_id]
    return command_id not in _READ_ONLY_COMMANDS


def _catalog_command(command_id):
    """A broken catalog cannot authorize a role or waive a ticket."""
    from . import command_catalog

    try:
        return command_catalog.load_catalog().by_id(command_id)
    except (command_catalog.CatalogError, OSError) as error:
        raise CLIError("catalog_unavailable", "cannot verify command permissions", EXIT_AUTH) from error


def _command_roles(command_id):
    """Return the catalog role list for one command, or None when unknown."""
    command = _catalog_command(command_id)
    if command is None:
        return None
    return tuple(getattr(command, "roles", ()) or ())


#: Command families owned by a module interpreter rather than by the shell.
#: ``*`` routes every verb of the family to one module; a verb table routes the
#: verbs that are spread over two modules (slot build vs slot install).
FAMILY_MODULES = {
    "asset": {"*": "asset"},
    "graph": {"*": "graph"},
    "capsule": {"*": "capsule"},
    "run": {"*": "run"},
    "env": {"*": "env"},
}


def _family_module(family, verb):
    # Return the module that owns one family verb, or None.
    routes = FAMILY_MODULES.get(family)
    if routes is None:
        return None
    return routes.get(verb) or routes.get("*")


def _run_family(root, token, rest, ticket=None, json_output=False, *, stdout=None, stderr=None):
    # Run one module-owned family command (``slot install`` and friends).
    from . import module_cli

    app = RootApp(
        root if root is not None else _default_root(),
        token=token,
        ticket=ticket,
        json_output=json_output,
        stdout=stdout, stderr=stderr,
    )
    family = rest[0]
    verb = rest[1] if len(rest) > 1 and not rest[1].startswith("-") else None
    module = _family_module(family, verb)
    if module is None or verb is None:
        raise CLIError(
            "usage_error",
            "usage: operon %s <command> [--file PLAN.json]" % family,
            EXIT_USAGE,
        )
    command_id = "%s.%s" % (module, verb)
    roles = _command_roles(command_id)
    if app.load_session() is None:
        if (app.data / "accounts" / "accounts.json").exists() and "anonymous" not in (roles or ()):
            raise CLIError(
                "not_logged_in",
                "sign in before running %s" % command_id,
                EXIT_AUTH,
            )
    else:
        _, account = app.require_session()
        if roles is not None and "anonymous" not in roles and not role_allows(account, roles):
            raise CLIError(
                "forbidden",
                "%s requires one of: %s" % (command_id, ", ".join(roles)),
                EXIT_AUTH,
            )
    app._consume_command_ticket(app._command_ticket(), command_id)
    started_at = _receipt_timestamp()
    # Module interpreters seal their own receipt for the operation.  Record
    # the ids that already exist so this shell adapter does not add a second,
    # empty receipt when the interpreter has already produced the real one.
    try:
        known_receipts = {
            str(item.get("receipt_id") or item.get("id") or "")
            for item in app.receipts_store.list()
        }
    except Exception:
        known_receipts = set()

    def module_recorded_receipt():
        try:
            wanted = command_id.replace(".", "-")
            for item in app.receipts_store.list():
                identifier = str(item.get("receipt_id") or item.get("id") or "")
                if identifier in known_receipts:
                    continue
                command = str(item.get("command") or item.get("kind") or "")
                if command.replace(".", "-") == wanted:
                    return True
        except Exception:
            pass
        return False

    if family == "run":
        return _run_v0_family(app, verb, command_id, rest[2:], started_at)
    try:
        code = module_cli.dispatch(
            app.root, [module] + rest[1:], session=app.load_session(), stdout=app.stdout, stderr=app.stderr
        )
    except Exception:
        if not module_recorded_receipt():
            app._record_command_receipt(
                command_id, state="failed", started_at=started_at,
                error={"code": "command_failed", "message": "command raised"},
            )
        raise
    if not module_recorded_receipt():
        app._record_command_receipt(
            command_id,
            state="succeeded" if code == EXIT_OK else "failed",
            started_at=started_at,
        )
    return code


#: Run-family verbs executed by the 1.0.0 run service (AC4 / AC11).
_RUN_V0_VERBS = ("run", "resume", "cancel", "status", "journal")


def _parse_run_flags(argv):
    # Parse ``--flag value`` pairs for the run family without argparse noise.
    allowed = {"--capsule", "--asset-plan", "--target", "--run", "--compute-node"}
    values = {}
    index = 0
    while index < len(argv):
        token = argv[index]
        key, sep, inline = token.partition("=")
        if key in allowed:
            if sep:
                values[key] = inline
                index += 1
                continue
            if index + 1 >= len(argv):
                raise CLIError("usage_error", "%s needs a value" % key, EXIT_USAGE)
            values[key] = argv[index + 1]
            index += 2
            continue
        raise CLIError("usage_error", "unexpected argument %r" % token, EXIT_USAGE)
    return values


def _run_v0_family(app, verb, command_id, argv, started_at):
    # Execute a run-family command through the local run service.
    from . import run_service

    if verb not in _RUN_V0_VERBS:
        raise CLIError(
            "usage_error",
            "usage: operon run <run|resume|cancel|status|journal> [flags]",
            EXIT_USAGE,
        )
    values = _parse_run_flags(argv)
    if verb == "run":
        capsule = values.get("--capsule")
        asset_plan = values.get("--asset-plan")
        if not capsule:
            raise CLIError(
                "usage_error",
                "usage: operon run run --capsule CAPSULE [--asset-plan PLAN]",
                EXIT_USAGE,
            )
    else:
        run_id = values.get("--run")
        if not run_id:
            raise CLIError("usage_error", "usage: operon run %s --run RUN" % verb, EXIT_USAGE)
    session = app.load_session() or {}
    actor = session.get("username", "unknown")
    from . import root_modules
    owner_ctx = {
        "data": app.data,
        "account": actor,
        "role": session.get("role", ""),
    }
    try:
        if verb == "run":
            from . import command_tasks
            capsule_owner = root_modules._capsule_owner(owner_ctx, capsule)
            if capsule_owner is not None and not root_modules._visible_owner(capsule_owner, owner_ctx):
                raise CLIError("forbidden", "capsule belongs to another account", EXIT_AUTH)
            if asset_plan:
                plan_owner = root_modules._asset_plan_owner(owner_ctx, asset_plan)
                if plan_owner is not None and not root_modules._visible_owner(plan_owner, owner_ctx):
                    raise CLIError("forbidden", "asset plan belongs to another account", EXIT_AUTH)
            record = run_service.start(
                app.data,
                capsule,
                asset_plan=asset_plan,
                target=values.get("--target", "local"),
                actor=actor,
                compute_node=(values.get("--compute-node") or None),
                on_progress=lambda event: command_tasks.progress_from_environment(app.data, event),
            )
            payload = {"schema": "run/1", "action": "run_start", "run": record}
            text = "%s %s" % (record["run_id"], record["status"])
        elif verb == "resume":
            from . import command_tasks
            requested_capsule = values.get("--capsule")
            if requested_capsule:
                capsule_owner = root_modules._capsule_owner(owner_ctx, requested_capsule)
                if capsule_owner is not None and not root_modules._visible_owner(capsule_owner, owner_ctx):
                    raise CLIError("forbidden", "capsule belongs to another account", EXIT_AUTH)
            current = run_service.status(app.data, run_id)
            actual_capsule = str(current.get("capsule_id") or "")
            if requested_capsule and actual_capsule and requested_capsule != actual_capsule:
                raise CLIError("invalid_plan", "run resume capsule does not match the run record", EXIT_USAGE)
            capsule_owner = root_modules._capsule_owner(owner_ctx, actual_capsule)
            if capsule_owner is not None and not root_modules._visible_owner(capsule_owner, owner_ctx):
                raise CLIError("forbidden", "capsule belongs to another account", EXIT_AUTH)
            record_actor = current.get("actor")
            if (
                isinstance(record_actor, str)
                and record_actor not in ("", "unknown")
                and not root_modules._visible_owner(record_actor, owner_ctx)
            ):
                raise CLIError("forbidden", "run belongs to another account", EXIT_AUTH)
            record = run_service.resume(
                app.data, run_id,
                on_progress=lambda event: command_tasks.progress_from_environment(app.data, event),
            )
            payload = {"schema": "run/1", "action": "run_resume", "run": record}
            text = "%s %s" % (record["run_id"], record["status"])
        elif verb == "cancel":
            payload = {"schema": "run/1", "action": "run_cancel", **run_service.cancel(app.data, run_id)}
            text = "%s cancelled" % run_id
        elif verb == "status":
            record = run_service.status(app.data, run_id)
            payload = {"schema": "run/1", "action": "run_status", "run": record}
            text = "%s %s" % (record["run_id"], record["status"])
        else:
            events = run_service.journal_events(app.data, run_id)
            payload = {"schema": "journal/1", "action": "run_journal", "run_id": run_id, "events": events}
            text = "\n".join("%s step=%s %s" % (row.get("event"), row.get("step"), row.get("state") or "") for row in events)
    except run_service.RunError as error:
        app._record_command_receipt(
            command_id,
            state="failed",
            started_at=started_at,
            error=error.to_dict(),
        )
        raise CLIError(error.code, error.message, error.exit_code) from error
    if getattr(app, "json_output", False):
        app.emit({"status": "ok", "receipt": {"detail": payload}})
    else:
        app._print(text)
    if verb in ("run", "resume", "cancel"):
        app._record_command_receipt(command_id, state="succeeded", started_at=started_at)
    return EXIT_OK


def _root_command_names(parser):
    """Return the top-level command names the root parser accepts."""
    for action in parser._actions:
        choices = getattr(action, "choices", None)
        if action.dest == "command" and choices:
            return set(choices)
    return set()


def main(argv=None, stdin=None, *, stdout=None, stderr=None):
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    try:
        root, json_output, token, ticket, rest = _split_globals(argv)
    except CLIError as error:
        _write_stream(stderr, "error: %s: %s" % (error.code, str(error)))
        return error.exit_code

    if (
        len(rest) > 1
        and rest[0] == "remote"
        and ("remote." + rest[1]) in _REMOVED_REMOTE_COMMANDS
    ):
        error = _removed_remote_error("remote." + rest[1])
        _report_bootstrap_error(error, json_output, stderr)
        return error.exit_code
    parser = _build_parser(stdout, stderr)
    if not rest:
        _write_stream(stdout, COMMAND_TREE.rstrip())
        return EXIT_USAGE
    if rest[0] in ("--version", "-V"):
        from .version import DATA_SCHEMA, PRODUCT, build_int, identity

        protocols = identity().get("protocols", {})
        _write_stream(
            stdout,
            "Operon %s (build %d, data schema %s, %d protocols)"
            % (PRODUCT, int(build_int()), DATA_SCHEMA, len(protocols)),
        )
        return EXIT_OK
    if rest[0] == "host" and len(rest) > 1 and rest[1] == "serve":
        from . import serve as serve_module

        serve_parser = argparse.ArgumentParser(prog="operon host serve")
        serve_parser.add_argument("--root", default=None)
        _serve_arguments(serve_parser)
        serve_argv = list(rest[2:])
        if root:
            serve_argv += ["--root", root]
        try:
            options = serve_parser.parse_args(serve_argv)
        except SystemExit as error:
            code = error.code
            return code if isinstance(code, int) else EXIT_USAGE
        return serve_module.run_serve(options)
    if rest[0] == "mcp" and len(rest) > 1 and rest[1] == "serve":
        from . import mcp_server

        serve_argv = list(rest[2:])
        if root:
            serve_argv += ["--root", root]
        if token:
            serve_argv += ["--mcp-token", token]
        return mcp_server.serve(serve_argv)
    if rest[0] in FAMILY_MODULES:
        try:
            return _run_family(root, token, rest, ticket=ticket, json_output=json_output, stdout=stdout, stderr=stderr)
        except CLIError as error:
            _write_stream(stderr, "error: %s: %s" % (error.code, str(error)))
            return error.exit_code
    if rest[0] not in _root_command_names(parser):
        _write_stream(
            stderr,
            "error: unknown_command: %s is not in the command catalog"
            % rest[0],
        )
        return EXIT_TARGET
    try:
        args = parser.parse_args(rest)
    except SystemExit as error:
        code = error.code
        return code if isinstance(code, int) else EXIT_USAGE

    try:
        app = RootApp(
            root if root is not None else _default_root(),
            json_output=json_output,
            stdin=stdin,
            stdout=stdout, stderr=stderr,
            token=token,
            ticket=ticket,
        )
    except (DataSchemaError, CLIError) as error:
        _write_stream(stderr, "error: %s: %s" % (error.code, str(error)))
        return getattr(error, "exit_code", EXIT_TARGET)
    try:
        return app.run(args)
    except CLIError as error:
        app.report_error(error)
        return error.exit_code
    except AccountsError as error:
        mapped = _map_accounts_error(error)
        app.report_error(mapped)
        return mapped.exit_code
    except MailboxError as error:
        mapped = _map_mailbox_error(error)
        app.report_error(mapped)
        return mapped.exit_code
    except RemoteError as error:
        mapped = _map_remote_error(error)
        app.report_error(mapped)
        return mapped.exit_code
    except KeyboardInterrupt:
        app._error("error: interrupted")
        return 130
    except OSError as error:
        app._error("error: %s" % error)
        return EXIT_TARGET


if __name__ == "__main__":
    sys.exit(main())
