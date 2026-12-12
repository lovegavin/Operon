"""Result-capsule return leg: the executor archives, the builder pulls and imports.

Every test runs in-process (``LocalGatewayTransport`` stands in for the peer)
and touches no network: the return leg is one pull inside the session that
submitted the capsule, never a callback from the executor.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import zipfile
from pathlib import Path

import pytest

from operon import remote_ops
from operon.capsule import service as capsule_service
from operon.capsule.errors import CAPSULE_RETURN_INVALID, CapsuleError
from operon.capsule.service import CapsuleService
from operon.documents import CommandError
from operon.remote import plan_service
from operon.remote.plan_service import RemotePlans
from operon.remote_ops import LocalGatewayTransport, RemoteOps

LIBRARY_CHECK = lambda operators: {"ok": True, "detail": "test library", "missing": []}  # noqa: E731


class _Bindings:
    @staticmethod
    def validate_graph_bindings(graph, *, installed=None, **kwargs):
        return []


@pytest.fixture(autouse=True)
def _bindings(monkeypatch: pytest.MonkeyPatch) -> None:
    # The capsule builder consults the optional library-binding layer; tests
    # replace it with an accept-all stub (same trick as test_capsule_service).
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: _Bindings)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def make_source(root: Path) -> Path:
    _write(root / "graph.json", json.dumps({"nodes": [{"id": "load", "operator": "acf.read"}]}))
    _write(root / "operators" / "acf" / "operator.json", json.dumps({"id": "acf.read"}))
    _write(root / "operators" / "acf" / "main.py", "VALUE = 1\n")
    _write(root / "params" / "load" / "parameters.json", "{}")
    _write(root / "inputs" / "load" / "sample.json", '{"value": 1}\n')
    _write(root / "environment.lock.json", "{}")
    return root


def runner(context):
    results = Path(str(context["run_dir"])) / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "summary.json").write_text('{"rows": 2}\n', encoding="utf-8")
    return {"status": "completed", "metrics": {"rows": 2}}


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _service(root: Path, name: str) -> CapsuleService:
    return CapsuleService(root / name / "capsules", created_by=name, library_check=LIBRARY_CHECK)


def _executor(tmp_path: Path) -> tuple[CapsuleService, str, str]:
    service = _service(tmp_path, "executor")
    built = service.build(make_source(tmp_path / "source"))
    capsule_id = str(built["capsule_id"])
    record = service.run(capsule_id, execute=True, runner=runner)
    return service, capsule_id, str(record["run_id"])


def _submit(tmp_path: Path) -> tuple[dict, CapsuleService, LocalGatewayTransport]:
    builder = _service(tmp_path, "builder")
    built = builder.build(make_source(tmp_path / "source"))
    exported = Path(builder.export(built["capsule_id"])["archive"])
    archive = tmp_path / "source.capsule"
    archive.write_bytes(exported.read_bytes())
    peer = LocalGatewayTransport(tmp_path / "peer", library_check=LIBRARY_CHECK)
    peer.connect()
    ops = RemoteOps(peer, capsule_service=builder, sleeper=lambda _seconds: None)
    return ops.submit_capsule(archive, download_dir=tmp_path / "returns"), builder, peer


def test_export_import_roundtrip_keeps_identity_and_carries_receipt(tmp_path: Path) -> None:
    service, capsule_id, run_id = _executor(tmp_path)
    plan_before = _tree_digest(service.plan_root(capsule_id))
    plan_sha256 = str(service.inspect(capsule_id)["plan_sha256"])
    receipt = service.runs_dir(capsule_id) / run_id / "receipt.json"
    assert receipt.is_file(), "the executor must leave a per-run receipt in the run tree"

    exported = service.export_result(capsule_id, run_id)
    assert exported["plan_sha256"] == plan_sha256

    builder = _service(tmp_path, "builder")
    imported = builder.import_archive(
        exported["archive"],
        trust="returned",
        source_name=f"peer:{run_id}",
        expected_plan_sha256=plan_sha256,
        expected_run_id=run_id,
        require_runs=True,
        source_meta={"executor": "peer", "job_id": run_id},
    )
    assert imported["capsule_id"] == capsule_id, "a returned capsule keeps its content-addressed id"
    report = builder.inspect(capsule_id)
    assert report["plan_sha256"] == plan_sha256
    assert report["identity"]["trust"] == "returned"

    copy = builder.runs_dir(capsule_id) / run_id / "receipt.json"
    assert copy.is_file(), "the return leg must install runs/<run_id>/receipt.json"
    payload = json.loads(copy.read_text(encoding="utf-8"))
    assert payload["schema"] == "capsule-run-receipt/1"
    assert payload["run_id"] == run_id and payload["status"] == "completed"
    assert payload["outputs"], "the receipt lists the run outputs"
    assert payload["tree_sha256"]
    assert _tree_digest(service.plan_root(capsule_id)) == plan_before


def test_tampered_run_tree_is_refused(tmp_path: Path) -> None:
    service, capsule_id, run_id = _executor(tmp_path)
    exported = service.export_result(capsule_id, run_id)
    tampered = tmp_path / "tampered.capsule"
    with zipfile.ZipFile(exported["archive"]) as source, zipfile.ZipFile(tampered, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == f"runs/{run_id}/results/summary.json":
                data = b'{"rows": 999}\n'
            target.writestr(item, data)

    builder = _service(tmp_path, "builder")
    with pytest.raises(CapsuleError) as caught:
        builder.import_archive(
            tampered,
            trust="returned",
            expected_plan_sha256=service.inspect(capsule_id)["plan_sha256"],
            expected_run_id=run_id,
            require_runs=True,
        )
    assert caught.value.code == CAPSULE_RETURN_INVALID


def test_archive_over_limit_is_refused_not_truncated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service, capsule_id, run_id = _executor(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    remote = RemotePlans(workspace)
    remote._capsule_service = service  # type: ignore[attr-defined]
    monkeypatch.setattr(plan_service, "RESULT_ARCHIVE_LIMIT", 16)

    with pytest.raises(CommandError) as caught:
        remote.handle("capsule_archive", {"connection": "peer", "capsule_id": capsule_id, "run_id": run_id})
    assert caught.value.code == "archive_too_large"
    assert caught.value.details["size"] > 16


def test_submit_fetch_imports_the_returned_capsule(tmp_path: Path) -> None:
    result, _builder, peer = _submit(tmp_path)
    returned = result["returned"]
    assert returned is not None and returned["trust"] == "returned"
    assert result["status"] == "completed"
    steps = [step["step"] for step in result["steps"]]
    assert steps[-2:] == ["capsule_archive", "capsule_return"]

    local = Path(returned["local_path"])
    assert local.is_file() and local.parent == tmp_path / "returns"
    assert result["local_capsule"] == str(local)
    receipt_path = Path(returned["receipt"])
    assert receipt_path.is_file()
    payload = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "capsule-run-receipt/1" and payload["status"] == "completed"
    assert returned["outputs"] >= 1
    assert ("capsule_archive" in [method for method, _params in peer.calls])


def test_return_leg_opens_no_outbound_connection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outbound: list[object] = []
    real_connect = socket.socket.connect

    def connect(sock, address):
        outbound.append(address)
        return real_connect(sock, address)

    def create_connection(*args, **kwargs):
        outbound.append(("create_connection", args))
        raise RuntimeError("outbound connection attempted")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", create_connection)

    result, _builder, peer = _submit(tmp_path)
    assert result["returned"]["trust"] == "returned"
    assert outbound == [], "the executor must never call back; only the builder pulls"
    assert [method for method, _params in peer.calls][-1] == "capsule_archive"


def test_run_and_export_leave_the_plan_tree_untouched(tmp_path: Path) -> None:
    service = _service(tmp_path, "executor")
    capsule_id = str(service.build(make_source(tmp_path / "source"))["capsule_id"])
    before = _tree_digest(service.plan_root(capsule_id))
    record = service.run(capsule_id, execute=True, runner=runner)
    service.export_result(capsule_id, str(record["run_id"]))
    assert _tree_digest(service.plan_root(capsule_id)) == before


def test_cli_capsule_fetch_asks_the_builder_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import operon.client as client_module

    calls: list[tuple[str, dict]] = []

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def request(self, path, payload=None):
            calls.append((path, dict(payload or {})))
            return {"capsule_id": "sbx1_" + "a" * 64, "trust": "returned"}

    monkeypatch.setattr(client_module, "Client", _StubClient)
    monkeypatch.setattr(client_module, "data_directory", lambda *args, **kwargs: str(tmp_path / "data"))
    capsule_id = "sbx1_" + "a" * 64
    args = argparse.Namespace(remote_action="capsule-fetch", capsule_id=capsule_id, run_id="run-1",
                              download_dir=str(tmp_path / "returns"), connection="peer",
                              profile_dir=None, workspace=None, data_dir=None)
    answer = remote_ops.execute_remote(args)
    assert answer["trust"] == "returned"
    path, payload = calls[-1]
    assert path == f"/v1/remote/capsules/{capsule_id}/fetch"
    assert payload["connection"] == "peer" and payload["run_id"] == "run-1"


def test_executor_receipt_falls_back_to_the_capsule_copy(tmp_path: Path) -> None:
    service, capsule_id, run_id = _executor(tmp_path)
    peer = LocalGatewayTransport(tmp_path / "peer", library_check=LIBRARY_CHECK)
    peer.connect()
    ops = RemoteOps(peer, capsule_service=service, sleeper=lambda _seconds: None)
    peer.close()
    receipt = ops.receipt(run_id, kind="capsule")
    assert receipt["source"] == "capsule-return"
    assert receipt["status"] == "completed" and receipt["run_id"] == run_id
