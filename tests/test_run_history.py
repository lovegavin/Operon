import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from operonsi.capsule.receipt import ReceiptError, executor_stream, verify_event
from operonsi.run_history import RunHistory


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


def test_append_chains_and_streams_the_run(tmp_path):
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
    assert len(history.stream("run-1")) == 2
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


def test_stream_is_scoped_to_its_own_run(tmp_path):
    key = Ed25519PrivateKey.generate()
    history = RunHistory(tmp_path)
    history.append("run-1", _event("sbx-1"), key)
    assert len(executor_stream(history.events("run-1"))) == 1
    assert executor_stream(history.events("run-2")) == []
