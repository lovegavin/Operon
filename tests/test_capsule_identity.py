import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operon.capsule import CapsuleError, plan_digest, stage_capsule, verify_capsule


def _step(step_id="stage-1", node="node-1"):
    return {"step_id": step_id, "operator": "demo", "node": node, "effects": "pure"}


def _build(dest, created_at="2026-01-01T00:00:00+00:00"):
    return stage_capsule(
        str(dest),
        graph={"nodes": [{"id": "node-1"}], "edges": []},
        steps=[_step()],
        operators={"demo": {"operator.py": b"def run():\n    return 1\n"}},
        params={"stage-1": {"params.json": b'{"value": 1}'}},
        inputs={"node-1": {"input.bin": b"\x00\x01"}},
        environment_lock={
            "schema": "environment-lock/1",
            "interpreter": {"id": "win-x64-311", "python": "3.11"},
            "dependencies": [],
            "resources": [],
            "platforms": ["win32-x86_64", "linux-x86_64"],
        },
        slots=[{"slot_abi": "3.11", "min_slot_version": "1.0.0",
                "platform": "win32-x86_64"}],
        sdk_sha256="a" * 64,
        created_by="test",
        tool_version="6.0.0",
        created_at=created_at,
    )


def test_identity_is_derived_and_stable(tmp_path):
    first = _build(tmp_path / "a")
    second = _build(tmp_path / "b")
    assert first["plan_sha256"] == second["plan_sha256"]
    assert first["capsule_id"] == "sbx1_" + first["plan_sha256"]
    manifest = json.loads((tmp_path / "a" / "manifest.json").read_text(encoding="utf-8"))
    for forbidden in ("capsule_id", "plan_sha256", "content_sha256", "archive_sha256"):
        assert forbidden not in manifest
    assert manifest["schema"] == "capsule-manifest/1"
    assert manifest["sdk"]["required_sdk_sha256"] == "a" * 64


def test_tamper_raises_identity_mismatch(tmp_path):
    built = _build(tmp_path / "c")
    target = tmp_path / "c" / "params" / "stage-1" / "params.json"
    target.write_text('{"value": 2}', encoding="utf-8")
    with pytest.raises(CapsuleError) as info:
        verify_capsule(str(tmp_path / "c"), expected_plan_sha256=built["plan_sha256"])
    assert info.value.code == "capsule_identity_mismatch"


def test_returned_capsule_is_a_content_violation(tmp_path):
    built = _build(tmp_path / "d")
    (tmp_path / "d" / "graph.json").write_text('{"nodes":[{"id":"node-9"}]}',
                                                encoding="utf-8")
    with pytest.raises(CapsuleError) as info:
        verify_capsule(str(tmp_path / "d"), expected_plan_sha256=built["plan_sha256"],
                       trust="returned")
    assert info.value.code == "capsule_content_violation"


def test_missing_sdk_build_is_needs_slot(tmp_path):
    built = _build(tmp_path / "e")
    with pytest.raises(CapsuleError) as info:
        verify_capsule(str(tmp_path / "e"), expected_plan_sha256=built["plan_sha256"],
                       sdk_sha256="b" * 64)
    assert info.value.code == "needs_slot"


def test_manifest_digest_of_itself_is_rejected(tmp_path):
    _build(tmp_path / "f")
    manifest_path = tmp_path / "f" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["plan_sha256"] = "f" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(CapsuleError) as info:
        verify_capsule(str(tmp_path / "f"))
    assert info.value.code in ("capsule_manifest_invalid", "capsule_identity_mismatch")
