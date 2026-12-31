"""Local matches and declared plan extraction under docs/protocol/asset-plan.md."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from operonsi.assets import resolver
from operonsi.assets.errors import AssetError
from operonsi import root_modules


def _requirements(*items: dict) -> dict:
    return {"schema": "asset-requirements", "requirements": list(items)}


def _require(identifier: str, kind: str = "file", mount: str = "input", **selector) -> dict:
    return {
        "id": identifier,
        "kind": kind,
        "mount": mount,
        "required": True,
        "selector": dict(selector),
    }


def _workspace(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    workspace = data / "workspaces" / "alice"
    workspace.mkdir(parents=True)
    return data


def test_workspace_file_resolution_is_deterministic(tmp_path):
    data = _workspace(tmp_path)
    payload = b"a,b\n1,2\n"
    (data / "workspaces" / "alice" / "input.csv").write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    plan = resolver.resolve(data, _requirements(_require("rows", path_hint="input.csv")), "alice")
    entry = plan["entries"][0]
    assert entry["origin"] == "workspace"
    assert entry["sha256"] == digest
    assert entry["size"] == len(payload)
    assert entry["share"] == "workspace"
    assert set(plan) == {"entries", "unresolved"}
    again = resolver.resolve(data, _requirements(_require("rows", path_hint="input.csv")), "alice")
    assert again == plan


def test_store_hit_wins_for_sha_selector(tmp_path):
    data = _workspace(tmp_path)
    payload = b"store-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    blob = data / "assets" / "blobs" / digest
    blob.parent.mkdir(parents=True)
    blob.write_bytes(payload)

    plan = resolver.resolve(
        data,
        _requirements(_require("rows", sha256=digest)),
        "alice",
    )
    assert plan["entries"][0]["origin"] == "store"
    assert plan["entries"][0]["path"] == str(blob)


def test_missing_required_requirement_is_unresolved(tmp_path):
    data = _workspace(tmp_path)
    plan = resolver.resolve(data, _requirements(_require("rows")), "alice")
    assert plan["entries"] == []
    assert plan["unresolved"] == [{"requirement_id": "rows", "reason": "selector_miss"}]


def test_workspace_escape_is_denied(tmp_path):
    data = _workspace(tmp_path)
    (data / "workspaces" / "bob").mkdir()
    plan = resolver.resolve(
        data,
        _requirements(_require("rows", path_hint="../bob/secret.csv")),
        "alice",
    )
    assert plan["unresolved"] == [{"requirement_id": "rows", "reason": "asset_path_denied"}]


def test_size_limit_rejects_files(tmp_path):
    data = _workspace(tmp_path)
    (data / "workspaces" / "alice" / "large.bin").write_bytes(b"12345")
    plan = resolver.resolve(
        data,
        _requirements(_require("rows", path_hint="large.bin", max_bytes=4)),
        "alice",
    )
    assert plan["unresolved"] == [{"requirement_id": "rows", "reason": "size_out_of_range"}]


def test_mount_conflict_is_an_error(tmp_path):
    data = _workspace(tmp_path)
    with pytest.raises(AssetError) as info:
        resolver.resolve(
            data,
            _requirements(
                _require("rows", mount="input"),
                _require("labels", mount="input"),
            ),
            "alice",
        )
    assert info.value.code == "asset_mount_conflict"


def test_command_surfaces_do_not_offer_raw_requirements(tmp_path):
    from operonsi import command_catalog, mcp_server, module_cli
    from src.web.v0 import commands
    from src.web.v0.errors import ApiError

    spec, = [cmd for cmd in command_catalog.load_catalog().commands if cmd.id == "asset.resolve"]
    assert spec.file_flag is None
    properties = mcp_server.input_schema(spec)["properties"]
    assert set(properties) == {"library", "operators", "version", "capsule", "save"}
    with pytest.raises(ApiError) as web:
        commands.argv_for(spec, {"file": "old.json"})
    assert web.value.code == "invalid_argument"
    _, manifest = module_cli.resolve_module(tmp_path, "asset")
    command = module_cli.resolve_command(manifest, "resolve")
    with pytest.raises(module_cli.ModuleError) as cli:
        module_cli.build_payload(command, ["--requirements", "old.json"])
    assert cli.value.code == "usage_error"
    assert module_cli.build_payload(command, ["--library", "tables", "--operators", "table.group"]) == {
        "library": "tables", "operators": "table.group"}


@pytest.mark.parametrize("payload", [
    {"requirements": "absent.json"}, {"requirements": _requirements(_require("rows"))},
    _requirements(_require("rows", path_hint="input.csv")), {"capsule": "cap1_" + "a" * 64},
    {"library": "tables", "operators": "table.group"},
    {"library": "tables", "version": "1.3.0", "operators": "table.group", "requirements": []},
    {"capsule": "cap_" + "a" * 64, "requirements": []},
])
def test_raw_requests_and_history_do_not_issue_a_plan(tmp_path, payload):
    data = _workspace(tmp_path)
    (data / "workspaces" / "alice" / "input.csv").write_bytes(b"x")
    for role in ("owner", "admin", "agent"):
        ctx = {"root": tmp_path, "data": data, "account": "alice", "role": role}
        args = {"module": "asset", "kind": "resolve", **payload, "save": True}
        result = root_modules.handle(args, ctx)
        assert result["status"] == "failed" and result["code"] == "invalid_plan", result
        assert set(result).isdisjoint({"plan", "plan_path", "plan_id", "entries"})
    assert not (data / "plans").exists() and not (data / "asset-plans").exists()


def test_asset_resolution_requires_access_to_installed_library(tmp_path):
    data = _workspace(tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    agent = {"root": str(root), "data": str(data), "account": "alice", "role": "agent"}

    from operonsi.accounts import Accounts

    request = {"module": "asset", "kind": "resolve", "library": "demo", "version": "1.0.0",
               "operators": ["example"], "save": True}
    assert root_modules.handle(request, agent)["code"] == "permission_denied"
    accounts = Accounts(data, root / "secrets")
    accounts.create("owner", "owner")
    accounts.create("alice", "agent")
    library = root_modules.handle(request, agent)
    # Library extraction is available to ordinary authenticated accounts;
    # reaching the lookup (rather than a permission denial) proves the gate.
    assert library["status"] == "failed"
    assert library["code"] == "library_not_installed"
