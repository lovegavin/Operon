"""Capsule service end-to-end: build → inspect → export → import → accept → run.

Also covers the frozen-layout and fail-closed rules from the protocol audit.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from operonsi.capsule import service as capsule_service
from operonsi.capsule.errors import (
    CAPSULE_MANIFEST_PATH_TRAVERSAL,
    GRAPH_BINDING_REQUIRED,
    CapsuleError,
)
from operonsi.capsule.service import CapsuleService, legacy_inputs, run_inputs
from legacy_gateway_fixture import stored_history
from operonsi.capsule.build import stage_capsule
from operonsi.capsule.errors import CAPSULE_MANIFEST_INVALID

LIBRARY_CHECK = lambda operators: {"ok": True, "detail": "test library", "missing": []}  # noqa: E731


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def make_source(root: Path, *, binding: bool = False, legacy: bool = False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if legacy:
        graph = {"nodes": [{"id": "start"}, {"id": "end"}]}
        steps = [{"step_id": "load", "operator": "acf.read"}]
        _write(root / "steps.json", json.dumps(steps))
    else:
        node = {"id": "load", "operator": "acf.read"}
        if binding:
            node.update({"library": "acf", "library_version": "1.0.0"})
        graph = {"nodes": [node]}
    _write(root / "graph.json", json.dumps(graph))
    _write(root / "operators" / "acf" / "operator.json", json.dumps({"id": "acf.read"}))
    _write(root / "operators" / "acf" / "main.py", "VALUE = 1\n")
    _write(root / "params" / "load" / "parameters.json", "{}")
    _write(root / "inputs" / "load" / "sample.json", '{"value": 1}\n')
    _write(root / "environment.lock.json", "{}")
    return root


class _FakeBindings:
    # The library-binding layer is optional at runtime; tests that exercise the
    # fail-closed path replace ``_binding_module`` with ``lambda: None``.
    @staticmethod
    def validate_graph_bindings(graph, *, installed=None, **kwargs):
        return []


@pytest.fixture()
def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CapsuleService:
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: _FakeBindings)
    return CapsuleService(tmp_path / "store", created_by="tester", library_check=LIBRARY_CHECK)


def _build(service: CapsuleService, tmp_path: Path, **options) -> dict:
    source = make_source(tmp_path / "source", **options)
    return service.build(source)


def test_build_inspect_export_import_and_accept_never_enable_archive_execution(tmp_path: Path, service: CapsuleService) -> None:
    built = _build(service, tmp_path)
    capsule_id = built["capsule_id"]
    plan_root = service.plan_root(capsule_id)
    assert built["identity"]["plan_sha256"] == built["plan_sha256"]

    report = service.inspect(capsule_id)
    assert report["runnable"] is False and report["refusals"] == ["history_read_only"]
    assert report["plan_sha256"] == built["plan_sha256"]
    manifest = report["manifest"]
    # Frozen layout: inputs keep their names; no sibling inputs.json index.
    assert not (plan_root / "inputs.json").exists()
    assert manifest["steps"][0]["inputs"] == [
        {"path": "inputs/load/sample.json",
         "sha256": __import__("hashlib").sha256(b'{"value": 1}\n').hexdigest(),
         "size": 13}
    ]

    exported = service.export(capsule_id)
    archive = Path(exported["archive"])
    assert archive.is_file()
    with zipfile.ZipFile(archive) as zf:
        assert "plan/manifest.json" in zf.namelist()
        assert "plan/inputs.json" not in zf.namelist()

    imported = service.import_archive(archive)
    copy_id = imported["capsule_id"]
    assert copy_id == capsule_id  # identity is content-addressed
    assert imported["plan_sha256"] == built["plan_sha256"]
    accepted = service.accept(copy_id, note="roundtrip")
    assert accepted["acceptance"]["decision"] == "accepted"

    with pytest.raises(CapsuleError) as caught:
        service.run(copy_id, execute=True, runner=lambda _: pytest.fail("Archive callback reached"))
    assert caught.value.code == "history_read_only"
    assert not service.runs(copy_id)
    from operonsi.capsule.digest import plan_digest

    assert plan_digest(str(service.plan_root(copy_id))) == built["plan_sha256"]


def test_tampered_manifest_is_refused(tmp_path: Path, service: CapsuleService) -> None:
    built = _build(service, tmp_path)
    capsule_id = built["capsule_id"]
    manifest_path = service.plan_root(capsule_id) / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["capsule"]["created_by"] = "intruder"
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")

    report = service.inspect(capsule_id)
    assert report["runnable"] is False
    detail = " ".join(check["detail"] for check in report["checks"] if not check["ok"])
    assert "plan digest" in detail, detail
    with pytest.raises(CapsuleError) as info:
        service.accept(capsule_id)
    assert info.value.code == "capsule_identity_mismatch"
    acceptance = json.loads(service.acceptance_file(capsule_id).read_text(encoding="utf-8"))
    assert acceptance["decision"] == "rejected"
    assert acceptance["verification"]["code"] == "capsule_identity_mismatch"


def test_import_refuses_path_traversal(service: CapsuleService) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("plan/graph.json", "{}")
        archive.writestr("plan/../../evil.txt", "x")
    with pytest.raises(CapsuleError) as info:
        service.import_archive(buffer.getvalue())
    assert info.value.code == CAPSULE_MANIFEST_PATH_TRAVERSAL


def test_binding_validator_missing_fails_closed(
    tmp_path: Path, service: CapsuleService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: None)
    built = _build(service, tmp_path, binding=True)
    capsule_id = built["capsule_id"]

    report = service.inspect(capsule_id)
    check = next(item for item in report["checks"] if item["name"] == "bindings")
    assert check["skipped"] is False
    assert check["code"] == GRAPH_BINDING_REQUIRED
    assert report["runnable"] is False

    with pytest.raises(CapsuleError) as info:
        service.accept(capsule_id)
    assert info.value.code == GRAPH_BINDING_REQUIRED
    acceptance = json.loads(service.acceptance_file(capsule_id).read_text(encoding="utf-8"))
    assert acceptance["decision"] == "rejected"


def test_legacy_graph_without_bindings_may_skip(
    tmp_path: Path, service: CapsuleService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: None)
    built = _build(service, tmp_path, legacy=True)
    report = service.inspect(built["capsule_id"])
    check = next(item for item in report["checks"] if item["name"] == "bindings")
    assert check["ok"] is True
    assert check["skipped"] is True


def test_duplicate_input_names_are_refused_explicitly(tmp_path: Path) -> None:
    destination = tmp_path / "plan-tree"
    with pytest.raises(CapsuleError) as info:
        stage_capsule(
            destination,
            graph={"nodes": []},
            steps=[{"step_id": "load", "operator": "acf.read"}],
            operators={"acf": {"operator.json": b"{}"}},
            params={},
            inputs={"load": {"A.json": b"1", "a.json": b"2"}},
            environment_lock={},
            slots={"abi": 1},
            sdk_sha256="0" * 64,
            created_by="tester",
            tool_version="test",
            capsules_root=tmp_path / "capsules",
        )
    assert info.value.code == CAPSULE_MANIFEST_INVALID
    assert "collide" in info.value.message


def test_legacy_inputs_index_is_converted_for_old_capsules() -> None:
    payload = {
        "load": {
            "sha256": "a" * 64,
            "files": [{"path": "inputs/load/sample.json", "sha256": "b" * 64, "size": 4}],
        },
        "scan": {"other.bin": {"sha256": "c" * 64, "size": 2}},
    }
    converted = legacy_inputs(payload)
    assert converted["load"][0]["path"] == "inputs/load/sample.json"
    assert converted["scan"][0] == {"path": "inputs/scan/other.bin", "sha256": "c" * 64, "size": 2}


def test_run_inputs_prefers_the_manifest(tmp_path: Path) -> None:
    plan = tmp_path / "plan"
    plan.mkdir()
    (plan / "inputs.json").write_text(json.dumps({"load": [{"path": "inputs/load/a.json"}]}),
                                     encoding="utf-8")
    manifest = {"steps": [{"step_id": "load",
                           "inputs": [{"path": "inputs/load/b.json", "sha256": "d" * 64, "size": 1}]}]}
    assert run_inputs(plan, manifest) == {"load": [{"path": "inputs/load/b.json", "sha256": "d" * 64, "size": 1}]}
    (plan / "inputs.json").unlink()
    assert run_inputs(plan, {"steps": []}) == {}


def test_legacy_graph_without_bindings_is_skipped(tmp_path: Path) -> None:
    source = tmp_path / "legacy"
    graph = {
        "nodes": [{"id": "n1", "kind": "operator", "operator": "demo",
                   "position": {"x": 0, "y": 0}}],
        "edges": [],
    }
    (source / "operators" / "demo").mkdir(parents=True)
    (source / "operators" / "demo" / "operator.py").write_text("print('demo')\n", encoding="utf-8")
    (source / "graph.json").write_text(json.dumps(graph), encoding="utf-8")
    (source / "environment.lock.json").write_text(json.dumps({"schema": "environment-lock/1"}), encoding="utf-8")
    service = CapsuleService(tmp_path / "store")
    built = service.build(source)
    bindings = next(item for item in built["checks"] if item["name"] == "bindings")
    assert bindings["skipped"] is True and bindings["ok"] is True, bindings


def test_rejected_run_preserves_a_signed_historical_receipt_and_the_plan_tree(
    tmp_path: Path, service: CapsuleService
) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from operonsi.capsule import receipt as receipt_events

    built = _build(service, tmp_path)
    capsule_id = built["capsule_id"]
    plan = service.plan_root(capsule_id)
    before = sorted(str(item.relative_to(plan)) for item in plan.rglob("*"))

    run_id = stored_history(service, capsule_id, status="prepared")
    with pytest.raises(CapsuleError) as caught:
        service.run(capsule_id, run_id=run_id)
    assert caught.value.code == "history_read_only"
    ledger = service.receipt_dir(capsule_id, run_id) / "events.log"
    assert ledger.is_file()

    public_key = Ed25519PrivateKey.from_private_bytes(service._executor_key()).public_key()
    events = receipt_events.read_executor_receipts(
        service.receipt_dir(capsule_id, run_id), capsule_id, public_key=public_key)
    assert [event["state"] for event in events] == ["run_started"]
    assert events[0]["capsule_id"] == capsule_id

    after = sorted(str(item.relative_to(plan)) for item in plan.rglob("*"))
    assert before == after, "a run must not add files to the plan tree"
    assert not (plan / "inputs.json").exists()
    manifest = json.loads((plan / "manifest.json").read_text(encoding="utf-8"))
    declared = [item["path"] for step in manifest["steps"] for item in step.get("inputs", [])]
    assert declared and all(path.startswith("inputs/") for path in declared)


def test_run_capsule_wrapper_rejects_before_io(tmp_path):
    from operonsi.capsule.service import run_capsule

    with pytest.raises(ValueError, match="remote capsule execution"):
        run_capsule("sbx1_deadbeef", mode="remote")
    with pytest.raises(CapsuleError) as blocked:
        run_capsule("sbx1_deadbeef", store=tmp_path / "unused", execute=True,
                    runner=lambda _: pytest.fail("Reached an archive callback"))
    assert blocked.value.code == "history_read_only" and not list(tmp_path.iterdir())
