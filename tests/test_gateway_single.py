"""Process state and identity for the managed-pool gateway."""

import json

import pytest
from fastapi.testclient import TestClient

from operonsi import gateway
from operonsi.gateway_app import create_gateway_app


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
    monkeypatch.delenv("OPERONSI_GATEWAY_COMMAND", raising=False)
    argv = gateway.gateway_command()
    assert argv, "a root always has a gateway argv"
    assert "gateway" in argv and "serve" in argv
    assert argv[-2:] == ["gateway", "serve"] or "serve" in argv[-1:]
    assert gateway.configured() is True
    assert gateway.configured(command="python custom-gateway") is True


def test_configured_command_does_not_mean_ready(tmp_path):
    document = gateway.status(root=tmp_path)
    assert document["configured"] is True
    assert document["ready"] is False
    assert "schema" not in document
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
        assert first["configured"] is True and first["ready"] is False
        assert first["state"] == second["state"] == "starting"
        assert "schema" not in first and "schema" not in second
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


def test_handshake_and_health_only_publish_identity_and_actual_service_state(tmp_path):
    app = create_gateway_app(root=tmp_path)
    expected = {"root_fp": gateway.root_fingerprint(tmp_path), "instance_id": None, "started_at": None}
    with TestClient(app) as client:
        assert client.get("/api/gateway/handshake").json() == expected
        assert client.get("/api/gateway/health").json() == {**expected, "state": "ready"}
        app.state.draining = True
        assert client.get("/api/gateway/health").json() == {**expected, "state": "draining"}
    assert not gateway.state_path(tmp_path).exists()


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
    status = gateway.status(root=tmp_path)
    assert status["port"] == 12345 and status["ready"] and status["state"] == "ready"
    assert json.loads(gateway.state_path(tmp_path).read_text(encoding="utf-8")) == record
    assert set(record) == {"pid", "pgid", "command", "started_at", "last_used_at", "bind_host",
                           "port", "base_url", "instance_id", "state", "root_fp"}


def test_registration_discards_obsolete_metadata_and_keeps_process_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(gateway.processes, "probe_process", lambda pid: {
        "pid": pid, "alive": True, "start_token": "test-token", "cmdline": ["example"]})
    path = gateway.state_path(tmp_path)
    old = {"schema": 1, "protocol_major": 1, "protocols": {"instruction": 1},
           "capabilities": ["unsupported"], "protocol_version": "unused"}
    process = {"pid": 43002, "pgid": 43002, "start_token": "test-token", "command": ["example"],
               "watchdog_pid": 43003, "watchdog_token": "watch", "started_at": 1000,
               "tree_fp": "test-tree", "tree_root": str(tmp_path), "idle_seconds": 90}
    path.write_text(json.dumps({**old, **process, "instance_id": "previous", "bind_host": "localhost",
                                "port": 4321, "state": "starting"}), encoding="utf-8")
    assert gateway.serve_address(tmp_path) == ("localhost", 4321)
    assert not gateway.status(tmp_path)["ready"]
    record = gateway.mark_serving(tmp_path, pid=43002, host="localhost", port=4321)
    assert {k: record[k] for k in process} == process
    assert record["instance_id"] and record["instance_id"] != "previous"
    assert record["base_url"] == "http://localhost:4321"
    assert not old.keys() & record.keys()
    assert json.loads(path.read_text(encoding="utf-8")) == record
    assert gateway.handshake(tmp_path) == {"root_fp": record["root_fp"], "instance_id": record["instance_id"],
                                           "started_at": "1970-01-01T00:16:40+00:00"}
    assert gateway.clear_serving(tmp_path, pid=43002, instance_id=record["instance_id"])
    assert not path.exists()


def test_non_loopback_bind_is_rejected(tmp_path):
    (tmp_path / "gateway.json").write_text(json.dumps(
        {"schema": 1, "pid": 1, "bind_host": "0.0.0.0", "port": 0}))
    with pytest.raises(gateway.GatewayError) as caught:
        gateway.serve_address(root=tmp_path)
    assert caught.value.code == "gateway_config_invalid"
    with pytest.raises(gateway.GatewayError) as caught:
        gateway.validate_bind_host("192.168.1.2")
    assert caught.value.code == "gateway_config_invalid"


def test_a_delayed_shutdown_does_not_clear_a_new_instance_reusing_the_pid(tmp_path, monkeypatch):
    monkeypatch.setattr(gateway, "verify_record", lambda record: {
        "pid": record["pid"], "alive": True, "verified": True, "reason": "test"})
    original = gateway.mark_serving(tmp_path, pid=43005, host="127.0.0.1", port=12001)
    latest = gateway.mark_serving(tmp_path, pid=43005, host="127.0.0.1", port=12002)
    assert latest["instance_id"] != original["instance_id"]
    assert not gateway.clear_serving(tmp_path, pid=43005, instance_id=original["instance_id"])
    assert json.loads(gateway.state_path(tmp_path).read_bytes()) == latest
    assert gateway.clear_serving(tmp_path, pid=43005, instance_id=latest["instance_id"])


def test_refused_listener_registration_never_serves_or_clears_existing_state(tmp_path, monkeypatch):
    from operonsi import gateway_serve
    import uvicorn

    path = gateway.state_path(tmp_path)
    path.write_bytes(b'{"pid":123,"state":"ready"}')
    original = path.read_bytes()
    monkeypatch.setattr(gateway, "mark_serving", lambda *a, **kw: None)
    monkeypatch.setattr(gateway, "clear_serving", lambda *a, **kw: pytest.fail("no registration"))
    monkeypatch.setattr(uvicorn.Server, "run", lambda *a, **kw: pytest.fail("unregistered server"))
    monkeypatch.setattr(gateway_serve.signal, "signal", lambda *a: None)
    with pytest.raises(gateway.GatewayError) as error:
        gateway_serve.serve(root=tmp_path)
    assert error.value.code == "gateway_unverified" and path.read_bytes() == original
