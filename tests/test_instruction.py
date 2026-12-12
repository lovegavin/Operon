"""Instructions: validate a plan, route gateway -> tree, answer once, replay by key."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from operon.instruction import (
    INSTRUCTION_SCHEMA,
    MAX_PAYLOAD_BYTES,
    InstructionError,
    InstructionService,
)
from operon.plan_store import PlanStore
from operon.tree_registry import TreeRegistry, compute_tree_fp, machine_id, tree_name

BASE = datetime(2026, 12, 11, 10, 0, 0, tzinfo=timezone.utc)


def install_tree(root, version, uuid_value, slots=(("cpu", "1.0.0"),)):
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


def publish(root, tree_fp, scope, payload, **options):
    return PlanStore(root).publish(tree_fp, scope, payload, created_by=tree_fp, **options)


class Recorder:
    """Execution seams injected into the service, so no real tree is needed."""

    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer if answer is not None else {"capsule_id": "cap-1"}

    def __call__(self, tree, request):
        self.calls.append((tree, request))
        return dict(self.answer)


def service(root, *, clock=None, gateway=None, **seams):
    return InstructionService(root, gateway, clock=clock, **seams)


def pack_instruction(root, tree_fp, payload=None):
    record = publish(root, tree_fp, "capsule-init", payload or {"source": "demo"})
    return record["plan_id"], record["plan_sha256"]


def run_instruction(root, tree_fp, payload=None):
    record = publish(root, tree_fp, "capsule-run", payload or {"capsule_id": "cap-x",
                                                               "slots": [{"slot_abi": "cpu"}]})
    return record["plan_id"], record["plan_sha256"]


# -- pin guards --------------------------------------------------------------

def test_runtime_cannot_pin_a_slot_version(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "runtime-pin", [("cpu", "1.2.0")])
    plan_id, _ = run_instruction(tmp_path, tree_fp)
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.run", plan_id,
                                payload={"capsule_id": "cap-x", "slot_version": "1.0.0"})
    assert caught.value.code == "instruction_invalid"
    assert caught.value.details["field"] == "slot_version"


def test_pack_cannot_pin_a_tree(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-pin", [("cpu", "1.2.0")])
    plan_id, _ = pack_instruction(tmp_path, tree_fp)
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.pack", plan_id,
                                payload={"source": "demo", "tree_fp": tree_fp})
    assert caught.value.code == "instruction_invalid"
    assert caught.value.details["field"] == "tree_fp"


# -- happy paths -------------------------------------------------------------

def test_capsule_pack_routes_to_a_tree_and_returns_one_response(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one", [("cpu", "1.2.0")])
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    pack = Recorder({"capsule_id": "cap-1", "plan_sha256": digest})
    answer = service(tmp_path, pack_fn=pack).issue("capsule.pack", plan_id, digest)
    assert answer["schema"] == INSTRUCTION_SCHEMA and answer["status"] == "ok"
    assert answer["op"] == "capsule.pack"
    assert answer["plan_id"] == plan_id and answer["plan_sha256"] == digest
    assert answer["gateway"] == "current" and answer["tree_fp"] == tree_fp
    assert answer["slot"] == {"slot_abi": "cpu", "slot_version": "1.2.0"}
    assert answer["result"]["capsule_id"] == "cap-1"
    assert answer["result_ref"] == ""
    assert answer["idempotency_key"].startswith("auto-")
    assert len(pack.calls) == 1


def test_capsule_pack_may_pin_a_slot_version(tmp_path):
    older = install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    install_tree(tmp_path, "7.0.0", "tree-two", [("cpu", "1.2.0")])
    plan_id, _ = pack_instruction(tmp_path, older, {"source": "demo", "slot_version": "1.0.0"})
    pack = Recorder()
    answer = service(tmp_path, pack_fn=pack).issue("capsule.pack", plan_id)
    assert answer["tree_fp"] == older
    assert answer["slot"]["slot_version"] == "1.0.0"


def test_capsule_run_uses_the_newest_capable_tree(tmp_path):
    install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    newer = install_tree(tmp_path, "7.0.0", "tree-two", [("cpu", "1.2.0")])
    plan_id, digest = run_instruction(tmp_path, newer)
    dispatch = Recorder({"run_id": "run-1", "status": "ok", "result_ref": "runs/run-1"})
    answer = service(tmp_path, dispatch_fn=dispatch).issue("capsule.run", plan_id, digest)
    assert answer["tree_fp"] == newer and answer["slot"] is None
    assert answer["tree_fp"] == dispatch.calls[0][0]["tree_fp"]
    assert answer["result"]["run_id"] == "run-1"


def test_capsule_run_can_inspect_a_capsule_id(tmp_path, monkeypatch):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    plan_id, _ = run_instruction(tmp_path, tree_fp, {"capsule_id": "cap-77"})

    def fake_inspect(capsule_id, *, store=None, application=None):
        assert capsule_id == "cap-77"
        return {"manifest": {"slots": [{"slot_abi": "cpu", "min_slot_version": "1.0"}]}}

    import operon.capsule.service as capsule_service

    monkeypatch.setattr(capsule_service, "inspect_capsule", fake_inspect)
    dispatch = Recorder({"run_id": "run-77", "status": "ok"})
    answer = service(tmp_path, dispatch_fn=dispatch).issue("capsule.run", plan_id)
    assert answer["status"] == "ok" and answer["tree_fp"] == tree_fp
    assert len(dispatch.calls) == 1


def test_asset_query_is_answered_inline(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    plan_id, digest = (lambda record: (record["plan_id"], record["plan_sha256"]))(
        publish(tmp_path, tree_fp, "asset", {"asset": "human/brca1"}))
    assets = Recorder({"assets": [{"asset": "human/brca1", "state": "ready"}]})
    answer = service(tmp_path, asset_fn=assets).issue("asset.query", plan_id, digest)
    assert answer["op"] == "asset.query" and answer["tree_fp"] == tree_fp
    assert answer["result"]["assets"][0]["state"] == "ready"


# -- plan resolution ---------------------------------------------------------

def test_latest_plan_is_default_and_a_pinned_sha_selects_an_older_version(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    first = publish(tmp_path, tree_fp, "capsule-init", {"source": "v1"})
    publish(tmp_path, tree_fp, "capsule-init", {"source": "v2"})
    pack = Recorder()
    latest = service(tmp_path, pack_fn=pack).issue("capsule.pack", f"{tree_fp}/capsule-init")
    assert latest["plan_sha256"] == PlanStore(tmp_path).latest(tree_fp, "capsule-init")["plan_sha256"]
    assert latest["plan_sha256"] != first["plan_sha256"]
    assert latest["plan_id"].startswith(f"{tree_fp}/capsule-init/")
    pinned = service(tmp_path, pack_fn=pack).issue("capsule.pack", first["plan_id"],
                                                   first["plan_sha256"])
    assert pinned["plan_sha256"] == first["plan_sha256"]
    assert pack.calls[-1][1]["plan_payload"] == {"source": "v1"}


def test_a_mismatched_pinned_sha_is_refused(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    first = publish(tmp_path, tree_fp, "capsule-init", {"source": "v1"})
    second = publish(tmp_path, tree_fp, "capsule-init", {"source": "v2"})
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.pack", second["plan_id"], first["plan_sha256"])
    assert caught.value.code == "plan_sha_mismatch"
    assert caught.value.details["expected"] == first["plan_sha256"]
    assert caught.value.details["actual"] == second["plan_sha256"]


def test_expired_plan_is_plan_stale(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    record = PlanStore(tmp_path, clock=lambda: BASE).publish(
        tree_fp, "capsule-init", {"source": "demo"}, created_by=tree_fp, ttl_seconds=60)
    later = lambda: BASE + timedelta(minutes=5)  # noqa: E731
    plans = PlanStore(tmp_path, clock=later)
    with pytest.raises(InstructionError) as caught:
        InstructionService(tmp_path, plans=plans, clock=later).issue(
            "capsule.pack", record["plan_id"])
    assert caught.value.code == "plan_stale"
    assert caught.value.details["plan_id"] == record["plan_id"]


def test_missing_and_revoked_plans_are_plan_not_found(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    record = publish(tmp_path, tree_fp, "capsule-init", {"source": "demo"})
    PlanStore(tmp_path).revoke(tree_fp, "capsule-init", record["plan_sha256"])
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.pack", record["plan_id"])
    assert caught.value.code == "plan_not_found"
    missing = f"{tree_fp}/capsule-init/{'0' * 16}"
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.pack", missing)
    assert caught.value.code == "plan_not_found"


def test_plan_scope_must_match_the_operation(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    record = publish(tmp_path, tree_fp, "asset", {"asset": "human/brca1"})
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.run", record["plan_id"])
    assert caught.value.code == "plan_scope_mismatch"
    assert caught.value.details["scope"] == "asset"
    assert caught.value.details["expected"] == "capsule-run"


def test_an_unknown_op_is_refused_before_the_plan(tmp_path):
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.delete", "whatever")
    assert caught.value.code == "operation_unknown"
    assert caught.value.details["ops"]


# -- routing failures --------------------------------------------------------

def test_no_capable_tree_carries_the_available_slot_versions(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one", [("cpu", "1.0.0")])
    record = publish(tmp_path, tree_fp, "capsule-init", {"source": "demo",
                                                         "slot_version": "9.9.9"})
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.pack", record["plan_id"])
    assert caught.value.code == "no_capable_tree"
    assert caught.value.details["available"] == {"cpu": ["1.0.0"]}
    assert caught.value.details["requested"] == "9.9.9"


def test_runtime_without_any_tree_is_no_capable_tree(tmp_path):
    tree_fp = "tf-0123456789abcdef0123456789abcdef"
    record = publish(tmp_path, tree_fp, "capsule-run", {"slots": [{"slot_abi": "cpu"}]})
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.run", record["plan_id"])
    assert caught.value.code == "no_capable_tree"
    assert caught.value.details["available"] == {}


def test_unknown_gateway_is_unreachable_and_lists_known_ones(tmp_path):
    gateway = {"id": "gw-a", "root": True, "peers": [{"id": "gw-b", "address": "http://b"}]}
    with pytest.raises(InstructionError) as caught:
        service(tmp_path, gateway=gateway).issue("capsule.pack", "x/1", target_gateway="gw-z")
    assert caught.value.code == "gateway_unreachable"
    assert caught.value.details["known"] == ["gw-a", "gw-b"]


def test_remote_gateway_needs_a_transport_and_forwards_otherwise(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    gateway = {"id": "gw-a", "root": True, "peers": [{"id": "gw-b", "address": "http://b"}]}
    with pytest.raises(InstructionError) as caught:
        service(tmp_path, gateway=gateway).issue("capsule.pack", plan_id,
                                                 target_gateway="gw-b")
    assert caught.value.code == "gateway_unreachable"

    sent = {}

    class Transport:
        def submit_instruction(self, instruction):
            sent.update(instruction)
            return {"status": "ok", "result": {"capsule_id": "cap-remote"}}

    answer = service(tmp_path, gateway=gateway,
                     remote_fn=lambda target: Transport()).issue(
        "capsule.pack", plan_id, digest, target_gateway="gw-b")
    assert answer["gateway"] == "gw-b"
    assert answer["result"]["capsule_id"] == "cap-remote"
    assert sent["target_gateway"] is None and sent["op"] == "capsule.pack"


def test_gateway_current_is_the_root_gateway(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    answer = service(tmp_path, pack_fn=Recorder()).issue(
        "capsule.pack", plan_id, digest, target_gateway="current")
    assert answer["gateway"] == "current" and answer["tree_fp"] == tree_fp


# -- validation and idempotency ----------------------------------------------

def test_payload_over_the_protocol_limit_is_refused(tmp_path):
    with pytest.raises(InstructionError) as caught:
        service(tmp_path).issue("capsule.pack", "x/1", payload={"blob": "x" * MAX_PAYLOAD_BYTES})
    assert caught.value.code == "instruction_payload_too_large"
    assert caught.value.details["limit"] == MAX_PAYLOAD_BYTES
    assert caught.value.details["size"] > MAX_PAYLOAD_BYTES


def test_same_key_returns_the_same_response_without_executing_again(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    pack = Recorder()
    first = service(tmp_path, pack_fn=pack).issue("capsule.pack", plan_id, digest,
                                                  idempotency_key="key-00000001")
    second = service(tmp_path, pack_fn=pack).issue("capsule.pack", plan_id, digest,
                                                   idempotency_key="key-00000001")
    assert second == first
    assert len(pack.calls) == 1
    record = json.loads((tmp_path / "pool" / "instructions" / "key-00000001.json")
                        .read_text(encoding="utf-8"))
    assert record["response"]["instruction_id"] == first["instruction_id"]
    assert record["request"]["plan_id"] == plan_id


def test_same_key_for_different_content_is_a_conflict(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    service(tmp_path, pack_fn=Recorder()).issue("capsule.pack", plan_id, digest,
                                                idempotency_key="key-00000002")
    with pytest.raises(InstructionError) as caught:
        service(tmp_path, pack_fn=Recorder()).issue("capsule.pack", plan_id, digest,
                                                    payload={"other": True},
                                                    idempotency_key="key-00000002")
    assert caught.value.code == "idempotency_conflict"
    assert caught.value.details["idempotency_key"] == "key-00000002"


def test_idempotency_records_expire_after_twenty_four_hours(tmp_path):
    now = {"value": BASE}
    clock = lambda: now["value"]  # noqa: E731
    tree_fp = install_tree(tmp_path, "7.0.0", "tree-one")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    pack = Recorder()
    first = service(tmp_path, clock=clock, pack_fn=pack).issue(
        "capsule.pack", plan_id, digest, idempotency_key="key-00000003")
    now["value"] = BASE + timedelta(hours=23)
    assert service(tmp_path, clock=clock, pack_fn=pack).issue(
        "capsule.pack", plan_id, digest, idempotency_key="key-00000003") == first
    now["value"] = BASE + timedelta(hours=25)
    expired = service(tmp_path, clock=clock).expire_idempotency()
    assert expired == ["key-00000003"]
    third = service(tmp_path, clock=clock, pack_fn=pack).issue(
        "capsule.pack", plan_id, digest, idempotency_key="key-00000003")
    assert third["instruction_id"] != first["instruction_id"]
    assert len(pack.calls) == 2


def test_handle_wraps_errors_in_the_protocol_envelope(tmp_path):
    answers = service(tmp_path).handle({"op": "capsule.nope", "plan_id": "x/1"})
    assert answers["status"] == "error"
    assert answers["error"]["code"] == "operation_unknown"
    broken = service(tmp_path).handle({"schema": "instruction/9", "op": "capsule.pack"})
    assert broken["error"]["code"] == "instruction_invalid"
    missing = service(tmp_path).handle({"op": "capsule.pack", "plan_id": ""})
    assert missing["error"]["code"] == "plan_not_found"


# -- peer gateway transport (seam 2) ----------------------------------------

class _Transport:
    """One-shot fake: records the forwarded instruction, returns a §4 answer."""

    def __init__(self, answer=None, error=None):
        self.answer = answer if answer is not None else {
            "schema": INSTRUCTION_SCHEMA, "status": "ok", "instruction_id": "ins-1",
            "result": {"capsule_id": "cap-r"}, "result_ref": "capsules/cap-r"}
        self.error = error
        self.sent = []

    def submit_instruction(self, instruction):
        self.sent.append(dict(instruction))
        if self.error is not None:
            raise self.error
        return dict(self.answer)


class _Manager:
    """Minimal RemoteManager: every call is recorded, connect is a no-op."""

    def __init__(self):
        self.calls = []

    def ensure_connection(self, key):
        return {"key": key, "state": "connected"}

    def call(self, key, method, params):
        self.calls.append((key, method, params))
        return {"schema": INSTRUCTION_SCHEMA, "status": "ok", "instruction_id": "ins-m",
                "result": {"capsule_id": "cap-m"}, "result_ref": "capsules/cap-m"}

    def disconnect(self, key):
        return {"key": key}


def peer_gateway():
    return {"id": "gw-a", "root": True,
            "peers": [{"id": "gw-b", "address": "http://b", "connection": "conn-b"}]}


def test_peer_instruction_forwards_issue_and_keeps_the_answer(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "peer-forward")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    transport = _Transport()
    answer = service(tmp_path, gateway=peer_gateway(),
                     remote_fn=lambda target: transport).issue(
        "capsule.pack", plan_id, digest, target_gateway="gw-b")
    assert answer["gateway"] == "gw-b"
    assert answer["instruction_id"] == "ins-1"
    assert answer["result"] == {"capsule_id": "cap-r"}
    sent = transport.sent[0]
    assert sent["op"] == "capsule.pack"
    assert sent["plan_id"] == plan_id
    assert sent["target_gateway"] is None


def test_peer_instruction_uses_the_manager_issue_call(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "peer-manager")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    manager = _Manager()
    answer = service(tmp_path, gateway=peer_gateway(), manager=manager).issue(
        "capsule.pack", plan_id, digest, target_gateway="gw-b")
    assert answer["instruction_id"] == "ins-m"
    assert answer["gateway"] == "gw-b"
    key, method, params = manager.calls[0]
    assert key == "conn-b" and method == "issue_instruction"
    assert params["instruction"]["op"] == "capsule.pack"
    assert params["instruction"]["target_gateway"] is None


def test_peer_instruction_maps_transport_failure_to_gateway_unreachable(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "peer-fail")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    with pytest.raises(InstructionError) as caught:
        service(tmp_path, gateway=peer_gateway(),
                remote_fn=lambda target: _Transport(error=OSError("connection refused"))).issue(
            "capsule.pack", plan_id, digest, target_gateway="gw-b")
    error = caught.value
    assert error.code == "gateway_unreachable"
    assert error.details["target_gateway"] == "gw-b"
    assert "connection refused" in error.message


def test_peer_instruction_rejects_an_unusable_response(tmp_path):
    tree_fp = install_tree(tmp_path, "7.0.0", "peer-broken")
    plan_id, digest = pack_instruction(tmp_path, tree_fp)
    with pytest.raises(InstructionError) as caught:
        service(tmp_path, gateway=peer_gateway(),
                remote_fn=lambda target: _Transport(answer={"status": "weird"})).issue(
            "capsule.pack", plan_id, digest, target_gateway="gw-b")
    assert caught.value.code == "gateway_unreachable"
