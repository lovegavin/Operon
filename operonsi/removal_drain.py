"""Offline draining of accepted work before removal under docs/protocol/identity.md."""
from __future__ import annotations

from contextlib import nullcontext
import os
from pathlib import Path

from . import analysis, analysis_queue, command_tasks
from .accounts import Accounts, AccountsError
from .bytecode import io_path
from .deployment_recovery import recover_deployments
from .engine.fs import try_file_lease
from .mailbox import Mailbox, MailboxError
from .mailbox_recovery import recover_mailbox
from .removal_payload import checked
from .root_state import read_data_root_id


def _entries(directory):
    try:
        checked(directory, directory=True)
    except FileNotFoundError:
        return []
    return [directory / name for name in os.listdir(io_path(directory))]


def _lease(path):
    try:
        checked(path)
    except FileNotFoundError:
        return nullcontext(True)
    return try_file_lease(path, create=False)


def _idle(path):
    with _lease(path) as free:
        if not free:
            raise BlockingIOError("A local worker is still running")


def _commands(data, *, final):
    box = Mailbox(data)
    for marker in _entries(box.root / ".workers"):
        if marker.suffix == ".worker":
            _idle(marker)
            if final:
                raise ValueError("Unresolved mailbox worker")
    if final and (box.list_all("running") or box.list_all("inbox")):
        raise ValueError("Unresolved mailbox command")
    for path in _entries(data / command_tasks.DIRECTORY):
        if path.suffix == ".worker":
            _idle(path)
            if final:
                raise ValueError("Unresolved deployment worker")
        elif final and path.suffix == ".json" and command_tasks._ID.fullmatch(path.stem):
            checked(path)
            row = command_tasks.read(data, path.stem, strict_io=True)
            if not row or row.get("state") not in command_tasks.TERMINAL:
                raise ValueError("Unresolved local command")


def _terminal(base, request):
    capsule = analysis._id(analysis._CAPSULE, request["capsule_id"])
    run = analysis._id(analysis._RUN, request["run_id"])
    result = base / "capsules" / capsule / "runs" / (run + ".json")
    analysis._local_paths(result.parent.parent.parent, result.parent.parent, result.parent, result)
    checked(result)
    document = analysis._read(result)
    row = document["record"]
    if (row["run_id"] != run or row["capsule_id"] != capsule or row["status"] not in ("succeeded", "failed")
            or analysis._id(analysis._REVISION, row["revision"]) != request.get("revision", row["revision"])
            or document != {"record": row, "sha256": analysis._digest(row)}):
        raise ValueError("Unconfirmed local result")


def _bindings(base, queued, claims):
    # The pending index is transient. The two permanent indexes must agree
    # with the request records, even if a crash has lost the pending entry.
    for path in _entries(base / "queue"):
        if path.suffix == ".json" and analysis._RUN.fullmatch(path.stem):
            if queued.pop(path.stem, None) != analysis._read(path):
                raise ValueError("Unconfirmed background request")
    if queued:
        raise ValueError("Missing background request index")
    for path in _entries(base / "sync"):
        if not analysis._RUN.fullmatch(path.name):
            continue
        item = analysis._read(path)
        digest = item.pop("sha256")
        claim = claims.pop(path.name, None)
        if (item["owner"] != base.name or item["run_id"] != path.name
                or item["request"] != claim or digest != analysis._digest(item)
                or (claim and claim["capsule_id"] != item["capsule_id"])):
            raise ValueError("Invalid synchronous execution identity")
        _terminal(base, item)
    # Older named runs predate the synchronous index.
    for claim in claims.values():
        _terminal(base, claim)


def _retired_scope(base, document):
    data, owner = base.parent.parent, base.name
    root_id = read_data_root_id(data, root=data.parent)
    if not root_id or not analysis._REVISION.fullmatch(owner):
        raise ValueError("Unconfirmed queue owner")
    # A scheduled installation always uses its own workspace/data.
    scope = analysis._digest([os.path.normcase(str(data)), root_id, owner])
    accounts = document["accounts"]
    if any(analysis._digest([name, row["created_at"]]) == owner for name, row in accounts.items()):
        raise ValueError("Current account still has pending work")
    retired = document.get("retired_queues", {})
    if owner in retired:
        if retired[owner] != scope:
            raise ValueError("Retired queue belongs to another root")
        return scope
    # Older stores recorded only the last retirement time for a hashed name.
    # Only a known name and exactly that creation identity can establish it.
    for name in accounts:
        key, moment = Accounts._retired_at(document, name)
        if moment and analysis._digest([name, document["retired_created_at"][key]]) == owner:
            return scope
    raise ValueError("Unknown queue owner")


def _cancel_retired(base, pending):
    document = Accounts._read_accounts(base.parent.parent / "accounts/accounts.json")
    scope = _retired_scope(base, document)
    for index in pending:
        key = analysis._id(analysis._REVISION, index.name)
        job = base / "requests" / key
        checked(job, directory=True)
        with analysis._worker_lease(job, create=False) as held:
            if not held:
                raise BlockingIOError("Retired request is still active")
            entry = analysis_queue._ticket(job / "queue.json", base.name)
            run = entry["run_id"]
            digest = analysis._digest(entry)
            action = job / "action.json"
            result = base / "capsules" / entry["capsule_id"] / "runs" / (run + ".json")
            if (entry.get("checkpoint_scope") != scope or analysis._read(index) != {"key": key}
                    or analysis._read(base / "queue" / (run + ".json")) != {"key": key, "sha256": digest}
                    or {p.name for p in _entries(job)} - {"worker.lock", "queue.json", "action.json"}
                    or os.path.lexists(base / "cache" / run) or os.path.lexists(base / "sync" / run)
                    or (os.path.lexists(action) and analysis_queue._action(job, entry) != "cancel")
                    or (os.path.lexists(result) and not os.path.lexists(action))):
                raise ValueError("Cannot prove retired work never started")
            checked(result.parent.parent / "plan.json")
            # Publish immutable service records only. Never resolve a retired
            # personal directory via its username or execute the old capsule.
            analysis._publish(action, {"action": "cancel", "sha256": digest})
            analysis._publish(result, analysis_queue._cancelled(entry))
            index.unlink()


def _account_work(base, *, final):
    # Include retired account incarnations. A new account with the same name
    # cannot collect, resume or silently discard the old creation's requests.
    checked(base, directory=True)
    for marker in _entries(base / "running"):
        if marker.suffix == ".lock":
            _idle(marker)
        elif final:
            raise ValueError("Unresolved local execution")
    if final and (pending := _entries(base / "pending")):
        _cancel_retired(base, pending)
    queued, claims = {}, {}
    for job in _entries(base / "requests"):
        checked(job, directory=True)
        _idle(job / "worker.lock")
        if not final:
            continue
        names = {path.name for path in _entries(job)}
        if "queue.json" in names:
            entry = analysis_queue._ticket(job / "queue.json", base.name)
            analysis_queue._action(job, entry)
            run = entry["run_id"]
            if "claim.json" in names or run in queued:
                raise ValueError("Conflicting execution identities")
            queued[run] = {"key": entry["key"], "sha256": analysis._digest(entry)}
            _terminal(base, entry)
        elif "action.json" in names or "cancel.json" in names:
            raise ValueError("Unresolved execution claim")
        elif "claim.json" in names:
            claim = analysis._read(job / "claim.json")
            run = analysis._id(analysis._RUN, claim["run_id"])
            key = analysis._id(analysis._REVISION, job.name)
            signature = analysis._id(analysis._REVISION, claim["signature"])
            expected = analysis._request_claim(key, signature, claim["capsule_id"], run, claim.get("resume"),
                                               retain_forms=claim.get("retain_forms", False))
            if claim != expected or run in claims:
                raise ValueError("Invalid synchronous execution claim")
            claims[run] = claim
    if final:
        _bindings(base, queued, claims)


def _inspect(data, *, final):
    queue = data / "analysis-queue"
    if os.path.lexists(queue):
        checked(queue, directory=True)
    with _lease(queue / "worker.lock") as free:
        if not free:
            raise BlockingIOError("Analysis dispatch still active")
        _commands(data, final=final)
        for directory in _entries(data / "analysis"):
            _account_work(directory, final=final)


def drain(root: Path) -> bool:
    """The caller holds the service lease and has validated the installation tree."""
    try:
        if not root.is_absolute() or root.resolve(strict=True) != root:
            return False
        data = root / "data"
        checked(data, directory=True)
        _inspect(data, final=False)
        if os.path.lexists(data / "mailbox"):
            recover_mailbox(data)
        if os.path.lexists(data / command_tasks.DIRECTORY):
            recover_deployments(data)
        if _entries(data / "analysis"):
            accounts = Accounts(data, root / "secrets", execution_root=root)
            while analysis_queue.work_once(accounts):
                pass
        # The dispatcher also returns False on busy leases, skipped damaged
        # entries and disconnected owners. Verify under a fresh exclusive lease.
        _inspect(data, final=True)
        return True
    except (OSError, ValueError, LookupError, TypeError, RuntimeError, AttributeError, OverflowError,
            AccountsError, MailboxError, analysis.AnalysisError):
        return False
