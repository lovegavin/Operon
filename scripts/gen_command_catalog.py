#!/usr/bin/env python3
"""Generate docs/design/COMMAND-CATALOG.md from the 1.0.0 command sources.

The catalog is built from operonsi/builtin.json and every installed core module
manifest (operonsi/module_manifests/*/*/module.json).  The model document is read
only for the reconciliation section, never to create commands: the drift test
must compare two independent sources.

Usage:
    python scripts/gen_command_catalog.py
    python scripts/gen_command_catalog.py --check
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BUILTIN_PATH = ROOT / "operonsi" / "builtin.json"
MANIFEST_GLOB = "operonsi/module_manifests/*/*/module.json"
MODEL_PATH = ROOT / "docs" / "design" / "OPERONSI-MODEL-1.0.0.md"
OUTPUT_PATH = ROOT / "docs" / "design" / "COMMAND-CATALOG.md"

ROOT_FAMILIES = [
    "account",
    "auth",
    "root",
    "host",
    "elevated",
    "remote",
    "receipt",
    "mailbox",
    "operator",
    "module",
    "mcp-token",
    "version",
]
MODULE_ORDER = [
    "asset",
    "capsule",
    "env",
    "graph",
    "library-build",
    "library-installer",
    "run",
    "slot-build",
    "slot-installer",
    "slot-pack",
    "slot-run",
]
ROLE_ORDER = ["owner", "admin", "user", "anonymous"]
TICKETS = {"none", "plan", "command"}
ARG_TYPES = {"string", "integer", "number", "boolean"}
MODULE_SCHEMAS = {"operonsi.module/1", "module/1"}

MANIFEST_ONLY_NOTES = {
    "run.remote": "folded into `run.run --target remote:NAME` (GOALS D6)",
    "slot-pack.pack": "packing is internal to `slot-build.build` (model §7.2)",
}


class CatalogError(Exception):
    """A source file does not satisfy the catalog schema."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CatalogError(message)


def _rel(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CatalogError(f"{_rel(path)}: file not found") from exc
    except json.JSONDecodeError as exc:
        raise CatalogError(f"{_rel(path)}: invalid JSON: {exc}") from exc


def _split_table_row(line: str) -> list[str]:
    cells = re.split(r"(?<!\\)\|", line.strip())
    return [cell.strip().replace("\\|", "|") for cell in cells]


def _validate_args(value: Any, where: str) -> list[dict[str, Any]]:
    _require(isinstance(value, list), f"{where}: args must be a list")
    args: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(value):
        arg_where = f"{where}.args[{index}]"
        _require(isinstance(raw, dict), f"{arg_where}: argument must be an object")
        name = raw.get("name")
        _require(isinstance(name, str) and name.strip(), f"{arg_where}: name is required")
        _require(name not in seen, f"{arg_where}: duplicate argument name {name!r}")
        seen.add(name)

        flag = raw.get("flag")
        if flag is not None:
            _require(
                isinstance(flag, str) and flag.startswith("--") and len(flag) > 2,
                f"{arg_where}: flag must start with '--'",
            )
            _require(" " not in flag, f"{arg_where}: flag must not contain spaces")

        arg_type = raw.get("type")
        _require(
            arg_type in ARG_TYPES,
            f"{arg_where}: type must be one of {sorted(ARG_TYPES)}",
        )
        required = raw.get("required")
        _require(isinstance(required, bool), f"{arg_where}: required must be a bool")

        enum = raw.get("enum")
        if enum is not None:
            _require(
                arg_type != "boolean",
                f"{arg_where}: boolean arguments cannot declare enum",
            )
            _require(
                isinstance(enum, list)
                and bool(enum)
                and all(isinstance(item, str) and item for item in enum),
                f"{arg_where}: enum must be a non-empty list of strings",
            )

        repeatable = raw.get("repeatable", False)
        _require(isinstance(repeatable, bool), f"{arg_where}: repeatable must be a bool")

        description = raw.get("description") or raw.get("help")
        _require(
            isinstance(description, str) and description.strip(),
            f"{arg_where}: description is required",
        )

        arg: dict[str, Any] = {
            "name": name,
            "type": arg_type,
            "required": required,
        }
        if flag is not None:
            arg["flag"] = flag
        if enum is not None:
            arg["enum"] = list(enum)
        if repeatable:
            arg["repeatable"] = True
        arg["description"] = description.strip()
        args.append(arg)
    return args


def _validate_file_fields(
    item: dict[str, Any], where: str, arg_flags: set[str]
) -> tuple[str | None, bool]:
    file_flag = item.get("file_flag")
    file_required = item.get("file_required", False)
    _require(isinstance(file_required, bool), f"{where}: file_required must be a bool")
    if file_flag is None:
        _require(
            file_required is False,
            f"{where}: file_required requires file_flag",
        )
        return None, False
    _require(
        isinstance(file_flag, str) and file_flag.startswith("--") and len(file_flag) > 2,
        f"{where}: file_flag must start with '--'",
    )
    _require(" " not in file_flag, f"{where}: file_flag must not contain spaces")
    _require(
        file_flag not in arg_flags,
        f"{where}: file_flag {file_flag!r} must not repeat an args flag",
    )
    return file_flag, file_required


def load_builtin(path: Path) -> list[dict[str, Any]]:
    data = _read_json(path)
    _require(isinstance(data, dict), f"{_rel(path)}: top level must be an object")
    _require(data.get("schema") == "builtin/1", f"{_rel(path)}: schema must be 'builtin/1'")
    _require(data.get("module") == "root", f"{_rel(path)}: module must be 'root'")
    _require(data.get("version") == "1.0.0", f"{_rel(path)}: version must be '1.0.0'")

    raw_commands = data.get("commands")
    _require(
        isinstance(raw_commands, list) and bool(raw_commands),
        f"{_rel(path)}: commands must be a non-empty list",
    )

    commands: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_commands):
        where = f"{_rel(path)}: commands[{index}]"
        _require(isinstance(raw, dict), f"{where}: command must be an object")

        name = raw.get("name")
        _require(isinstance(name, str), f"{where}: name is required")
        _require(
            re.fullmatch(r"[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+", name) is not None,
            f"{where}: name must be a dotted command id, got {name!r}",
        )
        _require(name not in seen, f"{where}: duplicate command id {name!r}")
        seen.add(name)

        owner = raw.get("owner", "root")
        _require(isinstance(owner, str) and owner, f"{where}: owner must be a string")
        if owner == "root":
            family = name.split(".", 1)[0]
            _require(
                family in ROOT_FAMILIES,
                f"{where}: root family {family!r} is not declared in model §7.2",
            )
        else:
            _require(
                owner in MODULE_ORDER,
                f"{where}: unknown module owner {owner!r}",
            )
            _require(
                name.startswith(owner + "."),
                f"{where}: module command must start with {owner + '.'!r}",
            )

        kind = raw.get("kind")
        _require(kind in {"query", "invoke"}, f"{where}: kind must be 'query' or 'invoke'")

        description = raw.get("description") or raw.get("summary")
        _require(
            isinstance(description, str) and description.strip(),
            f"{where}: description is required",
        )

        args = _validate_args(raw.get("args", []), where)
        arg_flags = {arg["flag"] for arg in args if "flag" in arg}
        file_flag, file_required = _validate_file_fields(raw, where, arg_flags)

        roles = raw.get("roles")
        _require(isinstance(roles, list) and bool(roles), f"{where}: roles must be a non-empty list")
        _require(
            all(role in ROLE_ORDER for role in roles),
            f"{where}: roles must use only {ROLE_ORDER}",
        )
        _require(len(set(roles)) == len(roles), f"{where}: roles must not repeat")

        mutates = raw.get("mutates")
        requires_receipt = raw.get("requires_receipt")
        _require(isinstance(mutates, bool), f"{where}: mutates must be a bool")
        _require(
            isinstance(requires_receipt, bool),
            f"{where}: requires_receipt must be a bool",
        )
        _require(
            mutates == (kind == "invoke"),
            f"{where}: mutates must be true exactly for invoke commands",
        )
        _require(
            requires_receipt == mutates,
            f"{where}: every mutating command requires a receipt and reads require none",
        )

        ticket = raw.get("ticket")
        _require(ticket in TICKETS, f"{where}: ticket must be one of {sorted(TICKETS)}")
        _require(
            kind != "query" or ticket == "none",
            f"{where}: query commands cannot require a ticket",
        )

        commands.append(
            {
                "name": name,
                "owner": owner,
                "kind": kind,
                "description": description.strip(),
                "args": args,
                "file_flag": file_flag,
                "file_required": file_required,
                "roles": list(roles),
                "mutates": mutates,
                "requires_receipt": requires_receipt,
                "ticket": ticket,
            }
        )
    return commands


def load_manifest(path: Path) -> dict[str, Any]:
    data = _read_json(path)
    where = _rel(path)
    _require(isinstance(data, dict), f"{where}: top level must be an object")
    _require(
        data.get("schema") in MODULE_SCHEMAS,
        f"{where}: schema must be one of {sorted(MODULE_SCHEMAS)}",
    )

    module = data.get("id")
    if module is None and isinstance(data.get("module"), dict):
        module = data["module"].get("name")
    _require(isinstance(module, str) and module, f"{where}: module id is required")
    _require(module in MODULE_ORDER, f"{where}: unknown module {module!r}")
    _require(
        path.parent.parent.name == module,
        f"{where}: directory name does not match module id {module!r}",
    )

    version = data.get("version")
    if version is None and isinstance(data.get("module"), dict):
        version = data["module"].get("version")
    _require(isinstance(version, str) and version, f"{where}: version is required")

    raw_commands = data.get("commands")
    _require(isinstance(raw_commands, list), f"{where}: commands must be a list")

    commands: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_commands):
        cmd_where = f"{where}: commands[{index}]"
        _require(isinstance(raw, dict), f"{cmd_where}: command must be an object")
        name = raw.get("name")
        _require(
            isinstance(name, str)
            and re.fullmatch(r"[a-z][a-z0-9-]*", name) is not None,
            f"{cmd_where}: module command name must be a bare lowercase token",
        )
        _require(name not in seen, f"{cmd_where}: duplicate command name {name!r}")
        seen.add(name)

        kind = raw.get("kind")
        _require(isinstance(kind, str) and kind, f"{cmd_where}: kind is required")
        args = _validate_args(raw.get("args", []), cmd_where)
        arg_flags = {arg["flag"] for arg in args if "flag" in arg}
        file_flag, file_required = _validate_file_fields(raw, cmd_where, arg_flags)
        summary = raw.get("summary") or raw.get("description") or ""
        _require(
            isinstance(summary, str) and summary.strip(),
            f"{cmd_where}: summary is required",
        )

        commands.append(
            {
                "name": name,
                "kind": kind,
                "args": args,
                "file_flag": file_flag,
                "file_required": file_required,
                "summary": summary.strip(),
            }
        )

    return {
        "module": module,
        "version": version,
        "path": path,
        "commands": commands,
    }


def parse_model_ids(path: Path) -> list[str] | None:
    """Return the unique command ids in model §13, or None if the model is absent."""
    if not path.exists():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    start: int | None = None
    end: int | None = None
    for index, line in enumerate(lines):
        if start is None and line.startswith("## 13."):
            start = index
        elif start is not None and line.startswith("## 14."):
            end = index
            break
    _require(start is not None, f"{_rel(path)}: section 13 not found")
    _require(end is not None, f"{_rel(path)}: section 14 not found")

    ids: list[str] = []
    for line in lines[start:end]:
        if not line.startswith("|"):
            continue
        cells = _split_table_row(line)
        if len(cells) < 3:
            continue
        if cells[1] in {"Catalog id", "---"}:
            continue
        for span in re.findall(r"`([^`]+)`", cells[2]):
            token = span.split()[0]
            if not token or token == "mcp.serve":
                continue
            if token not in ids:
                ids.append(token)
    _require(bool(ids), f"{_rel(path)}: no §13 command ids parsed")
    return ids


def build_catalog() -> tuple[
    list[dict[str, Any]],
    dict[str, dict[str, Any]],
    list[dict[str, str]],
    list[str] | None,
]:
    commands = load_builtin(BUILTIN_PATH)
    catalog = {command["name"]: command for command in commands}

    manifests: dict[str, dict[str, Any]] = {}
    for path in sorted(ROOT.glob(MANIFEST_GLOB)):
        manifest = load_manifest(path)
        module = manifest["module"]
        _require(module not in manifests, f"duplicate module manifest for {module!r}")
        manifests[module] = manifest

    manifest_present: set[str] = set()
    manifest_only: list[dict[str, str]] = []
    for module, manifest in manifests.items():
        for command in manifest["commands"]:
            command_id = f"{module}.{command['name']}"
            if command_id in catalog:
                _require(
                    catalog[command_id]["owner"] == module,
                    f"{_rel(manifest['path'])}: {command_id} is owned by "
                    f"{catalog[command_id]['owner']!r}, not {module!r}",
                )
                manifest_present.add(command_id)
            else:
                manifest_only.append(
                    {
                        "id": command_id,
                        "module": module,
                        "name": command["name"],
                    }
                )

    expected_module_commands = {
        command["name"]: command["owner"]
        for command in commands
        if command["owner"] != "root"
    }
    missing = sorted(set(expected_module_commands) - manifest_present)
    _require(
        not missing,
        "commands missing from module manifests: " + ", ".join(missing),
    )
    extra = sorted(item["id"] for item in manifest_only)
    _require(
        not extra,
        "manifest commands absent from the catalog: " + ", ".join(extra),
    )
    manifest_only.sort(key=lambda item: item["id"])

    model_ids = parse_model_ids(MODEL_PATH)
    return commands, manifests, manifest_only, model_ids


def _format_arg(arg: dict[str, Any]) -> str:
    flag = arg.get("flag")
    if arg["type"] == "boolean":
        token = flag
        assert token is not None
        return token if arg["required"] else f"[{token}]"

    metavar = arg["name"].upper()
    if arg.get("enum"):
        metavar = "|".join(arg["enum"])
    token = f"{flag} {metavar}" if flag else metavar
    if arg.get("repeatable"):
        token += "..."
    return token if arg["required"] else f"[{token}]"


def format_args(command: dict[str, Any]) -> str:
    parts: list[str] = []
    file_flag = command.get("file_flag")
    if file_flag:
        metavar = file_flag[2:].upper().replace("-", "_")
        token = f"{file_flag} {metavar}"
        parts.append(token if command.get("file_required") else f"[{token}]")
    parts.extend(_format_arg(arg) for arg in command["args"])
    return " ".join(parts) if parts else "—"


def _escape_cell(value: str) -> str:
    return value.replace("|", "\\|")


def _table(commands: list[dict[str, Any]]) -> list[str]:
    lines = [
        "| Command | Owner | Kind | Roles | Ticket | Args/Flags | Receipt |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for command in commands:
        cells = [
            f"`{command['name']}`",
            command["owner"],
            command["kind"],
            ", ".join(command["roles"]),
            command["ticket"],
            format_args(command),
            "yes" if command["requires_receipt"] else "read",
        ]
        lines.append("| " + " | ".join(_escape_cell(cell) for cell in cells) + " |")
    return lines


def _command_sort_key(command: dict[str, Any]) -> tuple[int, int, str]:
    if command["owner"] == "root":
        family = command["name"].split(".", 1)[0]
        return (0, ROOT_FAMILIES.index(family), command["name"])
    return (1, MODULE_ORDER.index(command["owner"]), command["name"])


def render(
    commands: list[dict[str, Any]],
    manifests: dict[str, dict[str, Any]],
    manifest_only: list[dict[str, str]],
    model_ids: list[str] | None,
) -> str:
    ordered = sorted(commands, key=_command_sort_key)
    root_commands = [command for command in ordered if command["owner"] == "root"]
    module_commands = [command for command in ordered if command["owner"] != "root"]
    module_owners = sorted(
        {command["owner"] for command in module_commands},
        key=MODULE_ORDER.index,
    )
    catalog_ids = {command["name"] for command in commands}

    lines: list[str] = [
        "# OperonSI 1.0.0 Command Catalog",
        "",
        "> Generated by `scripts/gen_command_catalog.py` from `operonsi/builtin.json` and",
        "> every `operonsi/module_manifests/*/*/module.json`. Do not edit by hand.",
        "",
        f"**Total catalog commands: {len(commands)}** "
        f"({len(root_commands)} root built-ins + {len(module_commands)} module commands).",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        "| Catalog schema | `builtin/1` |",
        "| Product version | `1.0.0` |",
        f"| Total catalog commands | {len(commands)} |",
        f"| Root built-ins | {len(root_commands)} |",
        f"| Module commands | {len(module_commands)} |",
        f"| Module owners with commands | {len(module_owners)} |",
        f"| Module manifests | {len(manifests)} |",
        f"| Manifest-only declarations | {len(manifest_only)} |",
    ]
    if model_ids is None:
        lines.append("| Model §13 target ids | unavailable |")
        lines.append("| Missing from catalog | n/a |")
        lines.append("| Catalog ids not in §13 | n/a |")
    else:
        missing = sorted(set(model_ids) - catalog_ids)
        extra = sorted(catalog_ids - set(model_ids))
        lines.append(f"| Model §13 target ids | {len(model_ids)} |")
        lines.append(f"| Missing from catalog | {len(missing)} |")
        lines.append(f"| Catalog ids not in §13 | {len(extra)} |")
    lines.extend(
        [
            "",
            "Every catalog command must appear in exactly one core module manifest,",
            "and every manifest command must be part of the catalog: the generator",
            "refuses to emit the document otherwise.",
            "",
            f"## Root built-ins ({len(root_commands)})",
            "",
        ]
    )

    for family in ROOT_FAMILIES:
        family_commands = [
            command
            for command in root_commands
            if command["name"].split(".", 1)[0] == family
        ]
        lines.append(f"### {family} ({len(family_commands)})")
        lines.append("")
        lines.extend(_table(family_commands))
        lines.append("")

    lines.extend(
        [
            f"## Modules ({len(module_commands)})",
            "",
        ]
    )
    for module in MODULE_ORDER:
        module_commands_for_owner = [
            command for command in module_commands if command["owner"] == module
        ]
        lines.append(f"### {module} ({len(module_commands_for_owner)})")
        lines.append("")
        if module_commands_for_owner:
            lines.extend(_table(module_commands_for_owner))
        else:
            lines.append("No catalog commands.")
        if module == "slot-pack":
            lines.append("")
            lines.append(
                "`slot-pack` is not a command: packing is an internal step of "
                "`slot-build.build` (model §7.2)."
            )
        lines.append("")

    lines.extend(
        [
            "## Module manifest coverage",
            "",
            "| Module | Manifest commands | Catalog commands | Covered | "
            "Missing from manifest | Manifest-only |",
            "| --- | ---: | ---: | ---: | --- | --- |",
        ]
    )
    for module in MODULE_ORDER:
        manifest = manifests.get(module)
        manifest_names = {command["name"] for command in manifest["commands"]} if manifest else set()
        catalog_names = {
            command["name"].split(".", 1)[1]
            for command in module_commands
            if command["owner"] == module
        }
        covered = manifest_names & catalog_names
        missing = sorted(catalog_names - manifest_names)
        extra = sorted(manifest_names - catalog_names)
        missing_cell = ", ".join(f"`{module}.{name}`" for name in missing) or "—"
        extra_cell = ", ".join(f"`{module}.{name}`" for name in extra) or "—"
        lines.append(
            f"| {module} | {len(manifest_names)} | {len(catalog_names)} | "
            f"{len(covered)} | {missing_cell} | {extra_cell} |"
        )

    lines.extend(["", "## Manifest-only declarations", ""])
    if manifest_only:
        for item in manifest_only:
            note = MANIFEST_ONLY_NOTES.get(
                item["id"],
                "declared by the module manifest but absent from the 1.0.0 target catalog",
            )
            lines.append(f"- `{item['id']}` (module `{item['module']}`): {note}.")
    else:
        lines.append("None.")
    lines.append("")

    lines.extend(["## Model §13 reconciliation", ""])
    if model_ids is None:
        lines.append("- Model §13 target ids: **unavailable** (document not found).")
        lines.append("- Catalog ids: **{}**.".format(len(catalog_ids)))
        lines.append("- Missing from catalog: **n/a**.")
        lines.append("- Catalog ids not in §13: **n/a**.")
    else:
        missing = sorted(set(model_ids) - catalog_ids)
        extra = sorted(catalog_ids - set(model_ids))
        lines.append(f"- Model §13 target ids: **{len(model_ids)}**.")
        lines.append(f"- Catalog ids: **{len(catalog_ids)}**.")
        lines.append(f"- Missing from catalog: **{len(missing)}**.")
        lines.append(f"- Catalog ids not in §13: **{len(extra)}**.")
        if missing:
            lines.append("- Missing: " + ", ".join(f"`{name}`" for name in missing) + ".")
        if extra:
            lines.append("- Not in §13: " + ", ".join(f"`{name}`" for name in extra) + ".")
    lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate the sources and report whether the Markdown is current",
    )
    args = parser.parse_args(argv)

    try:
        commands, manifests, manifest_only, model_ids = build_catalog()
        text = render(commands, manifests, manifest_only, model_ids)
    except CatalogError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.check:
        if not OUTPUT_PATH.exists():
            print(
                f"error: {_rel(OUTPUT_PATH)} is missing; run "
                "`python scripts/gen_command_catalog.py`",
                file=sys.stderr,
            )
            return 1
        current = OUTPUT_PATH.read_bytes().decode("utf-8")
        if current != text:
            print(
                f"error: {_rel(OUTPUT_PATH)} is stale; run "
                "`python scripts/gen_command_catalog.py`",
                file=sys.stderr,
            )
            diff = list(
                difflib.unified_diff(
                    current.splitlines(),
                    text.splitlines(),
                    fromfile="on-disk",
                    tofile="generated",
                    lineterm="",
                )
            )
            for line in diff[:40]:
                print(line, file=sys.stderr)
            if len(diff) > 40:
                print(f"... {len(diff) - 40} more diff lines", file=sys.stderr)
            return 1
        print("ok: command catalog is current")
        return 0

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_bytes(text.encode("utf-8"))
    print(
        f"wrote {_rel(OUTPUT_PATH)} "
        f"({len(text.splitlines())} lines, {len(commands)} commands)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
