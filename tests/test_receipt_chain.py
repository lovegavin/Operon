import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from operon.capsule.receipt import (
    ReceiptError,
    history_record,
    owner_merge,
    read_executor_receipts,
    sign_event,
    slot_state,
    verify_event,
)

ORIGIN = "owner0000001"
EXECUTOR = "executor0002"
NODE = "node-a"


def _keys():
    owner = Ed25519PrivateKey.generate()
    executor = Ed25519PrivateKey.generate()
    public = lambda key: key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return owner, executor, public(owner), public(executor)


def _event(**overrides):
    event = {
        "v": 1, "seq": 1, "ts": "2026-12-10T00:00:00Z", "epoch": 0,
        "origin": ORIGIN, "executor": EXECUTOR, "node_id": NODE,
        "holder": EXECUTOR, "step_id": "s1", "attempt": 1, "state": "succeeded",
        "input_sha256": "", "output_sha256": "b" * 64, "tree_sha256": "c" * 64,
        "effect": "pure", "executed_by": EXECUTOR, "prev_sha256": "0" * 64,
    }
    event.update(overrides)
    return event


def test_executor_signs_and_owner_verifies():
    _, executor, _, public = _keys()
    signed = sign_event(_event(), executor)
    verify_event(signed, public)
    assert signed["signature"]


def test_tampered_event_fails_closed():
    _, executor, _, public = _keys()
    signed = sign_event(_event(), executor)
    signed["state"] = "failed"
    with pytest.raises(ReceiptError) as bad:
        verify_event(signed, public)
    assert bad.value.code == "receipt_signature_invalid"


def test_only_the_executor_reads_its_receipt_file(tmp_path):
    _, executor, _, _ = _keys()
    signed = sign_event(_event(), executor)
    (tmp_path / "events.log").write_text(json.dumps(signed) + "\n", encoding="utf-8")
    assert [event["seq"] for event in read_executor_receipts(tmp_path, EXECUTOR)] == [1]
    with pytest.raises(ReceiptError) as refused:
        read_executor_receipts(tmp_path, "someone-else")
    assert refused.value.code == "receipt_reader_not_executor"


def test_owner_merges_signed_stream_and_ignores_foreign_origin():
    owner, executor, owner_pub, exec_pub = _keys()
    keys = {EXECUTOR: exec_pub}
    good = sign_event(_event(seq=1), executor)
    foreign = sign_event(_event(seq=2, origin="someoneelse", executor="x", executed_by="x"), executor)
    assert [event["seq"] for event in owner_merge([good, foreign], ORIGIN, keys)] == [1]


def test_unknown_executor_fails_closed():
    _, executor, _, _ = _keys()
    unknown = sign_event(_event(executor="unknown", executed_by="unknown"), executor)
    with pytest.raises(ReceiptError) as error:
        owner_merge([unknown], ORIGIN, {})
    assert error.value.code == "receipt_unknown_executor"


def test_slot_state_and_history_record_fields():
    state = slot_state(EXECUTOR, "sandbox-1", "busy", active=1,
                       updated_at="2026-12-10T00:00:01Z")
    assert state["tree_fp"] == EXECUTOR and state["active"] == 1
    start = sign_event(_event(seq=1, ts="2026-12-10T00:00:00Z", state="run_started"), _keys()[1])
    end = sign_event(_event(seq=9, ts="2026-12-10T00:10:00Z", state="run_completed"), _keys()[1])
    record = history_record(start, end)
    assert record["origin"] == ORIGIN and record["executor"] == EXECUTOR
    assert record["node_id"] == NODE and record["last_seq"] == 9
    assert record["started_at"] < record["ended_at"]
