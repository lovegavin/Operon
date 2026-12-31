"""Focused tests for capsule/1 build, storage and lifecycle commands."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from operonsi import root_modules
from operonsi.assets.canonical import canonical_bytes
from operonsi.capsules import build as capsule_build
from legacy_graph_fixture import seed_graph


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
    return seed_graph(
        tmp_path / "data", graph_document(**overrides), created_by="alice"
    )


def test_build_derives_mixed_protocol_slots_from_operator_manifests(tmp_path) -> None:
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
    assert assets["schema"] == "asset-requirements"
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


def test_slot_declaration_is_required_and_callers_cannot_override(tmp_path) -> None:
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

    # Slot policy comes from the operator product, not the graph or a build caller.
    with pytest.raises(TypeError):
        capsule_build.build_capsule(data, "demo", slots=["python=3"], resolver=resolver)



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
    assert verified["ok"] is False
    assert verified["source"].endswith(document["capsule_id"] + ".json")
    rules = {check["rule"] for check in verified["checks"]}
    assert {1, 2, 3, 4, 6, 9, 11, 12} <= rules
    assert "5,7,8,10" in rules
    preflight = next(
        check for check in verified["checks"] if check["rule"] == "5,7,8,10"
    )
    assert preflight["ok"] is False
    assert preflight.get("skipped")
    assert all(
        check["ok"] is True
        for check in verified["checks"]
        if check["rule"] != "5,7,8,10"
    )

    from_file = capsule_build.verify_capsule(data, None, path=export_path)
    assert from_file["ok"] is False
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
    seed_graph(data, document)

    with pytest.raises(capsule_build.CapsuleError) as info:
        capsule_build.build_capsule(data, "demo", resolver=resolver)
    assert info.value.code == "capsule_invalid"
    assert info.value.detail["missing"] == ["format"]


def _module_ctx(tmp_path: Path, account: str = "tester", **extra: object) -> dict:
    ctx = {
        "root": str(tmp_path),
        "data": str(tmp_path / "data"),
        "account": account,
        "role": "agent",
    }
    ctx.update(extra)
    return ctx


@pytest.mark.parametrize("actor,role", [("alice", "agent"), ("bob", "agent"), ("alice", "owner"), ("admin", "admin")])
def test_historical_capsule_module_reads_without_executing_or_altering_files(tmp_path, monkeypatch, actor, role):
    from operonsi.capsules import interpreter

    data = tmp_path / "data"
    ctx = _module_ctx(tmp_path, actor, role=role)
    seed_graph(data, graph_document(), created_by=actor)
    assert root_modules.handle({"module": "graph", "kind": "list"}, ctx)["count"] == 1
    document = capsule_build.build_capsule(data, "demo", resolver=resolver, created_by="alice")
    capsule_id = document["capsule_id"]
    out = tmp_path / "export.json"
    evidence = data / "runs" / "unchanged.json"
    evidence.parent.mkdir()
    evidence.write_text('{"status":"succeeded"}', encoding="utf-8")

    def unexpected(*args, **kwargs):
        pytest.fail("History must not probe runtime dependencies or change a capsule")

    def snapshot():
        return {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    before = snapshot()
    monkeypatch.setattr(interpreter, "execute", unexpected)
    for name in ("installed_operator_resolver", "build_capsule", "remove_capsule", "load_capsule"):
        monkeypatch.setattr(capsule_build, name, unexpected)
    for kind, params in (
        ("build", {"graph": "demo"}),
        ("build", {"graph": "demo", "slot": ["python=9"]}),
        ("verify", {"id": capsule_id}),
        ("import", {"file": str(evidence)}),
        ("export", {"id": capsule_id, "out": str(out)}),
        ("remove", {"id": capsule_id}),
        ("remove", {"id": "   "}),
    ):
        result = root_modules.handle({"module": "capsule", "kind": kind, **params}, ctx)
        assert result["status"] == "failed" and result["code"] == "history_read_only"
    listed = root_modules.handle({"module": "capsule", "kind": "list"}, ctx)
    assert listed["status"] == "succeeded" and listed["invalid_count"] == 0
    if actor == "bob":
        assert listed["capsules"] == []
    else:
        assert listed["count"] == 1
        row = listed["capsules"][0]
        assert row["capsule_id"] == capsule_id and row["owner"] == "alice"
        assert row["step_count"] == 2 and "slot_protocols" not in row
    assert snapshot() == before
    deleted = root_modules.handle({"module": "graph", "kind": "delete", "graph_id": "demo"}, ctx)
    assert deleted["status"] == "failed" and deleted["code"] == "history_read_only"
    assert snapshot() == before
    (data / "graphs" / "demo" / "1.json").unlink()
    assert root_modules.handle({"module": "capsule", "kind": "list"}, ctx) == listed


def test_local_visibility_does_not_make_archived_capsules_eligible_for_asset_resolution(tmp_path, monkeypatch):
    from operonsi.root_state import root_fingerprint

    data = tmp_path / "data"
    _saved(tmp_path)
    (data / "root_id").write_text("permanent-id", encoding="utf-8")
    local = root_fingerprint(tmp_path)
    def seed(creator):
        return capsule_build.build_capsule(data, "demo", resolver=resolver, created_by=creator)["capsule_id"]

    own = seed({"account": "alice", "root_id": local})
    foreign = seed({"account": "alice", "root_id": "elsewhere"})
    unqualified = seed({"account": "alice"})
    missing = seed("")
    ctx = _module_ctx(tmp_path, "alice", role="agent")
    plan = {"module": "capsule", "kind": "list", "root_id": "elsewhere", "role": "owner"}
    assert [item["capsule_id"] for item in root_modules.handle(plan, ctx)["capsules"]] == [own]
    # The retired input is refused before a lookup, regardless of who owns it.
    def unexpected(*args, **kwargs):
        pytest.fail("Asset extraction must not consult an archived capsule")

    with monkeypatch.context() as guard:
        guard.setattr(capsule_build, "load_capsule", unexpected)
        guard.setattr(capsule_build, "scan_capsules", unexpected)
        for account, role in (("alice", "agent"), ("admin", "admin"), ("owner", "owner")):
            reader = _module_ctx(tmp_path, account, role=role)
            for capsule_id in (own, foreign, unqualified, missing, "cap1_" + "f" * 64):
                denied = root_modules.handle({"module": "asset", "kind": "resolve", "capsule": capsule_id,
                                              "save": True}, reader)
                assert denied["status"] == "failed" and denied["code"] == "invalid_plan"
                assert not {"plan", "plan_id", "plan_path", "entries"}.intersection(denied)
                assert capsule_id not in json.dumps(denied)
    assert not (data / "asset-plans").exists() and not (data / "plans").exists()
    (data / "root_id").unlink()
    assert root_modules.handle(plan, ctx)["capsules"] == []
    assert not (data / "root_id").exists()
    assert root_modules.handle(plan, _module_ctx(tmp_path, "owner", role="agent"))["capsules"] == []
    assert root_modules.handle(plan, _module_ctx(tmp_path, "admin", role="admin"))["count"] == 4


def test_corrupt_capsule_is_isolated_and_reported_with_declared_owner(tmp_path) -> None:
    data = tmp_path / "data"
    _saved(tmp_path)
    alice = capsule_build.build_capsule(data, "demo", resolver=resolver, created_by="alice")
    _saved(tmp_path, name="Demo v2")
    bob = capsule_build.build_capsule(data, "demo", resolver=resolver, created_by="bob")
    assert alice["capsule_id"] != bob["capsule_id"]

    victim = data / "capsules" / (alice["capsule_id"] + ".json")
    broken = json.loads(victim.read_text(encoding="utf-8"))
    broken["slot_protocols"] = [{"name": "python", "protocol": 999}]
    victim.write_text(json.dumps(broken), encoding="utf-8")

    rows, invalid = capsule_build.scan_capsules(data)
    assert [row["capsule_id"] for row in rows] == [bob["capsule_id"]]
    assert len(invalid) == 1
    assert invalid[0]["capsule_id"] == alice["capsule_id"]
    assert invalid[0]["status"] == "invalid"
    assert invalid[0]["code"] == "capsule_invalid"
    assert "slot_protocols" in invalid[0]["message"]
    assert invalid[0]["created_by"] == "alice"

    # Ordinary read APIs keep their list return shape but healthy siblings survive.
    assert [row["capsule_id"] for row in capsule_build.list_capsules(data)] == [
        bob["capsule_id"]
    ]

    alice_view = root_modules.handle({"module": "capsule", "kind": "list"}, _module_ctx(tmp_path, "alice"))
    assert alice_view["status"] == "succeeded"
    assert alice_view["capsules"] == []
    assert alice_view["count"] == 0
    assert alice_view["invalid_count"] == 1
    assert alice_view["invalid_capsules"][0]["capsule_id"] == alice["capsule_id"]
    assert alice_view["invalid_capsules"][0]["code"] == "capsule_invalid"

    bob_view = root_modules.handle({"module": "capsule", "kind": "list"}, _module_ctx(tmp_path, "bob"))
    assert bob_view["count"] == 1
    assert bob_view["capsules"][0]["capsule_id"] == bob["capsule_id"]
    assert bob_view["invalid_count"] == 0

    admin_view = root_modules.handle(
        {"module": "capsule", "kind": "list"}, _module_ctx(tmp_path, "admin", role="owner")
    )
    assert admin_view["count"] == 1
    assert admin_view["invalid_count"] == 1
    assert admin_view["invalid_capsules"][0]["capsule_id"] == alice["capsule_id"]

    # Index refresh after isolating the bad record is scoped to valid rows, so
    # deleting the healthy capsule does not fail because its damaged sibling exists.
    removed = capsule_build.remove_capsule(data, bob["capsule_id"])
    assert removed["deleted"] is True
    index = json.loads((data / "capsules" / "index.json").read_text(encoding="utf-8"))
    assert index["capsules"] == []


def test_remove_handler_refuses_corrupt_capsule_without_deleting(tmp_path) -> None:
    data = tmp_path / "data"
    _saved(tmp_path)
    alice = capsule_build.build_capsule(
        data, "demo", resolver=resolver, created_by="alice"
    )
    _saved(tmp_path, name="Demo for bob")
    bob = capsule_build.build_capsule(
        data, "demo", resolver=resolver, created_by="bob"
    )
    assert alice["capsule_id"] != bob["capsule_id"]

    victim = data / "capsules" / (alice["capsule_id"] + ".json")
    broken = json.loads(victim.read_text(encoding="utf-8"))
    broken["slot_protocols"] = [{"name": "python", "protocol": 999}]
    original = json.dumps(broken).encode("utf-8")
    victim.write_bytes(original)

    bob_ctx = _module_ctx(tmp_path, "bob")
    listed = root_modules.handle({"module": "capsule", "kind": "list"}, bob_ctx)
    assert listed["count"] == 1
    assert listed["invalid_count"] == 0

    denied = root_modules.handle(
        {"module": "capsule", "kind": "remove", "id": alice["capsule_id"]}, bob_ctx
    )
    assert denied["status"] == "failed"
    assert denied["code"] == "history_read_only"
    assert victim.is_file()
    assert victim.read_bytes() == original
    again = root_modules.handle({"module": "capsule", "kind": "list"}, bob_ctx)
    assert again["count"] == 1
    assert again["invalid_count"] == 0
