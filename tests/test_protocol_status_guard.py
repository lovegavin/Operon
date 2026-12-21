"""The active protocol gate pins the frozen 18-family registry, read-only."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _guard():
    spec = importlib.util.spec_from_file_location(
        "check_protocol_status_under_test", ROOT / "scripts" / "check_protocol_status.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_active_registry_passes_the_gate_and_matches_the_model_table():
    guard = _guard()
    assert guard.check() == []
    from operon import protocols
    assert guard.EXPECTED_PROTOCOLS == protocols.PROTOCOLS
    assert len(guard.EXPECTED_PROTOCOLS) == 18
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_protocol_status.py")],
                            cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS protocol status 1.0.0: 18 namespaced protocols at major 1" in result.stdout


def test_missing_family_and_extra_family_are_reported():
    guard = _guard()
    incomplete = dict(guard.EXPECTED_PROTOCOLS)
    incomplete.pop("capsule")
    assert "required protocol family missing: capsule" in guard.check(incomplete)
    extra = dict(guard.EXPECTED_PROTOCOLS, legacy_global=1)
    assert "unexpected protocol family: legacy_global" in guard.check(extra)


def test_bad_or_missing_major_is_reported():
    guard = _guard()
    bad = dict(guard.EXPECTED_PROTOCOLS)
    bad["capsule"] = "1"
    problems = guard.check(bad)
    assert any("capsule" in p and "invalid protocol major" in p for p in problems)
    zero = dict(guard.EXPECTED_PROTOCOLS)
    zero["capsule"] = 0
    assert any("capsule" in p and "invalid protocol major" in p for p in guard.check(zero))
    boolean = dict(guard.EXPECTED_PROTOCOLS)
    boolean["capsule"] = True
    assert any("capsule" in p and "invalid protocol major" in p for p in guard.check(boolean))


def test_premature_major_two_is_reported():
    guard = _guard()
    future = dict(guard.EXPECTED_PROTOCOLS)
    future["capsule"] = 2
    problems = guard.check(future)
    assert any("capsule: expected major 1, found 2" in p for p in problems)


def test_duplicate_protocol_ids_are_reported():
    guard = _guard()
    table = dict(guard.EXPECTED_PROTOCOLS)
    problems = guard.check(table, protocol_id=lambda name: "same/1")
    assert "duplicate protocol identifiers" in problems
    assert any("protocol_id returned" in p for p in problems)


def test_empty_registry_fails():
    guard = _guard()
    assert guard.check({}) == ["operon.protocols.PROTOCOLS is empty or not a mapping"]
