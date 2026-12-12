"""GATEWAY-v1 invariants: one gateway role per root, one process per role."""

import json
import os

import pytest
from fastapi.testclient import TestClient

from operon import gateway
from operon.gateway_app import create_gateway_app


class _FakeProcess:
    def __init__(self, pid):
        self.pid = pid
        self.returncode = None

    def poll(self):
        return None


def _patch_process(monkeypatch, pids):
    calls = []

    def spawn(argv, **kwargs):
        calls.append(list(argv))
        return _FakeProcess(pids[len(calls) - 1])

    monkeypatch.setattr(gateway.processes, "spawn_managed", spawn)
    monkeypatch.setattr(gateway.processes, "probe_process",
                        lambda pid: {"pid": pid, "alive": True,
                                     "start_token": "test-token", "cmdline": None})
    return calls


def _drop_watchdog(root):
    event = gateway._WATCHDOGS.pop(str(root), None)
    if event is not None:
        event.set()


def test_gateway_command_defaults_to_builtin_serve(monkeypatch):
    monkeypatch.delenv("OPERON_GATEWAY_COMMAND", raising=False)
    argv = gateway.gateway_command()
    assert argv, "a root always has a gateway argv"
    assert "gateway" in argv and "serve" in argv
    assert argv[-2:] == ["gateway", "serve"] or "serve" in argv[-1:]
    assert gateway.configured() is True
    assert gateway.configured(command="python custom-gateway") is True


def test_status_always_reports_configured_and_ready(tmp_path):
    document = gateway.status(root=tmp_path)
    assert document["configured"] is True
    assert document["ready"] is True
    assert document["state"] == "stopped"
    assert document["pid"] is None
    assert document["root_fp"].startswith("gw-")


def test_two_ensures_spawn_one_process_and_return_the_same_pid(tmp_path, monkeypatch):
    calls = _patch_process(monkeypatch, [41001])
    monkeypatch.setattr(gateway, "verify_record", lambda record: {
        "pid": record.get("pid"), "alive": True, "verified": True, "reason": "test"})
    try:
        first = gateway.ensure_gateway(root=tmp_path)
        second = gateway.ensure_gateway(root=tmp_path)
        assert len(calls) == 1
        assert first["started"] is True
        assert second["started"] is False
        assert first["pid"] == second["pid"] == 41001
        assert first["configured"] is True and first["ready"] is True
        assert "gateway" in calls[0] and "serve" in calls[0]
    finally:
        _drop_watchdog(tmp_path)


def test_crashed_gateway_is_restarted_on_the_next_ensure(tmp_path, monkeypatch):
    alive = {"value": True}
    calls = _patch_process(monkeypatch, [42001, 42002])
    spawn = gateway.processes.spawn_managed

    def spawn_alive(argv, **kwargs):
        alive["value"] = True
        return spawn(argv, **kwargs)

    monkeypatch.setattr(gateway.processes, "spawn_managed", spawn_alive)

    def verify(record):
        return {"pid": record.get("pid"), "alive": alive["value"],
                "verified": alive["value"], "reason": "test" if alive["value"] else "dead"}

    monkeypatch.setattr(gateway, "verify_record", verify)
    try:
        first = gateway.ensure_gateway(root=tmp_path)
        assert first["pid"] == 42001 and first["started"] is True
        alive["value"] = False
        second = gateway.ensure_gateway(root=tmp_path)
        assert len(calls) == 2
        assert second["pid"] == 42002 and second["started"] is True
    finally:
        _drop_watchdog(tmp_path)


def test_handshake_document_shape(tmp_path):
    client = TestClient(create_gateway_app(root=tmp_path))
    payload = client.get("/api/gateway/handshake").json()
    assert set(payload) >= {"schema", "root_fp", "instance_id", "started_at",
                            "protocol_major", "protocols", "capabilities"}
    assert payload["schema"] == "operon.gateway/1"
    assert payload["root_fp"].startswith("gw-")
    assert payload["protocol_major"] == 1
    assert payload["protocols"] == {"plan-publish": 1, "instruction": 1}
    assert payload["capabilities"] == []
    assert client.get("/api/gateway/health").json()["state"] == "ready"


def test_mark_serving_publishes_one_instance_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(gateway, "verify_record", lambda record: {
        "pid": record.get("pid"), "alive": True, "verified": True, "reason": "test"})
    record = gateway.mark_serving(tmp_path, pid=43001, host="127.0.0.1", port=12345)
    assert record["root_fp"].startswith("gw-")
    assert record["instance_id"] and record["base_url"] == "http://127.0.0.1:12345"
    handshake = gateway.handshake(root=tmp_path)
    assert handshake["instance_id"] == record["instance_id"]
    assert handshake["started_at"] is not None
    assert handshake["root_fp"] == record["root_fp"]
    (tmp_path / "gateway.json").write_text(json.dumps(record))
    assert gateway.status(root=tmp_path)["port"] == 12345


def test_non_loopback_bind_is_rejected(tmp_path):
    (tmp_path / "gateway.json").write_text(json.dumps(
        {"schema": 1, "pid": 1, "bind_host": "0.0.0.0", "port": 0}))
    with pytest.raises(gateway.GatewayError) as caught:
        gateway.serve_address(root=tmp_path)
    assert caught.value.code == "gateway_config_invalid"
    with pytest.raises(gateway.GatewayError) as caught:
        gateway.validate_bind_host("192.168.1.2")
    assert caught.value.code == "gateway_config_invalid"
