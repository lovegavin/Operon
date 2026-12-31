"""Historical peer serialization and rejection of obsolete remote submission."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from legacy_gateway_fixture import LocalGatewayTransport
from operonsi.capsule import service as capsule_service
from operonsi.capsule.service import CapsuleService
from operonsi.remote_ops import (
    ManagerTransport,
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


@pytest.mark.parametrize("wait", [False, True])
def test_history_submission_never_transfers_a_plan_or_archive(tmp_path, wait):
    local, built = make_capsule(tmp_path)
    peer = LocalGatewayTransport(tmp_path / "peer", library_check=LIBRARY_CHECK)
    peer.connect()
    ops = RemoteOps(peer, key="peer-1", capsule_service=local)
    source = local.plan_root(built["capsule_id"])
    before = list(peer.calls)
    for _ in range(2):
        with pytest.raises(RemoteOpsError) as rejected:
            ops.submit_capsule(source, plan={"requirements": ["asset-b"]}, wait=wait)
        assert rejected.value.code == "history_read_only"
    assert peer.calls == before and not peer.capsules.list() and not peer.jobs
    assert not local.runs(built["capsule_id"])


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


def test_transport_cannot_forward_archive_execution():
    class Offline:
        def call(self, *args):
            pytest.fail("Archive execution reached the peer")

    with pytest.raises(RemoteOpsError) as rejected:
        ManagerTransport(Offline(), "lab").call("run_capsule", {"execute": True})
    assert rejected.value.code == "history_read_only"


def test_conflict_is_mapped_to_a_stable_code() -> None:
    mapped = _translate(_ConflictError("capsule already accepted with a different revision"), "peer-1")
    assert mapped.code == REMOTE_CONFLICT
    assert mapped.details.get("connection") == "peer-1"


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
    not os.environ.get("OPERONSI_REMOTE_TEST_HOST"),
    reason="no remote peer configured (set OPERONSI_REMOTE_TEST_HOST to a host running the 6.0 peer)",
)
def test_real_remote_capsule_submission(tmp_path: Path) -> None:
    from operonsi.remote_ops import ManagerTransport, RemoteOps as Ops
    from src.web.remote_service import RemoteManager

    from operonsi.application import Application
    from operonsi.settings import Settings

    application = Application(Settings(directory=tmp_path / "app"))
    manager = RemoteManager(application.service)
    profile = manager.save({
        "name": "peer", "host": os.environ["OPERONSI_REMOTE_TEST_HOST"],
        "port": int(os.environ.get("OPERONSI_REMOTE_TEST_PORT", "22")),
        "username": os.environ.get("OPERONSI_REMOTE_TEST_USER", "operonsi"),
    })
    key = str(profile["id"] if isinstance(profile, dict) else profile.get("id") or profile)
    ops = Ops(ManagerTransport(manager, key), key=key, capsule_service=application.capsules)
    info = ops.reconnect(attempts=2)
    assert info["connected"] is True
