"""Pool broker: one writer per fixed root (design 2.5, D21)."""
import json
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi import pool_client  # noqa: E402
from operonsi.pool_broker import BrokerServer, PoolBroker  # noqa: E402


def test_admission_is_idempotent_and_query_reports_missing(tmp_path):
    broker = PoolBroker(tmp_path)
    assert broker.query({"operators": ["Scale"]})["missing"] == ["operator:Scale"]
    assert broker.admit({"asset_id": "Scale", "kind": "operator", "digest": "ab"})["admitted"] is True
    second = broker.admit({"asset_id": "Scale", "kind": "operator", "digest": "ab"})
    assert second["admitted"] is True and second["reused"] is True
    answer = broker.query({"operators": ["Scale"], "resources": ["gpu"]})
    assert answer["available"] is False
    assert answer["missing"] == ["resource:gpu"]
    assert answer["found"] == ["operator:Scale"]


def test_lease_and_gc_are_serialised_by_the_broker(tmp_path):
    broker = PoolBroker(tmp_path)
    broker.admit({"asset_id": "Scale", "kind": "operator"})
    lease = broker.lease(["Scale"], ttl=60)
    assert broker.status()["active_leases"] == 1
    assert broker.gc()["active_leases"] == 1
    broker.release(lease["lease_id"])
    assert broker.status()["active_leases"] == 0


def test_second_broker_for_the_same_root_steps_aside(tmp_path):
    first, second = BrokerServer(tmp_path), BrokerServer(tmp_path)
    assert first.acquire() is True
    assert second.acquire() is False
    first._lock.close()
    assert second.acquire() is True
    second._lock.close()


@pytest.mark.skipif(hasattr(socket, "AF_UNIX"), reason="Windows loopback fallback only")
def test_tcp_loopback_transport_replaces_stale_endpoint_and_authenticates(tmp_path):
    server = BrokerServer(tmp_path)
    Path(server.path).write_bytes(b"stale")
    process = pool_client.ensure_broker(tmp_path)
    assert process is not None
    try:
        assert pool_client.broker_running(tmp_path)
        assert pool_client.call(tmp_path, "status")["schema"] == "pool-broker/1"
        pool_client.call(tmp_path, "admit", asset={"asset_id": "local", "kind": "dependency"})
        assert pool_client.call(tmp_path, "query",
                                requirements={"dependencies": ["local"]})["available"]
        endpoint = json.loads(Path(server.path).read_text(encoding="utf-8"))
        with socket.create_connection((endpoint["host"], endpoint["port"]), timeout=2) as connection:
            connection.sendall(b'{"token":"wrong","request":{"op":"status"}}\n')
            answer = json.loads(connection.makefile("r", encoding="utf-8").readline())
        assert answer["error"] == "pool_unauthorized"
    finally:
        process.terminate()
        process.wait(timeout=5)

    assert not pool_client.broker_running(tmp_path)
    Path(server.path).unlink(missing_ok=True)


def test_client_autostarts_the_broker(tmp_path):
    process = pool_client.ensure_broker(tmp_path)
    try:
        assert pool_client.broker_running(tmp_path)
        assert pool_client.call(tmp_path, "status")["schema"] == "pool-broker/1"
        pool_client.call(tmp_path, "admit", asset={"asset_id": "numpy", "kind": "dependency"})
        answer = pool_client.call(tmp_path, "query", requirements={"dependencies": ["numpy"]})
        assert answer["available"] is True
        assert pool_client.call(tmp_path, "status")["assets"] == 1
    finally:
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except Exception:
                process.kill()


def test_restart_after_exit_preserves_pool_and_live_leases(tmp_path):
    process = pool_client.ensure_broker(tmp_path)
    assert process is not None
    try:
        pool_client.call(tmp_path, "admit", asset={"asset_id": "math", "kind": "dependency"})
        lease = pool_client.call(tmp_path, "lease", assets=["math"], ttl=120)
    finally:
        process.terminate()
        process.wait(timeout=5)
    assert not pool_client.broker_running(tmp_path)
    with pytest.raises(pool_client.PoolBrokerUnavailable):
        pool_client.call(tmp_path, "status", autostart=False)
    restarted = pool_client.ensure_broker(tmp_path)
    assert restarted is not None
    try:
        status = pool_client.call(tmp_path, "status", autostart=False)
        assert status["assets"] == status["active_leases"] == 1
        assert pool_client.call(tmp_path, "query", requirements={"dependencies": ["math"]})["available"]
        assert pool_client.call(tmp_path, "release", lease_id=lease["lease_id"])["released"] == lease["lease_id"]
        assert pool_client.call(tmp_path, "status")["active_leases"] == 0
        assert pool_client.ensure_broker(tmp_path) is None
    finally:
        restarted.terminate()
        restarted.wait(timeout=5)


def test_client_leaving_before_request_does_not_stop_broker(tmp_path):
    process = pool_client.ensure_broker(tmp_path)
    assert process is not None
    try:
        path = pool_client.socket_path(tmp_path)
        if hasattr(socket, "AF_UNIX"):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.connect(path)
        else:
            endpoint = json.loads(Path(path).read_bytes())
            with socket.create_connection((endpoint["host"], endpoint["port"]), timeout=2):
                pass
        assert pool_client.call(tmp_path, "status", autostart=False)["assets"] == 0
        assert process.poll() is None
    finally:
        process.terminate()
        process.wait(timeout=5)
