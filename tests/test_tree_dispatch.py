"""Historical installations cannot select the interpreter. See docs/protocol/capsule-run.md."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from operonsi.analysis_queue import work_once
from operonsi.tree_registry import TreeRegistry
from test_analysis_queue import local, snapshot, stored

ENTRY = "OperonSI Studio.exe"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def _version_module(version: str, slot_abi: int | None, minors: dict | None) -> str:
    lines = [f'VERSION = "{version}"']
    if slot_abi is not None:
        lines.append(f"SLOT_ABI = {slot_abi}")
    if minors:
        rendered = ", ".join(f"{key}: {tuple(value)!r}" for key, value in minors.items())
        lines.append(f"SLOT_MINORS = {{{rendered}}}")
    return "\n".join(lines) + "\n"


def install_tree(root: Path, *, uuid_value: str, slot_abi: int | None = 2,
                 minors: dict | None = None, version: str = "6.0.9") -> str:
    """Install one consistent tree payload and return its fingerprint."""
    payload_root = root / "versions" / ("v-" + uuid_value)
    payload_root.mkdir(parents=True)
    entry_bytes = b"MZ-operonsi-entry"
    entry = payload_root / ENTRY
    entry.write_bytes(entry_bytes)
    entry.chmod(0o755)
    _write(payload_root / "operonsi" / "version.py", _version_module(version, slot_abi, minors))
    payload = hashlib.sha256(entry_bytes + uuid_value.encode()).hexdigest()
    _write(payload_root / "installation.json", json.dumps({"payload_sha256": payload}))
    _write(payload_root / "package-manifest.json", json.dumps({
        "version": version,
        "files": [{"path": ENTRY, "bytes": len(entry_bytes),
                   "sha256": hashlib.sha256(entry_bytes).hexdigest()}],
    }))
    return TreeRegistry(root).add(version, payload, uuid_value, install_path=payload_root)["tree_fp"]


@pytest.mark.parametrize("declared", [None, 1, 2, 999])
def test_historical_payloads_cannot_change_or_own_frozen_execution(local, monkeypatch, declared):
    accounts, _, queue, ws, capsule = local
    root = accounts.data_root.parent
    first = ws.run(capsule, "before")
    older = install_tree(root, uuid_value="uuid-a", slot_abi=1)
    newer = install_tree(root, uuid_value="uuid-b", slot_abi=declared, minors={2: ("2.0.0",)})
    registry = TreeRegistry(root)
    assert {row["tree_fp"] for row in registry.trees()} == {older, newer}
    assert all(registry.verify(fp)["ok"] for fp in (older, newer))
    before = snapshot(root / "versions")
    plan = ws.capsules / capsule / "plan.json"
    frozen = plan.read_bytes()

    def forbidden(*args, **kwargs):
        pytest.fail("The executing root consulted a historical tree")

    monkeypatch.setenv("OPERONSI_TREE_FP", newer)
    monkeypatch.setattr(TreeRegistry, "__init__", forbidden)
    second = ws.run(capsule, "after")
    queued = queue.submit(capsule, "offline")
    assert work_once(accounts) and not work_once(accounts)
    third = stored(ws, capsule, queued["run_id"])
    assert len({first["run_id"], second["run_id"], third["run_id"]}) == 3
    for actual in (first, second, third):
        assert actual["status"] == "succeeded" and "tree_fp" not in actual
        assert actual == {**first, "run_id": actual["run_id"]}
        assert ws.result(capsule, actual["run_id"]) == actual
    assert plan.read_bytes() == frozen and snapshot(root / "versions") == before
    assert not list((ws.base / "cache").iterdir())
