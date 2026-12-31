"""Account-scoped removal notices. See docs/protocol/identity.md."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re

from . import mail_notifications, personal_mail
from .accounts import Accounts, AccountsError
from .analysis import AnalysisError, Workspace, _create, _read
from .analysis_files import _lstat, _pinned_directory, _regular
from .paths import data_dir, secrets_dir


def _text(deadline, cancelled):
    date = datetime.fromtimestamp(deadline, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    if cancelled:
        return (f"根卸载已取消 | Removal cancelled · {date}",
                f"原定于 {date} 的根卸载已取消。此计划不会删除你的账户或工作区数据。\n\n"
                f"Removal scheduled for {date} has been cancelled. "
                "This plan will not delete your account or workspace data.")
    return (f"根卸载通知 | Scheduled removal · {date}",
            f"本 OperonSI 根将于 {date} 起停止接收新任务并准备卸载。"
            "卸载会永久删除本根的账户、个人和共享工作区、邮件、运行记录及结果。"
            "请在截止时间前将需要保留的文件和结果下载到本地。\n\n"
            f"From {date}, this OperonSI root will stop accepting new work and prepare for removal. "
            "Removal permanently deletes accounts, personal and shared workspaces, mail, run records "
            "and results on this root. Download your files and results before the deadline.")


def _receipt(directory, name):
    folder, fd, verify = directory
    verify()
    try:
        if not _regular(_lstat(folder / name, fd)):
            raise ValueError
    except FileNotFoundError:
        return None
    return _read(folder / name)


def _deliver(ws, event, deadline, subject, body):
    # Keep acknowledgements outside the mailbox. Moving or deleting a read notice
    # must not cause a repeat delivery. Both locks and receipts belong to one creation.
    storage = ws.storage
    state = storage.state
    with _pinned_directory(ws.data, state.relative_to(ws.data).parts, create=True,
                           protected=(secrets_dir(ws.root), ws.root / "secrets")) as directory:
        try:
            if not _regular(_lstat(storage.lock.path, directory[1])):
                raise ValueError
        except FileNotFoundError:
            pass
        with storage.lock:
            name = "removal-" + event + ".json"
            path = state / name
            receipt = _receipt(directory, name)
            identity = {"owner": ws.base.name, "deadline": deadline, "event": event}
            if receipt is None:
                receipt = {**identity, "status": "pending"}
                if not _create(path, receipt):
                    raise FileExistsError
            elif any(receipt.get(k) != v for k, v in identity.items()):
                raise ValueError
            current = storage.account()
            if receipt.get("status") == "delivered":
                return False
            if receipt.get("status") != "pending" or current.get("status") != "active":
                raise ValueError

            def verify():
                directory[2]()
                if storage.account().get("status") != "active":
                    raise ValueError

            def acknowledge():
                verify()
                _create(path, {**identity, "status": "delivered"}, replace=True)

            # A crash can leave both mailbox files complete before the acknowledgement.
            previous = receipt.get("message")
            if previous:
                for folder in ("notifications", "trash"):
                    if personal_mail._envelope(ws, folder, previous).exists():
                        record, _ = personal_mail._load(ws, folder, previous, raw=True)
                        if (record.get("credential") != "service" or record.get("source") != "notifications"
                                or record.get("sha256") != receipt.get("sha256")):
                            raise ValueError
                        acknowledge()
                        return False
            personal_mail.provision(ws)
            meta, data = personal_mail._compose(ws, {}, {
                "to": ws.username, "created_at": ws.created_at, "subject": subject, "body": body,
            }, [], notice=True)
            _create(path, {**receipt, "message": meta["message"], "sha256": meta["sha256"]}, replace=True)
            personal_mail._publish([(ws, "notifications", meta, data)], verify, finish=acknowledge)
            return True


def broadcast(root: Path, plan: dict, *, cancelled: bool) -> int:
    """Count current recipients with committed delivery, including prior acknowledgements."""
    if (not isinstance(plan, dict) or not isinstance(plan.get("id"), str)
            or not re.fullmatch("[0-9a-f]{32}", plan["id"]) or type(cancelled) is not bool
            or type(plan.get("deadline")) is not int or not 0 < plan["deadline"] <= 253402300799):
        raise ValueError("Invalid removal notice")
    subject, body = _text(plan["deadline"], cancelled)
    event = plan["id"] + ("-cancelled" if cancelled else "-scheduled")
    data = data_dir(root).absolute()
    if data.resolve() != data or data.is_relative_to(secrets_dir(root).resolve()):
        raise ValueError("Unsafe service data path")
    records = data / "accounts" / "accounts.json"
    if not records.exists():
        return 0
    if not _regular(records.lstat()) or records.resolve() != records:
        raise ValueError("Unsafe account store")
    accounts = Accounts._read_accounts(records)["accounts"]
    delivered = 0
    outgoing = []
    for row in accounts.values():
        try:
            if (cancelled and plan.get("cancelled_at")
                    and datetime.fromisoformat(row["created_at"]).timestamp() > plan["cancelled_at"]):
                continue
            ws = Workspace(data, row, root=root)
            if _deliver(ws, event, plan["deadline"], subject, body):
                outgoing.append(ws)
            delivered += 1
        except (AccountsError, AnalysisError, OSError, ValueError):
            # Keep a failed recipient pending for the next pass. Never downgrade
            # the storage limit or recover a recipient by username alone.
            continue
    for ws in outgoing:
        mail_notifications.notify(ws, "OperonSI")
    return delivered
