"""Runtime loader for the 1.0.0 command catalog.

The catalog has one source of truth: ``operonsi/builtin.json`` for root built-in
commands plus one manifest per core module under
``operonsi/module_manifests/<module>/<version>/module.json``. CLI, MCP, UI and
HTTP adapters read this module instead of keeping their own command lists;
``tests/test_catalog_drift.py`` keeps the deployed files and the generated
document in sync.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

BUILTIN_SCHEMA = "builtin/1"
MANIFEST_SCHEMAS = frozenset({"operonsi.module/1", "module/1"})
CATALOG_MODULE = "root"
MANIFEST_GLOB = "*/1/module.json"
ARG_TYPES = frozenset({"string", "integer", "number", "boolean", "object"})

ROOT_FAMILIES = (
    "analysis",
    "workspace",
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
)
MODULE_ORDER = (
    "asset",
    "capsule",
    "env",
    "graph",
    "library-build",
    "library-installer",
    "run",
)


class CatalogError(ValueError):
    """A shipped catalog file is missing or malformed."""


@dataclass(frozen=True)
class ArgSpec:
    """One command argument or flag."""

    name: str
    type: str
    required: bool
    flag: str | None = None
    enum: tuple[str, ...] = ()
    repeatable: bool = False
    positional: bool = False
    help: str = ""

    @classmethod
    def from_document(cls, raw: Mapping[str, Any], where: str) -> "ArgSpec":
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            raise CatalogError(f"{where}: argument name is required")
        arg_type = raw.get("type")
        if arg_type not in ARG_TYPES:
            raise CatalogError(f"{where}: unsupported argument type {arg_type!r}")
        flag = raw.get("flag")
        if flag is not None and not str(flag).startswith("--"):
            raise CatalogError(f"{where}: flag must start with '--'")
        enum = raw.get("enum") or ()
        return cls(
            name=name,
            type=arg_type,
            required=bool(raw.get("required", False)),
            flag=flag,
            enum=tuple(enum),
            repeatable=bool(raw.get("repeatable", False)),
            positional=bool(raw.get("positional", False)),
            help=str(raw.get("description") or raw.get("help") or ""),
        )


@dataclass(frozen=True)
class CommandSpec:
    """One catalog command, independent of which surface invokes it."""

    id: str
    owner: str
    name: str
    kind: str
    description: str
    roles: tuple[str, ...]
    mutates: bool
    requires_receipt: bool
    ticket: str
    args: tuple[ArgSpec, ...] = ()
    file_flag: str | None = None
    file_required: bool = False

    @property
    def usage(self) -> str:
        parts: list[str] = []
        if self.file_flag:
            metavar = self.file_flag[2:].upper().replace("-", "_")
            token = f"{self.file_flag} {metavar}"
            parts.append(token if self.file_required else f"[{token}]")
        for arg in self.args:
            metavar = arg.name.upper()
            if arg.enum:
                metavar = "|".join(arg.enum)
            token = f"{arg.flag} {metavar}" if arg.flag else metavar
            if arg.repeatable:
                token += "..."
            parts.append(token if arg.required else f"[{token}]")
        return " ".join(parts) if parts else "—"


@dataclass(frozen=True)
class ModuleManifest:
    """One installed core module manifest."""

    id: str
    version: str
    protocol: int
    summary: str
    path: Path
    commands: tuple[CommandSpec, ...] = ()


@dataclass(frozen=True)
class Catalog:
    """The complete catalog: root built-ins plus every module manifest."""

    commands: tuple[CommandSpec, ...]
    manifests: Mapping[str, ModuleManifest] = field(default_factory=dict)

    def __contains__(self, command_id: object) -> bool:
        return any(command.id == command_id for command in self.commands)

    def by_id(self, command_id: str) -> CommandSpec | None:
        for command in self.commands:
            if command.id == command_id:
                return command
        return None

    def owned_by(self, owner: str) -> tuple[CommandSpec, ...]:
        return tuple(command for command in self.commands if command.owner == owner)

    def module_owner(self, command_id: str) -> str:
        return command_id.split(".", 1)[0]


def _read_json(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CatalogError(f"{path}: catalog file not found") from exc
    except json.JSONDecodeError as exc:
        raise CatalogError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise CatalogError(f"{path}: catalog document must be an object")
    return document


def _parse_args(raw_args: Any, where: str) -> tuple[ArgSpec, ...]:
    if raw_args is None:
        return ()
    if not isinstance(raw_args, list):
        raise CatalogError(f"{where}: args must be a list")
    args = tuple(ArgSpec.from_document(raw, f"{where}.{index}") for index, raw in enumerate(raw_args))
    names = [arg.name for arg in args]
    if len(set(names)) != len(names):
        raise CatalogError(f"{where}: duplicate argument names")
    return args


def _load_builtin(base: Path) -> tuple[CommandSpec, ...]:
    document = _read_json(base / "operonsi" / "builtin.json")
    if document.get("schema") != BUILTIN_SCHEMA:
        raise CatalogError(f"builtin.json: schema must be {BUILTIN_SCHEMA!r}")
    if document.get("module") != CATALOG_MODULE:
        raise CatalogError(f"builtin.json: module must be {CATALOG_MODULE!r}")
    raw_commands = document.get("commands")
    if not isinstance(raw_commands, list):
        raise CatalogError("builtin.json: commands must be a list")

    commands: list[CommandSpec] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_commands):
        where = f"builtin.json: commands[{index}]"
        if not isinstance(raw, dict):
            raise CatalogError(f"{where}: command must be an object")
        name = raw.get("name")
        if not isinstance(name, str) or "." not in name:
            raise CatalogError(f"{where}: command name must be dotted")
        if name in seen:
            raise CatalogError(f"{where}: duplicate command {name!r}")
        seen.add(name)
        kind = raw.get("kind")
        if kind not in {"query", "invoke"}:
            raise CatalogError(f"{where}: kind must be 'query' or 'invoke'")
        mutates = kind == "invoke"
        if bool(raw.get("mutates", mutates)) != mutates:
            raise CatalogError(f"{where}: mutates must equal (kind == 'invoke')")
        requires_receipt = bool(raw.get("requires_receipt", mutates))
        if requires_receipt != mutates:
            raise CatalogError(f"{where}: requires_receipt must equal mutates")
        ticket = raw.get("ticket", "none")
        if ticket not in {"none", "plan", "command"}:
            raise CatalogError(f"{where}: unsupported ticket kind {ticket!r}")
        if kind == "query" and ticket != "none":
            raise CatalogError(f"{where}: queries cannot require a ticket")
        owner = raw.get("owner", CATALOG_MODULE)
        if owner == CATALOG_MODULE:
            family = name.split(".", 1)[0]
            if family not in ROOT_FAMILIES:
                raise CatalogError(f"{where}: unknown root family {family!r}")
        elif owner not in MODULE_ORDER:
            raise CatalogError(f"{where}: unknown module owner {owner!r}")
        if owner != CATALOG_MODULE and not name.startswith(f"{owner}."):
            raise CatalogError(f"{where}: command must be prefixed with {owner!r}")
        commands.append(
            CommandSpec(
                id=name,
                owner=owner,
                name=name,
                kind=kind,
                description=str(raw.get("description") or ""),
                roles=tuple(raw.get("roles", ())),
                mutates=mutates,
                requires_receipt=requires_receipt,
                ticket=ticket,
                args=_parse_args(raw.get("args"), where),
                file_flag=raw.get("file_flag"),
                file_required=bool(raw.get("file_required", False)),
            )
        )
    return tuple(commands)


def _load_manifest(path: Path, manifest_root: Path) -> ModuleManifest:
    document = _read_json(path)
    if document.get("schema") not in MANIFEST_SCHEMAS:
        raise CatalogError(f"{path}: unsupported manifest schema")
    module = document.get("id")
    if not isinstance(module, str) or not module:
        raise CatalogError(f"{path}: manifest id is required")
    if path.parent.parent.name != module:
        raise CatalogError(f"{path}: directory does not match module id {module!r}")
    if module not in MODULE_ORDER:
        raise CatalogError(f"{path}: unknown core module {module!r}")
    summary = document.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise CatalogError(f"{path}: summary is required")
    protocol = document.get("protocol")
    if not isinstance(protocol, int) or protocol < 1:
        raise CatalogError(f"{path}: protocol must be a positive integer")
    raw_commands = document.get("commands")
    if not isinstance(raw_commands, list):
        raise CatalogError(f"{path}: commands must be a list")

    commands: list[CommandSpec] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_commands):
        where = f"{path}: commands[{index}]"
        if not isinstance(raw, dict):
            raise CatalogError(f"{where}: command must be an object")
        name = raw.get("name")
        if not isinstance(name, str) or not name:
            raise CatalogError(f"{where}: command name is required")
        kind = raw.get("kind")
        if not isinstance(kind, str) or not kind:
            raise CatalogError(f"{where}: kind is required")
        if name in seen:
            raise CatalogError(f"{where}: duplicate command {name!r}")
        seen.add(name)
        command_id = f"{module}.{name}"
        commands.append(
            CommandSpec(
                id=command_id,
                owner=module,
                name=name,
                kind=kind,
                description=str(raw.get("summary") or raw.get("description") or ""),
                roles=("owner", "admin"),
                mutates=False,
                requires_receipt=False,
                ticket="none",
                args=_parse_args(raw.get("args"), where),
                file_flag=raw.get("file_flag"),
                file_required=bool(raw.get("file_required", False)),
            )
        )
    return ModuleManifest(
        id=module,
        version=str(document.get("version") or "1"),
        protocol=protocol,
        summary=summary.strip(),
        path=path,
        commands=tuple(commands),
    )


def load_catalog(root: Path | None = None) -> Catalog:
    """Load and validate every shipped catalog source for ``root``."""
    base = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    manifests_path = base / "operonsi" / "module_manifests"
    manifests: dict[str, ModuleManifest] = {}
    for path in sorted(manifests_path.glob(MANIFEST_GLOB)):
        manifest = _load_manifest(path, manifests_path)
        if manifest.id in manifests:
            raise CatalogError(f"{path}: duplicate manifest for {manifest.id!r}")
        manifests[manifest.id] = manifest

    builtin = _load_builtin(base)
    by_id = {command.id: command for command in builtin}
    for manifest in manifests.values():
        for command in manifest.commands:
            catalog_command = by_id.get(command.id)
            if catalog_command is None:
                raise CatalogError(f"{manifest.path}: {command.id} is not in builtin.json")
            if catalog_command.owner != manifest.id:
                raise CatalogError(
                    f"{manifest.path}: {command.id} is owned by {catalog_command.owner!r}"
                )

    manifest_ids = {
        command.id for manifest in manifests.values() for command in manifest.commands
    }
    missing = sorted(
        command.id for command in builtin
        if command.owner != CATALOG_MODULE and command.id not in manifest_ids
    )
    if missing:
        raise CatalogError("module commands missing from manifests: " + ", ".join(missing))

    from .url_operations import catalog_commands

    ordered = sorted(catalog_commands(builtin), key=_sort_key)
    return Catalog(
        commands=tuple(ordered),
        manifests=dict(sorted(manifests.items())),
    )


def _sort_key(command: CommandSpec) -> tuple[int, int, str]:
    if command.owner == CATALOG_MODULE:
        family = command.id.split(".", 1)[0]
        index = ROOT_FAMILIES.index(family) if family in ROOT_FAMILIES else len(ROOT_FAMILIES)
        return (0, index, command.id)
    index = MODULE_ORDER.index(command.owner) if command.owner in MODULE_ORDER else len(MODULE_ORDER)
    return (1, index, command.id)


def load_commands(root: Path | None = None) -> tuple[CommandSpec, ...]:
    """Convenience wrapper returning only the ordered command tuple."""
    return load_catalog(root).commands


def iter_commands(root: Path | None = None, owner: str | None = None) -> Iterable[CommandSpec]:
    for command in load_catalog(root).commands:
        if owner is None or command.owner == owner:
            yield command
