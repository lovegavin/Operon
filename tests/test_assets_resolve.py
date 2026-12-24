"""AC6 surface: ``asset resolve`` turns requirements into an ``asset-plan/1``.

These tests exercise the resolver directly and through the root module handler,
covering workspace hits, store hits, path denial, size limits, mount conflicts,
deterministic plan ids and the ``save`` flag.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from operon.assets import resolver
from operon.assets.errors import AssetError
from operon import root_modules


def _requirements(*items: dict) -> dict:
    return {"schema": "asset-requirements/1", "requirements": list(items)}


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
    assert resolver.PLAN_ID_PATTERN.match(plan["plan_id"])
    again = resolver.resolve(data, _requirements(_require("rows", path_hint="input.csv")), "alice")
    assert again["plan_id"] == plan["plan_id"]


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


def test_save_plan_writes_canonical_file(tmp_path):
    data = _workspace(tmp_path)
    (data / "workspaces" / "alice" / "input.csv").write_text("x", encoding="utf-8")
    plan = resolver.resolve(data, _requirements(_require("rows", path_hint="input.csv")), "alice")
    path = resolver.save_plan(data, plan)
    assert path == data / "plans" / (plan["plan_id"] + ".json")
    assert json.loads(path.read_text(encoding="utf-8"))["plan_id"] == plan["plan_id"]


def test_root_module_handler_wires_resolver(tmp_path):
    data = _workspace(tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    (data / "workspaces" / "alice" / "input.csv").write_text("x", encoding="utf-8")
    payload = {
        "module": "asset",
        "kind": "resolve",
        "schema": "asset-requirements/1",
        "requirements": [_require("rows", path_hint="input.csv")],
    }
    ctx = {"root": str(root), "data": str(data), "account": "alice", "role": "owner"}
    result = root_modules.handle(payload, ctx)
    assert result["status"] == "succeeded", result
    assert result["plan"]["entries"][0]["requirement_id"] == "rows"

    missing = root_modules.handle(
        {
            "module": "asset",
            "kind": "resolve",
            "schema": "asset-requirements/1",
            "requirements": [_require("absent", sha256="0" * 64)],
        },
        ctx,
    )
    assert missing["status"] == "failed"
    assert missing["code"] == "asset_unresolved"
    assert missing["unresolved"][0]["requirement_id"] == "absent"


def test_asset_resolution_allows_owned_library_but_keeps_raw_and_foreign_capsules_admin_only(tmp_path):
    data = _workspace(tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    agent = {"root": str(root), "data": str(data), "account": "alice", "role": "agent"}

    from operon.accounts import Accounts

    request = {"module": "asset", "kind": "resolve", "library": "demo",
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

    raw = root_modules.handle(
        {"module": "asset", "kind": "resolve", "schema": "asset-requirements/1",
         "requirements": [_require("rows")]},
        agent,
    )
    assert raw["status"] == "failed"
    assert raw["code"] == "permission_denied"

    foreign = root_modules.handle(
        {"module": "asset", "kind": "resolve", "capsule": "cap1_unknown",
         "save": True},
        agent,
    )
    assert foreign["status"] == "failed"
    assert foreign["code"] == "permission_denied"
