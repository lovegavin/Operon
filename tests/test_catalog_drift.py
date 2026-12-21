"""Drift tests for the single command catalog.

The catalog in ``operon/builtin.json`` is the source of truth for the generated
``docs/design/COMMAND-CATALOG.md``.  These tests independently re-parse the
model document (sections 7.2, 13 and 14) so that a catalog edit which drops or
invents a command fails with the exact command names.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "docs" / "design" / "OPERON-MODEL-1.0.0.md"
CATALOG_PATH = ROOT / "operon" / "builtin.json"
CATALOG_DOC_PATH = ROOT / "docs" / "design" / "COMMAND-CATALOG.md"
GENERATOR_PATH = ROOT / "scripts" / "gen_command_catalog.py"

CODE_SPAN = re.compile(r"`([^`]+)`")
COMMAND_NAME = re.compile(r"^[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+$")
ROLES = {"owner", "admin", "agent", "anonymous"}
TICKETS = {"none", "plan", "command"}
ARG_TYPES = {"string", "integer", "number", "boolean"}
CORE_MODULES = {
    "asset",
    "capsule",
    "env",
    "graph",
    "library-build",
    "library-installer",
    "run",
    "slot-build",
    "slot-installer",
}

MODULES = {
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
}


def _read_model_lines() -> list[str]:
    assert MODEL_PATH.is_file(), f"model document not found: {MODEL_PATH}"
    return MODEL_PATH.read_text(encoding="utf-8").splitlines()


def _region(lines: list[str], start: str, end: str) -> list[str]:
    start_index = next(
        (i for i, line in enumerate(lines) if re.match(start, line)),
        None,
    )
    assert start_index is not None, f"model section not found: {start}"
    end_index = next(
        (i for i in range(start_index + 1, len(lines)) if re.match(end, lines[i])),
        None,
    )
    assert end_index is not None, f"model section end not found: {end}"
    return lines[start_index:end_index]


def _split_table_row(line: str) -> list[str]:
    """Split a Markdown table row on unescaped pipes."""
    text = line.strip()
    assert text.startswith("|"), f"not a table row: {line!r}"
    body = text[1:]
    if body.endswith("|"):
        body = body[:-1]

    cells: list[str] = []
    buffer: list[str] = []
    index = 0
    while index < len(body):
        if body[index] == "\\" and index + 1 < len(body) and body[index + 1] == "|":
            buffer.append("|")
            index += 2
            continue
        if body[index] == "|":
            cells.append("".join(buffer).strip())
            buffer = []
            index += 1
            continue
        buffer.append(body[index])
        index += 1
    cells.append("".join(buffer).strip())
    return cells


def _is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(
        re.fullmatch(r":?-{3,}:?", cell.strip()) for cell in cells
    )


def _table_rows(region: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in region:
        if not line.strip().startswith("|"):
            continue
        cells = _split_table_row(line)
        if _is_separator(cells):
            continue
        rows.append(cells)
    return rows


def _commands_in_cell(cell: str) -> set[str]:
    """Extract command ids from code spans in one table cell.

    Slash shorthands are expanded for the common ``family.a``/``b`` shape.
    """
    found: set[str] = set()
    family: str | None = None
    for span in CODE_SPAN.findall(cell):
        text = span.strip()
        if not text:
            continue
        token = text.split()[0].rstrip(".,;:")
        if not token or token.startswith("mcp.serve"):
            continue
        for part in token.split("/"):
            part = part.strip()
            if not part:
                continue
            if "." in part:
                family = part.split(".", 1)[0]
                found.add(part)
            elif family is not None:
                found.add(f"{family}.{part}")
    return found


def _section_13_commands(lines: list[str]) -> set[str]:
    region = _region(lines, r"^## 13\.", r"^## 14\.")
    commands: set[str] = set()
    for cells in _table_rows(region):
        if len(cells) < 2 or cells[0] in {"Operation", ""}:
            continue
        commands.update(_commands_in_cell(cells[1]))
    commands.discard("mcp.serve")
    return commands


def _section_14_commands(lines: list[str]) -> set[str]:
    region = _region(lines, r"^## 14\.", r"^## 15\.")
    commands: set[str] = set()
    for cells in _table_rows(region):
        if len(cells) < 4 or cells[0] in {"Page", ""}:
            continue
        commands.update(_commands_in_cell(cells[3]))
    commands.discard("mcp.serve")
    return commands


def _section_72_ownership(lines: list[str]) -> tuple[set[str], set[str]]:
    """Return exact command ids and command-family prefixes from section 7.2."""
    region = _region(lines, r"^### 7\.2", r"^### 7\.3")
    exact: set[str] = set()
    families: set[str] = set()
    for line in region:
        for span in CODE_SPAN.findall(line):
            text = span.strip()
            if not text:
                continue
            token = text.split()[0].rstrip(".,;:")
            if not token or token.startswith("mcp.serve"):
                continue
            if token.endswith(".*"):
                prefix = token[:-2].replace("mcp.token", "mcp-token")
                families.add(prefix)
            elif "/" in token:
                for part in token.split("/"):
                    if "." in part:
                        exact.add(part)
            elif "." in token:
                exact.add(token)
    return exact, families


def _load_catalog() -> dict[str, object]:
    assert CATALOG_PATH.is_file(), f"catalog not found: {CATALOG_PATH}"
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "catalog must be a JSON object"
    return data


def _catalog_commands(data: dict[str, object]) -> dict[str, dict[str, object]]:
    commands = data.get("commands")
    assert isinstance(commands, list), "catalog.commands must be an array"
    result: dict[str, dict[str, object]] = {}
    for item in commands:
        assert isinstance(item, dict), f"command entry must be an object: {item!r}"
        name = item.get("name")
        assert isinstance(name, str), f"command without a string name: {item!r}"
        assert name not in result, f"duplicate command name: {name}"
        result[name] = item
    return result


def test_section_13_commands_exist_in_catalog() -> None:
    catalog = set(_catalog_commands(_load_catalog()))
    model = _section_13_commands(_read_model_lines())

    assert model, "no commands parsed from model section 13 (parser or model changed)"
    missing = sorted(model - catalog)
    assert not missing, (
        "commands in model section 13 but missing from operon/builtin.json: "
        + ", ".join(missing)
    )


def test_catalog_commands_are_owned_by_the_model() -> None:
    catalog = set(_catalog_commands(_load_catalog()))
    lines = _read_model_lines()
    section_13 = _section_13_commands(lines)
    exact_72, families_72 = _section_72_ownership(lines)

    unowned = sorted(
        name
        for name in catalog
        if name not in section_13
        and name not in exact_72
        and not any(name.startswith(f"{family}.") for family in families_72)
    )
    assert not unowned, (
        "commands in operon/builtin.json with no section 13 or section 7.2 "
        "ownership: " + ", ".join(unowned)
    )


def test_section_14_ui_commands_exist_in_catalog() -> None:
    catalog = set(_catalog_commands(_load_catalog()))
    ui_commands = _section_14_commands(_read_model_lines())

    assert ui_commands, "no commands parsed from model section 14 (parser or model changed)"
    missing = sorted(ui_commands - catalog)
    assert not missing, (
        "commands in model section 14 but missing from operon/builtin.json: "
        + ", ".join(missing)
    )


def test_builtin_catalog_schema_and_metadata() -> None:
    data = _load_catalog()
    assert data.get("schema") == "builtin/1", f"unexpected schema: {data.get('schema')!r}"
    assert data.get("module") == "root", f"unexpected module: {data.get('module')!r}"
    assert data.get("version") == "1.0.0", f"unexpected version: {data.get('version')!r}"

    commands = _catalog_commands(data)
    assert commands, "catalog contains no commands"

    problems: list[str] = []
    for name, command in commands.items():
        if not COMMAND_NAME.fullmatch(name):
            problems.append(f"{name}: invalid dotted command name")
        owner = command.get("owner")
        if owner is not None:
            if owner not in MODULES:
                problems.append(f"{name}: unknown module owner {owner!r}")
            elif name.split(".", 1)[0] != owner:
                problems.append(f"{name}: name does not start with owner {owner!r}")
        if command.get("kind") not in {"query", "invoke"}:
            problems.append(f"{name}: invalid kind {command.get('kind')!r}")
        if not isinstance(command.get("description"), str) or not command.get("description"):
            problems.append(f"{name}: description must be a non-empty string")
        roles = command.get("roles")
        if not isinstance(roles, list) or not roles:
            problems.append(f"{name}: roles must be a non-empty array")
        elif not set(roles) <= ROLES:
            problems.append(f"{name}: invalid roles {roles!r}")
        if not isinstance(command.get("mutates"), bool):
            problems.append(f"{name}: mutates must be a boolean")
        if not isinstance(command.get("requires_receipt"), bool):
            problems.append(f"{name}: requires_receipt must be a boolean")
        if command.get("requires_receipt") != command.get("mutates"):
            problems.append(
                f"{name}: requires_receipt must equal mutates "
                "(mutating commands write a receipt; reads only audit)"
            )
        ticket = command.get("ticket")
        if ticket not in TICKETS:
            problems.append(f"{name}: ticket must be one of {sorted(TICKETS)}, got {ticket!r}")
        if command.get("kind") == "query" and ticket != "none":
            problems.append(f"{name}: read-only commands must not require a ticket")
        if ticket == "command" and command.get("mutates") is not True:
            problems.append(f"{name}: a command ticket requires a mutating command")
        file_flag = command.get("file_flag")
        if file_flag is not None:
            if not isinstance(file_flag, str) or not file_flag.startswith("--"):
                problems.append(f"{name}: file_flag must start with '--'")
            if not isinstance(command.get("file_required"), bool):
                problems.append(f"{name}: file_required must accompany file_flag")
        args = command.get("args")
        if not isinstance(args, list):
            problems.append(f"{name}: args must be an array")
            continue
        seen_args: set[str] = set()
        for arg in args:
            if not isinstance(arg, dict):
                problems.append(f"{name}: arg entry must be an object")
                continue
            arg_name = arg.get("name")
            if not isinstance(arg_name, str) or not arg_name:
                problems.append(f"{name}: arg without a name")
                continue
            if arg_name in seen_args:
                problems.append(f"{name}: duplicate arg {arg_name!r}")
            seen_args.add(arg_name)
            if arg.get("type") not in ARG_TYPES:
                problems.append(f"{name}.{arg_name}: invalid type {arg.get('type')!r}")
            if not isinstance(arg.get("required"), bool):
                problems.append(f"{name}.{arg_name}: required must be a boolean")
            flag = arg.get("flag")
            if flag is not None and (not isinstance(flag, str) or not flag.startswith("--")):
                problems.append(f"{name}.{arg_name}: flag must start with '--'")
            enum = arg.get("enum")
            if enum is not None:
                if not isinstance(enum, list) or not enum:
                    problems.append(f"{name}.{arg_name}: enum must be a non-empty array")
                elif not all(isinstance(value, str) for value in enum):
                    problems.append(f"{name}.{arg_name}: enum values must be strings")
            if "repeatable" in arg and not isinstance(arg["repeatable"], bool):
                problems.append(f"{name}.{arg_name}: repeatable must be a boolean")

    assert not problems, "invalid catalog entries:\n  " + "\n  ".join(problems)


def test_generated_catalog_document_is_current() -> None:
    assert GENERATOR_PATH.is_file(), f"generator not found: {GENERATOR_PATH}"
    result = subprocess.run(
        [sys.executable, str(GENERATOR_PATH), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, (
        "scripts/gen_command_catalog.py --check failed; "
        "regenerate docs/design/COMMAND-CATALOG.md\n"
        f"stdout:\n{result.stdout}\n"
        f"stderr:\n{result.stderr}"
    )
    assert CATALOG_DOC_PATH.is_file(), f"generated document not found: {CATALOG_DOC_PATH}"
    head = CATALOG_DOC_PATH.read_text(encoding="utf-8").splitlines()[:1]
    assert head and head[0] == "# Operon 1.0.0 Command Catalog", (
        f"unexpected catalog document title: {head!r}"
    )


def _manifest_documents() -> dict[str, dict[str, object]]:
    documents: dict[str, dict[str, object]] = {}
    for path in sorted((ROOT / "operon" / "module_manifests").glob("*/*/module.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data.get("schema") in {"operon.module/1", "module/1"}
        module = data.get("id")
        assert isinstance(module, str)
        assert module not in documents, f"duplicate manifest: {module}"
        documents[module] = data
    return documents


def test_module_manifests_mirror_the_catalog() -> None:
    catalog = _catalog_commands(_load_catalog())
    documents = _manifest_documents()

    assert set(documents) == CORE_MODULES, sorted(set(documents) ^ CORE_MODULES)
    assert not (ROOT / "operon" / "module_manifests" / "slot-pack").exists()

    declared: set[str] = set()
    for module, document in documents.items():
        commands = document.get("commands")
        assert isinstance(commands, list)
        for command in commands:
            assert isinstance(command, dict)
            command_id = f"{module}.{command['name']}"
            assert command_id in catalog, f"{command_id} is not in builtin.json"
            assert declared.isdisjoint({command_id})
            declared.add(command_id)
            assert catalog[command_id].get("owner") == module
            expected_args = [
                (
                    arg.get("name"),
                    arg.get("flag") or "--" + str(arg.get("name")).replace("_", "-"),
                    arg.get("type"),
                    bool(arg.get("required")),
                )
                for arg in catalog[command_id].get("args", [])
            ]
            manifest_args = [
                (arg.get("name"), arg.get("flag"), arg.get("type"), bool(arg.get("required")))
                for arg in command.get("args", [])
            ]
            assert manifest_args == expected_args, f"{command_id}: argument drift"
            assert command.get("file_flag") == catalog[command_id].get("file_flag")

    expected = {name for name, config in catalog.items() if config.get("owner", "root") != "root"}
    assert declared == expected, sorted(declared ^ expected)


def test_runtime_catalog_loader_matches_the_files() -> None:
    from operon import command_catalog

    loaded = command_catalog.load_catalog(ROOT)
    catalog = _catalog_commands(_load_catalog())
    assert {command.id for command in loaded.commands} == set(catalog)
    assert set(loaded.manifests) == CORE_MODULES
    for command_id, config in catalog.items():
        spec = loaded.by_id(command_id)
        assert spec is not None
        assert spec.owner == config.get("owner", "root")
        assert spec.kind == config.get("kind")
        assert spec.requires_receipt is config.get("requires_receipt")
        assert [arg.name for arg in spec.args] == [
            arg.get("name") for arg in config.get("args", [])
        ]



def test_account_mutation_ticket_flags_match_documented_policy():
    """Account mutations are human-signed one-shot commands (AGENTS.md D21)."""
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    commands = _catalog_commands(data)
    for name in (
        "account.create",
        "account.delete",
        "account.disable",
        "account.enable",
        "account.reset",
        "account.unlock",
    ):
        assert commands[name]["ticket"] == "command", name
    # root.gc is explicitly allowed without a ticket by the model; do not gate it.
    assert commands["root.gc"]["ticket"] == "none"
