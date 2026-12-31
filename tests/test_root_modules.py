"""Tests for the root module dispatch table and its plan handlers."""

from __future__ import annotations

import json
from pathlib import Path

from operonsi import root_modules
from legacy_graph_fixture import seed_graph


REQUIRED = (
    "library-installer",
    "library-build",
    "asset",
    "graph",
    "capsule",
    "run",
    "env",
)


def context(root):
    return {"root": str(root), "data": str(root / "data"), "account": "admin"}


def graph_document(graph_id="g1", **overrides):
    document = {
        "graph_id": graph_id,
        "name": "Demo graph",
        "nodes": [
            {
                "id": "load",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.load",
                },
                "params": {},
            }
        ],
        "edges": [],
    }
    document.update(overrides)
    return document


def graph_plan(graph_id="g1", **overrides):
    return {"module": "graph", "kind": "save", "graph": graph_document(graph_id, **overrides)}


def test_catalog_advertises_the_required_modules():
    entries = {entry["name"]: entry for entry in root_modules.MODULES}
    for name in REQUIRED:
        entry = entries[name]
        assert entry["version"] == "1"
        assert entry["kinds"]
        assert entry["description"]
    assert set(REQUIRED) == set(entries)
    retired = {"slot-build", "slot-installer", "slot-pack", "slot-run"}
    assert retired.isdisjoint(row["name"] for row in root_modules._MODULE_FALLBACK)
    assert retired.isdisjoint(module for module, _ in root_modules._HANDLERS)


def test_unknown_module_is_a_failed_receipt(tmp_path):
    plan = {"kind": "save", "graph": {}}
    result = root_modules.handle(plan, {**context(tmp_path), "module": "no-such"})
    assert result["status"] == "failed"
    assert result["code"] == "unknown_plan"


def test_unknown_kind_is_a_failed_receipt(tmp_path):
    plan = {"module": "graph", "kind": "explode"}
    result = root_modules.handle(plan, context(tmp_path))
    assert result["status"] == "failed"
    assert result["code"] == "history_read_only"


def test_unimplemented_modules_refuse_every_plan(tmp_path):
    result = root_modules.handle({"module": "library-build", "kind": "build"}, context(tmp_path))
    assert result["status"] == "failed"
    assert result["code"] == "not_implemented"
    assert "library-build" in result["message"]


def test_env_status_reports_the_fixed_root(tmp_path):
    ctx = context(tmp_path)
    registry = {"trees": {"old": {"version": "6.0.0", "path": str(tmp_path / "old")}}}
    (tmp_path / "trees.json").write_text(json.dumps(registry), encoding="utf-8")
    result = root_modules.handle({"module": "env", "kind": "status"}, ctx)
    assert result["status"] == "succeeded"
    assert result["platform"]
    assert result["root"] == str(tmp_path)
    assert "slot_versions" not in result
    assert result["tree_count"] == 1


def test_retired_slot_pack_module_is_not_dispatched(tmp_path):
    ctx = context(tmp_path)
    source = tmp_path / "tree"
    (source / "bin").mkdir(parents=True)
    (source / "bin" / "operonsi.cmd").write_text("@echo off\n", encoding="utf-8")
    result = root_modules.handle(
        {"module": "slot-pack", "kind": "pack", "version": "6.0.0", "path": str(source)},
        ctx,
    )
    assert result["status"] == "failed"
    assert result["code"] == "slot_retired"
    assert not (tmp_path / "data" / "payloads").exists()


def test_old_graph_store_is_read_only_even_for_admin(tmp_path):
    ctx = dict(context(tmp_path), role="admin")
    first = seed_graph(ctx["data"], graph_document(), created_by="admin")
    second = seed_graph(ctx["data"], graph_document(name="Demo graph v2"), created_by="admin")
    assert second["graph_sha256"] != first["graph_sha256"]
    snapshots = {Path(row["path"]): Path(row["path"]).read_bytes() for row in (first, second)}
    for plan in (graph_plan(), {"module": "graph", "kind": "delete", "graph_id": "g1"}):
        assert root_modules.handle(plan, ctx)["code"] == "history_read_only"
    assert all(path.read_bytes() == before for path, before in snapshots.items())

    listed = root_modules.handle({"module": "graph", "kind": "list"}, ctx)
    assert listed["status"] == "succeeded"
    assert [item["graph_id"] for item in listed["graphs"]] == ["g1"]
    assert listed["graphs"][0]["revisions"] == [1, 2]
    assert listed["graphs"][0]["latest_revision"] == 2
    # The pool listing is sufficient to render counts without fetching every
    # graph body through graph.show (which is a receipt-producing command).
    assert listed["graphs"][0]["node_count"] == 1
    assert listed["graphs"][0]["edge_count"] == 0

    for row in (first, second):
        plan = {"module": "graph", "kind": "show", "graph_id": "g1", "revision": row["revision"]}
        assert root_modules.handle(plan, ctx)["graph"] == row["document"]


def test_asset_status_counts_plans_and_assets(tmp_path):
    from operonsi.assets.plan import finalize_plan, publish_plan

    data = tmp_path / "data"
    (data / "plans").mkdir(parents=True)
    (data / "plans" / "one.json").write_text("{}", encoding="utf-8")
    (data / "assets" / "entry-a").mkdir(parents=True)
    ctx = dict(context(tmp_path), role="admin")
    query = {"module": "asset", "kind": "status"}
    assert root_modules.handle(query, ctx)["plans"] == 0
    plan = finalize_plan({"schema": "asset-plan", "entries": [],
                          "source": {"type": "library", "name": "demo", "library_version": "1.0.0"}})
    saved = publish_plan(data, plan, origin={"kind": "library", "name": "demo", "library_version": "1.0.0"})
    result = root_modules.handle(query, ctx)
    assert result["status"] == "succeeded"
    assert result["plans"] == 1
    assert result["assets"] == 1
    damaged = saved.parent / ("a" * 64 + ".json")
    damaged.write_bytes(b"{}")
    invalid = root_modules.handle(query, ctx)
    assert invalid["plans"] == 1 and invalid["plans_incomplete"] is True


def test_history_cannot_create_a_capsule_or_start_a_run(tmp_path):
    ctx = context(tmp_path)
    saved = seed_graph(ctx["data"], graph_document("g7"), created_by="admin")
    graph = Path(saved["path"])
    before = graph.read_bytes()
    for plan in (
        {"module": "capsule", "kind": "build", "graph": "missing"},
        {"module": "capsule", "kind": "build", "graph": "g7"},
        {"module": "run", "kind": "run", "capsule_id": "sbx1_" + "a" * 64, "execute": True},
        {"module": "run", "kind": "run", "capsule_id": "cap1_" + "b" * 64, "execute": False},
    ):
        result = root_modules.handle(plan, ctx)
        assert result["status"] == "failed" and result["code"] == "history_read_only"
    assert graph.read_bytes() == before
    for directory in ("capsules", "runs", "journal"):
        assert not (tmp_path / "data" / directory).exists()


def test_direct_install_uninstall_and_pack_leave_files_untouched(tmp_path):
    source = tmp_path / "tree"
    source.mkdir()
    entry = source / "entry"
    entry.write_bytes(b"example")
    for module, kind in (("slot-installer", "install"), ("slot-installer", "uninstall"), ("slot-build", "build")):
        plan = {"module": module, "kind": kind, "version": "6.0.0", "payload": str(source)}
        result = root_modules.handle(plan, context(tmp_path))
        assert result["status"] == "failed" and result["code"] == "slot_retired"
        assert entry.read_bytes() == b"example"
        assert list(tmp_path.iterdir()) == [source]


def test_library_installer_refuses_a_missing_wheel(tmp_path):
    result = root_modules.handle(
        {"module": "library-installer", "kind": "install"}, context(tmp_path)
    )
    assert result["status"] == "failed"
    assert result["code"] == "payload_missing"


def _valid_env_lock():
    import hashlib
    from operonsi.assets.canonical import canonical_bytes

    lock = {
        "schema": "environment-lock/1",
        "interpreter": {"python": "3.11", "sha256": "a" * 64, "id": "python-3.11", "version": "3.11.9"},
        "dependencies": [],
        "resources": [],
    }
    lock["lock_id"] = hashlib.sha256(canonical_bytes(lock)).hexdigest()
    lock["fingerprint"] = "sha256:" + hashlib.sha256(canonical_bytes(lock)).hexdigest()
    return lock


def _env_envelope(lock, save=False):
    return {"module": "env", "kind": "resolve", **lock, "save": save}


def test_no_old_environment_lock_can_choose_an_interpreter_or_save_plans(tmp_path):
    lock = _valid_env_lock()
    for candidate in (lock, {**lock, "fingerprint": "sha256:" + "0" * 64}, {}):
        for save in (False, True):
            result = root_modules.handle(_env_envelope(candidate, save), context(tmp_path))
            assert result["status"] == "failed" and result["code"] == "history_read_only"
            assert "plan" not in result
    assert not list(tmp_path.iterdir())
