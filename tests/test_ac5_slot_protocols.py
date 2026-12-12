"""AC5: multiple slot protocol versions coexist, resolve per protocol, and
removal of a protocol makes resolution fail with installed alternatives."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from operon.slots import (
    SlotError,
    build_slot_package,
    install_slot,
    list_slots,
    resolve_slot,
    uninstall_slot,
)


def _make_slot(tmp_path: Path, version: str, protocol: int) -> Path:
    source = tmp_path / f"align-{protocol}"
    (source / "payload").mkdir(parents=True)
    (source / "payload" / "clock.py").write_text("print('ok')\n", encoding="utf-8")
    manifest = {
        "schema": "slot-manifest/1",
        "name": "align",
        "version": version,
        "protocol": protocol,
        "sdk": {"required": "operator-sdk/1"},
        "entry": {"command": ["python", "clock.py"], "mode": "stdio"},
        "capabilities": ["clock"],
        "stateful": False,
        "limits": {},
        "created_at": "2026-12-12T00:00:00Z",
        "built_by": "test",
    }
    (source / "slot-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    package = tmp_path / f"align-{version}.opslot"
    build_slot_package(source, package)
    return package


def test_protocol_versions_resolve_and_fail_after_removal(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    install_slot(root, _make_slot(tmp_path, "1.0.0", 1))
    install_slot(root, _make_slot(tmp_path, "2.0.0", 2))

    assert [row["version"] for row in list_slots(root, name="align")] == ["1.0.0", "2.0.0"]
    assert resolve_slot(root, "align", protocol=1)["version"] == "1.0.0"
    assert resolve_slot(root, "align", protocol=2)["version"] == "2.0.0"
    # a capsule step pinned by protocol dispatches to that protocol's slot.
    assert resolve_slot(root, "align", protocol=2)["protocol"] == 2

    uninstall_slot(root, "align", "2.0.0")
    with pytest.raises(SlotError) as full:
        resolve_slot(root, "align", protocol=2)
    assert full.value.code == "slot_protocol_unavailable"
    assert full.value.detail["alternatives"] == [1]
    assert resolve_slot(root, "align", protocol=1)["version"] == "1.0.0"
