"""Tests for the root module dispatch table and its plan handlers."""

from __future__ import annotations

import json
from pathlib import Path

from operon import root_modules
from operon.capsules import build as capsule_build


REQUIRED = (
    "slot-installer",
    "library-installer",
    "slot-build",
    "library-build",
    "asset",
    "graph",
    "capsule",
    "run",
    "env",
)


def context(root):
    return {"root": str(root), "data": str(root / "data"), "account": "admin"}


def _declaration():
    return {
        "title": "stub operator",
        "entry": "demo.operators",
        "params_schema": {"type": "object", "properties": {}},
        "outputs": [{"name": "rows", "media_type": "application/json"}],
        "artifacts": [],
        "runtime": {"slot": {"name": "python", "protocol": 1}},
    }


def operator_resolver(name, version, operator):
    if (name, version, operator) == ("demo", "1.0.0", "demo.load"):
        return _declaration()
    return None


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
    assert {"slot-build", "library-build"} <= set(entries)
    assert {"slot-pack", "slot-run"}.isdisjoint(entries)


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


def test_retired_slot_pack_module_is_not_dispatched(tmp_path):
    ctx = context(tmp_path)
    source = tmp_path / "tree"
    (source / "bin").mkdir(parents=True)
    (source / "bin" / "operon.cmd").write_text("@echo off\n", encoding="utf-8")
    result = root_modules.handle(
        {"module": "slot-pack", "kind": "pack", "version": "6.0.0", "path": str(source)},
        ctx,
    )
    assert result["status"] == "failed"
    assert result["code"] == "unknown_plan"
    assert not (tmp_path / "data" / "payloads").exists()


def test_graph_save_validates_the_required_fields(tmp_path):
    result = root_modules.handle({"module": "graph", "kind": "save", "graph": {}}, context(tmp_path))
    assert result["status"] == "failed"
    assert result["code"] == "graph_invalid"


def test_graph_save_revisions_and_delete(tmp_path):
    ctx = context(tmp_path)
    first = root_modules.handle(graph_plan(), ctx)
    assert first["status"] == "succeeded"
    assert first["revision"] == 1
    first_path = tmp_path / "data" / "graphs" / "g1" / "1.json"
    assert Path(first["path"]) == first_path
    assert json.loads(first_path.read_text(encoding="utf-8"))["graph_id"] == "g1"

    second = root_modules.handle(graph_plan("g1", name="Demo graph v2"), ctx)
    assert second["status"] == "succeeded"
    assert second["revision"] == 2
    second_path = tmp_path / "data" / "graphs" / "g1" / "2.json"
    assert Path(second["path"]) == second_path
    assert json.loads(first_path.read_text(encoding="utf-8"))["name"] == "Demo graph"
    assert json.loads(second_path.read_text(encoding="utf-8"))["name"] == "Demo graph v2"
    assert second["graph_sha256"] != first["graph_sha256"]

    listed = root_modules.handle({"module": "graph", "kind": "list"}, ctx)
    assert listed["status"] == "succeeded"
    assert [item["graph_id"] for item in listed["graphs"]] == ["g1"]
    assert listed["graphs"][0]["revisions"] == [1, 2]
    assert listed["graphs"][0]["latest_revision"] == 2
    # The pool listing is sufficient to render counts without fetching every
    # graph body through graph.show (which is a receipt-producing command).
    assert listed["graphs"][0]["node_count"] == 1
    assert listed["graphs"][0]["edge_count"] == 0

    deleted = root_modules.handle({"module": "graph", "kind": "delete", "graph_id": "g1"}, ctx)
    assert deleted["status"] == "succeeded"
    assert deleted["deleted"] is True
    assert not (tmp_path / "data" / "graphs" / "g1").exists()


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
        {"module": "capsule", "kind": "build", "graph": "missing"},
        context(tmp_path),
    )
    assert result["status"] == "failed"
    assert result["code"] == "graph_not_found"


def test_capsule_build_freezes_a_stored_graph(tmp_path, monkeypatch):
    ctx = context(tmp_path)
    saved = root_modules.handle(graph_plan("g7"), ctx)
    assert saved["status"] == "succeeded"
    monkeypatch.setattr(capsule_build, "installed_operator_resolver", lambda _data: operator_resolver)

    build = root_modules.handle(
        {"module": "capsule", "kind": "build", "graph": "g7"},
        ctx,
    )
    assert build["status"] == "succeeded", build
    assert str(build["capsule_id"]).startswith("cap1_")
    assert build["step_count"] == 1
    assert Path(build["path"]).exists()
    assert (tmp_path / "data" / "capsules").is_dir()

    missing = root_modules.handle(
        {"module": "run", "kind": "run", "capsule_id": "cap1_" + "0" * 64}, ctx
    )
    assert missing["status"] == "failed"
    assert missing["code"] == "capsule_not_found"

    blocked = root_modules.handle(
        {"module": "run", "kind": "run", "capsule_id": build["capsule_id"]}, ctx
    )
    assert blocked["status"] == "failed"
    assert blocked["code"] == "slot_not_installed"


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


def _valid_env_lock():
    import hashlib
    from operon.assets.canonical import canonical_bytes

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


def test_env_resolve_validates_lock_without_installing(tmp_path):
    lock = _valid_env_lock()
    result = root_modules.handle(_env_envelope(lock), context(tmp_path))
    assert result["status"] == "succeeded", result
    assert result["validated"] is True and result["installed"] is False
    assert result["lock_id"] == lock["lock_id"]
    assert result["plan"]["schema"] == "environment-plan/1"
    assert len(result["plan_id"]) == 64
    assert result["plan"] == {**result["plan"], "plan_id": result["plan_id"]}
    assert not (tmp_path / "data" / "environment-plans").exists()


def test_env_resolve_save_persists_digest_bound_plan(tmp_path):
    lock = _valid_env_lock()
    result = root_modules.handle(_env_envelope(lock, True), context(tmp_path))
    assert result["status"] == "succeeded", result
    destination = tmp_path / "data" / "environment-plans" / (result["plan_id"] + ".json")
    assert result["plan_path"] == str(destination)
    assert json.loads(destination.read_text(encoding="utf-8")) == result["plan"]


def test_env_resolve_rejects_incomplete_and_tampered_lock(tmp_path):
    incomplete = {"schema": "environment-lock/1", "interpreter": {"python": "3.11"}, "dependencies": [], "resources": []}
    result = root_modules.handle(_env_envelope(incomplete), context(tmp_path))
    assert result["status"] == "failed" and result["code"] == "environment_incomplete"
    assert not (tmp_path / "data" / "environment-plans").exists()
    lock = _valid_env_lock()
    lock["fingerprint"] = "sha256:" + "0" * 64
    result = root_modules.handle(_env_envelope(lock, True), context(tmp_path))
    assert result["status"] == "failed" and result["code"] == "environment_incomplete"
    assert not (tmp_path / "data" / "environment-plans").exists()
