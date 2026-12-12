"""Capsule HTTP routes go through InstructionService: plan pinning, auto-publish.

The capsule API never picks a tree and never calls the dispatcher directly; it
publishes a short-lived plan owned by the selected tree and issues one
instruction, so the peer/remote path is the same as any other instruction.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from operon.capsule.service import CapsuleService
from operon.instruction import InstructionService
from operon.plan_store import PlanStore
from operon.tree_registry import TreeRegistry, compute_tree_fp, machine_id, tree_name

LIBRARY_CHECK = lambda operators: {"ok": True, "detail": "test library", "missing": []}  # noqa: E731
ACTOR = {"X-Studio-Token": "studio-token"}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def make_source(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _write(root / "graph.json", json.dumps({"nodes": [{"id": "load", "operator": "acf.read"}]}))
    _write(root / "operators" / "acf" / "operator.json", json.dumps({"id": "acf.read"}))
    _write(root / "operators" / "acf" / "main.py", "VALUE = 1\n")
    _write(root / "params" / "load" / "parameters.json", "{}")
    _write(root / "inputs" / "load" / "sample.json", '{"value": 1}\n')
    _write(root / "environment.lock.json", "{}")
    _write(root / "slots.json", json.dumps([{"slot_abi": "cpu", "slot_version": "1.0.0"}]))
    return root


def install_tree(root: Path, version: str = "7.0.0", uuid_value: str = "capsule-api",
                 slots=(("cpu", "1.0.0"),)) -> str:
    tree_fp = compute_tree_fp(machine_id(root), uuid_value)
    path = root / "versions" / tree_name(version, tree_fp)
    path.mkdir(parents=True, exist_ok=True)
    declared = []
    for abi, slot_version in slots:
        (path / "slots" / str(abi) / slot_version).mkdir(parents=True, exist_ok=True)
        declared.append({"slot_abi": abi, "slot_version": slot_version})
    (path / "ecosystem.json").write_text(json.dumps({"slots": declared}), encoding="utf-8")
    TreeRegistry(root).add(version, "a" * 64, uuid_value, tree_fp=tree_fp)
    return tree_fp


class Recorder:
    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer if answer is not None else {"run_id": "run-1", "status": "finished",
                                                         "tree_fp": "", "result_ref": "runs/run-1"}

    def __call__(self, tree, request):
        self.calls.append((tree, request))
        return dict(self.answer)


@pytest.fixture()
def store(tmp_path):
    return CapsuleService(tmp_path / "capsules", created_by="tester", library_check=LIBRARY_CHECK)


def build_capsule(store, tmp_path):
    return store.build(make_source(tmp_path / "source"))["capsule_id"]


def make_app(tmp_path, capsules, instructions):
    from src.web.capsule_api import mount_capsules

    app = FastAPI()
    application = SimpleNamespace(
        service=SimpleNamespace(root=tmp_path, directory=tmp_path,
                                plugins=SimpleNamespace(state=lambda: {
                                    "descriptors": [{"id": "acf.read", "kind": "operator"}],
                                    "packages": []})),
        capsules=capsules,
        instructions=instructions,
    )
    bridge = SimpleNamespace(actor=lambda request, scope: "tester")
    mount_capsules(app, application, bridge)
    return app


def client(tmp_path, store, instructions):
    return TestClient(make_app(tmp_path, store, instructions))


def run_body(**extra):
    return {"execute": False, **extra}


def run_plan_body(store, capsule_id):
    """The body the gateway publishes: the capsule's own slot requirements."""
    manifest = store.inspect(capsule_id)["manifest"]
    return {"capsule_id": capsule_id, "slots": list(manifest.get("slots") or [])}


# -- run --------------------------------------------------------------------

def test_run_without_plan_publishes_one_and_issues(tmp_path, store):
    tree_fp = install_tree(tmp_path)
    capsule_id = build_capsule(store, tmp_path)
    recorder = Recorder(answer={"run_id": "run-1", "status": "finished",
                                "tree_fp": tree_fp, "result_ref": "runs/run-1"})
    instructions = InstructionService(tmp_path, dispatch_fn=recorder)
    response = client(tmp_path, store, instructions).post(
        f"/api/v1/capsules/{capsule_id}/run", json=run_body())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["run_id"] == "run-1"
    assert body["instruction_id"].startswith("ins-")
    assert body["result_ref"] == "runs/run-1"
    plans = PlanStore(tmp_path).list(scope="capsule-run")
    assert len(plans) == 1
    assert plans[0]["payload"]["capsule_id"] == capsule_id
    tree, request = recorder.calls[0]
    assert request["op"] == "capsule.run"
    assert request["payload"]["capsule_id"] == capsule_id
    assert request["plan"]["plan_id"] == plans[0]["plan_id"]


def test_run_with_plan_pins_the_published_sha(tmp_path, store):
    tree_fp = install_tree(tmp_path)
    capsule_id = build_capsule(store, tmp_path)
    record = PlanStore(tmp_path).publish(
        tree_fp, "capsule-run", run_plan_body(store, capsule_id),
        created_by=tree_fp)
    recorder = Recorder(answer={"run_id": "run-pinned", "status": "finished",
                                "tree_fp": tree_fp, "result_ref": "runs/run-pinned"})
    response = client(tmp_path, store, InstructionService(tmp_path, dispatch_fn=recorder)).post(
        f"/api/v1/capsules/{capsule_id}/run",
        json=run_body(plan_id=record["plan_id"], plan_sha256=record["plan_sha256"]))
    assert response.status_code == 200, response.text
    assert response.json()["run_id"] == "run-pinned"
    assert recorder.calls[0][1]["plan"]["plan_id"] == record["plan_id"]
    assert len(PlanStore(tmp_path).list(scope="capsule-run")) == 1


def test_run_with_a_wrong_sha_is_refused(tmp_path, store):
    tree_fp = install_tree(tmp_path)
    capsule_id = build_capsule(store, tmp_path)
    record = PlanStore(tmp_path).publish(
        tree_fp, "capsule-run", run_plan_body(store, capsule_id), created_by=tree_fp)
    response = client(tmp_path, store, InstructionService(tmp_path, dispatch_fn=Recorder())).post(
        f"/api/v1/capsules/{capsule_id}/run",
        json=run_body(plan_id=record["plan_id"], plan_sha256="0" * 64))
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "plan_sha_mismatch"


def test_run_never_calls_the_dispatcher_directly(tmp_path, store, monkeypatch):
    install_tree(tmp_path)
    capsule_id = build_capsule(store, tmp_path)
    rec = Recorder()

    def refuse(*args, **kwargs):
        raise AssertionError("the capsule API must not call dispatch_capsule directly")

    monkeypatch.setattr("operon.dispatch.dispatch_capsule", refuse)
    response = client(tmp_path, store, InstructionService(tmp_path, dispatch_fn=rec)).post(
        f"/api/v1/capsules/{capsule_id}/run", json=run_body())
    assert response.status_code == 200, response.text


# -- pack -------------------------------------------------------------------

def test_pack_pins_the_slot_version(tmp_path, store):
    tree_fp = install_tree(tmp_path, slots=[("cpu", "1.0.0")])
    recorder = Recorder(answer={"capsule_id": "cap-packed", "tree_fp": tree_fp,
                                "slot_abi": "cpu", "slot_version": "1.0.0"})
    response = client(tmp_path, store, InstructionService(tmp_path, pack_fn=recorder)).post(
        "/api/v1/capsules", json={"source": str(make_source(tmp_path / "source2")),
                                  "slot_version": "1.0.0"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["built"] is True
    assert body["instruction_id"].startswith("ins-")
    assert recorder.calls[0][1]["payload"]["source"] == str(tmp_path / "source2")
    plans = PlanStore(tmp_path).list(scope="capsule-init")
    assert plans and plans[0]["payload"]["slot_version"] == "1.0.0"


def test_pack_refuses_a_tree(tmp_path, store):
    install_tree(tmp_path)
    response = client(tmp_path, store, InstructionService(tmp_path, pack_fn=Recorder())).post(
        "/api/v1/capsules", json={"source": str(make_source(tmp_path / "source3")),
                                  "tree": "whatever"})
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "instruction_invalid"
    assert body["field"] == "tree"
