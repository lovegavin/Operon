import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from operonsi.capsule.receipt import (
    ReceiptError, executor_stream, owner_merge, sign_event,
)
from operonsi.pool_link import PoolLinkError, missing_for, prepare, status


def _key():
    key = Ed25519PrivateKey.generate()
    return key, key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def _event(seq, sandbox, key, **overrides):
    event = {
        "v": 1, "seq": seq, "ts": "2026-12-10T00:00:00Z", "epoch": 0,
        "origin": "owner1", "executor": "tree2", "node_id": "",
        "holder": "tree2", "sandbox_id": sandbox, "step_id": "s1",
        "attempt": 1, "state": "succeeded", "executed_by": "tree2",
        "input_sha256": "", "output_sha256": "b" * 64,
        "tree_sha256": "c" * 64, "effect": "pure", "prev_sha256": "0" * 64,
    }
    event.update(overrides)
    return sign_event(event, key)


def test_executor_ships_only_the_owners_sandbox():
    key, _ = _key()
    own = _event(1, "sandbox-a", key)
    other = _event(2, "sandbox-b", key, prev_sha256=own["sha256"], origin="owner2")
    stream = executor_stream([own, other])
    assert [event["origin"] for event in stream] == ["owner1", "owner2"]


def test_owner_drops_other_sandboxes_even_with_valid_signature():
    key, public = _key()
    own = _event(1, "sandbox-a", key)
    other = _event(2, "sandbox-b", key, prev_sha256=own["sha256"], origin="owner2")
    merged = owner_merge([own, other], "owner1", {"tree2": public}, start_seq=0, head_sha256="0" * 64)
    assert [event["origin"] for event in merged] == ["owner1"]


def test_missing_bytes_for_a_pool():
    assert missing_for({"numpy": 10}, {"numpy": 10, "scipy": 20}) == {"scipy": 20}


def test_connected_tree_prepares_a_peer_pool(tmp_path):
    task = prepare(tmp_path, {"scipy": 20}, owner_tree="tree-a")
    assert task["state"] == "queued"
    read = status(tmp_path, task["task_id"])
    assert read["components"] == {"scipy": 20}
    assert read["owner_tree_fp"] == "tree-a"
    assert (tmp_path / "pool" / "logs" / (task["task_id"] + ".log")).is_file()


def test_pool_rejects_empty_prepare(tmp_path):
    with pytest.raises(PoolLinkError) as error:
        prepare(tmp_path, {})
    assert error.value.code == "pool_nothing_missing"
