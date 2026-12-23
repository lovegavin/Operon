"""The old instruction adapter has no executor, publisher, transport or replay."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from operon import instruction, pool_plans
from operon.assets.store import AssetStore
from operon.instruction import InstructionError, InstructionService
from operon.plan_store import PlanStore, canonical_bytes
from src.web.pool_plan_api import mount_pool_plans


def _snapshot(root):
    return {path.relative_to(root): (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in root.rglob("*")}


def _deny(fn, *args, code="operation_unknown", **kwargs):
    with pytest.raises(InstructionError) as caught:
        fn(*args, **kwargs)
    assert caught.value.code == code
    assert "sensitive" not in json.dumps(caught.value.as_error())


@pytest.fixture
def pool(tmp_path):
    settings = SimpleNamespace(admission_dir=tmp_path)
    token = pool_plans.write_pool_token(settings, "temporary-pool-token")
    app = FastAPI()
    mount_pool_plans(app, SimpleNamespace(settings=settings))
    with TestClient(app) as client:
        yield client, {"x-pool-token": token}


@pytest.mark.parametrize("op,scope", [
    ("capsule.pack", "capsule-init"), ("capsule.run", "capsule-run"), ("asset.install", "asset"),
    ("capsule.build", "capsule-init"), ("capsule.repack", "capsule-init"), ("issue_instruction", "asset"),
])
@pytest.mark.parametrize("target", ["current", "peer"])
def test_preexisting_success_does_not_admit_any_new_or_replayed_work(tmp_path, pool, op, scope, target):
    client, headers = pool
    payload = {"source": "sensitive", "slots": [{"slot_abi": "cpu"}], "execute": True}
    record = PlanStore(tmp_path).publish("tree-a", scope, payload)
    cache = tmp_path / "pool/instructions/key-00000003.json"
    cache.parent.mkdir(parents=True)
    request = dict(op=op, plan_id=record["plan_id"], plan_sha256=record["plan_sha256"],
                   idempotency_key=cache.stem, target_gateway=target, payload=payload)
    original = {"op": op, "plan_id": record["plan_id"], "plan_sha256": record["plan_sha256"],
                "target_gateway": target, "payload": payload}
    fingerprint = hashlib.sha256(canonical_bytes(original)).hexdigest()
    cache.write_text(json.dumps({"response": {"status": "ok", "result": "sensitive"},
                                 "fingerprint": fingerprint, "request": request,
                                 "expires_at": "2099-01-01T00:00:00Z"}), encoding="utf-8")
    service = InstructionService(tmp_path, {"peers": [{"id": "peer"}]})
    before = _snapshot(tmp_path)
    _deny(service.issue, **request)
    _deny(instruction.issue, tmp_path, **request)
    for body in (request, {"instruction": request}, {**request, "schema": "instruction/1"}):
        reply = service.handle(body)
        assert reply["status"] == "error" and "result" not in reply and "schema" not in reply
        response = client.post("/api/pool/instructions", headers=headers, json=body)
        assert response.status_code == 400
        assert "sensitive" not in response.text and "result" not in response.json()
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("option", ["remote_fn", "manager", "pool", "dispatch_fn", "pack_fn", "asset_fn"])
def test_injected_execution_and_transport_hooks_are_gone(tmp_path, option):
    with pytest.raises(TypeError):
        InstructionService(tmp_path, **{option: lambda *a: pytest.fail("unexpected execution")})
    assert not list(tmp_path.iterdir())


def test_local_asset_query_checks_authorization_filters_metadata_and_never_writes(tmp_path, pool):
    client, headers = pool
    record = PlanStore(tmp_path).publish("tree-a", "asset", {"asset_id": "sample"})
    row = {"id": "sample", "sha256": "a" * 64}
    store = AssetStore(tmp_path / "assets")
    store.save_index({"entries": {"x": {**row, "path": "/sensitive", "references": ["sensitive"]},
                                  "y": {"id": "other", "sha256": "b" * 64}}})
    request = dict(op="asset.query", plan_id=record["plan_id"], plan_sha256=record["plan_sha256"])
    before = _snapshot(tmp_path)
    expected = {"status": "ok", **request, "result": {"assets": [row], "count": 1}}
    assert InstructionService(tmp_path).handle(request) == expected
    _deny(instruction.issue, tmp_path, **request, gateway="peer")
    url = "/api/pool/instructions"
    assert client.post(url, json=request).status_code == 403
    assert client.post(url, headers=headers, json=request).json() == expected
    for extra in ({"gateway": "peer"}, {"target_gateway": "peer"}, {"payload": {"id": "other"}},
                  {"idempotency_key": "key-00000003"}, {"payload": {"slot_version": "1"}},
                  {"plan_sha256": "0" * 64}, {"plan_id": "../asset/" + "a" * 16}):
        response = client.post(url, headers=headers, json={**request, **extra})
        assert response.status_code == 400 and "sensitive" not in response.text
    assert _snapshot(tmp_path) == before


def test_query_never_repairs_expired_or_revoked_pointers(tmp_path):
    base = datetime(2026, 12, 11, tzinfo=timezone.utc)
    plans = PlanStore(tmp_path, clock=lambda: base)
    expired = plans.publish("tree-a", "asset", {"asset": "old"}, ttl_seconds=1)
    revoked = plans.publish("tree-a", "asset", {"asset": "other"})
    plans.revoke("tree-a", "asset", revoked["plan_sha256"])
    plans.latest_path("tree-a", "asset").unlink(missing_ok=True)
    service = InstructionService(tmp_path, clock=lambda: base + timedelta(days=1))
    before = _snapshot(tmp_path)
    _deny(service.issue, "asset.query", expired["plan_id"], code="plan_stale")
    _deny(service.issue, "asset.query", revoked["plan_id"], code="plan_not_found")
    _deny(service.issue, "asset.query", "tree-a/asset", code="instruction_invalid")
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("component", ["index", "plan"])
def test_linked_files_cannot_supply_a_diagnostic(tmp_path, component):
    plans = PlanStore(tmp_path)
    record = plans.publish("tree-a", "asset", {})
    store = AssetStore(tmp_path / "assets")
    store.save_index({"entries": {"x": {"id": "sensitive", "sha256": "a" * 64}}})
    path = store.index_file if component == "index" else plans.record_path("tree-a", "asset", record["plan_sha256"])
    (tmp_path / "private").hardlink_to(path)
    before = _snapshot(tmp_path)
    _deny(instruction.issue, tmp_path, "asset.query", record["plan_id"], code="instruction_invalid")
    assert _snapshot(tmp_path) == before
