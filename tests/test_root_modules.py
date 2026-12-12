"""Tests for the root module dispatch table and its plan handlers."""

from __future__ import annotations

import json
from pathlib import Path

from operon import root_modules


REQUIRED = (
    "slot-installer",
    "library-installer",
    "asset",
    "graph",
    "capsule",
    "run",
    "env",
)


def context(root):
    return {"root": str(root), "data": str(root / "data"), "account": "admin"}


def graph_plan(graph_id="g1", **overrides):
    graph = {
        "graph_id": graph_id,
        "nodes": [],
        "edges": [],
        "slot_version": "1.0",
        "asset_plan": {},
    }
    graph.update(overrides)
    return {"module": "graph", "kind": "save", "graph": graph}


def test_catalog_advertises_the_required_modules():
    entries = {entry["name"]: entry for entry in root_modules.MODULES}
    for name in REQUIRED:
        entry = entries[name]
        assert entry["version"] == "1"
        assert entry["kinds"]
        assert entry["description"]
    assert {"slot-pack", "slot-run"} <= set(entries)


def test_unknown_module_is_a_failed_receipt(tmp_path):
    plan = {"kind": "save", "graph": {}}
    result = root_modules.handle(plan, {**context(tmp_path), "module": "no-such"})
    assert result["status"] == "failed"
    assert result["code"] == "unknown_plan"


def test_unknown_kind_is_a_failed_receipt(tmp_path):
    plan = {"module": "graph", "kind": "explode"}
    result = root_modules.handle(plan, context(tmp_path))
    assert result["status"] == "failed"
    assert result["code"] == "unknown_plan"


def test_unimplemented_modules_refuse_every_plan(tmp_path):
    result = root_modules.handle({"module": "slot-run", "kind": "start"}, context(tmp_path))
    assert result["status"] == "failed"
    assert result["code"] == "not_implemented"
    assert "slot-run" in result["message"]


def test_env_status_reports_the_fixed_root(tmp_path):
    ctx = context(tmp_path)
    payload = tmp_path / "payload"
    (payload / "bin").mkdir(parents=True)
    (payload / "bin" / "operon.cmd").write_text("@echo off\n", encoding="utf-8")
    installed = root_modules.handle(
        {
            "module": "slot-installer",
            "kind": "install",
            "version": "6.0.0",
            "install_uuid": "env-1",
            "payload": str(payload),
        },
        ctx,
    )
    assert installed["status"] == "succeeded", installed
    result = root_modules.handle({"module": "env", "kind": "status"}, ctx)
    assert result["status"] == "succeeded"
    assert result["platform"]
    assert result["root"] == str(tmp_path)
    assert "6.0.0" in result["slot_versions"]
    assert result["tree_count"] == 1


def test_slot_pack_writes_one_zip_under_the_data_area(tmp_path):
    ctx = context(tmp_path)
    source = tmp_path / "tree"
    (source / "bin").mkdir(parents=True)
    (source / "bin" / "operon.cmd").write_text("@echo off\n", encoding="utf-8")
    result = root_modules.handle(
        {"module": "slot-pack", "kind": "pack", "version": "6.0.0", "path": str(source)},
        ctx,
    )
    assert result["status"] == "succeeded", result
    archive = Path(result["path"])
    assert archive.is_file()
    assert archive.parent == tmp_path / "data" / "payloads"
    assert len(result["sha256"]) == 64


def test_graph_save_validates_the_required_fields(tmp_path):
    result = root_modules.handle({"module": "graph", "kind": "save", "graph": {}}, context(tmp_path))
    assert result["status"] == "failed"
    assert result["code"] == "invalid_plan"


def test_graph_save_duplicate_and_delete(tmp_path):
    ctx = context(tmp_path)
    first = root_modules.handle(graph_plan(), ctx)
    assert first["status"] == "succeeded"
    stored = tmp_path / "data" / "graphs" / "g1.json"
    assert stored.is_file()
    assert json.loads(stored.read_text(encoding="utf-8"))["graph_id"] == "g1"

    duplicate = root_modules.handle(graph_plan(), ctx)
    assert duplicate["status"] == "failed"
    assert duplicate["code"] == "graph_exists"

    listed = root_modules.handle({"module": "graph", "kind": "list"}, ctx)
    assert listed["status"] == "succeeded"
    assert [item["graph_id"] for item in listed["graphs"]] == ["g1"]

    deleted = root_modules.handle({"module": "graph", "kind": "delete", "graph_id": "g1"}, ctx)
    assert deleted["status"] == "succeeded"
    assert not stored.exists()


def test_asset_status_counts_plans_and_assets(tmp_path):
    data = tmp_path / "data"
    (data / "plans").mkdir(parents=True)
    (data / "plans" / "one.json").write_text("{}", encoding="utf-8")
    (data / "assets" / "entry-a").mkdir(parents=True)
    result = root_modules.handle({"module": "asset", "kind": "status"}, context(tmp_path))
    assert result["status"] == "succeeded"
    assert result["plans"] == 1
    assert result["assets"] == 1


def test_run_with_execute_true_reports_a_missing_capsule(tmp_path):
    result = root_modules.handle(
        {"module": "run", "kind": "run", "capsule_id": "sbx1_" + "a" * 64, "execute": True},
        context(tmp_path),
    )
    assert result["status"] == "failed"
    assert result["code"] == "capsule_not_found"
    assert result["capsule_id"].startswith("sbx1_")


def test_capsule_build_requires_a_stored_graph(tmp_path):
    result = root_modules.handle(
        {"module": "capsule", "kind": "build", "graph_id": "missing"},
        context(tmp_path),
    )
    assert result["status"] == "failed"
    assert result["code"] == "graph_not_found"


def test_capsule_build_freezes_a_stored_graph(tmp_path):
    ctx = context(tmp_path)
    graph = {
        "graph_id": "g7",
        "nodes": [{"node": "n1", "operator": "demo"}],
        "edges": [],
        "slot_version": "1.0",
        "asset_plan": {},
    }
    saved = root_modules.handle({"module": "graph", "kind": "save", "graph": graph}, ctx)
    assert saved["status"] == "succeeded"

    build = root_modules.handle(
        {
            "module": "capsule",
            "kind": "build",
            "graph_id": "g7",
            "steps": [{"step_id": "s1", "operator": "demo"}],
            "operators": {"demo": {"main.py": "print(1)\n"}},
        },
        ctx,
    )
    assert build["status"] == "succeeded", build
    assert str(build["capsule_id"]).startswith("sbx1_")
    assert (tmp_path / "data" / "capsules").is_dir()

    missing = root_modules.handle(
        {"module": "run", "kind": "run", "capsule_id": "sbx1_" + "0" * 64}, ctx
    )
    assert missing["status"] == "failed"
    assert missing["code"] == "capsule_not_found"

    blocked = root_modules.handle(
        {"module": "run", "kind": "run", "capsule_id": build["capsule_id"]}, ctx
    )
    assert blocked["status"] == "failed"
    assert blocked["code"] == "library_missing"


def test_slot_installer_installs_and_forgets_a_payload_directory(tmp_path):
    ctx = context(tmp_path)
    payload = tmp_path / "payload"
    (payload / "bin").mkdir(parents=True)
    (payload / "bin" / "operon.cmd").write_text("@echo off\n", encoding="utf-8")
    installed = root_modules.handle(
        {
            "module": "slot-installer",
            "kind": "install",
            "version": "6.0.0",
            "install_uuid": "install-1",
            "payload": str(payload),
        },
        ctx,
    )
    assert installed["status"] == "succeeded", installed
    assert installed["tree_fp"].startswith("tf-")
    assert Path(installed["path"]).is_dir()

    forgotten = root_modules.handle(
        {"module": "slot-installer", "kind": "uninstall", "tree_fp": installed["tree_fp"]},
        ctx,
    )
    assert forgotten["status"] == "succeeded"
    assert not Path(installed["path"]).exists()


def test_slot_versions_are_kept_until_explicitly_deleted(tmp_path):
    ctx = context(tmp_path)
    installed = {}
    for version, uuid in (("6.0.0", "keep-1"), ("6.0.1", "keep-2")):
        payload = tmp_path / ("payload-" + version)
        (payload / "bin").mkdir(parents=True)
        (payload / "bin" / "operon.cmd").write_text("@echo off\n", encoding="utf-8")
        result = root_modules.handle(
            {
                "module": "slot-installer",
                "kind": "install",
                "version": version,
                "install_uuid": uuid,
                "payload": str(payload),
            },
            ctx,
        )
        assert result["status"] == "succeeded", result
        installed[version] = Path(result["path"])

    # Installing a newer version never garbage-collects the old one.
    assert all(path.is_dir() for path in installed.values())
    status = root_modules.handle({"module": "env", "kind": "status"}, ctx)
    assert sorted(status["slot_versions"]) == ["6.0.0", "6.0.1"]
    assert status["tree_count"] == 2

    # Only an explicit uninstall removes a version.
    removed = root_modules.handle(
        {"module": "slot-installer", "kind": "uninstall", "version": "6.0.0"}, ctx
    )
    assert removed["status"] == "succeeded", removed
    assert not installed["6.0.0"].exists()
    assert installed["6.0.1"].is_dir()


def test_library_installer_refuses_a_missing_wheel(tmp_path):
    result = root_modules.handle(
        {"module": "library-installer", "kind": "install"}, context(tmp_path)
    )
    assert result["status"] == "failed"
    assert result["code"] == "payload_missing"
