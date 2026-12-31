"""The command bridge: HTTP arguments -> one CLI invocation -> one outcome.

There is exactly one execution path in 1.0.0: a command id resolves to a
:class:`operonsi.command_catalog.CommandSpec`, the arguments are mapped back onto
CLI flags, and the same ``root_cli`` implementation the terminal uses runs
in-process. Nothing in this module writes state directly; receipts are observed
through :class:`operonsi.receipts.ReceiptStore` so the API can return their ids.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Iterable

from operonsi import command_tasks, root_cli, url_operations
from operonsi.command_catalog import CommandSpec, load_catalog
from operonsi.paths import data_dir
from operonsi.receipts import ReceiptStore, is_receipt_result

from src.web.v0.auth import is_query
from src.web.v0.errors import ApiError

#: 1.0.0 exposes every module command under its own family name, so no mapping
#: is needed; the table stays for adapters that still alias a family.
MODULE_FAMILIES: dict[str, str] = {}

_SCALAR_TYPES = {"string", "integer", "number", "boolean"}


class _TaskConsole(io.StringIO):
    """A real stdout/stderr sink that also feeds the running task record."""

    def __init__(self, data_dir: Path, task_id: str, channel: str) -> None:
        super().__init__()
        self._data_dir = data_dir
        self._task_id = task_id
        self._channel = channel

    def write(self, text: str) -> int:
        written = super().write(text)
        if text and self._task_id:
            try:
                command_tasks.append_console(
                    self._data_dir, self._task_id, self._channel, text
                )
            except OSError:
                # A progress sink must never turn a successful command into a
                # failure. The full outcome is still written by its caller.
                pass
        return written


def catalog_for(root: Path | None = None):
    """Load the shipped command catalog (builtin.json + module manifests)."""
    return load_catalog()


def find_command(root: Path, command_id: str) -> CommandSpec:
    catalog = catalog_for(root)
    for spec in catalog.commands:
        if spec.id == command_id:
            return spec
    raise ApiError("unknown_command", f"unknown command {command_id!r}", status=404)


def family_and_verb(spec: CommandSpec) -> tuple[str, str]:
    """Return the CLI ``(family, verb)`` for one catalog command."""
    if str(spec.id) == "version.version":
        # ``operonsi version`` is a root command without a verb; the catalog id
        # keeps the family.verb shape, the CLI does not take a second token.
        return "version", ""
    owner = str(getattr(spec, "owner", "") or "root")
    if owner in ("root", "operonsi", "url"):  # built-in command: ``family.verb``
        family, _, verb = str(spec.id).partition(".")
        return family, verb
    name = str(spec.name)
    if name.startswith(owner + "."):
        name = name.split(".", 1)[1]
    return MODULE_FAMILIES.get(owner, owner), name


def _scalar(spec_arg, value: Any) -> str:
    """Validate and stringify one argument value."""
    wanted = getattr(spec_arg, "type", "string") or "string"
    if wanted == "boolean":
        raise ApiError(
            "invalid_argument",
            f"argument {spec_arg.name!r} is a flag and takes true/false",
        )
    if isinstance(value, (dict, list, tuple)):
        raise ApiError("invalid_argument", f"argument {spec_arg.name!r} must be a scalar")
    if wanted == "integer":
        if isinstance(value, bool):
            raise ApiError("invalid_argument", f"argument {spec_arg.name!r} must be an integer")
        try:
            return str(int(str(value)))
        except (TypeError, ValueError) as error:
            raise ApiError(
                "invalid_argument", f"argument {spec_arg.name!r} must be an integer"
            ) from error
    if wanted == "number":
        if isinstance(value, bool):
            raise ApiError("invalid_argument", f"argument {spec_arg.name!r} must be a number")
        try:
            return repr(float(str(value)))
        except (TypeError, ValueError) as error:
            raise ApiError(
                "invalid_argument", f"argument {spec_arg.name!r} must be a number"
            ) from error
    if wanted not in _SCALAR_TYPES:
        raise ApiError("invalid_argument", f"argument {spec_arg.name!r} has an unknown type")
    text = str(value)
    choices = getattr(spec_arg, "enum", None)
    if choices and text not in choices:
        raise ApiError(
            "invalid_argument",
            f"argument {spec_arg.name!r} must be one of {list(choices)}",
        )
    return text


def argv_for(spec: CommandSpec, args: dict[str, Any]) -> list[str]:
    """Turn a validated parameter mapping into CLI tokens."""
    declared = {a.name for a in spec.args if a.name != "json"}
    allowed = set(declared)
    file_flag = getattr(spec, "file_flag", None)
    if file_flag:
        allowed.add("file")
    unknown = sorted(set(args) - allowed)
    if unknown:
        raise ApiError("invalid_argument", f"unknown argument(s): {', '.join(unknown)}")
    strict = spec.id.startswith(("analysis.", "workspace.")) or spec.id in (
        "remote.logout", "operator.list", "operator.show",
    )
    argv: list[str] = []
    for arg in spec.args:
        if arg.name == "json":
            continue
        present = arg.name in args
        repeatable = bool(getattr(arg, "repeatable", False))
        if repeatable:
            values = args.get(arg.name) if present else None
            if values is None:
                if arg.required:
                    raise ApiError("invalid_argument", f"missing required argument {arg.name!r}")
                continue
            if not isinstance(values, (list, tuple)):
                values = [values]
            for value in values:
                flag = arg.flag or "--" + str(arg.name).replace("_", "-")
                argv.append(f"{flag}={_scalar(arg, value)}")
            continue
        if not present:
            if arg.required:
                raise ApiError("invalid_argument", f"missing required argument {arg.name!r}")
            continue
        value = args[arg.name]
        owner = str(getattr(spec, "owner", "") or "root")
        if getattr(arg, "positional", False) or (
            arg.flag is None and owner in ("root", "operonsi")
        ):
            # Positional arguments are passed bare (``account disable NAME``,
            # ``library-installer uninstall NAME VERSION``).
            if strict and arg.type == "string" and not isinstance(value, str):
                raise ApiError("invalid_argument", f"argument {arg.name!r} must be a string")
            token = _scalar(arg, value)
            if token.startswith("-"):
                raise ApiError("invalid_argument", f"argument {arg.name!r} cannot be an option")
            argv.append(token)
            continue
        flag = arg.flag or "--" + str(arg.name).replace("_", "-")
        if flag:
            if (getattr(arg, "type", "string") or "string") == "boolean":
                if value is True:
                    argv.append(flag)
                elif value is False or (not strict and value in (False, None)):
                    continue
                else:
                    raise ApiError(
                        "invalid_argument",
                        f"argument {arg.name!r} must be true or false",
                    )
            elif strict and arg.type == "integer":
                if type(value) is not int:
                    raise ApiError("invalid_argument", f"argument {arg.name!r} must be an integer")
                argv.append(f"{flag}={value}")
            elif arg.type == "object":
                if not isinstance(value, dict):
                    raise ApiError("invalid_argument", f"argument {arg.name!r} must be an object")
                try:
                    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                except (ValueError, TypeError, RecursionError):
                    raise ApiError("invalid_argument", "Invalid JSON object") from None
                argv.append(f"{flag}={encoded}")
            elif strict:
                if not isinstance(value, str):
                    raise ApiError("invalid_argument", f"argument {arg.name!r} must be a string")
                argv.append(f"{flag}={value}")
            else:
                argv.append(f"{flag}={_scalar(arg, value)}")
        else:
            argv.append(_scalar(arg, value))
    if file_flag:
        if "file" in args:
            argv.append(f"{file_flag}={args['file']}")
        elif getattr(spec, "file_required", False):
            raise ApiError("file_required", "this command needs a file path")
    return argv


def _parse_error(stderr: str, code: int) -> dict[str, Any] | None:
    candidates = []
    text = stderr.strip()
    if text:
        candidates.append(text)
    candidates.extend(line for line in stderr.splitlines() if line.strip())
    for candidate in reversed(candidates):
        try:
            payload = json.loads(candidate)
        except ValueError:
            continue
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict) and error.get("code"):
            return {
                "code": str(error.get("code")),
                "message": str(error.get("message") or ""),
                **({"detail": error["details"]} if error.get("details") else {}),
            }
    if code:
        return {"code": "command_failed", "message": f"command exited with status {code}"}
    return None


def _parse_error_lines(stderr: str, code: int) -> dict[str, Any] | None:
    for line in reversed([line for line in stderr.splitlines() if line.strip()]):
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict) and error.get("code"):
            return {
                "code": str(error.get("code")),
                "message": str(error.get("message") or ""),
                **({"detail": error["details"]} if error.get("details") else {}),
            }
    if code:
        return {"code": "command_failed", "message": f"command exited with status {code}"}
    return None


def _parse_result(stdout: str) -> Any:
    text = stdout.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _exit_code(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return 1


def execute(
    root: Path,
    spec: CommandSpec,
    args: dict[str, Any],
    token: str | None = None,
    ticket: str | None = None,
    stdin: str | None = None,
) -> dict[str, Any]:
    """Run one command through ``root_cli`` and normalize the outcome."""
    argv = argv_for(spec, args)
    family, verb = family_and_verb(spec)
    query = is_query(spec)

    # Dangerous commands require a human-signed one-shot ticket. The CLI
    # handlers for some of them do not enforce this yet (Phase C gap), so the
    # API refuses before launching anything: no ticket, no side effect.
    if str(getattr(spec, "ticket", "none") or "none").lower() in ("command", "plan") and not ticket:
        return {
            "ok": False,
            "exit_code": 3,
            "receipt_id": None,
            "result": None,
            "error": {
                "code": "ticket_required",
                "message": f"{spec.id} requires a human-signed one-shot ticket",
            },
            "console": {"stdout": "", "stderr": ""},
        }
    cli_argv = ["--json", "--root", str(root)]
    if token:
        cli_argv.extend(["--token", str(token)])
    cli_argv.append(family)
    if verb:
        cli_argv.append(verb)
    cli_argv.extend(argv)

    task_data = data_dir(root)
    store = ReceiptStore(task_data)
    task_id = command_tasks.current_task_id()
    if task_id and spec.id != "analysis.export-capsule":
        out_buffer = _TaskConsole(task_data, task_id, "stdout")
        err_buffer = _TaskConsole(task_data, task_id, "stderr")
    else:
        out_buffer, err_buffer = io.StringIO(), io.StringIO()
    if ticket:
        cli_argv.extend(["--ticket", ticket])
    failure: Exception | None = None
    stream_in = io.StringIO(stdin) if stdin is not None else None
    with store.capture_ids() as receipt_ids, url_operations.command_credential(token, "api"):

        try:
            code = _exit_code(root_cli.main(cli_argv, stdin=stream_in, stdout=out_buffer, stderr=err_buffer))
        except SystemExit as exc:  # a command that exits explicitly
            code = _exit_code(exc.code)
        except Exception as error:  # pragma: no cover - defensive
            failure = error
            code = 1

    stdout = out_buffer.getvalue()
    stderr = err_buffer.getvalue()
    if failure is not None:
        stderr += json.dumps(
            {
                "error": {
                    "code": "internal_error",
                    "message": "The command could not be completed",
                }
            }
        )

    result = _parse_result(stdout)
    public = url_operations.public_metadata(spec.id, result)
    if public is not result:
        result = public
        stdout = ""
    if spec.id in url_operations.EXPORTS or spec.owner not in ("root", "operonsi"):
        # No private file contents, internal mailbox paths or package metadata in consoles.
        stdout = ""
    if code == 0 and is_receipt_result(spec.id, result):
        # The query succeeded even if the recorded operation failed.
        out_error = None
    elif isinstance(result, dict) and isinstance(result.get("error"), dict):
        error = result.get("error") or {}
        code = code or 1
        out_error: dict[str, Any] | None = {
            "code": str(error.get("code") or "command_failed"),
            "message": str(error.get("message") or ""),
        }
        result = None
    elif isinstance(result, dict) and result.get("status") == "failed":
        receipt = result.get("receipt") or {}
        detail = receipt.get("detail") or {}
        out_error = {
            "code": str(detail.get("code") or "command_failed"),
            "message": str(detail.get("message") or ""),
        }
        result = None
        code = code or 1
    else:
        out_error = None if code == 0 else _parse_error(stderr, code)

    # Module commands answer through the mailbox: their success payload lives
    # in the receipt detail, so unwrap it to keep one result shape for every
    # command reachable from the API.
    if isinstance(result, dict) and isinstance(result.get("receipt"), dict):
        detail = result["receipt"].get("detail")
        if isinstance(detail, dict):
            result = detail
    outcome: dict[str, Any] = {
        "ok": code == 0 and out_error is None,
        "exit_code": int(code),
        "receipt_id": receipt_ids[-1] if receipt_ids and not query else None,
        "result": result,
        "console": {"stdout": stdout, "stderr": stderr},
    }
    if out_error is not None:
        outcome["error"] = out_error
    return outcome


def iter_specs(root: Path) -> Iterable[CommandSpec]:
    return catalog_for(root).commands
