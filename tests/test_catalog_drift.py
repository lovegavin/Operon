"""Check command ownership and adapter drift against executable declarations."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "operonsi" / "builtin.json"
COMMAND_NAME = re.compile(r"^[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+$")
ROLES = {"owner", "admin", "user", "anonymous"}
TICKETS = {"none", "plan", "command"}
ARG_TYPES = {"string", "integer", "number", "boolean", "object"}
CORE_MODULES = {
    "asset",
    "capsule",
    "env",
    "graph",
    "library-build",
    "library-installer",
    "run",
}

MODULES = {
    "asset",
    "capsule",
    "env",
    "graph",
    "library-build",
    "library-installer",
    "run",
}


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


def test_studio_queries_are_registered():
    studio = (ROOT / "src/web/v0/studio/app.js").read_text(encoding="utf-8")
    names = set(re.findall(r'(?:runQuery|commandWithTicket|taskWithTicket|executeCommand)\("([a-z.-]+)"(?=\s*[,\)])', studio))
    assert {"root.targets", "analysis.list", "analysis.preview"} <= names
    assert "capsule.list" not in names
    assert names <= set(_catalog_commands(_load_catalog()))


def test_tool_names_are_unique_and_cover_catalog():
    from operonsi import mcp_server
    tools = mcp_server.tool_definitions()
    assert len(tools) == len({tool.name for tool in tools})
    assert {tool.command.id for tool in tools} == set(_catalog_commands(_load_catalog()))


def test_review_requires_an_exact_destination_and_sends_no_work():
    from operonsi import mcp_server, root_cli
    tools = {tool.command.id: tool for tool in mcp_server.tool_definitions()}
    assert "remote.run" not in tools
    for name in ("remote.check", "root.targets"):
        assert "analysis.review" in tools[name].description
    assert "before the next step" in tools["remote.logout"].description
    tool = tools["analysis.review"]
    fields = {"target": "peer", "capsule": "frozen", "expected_root_id": "r", "expected_account": "a"}
    assert set(fields) <= set(tool.input_schema["required"])
    argv = mcp_server._build_arguments(tool.command, fields)
    parsed = root_cli._build_parser().parse_args(["analysis", "review", *argv])
    assert parsed.expected_root_id == "r" and parsed.expected_account == "a"
    assert parsed.capsule == "frozen" and parsed.target == "peer"


def test_agent_can_manage_personal_targets():
    from operonsi import mcp_server
    tools = mcp_server.tool_definitions(account={"role": "agent"})
    names = {tool.command.id for tool in tools}
    assert {"root.targets", "remote.login", "remote.use", "remote.check"} <= names
    assert {"remote.add", "remote.remove", "remote.connect"} <= names


def test_private_save_file_map_excludes_text_and_build_can_reuse_selection():
    from operonsi import mcp_server

    tools = {tool.command.id: tool for tool in mcp_server.tool_definitions()}
    objects = {(name, key) for name, tool in tools.items()
               for key, field in tool.input_schema["properties"].items() if field["type"] == "object"}
    assert objects == {("analysis.save", "files"), ("analysis.build-files", "files")}
    files = tools["analysis.save"].input_schema["properties"]["files"]
    local = tools["analysis.build-files"].input_schema["properties"]["files"]
    assert local["additionalProperties"]["oneOf"][0] == files["additionalProperties"]
    assert local["minProperties"] == files["minProperties"] == 0
    item = files["additionalProperties"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == set(item["properties"]) == {"path", "bytes", "sha256"}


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
        if not isinstance(roles, list) or (not roles and name not in {
            "account.create", "account.disable", "account.enable", "account.unlock", "elevated.list", "elevated.revoke", "host.run",
            "host.serve", "host.service", "library-build.build", "root.audit", "root.backup", "root.gc",
            "root.mode", "root.restore", "root.shared-mount", "root.tls",
        }):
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


def _manifest_documents() -> dict[str, dict[str, object]]:
    documents: dict[str, dict[str, object]] = {}
    for path in sorted((ROOT / "operonsi" / "module_manifests").glob("*/*/module.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data.get("schema") in {"operonsi.module/1", "module/1"}
        module = data.get("id")
        assert isinstance(module, str)
        assert module not in documents, f"duplicate manifest: {module}"
        documents[module] = data
    return documents


def test_module_manifests_mirror_the_catalog() -> None:
    catalog = _catalog_commands(_load_catalog())
    documents = _manifest_documents()

    assert set(documents) == CORE_MODULES, sorted(set(documents) ^ CORE_MODULES)
    assert not (ROOT / "operonsi" / "module_manifests" / "slot-pack").exists()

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
    from operonsi import command_catalog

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


def test_logout_requires_exact_fields_and_a_boolean_mode_in_http():
    from src.web.v0.commands import argv_for, find_command
    from src.web.v0.errors import ApiError

    spec = find_command(ROOT, "remote.logout")
    args = {"name": "lab", "expected_root_id": "root:example",
            "expected_account": "worker", "expected_expires_at": "2099-01-01T00:00:00+00:00"}
    for key in args:
        for value in (None, True, 5, 0, ["text"]):
            with pytest.raises(ApiError):
                argv_for(spec, {**args, key: value})
        with pytest.raises(ApiError):
            argv_for(spec, {k: v for k, v in args.items() if k != key})
    for value in (0, 1, None, "false", [], {}):
        with pytest.raises(ApiError):
            argv_for(spec, dict(args, local_only=value))
    for flag in (False, True):
        assert ("--local-only" in argv_for(spec, dict(args, local_only=flag))) == flag


def test_logout_is_an_explicit_scope_and_never_takes_sign_in_secrets():
    from operonsi import mcp_server

    def tools(scope):
        return {spec.command.id: spec.input_schema for spec in
                mcp_server.tool_definitions(account={"role": "agent", "scope": scope})}

    for scope in ("@analysis", "@results", "remote.*", "*.logout", "remote.login,remote.use,remote.check"):
        assert "remote.logout" not in tools(scope)
    schema = tools("remote.logout")["remote.logout"]
    assert set(schema["required"]) == {"name", "expected_root_id", "expected_account", "expected_expires_at"}
    assert set(schema["properties"]) == {*schema["required"], "local_only"}
    assert schema["properties"]["local_only"]["type"] == "boolean"
