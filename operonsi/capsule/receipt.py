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

from operonsi.assets.canonical import canonical_bytes

ZERO = "0" * 64
SIGNED_FIELDS = (
    "v", "seq", "ts", "epoch", "origin", "executor", "node_id", "executed_by",
    "holder", "step_id", "attempt", "state", "input_sha256", "output_sha256",
    "tree_sha256", "effect", "capsule_id", "prev_sha256",
)

# v1 additive states: unknown states are ignored by the reducer and preserved by
# the exporter, so a newer writer never breaks an older owner.
KNOWN_STATES = ("run_started", "succeeded", "failed", "cancelled", "withdrawn")


class ReceiptError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _body(event: dict) -> bytes:
    body = {key: event.get(key, "") for key in SIGNED_FIELDS}
    body["v"] = event.get("v", 1)
    body["attempt"] = event.get("attempt", 0)
    body["node_id"] = event.get("node_id", "")
    body["capsule_id"] = event.get("capsule_id", "")
    # Signature-covered additive fields (only present on withdraw events).
    for key in ("target_seq", "reason"):
        if key in event:
            body[key] = event[key]
    return canonical_bytes(body)


def _chain_payload(event: dict) -> bytes:
    return _body(event) + str(event.get("prev_sha256", ZERO)).encode()


ALL_FIELDS = SIGNED_FIELDS + ("sha256",)


ADDITIVE_FIELDS = ("run_id", "target_seq", "reason")


def _signed_payload(event: dict) -> bytes:
    # RECEIPT-STATE-v1 section 2: the signature covers JCS(line minus signature),
    # including the chain hash. Signing the chain hash means a changed sha256 cannot
    # be replaced without the executor's key. Additive v1 fields (withdraw target
    # and reason) are covered when present so they cannot be rewritten either.
    payload = {key: event.get(key, "") for key in ALL_FIELDS}
    for key in ADDITIVE_FIELDS:
        if key in event:
            payload[key] = event[key]
    return canonical_bytes(payload)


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
    for key in ADDITIVE_FIELDS:
        if key in event:
            out[key] = event[key]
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
    """Check the single receipt ledger: global seq, prev_sha256 and sha256."""
    events = list(events)
    expected = 1
    previous_sha = ZERO
    for event in events:
        if event.get("seq") != expected:
            raise ReceiptError("receipt_chain_invalid", "receipt is not contiguous")
        if expected > 1 and event.get("prev_sha256") != previous_sha:
            raise ReceiptError("receipt_chain_invalid", "prev_sha256 does not chain")
        if event.get("sha256") and event["sha256"] != compute_sha256(event):
            raise ReceiptError("receipt_chain_invalid", "sha256 does not verify")
        previous_sha = event.get("sha256") or previous_sha
        expected += 1
    return events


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
    for event in events:
        if int(event.get("seq") or 0) != previous_seq + 1:
            raise ReceiptError("receipt_chain_invalid",
                               "delta is not contiguous after the owner cursor")
        if event.get("prev_sha256") != previous:
            raise ReceiptError("receipt_chain_invalid", "delta does not chain")
        digest = event.get("sha256")
        if not digest or digest != compute_sha256(event):
            raise ReceiptError("receipt_chain_invalid", "delta line has no verifiable sha256")
        previous = digest
        previous_seq = int(event.get("seq") or 0)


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


# ---------------------------------------------------------------------------
# v1 writers and reducer (additive; unknown events stay exportable)


def _event(*, state: str, origin: str, executor: str, executed_by: str,
           capsule_id: str = "", node_id: str = "", holder: str = "",
           step_id: str = "", epoch: int = 0, effect: str = "pure",
           input_sha256: str = "", output_sha256: str = "",
           tree_sha256: str = "", attempt: int = 1, ts: str | None = None,
           **extra) -> dict:
    import time

    event = {
        "v": 1, "seq": 0, "ts": ts or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "epoch": int(epoch), "origin": origin, "executor": executor,
        "node_id": node_id, "executed_by": executed_by, "holder": holder or executor,
        "step_id": step_id, "attempt": int(attempt), "state": state,
        "input_sha256": input_sha256, "output_sha256": output_sha256,
        "tree_sha256": tree_sha256, "effect": effect, "capsule_id": capsule_id,
        "prev_sha256": ZERO,
    }
    for key, value in extra.items():
        if value is not None:
            event[key] = value
    return event


def run_started(*, origin: str, executor: str, executed_by: str, capsule_id: str,
                run_id: str = "", **kwargs) -> dict:
    """The writer the executor uses to open a run's ledger (state ``run_started``)."""
    return _event(state="run_started", origin=origin, executor=executor,
                  executed_by=executed_by, capsule_id=capsule_id,
                  run_id=run_id, **kwargs)


def succeeded(*, origin: str, executor: str, executed_by: str, capsule_id: str,
              run_id: str = "", **kwargs) -> dict:
    """Close a run's ledger after success (paired with :func:`run_started`)."""
    return _event(state="succeeded", origin=origin, executor=executor,
                  executed_by=executed_by, capsule_id=capsule_id,
                  run_id=run_id, **kwargs)


def failed(*, origin: str, executor: str, executed_by: str, capsule_id: str,
           run_id: str = "", **kwargs) -> dict:
    """Close a run's ledger after a failure (paired with :func:`run_started`)."""
    return _event(state="failed", origin=origin, executor=executor,
                  executed_by=executed_by, capsule_id=capsule_id,
                  run_id=run_id, **kwargs)


def interrupted(*, origin: str, executor: str, executed_by: str, capsule_id: str,
                run_id: str = "", **kwargs) -> dict:
    """Mark a run whose executor disappeared as interrupted (resumable)."""
    return _event(state="interrupted", origin=origin, executor=executor,
                  executed_by=executed_by, capsule_id=capsule_id,
                  run_id=run_id, **kwargs)


def withdrawn(*, origin: str, executor: str, executed_by: str, capsule_id: str,
              target_seq: int, reason: str, **kwargs) -> dict:
    """Withdraw an earlier line by target seq (additive alongside failed/cancelled)."""
    if int(target_seq) < 1:
        raise ReceiptError("receipt_event_invalid", "target_seq must be positive")
    return _event(state="withdrawn", origin=origin, executor=executor,
                  executed_by=executed_by, capsule_id=capsule_id,
                  target_seq=int(target_seq), reason=str(reason), **kwargs)


def append_event(path, event: dict, private_key, *, capsule_id: str = "") -> dict:
    """Append one event with the ledger's next seq/prev and a real signature."""
    from pathlib import Path as _Path

    target = _Path(path)
    existing = []
    if target.is_file():
        for raw in target.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                existing.append(json.loads(raw))
    verify_chain(existing)
    record = dict(event)
    record["seq"] = len(existing) + 1
    record["prev_sha256"] = (existing[-1].get("sha256") or ZERO) if existing else ZERO
    if capsule_id:
        record.setdefault("capsule_id", capsule_id)
    signed = sign_event(record, private_key)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(signed, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
    return signed


def reduce_events(events: Iterable[dict]) -> dict:
    """Fold a v1 ledger into its state; unknown events are ignored, not dropped."""
    ledger = {
        "capsule_id": "", "run_id": "", "state": "", "last_seq": 0,
        "started": None, "ended": None, "withdrawn": {}, "unknown": [], "events": 0,
    }
    events = list(events)
    for event in events:
        ledger["events"] += 1
        ledger["last_seq"] = max(ledger["last_seq"], int(event.get("seq") or 0))
        ledger["capsule_id"] = ledger["capsule_id"] or str(event.get("capsule_id") or "")
        ledger["run_id"] = ledger["run_id"] or str(event.get("run_id") or "")
        state = str(event.get("state") or "")
        if state == "run_started":
            ledger["started"] = event
            if ledger["state"] in ("", "run_started"):
                ledger["state"] = "running"
        elif state == "withdrawn":
            target = int(event.get("target_seq") or 0)
            if target:
                ledger["withdrawn"][target] = str(event.get("reason") or "")
        elif state in ("succeeded", "failed", "cancelled"):
            ledger["state"] = state
            ledger["ended"] = event
        elif state not in KNOWN_STATES:
            ledger["unknown"].append(state)
    return ledger


def export_receipt(events: Iterable[dict]) -> list[dict]:
    """Export every line verbatim, including states this build does not know."""
    return [copy.deepcopy(dict(event)) for event in events]
