from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "docs" / "design" / "protocols" / "registry.json"


def test_registry_check_passes() -> None:
    proc = subprocess.run(
        [sys.executable, "scripts/protocol_registry.py", "check"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_registry_lists_seven_families_once() -> None:
    data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    ids = [f["id"] for f in data["families"]]
    assert len(ids) == 7 == len(set(ids))
    assert {"operon.graph", "operon.capsule", "operon.remote-root", "operon.operator-sdk"} <= set(ids)
    sdk = next(f for f in data["families"] if f["id"] == "operon.operator-sdk")
    assert sdk["version"] == "1.0"


def test_registry_retires_with_replacement() -> None:
    data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    retired = {r["id"]: r for r in data["retired"]}
    assert {"operon.instruction", "operon.plan-publish", "operon.provision"} <= set(retired)
    for item in retired.values():
        assert item["replaced_by"]
        assert item["documents"]
