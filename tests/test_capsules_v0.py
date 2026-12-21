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
    graph_store.save_graph(data, document)

    with pytest.raises(capsule_build.CapsuleError) as info:
        capsule_build.build_capsule(data, "demo", resolver=resolver)
    assert info.value.code == "capsule_invalid"
    assert info.value.detail["missing"] == ["format"]


def test_module_handlers_round_trip(tmp_path, monkeypatch) -> None:
    from operon.slots import installer as slot_installer

    monkeypatch.setattr(capsule_build, "installed_operator_resolver", lambda data: resolver)
    monkeypatch.setattr(
        slot_installer,
        "list_slots",
        lambda root: [
            {"name": "python", "version": "3.12.0", "protocol": 1},
            {"name": "python", "version": "3.13.0", "protocol": 2},
        ],
    )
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
    capability_checks = {check["rule"]: check for check in verified["checks"]}
    assert capability_checks[5]["ok"] is True
    assert capability_checks[7]["ok"] is True
    assert capability_checks[8]["ok"] is True
    assert capability_checks[10]["ok"] is True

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


def test_remove_is_accepted_by_mailbox_plan_type_allowlist(tmp_path) -> None:
    """The real mailbox boundary must accept capsule-remove, not only handlers."""
    from operon.mailbox import Mailbox

    data = tmp_path / "data"
    _saved(tmp_path)
    document = capsule_build.build_capsule(
        data, "demo", resolver=resolver, created_by="alice"
    )
    envelope = Mailbox(data).submit(
        "capsule",
        "1",
        "capsule-remove",
        {"id": document["capsule_id"]},
        actor={"account": "alice", "role": "user"},
        channel="cli",
    )
    assert envelope["plan_type"] == "capsule-remove"
    assert envelope["module"] == "capsule"
    assert envelope["module_version"] == "1"
    assert envelope["payload"] == {"id": document["capsule_id"]}
    assert root_modules._KIND_BY_PLAN_TYPE["capsule-remove"] == "remove"


def _module_ctx(tmp_path: Path, account: str = "tester", **extra: object) -> dict:
    ctx = {
        "root": str(tmp_path),
        "data": str(tmp_path / "data"),
        "account": account,
    }
    ctx.update(extra)
    return ctx


def test_verify_handler_uses_installed_context_and_name_unavailable_checks(
    tmp_path, monkeypatch
) -> None:
    """A stored-id verify must not be green without real installed capabilities."""

    from operon.slots import installer as slot_installer

    data = tmp_path / "data"
    _saved(tmp_path)
    document = capsule_build.build_capsule(
        data, "demo", resolver=resolver, created_by="alice"
    )
    ctx = _module_ctx(tmp_path, "alice")
    monkeypatch.setattr(capsule_build, "installed_operator_resolver", lambda data: resolver)

    monkeypatch.setattr(slot_installer, "list_slots", lambda root: [])
    unavailable = root_modules.handle(
        {"module": "capsule", "kind": "verify", "id": document["capsule_id"]}, ctx
    )
    assert unavailable["status"] == "succeeded"
    assert unavailable["ok"] is False
    checks = {check["rule"]: check for check in unavailable["checks"]}
    assert checks[5]["ok"] is False
    assert checks[5].get("skipped")
    # Operators remain independently answerable when the slot store is empty.
    assert checks[7]["ok"] is True
    assert checks[8]["ok"] is True
    # There is still no root-wide resource-ceiling source: render it as skipped,
    # not as a failed capability and not as a hidden green check.
    assert checks[10]["ok"] is True
    assert checks[10].get("skipped")

    monkeypatch.setattr(
        slot_installer,
        "list_slots",
        lambda root: [
            {"name": "python", "version": "3.12.0", "protocol": 1},
            {"name": "python", "version": "3.13.0", "protocol": 2},
        ],
    )
    verified = root_modules.handle(
        {"module": "capsule", "kind": "verify", "id": document["capsule_id"]}, ctx
    )
    assert verified["status"] == "succeeded"
    assert verified["ok"] is True
    rules = {check["rule"] for check in verified["checks"]}
    assert {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12} <= rules

    # A non-empty slot store with no installed operator declarations must also
    # be an explicit negative check rather than the old aggregate green pass.
    monkeypatch.setattr(
        capsule_build, "installed_operator_resolver", lambda data: (lambda *args: None)
    )
    no_operators = root_modules.handle(
        {"module": "capsule", "kind": "verify", "id": document["capsule_id"]}, ctx
    )
    assert no_operators["status"] == "succeeded"
    assert no_operators["ok"] is False
    missing = {check["rule"]: check for check in no_operators["checks"]}
    assert missing[5]["ok"] is True
    assert missing[7]["ok"] is False and missing[7].get("skipped")
    assert missing[8]["ok"] is False and missing[8].get("skipped")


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
    assert denied["code"] == "capsule_invalid"
    assert victim.is_file()
    assert victim.read_bytes() == original
    again = root_modules.handle({"module": "capsule", "kind": "list"}, bob_ctx)
    assert again["count"] == 1
    assert again["invalid_count"] == 0


def test_remove_handler_maps_load_io_error_without_touching_capsule(
    tmp_path, monkeypatch
) -> None:
    data = tmp_path / "data"
    _saved(tmp_path)
    alice = capsule_build.build_capsule(
        data, "demo", resolver=resolver, created_by="alice"
    )
    victim = capsule_build.capsule_path(data, alice["capsule_id"])
    original = victim.read_bytes()

    def unreadable(*args, **kwargs):
        raise OSError("simulated unreadable capsule store")

    def must_not_remove(*args, **kwargs):
        raise AssertionError("remove_capsule must not run after a load error")

    monkeypatch.setattr(capsule_build, "load_capsule", unreadable)
    monkeypatch.setattr(capsule_build, "remove_capsule", must_not_remove)
    result = root_modules.handle(
        {"module": "capsule", "kind": "remove", "id": alice["capsule_id"]},
        _module_ctx(tmp_path, "alice"),
    )
    assert result["status"] == "failed"
    assert result["code"] == "io_error"
    assert victim.is_file()
    assert victim.read_bytes() == original


def test_remove_handler_authorizes_and_preserves_run_evidence(tmp_path) -> None:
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

    runs = data / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    run_record = runs / "run-keep.json"
    run_record.write_text('{"run_id": "run-keep", "status": "succeeded"}\n', encoding="utf-8")
    before = run_record.read_bytes()

    alice_ctx = _module_ctx(tmp_path, "alice")
    bob_ctx = _module_ctx(tmp_path, "bob")
    admin_ctx = _module_ctx(tmp_path, "root-admin", role="owner")

    empty = root_modules.handle(
        {"module": "capsule", "kind": "remove", "id": "   "}, alice_ctx
    )
    assert empty["status"] == "failed"
    assert empty["code"] == "invalid_plan"

    # An ordinary account cannot delete another account's capsule, and the
    # failed authorization attempt is not a successful removal.
    denied = root_modules.handle(
        {"module": "capsule", "kind": "remove", "id": alice["capsule_id"]}, bob_ctx
    )
    assert denied["status"] == "failed"
    assert denied["code"] == "forbidden"
    assert capsule_build.capsule_path(data, alice["capsule_id"]).is_file()

    removed = root_modules.handle(
        {"module": "capsule", "kind": "remove", "id": alice["capsule_id"]}, alice_ctx
    )
    assert removed["status"] == "succeeded"
    assert removed["capsule_id"] == alice["capsule_id"]
    assert removed["deleted"] is True
    assert removed["verified_gone"] is True
    assert not capsule_build.capsule_path(data, alice["capsule_id"]).exists()
    index = json.loads((data / "capsules" / "index.json").read_text(encoding="utf-8"))
    assert alice["capsule_id"] not in {row.get("capsule_id") for row in index["capsules"]}
    assert run_record.read_bytes() == before

    # Removing an already-removed capsule is reported as not found, never as
    # another successful deletion.
    missing = root_modules.handle(
        {"module": "capsule", "kind": "remove", "id": alice["capsule_id"]}, alice_ctx
    )
    assert missing["status"] == "failed"
    assert missing["code"] == "capsule_not_found"

    # The capsule pool is admin-visible; admins may remove another owner's row.
    admin_removed = root_modules.handle(
        {"module": "capsule", "kind": "remove", "id": bob["capsule_id"]}, admin_ctx
    )
    assert admin_removed["status"] == "succeeded"
    assert admin_removed["deleted"] is True
    assert root_modules.handle({"module": "capsule", "kind": "list"}, admin_ctx)["count"] == 0
