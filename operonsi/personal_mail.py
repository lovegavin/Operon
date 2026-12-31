"""Account mail and immutable submission snapshots. See docs/protocol/identity.md."""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import format_datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import tempfile

from .analysis import AnalysisError, Workspace, _create, _id, _local_paths, _read
from .analysis_files import _lstat
from .bytecode import io_path
from .file_browse import Visibility, _pinned_folder, open_visible_file, provision, workspace_root
from .graphs.bindings import _fields, _filename
from .workspace_io import check_exchange, location, publish, guard

_BOXES = ("inbox", "sent", "drafts", "notifications", "trash")
_MID = re.compile("[0-9a-f]{32}")
_ARGS = {
    "contacts": ((), (), "List delivery identities on this root"),
    "list": (("folder",), ("offset",), "List messages in one personal folder"),
    "read": (("folder", "message"), (), "Read a personal message and attachment digests"),
    "draft": (("to", "created_at", "subject", "body"), ("attachments",), "Save a MIME draft"),
    "send": (("to", "created_at", "subject", "body"), ("attachments", "confirm_private"), "Send on this root"),
    "submit": (("message",), ("confirm_private",), "Send a saved draft with its exact attachments"),
    "trash": (("folder", "message"), (), "Move one message to trash"),
    "delete": (("message",), (), "Permanently remove one trashed message"),
    "save": (("folder", "message", "index", "sha256", "path"), (), "Save one attachment in personal storage"),
    "review": (("message", "index", "sha256", "decision"), (), "Review one received submission, without installing it"),
    "settings": ((), (), "Read personal mail notification status"),
    "bind": (("address",), (), "Send a verification code to a permitted address"),
    "verify": (("code",), (), "Confirm control of the notification address"),
    "unbind": ((), (), "Turn off external mail notices"),
}
COMMANDS = {"mail." + name: (desc, "query" if name in ("contacts", "list", "read", "settings") else "invoke",
                             "admin" if name == "review" else "user")
            for name, (_, _, desc) in _ARGS.items()}
SCHEMAS = {"mail." + name: {"type": "object", "additionalProperties": False, "required": list(required),
           "properties": {k: ({"type": "array", "items": {"type": "string"}} if k == "attachments" else
                              {"type": "integer" if k in ("index", "offset") else
                               "boolean" if k == "confirm_private" else "string"})
                          for k in required + optional}} for name, (required, optional, _) in _ARGS.items()}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _folder(ws, folder):
    if folder not in _BOXES:
        raise ValueError
    return workspace_root(ws) / "mailbox" / folder


def _path(ws, folder, mid):
    return _folder(ws, folder) / (_id(_MID, mid) + ".eml")


def _envelope(ws, folder, mid):
    store = ws.base / "mail"
    _local_paths(ws.base.parent, ws.base, store)
    return store / (folder + "-" + _id(_MID, mid) + ".json")


def _load(ws, folder, mid, *, raw=False):
    file = _path(ws, folder, mid)
    record = _read(_envelope(ws, folder, mid))
    if record["owner"] != ws.base.name or record["message"] != mid:
        raise AnalysisError("permission_denied", "Wrong mailbox")
    with open_visible_file(ws, str(file)) as (_, stream, _, _):
        data = stream.read()
    if record["sha256"] != _sha(data):
        raise AnalysisError("file_changed", "Message changed")
    return record, data if raw else BytesParser(policy=policy.default).parsebytes(data)


def _summary(record):
    return {k: record[k] for k in ("message", "sender", "sender_created_at", "to", "created_at",
                                    "subject", "date", "attachments", "credential", "source")}


def _recipient(accounts, ws, name, created_at):
    row = accounts._peer_account(name)
    if row["created_at"] != created_at:
        raise AnalysisError("file_changed", "Recipient identity changed")
    return Workspace(ws.data, row, root=ws.root)


def _item(name, data):
    _filename(name, "attachment")
    return {"name": name, "bytes": len(data), "sha256": _sha(data)}


def _compose(ws, actor, payload, attachments, *, notice=False):
    now = datetime.now(timezone.utc)
    mid = secrets.token_hex(16)
    msg = EmailMessage(policy=policy.SMTP)
    msg["Date"] = format_datetime(now)
    msg["Message-ID"] = "<" + mid + "@operonsi.invalid>"
    sender = "OperonSI" if notice else ws.username
    msg["From"] = sender + "@operonsi.invalid"
    msg["To"] = payload["to"] + "@operonsi.invalid"
    msg["Subject"] = payload["subject"]
    msg.set_content(payload["body"], charset="utf-8")
    parts = []
    for name, data in attachments:
        parts.append(_item(name, data))
        msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    body = msg.as_bytes()
    record = {"message": mid, "sender": sender, "sender_created_at": None if notice else ws.created_at,
              "credential": "service" if notice else actor.get("credential_kind", "session"),
              "credential_id": None if notice else actor.get("key_id"),
              "to": payload["to"], "created_at": payload["created_at"], "subject": payload["subject"],
              "date": now.isoformat(), "sha256": _sha(body), "attachments": parts}
    return record, body


def _remove(ws, path, digest):
    access = Visibility(ws)
    with _pinned_folder(access, path.parent, listing=True) as (_, fd, verify):
        with open_visible_file(ws, str(path)) as (_, stream, _, _):
            info = os.fstat(stream.fileno())
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise AnalysisError("file_changed", "Snapshot changed")
        verify()
        if not os.path.samestat(info, _lstat(path, fd)):
            raise AnalysisError("file_changed", "File replaced")
        os.unlink(io_path(path) if os.name == "nt" else path.name, dir_fd=None if os.name == "nt" else fd)


def _publish(deliveries, verify, *, finish=None):
    # Account order is stable even for simultaneous A→B and B→A sends.
    with ExitStack() as stack:
        owners = {ws.base.name: ws for ws, *_ in deliveries}
        for key in sorted(owners):
            stack.enter_context(owners[key].storage.lock)
        records = []
        for ws, folder, meta, data in deliveries:
            path = _path(ws, folder, meta["message"])
            index = _envelope(ws, folder, meta["message"])
            entry = {**meta, "owner": ws.base.name, "source": folder}
            if path.exists() or index.exists():
                raise FileExistsError
            records.append((ws, path, index, entry, data))
        for ws in owners.values():
            stack.enter_context(ws.storage.snapshots({idx: rec for w, _, idx, rec, _ in records if w.base == ws.base},
                extra=sum(len(b) for w, _, _, _, b in records if w.base == ws.base)))
        with ExitStack() as rollback:
            for ws, path, index, entry, data in records:
                verify()
                if not _create(index, entry):
                    raise FileExistsError
                rollback.callback(index.unlink, missing_ok=True)
                publish(ws, path, data, verify, internal=True)
                rollback.callback(_remove, ws, path, entry["sha256"])
            verify()
            if finish:
                finish()
            rollback.pop_all()
    return records[0][3]


def _send(ws, accounts, args, authorize, *, draft=False, previous=False):
    from .url_operations import may_attach_files

    actor = authorize()
    if previous:
        with ws.storage.lock:
            saved, msg = _load(ws, "drafts", args["message"])
            if saved["attachments"] and not may_attach_files(actor):
                raise AnalysisError("permission_denied", "Missing attachment permission")
            args = {**args, "to": saved["to"], "created_at": saved["created_at"], "subject": saved["subject"],
                    "body": msg.get_body().get_content()}
            parts = [(part.get_filename(), part.get_payload(decode=True)) for part in msg.iter_attachments()]
    else:
        if any(not isinstance(args[k], str) for k in ("body", "subject", "to", "created_at")):
            raise ValueError
        names = args.get("attachments", [])
        if not isinstance(names, list) or not all(isinstance(k, str) for k in names) or len(set(names)) != len(names):
            raise ValueError
        parts = []
        for address in names:
            path = location(ws, address, personal=True)
            with open_visible_file(ws, str(path)) as (_, stream, _, _):
                check_exchange(path, stream)
                parts.append((path.name, stream.read()))
    target = _recipient(accounts, ws, args["to"], args["created_at"])
    if not draft and any(name.lower().endswith(".opcapsule") for name, _ in parts) and args.get("confirm_private") is not True:
        raise AnalysisError("confirmation_required", "Capsules can contain private inputs and redistributable source")
    if "\r" in args["subject"] or "\n" in args["subject"]:
        raise ValueError
    meta, data = _compose(ws, actor, args, parts)

    def verify():
        authorize()
        _recipient(accounts, ws, target.username, target.created_at)

    deliveries = [(ws, "drafts" if draft else "sent", meta, data)]
    if not draft:
        provision(target)
        incoming = meta if target.base != ws.base else {**meta, "message": secrets.token_hex(16)}
        deliveries.append((target, "inbox", incoming, data))
    # Retire the draft only after successful delivery, while both mailboxes remain locked.
    def retire():
        _trash(ws, "drafts", args["message"], verify)
    receipt = _summary(_publish(deliveries, verify, finish=retire if previous else None))
    if not draft:
        from .mail_notifications import notify
        notify(target, ws.username)
    return receipt


def _trash(ws, folder, mid, authorize, *, delete=False):
    record, _ = _load(ws, folder, mid)
    old, path = _envelope(ws, folder, mid), _path(ws, folder, mid)
    if delete:
        authorize()
        _remove(ws, path, record["sha256"])
        old.unlink()
        return {"deleted": True}
    if folder == "trash":
        raise ValueError
    destination = _path(ws, "trash", mid)
    target = _envelope(ws, "trash", mid)
    if destination.exists() or target.exists():
        raise FileExistsError
    access = Visibility(ws)
    with _pinned_folder(access, path.parent, listing=True) as (_, fd, check), \
            _pinned_folder(access, destination.parent, listing=True) as (_, out, verify):
        authorize()
        check()
        verify()
        old.rename(target)
        try:
            if os.name == "nt":
                os.rename(io_path(path), io_path(destination))
            else:
                os.rename(path.name, destination.name, src_dir_fd=fd, dst_dir_fd=out)
        except BaseException:
            target.rename(old)
            raise
    return {"message": mid, "folder": "trash"}


def _part(ws, folder, args):
    record, msg = _load(ws, folder, args["message"])
    index = args["index"]
    if type(index) is not int or not 0 <= index < len(record["attachments"]):
        raise ValueError
    part = list(msg.iter_attachments())[index]
    data = part.get_payload(decode=True)
    item = _item(part.get_filename(), data)
    if item != record["attachments"][index] or args["sha256"] != item["sha256"]:
        raise AnalysisError("file_changed", "Recheck the exact attachment")
    return record, item, data


def _review(ws, accounts, args, authorize):
    actor = authorize()
    if not ws.admin or args["decision"] not in ("accept", "reject"):
        raise AnalysisError("permission_denied", "Administrator review required")
    record, item, data = _part(ws, "inbox", args)
    name = item["name"]
    accepted = args["decision"] == "accept"
    if name.endswith(".whl"):
        folder = "operator-packages"
        if accepted:
            from .libraries.installer import _workspace_package
            from .libraries.manifest import LibraryError
            with tempfile.TemporaryDirectory(dir=ws.storage.state) as tmp:
                snapshot = Path(tmp) / name
                snapshot.write_bytes(data)
                try:
                    _, expected = _workspace_package(snapshot)
                    if expected != name:
                        raise ValueError
                except LibraryError:
                    raise AnalysisError("invalid_argument", "Invalid operator package") from None
    elif name.lower().endswith(".opcapsule"):
        folder = "capsules"
        if accepted:
            from .capsules.exchange import check_shareable
            check_shareable(data)
    else:
        raise ValueError
    decision = {**args, "reviewer": ws.username, "reviewer_created_at": ws.created_at,
                "sender": record["sender"], "sender_created_at": record["sender_created_at"],
                "credential": actor.get("credential_kind", "session"), "key_id": actor.get("key_id")}
    if accepted:
        decision["path"] = "@root/" + folder + "/" + name
    notice, content = _compose(ws, actor, {"to": ws.username, "created_at": ws.created_at,
        "subject": "Submission review", "body": json.dumps(decision, ensure_ascii=False)}, [], notice=True)
    with guard(ws, True), ExitStack() as rollback:
        authorize()
        if accepted:
            path = location(ws, decision["path"])
            publish(ws, path, data, authorize)
            rollback.callback(_remove, ws, path, item["sha256"])
        row = _publish([(ws, "notifications", notice, content)], authorize)
        rollback.callback(_envelope(ws, "notifications", row["message"]).unlink, missing_ok=True)
        rollback.callback(_remove, ws, _path(ws, "notifications", row["message"]), row["sha256"])
        authorize()
        accounts.record_audit("mail.review", account=ws.username, details=decision)
        rollback.pop_all()
    return {**decision, "notice": row["message"]}


def execute(ws, accounts, action, args, authorize):
    required, optional, _ = _ARGS[action]
    _fields(args, action, set(required), set(optional))
    actor = authorize()
    if action in ("bind", "verify", "unbind", "settings"):
        from .mail_notifications import settings
        return settings(ws, action, args, authorize)
    if action == "contacts":
        return {"contacts": [{k: r[k] for k in ("username", "created_at", "role")}
                             for r in accounts._load_accounts()["accounts"].values() if r["status"] == "active"]}
    if action in ("draft", "send", "submit"):
        return _send(ws, accounts, args, authorize, draft=action == "draft", previous=action == "submit")
    with ws.storage.lock:
        folder = args.get("folder")
        if action == "list":
            offset = args.get("offset", 0)
            if type(offset) is not int or offset < 0:
                raise ValueError
            _folder(ws, folder)
            store = ws.base / "mail"
            _local_paths(ws.base.parent, ws.base, store)
            messages = []
            for item in store.glob(folder + "-*.json"):
                mid = item.stem[len(folder) + 1:]
                if _MID.fullmatch(mid):
                    entry = _read(_envelope(ws, folder, mid))
                    if entry["owner"] == ws.base.name:
                        messages.append(_summary(entry))
            messages.sort(key=lambda item: item["date"], reverse=True)
            authorize()
            return {"messages": messages[offset:offset + 50], "total": len(messages)}
        if action == "read":
            record, msg = _load(ws, folder, args["message"])
            authorize()
            return {**_summary(record), "body": msg.get_body().get_content()}
        if action in ("trash", "delete"):
            return _trash(ws, folder or "trash", args["message"], authorize, delete=action == "delete")
        if action == "save":
            _, item, data = _part(ws, folder, args)
            path = location(ws, args["path"], personal=True)
            check_exchange(path, io.BytesIO(data))
            return publish(ws, path, data, authorize)
        if action == "review":
            return _review(ws, accounts, args, authorize)
    raise ValueError
