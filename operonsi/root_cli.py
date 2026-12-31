"""Root command line for an OperonSI root.

``python -m operonsi.root_cli <command>`` exposes only the root's built-in
commands: local accounts, module catalog discovery, mailbox submission,
receipts, root status/mode/audit, remote profiles and help.

Business operators and libraries are always reached through the
mailbox.  This module never imports or executes them directly.
"""

from __future__ import annotations

import argparse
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
from . import root_state
from .version import build_int as _product_build
from .accounts import DEFAULT_MCP_KEY_TTL_DAYS, DEPLOY_ASSETS, Accounts, AccountsError
from .authorization import (
    AuthorizationError,
    allows_capability,
    cli_capability,
    is_admin,
    record_denial,
    retired_history_request,
    role_allows,
)
from .mailbox import Mailbox, MailboxError
from .receipts import HistoryAccess, ReceiptError, ReceiptStore, iso_utc as _receipt_timestamp
from .root_remote import RemoteAdapter, RemoteError, public_profile
from .root_loop import DEFAULT_INTERVAL
from .data_schema import DataSchemaError, ensure_data_schema
from . import paths
from . import root_maintenance as maintenance
from .mcp_service import (STUDIO_PORT, client_config as _mcp_client_config,
                          client_endpoint, read_listeners)

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_TARGET = 4
EXIT_UNIMPLEMENTED = 5
EXIT_REMOTE = 5

DEFAULT_ROOT = "~/.operonsi"
SESSION_SCHEMA = "operonsi-root-session/1"
MODE_SCHEMA = "operonsi-root-mode/1"
AUDIT_LIMIT = 20
RECEIPT_POLL_SECONDS = 0.25

# Fail closed for retired commands before resolving credentials or reading inputs.
_REMOVED_REMOTE_VERBS = frozenset(
    {
        "build-capsule",
        "deploy-assets",
        "deploy-plan",
        "install",
        "inventory",
        "remove-capsule",
        "run",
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
        "remote.logout",
        "remote.remove",
        "remote.show",
        "remote.use",
    }
)

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

# Minimal catalog used when operonsi.root_modules cannot be imported.  These are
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
        "description": "Remote root profiles over HTTPS or SSH",
        "help": "Built-in commands: remote add|check|connect|list|login|logout|remove|show|use.",
    },
)

_ACCOUNTS_EXIT_CODES = {
    "forbidden": EXIT_AUTH,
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
    ("library-installer", "install"): "library-install",
    ("library-installer", "uninstall"): "library-uninstall",
    ("graph", "list"): "graph-list",
    ("graph", "show"): "graph-show",
    ("env", "status"): "env-status",
    ("capsule", "list"): "capsule-query",
    ("run", "status"): "run-status",
    ("run", "journal"): "run-journal",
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
        "%s was removed. Use remote.check to verify access. No work was sent." % command_id,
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


def _file_selection(text):
    from .analysis import AnalysisError, _MAX_INPUT, _parse

    try:
        return _parse(text, _MAX_INPUT, "invalid_inputs")
    except AnalysisError:
        raise CLIError("invalid_inputs", "Expected a JSON object of graph input selections", EXIT_USAGE) from None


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


COMMAND_TREE = """OperonSI root commands:

  version [--json]
  analysis discover [--query TERMS] [--library-id NAME] [--library-version VERSION] [--operator-id ID] [--bindings]
  analysis assets [--capsule ID]
  analysis verify-assets --plan-id ID --content-sha256 SHA256  (read installed bytes for a saved plan)
  analysis stage-file --path RELATIVE.csv --sha256 SHA256 --csv-stdin  (admin prepares M49 before linking)
  analysis link --sources JSON [--capsule ID]

  analysis import-csv --path RELATIVE.csv --csv-stdin  (save a copy in this account without replacing files)
  analysis files [--path DIRECTORY]
  analysis inspect --path RELATIVE.csv
  analysis build-files --revision REVISION --files JSON [--local-inputs]  [--binding-sha256 HASH]  (use {} for saved graph bindings)
  analysis draft (--graph JSON | --graph-stdin)  (new graph only; review on the canvas)
  analysis save (--graph JSON | --graph-stdin) [--files JSON] [--create-only | --base-revision REVISION]
  analysis export-graph (--graph JSON | --graph-stdin) [--output-dir DIR]
      Optional local output is one .opgraph file. Its inputs contain no local file names.
  analysis import-graph (--graph-file FILE | --document JSON | --document-stdin)
      Inspect and unbind inputs only. It does not save a workspace revision.
  analysis show --revision REVISION [--base-revision REVISION] [--graph-inputs]
  analysis check --revision REVISION
  analysis build --revision REVISION (--inputs JSON | --inputs-stdin | --csv-stdin)
  analysis preview --capsule ID [--expanded]
  analysis export-capsule --capsule ID [--run ID] [--format operonsi] [--compression-level 0-9] [--output-dir DIR]
      Includes operator source and embedded inputs or local references. Exports capsule.opcapsule and optional record.json.
  analysis inspect-capsule (--capsule-file FILE | --plan DATA_URI | --plan-stdin)
  analysis import-capsule --capsule ID (--capsule-file FILE | --plan DATA_URI | --plan-stdin)
  analysis trace --capsule ID --run ID --base-capsule ID --base-run ID [--sample-key NAME]
  analysis compare --capsule ID --run ID (--reference JSON | --reference-stdin)
  analysis review --capsule ID --target NAME --expected-root-id ID --expected-account ACCOUNT [--resume-from RUN_ID] [--retain-forms]
  analysis delegate --capsule ID --target NAME --expected-root-id ID --expected-account ACCOUNT --confirmation DIGEST (--request-id ID | --run PENDING_ID) [--resume-from RUN_ID] [--retain-forms]
  analysis collect --run ID --target NAME --expected-root-id ID --expected-account ACCOUNT
  analysis request-assets --run ID --target NAME --expected-root-id ID --expected-account ACCOUNT
  analysis request-plan --plan-id ID --content-sha256 SHA256
  analysis asset-requests [--asset-request ID]
  analysis save-asset-request --asset-request ID --asset-plan-sha256 SHA256
  analysis cancel-remote --run ID --target NAME --expected-root-id ID --expected-account ACCOUNT
  analysis run --capsule ID [--request-id ID] [--resume-from RUN_ID] [--retain-forms]
  analysis submit --capsule ID --request-id ID [--resume-from RUN_ID] [--retain-forms]  (local queue, processed by host serve)
  analysis jobs [--expanded [--local-only]]
  analysis status --run ID
  analysis cancel --run ID
  analysis result --capsule ID --run ID [--include-failed]
  analysis export --capsule ID --run ID [--format json | --output NAME] [--output-dir DIR]
  analysis list [--capsule ID | --group COLUMN --value COLUMN]
  account bootstrap [--user USER] [--token-file FILE]
  account bootstrap-token [--token-file FILE]
  account list
  account create USER
  account disable USER
  account enable USER
  account delete USER
  account reset USER
  account unlock USER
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
  mcp-token issue --account USER [--scope @draft|@results|@analysis|@all|SCOPE] [--expires 7d]
  mcp-token list [--user USER] [--all]
  mcp-token revoke KEY_ID
  module list
  module help [MODULE] [--version VERSION]
  module describe MODULE
  asset --help  (add, list, remove, resolve or inspect assets)
  mailbox put --file PLAN.json [--module M] [--version V] [--kind KIND]
  mailbox ls --module M --version V [--state inbox|running|done]
  receipt ls [--plan-id PLAN_ID]
  receipt show PLAN_ID
  receipt wait PLAN_ID [--timeout SECONDS]
  root status
  root targets  (show this workspace and saved connections without contacting them)
  root mode [loopback|public] [--confirm-external]
  root audit
  host status [--json]
  host run [--interval SECONDS] [--once]
  host serve [--user USER --password-stdin] [--host HOST] [--port PORT]
             [--tls-cert FILE --tls-key FILE] [--public-url HTTPS_URL]
             [--public-host DNS_OR_IP] [--releases DIR] [--open]
  host service install|uninstall|start|stop
  library-build build --source DIR [--out FILE]
  library-installer install --file FILE [--replace]
  library-installer deploy-assets [--library L] [--version V] [--plan F] [--fetched-dir D] [--max-bytes N] [--budget-bytes N] [--dry-run]
  library-installer fetch-assets [--library L] [--version V] [--plan F] [--dest D] [--concurrency N] [--only ID] [--dry-run]
  library-installer verify-assets [--library L] [--version V] [--plan F] [--dest D] [--digest-limit N]
  library-installer fetch-status [--library L] [--version V] [--plan F] [--dest D]
  library-installer search [--name N] [--query TEXT] [--id ID] [--registries P] [--limit N]
  library-installer uninstall NAME VERSION
  library-installer list [--official]
  operator list [--library NAME [--library-version VERSION]]
  operator show --library NAME --library-version VERSION --operator-id ID
  remote add --name NAME [--channel https] --target HOST[:PORT] [--ca PUBLIC_CA]  (HTTPS, default 8443)
  remote list
  remote show [NAME]
  remote remove NAME
  remote connect NAME  (verify the root before signing in)
  remote login NAME --username USER [--password-stdin]  (use the remote OperonSI account for HTTPS)
  remote check NAME  (check account access, then use analysis review for the selected capsule and HTTPS root)
  remote logout NAME --expected-root-id ID --expected-account USER --expected-expires-at EXPIRY [--local-only]
  remote use NAME --account ACCOUNT
  env status
  graph list  (read-only history)
  graph show --graph-id ID [--revision NUMBER]  (read-only history)
  capsule list  (read-only history)
  run status|journal --run RUN_ID  (read-only history)
  help

Global options:
  --root PATH   root directory (default: OPERONSI_ROOT or ~/.operonsi)
  --json        machine-readable output (never contains passwords or tokens)

Exit codes:
  0 success, 2 usage, 3 not logged in or authentication failed,
  4 target/state error, 5 remote transport or unimplemented channel
"""


def _print_command_tree(stdout, json_output):
    tree = COMMAND_TREE.rstrip()
    if json_output:
        commands = [line.strip() for line in tree.splitlines()[1:] if line.strip()]
        tree = _json_text({"commands": commands, "tree": tree})
    _write_stream(stdout, tree)
    return EXIT_OK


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


def _listener_lines(root, payload):
    listeners = read_listeners(root)
    if not listeners:
        return []
    payload["listeners"] = listeners
    return [f"  {kind} ({row['scheme'].upper()})  {row['host']}  port {row['port']}  {row['url']}"
            for kind, row in listeners.items()]


def _serve_arguments(parser):
    parser.add_argument("--user", help="Local owner or administrator")
    parser.add_argument("--password-stdin", action="store_true", help="Read the service operator password from stdin")
    parser.add_argument("--service-approval-stdin", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--host", help="Bind only this IP instead of automatically selecting LAN addresses")
    parser.add_argument("--port", type=int, default=os.environ.get("OPERONSI_STUDIO_PORT", STUDIO_PORT),
                        help="Fixed Studio port (default 8765). Port changes require a service restart.")
    parser.add_argument("--releases", default=None)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--tls-cert", help="Use a supplied PEM chain instead of automatic HTTPS")
    parser.add_argument("--tls-key", help="PEM private key matching --tls-cert")
    parser.add_argument("--public-host", default=os.environ.get("OPERONSI_PUBLIC_HOST"),
                        help="Deployment DNS name or IP for advertised HTTPS addresses")
    parser.add_argument("--public-url", default=os.environ.get("OPERONSI_PUBLIC_URL"),
                        help="Advertised Studio HTTPS origin, e.g. https://lab.example.org:8765")


def _build_parser(stdout=None, stderr=None, *, local_output=False):
    def add_output_dir(action):
        if local_output:
            action.add_argument("--output-dir", metavar="DIR",
                                help="save verified files in a local directory. Repeat the same command "
                                     "to resume intact files after interruption. If files conflict, "
                                     "choose another directory. Existing files are never overwritten.")

    class CommandParser(argparse.ArgumentParser):
        # Subparsers inherit this class. Route usage and parse errors to the same caller.
        def _print_message(self, message, file=None):
            if file is sys.stdout and stdout is not None:
                file = stdout
            elif file is sys.stderr and stderr is not None:
                file = stderr
            super()._print_message(message, file)

    parser = CommandParser(
        prog="operonsi",
        description="OperonSI root command line (accounts, mailbox and root state).",
        epilog=COMMAND_TREE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--root",
        metavar="PATH",
        default=None,
        help="root directory (default: OPERONSI_ROOT or ~/.operonsi)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--token", default=None, help=argparse.SUPPRESS)
    parser.add_argument(
        "--version", action="version", version="operonsi root " + str(__version__)
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    analysis = subparsers.add_parser("analysis", help="work with local frozen analyses")
    actions = analysis.add_subparsers(dest="analysis_command", required=True)
    for verb, fields in _ANALYSIS_ARGS.items():
        action = actions.add_parser(verb, allow_abbrev=False)
        if verb in ("export", "export-capsule", "export-graph"):
            add_output_dir(action)
        for field in fields:
            if field == "csv" or field in _ANALYSIS_JSON_STDIN:
                source = action.add_mutually_exclusive_group(required=True)
                if field == "plan":
                    source.add_argument("--plan", metavar="DATA_URI", help="the base64 data URI of a .opcapsule file")
                else:
                    source.add_argument("--" + field)
                if field in _ANALYSIS_JSON_STDIN:
                    size = _ANALYSIS_JSON_STDIN[field]
                    if field == "plan":
                        help_text = "read a binary .opcapsule file or its data URI from stdin"
                        if local_output:
                            source.add_argument("--capsule-file", metavar="FILE",
                                                help="read one local .opcapsule file")
                    else:
                        help_text = f"read UTF-8 {field} JSON from stdin (up to {size} including BOM)"
                    if field == "document" and verb == "import-graph" and local_output:
                        source.add_argument("--graph-file", metavar="FILE",
                                            help="read one local UTF-8 .opgraph file (up to 65536 bytes)")
                    source.add_argument(f"--{field}-stdin", action="store_true", help=help_text)
                if field in ("csv", "inputs"):
                    source.add_argument("--csv-stdin", action="store_true", help=(
                        "stage the exact 68-byte M49 CSV in your workspace (admin only)" if verb == "stage-file" else
                        "save UTF-8 CSV in this account on this root (up to 1 MiB)" if verb == "import-csv"
                        else "read UTF-8 CSV from stdin as the csv input (1 MiB as inputs JSON)"))
            elif field == "bindings":
                action.add_argument("--bindings", action="store_true",
                                    help="show graph ports, parameters, required assets and matching examples")
            elif field == "create_only":
                action.add_argument("--create-only", action="store_true",
                                    help="reject an existing graph ID, incompatible with --base-revision")
            elif field == "expanded":
                action.add_argument("--expanded", action="store_true",
                                    help=("include progress and saved outgoing jobs without contacting peers"
                                          if verb == "jobs" else
                                          "include the frozen graph, operator declarations, asset plan and file digests"))
            elif field == "graph_inputs":
                action.add_argument("--graph-inputs", action="store_true",
                                    help="include UTF-8 graph input files beyond CSV")
            elif field == "local_inputs":
                action.add_argument("--local-inputs", action="store_true",
                                    help="omit raw data and run only here using this revision's workspace files")
            elif field == "compression_level":
                action.add_argument("--compression-level", type=int, choices=range(10),
                                    help="write .opcapsule with 0 for storage or 1-9 for DEFLATE (default 6)")
            elif field == "local_only":
                action.add_argument("--local-only", action="store_true",
                                    help="with --expanded, read only this account's local queue and progress")
            elif field == "include_failed":
                action.add_argument("--include-failed", action="store_true",
                                    help="return a record envelope, including completed steps on verified failure")
            elif field == "format":
                action.add_argument("--format", help=(
                    "operonsi is the default and only supported .opcapsule format"
                    if verb == "export-capsule" else "use json for a map of all writer files in outputs.json"))
            elif field == "output":
                action.add_argument("--output", metavar="NAME",
                                    help="save one writer file (CSV, SVG, TXT, Matrix Market or TSV)")
            elif verb == "trace" and field == "sample_key":
                action.add_argument("--sample-key", help="align non-spatial Forms by unique text IDs in this sample annotation")
            elif verb == "show" and field == "base_revision":
                action.add_argument("--base-revision", help="compare this saved baseline with the selected revision")
            elif field == "retain_forms":
                action.add_argument("--retain-forms", action="store_true",
                                    help="keep every step output including all intermediate Forms for this audit run")
            elif field == "resume_from":
                action.add_argument("--resume-from", metavar="RUN_ID",
                                    help="reuse a verified checkpoint from this capsule on the same execution account")
            elif field == "request_id":
                action.add_argument("--request-id", required=verb == "submit",
                                    help="reuse on retry only, choose a new ID to rerun")
            else:
                required = (verb not in ("list", "discover", "assets", "files", "asset-requests")
                            and (verb, field) not in (("link", "capsule"), ("save", "base_revision"),
                                                     ("save", "files"), ("save", "base_binding"), ("build-files", "binding_sha256"),
                                                     ("delegate", "run"), ("export-capsule", "run")))
                action.add_argument("--" + field.replace("_", "-"), required=required)

    account = subparsers.add_parser("account", help="manage local accounts")
    account_sub = account.add_subparsers(dest="account_command", metavar="<action>")
    account_sub.required = True
    bootstrap = account_sub.add_parser("bootstrap", help="create the owner account for this root")
    bootstrap.add_argument("--user", default="admin", help="owner username (default: admin)")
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
    storage = account_sub.add_parser("storage", help="show workspace storage and upload limits")
    storage.add_argument("--everyone", action="store_true")
    limits = account_sub.add_parser("set-storage", help="set storage, transfer rates and monthly limits (0 for unlimited)")
    limits.add_argument("name")
    limits.add_argument("--created-at", required=True)
    limits.add_argument("--storage-bytes", required=True, type=int)
    limits.add_argument("--upload-bytes-per-second", required=True, type=int)
    limits.add_argument("--download-bytes-per-second", type=int)
    limits.add_argument("--monthly-upload-bytes", type=int)
    limits.add_argument("--monthly-download-bytes", type=int)
    create = account_sub.add_parser("create", help="create an account")
    create.add_argument("username")
    create.add_argument(
        "--role", choices=("user",), default="user", metavar="user",
        help="user for analysis (default), admin for delegated maintenance.",
    )
    for name, text in (
        ("disable", "disable an account"),
        ("enable", "enable an account"),
        ("delete", "delete an account"),
        ("reset", "reset an account password"),
        ("unlock", "clear an account lockout"),
    ):
        command = account_sub.add_parser(name, help=text)
        command.add_argument("username")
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
        help="@draft (discover operators, create new graphs, inspect revisions and prepare capsules without running), "
             "@results (list, read and export this account's analysis results), "
             "@analysis (also discover operators), @all (all MCP tools permitted by the current account, "
             "including capsule exchange, subject to approval), or comma-separated "
             "command patterns. Default: *. Even with *, name analysis.export-capsule, "
             "analysis.inspect-capsule, analysis.import-capsule or analysis.compare individually. "
             "Comparing or exporting a run also requires analysis.result.",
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
        help=argparse.SUPPRESS,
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
    root_sub.add_parser("targets", help="list this workspace and saved compute locations without connecting")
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
                        help="one-shot ticket for root update (or OPERONSI_TICKET)")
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
        "list", allow_abbrev=False, help="list installed operators, optionally for one library"
    )
    operator_show = operator_sub.add_parser("show", allow_abbrev=False, help="show one installed operator")
    for action in (operator_list, operator_show):
        action.add_argument("--library", required=action is operator_show, help="installed library ID")
        action.add_argument("--library-version", required=action is operator_show, help="exact library version")
    operator_show.add_argument("--operator-id", required=True, help="operator ID within the library")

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
    library_installer_install.add_argument("--file", required=True, help="wheel under @root/operator-packages/")
    library_installer_install.add_argument("--sha256", required=True, help="reviewed package digest")
    library_installer_install.add_argument("--replace", action="store_true")
    library_installer_deploy = library_installer_sub.add_parser(
        "deploy-assets", help="materialise one library's asset plan (admin ticket)"
    )
    library_installer_deploy.add_argument(
        "--library", default=None,
        help="deploy the installed library's files into this root using verified local hardlinks",
    )
    library_installer_deploy.add_argument("--version", default=None)
    library_installer_deploy.add_argument("--plan", default=None)
    library_installer_deploy.add_argument("--store", default=None)
    library_installer_deploy.add_argument(
        "--mode", choices=("auto", "link", "copy"), default="auto"
    )
    library_installer_deploy.add_argument("--max-bytes", dest="max_bytes", type=int, default=None)
    library_installer_deploy.add_argument("--budget-bytes", dest="budget_bytes", type=int, default=None)
    library_installer_deploy.add_argument(
        "--fetched-dir", dest="fetched_dir", default=None,
        help="recheck files in your workspace download directory and hardlink them without downloading. "
             "Use --library for all operators or --plan for a saved selection from an installed library",
    )
    library_installer_deploy.add_argument("--force", action="store_true")
    library_installer_deploy.add_argument("--dry-run", dest="dry_run", action="store_true")
    library_installer_deploy.add_argument(
        "--allow-unverified", dest="allow_unverified", action="store_true"
    )
    library_installer_fetch = library_installer_sub.add_parser(
        "fetch-assets", help="save downloads to a directory and leave local links for deployment"
    )
    library_installer_fetch.add_argument("--library", default=None)
    library_installer_fetch.add_argument("--version", default=None)
    library_installer_fetch.add_argument("--plan", default=None)
    fetch_dest_help = (
        "download directory. Installed libraries default to asset-files/<plan_id> in your workspace. "
        "Pass the reported directory to deploy-assets --fetched-dir. Explicit plans use the same private directory"
    )
    library_installer_fetch.add_argument("--dest", default=None, help=fetch_dest_help)
    library_installer_fetch.add_argument("--concurrency", type=int, default=8)
    library_installer_fetch.add_argument("--no-resume", dest="resume", action="store_false")
    library_installer_fetch.set_defaults(resume=True)
    library_installer_fetch.add_argument("--dry-run", dest="dry_run", action="store_true")
    library_installer_fetch.add_argument("--only", action="append", default=None)
    library_installer_fetch.add_argument("--max-entries", dest="max_entries", type=int, default=None)
    library_installer_verify = library_installer_sub.add_parser(
        "verify-assets", help="check download directory files against the plan offline"
    )
    library_installer_verify.add_argument("--library", default=None)
    library_installer_verify.add_argument("--version", default=None)
    library_installer_verify.add_argument("--plan", default=None)
    library_installer_verify.add_argument("--dest", default=None, help=fetch_dest_help)
    library_installer_verify.add_argument("--digest-limit", dest="digest_limit", type=int, default=None)
    library_installer_status = library_installer_sub.add_parser(
        "fetch-status", help="recheck recorded downloads and count separate local links offline"
    )
    library_installer_status.add_argument("--library", default=None)
    library_installer_status.add_argument("--version", default=None)
    library_installer_status.add_argument("--plan", default=None)
    library_installer_status.add_argument("--dest", default=None, help=fetch_dest_help)
    library_installer_uninstall = library_installer_sub.add_parser(
        "uninstall", help="remove one installed library version (admin ticket)"
    )
    library_installer_uninstall.add_argument("name")
    library_installer_uninstall.add_argument("version")
    library_installer_list = library_installer_sub.add_parser(
        "list", help="list installed libraries and the official release page"
    )
    library_installer_list.add_argument("--official", action="store_true", help="include the official file tree")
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
    remote_add.add_argument("--channel", choices=("https",), default="https")
    remote_add.add_argument("--target", required=True, help="IP or DNS name with optional port. HTTPS, default 8443.")
    remote_add.add_argument("--ca", help="Base64 DER public CA copied from a trusted Studio session")
    remote_login = remote_sub.add_parser("login", help="sign in to a verified HTTPS compute root")
    remote_login.add_argument("name")
    remote_login.add_argument("--expected-root-id", help="HTTPS root ID shown before sign-in")
    remote_login.add_argument("--expected-service-address", help="HTTPS service address shown before sign-in")
    remote_login.add_argument("--username", default=None, help="peer account to sign in")
    remote_login.add_argument(
        "--password-stdin", action="store_true", help="read the password from stdin"
    )
    remote_logout = remote_sub.add_parser(
        "logout", help="end one saved sign-in shown by remote show NAME",
        description="Revoking an HTTPS session can stop a running job before the next step. "
                    "Completed results remain available after signing in again with the same account.",
    )
    remote_logout.add_argument("name")
    remote_logout.add_argument("--expected-root-id", required=True, help="root_id from remote show")
    remote_logout.add_argument("--expected-account", required=True, help="saved peer account")
    remote_logout.add_argument("--expected-expires-at", required=True, help="exact expiry from remote show")
    remote_logout.add_argument("--local-only", action="store_true",
                               help="forget here only, without revoking the remote session")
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
    remote_connect.add_argument("--confirm-ca-sha256", help="Independently verified first-use compute CA fingerprint")
    remote_check = remote_sub.add_parser("check", help="check the HTTPS service and sign-in without sending a plan")
    remote_check.add_argument("name")

    subparsers.add_parser("version", help="print product version and data schema")
    subparsers.add_parser("help", help="show the command tree")
    return parser


_ANALYSIS_JSON_STDIN = {"graph": "65536 bytes", "document": "65536 bytes", "inputs": "1 MiB",
                        "plan": None, "reference": "32 MiB"}

_ANALYSIS_ARGS = {
    "discover": ("query", "operator_id", "library_id", "library_version", "bindings"),
    "assets": ("capsule",),
    "verify-assets": ("plan_id", "content_sha256"),
    "request-plan": ("plan_id", "content_sha256"),
    "stage-file": ("path", "sha256", "csv"),
    "link": ("sources", "capsule"),
    "import-csv": ("path", "csv"),
    "files": ("path", "graph_inputs"),
    "inspect": ("path", "graph_inputs"),
    "build-files": ("revision", "files", "local_inputs", "binding_sha256"),
    "draft": ("graph",),
    "export-graph": ("graph",),
    "import-graph": ("document",),
    "save": ("graph", "base_revision", "create_only", "files", "base_binding"),
    "show": ("revision", "base_revision", "graph_inputs"),
    "check": ("revision",),
    "build": ("revision", "inputs"),
    "preview": ("capsule", "expanded"),
    "export-capsule": ("capsule", "run", "format", "compression_level"),
    "inspect-capsule": ("plan",),
    "import-capsule": ("plan", "capsule"),
    "trace": ("capsule", "run", "base_capsule", "base_run", "sample_key"),
    "compare": ("capsule", "run", "reference"),
    "review": ("capsule", "target", "expected_root_id", "expected_account", "resume_from", "retain_forms"),
    "delegate": ("capsule", "target", "expected_root_id", "expected_account", "confirmation", "request_id", "run", "resume_from", "retain_forms"),
    "collect": ("run", "target", "expected_root_id", "expected_account"),
    "request-assets": ("run", "target", "expected_root_id", "expected_account"),
    "asset-requests": ("asset_request",),
    "save-asset-request": ("asset_request", "asset_plan_sha256"),
    "cancel-remote": ("run", "target", "expected_root_id", "expected_account"),
    "run": ("capsule", "request_id", "resume_from", "retain_forms"),
    "submit": ("capsule", "request_id", "resume_from", "retain_forms"),
    "jobs": ("expanded", "local_only"),
    "status": ("run",),
    "cancel": ("run",),
    "result": ("capsule", "run", "include_failed"),
    "export": ("capsule", "run", "format", "output"),
    "list": ("group", "value", "capsule"),
}

_HANDLERS = {
    **{("analysis", verb): "cmd_analysis" for verb in _ANALYSIS_ARGS},
    ("account", "bootstrap"): "cmd_account_bootstrap",
    ("account", "bootstrap-token"): "cmd_account_bootstrap_token",
    ("account", "recover"): "cmd_account_recover",
    ("account", "list"): "cmd_account_list",
    ("account", "storage"): "cmd_account_storage",
    ("account", "set-storage"): "cmd_account_storage",
    ("account", "create"): "cmd_account_create",
    ("account", "disable"): "cmd_account_disable",
    ("account", "enable"): "cmd_account_enable",
    ("account", "delete"): "cmd_account_delete",
    ("account", "reset"): "cmd_account_reset",
    ("account", "unlock"): "cmd_account_unlock",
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
    ("root", "shared-mount"): "cmd_root_shared_mount",
    ("root", "tls"): "cmd_root_tls",
    ("operator", "list"): "cmd_operator_list",
    ("operator", "show"): "cmd_operator_show",
    ("operator", "readers"): "cmd_operator_readers",
    ("host", "status"): "cmd_host_status",
    ("host", "run"): "cmd_host_run",
    ("host", "service"): "cmd_host_service",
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
    ("remote", "logout"): "cmd_remote_logout",
    ("remote", "use"): "cmd_remote_use",
    ("remote", "list"): "cmd_remote_list",
    ("remote", "show"): "cmd_remote_show",
    ("remote", "remove"): "cmd_remote_remove",
    ("remote", "connect"): "cmd_remote_connect",
    ("remote", "check"): "cmd_remote_check",
    ("help", None): "cmd_help",
}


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
        target_actions=None,
    ):
        self.root = Path(root).expanduser()
        self.data = paths.data_dir(self.root)
        self.secrets = paths.secrets_dir(self.root)
        self.json_output = bool(json_output)
        self.stdin = stdin if stdin is not None else sys.stdin
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self.accounts = Accounts(self.data, self.secrets, execution_root=self.root)
        self.mailbox = Mailbox(self.data)
        self.receipts_store = ReceiptStore(self.data)
        self.session_path = self.data / "root" / "session.json"
        self.mode_path = self.data / "root" / "mode.json"
        try:
            ensure_data_schema(self.data)
        except DataSchemaError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        self.remote_adapter = RemoteAdapter(self.root, self.data)
        self._receipt_account = {}
        self.explicit_token = token
        self.target_actions = target_actions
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
                "account_created_at": account.get("created_at"),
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
        document["account_created_at"] = account.get("created_at")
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
        return os.environ.get("OPERONSI_TICKET") or None

    def _command_ticket_spec(self, command_id):
        """Return the catalog ticket kind for one command (none/command/plan)."""

        command = _catalog_command(command_id)
        if command is None:
            return "none"
        return str(getattr(command, "ticket", "none") or "none")

    def _consume_command_ticket(self, ticket, command_id):
        """Consume the one-shot ticket the catalog requires for this command."""

        spec = self._command_ticket_spec(command_id)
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
            if command_id.startswith("account.") or command_id == "root.update":
                return self.accounts.consume_elevated(ticket, command_id, root_actor=self._receipt_account)
            if command_id == DEPLOY_ASSETS:
                from .command_tasks import current_deployment

                return self.accounts.consume_elevated(
                    ticket, command_id, deploy_actor=self._receipt_account,
                    deployment_sha256=(current_deployment() or {}).get("request_sha256"))
            self.accounts.consume_elevated(ticket, command_id, root_actor=self._receipt_account)
        except AccountsError as error:
            raise CLIError(
                _TICKET_ERROR_CODES.get(error.code, error.code), str(error), EXIT_AUTH
            ) from None

    def _authorize_command(self, args, subcommand, ticket=None):
        """Enforce the catalog's role list and capability for one command.

        Bootstrap and other unauthenticated entry points require an explicit
        anonymous catalog role. See docs/protocol/identity.md.
        """

        command_id = _command_identifier(getattr(args, "command", None), subcommand)
        capability = cli_capability(getattr(args, "command", None), subcommand)
        roles = _command_roles(command_id)
        if capability is None and roles is None:
            return
        if self.load_session() is None:
            if "anonymous" in (roles or ()):
                return
            raise CLIError(
                "not_logged_in",
                "sign in before running %s" % (command_id or "this command"),
                EXIT_AUTH,
            )
        _, account = self.require_session()
        self._receipt_account = account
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
                ("%s requires one of: %s" % (command_id, ", ".join(roles))
                 if roles else "%s is unavailable for all account roles" % command_id),
                EXIT_AUTH,
            )
        if capability is not None and not allows_capability(account, capability):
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
            rows = maintenance.operator_list(
                self.data, library=args.library, library_version=args.library_version,
            )
        except maintenance.MaintenanceError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET, error.details) from None
        payload = {"action": "operator_list", "operators": rows}
        text = _table(
            ["OPERATOR", "LIBRARY", "LIBRARY VERSION", "FORMS IN", "FORMS OUT", "ENTRY"],
            [
                [
                    row.get("operator_id", ""),
                    row.get("library_id", ""),
                    row.get("library_version", ""),
                    row["form_counts"]["inputs"],
                    row["form_counts"]["outputs"],
                    row.get("entry", ""),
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
        try:
            row = maintenance.operator_show(
                self.data, args.operator_id, library=args.library, library_version=args.library_version,
            )
        except maintenance.MaintenanceError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET, error.details) from None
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
        return _print_command_tree(self.stdout, self.json_output)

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
        self._print_new_password(account, result["password"], "Created owner")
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
        if args.set or self.load_session() is not None:
            if self.require_session()[1]["username"] != args.username:
                raise CLIError("forbidden", "Recovery is personal to this account", EXIT_AUTH)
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

    def cmd_account_storage(self, args):
        from .analysis import AnalysisError
        from .workspace_storage import configure, list_storage

        _, caller = self.require_session()
        try:
            if args.account_command == "storage":
                result = {"accounts": list_storage(self.accounts, caller, everyone=args.everyone)}
            else:
                result = configure(self.accounts, caller, args.name, args.created_at, args.storage_bytes,
                                   args.upload_bytes_per_second, args.download_bytes_per_second,
                                   args.monthly_upload_bytes, args.monthly_download_bytes)
        except AccountsError as error:
            raise _map_accounts_error(error)
        except AnalysisError as error:
            raise CLIError(error.code, str(error)) from error
        self.emit(result, text=_json_text(result))
        return EXIT_OK

    def cmd_account_list(self, args):
        _, caller = self.require_session()
        try:
            accounts = self.accounts.list(
                only=None if is_admin(caller) else caller["username"],
            )
        except AccountsError as error:
            raise _map_accounts_error(error)
        accounts = [
            row if row["username"] == caller["username"] else
            {key: row[key] for key in ("username", "role", "status", "created_at", "is_owner", "locked")}
            for row in accounts if row["username"] == caller["username"] or row["role"] == "user" or caller.get("is_owner")
        ]
        rows = [
            [
                item.get("username", ""),
                item.get("role", ""),
                item.get("status", ""),
                item.get("locked", False),
                item.get("created_at", ""),
            ]
            for item in accounts
        ]
        text = _table(["USERNAME", "ROLE", "STATUS", "LOCKED", "CREATED"], rows)
        self.emit({"accounts": accounts}, text)
        return EXIT_OK

    def cmd_account_create(self, args):
        try:
            result = self.accounts.create(args.username, role=args.role, actor=self.require_session()[1])
        except AccountsError as error:
            raise _map_accounts_error(error)
        account = result["account"]
        self._print_new_password(account, result["password"], "Created")
        return EXIT_OK

    def _account_state_change(self, args, method, action):
        try:
            account = method(args.username, actor=self.require_session()[1])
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
        def delete(username, *, actor):
            self.accounts.delete(username, actor=actor)
            return {"username": username}

        return self._account_state_change(args, delete, "deleted")

    def cmd_account_reset(self, args):
        try:
            result = self.accounts.reset(args.username, actor=self.require_session()[1])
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
            account = self.accounts.unlock(args.username, by="cli", actor=self.require_session()[1])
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
        if record and username != record.get("username"):
            raise CLIError("forbidden", "You may only change your own password", EXIT_AUTH)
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
        spec = _catalog_command((args.purpose or "").strip())
        if not spec or spec.ticket != "command" or not role_allows(account, spec.roles):
            raise CLIError("forbidden", "Choose an authorized command for this ticket", EXIT_AUTH)
        password = self._read_password_line(
            "Password: ", explicit_stdin=args.password_stdin
        )
        try:
            self.accounts.verify_password(account["username"], password)
            issued = self.accounts.issue_elevated(account["username"], args.purpose)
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
        target = self.require_session()[1]["username"]
        if args.account != target:
            raise CLIError("forbidden", "You may issue only your own keys", EXIT_AUTH)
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
        username = self.require_session()[1]["username"]
        if args.user is not None and args.user != username:
            raise CLIError("forbidden", "You may list only your own keys", EXIT_AUTH)
        keys = self.accounts.list_mcp_keys(username, include_revoked=args.include_revoked)
        rows = [
            [item["key_id"], item["sub"], item["created_at"], item["expires_at"], "revoked" if item["revoked"] else "active"]
            for item in keys
        ]
        self.emit(
            {"keys": keys},
            _table(["KEY", "ACCOUNT", "CREATED", "EXPIRES", "STATE"], rows),
        )
        return EXIT_OK

    def cmd_mcp_token_revoke(self, args):
        try:
            self.accounts.revoke_mcp_key(args.key_id, username=self.require_session()[1]["username"])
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
            "is_owner": account.get("is_owner", False),
            "status": account.get("status"),
            "locked": account.get("locked", False),
            "expires_at": record.get("expires_at"),
            "created_at": account.get("created_at"),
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
    @staticmethod
    def _version_report():
        from .version import identity

        document = identity()
        payload = {key: document[key] for key in ("product", "build", "data_schema")}
        return payload, "OperonSI {product} (data schema {data_schema})".format(**payload)

    def cmd_version(self, args):
        self.emit(*self._version_report())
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
        if getattr(args, "remote", None) is not None:
            raise CLIError("remote_method_forbidden", "Remote mailbox submission is disabled",
                           EXIT_AUTH, {"method": "mailbox.put"})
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
            raise CLIError(
                "invalid_plan",
                "plan needs a kind or --kind so the mailbox can route it",
                EXIT_USAGE,
            )
        kind = _canonical_kind(module, requested_kind)
        if retired_history_request(module, kind, payload):
            raise CLIError("history_read_only", "Only historical reads and host status are supported here.", EXIT_TARGET)
        ticket = self._command_ticket()
        if ticket:
            self._consume_command_ticket(ticket, "mailbox.put")
        actor = {"account": account.get("username"), "role": account.get("role"),
                 "account_created_at": account.get("created_at")}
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

    def _history_access(self):
        _, account = self.require_session()
        return HistoryAccess(self.accounts, account)

    def cmd_mailbox_ls(self, args):
        access = self._history_access()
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
            if not access.envelope(envelope):
                continue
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
    def _receipts(self, access):
        try:
            return [entry for entry in self.receipts_store.list() if access.receipt(entry)]
        except ReceiptError as error:
            raise CLIError("receipt_corrupt", str(error), EXIT_TARGET)

    def cmd_receipt_ls(self, args):
        receipts = [self.receipts_store.view(item) for item in self._receipts(self._history_access())]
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
        access = self._history_access()
        try:
            receipt = self.receipts_store.get(value)
        except ReceiptError:
            receipt = None
        if receipt is not None and access.receipt(receipt):
            return self.receipts_store.view(receipt)
        return next((self.receipts_store.view(item) for item in reversed(self._receipts(access))
                     if item.get("plan_id") == value), None)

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
        import math

        timeout = args.timeout
        if timeout is None or not math.isfinite(timeout) or timeout < 0:
            raise CLIError("invalid_timeout", "--timeout must be >= 0", EXIT_USAGE)
        session, account = self.require_session()
        access = HistoryAccess(self.accounts, account)
        try:
            receipt = self.receipts_store.wait(
                plan_id=args.plan_id,
                visible=access.receipt,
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
        # A wait can outlast a login or an administrator role.
        current = self.accounts.verify(session["token"])
        if not HistoryAccess(self.accounts, current).receipt(receipt):
            raise CLIError("receipt_unknown", "receipt not found", EXIT_TARGET)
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
            self.emit(payload, "OperonSI root %s (mode %s)" % (payload["version"], payload["mode"]))
            return EXIT_OK
        payload = {
            "version": str(__version__),
            "build": int(_product_build()),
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
                "OperonSI root %s" % payload["version"],
                "  accounts: %s" % payload["accounts"],
                "  modules: %s" % payload["modules"],
                "  mailbox: %s plan(s) in inbox across %s module(s)"
                % (payload["mailbox_backlog"], payload["pending_modules"]),
                "  mode: %s" % payload["mode"],
            ]
        )
        self.emit(payload, "\n".join([text, *_listener_lines(self.root, payload)]))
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
                lines.append("rollback: operonsi root update --rollback")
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

    # -- operator libraries ------------------------------------------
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
        from .analysis import Workspace, AnalysisError
        from .file_browse import public_path
        from .libraries import LibraryError
        from .libraries.adoption import apply

        try:
            ws = Workspace(self.data, self._receipt_account, root=self.root)
            result = apply(ws, public_path(ws, args.file), args.sha256, self.accounts, replace=bool(args.replace))
        except (AnalysisError, LibraryError) as error:
            raise CLIError(error.code, "Cannot install the reviewed shared package", EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("library_io_error", "Cannot read the shared package", EXIT_TARGET) from error
        payload = {"action": "library_install"}
        payload.update(result)
        text = "library installed: %s %s" % (result.get("name"), result.get("version"))
        self.emit(payload, text)
        return EXIT_OK

    @staticmethod
    def _library_supply_text(args, result, summary):
        if args.plan or not result.get("library"):
            source = f"Plan {result['plan_path']}"
        else:
            source = f"Library {result['library']} {result['library_version']}"
        lines = [source]
        if result.get("dest"):
            lines.append(f"Download directory {result['dest']} (installation not checked)")
            links = result.get("link_files", 0)
            if links:
                lines.append(f"{links} local link{'s' if links != 1 else ''} required separately at deployment.")
        else:
            if args.fetched_dir:
                lines.append(f"Download directory {args.fetched_dir}")
            if result.get("store"):
                label = "Root file library" if result.get("store_kind") == "root_files" else "Asset store"
                lines.append(f"{label} {result['store']}")
        lines.append(summary)
        return "\n".join(lines)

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
                account=self._receipt_account,
                concurrency=max(1, int(args.concurrency or 8)),
                resume=bool(args.resume),
                dry_run=bool(args.dry_run),
                only=args.only,
                max_entries=args.max_entries,
                on_progress=progress,
            )
        except LibraryError as error:
            message = str(error)
            if error.code == "asset_plan_empty" and not self.json_output:
                message += ". Use library-installer fetch-status to check for separate local links."
            raise CLIError(error.code, message, EXIT_TARGET) from error
        payload = {"action": "library_assets_fetch"}
        payload.update(result)
        total = result["files_total"]
        if result["dry_run"]:
            planned = result["files_pending"]
            transfers = "transfer" if planned == 1 else "transfers"
            files = "file" if total == 1 else "files"
            summary = f"Dry run. {planned} {transfers} planned for {total} selected {files}."
        else:
            fetched, failed = result["fetched"], result["failed"]
            summary = f"{fetched} downloaded, {total - fetched - failed} reused, {failed} failed. "
            if result["verified"]:
                summary += f"{total}/{total} SHA-256 matches for the selection."
            else:
                summary += "SHA-256 verification incomplete."
        text = self._library_supply_text(args, result, summary)
        self.emit(payload, text)
        return EXIT_OK if result["done"] else EXIT_TARGET

    def cmd_library_installer_verify_assets(self, args):
        from .libraries import LibraryError, verify_library_assets

        try:
            result = verify_library_assets(
                Path(self.data),
                library=args.library,
                version=args.version,
                plan=args.plan,
                dest=args.dest,
                account=self._receipt_account,
                digest_limit=args.digest_limit,
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        payload = {"action": "library_assets_verify"}
        payload.update(result)
        counts, files = result["counts"], result["files"]
        if files:
            matches = sum(
                1 for row in result["results"]
                if row["status"] == "ok" and row["sha256"] and row["observed_sha256"] == row["sha256"]
            )
            summary = (
                f"{matches}/{files} SHA-256 matches, {result['digest_unchecked']} unchecked, "
                f"{files - result['digest_expected']} without SHA-256.\n"
                f"{counts['missing']} missing, {counts['size_mismatch']} size mismatch, "
                f"{counts['digest_mismatch']} digest mismatch."
            )
        else:
            summary = "No download files to verify."
        if counts["no_source"]:
            summary += f" {counts['no_source']} entries without sources."
        if not result["verified"]:
            summary += " Download verification incomplete."
        for row in result["failures"][:5]:
            reason = row["status"].replace("_", " ")
            summary += f"\n{row.get('target') or row['id']} ({reason})."
        if len(result["failures"]) > 5:
            summary += "\nUse --json for all affected files."
        text = self._library_supply_text(args, result, summary)
        self.emit(payload, text)
        return EXIT_OK if result["verified"] else EXIT_TARGET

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
                account=self._receipt_account,
            )
        except LibraryError as error:
            raise CLIError(error.code, str(error), EXIT_TARGET) from error
        payload = {"action": "library_assets_status"}
        payload.update(result)
        expected = result["files_expected"]
        if expected:
            summary = (
                f"{result['files_done']}/{expected} recorded files intact, "
                f"{result['files_verified']}/{expected} SHA-256 matches, "
                f"{result['files_partial']} partial, {result['files_failed']} failed, "
                f"{result['bytes_done']} bytes."
            )
            if result["files_done"] < expected:
                summary += " Use library-installer verify-assets to check files without a download record."
        else:
            summary = "No download files in this plan."
        text = self._library_supply_text(args, result, summary)
        self.emit(payload, text)
        return 0

    def cmd_library_installer_deploy_assets(self, args):
        from .command_tasks import current_deployment
        from .assets import AssetError, managed

        approval = current_deployment()
        if (not approval or not args.plan or args.library or args.version or args.store or args.fetched_dir
                or args.force or args.allow_unverified):
            raise CLIError("permission_denied", "Confirm a root-managed asset plan", EXIT_TARGET)
        try:
            result = managed.deploy(self.root, self.accounts, self._receipt_account,
                                    approval["plan_id"], approval["content_sha256"],
                                    material=args.plan, confirm=not args.dry_run, max_bytes=args.max_bytes,
                                    budget_bytes=args.budget_bytes)
        except AssetError as error:
            raise CLIError(error.code, error.message, EXIT_TARGET) from error
        except OSError as error:
            raise CLIError("asset_unavailable", "Cannot read the root-managed selection", EXIT_TARGET) from error
        payload = {"action": "library_assets_deploy"}
        payload.update(result)
        if approval:
            payload["content_sha256"] = approval["content_sha256"]
        if approval or (args.fetched_dir and args.plan and result.get("store_kind") == "root_files"):
            self._deployed_selection = approval or {key: payload[key] for key in ("plan_id", "content_sha256")}
            self._deployment_artifacts = [
                {"outcome": outcome, **{k: row[k] for k in
                 ("id", "version", "platform", "size", "mode", "code", "sha256") if k in row}}
                for outcome in ("installed", "skipped") for row in result.get(outcome, [])
            ]
        skipped = [row for row in result["skipped"] if row.get("mode") != "existing"]
        existing = len(result["skipped"]) - len(skipped)
        root_preview = result.get("dry_run") and result.get("store_kind") == "root_files"
        if result.get("dry_run"):
            selected = len(result.get("entries", [])) + (existing if root_preview else 0)
            summary = f"Dry run. {selected} {'entry' if selected == 1 else 'entries'} selected"
            if existing:
                summary += f", {existing} already installed"
        else:
            summary = f"{len(result['installed'])} installed now, {existing} already installed"
        summary += f", {len(skipped)} skipped."
        if root_preview:
            downloads = result["network_downloads"]
            summary += f" {downloads} download{'s' if downloads != 1 else ''} planned."
            if downloads:
                if not args.plan:
                    summary += (
                        f"\nSave the selection with asset resolve --library {result['library']} "
                        f"--version {result['library_version']} --operators IDS --save."
                    )
                summary += "\nTo download during deployment, confirm the saved plan in Studio."
        if result.get("unverified"):
            summary += " Some sources lack a declared SHA-256."
        for row in skipped[:5]:
            summary += f"\nSkipped {row['id']} ({row.get('code') or row.get('mode')})."
        if len(skipped) > 5:
            summary += "\nUse --json for all skipped entries."
        self.emit(payload, self._library_supply_text(args, result, summary))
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
        from .libraries import LibraryError, list_libraries, official

        try:
            rows = list_libraries(Path(self.data))
            may_install = allows_capability(self._receipt_account, "library.install")
            if args.official and not may_install:
                raise CLIError("forbidden", "An owner or administrator is required", EXIT_AUTH)
            tree = official.catalog() if args.official else None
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
        result = dict(action="library_list", libraries=rows, table_library=tables)
        lines = [table]
        if may_install:
            result["release_url"] = official.PAGE
            lines.insert(0, official.PAGE)
        if tree:
            result["official"] = tree
            if tree.get("status") == "archive_only":
                lines.append("Verified legacy archive only. No installable OperonSI releases.")
            for group in tree["groups"]:
                lines.append(group["title"]["en"])
                for library in group["libraries"]:
                    lines.append("  " + library["id"])
                    for version in library["versions"]:
                        for item in version["files"]:
                            link = item.get("install") or "archive " + item["url"]
                            lines.append(f"    {version['version']}  {link}")
        self.emit(result, "\n".join(lines))
        return EXIT_OK

    def _public_remote(self, profile):
        return public_profile(profile, can_connect=True)

    def cmd_remote_add(self, args):
        try:
            profile = self.remote_adapter.add(
                args.name, args.channel, target=args.target, ca=args.ca, created_by=self.require_session()[1]["username"],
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
        if profile.get("service_address"):
            lines.append(f"  Verify the service with remote connect {profile['name']} before sign-in.")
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
            profile = self.remote_adapter.require_transport(args.name)
            expected = {}
            root_id = getattr(args, "expected_root_id", None)
            address = getattr(args, "expected_service_address", None)
            if profile["channel"] == "https" or root_id is not None or address is not None:
                if root_id is None and address is None:
                    root_id, address = profile["root_id"], profile["verified_address"]
                if (profile["channel"] != "https" or root_id != profile["root_id"]
                        or address != profile["verified_address"]):
                    raise CLIError("remote_target_changed", "Review the target before signing in", EXIT_TARGET)
                expected = {"expected_root_id": root_id, "expected_service_address": address}
            password = self._read_password_line(
                "Password: ", explicit_stdin=args.password_stdin
            )
            result = self.remote_adapter.login(
                args.name, password, username=getattr(args, "username", None), **expected
            )
        except RemoteError as error:
            raise _map_remote_error(error)
        message = "Remote '%s' signed in as '%s'. Session expires %s." % (
            result["name"], result["account"], result["expires_at"] or "unknown")
        if result.get("analysis_submission"):
            message += " Ready for delegated computation."
        self.emit(result, message)
        return EXIT_OK

    def cmd_remote_logout(self, args):
        _, account = self.require_session()
        if account["username"] != self.remote_adapter.actor:
            raise CLIError("remote_login_required", "Local account changed. Sign in again.", EXIT_AUTH)
        try:
            result = self.remote_adapter.logout(
                args.name, expected_root_id=args.expected_root_id, expected_account=args.expected_account,
                expected_expires_at=args.expected_expires_at, local_only=args.local_only,
            )
        except RemoteError as error:
            raise _map_remote_error(error) from error
        text = (f"Forgot {result['account']} on {result['name']} here only. The remote session may still be active."
                if args.local_only else f"Signed out of {result['account']} on {result['name']}.")
        self.emit(result, text)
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
        can_connect = True
        profiles = [public_profile(p, can_connect=can_connect) for p in profiles]
        rows = [
            [
                profile["name"],
                profile["channel"],
                profile["display_target"],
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
        payload = {"profiles": profiles}
        local = _listener_lines(self.root, payload) if self.load_session() else []
        self.emit(payload, "\n".join([*local, text if rows else "no remote profiles"]))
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
            "target: %s" % profile["display_target"],
            "account: %s" % (profile.get("account") or "-"),
            "state: %s" % profile["state"],
            "next: %s" % (profile["next_action"] or "-"),
            "root_id: %s" % (profile.get("root_id") or "-"),
            "version: %s" % (profile.get("version") or "-"),
            "created_at: %s" % (profile.get("created_at") or "-"),
            "created_by: %s" % (profile.get("created_by") or "-"),
            "last_connected: %s" % (profile.get("last_connected") or "-"),
        ]
        for user, entry in sorted(profile["accounts"].items()):
            lines.append(f"saved account: {user}  expires_at: {entry['expires_at']}")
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
        result.pop("binding", None)
        if result["analysis_submission"] and (self.target_actions is None or "analysis.review" in self.target_actions):
            result["next_action"] = "analysis.review"
        self.emit(result, f"Signed in to {result['name']} ({result['root_id']}) as {result['account']}. "
                  f"Ready for delegated computation. No plan sent.")
        return EXIT_OK

    def cmd_remote_connect(self, args):
        name = _remote_name(args)
        try:
            options = {"confirm_ca_sha256": args.confirm_ca_sha256} if args.confirm_ca_sha256 is not None else {}
            profile = self.remote_adapter.connect(name, **options)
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
        public = self._public_remote(profile)
        if public["channel"] == "https" and public["next_action"] == "remote.login":
            text += f"\n  Sign in with remote login {name} --username USER using your remote OperonSI account."
        self.emit(public, text)
        return EXIT_OK

    def _emit_analysis(self, args, payload, session):
        directory = getattr(args, "output_dir", None)
        if directory is not None:
            from .analysis import AnalysisError
            from .analysis_export import save_capsule_export, save_export, save_graph_export

            current, _ = self.require_session()
            if current["token"] != session["token"]:
                raise CLIError("not_logged_in", "Local session changed. Sign in again.", EXIT_AUTH)
            try:
                from .analysis import Workspace
                protected = (self.secrets,)
                workspace = Workspace(self.data, self._receipt_account, root=self.root)
                if getattr(args, "analysis_command", None) == "export-capsule":
                    payload = save_capsule_export(payload, directory, protected=protected, workspace=workspace)
                elif getattr(args, "analysis_command", None) == "export-graph":
                    payload = save_graph_export(payload, directory, protected=protected, workspace=workspace)
                else:
                    payload = save_export(payload, directory, named=getattr(args, "format", None) == "json",
                                          output=getattr(args, "output", None), protected=protected, workspace=workspace)
            except AnalysisError as error:
                raise CLIError(error.code, str(error)) from error
        self.emit(payload, text=_json_text(payload))
        return EXIT_OK

    def cmd_analysis(self, args):
        from .analysis import AnalysisError, Workspace, discover, read_csv_stream

        session, account = self.require_session()
        verb = args.analysis_command
        try:
            workspace = Workspace(self.data, account, root=self.root)
            fields = {field: getattr(args, field) for field in _ANALYSIS_ARGS[verb]}
            if getattr(args, "capsule_file", None) is not None:
                from .analysis_export import read_capsule_file

                fields["plan"] = read_capsule_file(args.capsule_file)
            if getattr(args, "graph_file", None) is not None:
                from .analysis_export import read_graph_file

                fields["document"] = read_graph_file(args.graph_file)
            field = next((key for key in _ANALYSIS_JSON_STDIN if getattr(args, key + "_stdin", False)), None)
            if field == "plan":
                from .capsules import exchange

                try:
                    fields[field] = exchange.read_stream(getattr(self.stdin, "buffer", self.stdin))
                except (OSError, ValueError) as error:
                    raise AnalysisError("invalid_plan", "Cannot read a .opcapsule file or its data URI from stdin") from error
            elif field is not None:
                from .analysis import _MAX_EXCHANGE_RECORD, _MAX_GRAPH, _MAX_INPUT

                kind = "graph" if field == "document" else field
                limit = {"graph": _MAX_GRAPH, "inputs": _MAX_INPUT, "reference": _MAX_EXCHANGE_RECORD}[kind]
                try:
                    raw = getattr(self.stdin, "buffer", self.stdin).read(limit + 1)
                    data = raw.encode("utf-8") if isinstance(raw, str) else raw
                    if len(data) > limit:
                        raise AnalysisError("invalid_" + kind, f"JSON exceeds {limit} bytes")
                    # Exchange readers count a single leading BOM against the size limit.
                    fields[field] = data.decode("utf-8" if field in ("reference", "document") else "utf-8-sig")
                except (OSError, ValueError) as error:
                    raise AnalysisError("invalid_" + kind, f"Cannot read UTF-8 {kind} JSON from stdin") from error
            elif getattr(args, "csv_stdin", False) and verb == "stage-file":
                from .table_data import read_input

                fields["csv"] = read_input(self.stdin)
            elif getattr(args, "csv_stdin", False):
                csv = read_csv_stream(self.stdin)
                if "csv" in fields:
                    fields["csv"] = csv
                else:
                    fields["inputs"] = json.dumps({"csv": csv}, ensure_ascii=False, separators=(",", ":"))
            if verb == "save" and fields["files"] is not None:
                fields["files"] = _file_selection(fields["files"])
            if verb in ("asset-requests", "save-asset-request"):
                from . import analysis_asset_requests

                def current_admin():
                    current, actor = self.require_session()
                    if (current["token"] != session["token"] or actor["username"] != workspace.username
                            or actor["created_at"] != workspace.created_at or actor["role"] != account["role"]
                            or not is_admin(actor) or actor.get("locked") or actor.get("status") != "active"):
                        raise CLIError("not_logged_in", "Administrator session changed. Sign in again.", EXIT_AUTH)
                    return actor

                payload = analysis_asset_requests.manage(
                    self.root, self.accounts, current_admin, save=verb == "save-asset-request", **fields)
            elif verb in ("verify-assets", "request-plan"):
                from . import analysis_asset_requests, root_state
                from .assets import inspection, saved

                def current_access():
                    current, actor = self.require_session()
                    if (current["token"] != session["token"] or actor["username"] != workspace.username
                            or actor["created_at"] != workspace.created_at or actor["role"] != account["role"]
                            or actor.get("locked") or actor.get("status") != "active"):
                        raise CLIError("not_logged_in", "Local session changed. Sign in again.", EXIT_AUTH)
                    return saved.PlanAccess(self.accounts, actor, root_state.runtime_fingerprint(self.root, self.data) or "", root=self.root)

                action = analysis_asset_requests.submit if verb == "request-plan" else inspection.verify
                payload = action(self.data, authorize=current_access, **fields)
            elif verb == "stage-file":
                from .table_data import stage

                def authorize():
                    current, actor = self.require_session()
                    if (current["token"] != session["token"] or actor["username"] != workspace.username
                            or actor["created_at"] != workspace.created_at or not is_admin(actor)
                            or actor.get("locked")):
                        raise CLIError("not_logged_in", "Administrator session changed. Sign in again.", EXIT_AUTH)

                payload = stage(workspace, authorize=authorize, **fields)
            elif verb in ("files", "inspect", "import-csv", "build-files"):
                from . import analysis_files

                if verb == "files":
                    payload = analysis_files.list_files(workspace, args.path or "", graph_inputs=args.graph_inputs)
                elif verb == "inspect":
                    payload = analysis_files.inspect_file(workspace, args.path, graph_inputs=args.graph_inputs)
                elif verb == "import-csv":
                    payload = analysis_files.import_csv(workspace, args.path, fields["csv"])
                else:
                    payload = analysis_files.build(workspace, args.revision, _file_selection(args.files),
                                                   local_inputs=args.local_inputs, binding_sha256=args.binding_sha256)
            elif verb in ("submit", "jobs", "status", "cancel"):
                from .analysis_queue import LocalQueue

                if verb == "jobs":
                    fields["local_only"] = fields["expanded"]
                payload = getattr(LocalQueue(self.accounts, account), verb)(**fields)
            elif verb in ("review", "delegate", "collect", "cancel-remote", "request-assets"):
                from .analysis_delegation import Outbox

                if self.remote_adapter.actor != account["username"]:
                    raise CLIError("not_logged_in", "Local account changed. Sign in again.", EXIT_AUTH)
                action = "request_assets" if verb == "request-assets" else verb
                payload = Outbox(workspace).transfer(self.remote_adapter, action, **fields)
            else:
                payload = (discover(data=self.data, **fields) if verb == "discover"
                           else getattr(workspace, verb.replace("-", "_"))(**fields))
        except RemoteError as error:
            raise _map_remote_error(error) from error
        except AnalysisError as error:
            raise CLIError(error.code, str(error), details=error.details) from error
        except OSError as error:
            raise CLIError("analysis_io_error", "Cannot read or write local analysis storage") from error
        return self._emit_analysis(args, payload, session)

    def cmd_root_targets(self, args):
        from .analysis import Workspace, table_library
        from .root_inventory import inventory

        session = self.load_session()
        role = (session or {}).get("role") or "anonymous"
        account = (session or {}).get("username") or ""
        try:
            root_id = self.remote_adapter.local_root_id()
        except RemoteError:
            root_id = ""

        def allowed(action):
            return self.target_actions is None or action in self.target_actions

        try:
            local_doc = inventory(self.data, account=account, role=role, root_id=root_id,
                                  include_capsules=bool(account) and allowed("capsule.list"))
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
            "next_action": None,
            "local": True,
            "channel": "local",
            "account": account,
            "role": role,
            "admin": role == "admin",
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
            if allowed("analysis.list"):
                identity = {"username": account, "role": role, "created_at": session["account_created_at"]}
                local["analysis_history"] = Workspace(self.data, identity, root=self.root).history_state()
            if local.get("analysis_history") == "present":
                local["next_action"] = "analysis.list"
            elif local.get("capsules") and allowed("capsule.list"):
                local["next_action"] = "capsule.list"
            elif local.get("analysis_history") != "unavailable":
                if allowed("analysis.discover"):
                    local["next_action"] = "analysis.discover"
                elif allowed("analysis.list"):
                    local["next_action"] = "analysis.list"
        payload = {"schema": "root-targets/1", "targets": [local]}
        lines = _listener_lines(self.root, payload) if session else []
        lines.append(f"Current workspace ({local['state']}), account {account}")
        self.emit(payload, "\n".join(lines))
        return EXIT_OK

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
        account = self._receipt_account.get("username") or ""
        target, extra = "local", {}
        plan_ref = None
        artifacts = []
        if command_id == DEPLOY_ASSETS:
            from .command_tasks import current_deployment

            plan_ref = current_deployment()
            if plan_ref:
                extra.update(task_id=plan_ref["task_id"], request_id=plan_ref["request_id"])
            if state == "succeeded" and self._deployed_selection:
                plan_ref = self._deployed_selection
                artifacts = self._deployment_artifacts
        if account == self._receipt_account.get("username") and self._receipt_account.get("created_at"):
            extra["account_created_at"] = self._receipt_account["created_at"]
        try:
            self.receipts_store.write(
                command=command_id,
                target=target,
                run_id=None,
                extra=extra,
                state=state,
                plan_id=plan_ref["plan_id"] if plan_ref else "",
                plan_sha256=plan_ref["content_sha256"] if plan_ref else "",
                steps=[],
                artifacts=artifacts,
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
        self._receipt_account = {}
        self._deployed_selection = None
        command_id = _command_identifier(args.command, subcommand)
        mutating = _command_mutates(command_id)
        started_at = _receipt_timestamp()
        try:
            self._authorize_command(args, subcommand, ticket=self._command_ticket())
            if self._receipt_account and command_id.startswith(("root.", "analysis.", "library-installer.", "mailbox.")):
                from .analysis import AnalysisError, Workspace
                from .file_browse import command_paths
                try:
                    command_paths(Workspace(self.data, self._receipt_account, root=self.root), command_id, args)
                except (AccountsError, AnalysisError, OSError, ValueError, RuntimeError):
                    raise CLIError("permission_denied", "Choose a file in an authorized workspace", EXIT_AUTH) from None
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
        "analysis.jobs",
        "analysis.status",
        "analysis.files",
        "analysis.inspect",
        "analysis.export-capsule",
        "analysis.inspect-capsule",
        "analysis.compare",
        "analysis.trace",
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
        "run.journal",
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
#: verbs that are spread over two modules (build and install).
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
    # Run one module-owned family command (e.g. ``asset list``).
    from . import module_cli

    family = rest[0]
    verb = rest[1] if len(rest) > 1 and not rest[1].startswith("-") else None
    module = _family_module(family, verb)
    family_help = len(rest) == 2 and rest[1] in ("help", "--help", "-h")
    command_help = len(rest) == 3 and verb is not None and rest[2] in ("--help", "-h")
    if module and (family_help or command_help):
        # Built-in help must also work before the user has created a root.
        try:
            _, manifest = module_cli.resolve_module(None, module)
            commands = [module_cli.resolve_command(manifest, verb)] if command_help else manifest["commands"]
        except module_cli.ModuleError as error:
            code = "unknown_command" if error.code == "tool_not_found" else error.code
            raise CLIError(code, error.message, EXIT_TARGET) from error
        tree = module_cli.format_help(manifest, commands)
        if json_output:
            tree = _json_text({"module": module, "commands": [c["name"] for c in commands], "tree": tree})
        _write_stream(stdout, tree)
        return EXIT_OK

    app = RootApp(
        root if root is not None else _default_root(),
        token=token,
        ticket=ticket,
        json_output=json_output,
        stdout=stdout, stderr=stderr,
    )
    if module is None or verb is None:
        raise CLIError(
            "usage_error",
            "usage: operonsi %s <command> [--file PLAN.json]" % family,
            EXIT_USAGE,
        )
    command_id = "%s.%s" % (module, verb)
    roles = _command_roles(command_id)
    if roles is None:
        raise CLIError("unknown_command", "%s is not in the command catalog" % command_id, EXIT_TARGET)
    if app.load_session() is None:
        if (app.data / "accounts" / "accounts.json").exists() and "anonymous" not in (roles or ()):
            raise CLIError(
                "not_logged_in",
                "sign in before running %s" % command_id,
                EXIT_AUTH,
            )
    else:
        _, account = app.require_session()
        app._receipt_account = account
        if roles is not None and "anonymous" not in roles and not role_allows(account, roles):
            raise CLIError(
                "forbidden",
                ("%s requires one of: %s" % (command_id, ", ".join(roles))
                 if roles else "%s is unavailable for all account roles" % command_id),
                EXIT_AUTH,
            )
    if family == "run":
        return _read_run_history(app, verb, rest[2:])
    if family in ("graph", "capsule", "env"):
        return _read_module_history(app, module, verb, rest[2:])
    app._consume_command_ticket(app._command_ticket(), command_id)
    started_at = _receipt_timestamp()
    # The command name can differ from the module's receipt kind. Only
    # receipts from this invocation count, including for concurrent callers.
    with app.receipts_store.capture_ids(forward=True) as published:
        try:
            code = module_cli.dispatch(
                app.root, [module] + rest[1:], session=app.load_session(), stdout=app.stdout, stderr=app.stderr
            )
        except Exception:
            if not published and not published.claimed:
                app._record_command_receipt(
                    command_id, state="failed", started_at=started_at,
                    error={"code": "command_failed", "message": "command raised"},
                )
            raise
        if not published and not published.claimed:
            app._record_command_receipt(
                command_id,
                state="succeeded" if code == EXIT_OK else "failed",
                started_at=started_at,
            )
    return code


def _read_module_history(app, module, verb, argv):
    """Query the built-in handler without persisting another copy of the history."""
    import io
    from . import module_cli, root_modules

    _, account = app.require_session()
    try:
        _, manifest = module_cli.resolve_module(None, module)
        command = module_cli.resolve_command(manifest, verb)
        payload = module_cli.build_payload(command, argv)
    except module_cli.ModuleError as error:
        raise CLIError(error.code, error.message, error.exit_code) from error
    result = root_modules.handle(payload, {
        "root": app.root, "data": app.data, "module": module, "plan_type": command["kind"],
        "account": account["username"], "role": account["role"], "console": io.StringIO(),
    })
    if result["status"] != "succeeded":
        raise CLIError(result["code"], result["message"], EXIT_TARGET)
    app.emit({"status": "ok", "receipt": {"detail": result}}, _json_text(result))
    return EXIT_OK


def _history_id(verb, argv):
    if verb not in ("status", "journal"):
        raise CLIError("unknown_command", "Only historical run queries are available", EXIT_TARGET)
    if len(argv) == 1 and argv[0].startswith("--run="):
        run_id = argv[0].partition("=")[2]
    elif len(argv) == 2 and argv[0] == "--run" and not argv[1].startswith("--"):
        run_id = argv[1]
    else:
        raise CLIError("usage_error", "usage: operonsi run %s --run RUN" % verb, EXIT_USAGE)
    return run_id


def _read_run_history(app, verb, argv):
    from . import run_service
    from .root_state import root_fingerprint

    run_id = _history_id(verb, argv)
    _, account = app.require_session()
    try:
        record = run_service.read_history(
            app.data, run_id, account=account["username"], role=account["role"],
            root_id=root_fingerprint(app.root),
        )
        if verb == "status":
            payload = {"schema": "run/1", "action": "run_status", "run": record}
            text = "%s %s" % (record["run_id"], record["status"])
        else:
            events = run_service.journal_events(app.data, run_id)
            payload = {"schema": "journal/1", "action": "run_journal", "run_id": run_id, "events": events}
            text = "\n".join("%s step=%s %s" % (row["event"], row["step"], row["state"]) for row in events)
    except run_service.RunError as error:
        raise CLIError(error.code, error.message, error.exit_code) from error
    app.emit({"status": "ok", "receipt": {"detail": payload}}, text)
    return EXIT_OK


def _root_command_names(parser):
    """Return the top-level command names the root parser accepts."""
    for action in parser._actions:
        choices = getattr(action, "choices", None)
        if action.dest == "command" and choices:
            return set(choices)
    return set()


def main(argv=None, stdin=None, *, stdout=None, stderr=None, target_actions=None, local_output=False):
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

    from .url_operations import retired
    if len(rest) > 1 and retired(rest[0] + "." + rest[1]):
        _report_bootstrap_error(CLIError("unknown_command", "This command is unavailable", EXIT_USAGE), json_output, stderr)
        return EXIT_USAGE
    if (
        len(rest) > 1
        and rest[0] == "remote"
        and ("remote." + rest[1]) in _REMOVED_REMOTE_COMMANDS
    ):
        error = _removed_remote_error("remote." + rest[1])
        _report_bootstrap_error(error, json_output, stderr)
        return error.exit_code
    if rest in (["--help"], ["-h"], ["help"]):
        return _print_command_tree(stdout, json_output)
    parser = _build_parser(stdout, stderr, local_output=local_output)
    if not rest:
        _write_stream(stdout, COMMAND_TREE.rstrip())
        return EXIT_USAGE
    if rest[0] in ("--version", "-V"):
        _, text = RootApp._version_report()
        _write_stream(stdout, text)
        return EXIT_OK
    if rest[0] == "host" and len(rest) > 1 and rest[1] == "serve":
        from . import serve as serve_module

        serve_parser = argparse.ArgumentParser(prog="operonsi host serve")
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
            _report_bootstrap_error(error, json_output, stderr)
            return error.exit_code
    if rest[0] not in _root_command_names(parser):
        error = CLIError("unknown_command", "%s is not in the command catalog" % rest[0], EXIT_TARGET)
        _report_bootstrap_error(error, json_output, stderr)
        return error.exit_code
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
            target_actions=target_actions,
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
    from .entry import main as product_main
    sys.exit(product_main())
