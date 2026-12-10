"""Pool broker: one writer per fixed root (design 2.5, D21)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operon import pool_client  # noqa: E402
from operon.pool_broker import BrokerServer, PoolBroker  # noqa: E402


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
