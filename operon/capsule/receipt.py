"""Receipt events for multi-tree execution (design 2.5, D19/D20).

A receipt file is executor-local: only the executing tree opens it. Owner trees
receive signed ``receipt_delta`` messages through the executor's network manager,
verify the executor signature and apply the lines to their own history; they
never read the executor's file.
"""

from __future__ import annotations

import base64
import copy
import json
from pathlib import Path
from typing import Iterable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from operon.assets.canonical import canonical_bytes

SCHEMA = "receipt-event/1"
SIGNED_FIELDS = (
    "v", "seq", "ts", "epoch", "origin", "executor", "node_id", "holder",
    "step_id", "attempt", "state", "input_sha256", "output_sha256",
    "tree_sha256", "effect", "prev_sha256",
)


class ReceiptError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _signed_payload(event: dict) -> bytes:
    body = {key: event.get(key, "") for key in SIGNED_FIELDS}
    body["v"] = event.get("v", 1)
    body["attempt"] = event.get("attempt", 0)
    return canonical_bytes(body)


def _private_key(value) -> Ed25519PrivateKey:
    if isinstance(value, Ed25519PrivateKey):
        return value
    return Ed25519PrivateKey.from_private_bytes(bytes(value))


def _public_key(value) -> Ed25519PublicKey:
    if isinstance(value, Ed25519PublicKey):
        return value
    return Ed25519PublicKey.from_public_bytes(bytes(value))


def sign_event(event: dict, private_key) -> dict:
    """Return a copy of ``event`` with a base64 Ed25519 ``signature``."""
    if "origin" not in event or "executor" not in event:
        raise ReceiptError("receipt_event_invalid", "origin and executor are required")
    out = copy.deepcopy(event)
    out["schema"] = SCHEMA
    out["signature"] = ""
    out["signature"] = base64.b64encode(
        _private_key(private_key).sign(_signed_payload(out))).decode("ascii")
    return out


def verify_event(event: dict, public_key) -> None:
    signature = event.get("signature") or ""
    if not signature:
        raise ReceiptError("receipt_signature_missing", "event has no signature")
    try:
        _public_key(public_key).verify(
            base64.b64decode(signature), _signed_payload(event))
    except (InvalidSignature, ValueError) as error:
        raise ReceiptError("receipt_signature_invalid",
                           "event signature does not verify") from error


def read_executor_receipts(receipt_dir, tree_fp: str) -> list[dict]:
    """Read the local receipt file as its executor; any other tree is refused."""
    path = Path(receipt_dir) / "events.log"
    if not path.is_file():
        return []
    events: list[dict] = []
    expected = 1
    previous_sha = "0" * 64
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            event = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ReceiptError("receipt_truncated",
                               f"line {number} is not valid JSON") from error
        executor = event.get("executor")
        if executor != tree_fp:
            raise ReceiptError(
                "receipt_reader_not_executor",
                f"tree {tree_fp} is not this receipt's executor ({executor})")
        if event.get("seq") != expected:
            raise ReceiptError("receipt_chain_invalid", "receipt is not contiguous")
        if expected > 1 and event.get("prev_sha256") != previous_sha:
            raise ReceiptError("receipt_chain_invalid", "prev_sha256 does not chain")
        events.append(event)
        previous_sha = event.get("sha256") or previous_sha
        expected += 1
    return events


def owner_merge(events: Iterable[dict], origin: str,
                keys: dict[str, object]) -> list[dict]:
    """Apply a signed executor stream: own origin only, signature verified."""
    result = []
    for event in events:
        if event.get("origin") != origin:
            continue
        executor = event.get("executor")
        key = keys.get(executor)
        if key is None:
            raise ReceiptError("receipt_unknown_executor",
                               f"no public key for executor {executor}")
        verify_event(event, key)
        result.append(event)
    return result


def slot_state(tree_fp: str, sandbox_id: str, state: str, *,
               active: int = 0, updated_at: str = "") -> dict:
    return {
        "schema": "slot-state/1",
        "tree_fp": tree_fp,
        "sandbox_id": sandbox_id,
        "state": state,
        "active": int(active),
        "updated_at": updated_at,
    }


def history_record(start: dict, end: dict | None = None) -> dict:
    """Project signed events into the owner's run history record."""
    end = end or start
    return {
        "sandbox_id": start.get("sandbox_id") or start.get("holder") or "",
        "origin": start.get("origin", ""),
        "executor": start.get("executor", ""),
        "node_id": start.get("node_id", ""),
        "started_at": start.get("ts", ""),
        "ended_at": end.get("ts", ""),
        "state": end.get("state", ""),
        "last_seq": int(end.get("seq", 0) or 0),
    }
