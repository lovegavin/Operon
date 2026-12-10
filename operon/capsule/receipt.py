"""Receipt events for multi-tree execution (design 2.5, D19/D20).

A receipt file is executor-local: only the executing tree opens it. Owner trees
receive signed ``receipt_delta`` messages through the executor's network manager,
verify the executor signature, check the chain and apply the lines to their own
history; they never read the executor's file.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
from pathlib import Path
from typing import Iterable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from operon.assets.canonical import canonical_bytes

ZERO = "0" * 64
SIGNED_FIELDS = (
    "v", "seq", "ts", "epoch", "origin", "executor", "node_id", "executed_by",
    "holder", "step_id", "attempt", "state", "input_sha256", "output_sha256",
    "tree_sha256", "effect", "prev_sha256",
)


class ReceiptError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _body(event: dict) -> bytes:
    body = {key: event.get(key, "") for key in SIGNED_FIELDS}
    body["v"] = event.get("v", 1)
    body["attempt"] = event.get("attempt", 0)
    body["node_id"] = event.get("node_id", "")
    return canonical_bytes(body)


def _chain_payload(event: dict) -> bytes:
    return _body(event) + str(event.get("prev_sha256", ZERO)).encode()


ALL_FIELDS = SIGNED_FIELDS + ("sha256",)


def _signed_payload(event: dict) -> bytes:
    # RECEIPT-STATE-v1 section 2: the signature covers JCS(line minus signature),
    # including the chain hash. Signing the chain hash means a changed sha256 cannot
    # be replaced without the executor's key.
    return canonical_bytes({key: event.get(key, "") for key in ALL_FIELDS})


def compute_sha256(event: dict) -> str:
    return hashlib.sha256(_chain_payload(event)).hexdigest()


def _private_key(value) -> Ed25519PrivateKey:
    if isinstance(value, Ed25519PrivateKey):
        return value
    return Ed25519PrivateKey.from_private_bytes(bytes(value))


def _public_key(value) -> Ed25519PublicKey:
    if isinstance(value, Ed25519PublicKey):
        return value
    return Ed25519PublicKey.from_public_bytes(bytes(value))


def sign_event(event: dict, private_key) -> dict:
    """Return a copy of ``event`` with chain hash and base64 Ed25519 signature."""
    if "origin" not in event or "executor" not in event:
        raise ReceiptError("receipt_event_invalid", "origin and executor are required")
    if not event.get("executed_by"):
        raise ReceiptError("receipt_event_invalid", "executed_by is required")
    out = {key: event.get(key, "") for key in SIGNED_FIELDS}
    out["v"] = event.get("v", 1)
    out["attempt"] = event.get("attempt", 0)
    out["node_id"] = event.get("node_id", "")
    out["sha256"] = compute_sha256(out)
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


def verify_chain(events: Iterable[dict]) -> list[dict]:
    """Check seq contiguity, prev_sha256 and the recomputed sha256 per origin."""
    heads: dict[str, dict] = {}
    for event in events:
        origin = event.get("origin", "")
        previous = heads.get(origin)
        expected = 1 if previous is None else int(previous.get("seq", 0)) + 1
        if event.get("seq") != expected:
            raise ReceiptError("receipt_chain_invalid", "receipt is not contiguous")
        if expected > 1 and event.get("prev_sha256") != previous.get("sha256"):
            raise ReceiptError("receipt_chain_invalid", "prev_sha256 does not chain")
        if event.get("sha256") and event["sha256"] != compute_sha256(event):
            raise ReceiptError("receipt_chain_invalid", "sha256 does not verify")
        heads[origin] = event
    return list(events)


def read_executor_receipts(receipt_dir, tree_fp: str, *,
                           public_key=None, anchor: dict | None = None) -> list[dict]:
    """Read the local receipt file as its executor; any other tree is refused.

    With ``public_key`` every event must carry a valid signature; with ``anchor``
    the file must cover the anchor head and must not extend past it (truncation or
    replay is refused).
    """
    path = Path(receipt_dir) / "events.log"
    if not path.is_file():
        head = int((anchor or {}).get("head_seq", 0) or 0)
        if head > 0:
            raise ReceiptError("receipt_truncated",
                               "receipt file is missing but the anchor has events")
        return []
    events: list[dict] = []
    expected = 1
    previous_sha = ZERO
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
        if not event.get("signature"):
            raise ReceiptError("receipt_signature_missing",
                               f"line {number} is unsigned")
        if public_key is not None:
            verify_event(event, public_key)
        if event.get("seq") != expected:
            raise ReceiptError("receipt_chain_invalid", "receipt is not contiguous")
        if expected > 1 and event.get("prev_sha256") != previous_sha:
            raise ReceiptError("receipt_chain_invalid", "prev_sha256 does not chain")
        if event.get("sha256") and event["sha256"] != compute_sha256(event):
            raise ReceiptError("receipt_chain_invalid", "sha256 does not verify")
        events.append(event)
        previous_sha = event.get("sha256") or previous_sha
        expected += 1
    if anchor is not None:
        head = int(anchor.get("head_seq", 0) or 0)
        if (events[-1].get("seq") if events else 0) != head:
            raise ReceiptError("receipt_truncated",
                               "receipt does not match the anchor head")
        epoch = anchor.get("epoch")
        if epoch is not None and (events[-1].get("epoch") if events else None) != epoch:
            raise ReceiptError("receipt_epoch_conflict",
                               "receipt epoch does not match the anchor")
    return events


def executor_stream(events: Iterable[dict]) -> list[dict]:
    """A copy of one run's events, ready to send to its owner.

    The spec keeps one receipt file per ``run_id`` under ``data/history/runs``; the
    executor ships the lines of that run only, so no per-line sandbox marker is
    needed (and none may be added: the frozen line schema has no such field).
    """
    return [dict(event) for event in events]


def verify_delta(events: list[dict], start_seq: int = 0,
                 head_sha256: str = ZERO) -> None:
    """Verify a filtered executor delta without requiring seq to start at 1.

    A delta carries only the lines of one sandbox, so global contiguity does not
    apply; the lines must still chain to the owner's last known head and be
    contiguous among themselves.
    """
    previous = head_sha256
    previous_seq = int(start_seq)
    first = True
    for event in events:
        seq = int(event.get("seq") or 0)
        if first:
            if seq <= previous_seq:
                raise ReceiptError("receipt_chain_invalid", "delta starts before the head")
        elif seq <= previous_seq:
            raise ReceiptError("receipt_chain_invalid", "delta sequence is not increasing")
        if event.get("prev_sha256") != previous:
            raise ReceiptError("receipt_chain_invalid", "delta does not chain")
        if event.get("sha256") and event["sha256"] != compute_sha256(event):
            raise ReceiptError("receipt_chain_invalid", "sha256 does not verify")
        previous = event.get("sha256") or previous
        previous_seq = seq
        first = False


def owner_merge(events: Iterable[dict], origin: str,
                keys: dict[str, object],
                start_seq: int = 0, head_sha256: str = ZERO) -> list[dict]:
    """Apply a signed executor stream: own origin only.

    Signature is verified per line; the filtered lines must chain to the owner's
    stored head. Events for another origin are dropped even when validly signed.
    ``sandbox_id`` is accepted only for API compatibility and is not part of the
    frozen line schema.
    """
    accepted = []
    for event in events:
        if event.get("origin") != origin:
            continue
        executor = event.get("executor")
        key = keys.get(executor)
        if key is None:
            raise ReceiptError("receipt_unknown_executor",
                               f"no public key for executor {executor}")
        verify_event(event, key)
        accepted.append(event)
    verify_delta(accepted, start_seq, head_sha256)
    return accepted


def history_record(start: dict, end: dict | None = None) -> dict:
    """Project signed events into the owner's run history record."""
    end = end or start
    return {
        "sandbox_id": start.get("run_id") or start.get("holder") or "",
        "origin": start.get("origin", ""),
        "executor": start.get("executor", ""),
        "node_id": start.get("node_id", ""),
        "started_at": start.get("ts", ""),
        "ended_at": end.get("ts", ""),
        "state": end.get("state", ""),
        "last_seq": int(end.get("seq", 0) or 0),
    }
