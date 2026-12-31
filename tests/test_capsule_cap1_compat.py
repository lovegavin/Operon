"""Compatibility between current cap1 capsules and legacy sbx1 consumers."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from operonsi import root_modules
from operonsi.capsule import service as capsule_service
from operonsi.capsule.build import stage_capsule
from operonsi.capsule.errors import CapsuleError
from operonsi.capsule.identity import (
    make_identity,
    verify_identity_record_structure,
    write_identity,
)
from operonsi.capsule.service import CapsuleService
from operonsi.capsule.verify import verify_capsule
from operonsi.remote import plan_service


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


@pytest.mark.parametrize("prefix", ["cap1_", "sbx1_"])
@pytest.mark.parametrize("kind", ["run", "resume", "cancel"])
def test_legacy_ids_never_dispatch_to_a_runner(tmp_path, monkeypatch, prefix, kind):
    def unexpected(*args, **kwargs):
        pytest.fail("A history request opened the legacy capsule service")

    monkeypatch.setattr(CapsuleService, "__init__", unexpected)
    for key in ("capsule", "capsule_id"):
        payload = {
            "module": "run", "kind": kind, key: prefix + "a" * 64,
            "run": "run1_" + "b" * 32, "asset_plan": "cap1_" + "d" * 64,
            "target": "local", "compute_node": "node-1",
        }
        result = root_modules.handle(payload, _ctx(tmp_path))
        assert result["status"] == "failed" and result["code"] == "history_read_only"
    assert not (tmp_path / "data").exists()


def test_resume_never_checks_existence_of_a_run(tmp_path):
    result = root_modules.handle(
        {"module": "run", "kind": "resume", "run": "run1_" + "0" * 32},
        _ctx(tmp_path),
    )
    assert result["status"] == "failed" and result["code"] == "history_read_only"
    assert not (tmp_path / "data").exists()
