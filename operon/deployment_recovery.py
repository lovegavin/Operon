"""Reconcile an abandoned local deployment with its original sealed receipt."""

from contextlib import contextmanager
from pathlib import Path
import stat
import uuid

from . import command_tasks as tasks
from .accounts import DEPLOY_ASSETS
from .engine.fs import try_file_lease
from .receipts import ReceiptError, ReceiptStore, owner_account, sha256_of


def _file_identity(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise tasks.DeploymentConflict
    if info.st_size != 17:
        raise tasks.DeploymentConflict
    # Byte zero is locked on Windows. Keep the marker id outside that range.
    with path.open("rb") as handle:
        handle.seek(1)
        return handle.read(16).hex()


@contextmanager
def hold_worker(data, task_id, *, create):
    """Hold from before task publication through the last result write."""
    marker = tasks._file(data, task_id).with_suffix(".worker")
    if create:
        # Only the first claim may create the marker, even after a crash.
        try:
            with marker.open("xb") as handle:
                handle.write(b" " + uuid.uuid4().bytes)
        except FileExistsError:
            raise tasks.DeploymentConflict from None
    identity = _file_identity(marker)
    with try_file_lease(marker, create=False) as acquired:
        if acquired and _file_identity(marker) != identity:
            raise tasks.DeploymentConflict
        yield identity if acquired else None
    if acquired:
        final = tasks.read(data, task_id)
        if (final and final.get("state") in tasks.TERMINAL and final.get("worker_file") == identity):
            try:
                claimed = marker.with_suffix(".claimed")
                if _file_identity(marker) == identity and not claimed.exists():
                    marker.rename(claimed)
            except (OSError, tasks.DeploymentConflict):
                pass  # An overlapping Windows probe may still have the marker open.


def matches(task, receipt):
    """Require the sealed, unmodified record of this exact task and approval."""
    plan = task["plan_ref"]
    return (tasks.valid_plan_ref(plan, historical=True) and task.get("command") == DEPLOY_ASSETS
            and task.get("kind") == "asset-plan" and task.get("target") == "local"
            and isinstance(receipt, dict)
            and receipt.get("schema") == "receipt/1"
            and receipt.get("command") == DEPLOY_ASSETS and receipt.get("target") == "local"
            and receipt.get("task_id") == task["task_id"] and receipt.get("request_id") == task["correlation"]
            and receipt.get("plan_id") == plan["plan_id"] and receipt.get("plan_sha256") == plan["content_sha256"]
            and owner_account(receipt) == task["account"]
            and receipt.get("account_created_at") == task["account_created_at"]
            and receipt.get("state") in ("succeeded", "failed")
            and receipt.get("sha256") == sha256_of({k: v for k, v in receipt.items() if k != "sha256"}))


def confirmed(store, receipt, task, *, index=None):
    """Check a deployed plan against both the task and the receipt index."""
    if task is None or task.get("receipt_id") != receipt.get("receipt_id"):
        return False
    try:
        if not matches(task, receipt) or task["state"] != receipt["state"]:
            return False
        rows = index if index is not None else store._read_index()
        related = [row for row in rows if row.get("receipt_id") == receipt["receipt_id"]]
        return len(related) == 1 and all(related[0].get(k) == receipt.get(k)
                                         for k in ("seq", "state", "command", "plan_id"))
    except (OSError, ReceiptError, TypeError, KeyError, ValueError):
        return False


def _sealed_receipt(data, task):
    store = ReceiptStore(data)
    found = None
    try:
        for row in store._read_index():
            if row.get("command") != DEPLOY_ASSETS or row.get("plan_id") != task["plan_ref"]["plan_id"]:
                continue
            receipt = store.get(row.get("receipt_id"))
            if not receipt or receipt.get("task_id") != task["task_id"]:
                continue
            if (found is not None or not matches(task, receipt)
                    or any(row.get(k) != receipt.get(k) for k in ("seq", "receipt_id", "state"))):
                return None
            found = receipt
    except (OSError, ReceiptError, KeyError, TypeError, ValueError):
        return None
    return found


def _finish_lost_task(data, task):
    receipt = _sealed_receipt(data, task)
    if receipt:
        state = receipt["state"]
        error = receipt.get("error")
        finished = receipt["finished_at"]
        receipt_id = receipt["receipt_id"]
    else:
        state = "interrupted"
        error = {"code": "task_interrupted", "message": "Deployment stopped without a confirmed receipt"}
        finished = tasks.now()
        receipt_id = None
    for step in task["steps"]:
        if step.get("status") == "running":
            # A command receipt cannot establish which entry was last written.
            status = state if step.get("key") == "execute" else "interrupted"
            step.update(status=status, finished_at=finished, duration_ms=None)
    tasks.update(data, task["task_id"], state=state, error=error, steps=task["steps"],
                 receipt_id=receipt_id, finished_at=finished, recovered=True)


def recover_deployments(data):
    """Inspect only outstanding workers. Never resubmit or manufacture a receipt."""
    directory = Path(data) / tasks.DIRECTORY
    try:
        if not directory.is_dir() or directory.resolve() != directory:
            return
        markers = list(directory.glob("task1_*.worker"))
    except (OSError, RuntimeError):
        return
    for marker in markers:
        task_id = marker.stem
        if not tasks._ID.fullmatch(task_id):
            continue
        try:
            # A new marker can briefly precede publication of the queued task.
            if not tasks._file(data, task_id).is_file():
                continue
            with hold_worker(data, task_id, create=False) as identity:
                if not identity:
                    continue
                task = tasks.read(data, task_id)
                if (not task or task.get("state") not in ("queued", "running")
                        or task.get("worker_file") != identity):
                    continue
                owner = tasks.DeploymentRequest(task["account"], task["account_created_at"], task["correlation"])
                if owner.task_id == task_id and owner.lookup(data) == task:
                    _finish_lost_task(data, task)
        except (tasks.DeploymentConflict, OSError, ValueError, KeyError, TypeError, AttributeError):
            # A damaged record or concurrent close cannot decide another task's outcome.
            continue
