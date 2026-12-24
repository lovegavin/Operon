"""Process ownership for local mailbox execution. Recovery never calls a handler."""

from contextlib import contextmanager
import hashlib
import json
import os
import re
import stat
from pathlib import Path

from .engine.fs import try_file_lease
from .mailbox import (ENVELOPE_VERSION, Mailbox, MailboxError, _canonical_bytes,
                      _check_actor, _check_name, _plan_id_from_name)
from .receipts import ReceiptError, new_receipt_id, sha256_of


def _require(condition):
    if not condition:
        raise MailboxError("claim_conflict", "Cannot confirm the original mailbox command")


def _identity(path, *, directory=False):
    info = path.lstat()
    _require(not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))
    if directory:
        _require(stat.S_ISDIR(info.st_mode))
    else:
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    _require(info.st_ino and path.resolve(strict=True) == Path(os.path.abspath(path)))
    return [info.st_dev, info.st_ino]


def _name(module, version, name):
    return sha256_of([module, version, name]) + ".worker"


def _root_identity(data):
    identity = data / "root_id"
    if not os.path.lexists(identity):
        return None
    _identity(identity)
    return hashlib.sha256(identity.read_bytes()).hexdigest()


def marker_for(box, module, version, name):
    return box.root / ".workers" / _name(module, version, name)


def _read(marker):
    identity = _identity(marker)
    with marker.open("rb") as stream:
        stream.seek(1)  # Windows locks byte zero.
        raw = stream.read(4097)
    _require(len(raw) <= 4096)
    worker = json.loads(raw)
    _require(isinstance(worker, dict) and worker["file"] == identity)
    checksum = worker.pop("checksum")
    _require(checksum == sha256_of(worker))
    _require(marker.name == _name(worker["module"], worker["version"], worker["name"]))
    _require(re.fullmatch("rcp1_[0-9a-f]{32}", worker["receipt_id"]))
    return worker


def _envelope(box, path, worker):
    _require(worker["data"] == _identity(box.data_root, directory=True))
    if worker["root_id"] is not None:
        _require(worker["root_id"] == _root_identity(box.data_root))
    _require(worker["directory"] == _identity(path.parent.parent, directory=True))
    _require(worker["entry"] == _identity(path))
    _require(worker["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest())
    item = box._read_envelope(path)
    # A case-insensitive filesystem can enumerate an older spelling of a
    # module directory. Check its identity before accepting the stored spelling.
    version = _check_name(item["module_version"], "version")
    module = _check_name(item["module"], "module")
    if (module, version) != (worker["module"], worker["version"]):
        declared = box.root / module / version
        _require(declared == path.parent.parent and _identity(declared, directory=True) == worker["directory"])
    _require(item["envelope_version"] == ENVELOPE_VERSION and path.name == worker["name"]
             and item["plan_id"] == _plan_id_from_name(path.name)
             and item["payload_sha256"] == hashlib.sha256(_canonical_bytes(item["payload"])).hexdigest())
    _check_actor(item["actor"])
    return item


def verify_running(box, path, worker, envelope):
    marker = marker_for(box, worker["module"], worker["version"], worker["name"])
    _require(_read(marker) == worker and _envelope(box, path, worker) == envelope)


def _forget(marker, worker):
    # The lease must be closed before unlinking on Windows. Another scan can
    # complete the cleanup if a concurrent probe still has an open handle.
    try:
        if _read(marker) == worker:
            marker.unlink()
    except (OSError, ValueError, KeyError, TypeError, MailboxError, RuntimeError):
        pass


@contextmanager
def hold_claim(box, source, module, version):
    """Reserve a receipt before the inbox rename. Hold until receipt and done are durable."""
    directory = box._ensure_dir(box.root / ".workers")
    _identity(directory, directory=True)
    marker = marker_for(box, module, version, source.name)
    # The claim lock excludes another claimant. Reserve exclusively, so a
    # conflicting record cannot be truncated even after a failed probe.
    with marker.open("xb") as stream:
        stream.write(b" ")
    with try_file_lease(marker, create=False) as held:
        _require(held)
        worker = {
            "module": module, "version": version, "name": source.name,
            "receipt_id": new_receipt_id(), "file": _identity(marker),
            "data": _identity(box.data_root, directory=True), "root_id": _root_identity(box.data_root),
            "directory": _identity(source.parent.parent, directory=True),
            "entry": _identity(source), "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
        _envelope(box, source, worker)
        with marker.open("r+b") as stream:
            stream.seek(1)
            stream.write(_canonical_bytes(dict(worker, checksum=sha256_of(worker))))
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())
        yield worker
    done = source.parent.parent / "done" / source.name
    try:
        if _identity(done) == worker["entry"]:
            _forget(marker, worker)
    except (OSError, MailboxError, RuntimeError):
        pass


def confirmed_receipt(store, worker, item):
    receipt_id = worker["receipt_id"]
    rows = [r for r in store._read_index()
            if r.get("receipt_id") == receipt_id or r.get("plan_id") == item["plan_id"]]
    receipt = store.get(receipt_id)
    if receipt is None:
        _require(not rows)
        return None
    _require(rows == [store._index_row(receipt)])
    _require(receipt["receipt_id"] == receipt_id and receipt["schema"] == "receipt/1"
             and receipt["plan_id"] == item["plan_id"] and receipt["plan_sha256"] == item["payload_sha256"]
             and receipt["command"] == item["plan_type"] and receipt["target"] == "local"
             and receipt["actor"] == item["actor"] and receipt["origin"] == item["origin"]
             and receipt["executor"]["account"] == item["actor"]["account"]
             and receipt.get("account_created_at") == item.get("account_created_at")
             and receipt["state"] in ("succeeded", "failed", "interrupted")
             and receipt["sha256"] == sha256_of({k: v for k, v in receipt.items() if k != "sha256"}))
    return receipt


def _recover(box, marker):
    _identity(marker)
    with try_file_lease(marker, create=False) as held:
        if not held:
            return
        worker = _read(marker)
        module = _check_name(worker["module"], "module")
        version = _check_name(worker["version"], "version")
        name = worker["name"]
        plan_id = _check_name(_plan_id_from_name(name), "plan_id")
        base = box.root / module / version
        _require(_identity(base, directory=True) == worker["directory"])
        candidates = []
        for state in ("inbox", "running", "done"):
            directory = base / state
            if os.path.lexists(directory):
                _identity(directory, directory=True)
                candidates.extend(directory / n for n in box._entry_names(directory)
                                  if _plan_id_from_name(n) == plan_id)
        _require(len(candidates) == 1 and candidates[0].name == name)
        path = candidates[0]
        item = _envelope(box, path, worker)
        if path.parent.name != "inbox":
            sealed = confirmed_receipt(box.receipts_store, worker, item)
            if path.parent.name == "done":
                _require(sealed)
            elif sealed:
                with box._mutation():
                    verify_running(box, path, worker, item)
                    box._archive(module, version, name)
            else:
                detail = {"status": "interrupted", "code": "command_interrupted",
                          "message": "The executor stopped before confirming the result. Check current state."}
                box.finish(module, version, item, status="interrupted", detail=detail, worker=worker)
    _forget(marker, worker)


def recover_mailbox(data):
    """Settle abandoned commands only. Unmarked or inconsistent entries stay untouched."""
    box = Mailbox(data)
    directory = box.root / ".workers"
    try:
        box.receipts_store.recover_publication()
        if not directory.is_dir():
            return
        _identity(directory, directory=True)
        markers = list(directory.glob("*.worker"))
    except (OSError, ReceiptError, MailboxError, RuntimeError):
        return
    for marker in markers:
        try:
            # A new CLI or HTTP request must never return the old command's receipt ID.
            with box.receipts_store.capture_ids():
                _recover(box, marker)
        except (OSError, MailboxError, ValueError, RuntimeError, KeyError, AttributeError, TypeError):
            continue
