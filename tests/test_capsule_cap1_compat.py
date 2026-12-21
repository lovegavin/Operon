"""Compatibility between current cap1 capsules and legacy sbx1 consumers."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from operon import root_modules, run_service
from operon.capsule import service as capsule_service
from operon.capsule.build import stage_capsule
from operon.capsule.errors import CapsuleError
from operon.capsule.identity import (
    make_identity,
    verify_identity_record_structure,
    write_identity,
)
from operon.capsule.service import CapsuleService
from operon.capsule.verify import verify_capsule
from operon.remote import plan_service


def _stage(tmp_path: Path, **overrides) -> dict:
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


@pytest.mark.parametrize("prefix", ["cap1_", "sbx1_"])
def test_identity_accepts_current_and_legacy_ids(prefix: str) -> None:
    digest = "b" * 64
    capsule_id = prefix + digest
    record = make_identity(
        capsule_id, digest, created_at="2026-12-16T00:00:00Z", created_by="tester",
    )
    verify_identity_record_structure(record)
    assert record["capsule_id"] == capsule_id


def test_identity_rejects_unknown_prefix() -> None:
    with pytest.raises(CapsuleError) as info:
        make_identity(
            "other1_" + "b" * 64, "b" * 64,
            created_at="2026-12-16T00:00:00Z", created_by="tester",
        )
    assert info.value.code == "capsule_manifest_invalid"


def test_verify_prefers_canonical_identity_but_keeps_legacy_explicit_id(tmp_path: Path) -> None:
    built = _stage(tmp_path)
    digest = built["plan_sha256"]
    legacy_id = built["capsule_id"]
    canonical_id = "cap1_" + digest
    capsules_root = tmp_path / ".studio" / "capsules"
    record = json.loads((capsules_root / legacy_id / "identity.json").read_text(encoding="utf-8"))
    record["capsule_id"] = canonical_id
    write_identity(capsules_root, record)

    current = verify_capsule(
        str(tmp_path / "capsule"), expected_plan_sha256=digest,
    )
    assert current["capsule_id"] == canonical_id
    assert current["identity"]["capsule_id"] == canonical_id

    legacy = verify_capsule(
        str(tmp_path / "capsule"), expected_plan_sha256=digest,
        identity_path=str(capsules_root / legacy_id / "identity.json"),
    )
    assert legacy["capsule_id"] == legacy_id


def test_verify_without_identity_keeps_legacy_fallback_id(tmp_path: Path) -> None:
    built = _stage(tmp_path)
    shutil.rmtree(tmp_path / ".studio")
    verified = verify_capsule(
        str(tmp_path / "capsule"), expected_plan_sha256=built["plan_sha256"],
    )
    assert verified["identity"] is None
    assert verified["capsule_id"] == built["capsule_id"]
    assert verified["capsule_id"].startswith("sbx1_")


@pytest.mark.parametrize("prefix", ["cap1_", "sbx1_"])
def test_service_and_remote_patterns_accept_both_ids(prefix: str) -> None:
    capsule_id = prefix + "c" * 64
    assert capsule_service.CAPSULE_ID_PATTERN.match(capsule_id)
    assert CapsuleService._require_id(capsule_id) == capsule_id
    assert plan_service.CAPSULE_ID_PATTERN.match(capsule_id)


def test_invalid_capsule_id_is_still_rejected() -> None:
    with pytest.raises(CapsuleError) as info:
        CapsuleService._require_id("other1_" + "c" * 64)
    assert info.value.code == "capsule_id_invalid"
    assert not plan_service.CAPSULE_ID_PATTERN.match("cap1_not-a-digest")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def _make_source(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    graph = {"nodes": [{"id": "load", "operator": "acf.read"}]}
    _write(root / "graph.json", json.dumps(graph))
    _write(root / "operators" / "acf" / "operator.json", json.dumps({"id": "acf.read"}))
    _write(root / "operators" / "acf" / "main.py", "VALUE = 1\n")
    _write(root / "params" / "load" / "parameters.json", "{}")
    _write(root / "inputs" / "load" / "sample.json", '{"value": 1}\n')
    _write(root / "environment.lock.json", "{}")
    return root


class _FakeBindings:
    @staticmethod
    def validate_graph_bindings(graph, *, installed=None, **kwargs):
        return []


def test_legacy_service_accepts_a_canonical_identity_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: _FakeBindings)
    service = CapsuleService(
        tmp_path / "store", created_by="tester",
        library_check=lambda operators: {"ok": True, "detail": "test", "missing": []},
    )
    built = service.build(_make_source(tmp_path / "source"))
    legacy_id = built["capsule_id"]
    canonical_id = "cap1_" + built["plan_sha256"]
    shutil.copytree(service.capsule_dir(legacy_id), service.capsule_dir(canonical_id))
    identity_path = service.identity_file(canonical_id)
    record = json.loads(identity_path.read_text(encoding="utf-8"))
    record["capsule_id"] = canonical_id
    identity_path.write_text(json.dumps(record), encoding="utf-8")

    report = service.inspect(canonical_id)
    assert report["capsule_id"] == canonical_id
    assert report["verified"] is True
    assert report["identity"]["capsule_id"] == canonical_id
    listed = {row["capsule_id"] for row in service.list()}
    assert {legacy_id, canonical_id} <= listed


def _ctx(tmp_path: Path, account: str = "alice") -> dict:
    return {
        "root": str(tmp_path), "data": str(tmp_path / "data"),
        "account": account, "role": "agent",
    }


def test_run_forwards_canonical_capsule_arguments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    called: dict = {}

    def fake_start(data, capsule_id, **kwargs):
        called.update(data=data, capsule_id=capsule_id, **kwargs)
        return {"run_id": "run1_" + "a" * 32, "status": "running"}

    monkeypatch.setattr(run_service, "start", fake_start)
    capsule_id = "cap1_" + "a" * 64
    asset_plan = "cap1_" + "b" * 64
    result = root_modules.handle({
        "module": "run", "kind": "run", "capsule": capsule_id,
        "asset_plan": asset_plan, "target": "local", "compute_node": "node-1",
    }, _ctx(tmp_path))
    assert result["status"] == "succeeded", result
    assert called["capsule_id"] == capsule_id
    assert called["asset_plan"] == asset_plan
    assert called["target"] == "local"
    assert called["compute_node"] == "node-1"
    assert called["actor"] == "alice"
    assert result["executed"] is True
    assert result["run_status"] == "running"


def test_resume_without_capsule_dispatches_to_canonical_run_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = "run1_" + "d" * 32
    capsule_id = "cap1_" + "a" * 64
    called: dict = {}

    monkeypatch.setattr(run_service, "status", lambda data, value: {
        "run_id": value, "capsule_id": capsule_id,
    })

    def fake_resume(data, value):
        called["run_id"] = value
        return {"run_id": value, "status": "paused"}

    monkeypatch.setattr(run_service, "resume", fake_resume)
    result = root_modules.handle(
        {"module": "run", "kind": "resume", "run": run_id}, _ctx(tmp_path),
    )
    assert result["status"] == "succeeded", result
    assert called == {"run_id": run_id}
    assert result["capsule_id"] == capsule_id
    assert result["resumed"] is True
    assert result["executed"] is True


def test_resume_missing_canonical_run_reports_run_not_found(tmp_path: Path) -> None:
    result = root_modules.handle(
        {"module": "run", "kind": "resume", "run": "run1_" + "0" * 32},
        _ctx(tmp_path),
    )
    assert result["status"] == "failed"
    assert result["code"] == "run_not_found"


def test_legacy_sbx1_run_path_is_preserved(tmp_path: Path) -> None:
    result = root_modules.handle(
        {"module": "run", "kind": "run", "capsule_id": "sbx1_" + "e" * 64},
        _ctx(tmp_path),
    )
    assert result["status"] == "failed"
    assert result["code"] == "capsule_not_found"
