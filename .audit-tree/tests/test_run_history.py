import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operon.capsule.receipt import ReceiptError, executor_stream, verify_event
from operon.run_history import RunHistory


def _event(sandbox="sbx-1", state="started"):
    return {
        "origin": "tf-a",
        "executor": "tf-a",
        "executed_by": "tf-a/6f2c",
        "sandbox_id": sandbox,
        "step_id": "s1",
        "state": state,
        "input_sha256": "",
        "output_sha256": "",
        "tree_sha256": "0" * 64,
        "effect": "pure",
    }


def test_append_chains_and_filters_by_sandbox(tmp_path):
    key = Ed25519PrivateKey.generate()
    history = RunHistory(tmp_path)
    first = history.append("run-1", _event("sbx-1"), key)
    history.append("run-1", _event("sbx-2"), key)
    events = history.events("run-1")
    assert [item["seq"] for item in events] == [1, 2]
    assert events[0]["prev_sha256"] == "0" * 64
    assert events[1]["prev_sha256"] == first["sha256"]
    for item in events:
        verify_event(item, key.public_key())
    stream = history.stream("run-1", "sbx-1")
    assert [item["sandbox_id"] for item in stream] == ["sbx-1"]
    assert history.runs() == ["run-1"]


def test_tampered_sha_is_rejected(tmp_path):
    key = Ed25519PrivateKey.generate()
    history = RunHistory(tmp_path)
    history.append("run-1", _event(), key)
    path = history.run_dir("run-1") / "events.log"
    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["state"] = "succeeded"
    lines[0] = json.dumps(record, sort_keys=True, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ReceiptError):
        history.events("run-1")


def test_unknown_key_is_rejected(tmp_path):
    key = Ed25519PrivateKey.generate()
    other = Ed25519PrivateKey.generate()
    history = RunHistory(tmp_path)
    record = history.append("run-1", _event(), key)
    with pytest.raises(ReceiptError):
        verify_event(record, other.public_key())


def test_unknown_sandbox_filters_to_empty(tmp_path):
    key = Ed25519PrivateKey.generate()
    history = RunHistory(tmp_path)
    history.append("run-1", _event("sbx-1"), key)
    assert executor_stream(history.events("run-1"), "sbx-2") == []
