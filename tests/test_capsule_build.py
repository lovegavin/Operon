import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operonsi.capsule.build import stage_capsule
from operonsi.capsule.errors import CapsuleError
from operonsi.capsule.inputs import migrate_inputs
from operonsi.capsule.paths import validate_relative
from operonsi.capsule.verify import verify_capsule
from operonsi.contracts.base import ContractError
from operonsi.environment_store.builders import extract_locked

ROOT = Path(__file__).resolve().parent
PROTOCOLS = ROOT / "fixtures" / "protocols"


def _spec(guard):
    return json.loads((PROTOCOLS / guard / "fixture.json").read_text(encoding="utf-8"))


def _expected_code(fixture):
    expected = fixture["expected"]
    assert isinstance(expected, str) and expected.startswith("protocol:"), expected
    return expected.split(":", 1)[1]


def _stage(tmp_path, **overrides):
    params = {
        "graph": {"nodes": [{"id": "n1"}], "edges": []},
        "steps": [{"step_id": "s1", "operator": "demo", "node": "n1"}],
        "operators": {"demo": {"operator.py": b"CODE = 1", "operator.json": b"{}"}},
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


def _blob(value):
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("utf-8")
    return json.dumps(value, sort_keys=True).encode("utf-8")


def _stage_plan(dest, spec):
    operators = {
        name: {path: _blob(value) for path, value in files.items()}
        for name, files in spec["operators"].items()
    }
    params = {
        step: {path: _blob(value) for path, value in files.items()}
        for step, files in spec["params"].items()
    }
    inputs = {
        node: {path: _blob(value) for path, value in files.items()}
        for node, files in spec["inputs"].items()
    }
    return stage_capsule(
        str(dest),
        graph=spec["graph"],
        steps=spec["steps"],
        operators=operators,
        params=params,
        inputs=inputs,
        environment_lock={"lock_id": "lock-1", "platforms": ["windows-x86_64"]},
        slots=[{"slot_abi": 1, "min_slot_version": 1, "platform": "windows-x86_64"}],
        sdk_sha256="a" * 64,
        created_by="test",
        tool_version="6.0.0",
        created_at="2026-01-01T00:00:00+00:00",
    )


def test_stage_and_verify_roundtrip(tmp_path):
    built = _stage(tmp_path)
    assert built["capsule_id"] == f"sbx1_{built['plan_sha256']}"
    verified = verify_capsule(str(tmp_path / "capsule"), expected_plan_sha256=built["plan_sha256"])
    assert verified["capsule_id"] == built["capsule_id"]


def test_tampered_operator_breaks_identity(tmp_path):
    built = _stage(tmp_path)
    target = tmp_path / "capsule" / "operators" / "demo" / "operator.py"
    target.write_bytes(b"CODE = 666")
    with pytest.raises(CapsuleError) as info:
        verify_capsule(str(tmp_path / "capsule"), expected_plan_sha256=built["plan_sha256"])
    assert info.value.code == "capsule_identity_mismatch"


def test_sdk_mismatch_needs_slot(tmp_path):
    built = _stage(tmp_path)
    with pytest.raises(CapsuleError) as info:
        verify_capsule(str(tmp_path / "capsule"), expected_plan_sha256=built["plan_sha256"],
                       sdk_sha256="b" * 64)
    assert info.value.code == "needs_slot"


def test_manifest_never_carries_identity_digests(tmp_path):
    _stage(tmp_path)
    manifest = json.loads((tmp_path / "capsule" / "manifest.json").read_bytes())
    for key in ("capsule_id", "plan_sha256", "content_sha256", "archive_sha256", "tree_sha256"):
        assert key not in manifest


@pytest.mark.parametrize("guard", ["CF-1"])
def test_cf1_modified_plan_tree_breaks_identity(guard, tmp_path):
    fixture = _spec(guard)
    built = _stage(tmp_path, capsules_root=str(tmp_path / "capsules"))
    identity = tmp_path / "capsules" / built["capsule_id"] / "identity.json"
    (tmp_path / "capsule" / "params" / "s1" / "params.json").write_bytes(b'{"x": 2}')
    with pytest.raises(CapsuleError) as info:
        verify_capsule(str(tmp_path / "capsule"), identity_path=str(identity))
    assert info.value.code == _expected_code(fixture)


@pytest.mark.parametrize("guard", ["CF-13"])
def test_cf13_forged_identity_is_rejected(guard, tmp_path):
    fixture = _spec(guard)
    built = _stage(tmp_path)
    forged = PROTOCOLS / "CF-13" / "identity.json"
    record = json.loads(forged.read_text(encoding="utf-8"))
    assert record["plan_sha256"] == "0" * 64
    with pytest.raises(CapsuleError) as info:
        verify_capsule(
            str(tmp_path / "capsule"),
            expected_plan_sha256=built["plan_sha256"],
            identity_path=str(forged),
        )
    assert info.value.code == _expected_code(fixture)


@pytest.mark.parametrize("guard", ["CF-4"])
def test_cf4_archive_traversal_and_symlink_are_rejected(guard, tmp_path):
    """Archive extraction rejects traversal and links.

    ``extract_locked`` is the implemented archive extractor; it raises a plain
    ``ValueError`` for ``..`` members and the protocol error
    ``capsule_path_rejected`` for symlinks.  The capsule path and input helpers
    below use the same protocol code.  There is no separate capsule tar reader.
    """
    fixture = _spec(guard)
    archives = PROTOCOLS / "CF-4" / "archives"
    extracted = tmp_path / "extracted"

    with pytest.raises(ValueError):
        extract_locked(archives / "escape.tar", extracted, format="tar", maximum=1024)
    assert not (extracted / "escape.txt").exists()
    assert not (tmp_path / "escape.txt").exists()

    with pytest.raises(ContractError) as info:
        extract_locked(archives / "symlink.tar", extracted, format="tar", maximum=1024)
    assert info.value.code == _expected_code(fixture)

    with pytest.raises(CapsuleError) as info:
        validate_relative("../escape")
    assert info.value.code == _expected_code(fixture)

    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")
    with pytest.raises(CapsuleError) as info:
        migrate_inputs({"n1": {"../escape": str(source)}}, dest=str(tmp_path / "inputs"))
    assert info.value.code == _expected_code(fixture)


def test_t118_h72_six_operator_plan_fixture(tmp_path):
    spec = json.loads((ROOT / "fixtures" / "t118" / "h7.2-six-op.json").read_text(encoding="utf-8"))
    assert spec["label"] == "T118 H7.2"

    first = _stage_plan(tmp_path / "capsule", spec)
    manifest = json.loads((tmp_path / "capsule" / "manifest.json").read_bytes())
    assert len(manifest["steps"]) == 6
    assert [step["step_id"] for step in manifest["steps"]] == spec["expected_step_ids"]
    assert {step["operator"] for step in manifest["steps"]} == {
        "antibody_cdr_physchem",
        "antibody_cdr_motifs",
        "antibody_cdr_graft",
        "vhh_humanization_score",
        "interface_bsa",
        "antibody_cdr_redesign",
    }

    second = _stage_plan(tmp_path / "capsule-again", spec)
    assert first["plan_sha256"] == second["plan_sha256"]


def test_build_manifest_declares_required_requirements(tmp_path):
    from operonsi.capsule.build import build_manifest

    manifest = build_manifest(
        graph_sha256="a" * 64,
        steps=[{"step_id": "s1", "operator": "pkg", "operator_sha256": "b" * 64,
                "params_sha256": "c" * 64, "inputs_sha256": "d" * 64,
                "effects": "pure"}],
        slots=[{"slot_abi": 1, "min_slot_version": 1, "platform": "linux-x86_64"}],
        sdk_sha256="e" * 64,
        environment_lock_sha256="f" * 64,
        created_by="test",
        tool_version="6.0.0",
        created_at="2026-01-01T00:00:00+00:00",
        required_dependencies=["dep-a"],
        required_resources=["res-a"],
    )
    assert manifest["required_slots"] == [
        {"slot_abi": 1, "min_slot_version": 1, "platform": "linux-x86_64"}
    ]
    assert manifest["required_dependencies"] == ["dep-a"]
    assert manifest["required_resources"] == ["res-a"]
