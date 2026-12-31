"""Capability registry entries must point at executable commands and tests."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_capability_has_a_test_and_command():
    data = json.loads((ROOT / "operonsi" / "capabilities" / "index.json").read_text(encoding="utf-8"))
    assert data["schema"] == "operonsi-capabilities/1"
    seen = set()
    for item in data["items"]:
        assert item["id"] not in seen
        seen.add(item["id"])
        assert item["command"].strip()
        assert (ROOT / item["test"]).is_file(), item["test"]


def test_required_m2_5_capabilities_are_present():
    data = json.loads((ROOT / "operonsi" / "capabilities" / "index.json").read_text(encoding="utf-8"))
    ids = {item["id"] for item in data["items"]}
    assert {"assets.materialize", "assets.restore", "trees.list", "trees.forget", "trees.state"} <= ids
