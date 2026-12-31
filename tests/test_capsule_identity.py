import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operonsi.capsule.build import stage_capsule
from operonsi.capsule.errors import CapsuleError
from operonsi.capsule.verify import verify_capsule, verify_step


def _stage(tmp_path, **overrides):
    params = {
        "graph": {"nodes": [{"id": "n1"}], "edges": []},
        "steps": [{"step_id": "s1", "operator": "demo", "node": "n1"}],
        "operators": {"demo": {"operator.py": b"CODE = 1"}},
        "params": {"s1": {"params.json": b'{"x": 1}'}},
        "inputs": {"n1": {"in.txt": b"hello"}},
        "environment_lock": {"lock_id": "lock-1", "platforms": ["windows-x86_64"]},
        "slots": [{"slot_abi": 1, "min_slot_version": 1, "platform": "windows-x86_64"}],
        "sdk_sha256": "a" * 64,
        "created_by": "test",
        "tool_version": "6.0.0",
    }
    params.update(overrides)
    return stage_capsule(str(tmp_path / "capsule"), **params)


def _manifest(tmp_path):
    return json.loads((tmp_path / "capsule" / "manifest.json").read_bytes())


def test_identity_record_is_written_and_verified(tmp_path):
    built = _stage(tmp_path, capsules_root=str(tmp_path / "capsules"))
    path = tmp_path / "capsules" / built["capsule_id"] / "identity.json"
    record = json.loads(path.read_bytes())
    assert record["schema"] == "capsule-identity/1"
    assert record["plan_sha256"] == built["plan_sha256"]
    assert record["trust"] == "built-local"
    verified = verify_capsule(
        str(tmp_path / "capsule"),
        expected_plan_sha256=built["plan_sha256"],
        identity_path=str(path),
    )
    assert verified["identity"]["capsule_id"] == built["capsule_id"]


def test_identity_mismatch_is_rejected(tmp_path):
    built = _stage(tmp_path, capsules_root=str(tmp_path / "capsules"))
    path = tmp_path / "capsules" / built["capsule_id"] / "identity.json"
    record = json.loads(path.read_bytes())
    record["plan_sha256"] = "0" * 64
    record["capsule_id"] = "sbx1_" + "0" * 64
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(CapsuleError) as info:
        verify_capsule(str(tmp_path / "capsule"),
                       expected_plan_sha256=built["plan_sha256"],
                       identity_path=str(path))
    assert info.value.code == "capsule_identity_mismatch"


def test_default_build_writes_identity_outside_capsule(tmp_path):
    built = _stage(tmp_path)
    record = tmp_path / ".studio" / "capsules" / built["capsule_id"] / "identity.json"
    assert record.is_file()
    verified = verify_capsule(str(tmp_path / "capsule"),
                              expected_plan_sha256=built["plan_sha256"])
    assert verified["identity"]["capsule_id"] == built["capsule_id"]


def test_missing_step_digest_is_rejected(tmp_path):
    built = _stage(tmp_path)
    manifest = _manifest(tmp_path)
    del manifest["steps"][0]["inputs_sha256"]
    path = tmp_path / "capsule" / "manifest.json"
    path.write_bytes(json.dumps(manifest, sort_keys=True).encode("utf-8"))
    with pytest.raises(CapsuleError) as info:
        verify_step(str(tmp_path / "capsule"), manifest, "s1", node="n1")
    assert info.value.code == "capsule_identity_mismatch"


def test_step_digests_are_never_empty(tmp_path):
    built = _stage(tmp_path, params={})
    manifest = _manifest(tmp_path)
    step = manifest["steps"][0]
    assert len(step["params_sha256"]) == 64
    assert len(step["inputs_sha256"]) == 64


def test_verify_step_recomputes_digests(tmp_path):
    built = _stage(tmp_path)
    manifest = _manifest(tmp_path)
    verify_step(str(tmp_path / "capsule"), manifest, "s1", node="n1")
    params = tmp_path / "capsule" / "params" / "s1" / "params.json"
    params.write_bytes(b'{"x": 2}')
    with pytest.raises(CapsuleError) as info:
        verify_step(str(tmp_path / "capsule"), manifest, "s1", node="n1")
    assert info.value.code == "capsule_identity_mismatch"
