"""S7: installing a newer slot version is atomic and never disturbs the old tree."""

from __future__ import annotations

import json
from pathlib import Path

from operon import root_modules
from operon.slot_select import select_for_capsule, tree_inventory

SLOT_ABI = "1"


def context(root: Path) -> dict:
    return {"root": str(root), "data": str(root / "data"), "account": "admin"}


def payload(root: Path, version: str) -> Path:
    base = root / ("payload-" + version)
    (base / "bin").mkdir(parents=True)
    (base / "bin" / "operon.cmd").write_text("@echo off\n", encoding="utf-8")
    slot = base / "slots" / SLOT_ABI / version
    slot.mkdir(parents=True)
    (slot / "entry.txt").write_text(version + "\n", encoding="utf-8")
    return base


def install(root: Path, version: str, install_uuid: str, path: Path | None = None) -> dict:
    return root_modules.handle(
        {
            "module": "slot-installer",
            "kind": "install",
            "version": version,
            "install_uuid": install_uuid,
            "payload": str(path or payload(root, version)),
        },
        context(root),
    )


def requirement(version: str | None = None) -> dict:
    row = {"slot_abi": SLOT_ABI}
    if version is not None:
        row["slot_version"] = version
    return {"required_slots": [row]}


def test_new_slot_install_selects_latest_but_pinned_capsule_keeps_old(tmp_path):
    first = install(tmp_path, "6.0.0", "s7-v1")
    assert first["status"] == "succeeded", first
    old_path = Path(first["path"])

    second = install(tmp_path, "6.0.1", "s7-v2")
    assert second["status"] == "succeeded", second
    new_path = Path(second["path"])
    assert old_path.is_dir() and new_path.is_dir()
    assert old_path != new_path

    pinned = select_for_capsule(tmp_path, requirement("6.0.0"))
    assert pinned["tree_version"] == "6.0.0"
    assert pinned["slots"][0]["slot_version"] == "6.0.0"

    latest = select_for_capsule(tmp_path, requirement())
    assert latest["tree_version"] == "6.0.1"
    assert latest["slots"][0]["slot_version"] == "6.0.1"


def test_running_tree_files_are_untouched_by_a_later_install(tmp_path):
    first = install(tmp_path, "6.0.0", "s7-run-v1")
    old_tree = Path(first["path"])
    entry = old_tree / "slots" / SLOT_ABI / "6.0.0" / "entry.txt"
    before = (entry.read_text(encoding="utf-8"), entry.stat().st_mtime_ns)

    second = install(tmp_path, "6.0.1", "s7-run-v2")
    assert second["status"] == "succeeded", second

    after = (entry.read_text(encoding="utf-8"), entry.stat().st_mtime_ns)
    assert after == before


def test_failed_upgrade_leaves_registry_and_selection_unchanged(tmp_path):
    first = install(tmp_path, "6.0.0", "s7-fail-v1")
    assert first["status"] == "succeeded", first
    registry = tmp_path / "trees.json"
    before = registry.read_text(encoding="utf-8")
    versions_before = [tree["tree_version"] for tree in tree_inventory(tmp_path)]

    broken = tmp_path / "missing-payload"
    failed = install(tmp_path, "6.0.1", "s7-fail-v2", path=broken)
    assert failed["status"] == "failed", failed
    assert registry.read_text(encoding="utf-8") == before
    assert [tree["tree_version"] for tree in tree_inventory(tmp_path)] == versions_before

    still = select_for_capsule(tmp_path, requirement())
    assert still["tree_version"] == "6.0.0"
    assert json.loads(before)
