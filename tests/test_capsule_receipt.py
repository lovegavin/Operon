"""Receipt ledger v1: single chain, capsule_id, run_started/withdrawn writers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operonsi.capsule import receipt
from operonsi.capsule.receipt import ReceiptError


def _event(seq: int, origin: str, prev: str = receipt.ZERO) -> dict:
    return {
        "v": 1, "seq": seq, "ts": "2026-12-11T00:00:00Z", "epoch": 1,
        "origin": origin, "executor": "node-a", "node_id": "a",
        "executed_by": "tester", "holder": "node-a", "step_id": "load",
        "attempt": 1, "state": "succeeded", "input_sha256": "",
        "output_sha256": "", "tree_sha256": "", "effect": "pure",
        "capsule_id": "sbx1_capsule", "prev_sha256": prev,
    }


def test_single_global_chain_across_origins(tmp_path: Path) -> None:
    key = Ed25519PrivateKey.generate()
    public = key.public_key()
    path = tmp_path / "events.log"
    first = receipt.append_event(path, _event(0, "origin-a"), key)
    receipt.append_event(path, _event(0, "origin-b"), key)
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [event["seq"] for event in events] == [1, 2]
    assert events[1]["prev_sha256"] == first["sha256"]
    receipt.verify_chain(events)
    for event in events:
        receipt.verify_event(event, public)

    # An old per-origin chain (seq restarting at 1) is rejected.
    with pytest.raises(ReceiptError) as info:
        receipt.verify_chain([events[0], {**events[1], "seq": 1, "prev_sha256": receipt.ZERO}])
    assert info.value.code == "receipt_chain_invalid"


def test_capsule_id_is_signed(tmp_path: Path) -> None:
    key = Ed25519PrivateKey.generate()
    path = tmp_path / "events.log"
    signed = receipt.append_event(path, _event(0, "origin-a"), key, capsule_id="sbx1_capsule")
    assert signed["capsule_id"] == "sbx1_capsule"
    receipt.verify_event(signed, key.public_key())
    with pytest.raises(ReceiptError) as info:
        receipt.verify_event({**signed, "capsule_id": "sbx1_other"}, key.public_key())
    assert info.value.code == "receipt_signature_invalid"


def test_run_started_withdrawn_and_unknown_state(tmp_path: Path) -> None:
    key = Ed25519PrivateKey.generate()
    path = tmp_path / "events.log"
    started = receipt.run_started(
        origin="owner", executor="node-a", executed_by="tester",
        capsule_id="sbx1_capsule", run_id="run-1")
    first = receipt.append_event(path, started, key)
    failed = {**_event(0, "owner"), "state": "failed", "epoch": 2}
    second = receipt.append_event(path, failed, key)
    withdrawal = receipt.withdrawn(
        origin="owner", executor="node-a", executed_by="tester",
        capsule_id="sbx1_capsule", target_seq=second["seq"], reason="superseded")
    third = receipt.append_event(path, withdrawal, key)
    assert third["target_seq"] == second["seq"] and third["reason"] == "superseded"
    receipt.verify_event(third, key.public_key())

    # An additive state this build does not know is still signed and exported.
    future = {**_event(0, "owner"), "state": "future_state"}
    receipt.append_event(path, future, key)

    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    receipt.verify_chain(events)
    ledger = receipt.reduce_events(events)
    assert ledger["capsule_id"] == "sbx1_capsule"
    assert ledger["run_id"] == "run-1"
    assert ledger["state"] == "failed"
    assert ledger["withdrawn"] == {second["seq"]: "superseded"}
    assert "future_state" in ledger["unknown"]
    exported = receipt.export_receipt(events)
    assert [line["state"] for line in exported][-1] == "future_state"
    assert exported[0]["state"] == "run_started"
