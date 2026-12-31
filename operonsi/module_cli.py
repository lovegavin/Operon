"""Manifest-driven module command line for one OperonSI root.

The root shell only knows shell commands (login, account, mailbox, receipt,
module, ...).  Every business command belongs to a module interpreter and is
described by that module manifest::

    operonsi/module_manifests/<module>/<version>/module.json    # built in
    <root>/modules/<module>/<version>/module.json             # per root

A runtime manifest with the same module and version replaces the built-in one;
new versions are merged and the highest version wins unless
``--module-version`` asks for another one.  Adding a module or a version is
therefore a manifest edit: no root code changes.

The plan object is either the JSON document given with ``file_flag`` or a
payload built from the inline arguments; inline arguments override keys of the
file.  :func:`dispatch` submits one envelope through
:class:`operonsi.mailbox.Mailbox` with the session identity and prints a JSON
summary.

A command runs synchronously: the module command line submits the plan, the
root claims exactly that envelope, executes it through the same handler as
``operonsi host run`` and appends the receipt summary to the JSON answer.
``--submit-only`` keeps the old submit-and-return behaviour for scripts that
drive the mailbox themselves.

Exit codes: 0 success, 1 plan failed, 2 usage, 3 module/tool not found,
4 invalid plan, 5 permission.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Mapping

from .authorization import HISTORY_MODULES, retired_history_request, retired_slot_request
from .mailbox import Mailbox, MailboxError

MANIFEST_SCHEMA = "operonsi.module/1"
MANIFEST_PROTOCOL = 1
MANIFEST_NAME = "module.json"
RUNTIME_MODULES_DIR = "modules"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_PLAN = 4
EXIT_PERMISSION = 5

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_FLAG_PATTERN = re.compile(r"^--[a-z0-9][a-z0-9-]*$")
_KIND_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_ARG_TYPES = ("string", "integer", "number", "boolean", "json", "path")
_FILE_FLAGS = ("--file", "--plan", "--requirements", "--lock")
_VALUE_OPTIONS = ("--root", "--module-version", "--token")


class ModuleError(Exception):
    """One module command failure with the CLI exit code it maps to."""

    def __init__(self, code, message, exit_code=EXIT_PLAN, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.details = details


def builtin_manifest_root() -> Path:
    """Directory of the manifests shipped with this OperonSI installation."""
    return Path(__file__).resolve().parent / "module_manifests"


def _manifest_bases(root):
    bases = [builtin_manifest_root()]
    if root is not None:
        bases.append(Path(root).expanduser() / RUNTIME_MODULES_DIR)
    return bases


def _iter_manifest_files(base):
    if not base.is_dir():
        return
    for module_dir in sorted(base.iterdir()):
        if module_dir.name.lower() in HISTORY_MODULES and base != builtin_manifest_root():
            continue
        if retired_slot_request(module_dir.name):
            continue
        if not module_dir.is_dir() or not _NAME_PATTERN.fullmatch(module_dir.name):
            continue
        for version_dir in sorted(module_dir.iterdir()):
            if not version_dir.is_dir() or not _NAME_PATTERN.fullmatch(version_dir.name):
                continue
            manifest = version_dir / MANIFEST_NAME
            if manifest.is_file():
                yield module_dir.name, version_dir.name, manifest


def _require(condition, message):
    if not condition:
        raise ModuleError("manifest_invalid", message, EXIT_PLAN)


def validate_manifest(document, *, module=None, version=None, source="<manifest>"):
    """Validate one manifest document and return a normalized copy."""
    _require(isinstance(document, dict), "%s: manifest must be a JSON object" % source)
    _require(
        document.get("schema") == MANIFEST_SCHEMA,
        "%s: schema must be %r" % (source, MANIFEST_SCHEMA),
    )
    identifier = document.get("id")
    _require(
        isinstance(identifier, str) and bool(_NAME_PATTERN.fullmatch(identifier)),
        "%s: id must be a module name" % source,
    )
    _require(not retired_slot_request(identifier), "%s: retired module" % source)
    declared = document.get("version")
    _require(
        isinstance(declared, str) and bool(_NAME_PATTERN.fullmatch(declared)),
        "%s: version must be a version name" % source,
    )
    if module is not None:
        _require(
            identifier == module,
            "%s: id %r does not match directory %r" % (source, identifier, module),
        )
    if version is not None:
        _require(
            declared == version,
            "%s: version %r does not match directory %r" % (source, declared, version),
        )
    protocol = document.get("protocol")
    _require(
        isinstance(protocol, int)
        and not isinstance(protocol, bool)
        and protocol == MANIFEST_PROTOCOL,
        "%s: protocol must be %d" % (source, MANIFEST_PROTOCOL),
    )
    summary = document.get("summary")
    _require(
        isinstance(summary, str) and bool(summary.strip()),
        "%s: summary must be a non-empty string" % source,
    )
    raw_commands = document.get("commands")
    _require(isinstance(raw_commands, list), "%s: commands must be a list" % source)
    commands = []
    names = set()
    for index, raw in enumerate(raw_commands):
        command = _validate_command(raw, "%s: commands[%d]" % (source, index))
        _require(
            not retired_history_request(identifier, command["kind"], {"command": command["name"]}),
            "%s: only historical reads and host status are supported here" % source,
        )
        _require(
            command["name"] not in names,
            "%s: duplicate command %r" % (source, command["name"]),
        )
        names.add(command["name"])
        commands.append(command)
    return {
        "schema": MANIFEST_SCHEMA,
        "id": identifier,
        "version": declared,
        "protocol": MANIFEST_PROTOCOL,
        "summary": summary.strip(),
        "commands": commands,
    }


def _validate_command(raw, where):
    _require(isinstance(raw, dict), "%s: command must be an object" % where)
    name = raw.get("name")
    _require(
        isinstance(name, str) and bool(_NAME_PATTERN.fullmatch(name)),
        "%s: invalid command name" % where,
    )
    summary = raw.get("summary", "")
    _require(isinstance(summary, str), "%s: summary must be a string" % where)
    kind = raw.get("kind")
    _require(
        isinstance(kind, str) and bool(_KIND_PATTERN.fullmatch(kind)),
        "%s: kind %r is not a valid plan type token" % (where, kind),
    )
    _require(not retired_slot_request(name, kind), "%s: retired command" % where)
    file_flag = raw.get("file_flag")
    if file_flag is not None:
        _require(
            file_flag in _FILE_FLAGS,
            "%s: file_flag must be one of %s" % (where, ", ".join(_FILE_FLAGS)),
        )
    file_required = raw.get("file_required", False)
    _require(isinstance(file_required, bool), "%s: file_required must be a boolean" % where)
    _require(
        file_flag is not None or not file_required,
        "%s: file_required needs a file_flag" % where,
    )
    raw_args = raw.get("args", [])
    _require(isinstance(raw_args, list), "%s: args must be a list" % where)
    args = []
    flags = set()
    for index, item in enumerate(raw_args):
        arg = _validate_arg(item, "%s.args[%d]" % (where, index))
        _require(
            arg["flag"] not in flags,
            "%s: duplicate flag %r" % (where, arg["flag"]),
        )
        if file_flag is not None:
            _require(
                arg["flag"] != file_flag,
                "%s: an argument reuses the plan file flag %r" % (where, file_flag),
            )
        flags.add(arg["flag"])
        args.append(arg)
    return {
        "name": name,
        "summary": summary.strip(),
        "kind": kind,
        "file_flag": file_flag,
        "file_required": file_required,
        "args": args,
    }


def _validate_arg(raw, where):
    _require(isinstance(raw, dict), "%s: argument must be an object" % where)
    name = raw.get("name")
    _require(
        isinstance(name, str) and bool(_NAME_PATTERN.fullmatch(name)),
        "%s: invalid payload name" % where,
    )
    flag = raw.get("flag")
    _require(
        isinstance(flag, str) and bool(_FLAG_PATTERN.fullmatch(flag)),
        "%s: invalid flag" % where,
    )
    required = raw.get("required", False)
    _require(isinstance(required, bool), "%s: required must be a boolean" % where)
    arg_type = raw.get("type", "string")
    _require(
        arg_type in _ARG_TYPES,
        "%s: type must be one of %s" % (where, ", ".join(_ARG_TYPES)),
    )
    help_text = raw.get("help", "")
    _require(isinstance(help_text, str), "%s: help must be a string" % where)
    return {
        "name": name,
        "flag": flag,
        "required": required,
        "type": arg_type,
        "help": help_text,
    }


def load_manifest(path, *, module=None, version=None):
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ModuleError(
            "manifest_invalid", "cannot read %s: %s" % (path, error), EXIT_PLAN
        ) from error
    try:
        document = json.loads(text)
    except ValueError as error:
        raise ModuleError(
            "manifest_invalid", "%s: invalid JSON: %s" % (path, error), EXIT_PLAN
        ) from error
    return validate_manifest(
        document, module=module, version=version, source=str(path)
    )


def discover(root=None, *, strict=False):
    """Return ``{module: {version: manifest}}`` from built-in and runtime files.

    The runtime directory ``<root>/modules`` is scanned after the built-in
    directory, so a manifest with the same module and version replaces the
    built-in one.  Invalid manifests are skipped unless ``strict`` is true.
    """
    catalog = {}
    for base in _manifest_bases(root):
        for module, version, path in _iter_manifest_files(base):
            try:
                manifest = load_manifest(path, module=module, version=version)
            except ModuleError:
                if strict:
                    raise
                continue
            catalog.setdefault(module, {})[version] = manifest
    return catalog


def _module_directory(root, module):
    for base in _manifest_bases(root):
        if (base / module).is_dir():
            return True
    return False


def _version_key(version):
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"[._-]", version)
        if part
    )


def select_version(versions, requested=None):
    """Return the requested version, else the highest one available."""
    available = sorted(versions, key=_version_key)
    if not available:
        raise ModuleError(
            "module_not_found", "no module manifest is available", EXIT_NOT_FOUND
        )
    if requested is None:
        return available[-1]
    if requested not in versions:
        raise ModuleError(
            "module_version_not_found",
            "no manifest for version %r; available: %s"
            % (requested, ", ".join(available)),
            EXIT_NOT_FOUND,
            {"available": available},
        )
    return requested


def resolve_module(root, module, version=None):
    """Return ``(version, manifest)`` for one module name."""
    catalog = discover(root)
    versions = catalog.get(module)
    if not versions:
        if not retired_slot_request(module) and _module_directory(root, module):
            raise ModuleError(
                "manifest_invalid",
                "module %r has no valid manifest in its directory" % module,
                EXIT_PLAN,
            )
        raise ModuleError(
            "module_not_found", "no module named %r" % module, EXIT_NOT_FOUND
        )
    chosen = select_version(versions, version)
    return chosen, versions[chosen]


def resolve_command(manifest, name):
    """Return one command of a manifest or fail with ``tool_not_found``."""
    for command in manifest["commands"]:
        if command["name"] == name:
            return command
    available = ", ".join(command["name"] for command in manifest["commands"])
    raise ModuleError(
        "tool_not_found",
        "module %r has no command %r; available: %s"
        % (manifest["id"], name, available or "<none>"),
        EXIT_NOT_FOUND,
        {"available": [command["name"] for command in manifest["commands"]]},
    )


def candidate_module(argv):
    """Return the first bare word, skipping global options and their values."""
    index = 0
    while index < len(argv):
        item = argv[index]
        if item in _VALUE_OPTIONS:
            index += 2
            continue
        if item.startswith("--") and item.split("=", 1)[0] in _VALUE_OPTIONS:
            index += 1
            continue
        if item.startswith("-"):
            index += 1
            continue
        return item
    return None


def has_module(root, module):
    """True when ``module`` has at least one manifest under ``root``."""
    return module in discover(root)


def _parse_globals(argv):
    options = {
        "root": None,
        "module_version": None,
        "token": None,
        "json": False,
        "help": False,
        "submit_only": False,
    }
    rest = []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item in _VALUE_OPTIONS:
            if index + 1 >= len(argv):
                raise ModuleError(
                    "usage_error", "%s requires a value" % item, EXIT_USAGE
                )
            options[item[2:].replace("-", "_")] = argv[index + 1]
            index += 2
            continue
        if item.startswith("--") and item.split("=", 1)[0] in _VALUE_OPTIONS:
            key, value = item.split("=", 1)
            if not value:
                raise ModuleError(
                    "usage_error", "%s requires a value" % key, EXIT_USAGE
                )
            options[key[2:].replace("-", "_")] = value
            index += 1
            continue
        if item == "--json":
            options["json"] = True
            index += 1
            continue
        if item == "--submit-only":
            options["submit_only"] = True
            index += 1
            continue
        if item in ("-h", "--help"):
            options["help"] = True
            index += 1
            continue
        rest.append(item)
        index += 1
    return options, rest


def _convert_value(flag, value, arg_type):
    if arg_type in ("string", "path"):
        return value
    if arg_type == "integer":
        try:
            return int(value)
        except ValueError:
            raise ModuleError(
                "usage_error", "%s expects an integer" % flag, EXIT_USAGE
            ) from None
    if arg_type == "number":
        try:
            return float(value)
        except ValueError:
            raise ModuleError(
                "usage_error", "%s expects a number" % flag, EXIT_USAGE
            ) from None
    if arg_type == "boolean":
        lowered = value.lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
        raise ModuleError("usage_error", "%s expects a boolean" % flag, EXIT_USAGE)
    if arg_type == "json":
        try:
            return json.loads(value)
        except ValueError as error:
            raise ModuleError(
                "usage_error", "%s is not valid JSON: %s" % (flag, error), EXIT_USAGE
            ) from error
    raise ModuleError(
        "usage_error", "%s has an unknown type %r" % (flag, arg_type), EXIT_USAGE
    )


def _read_plan(path):
    try:
        text = Path(path).expanduser().read_text(encoding="utf-8")
    except OSError as error:
        raise ModuleError(
            "invalid_plan", "cannot read plan file %s: %s" % (path, error), EXIT_PLAN
        ) from error
    try:
        payload = json.loads(text)
    except ValueError as error:
        raise ModuleError(
            "invalid_plan", "plan file is not valid JSON: %s" % error, EXIT_PLAN
        ) from error
    if not isinstance(payload, dict):
        raise ModuleError(
            "invalid_plan", "plan file must contain a JSON object", EXIT_PLAN
        )
    return payload


def build_payload(command, tokens, *, workspace=None):
    """Build the plan object from the plan file and the inline arguments."""
    specs = {arg["flag"]: arg for arg in command["args"]}
    file_flag = command["file_flag"]
    inline = {}
    plan_file = None
    seen = set()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if not token.startswith("--"):
            raise ModuleError(
                "usage_error", "unexpected argument %r" % token, EXIT_USAGE
            )
        if "=" in token:
            flag, value = token.split("=", 1)
        else:
            flag, value = token, None
        if flag == file_flag:
            if plan_file is not None:
                raise ModuleError(
                    "usage_error", "%s was given twice" % file_flag, EXIT_USAGE
                )
            if value is None:
                if index + 1 >= len(tokens):
                    raise ModuleError(
                        "usage_error", "%s requires a PATH" % file_flag, EXIT_USAGE
                    )
                value = tokens[index + 1]
                index += 1
            plan_file = value
            index += 1
            continue
        if command["kind"] == "graph-show" and flag in seen:
            raise ModuleError("usage_error", "%s was given twice" % flag, EXIT_USAGE)
        spec = specs.get(flag)
        if spec is None:
            raise ModuleError(
                "usage_error",
                "unknown option %r for command %r" % (flag, command["name"]),
                EXIT_USAGE,
            )
        if spec["type"] == "boolean" and value is None:
            inline[spec["name"]] = True
        else:
            if value is None:
                if index + 1 >= len(tokens):
                    raise ModuleError(
                        "usage_error", "%s requires a VALUE" % flag, EXIT_USAGE
                    )
                index += 1
                value = tokens[index]
            if command["kind"] == "graph-show" and flag == "--revision":
                if not re.fullmatch(r"[1-9][0-9]{0,18}", value):
                    raise ModuleError("usage_error", "Invalid graph revision", EXIT_USAGE)
            inline[spec["name"]] = _convert_value(flag, value, spec["type"])
        seen.add(flag)
        index += 1
    missing = [
        arg["flag"]
        for arg in command["args"]
        if arg["required"] and arg["flag"] not in seen
    ]
    if missing:
        raise ModuleError(
            "usage_error",
            "missing required option(s): %s" % ", ".join(missing),
            EXIT_USAGE,
        )
    if plan_file is None:
        if command["file_required"]:
            raise ModuleError(
                "invalid_plan",
                "command %r requires a plan file: %s PLAN.json"
                % (command["name"], file_flag),
                EXIT_PLAN,
            )
        return inline
    if workspace is not None:
        from .analysis import AnalysisError
        from .file_browse import checked_file
        try:
            plan_file = checked_file(workspace, plan_file)
        except (AnalysisError, OSError, RuntimeError, ValueError):
            raise ModuleError("permission_denied", "Choose a plan in your workspace", EXIT_PERMISSION) from None
    payload = _read_plan(plan_file)
    payload.update(inline)
    return payload


def actor_from_session(session):
    """Return ``(actor, token)`` for one already authenticated session.

    ``session`` is the mapping the entry point builds from
    :meth:`operonsi.root_cli.RootApp.load_session` plus the verified role.
    ``None`` means the caller is not logged in.
    """
    if session is None:
        raise ModuleError(
            "not_logged_in",
            "not logged in; run 'operonsi login --user USER' first",
            EXIT_PERMISSION,
        )
    if isinstance(session, Mapping):
        account = session.get("username") or session.get("account")
        role = session.get("role") or "user"
        token = session.get("token")
    else:
        account = getattr(session, "username", None) or getattr(session, "account", None)
        role = getattr(session, "role", None) or "user"
        token = getattr(session, "token", None)
    if not isinstance(account, str) or not account:
        raise ModuleError(
            "not_logged_in", "the session carries no account identity", EXIT_PERMISSION
        )
    return {"account": account, "role": str(role)}, (
        token if isinstance(token, str) and token else None
    )


def origin_extra(command, token=None):
    """Origin stamp for one module submission; never stores the token itself."""
    origin = {"client": "module_cli", "command": command}
    if token:
        origin["token_sha256"] = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    return origin


def _envelope_path(root, module, version, plan_id):
    inbox = Path(root).expanduser() / "data" / "mailbox" / module / version / "inbox"
    matches = sorted(inbox.glob("*-%s.json" % plan_id))
    return str(matches[0]) if matches else str(inbox)


def _map_mailbox_error(error):
    code = getattr(error, "code", "") or "mailbox_error"
    message = getattr(error, "message", None) or str(error)
    exit_code = EXIT_PERMISSION if code in ("invalid_actor", "not_permitted") else EXIT_PLAN
    return ModuleError(code, message, exit_code)


def _write(stream, text):
    stream.write(text)
    try:
        stream.flush()
    except Exception:
        pass


def _print_json(payload, stream=None):
    _write(stream or sys.stdout, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _emit_error(error, stderr):
    body = {"error": {"code": error.code, "message": error.message}}
    if error.details is not None:
        body["error"]["details"] = error.details
    _write(stderr, json.dumps(body, indent=2, sort_keys=True) + "\n")


def dispatch(root, argv, session=None, *, stdout=None, stderr=None):
    """Run one ``operonsi <module> <command> ...`` invocation.

    Prints a JSON summary to stdout (or a JSON error to stderr) and returns the
    process exit code: 0 ok, 2 usage, 3 module/tool not found, 4 invalid plan,
    5 permission.
    """
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    try:
        return _dispatch(root, list(argv), session, stdout)
    except ModuleError as error:
        _emit_error(error, stderr)
        return error.exit_code
    except MailboxError as error:
        mapped = _map_mailbox_error(error)
        _emit_error(mapped, stderr)
        return mapped.exit_code


def _dispatch(root, argv, session, stdout):
    options, rest = _parse_globals(argv)
    if not rest:
        if options["help"]:
            return help_manifest(root, None, version=options["module_version"], stdout=stdout)
        raise ModuleError(
            "usage_error",
            "usage: operonsi <module> <command> [--file PLAN.json]",
            EXIT_USAGE,
        )
    module = rest[0]
    if options["help"] or len(rest) == 1 or rest[1] == "help":
        return help_manifest(root, module, version=options["module_version"], stdout=stdout)
    if rest[1].startswith("-"):
        raise ModuleError(
            "usage_error", "expected a command name, got option %r" % rest[1], EXIT_USAGE
        )
    version, manifest = resolve_module(root, module, options["module_version"])
    command = resolve_command(manifest, rest[1])
    actor, token = actor_from_session(session)
    if isinstance(session, Mapping) and session.get("account_created_at"):
        actor["account_created_at"] = session["account_created_at"]
    from .accounts import Accounts, AccountsError
    from .analysis import Workspace
    from .paths import data_dir, secrets_dir

    workspace = None
    if command["file_flag"] and (data_dir(root) / "accounts/accounts.json").exists():
        try:
            account = Accounts(data_dir(root), secrets_dir(root)).verify(token)
            workspace = Workspace(data_dir(root), account, root=root)
        except AccountsError:
            raise ModuleError("permission_denied", "A current account is required", EXIT_PERMISSION) from None
    payload = build_payload(command, rest[2:], workspace=workspace)
    if command["kind"] == "module-command":
        payload = dict(payload, command=command["name"])
    target_root = (
        Path(options["root"]).expanduser()
        if options["root"]
        else Path(root).expanduser()
    )
    origin = origin_extra(command["name"], token)
    from .host import Host, HostError

    host = Host(target_root)
    if options["submit_only"]:
        envelope = host.submit(
            manifest["id"],
            version,
            command["kind"],
            payload,
            actor=actor,
            channel="cli",
            origin_extra=origin,
        )
        _print_json(_plan_summary(target_root, manifest, version, command, envelope), stdout)
        return EXIT_OK
    try:
        envelope, status, receipt = host.submit_and_run(
            manifest["id"],
            version,
            command["kind"],
            payload,
            actor=actor,
            channel="cli",
            origin_extra=origin,
        )
    except HostError as error:
        raise ModuleError(error.code, error.message, EXIT_PLAN) from error
    summary = _plan_summary(target_root, manifest, version, command, envelope)
    summary["status"] = status
    summary["receipt"] = _receipt_summary(receipt)
    _print_json(summary, stdout)
    if status != "ok":
        detail = receipt.get("detail") if isinstance(receipt, Mapping) else None
        code = ""
        if isinstance(receipt, Mapping):
            code = str(receipt.get("code") or "")
        if not code and isinstance(detail, Mapping):
            code = str(detail.get("code") or "")
        if code == "asset_unresolved":
            # MODEL 5.3: an unresolved required asset exits 3 (target class).
            return 3
        return EXIT_FAILED
    return EXIT_OK


def _plan_summary(target_root, manifest, version, command, envelope):
    # Return the JSON-friendly summary of one submitted module plan.
    return {
        "module": manifest["id"],
        "version": version,
        "plan_id": envelope["plan_id"],
        "kind": command["kind"],
        "command": command["name"],
        "mailbox": _envelope_path(
            target_root, manifest["id"], version, envelope["plan_id"]
        ),
        "actor": envelope["actor"],
        "submitted_at": envelope["submitted_at"],
        "payload_sha256": envelope["payload_sha256"],
    }


def _receipt_summary(receipt):
    # Return the short receipt block printed after synchronous execution.
    if not receipt:
        return None
    return {
        "id": receipt.get("id"),
        "status": receipt.get("status"),
        "created_at": receipt.get("created_at"),
        "duration_ms": receipt.get("duration_ms"),
        "detail": receipt.get("detail"),
    }


def catalog_entries(root=None):
    """Return one JSON-friendly row per module found in the manifests."""
    catalog = discover(root)
    entries = []
    for module in sorted(catalog):
        versions = sorted(catalog[module], key=_version_key)
        latest = versions[-1]
        manifest = catalog[module][latest]
        entries.append(
            {
                "module": module,
                "versions": versions,
                "latest": latest,
                "summary": manifest["summary"],
                "commands": [
                    command["name"] for command in manifest["commands"]
                ],
            }
        )
    return entries


def builtin_catalog():
    """Return ``{name, version, description, kinds}`` rows of built-in modules."""
    return [
        {
            "name": entry["module"],
            "version": entry["latest"],
            "description": entry["summary"],
            "kinds": entry["commands"],
        }
        for entry in catalog_entries(None)
    ]


def _usage(manifest, command):
    parts = ["operonsi", manifest["id"], command["name"]]
    file_flag = command["file_flag"]
    if file_flag is not None:
        if command["file_required"]:
            parts.append("%s PLAN.json" % file_flag)
        else:
            parts.append("[%s PLAN.json]" % file_flag)
    for arg in command["args"]:
        if arg["type"] == "boolean":
            parts.append("[%s]" % arg["flag"])
        elif arg["required"]:
            parts.append("%s VALUE" % arg["flag"])
        else:
            parts.append("[%s VALUE]" % arg["flag"])
    return " ".join(parts)


def help_text(root, module, version=None):
    """Return the help block of one module, generated from its manifest."""
    _, manifest = resolve_module(root, module, version)
    return format_help(manifest, manifest["commands"])


def format_help(manifest, commands):
    """Format the selected commands from a validated module manifest."""
    lines = ["module %s %s" % (manifest["id"], manifest["version"]), manifest["summary"]]
    if not commands:
        lines.append("")
        lines.append("commands: none advertised in this version")
        return "\n".join(lines)
    lines.append("")
    lines.append("commands:")
    width = max(len(command["name"]) for command in commands)
    for command in commands:
        lines.append("  %-*s  %s" % (width, command["name"], command["summary"]))
        lines.append("      usage: %s" % _usage(manifest, command))
        lines.append("      kind: %s" % command["kind"])
        for arg in command["args"]:
            requirement = "required" if arg["required"] else "optional"
            lines.append(
                "      %s <%s> (%s) %s"
                % (arg["flag"], arg["type"], requirement, arg["help"])
            )
    return "\n".join(lines)


def help_manifest(root=None, module=None, version=None, *, stdout=None):
    """Print every module (no ``module``) or the commands of one module."""
    stdout = sys.stdout if stdout is None else stdout
    if module is None:
        entries = catalog_entries(root)
        lines = ["OperonSI modules:"]
        for entry in entries:
            lines.append(
                "  %-20s %-12s %s"
                % (entry["module"], ", ".join(entry["versions"]), entry["summary"])
            )
        lines.append("")
        lines.append("Run 'operonsi module help <module>' for the commands of one module.")
        _write(stdout, "\n".join(lines) + "\n")
        return EXIT_OK
    _write(stdout, help_text(root, module, version) + "\n")
    return EXIT_OK
