"""Focused tests for capsule/1 build, storage and lifecycle commands."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from operon import root_modules
from operon.assets.canonical import canonical_bytes
from operon.capsules import build as capsule_build
from operon.graphs import store as graph_store


def _declaration(slot=("python", 1), params_schema=None, outputs=("result",)):
    declaration = {
        "title": "stub operator",
        "entry": "demo.operators",
        "params_schema": params_schema or {"type": "object", "properties": {}},
        "outputs": [{"name": name, "media_type": "application/json"} for name in outputs],
        "artifacts": [],
    }
    if slot is not None:
        declaration["runtime"] = {"slot": {"name": slot[0], "protocol": slot[1]}}
    return declaration


DECLARATIONS = {
    ("demo", "1.0.0", "demo.load"): _declaration(outputs=("rows",)),
    ("demo", "1.0.0", "demo.write"): _declaration(
        slot=("python", 2),
        params_schema={
            "type": "object",
            "properties": {"format": {"type": "string"}},
            "required": ["format"],
        },
        outputs=("written",),
    ),
}


def resolver(name, version, operator):
    return DECLARATIONS.get((name, version, operator))


def graph_document(**overrides: object) -> dict:
    document: dict = {
        "graph_id": "demo",
        "name": "Demo graph",
        "nodes": [
            {
                "id": "load",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.load",
                },
                "params": {},
            },
            {
                "id": "write",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.write",
                },
                "params": {"format": "json"},
            },
        ],
        "edges": [{"from": "load", "to": "write", "to_input": "rows"}],
        "requirements": [
            {
                "id": "table",
                "kind": "file",
                "mount": "table.csv",
                "required": True,
                "selector": {"path_hint": "input/table.csv", "format": "csv"},
            }
        ],
    }
    document.update(overrides)
    return document


def _saved(tmp_path: Path, **overrides: object) -> dict:
    return graph_store.save_graph(
        tmp_path / "data", graph_document(**overrides), created_by="alice"
    )


def test_build_pins_operators_slots_and_assets(tmp_path) -> None:
    data = tmp_path / "data"
    saved = _saved(tmp_path)
    document = capsule_build.build_capsule(
        data,
        "demo",
        created_by="alice",
        resolver=resolver,
        created_at="2026-01-01T00:00:00Z",
    )

    assert document["schema"] == "capsule/1"
    assert document["graph"] == {
        "name": "Demo graph",
        "graph_sha256": saved["graph_sha256"],
        "revision": 1,
    }
    assert [step["index"] for step in document["steps"]] == [0, 1]
    load_step, write_step = document["steps"]
    assert load_step["id"] == "load"
    assert write_step["id"] == "write"
    assert load_step["operator"] == {
        "library": "demo",
        "name": "demo.load",
        "version": "1.0.0",
    }
    assert write_step["operator"] == {
        "library": "demo",
        "name": "demo.write",
        "version": "1.0.0",
    }
    assert load_step["params"] == {}
    assert write_step["params"] == {"format": "json"}
    assert load_step["slot"] == {"name": "python", "protocol": 1}
    assert write_step["slot"] == {"name": "python", "protocol": 2}
    assert load_step["outputs"] == [{"name": "rows", "media_type": "application/json"}]
    assert write_step["inputs"] == [{"from": "step:0", "to": "rows"}]
    assert load_step["inputs"] == []
    assert load_step["limits"] == dict(capsule_build.DEFAULT_LIMITS)

    assert document["slot_protocols"] == [
        {"name": "python", "protocol": 1},
        {"name": "python", "protocol": 2},
    ]
    assets = document["requirements"]["assets"]
    assert assets["schema"] == "asset-requirements/1"
    assert [entry["id"] for entry in assets["requirements"]] == ["table"]
    assert document["environment"] == {
        "lock_sha256": None,
        "tool_version": capsule_build.TOOL_VERSION,
    }
    assert document["created_at"] == "2026-01-01T00:00:00Z"
    assert document["created_by"] == "alice"

    expected_id = "cap1_" + hashlib.sha256(
        canonical_bytes(
            {key: value for key, value in document.items() if key != "capsule_id"}
        )
    ).hexdigest()
    assert document["capsule_id"] == expected_id

    stored_path = data / "capsules" / (expected_id + ".json")
    assert stored_path.is_file()
    stored = json.loads(stored_path.read_text(encoding="utf-8"))
    assert stored["capsule_id"] == expected_id
    assert stored == document

    listed = capsule_build.list_capsules(data)
    assert listed[0]["capsule_id"] == expected_id
    assert listed[0]["graph"]["revision"] == 1
    index = json.loads(
        (data / "capsules" / "index.json").read_text(encoding="utf-8")
    )
    assert index["schema"] == "capsule-index/1"
    assert index["capsules"][0]["capsule_id"] == expected_id

    validated = capsule_build.validate_capsule(document)
    assert validated["capsule_id"] == expected_id


def test_rebuild_is_deterministic_and_graph_change_changes_id(tmp_path) -> None:
    data = tmp_path / "data"
    _saved(tmp_path)
    first = capsule_build.build_capsule(
        data, "demo", resolver=resolver, created_at="2026-01-01T00:00:00Z"
    )
    second = capsule_build.build_capsule(
        data, "demo", resolver=resolver, created_at="2026-01-01T00:00:00Z"
    )
    assert first["capsule_id"] == second["capsule_id"]

    _saved(tmp_path, name="Demo v2")
    third = capsule_build.build_capsule(
        data, "demo", resolver=resolver, created_at="2026-01-01T00:00:00Z"
    )
    assert third["graph"]["revision"] == 2
    assert third["capsule_id"] != first["capsule_id"]
    assert third["capsule_id"].startswith("cap1_")

    pinned = capsule_build.build_capsule(
        data, "demo@1", resolver=resolver, created_at="2026-01-01T00:00:00Z"
    )
    assert pinned["capsule_id"] == first["capsule_id"]


def test_slot_pin_required_and_mismatch(tmp_path) -> None:
    data = tmp_path / "data"
    _saved(tmp_path)

    def undeclared(name, version, operator):
        return {"title": "stub", "entry": "demo.operators",
                "params_schema": {"type": "object", "properties": {}},
                "outputs": [{"name": "x", "media_type": "application/json"}],
                "artifacts": []}

    with pytest.raises(capsule_build.CapsuleError) as info:
        capsule_build.build_capsule(data, "demo", resolver=undeclared)
    assert info.value.code == "slot_pin_required"

    bound = capsule_build.build_capsule(data, "demo", slots=["python=3"], resolver=undeclared)
    assert {step["slot"]["protocol"] for step in bound["steps"]} == {3}

    with pytest.raises(capsule_build.CapsuleError) as info:
        capsule_build.build_capsule(data, "demo", slots=["python=2"], resolver=resolver)
    assert info.value.code == "slot_pin_mismatch"
    assert info.value.detail["slot"] == {"name": "python", "protocol": 1}


def test_import_export_verify_list_round_trip(tmp_path, monkeypatch) -> None:
    data = tmp_path / "data"
    _saved(tmp_path)
    lock_path = tmp_path / "env-lock.json"
    lock_path.write_text(
        json.dumps({"schema": "env-lock/1", "python": "3.12.0"}), encoding="utf-8"
    )
    lock_document = {"schema": "env-lock/1", "python": "3.12.0"}

    document = capsule_build.build_capsule(
        data, "demo", lock=lock_path, resolver=resolver,
        created_at="2026-01-01T00:00:00Z",
    )
    assert document["environment"]["lock_sha256"] == capsule_build.lock_sha256(lock_document)
    assert document["environment"]["tool_version"] == capsule_build.TOOL_VERSION

    export_path = tmp_path / "exports" / "demo.capsule.json"
    exported = capsule_build.export_capsule(data, document["capsule_id"], export_path)
    assert exported["bytes"] == export_path.stat().st_size
    assert exported["capsule_id"] == document["capsule_id"]
    payload = json.loads(export_path.read_text(encoding="utf-8"))
    assert payload == json.loads(canonical_bytes(document))

    verified = capsule_build.verify_capsule(data, document["capsule_id"])
    assert verified["ok"] is True
    assert verified["source"].endswith(document["capsule_id"] + ".json")
    rules = {check["rule"] for check in verified["checks"]}
    assert {1, 2, 3, 4, 6, 9, 11, 12} <= rules
    assert "5,7,8,10" in rules
    assert all(check.get("ok", True) for check in verified["checks"])

    from_file = capsule_build.verify_capsule(data, None, path=export_path)
    assert from_file["ok"] is True
    assert from_file["source"] == str(export_path)

    with pytest.raises(capsule_build.CapsuleError) as info:
        capsule_build.verify_capsule(data, document["capsule_id"], lock={
            "schema": "env-lock/1", "python": "3.13.0"
        })
    assert info.value.code == "environment_lock_mismatch"

    record = capsule_build.import_capsule(data, export_path, lock=lock_path)
    assert record["capsule_id"] == document["capsule_id"]
    assert record["lock_checked"] is True
    assert record["source"].endswith("demo.capsule.json")
    assert record["graph"]["revision"] == 1

    inline = capsule_build.import_capsule(data, json.loads(export_path.read_text(encoding="utf-8")))
    assert inline["capsule_id"] == document["capsule_id"]

    tampered = json.loads(export_path.read_text(encoding="utf-8"))
    tampered["steps"][0]["params"] = {"injected": True}
    with pytest.raises(capsule_build.CapsuleError) as info:
        capsule_build.validate_capsule(tampered)
    assert info.value.code == "capsule_invalid"


def test_missing_required_param_blocks_build(tmp_path) -> None:
    data = tmp_path / "data"
    document = graph_document()
    document["nodes"][1]["params"] = {}
    graph_store.save_graph(data, document)

    with pytest.raises(capsule_build.CapsuleError) as info:
        capsule_build.build_capsule(data, "demo", resolver=resolver)
    assert info.value.code == "capsule_invalid"
    assert info.value.detail["missing"] == ["format"]


def test_module_handlers_round_trip(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(capsule_build, "installed_operator_resolver", lambda data: resolver)
    ctx = {
        "root": str(tmp_path),
        "data": str(tmp_path / "data"),
        "account": "tester",
    }

    saved = root_modules.handle(
        {"module": "graph", "kind": "save", "graph": graph_document()}, ctx
    )
    assert saved["status"] == "succeeded"
    assert saved["graph_id"] == "demo"
    assert saved["revision"] == 1

    listed = root_modules.handle({"module": "graph", "kind": "list"}, ctx)
    assert listed["status"] == "succeeded"
    assert listed["count"] == 1

    built = root_modules.handle(
        {"module": "capsule", "kind": "build", "graph": "demo"}, ctx
    )
    assert built["status"] == "succeeded"
    assert built["capsule_id"].startswith("cap1_")
    assert built["step_count"] == 2

    bad = root_modules.handle(
        {"module": "capsule", "kind": "build", "graph": "demo", "slot": ["python=9"]}, ctx
    )
    assert bad["status"] == "failed"
    assert bad["code"] == "slot_pin_mismatch"

    verified = root_modules.handle(
        {"module": "capsule", "kind": "verify", "id": built["capsule_id"]}, ctx
    )
    assert verified["status"] == "succeeded"
    assert verified["ok"] is True

    capsules = root_modules.handle({"module": "capsule", "kind": "list"}, ctx)
    assert capsules["count"] == 1

    out = tmp_path / "export.json"
    exported = root_modules.handle(
        {"module": "capsule", "kind": "export", "id": built["capsule_id"], "out": str(out)},
        ctx,
    )
    assert exported["status"] == "succeeded"
    assert exported["bytes"] == out.stat().st_size

    imported = root_modules.handle(
        {"module": "capsule", "kind": "import", "file": str(out)}, ctx
    )
    assert imported["status"] == "succeeded"
    assert imported["capsule_id"] == built["capsule_id"]

    deleted = root_modules.handle(
        {"module": "graph", "kind": "delete", "graph_id": "demo"}, ctx
    )
    assert deleted["status"] == "succeeded"
    assert deleted["deleted"] is True

    missing = root_modules.handle(
        {"module": "graph", "kind": "delete", "graph_id": "demo"}, ctx
    )
    assert missing["status"] == "failed"
    assert missing["code"] == "graph_not_found"

    no_graph = root_modules.handle(
        {"module": "capsule", "kind": "build", "graph": "demo"}, ctx
    )
    assert no_graph["status"] == "failed"
    assert no_graph["code"] == "graph_not_found"
