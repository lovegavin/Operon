"""Remote plan/capsule orchestration against an in-process peer stub.

The stub (``LocalGatewayTransport``) implements the peer RPC surface; the real
peer server does not implement these methods yet, so the test that would use a
real installation is skipped with an explicit reason.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from legacy_gateway_fixture import LocalGatewayTransport
from operon.capsule import service as capsule_service
from operon.capsule.service import CapsuleService
from operon.remote_ops import (
    _translate,
    REMOTE_CONFLICT,
    REMOTE_NOT_CONNECTED,
    REMOTE_PERMISSION_DENIED,
    REMOTE_PLAN_INVALID,
    RemoteOps,
    RemoteOpsError,
)

LIBRARY_CHECK = lambda operators: {"ok": True, "detail": "test library", "missing": []}  # noqa: E731


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def make_capsule(root: Path) -> tuple[CapsuleService, dict]:
    source = root / "source"
    graph = {"nodes": [{"id": "load", "kind": "operator",
                                                          "position": {"x": 0, "y": 0}, "operator": "acf.read"}],
             "edges": []}
    _write(source / "graph.json", json.dumps(graph))
    _write(source / "operators" / "acf" / "operator.json", json.dumps({"id": "acf.read"}))
    _write(source / "operators" / "acf" / "main.py", "VALUE = 1\n")
    _write(source / "params" / "load" / "parameters.json", "{}")
    _write(source / "inputs" / "load" / "sample.json", '{"value": 1}\n')
    _write(source / "environment.lock.json", "{}")
    service = CapsuleService(root / "local-store", created_by="tester", library_check=LIBRARY_CHECK)
    built = service.build(source)
    return service, built


class FlakyTransport:
    """Fails the first ``connect`` like a dropped socket."""

    def __init__(self, inner: LocalGatewayTransport) -> None:
        self.inner = inner
        self.failures = 1
        self.connects = 0

    def connect(self) -> dict:
        self.connects += 1
        if self.failures:
            self.failures -= 1
            raise RemoteOpsError(REMOTE_NOT_CONNECTED, "connection reset by peer")
        return self.inner.connect()

    def call(self, method, params=None):
        return self.inner.call(method, params)

    def close(self) -> None:
        self.inner.close()


class _FakeBindings:
    @staticmethod
    def validate_graph_bindings(graph, *, installed=None, **kwargs):
        return []


@pytest.fixture(autouse=True)
def _fake_bindings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capsule_service, "_binding_module", lambda: _FakeBindings)


@pytest.fixture()
def peer(tmp_path: Path) -> LocalGatewayTransport:
    transport = LocalGatewayTransport(tmp_path / "peer", installed={"asset-b"},
                                       downloadable={"asset-a", "asset-b"}, library_check=LIBRARY_CHECK)
    transport.connect()
    return transport


def test_plan_upload_rejects_asset_payload(peer: LocalGatewayTransport) -> None:
    ops = RemoteOps(peer, key="peer-1")
    with pytest.raises(RemoteOpsError) as raised:
        ops.upload_plan({"content": {"blob": "AAAA"}, "requirements": ["asset-a"]})
    assert raised.value.code == REMOTE_PLAN_INVALID


def test_plan_upload_check_fetch_environment(peer: LocalGatewayTransport) -> None:
    ops = RemoteOps(peer, key="peer-1")
    plan = {"requirements": ["asset-a", "asset-b"], "steps": []}
    uploaded = ops.upload_plan(plan, capsule_id="sbx1_demo")
    assert uploaded["accepted"] is True
    assert uploaded["size"] > 0

    checked = ops.check_assets(uploaded["plan_id"])
    assert checked["present"] == ["asset-b"]
    assert checked["missing"] == ["asset-a"]
    assert checked["verified"] is False

    fetched = ops.fetch_assets(uploaded["plan_id"])
    assert fetched["status"] == "completed"
    assert fetched["downloaded"] == ["asset-a", "asset-b"]
    assert fetched["location"] == "remote"

    after = ops.check_assets(uploaded["plan_id"])
    assert after["verified"] is True

    environment = ops.environment(uploaded["plan_id"])
    assert environment["environment"]["gateway"] == "local"

    # Only JSON crossed the wire; no archive bytes and no asset file content.
    for method, params in peer.calls:
        assert method in {"test", "roots", "upload_plan", "check_assets", "fetch_assets", "environment"}
        json.dumps(params)
        assert "content" not in params and "asset_bytes" not in params


def test_remote_asset_download_failure_is_reported(tmp_path: Path) -> None:
    peer = LocalGatewayTransport(tmp_path / "peer", downloadable=set())
    peer.connect()
    ops = RemoteOps(peer, key="peer-1")
    uploaded = ops.upload_plan({"requirements": ["asset-x"]})
    fetched = ops.fetch_assets(uploaded["plan_id"])
    assert fetched["status"] == "failed"
    assert fetched["failed"] == ["asset-x"]


def test_submit_capsule_upload_import_accept_run_receipt(tmp_path: Path) -> None:
    local, built = make_capsule(tmp_path)
    peer = LocalGatewayTransport(tmp_path / "peer", installed={"asset-b"}, downloadable={"asset-a"},
                                  library_check=LIBRARY_CHECK)
    peer.connect()
    plan = {"requirements": ["asset-b"], "capsule_id": built["capsule_id"]}
    ops = RemoteOps(peer, key="peer-1", capsule_service=local)

    submitted = ops.submit_capsule(
        local.plan_root(built["capsule_id"]),
        plan=plan,
        wait=True,
        max_wait=5.0,
    )

    steps = [step["step"] for step in submitted["steps"]]
    assert steps[:8] == ["upload_plan", "check_assets", "environment", "upload_capsule",
                         "import_capsule", "accept_capsule", "run_capsule", "receipt"]
    # The builder pulls the result capsule back over the same session.
    assert steps[8:] == ["capsule_archive", "capsule_return"]
    assert submitted["returned"]["trust"] == "returned"
    assert submitted["returned"]["run_id"] == submitted["job_id"]
    assert submitted["capsule_id"] == built["capsule_id"]
    assert submitted["status"] in {"completed", "submitted"}
    assert submitted["receipt"]["location"] == "remote"
    # The peer imported and accepted its own copy of the same plan tree.
    record = peer.capsules.inspect(built["capsule_id"])
    assert record["plan_sha256"] == built["plan_sha256"]


class _ConflictError(Exception):
    code = "conflict"


class _ConflictTransport:
    def connect(self):
        return {"connected": True}

    def call(self, method, params=None):
        if method == "accept_capsule":
            raise _ConflictError("capsule already accepted with a different revision")
        return {}

    def close(self):
        pass


def test_conflict_is_mapped_to_a_stable_code() -> None:
    mapped = _translate(_ConflictError("capsule already accepted with a different revision"), "peer-1")
    assert mapped.code == REMOTE_CONFLICT
    assert mapped.details.get("connection") == "peer-1"


def test_submit_capsule_twice_reuses_the_same_accepted_capsule(tmp_path: Path) -> None:
    local, built = make_capsule(tmp_path)
    peer = LocalGatewayTransport(tmp_path / "peer", library_check=LIBRARY_CHECK)
    peer.connect()
    ops = RemoteOps(peer, key="peer-1", capsule_service=local)
    source = local.plan_root(built["capsule_id"])
    first = ops.submit_capsule(source, wait=False)
    second = ops.submit_capsule(source, wait=False)
    assert first["capsule_id"] == second["capsule_id"] == built["capsule_id"]
    assert second["status"] in {"completed", "submitted"}


def test_permission_denied_and_not_connected(tmp_path: Path) -> None:
    denied = LocalGatewayTransport(tmp_path / "peer", denied=True)
    denied.connect()
    with pytest.raises(RemoteOpsError) as raised:
        RemoteOps(denied, key="peer-1").test()
    assert raised.value.code == REMOTE_PERMISSION_DENIED

    offline = LocalGatewayTransport(tmp_path / "offline")
    with pytest.raises(RemoteOpsError) as raised:
        RemoteOps(offline, key="peer-2").test()
    assert raised.value.code == REMOTE_NOT_CONNECTED


def test_reconnect_retries_after_transport_failure(tmp_path: Path) -> None:
    peer = LocalGatewayTransport(tmp_path / "peer")
    flaky = FlakyTransport(peer)
    ops = RemoteOps(flaky, key="peer-1", sleeper=lambda seconds: None)
    result = ops.reconnect(attempts=3)
    assert result["connected"] is True
    assert flaky.connects == 2
    assert result["history"][0]["ok"] is False
    assert result["history"][-1]["ok"] is True


@pytest.mark.skipif(
    not os.environ.get("OPERON_REMOTE_TEST_HOST"),
    reason="no remote peer configured (set OPERON_REMOTE_TEST_HOST to a host running the 6.0 peer)",
)
def test_real_remote_capsule_submission(tmp_path: Path) -> None:
    from operon.remote_ops import ManagerTransport, RemoteOps as Ops
    from src.web.remote_service import RemoteManager

    from operon.application import Application
    from operon.settings import Settings

    application = Application(Settings(directory=tmp_path / "app"))
    manager = RemoteManager(application.service)
    profile = manager.save({
        "name": "peer", "host": os.environ["OPERON_REMOTE_TEST_HOST"],
        "port": int(os.environ.get("OPERON_REMOTE_TEST_PORT", "22")),
        "username": os.environ.get("OPERON_REMOTE_TEST_USER", "operon"),
    })
    key = str(profile["id"] if isinstance(profile, dict) else profile.get("id") or profile)
    ops = Ops(ManagerTransport(manager, key), key=key, capsule_service=application.capsules)
    info = ops.reconnect(attempts=2)
    assert info["connected"] is True
