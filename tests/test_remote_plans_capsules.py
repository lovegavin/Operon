"""Remote plan and capsule RPCs, exercised through the daemon dispatch.

These tests use the same in-process fixture as ``tests/test_remote.py``: a real
``RemoteService`` bound to a temporary workspace, without SSH.  No network
transfer is attempted; local sources and transport failures are the fixtures.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from operonsi.assets.plan import finalize_plan
from operonsi.capsule import service as capsule_service
from operonsi.capsule.service import CapsuleService
from operonsi.documents import CommandError
from operonsi.remote import plan_service
from operonsi.remote.server import RemoteService

DIGEST = "a" * 64


def _library_check(operators):
    return {"ok": True, "detail": "test library", "missing": []}


class _FakeBindings:
    @staticmethod
    def validate_graph_bindings(graph, *, installed=None, **kwargs):
        return []


@pytest.fixture()
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[RemoteService]:
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: _FakeBindings)
    monkeypatch.setattr(plan_service, "library_check_for", lambda application: _library_check)
    service = RemoteService(tmp_path / "server", input_roots=[tmp_path])
    try:
        yield service
    finally:
        service.close()


def _digest(plan) -> str:
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def _plan(*, sha256, size=0, sources=None, entry_id="payload", requires=None):
    entry = {
        "id": entry_id, "version": "1.0.0", "kind": "resource",
        "platform": "any", "unpack": "none", "sha256": sha256, "size": size,
    }
    if sources is not None:
        entry["sources"] = sources
    document = {
        "schema": "asset-plan",
        "source": {"type": "capsule", "capsule_sha256": DIGEST},
        "platform": "linux-x64",
        "manifest": {"key_id": "test-key", "seq": 1},
        "entries": [entry],
        "bytes_total": size,
    }
    if requires is not None:
        document["requires"] = requires
    return finalize_plan(document)


def _call(remote: RemoteService, method: str, **params):
    params.setdefault("connection", "test")
    return remote.dispatch(method, params)


def _error(call) -> CommandError:
    with pytest.raises(CommandError) as caught:
        call()
    return caught.value


def _build_capsule(tmp_path: Path):
    source = tmp_path / "capsule-source"
    (source / "operators" / "acf").mkdir(parents=True)
    (source / "params" / "load").mkdir(parents=True)
    (source / "inputs" / "load").mkdir(parents=True)
    (source / "graph.json").write_text(
        json.dumps({"nodes": [{"id": "load", "operator": "acf.read"}]}), encoding="utf-8")
    (source / "operators" / "acf" / "operator.json").write_text(
        json.dumps({"id": "acf.read"}), encoding="utf-8")
    (source / "operators" / "acf" / "main.py").write_bytes(b"VALUE = 1\n")
    (source / "params" / "load" / "parameters.json").write_text("{}", encoding="utf-8")
    (source / "inputs" / "load" / "sample.json").write_text('{"value": 1}\n', encoding="utf-8")
    (source / "environment.lock.json").write_text("{}", encoding="utf-8")
    service = CapsuleService(tmp_path / "capsule-store", created_by="tester",
                             library_check=_library_check)
    built = service.build(source)
    exported = service.export(built["capsule_id"])
    return Path(exported["archive"]).read_bytes(), built["capsule_id"], exported["plan_sha256"]


def test_upload_plan_rejects_invalid_plan(remote: RemoteService) -> None:
    error = _error(lambda: _call(remote, "upload_plan", plan={"schema": "asset-plan"}))
    assert error.code == "plan_invalid"
    assert error.status == 400

    for extra in ({"source": {"type": "lock"}}, {"interpreter": "3.11"}, {"slot": "py"},
                  {"environments": {}}, {"environment": {"requirements": []}}):
        plan = {**_plan(sha256=DIGEST), **extra}
        error = _error(lambda: _call(remote, "upload_plan", plan=plan))
        assert error.code == "plan_invalid"
        assert not (remote.plans.plans_root / (plan["plan_id"] + ".json")).exists()

    error = _error(lambda: _call(remote, "upload_plan", plan="not-a-plan"))
    assert error.code == "plan_invalid"


def test_upload_check_fetch_check_roundtrip(remote: RemoteService, tmp_path: Path) -> None:
    workspace = remote.workspace
    payload = workspace / "payload.bin"
    payload.write_bytes(b"operonsi remote asset payload\n")
    digest = hashlib.sha256(payload.read_bytes()).hexdigest()
    plan = _plan(sha256=digest, size=payload.stat().st_size,
                 sources=[{"kind": "local", "path": "payload.bin"}])

    uploaded = _call(remote, "upload_plan", plan=plan, sha256=_digest(plan))
    assert uploaded["accepted"] is True
    assert uploaded["sha256"] == _digest(plan)
    assert uploaded["plan_id"] == plan["plan_id"]
    stored = Path(uploaded["path"])
    assert stored == workspace / ".operonsi" / "remote-plans" / f"{plan['plan_id']}.json"
    if os.name == "posix":
        assert (stored.stat().st_mode & 0o777) == 0o600

    first = _call(remote, "check_assets", plan_id=uploaded["plan_id"])
    assert first["verified"] is False
    assert [item["reason"] for item in first["missing"]] == ["missing"]

    fetched = _call(remote, "fetch_assets", plan_id=uploaded["plan_id"])
    assert fetched["status"] == "completed"
    assert [item["id"] for item in fetched["downloaded"]] == ["payload"]
    assert fetched["failed"] == []

    second = _call(remote, "check_assets", plan_id=uploaded["plan_id"])
    assert second["verified"] is True
    assert [item["id"] for item in second["present"]] == ["payload"]

    receipt = _call(remote, "receipt", job_id=fetched["job_id"], kind="assets")
    assert receipt["receipt"]["status"] == "completed"
    assert receipt["kind"] == "assets"

    # Identical bytes under a different selector do not satisfy this request.
    other = _plan(sha256=digest, size=payload.stat().st_size, entry_id="second")
    _call(remote, "upload_plan", plan=other)
    check = _call(remote, "check_assets", plan_id=other["plan_id"])
    assert not check["verified"] and check["missing"][0]["reason"] == "missing"
    original = payload.read_bytes()
    payload.write_bytes(b"x" * len(original))
    check = _call(remote, "check_assets", plan_id=uploaded["plan_id"])
    assert not check["verified"] and check["missing"][0]["reason"] == "digest_mismatch"
    assert _call(remote, "fetch_assets", plan_id=uploaded["plan_id"])["status"] == "failed"
    payload.write_bytes(original)
    assert _call(remote, "check_assets", plan_id=uploaded["plan_id"])["verified"]
    again = _call(remote, "fetch_assets", plan_id=uploaded["plan_id"])
    assert again["status"] == "completed" and not again["downloaded"]


def test_plan_without_digest_reports_unverified(remote: RemoteService) -> None:
    uploaded = _call(remote, "upload_plan", plan=_plan(sha256=None))
    report = _call(remote, "check_assets", plan_id=uploaded["plan_id"])
    assert report["verified"] is False
    assert [item["reason"] for item in report["missing"]] == ["unverified"]


def test_fetch_reports_transport_failure(remote: RemoteService) -> None:
    plan = _plan(sha256="b" * 64, size=10,
                 sources=[{"kind": "rsync", "url": "rsync://example.invalid/payload"}])
    uploaded = _call(remote, "upload_plan", plan=plan)
    fetched = _call(remote, "fetch_assets", plan_id=uploaded["plan_id"])
    assert fetched["status"] == "failed"
    assert fetched["failed"]
    assert fetched["downloaded"] == []
    receipt = _call(remote, "receipt", job_id=fetched["job_id"])
    assert receipt["receipt"]["status"] == "failed"


def test_environment_includes_plan_requirements(remote: RemoteService) -> None:
    remote.plans.snapshot = lambda: {"probe": "test"}
    uploaded = _call(remote, "upload_plan", plan=_plan(sha256=None))
    answer = _call(remote, "environment", plan_id=uploaded["plan_id"])
    assert answer["plan_id"] == uploaded["plan_id"]
    assert answer["environment"] == {"probe": "test"}
    assert answer["requirements"][0]["id"] == "payload"
    empty = _call(remote, "environment")
    assert empty["plan_id"] == ""


def test_capsule_upload_import_accept_cannot_create_a_run(remote: RemoteService,
                                                  tmp_path: Path) -> None:
    data, capsule_id, plan_sha256 = _build_capsule(tmp_path)
    digest = hashlib.sha256(data).hexdigest()

    uploaded = _call(remote, "upload_capsule", sha256=digest, size=len(data),
                     archive_b64=base64.b64encode(data).decode("ascii"))
    assert uploaded["upload_id"] == digest
    assert uploaded["sha256"] == digest
    assert uploaded["capsule_id"] == capsule_id
    assert uploaded["imported"] is False
    archive = remote.workspace / ".operonsi" / "remote-capsules" / f"{digest}.capsule"
    assert archive.is_file()

    imported = _call(remote, "import_capsule", upload_id=uploaded["upload_id"], sha256=digest)
    assert imported["imported"] is True
    assert imported["capsule_id"] == capsule_id
    assert imported["plan_sha256"] == plan_sha256

    accepted = _call(remote, "accept_capsule", capsule_id=capsule_id, sha256=digest)
    assert accepted["record"]["decision"] == "accepted"
    record_path = (remote.workspace / ".operonsi" / "remote-capsules" / "accept"
                   / f"{capsule_id}.json")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["capsule_id"] == capsule_id
    assert record["sha256"] == digest
    assert record["plan_sha256"] == plan_sha256
    assert record["accepted_at"]

    remote.plans.runner = lambda context: pytest.fail("unexpected historical callback")
    for execute in (False, True):
        denied = _error(lambda: _call(remote, "run_capsule", capsule_id=capsule_id, execute=execute))
        assert denied.code == "capsule_required" and denied.status == 410
    assert not remote.plans._capsules().runs(capsule_id)
    assert not remote.plans.jobs_root.exists()
    assert json.loads(record_path.read_bytes()) == record


def test_invalid_capsule_upload_and_unknown_import(remote: RemoteService) -> None:
    error = _error(lambda: _call(remote, "upload_capsule", archive_b64="not base64!!"))
    assert error.code == "capsule_archive_invalid"
    error = _error(lambda: _call(remote, "import_capsule", sha256=DIGEST))
    assert error.code == "capsule_not_found"


def test_run_is_retired_after_workspace_validation(tmp_path: Path) -> None:
    handler = plan_service.RemotePlans(tmp_path)
    error = _error(lambda: handler.handle("run_capsule", {
        "capsule_id": "sbx1_" + "a" * 64, "execute": True}))
    assert error.code == "capsule_required" and error.status == 410
    invalid = _error(lambda: handler.handle("run_capsule", {"workspace": str(tmp_path / "other")}))
    assert invalid.code == "unauthorized" and invalid.status == 403
    assert not list(tmp_path.iterdir())


def test_cross_workspace_is_unauthorized(remote: RemoteService, tmp_path: Path) -> None:
    other = str(tmp_path / "another-workspace")
    error = _error(lambda: _call(remote, "check_assets", workspace=other, plan_id=DIGEST))
    assert error.code == "unauthorized"
    assert error.status == 403
    error = _error(lambda: _call(remote, "upload_capsule", workspace=other,
                                 archive_b64=base64.b64encode(b"x").decode("ascii")))
    assert error.code == "unauthorized"


@pytest.mark.parametrize("plan_id", [
    "../../etc/passwd",
    "/etc/passwd",
    "tree",
    "../" + "a" * 61,
    "A" * 64,
])
def test_plan_id_cannot_escape_workspace(remote: RemoteService, plan_id: str) -> None:
    error = _error(lambda: _call(remote, "check_assets", plan_id=plan_id))
    assert error.code == "plan_invalid"
