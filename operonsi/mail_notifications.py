"""Verified sender-only notifications. See docs/protocol/identity.md."""
from __future__ import annotations

from contextlib import contextmanager
from email.message import EmailMessage
import hashlib
import json
import os
import re
import secrets
import smtplib
import ssl
import time

from .analysis import AnalysisError
from .engine.fs import FileLock, atomic_json

_ADDRESS = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_~.-]{1,64}@([a-zA-Z0-9.-]{1,253})")


# Exact recipient domains shared by binding, delivery and optional relay probes.
_DOMAINS = frozenset({
    "qq.com", "foxmail.com", "163.com", "126.com", "yeah.net",
    "sina.com", "139.com", "189.cn", "gmail.com", "outlook.com",
    "hotmail.com", "live.com", "msn.com", "icloud.com", "me.com",
    "mac.com", "yahoo.com", "proton.me", "protonmail.com",
})


def _allowed(address):
    match = _ADDRESS.fullmatch(address) if isinstance(address, str) else None
    return bool(match and match.group(1).lower() in _DOMAINS
                and ".." not in address and not address.startswith(".") and ".@" not in address)


@contextmanager
def _relay():
    host = os.environ.get("OPERONSI_SMTP_HOST")
    if not host:
        raise OSError("Mail relay unavailable")
    mode = os.environ.get("OPERONSI_SMTP_MODE", "starttls")
    if mode not in ("tls", "starttls") and not (mode == "local" and host in ("127.0.0.1", "::1")):
        raise OSError("Use an authenticated transport")
    tls = ssl.create_default_context()
    port = int(os.environ.get("OPERONSI_SMTP_PORT", 465 if mode == "tls" else 587))
    with (smtplib.SMTP_SSL(host, port, timeout=5, context=tls) if mode == "tls"
          else smtplib.SMTP(host, port, timeout=5)) as client:
        if mode == "starttls":
            client.starttls(context=tls)
        if os.environ.get("OPERONSI_SMTP_USER"):
            client.login(os.environ["OPERONSI_SMTP_USER"], os.environ.get("OPERONSI_SMTP_PASSWORD", ""))
        yield client


def _deliver(address, text, mid):
    if not _allowed(address):
        return "blocked"
    msg = EmailMessage()
    msg["From"] = os.environ.get("OPERONSI_SMTP_FROM", "operonsi@localhost")
    msg["To"] = address
    msg["Message-ID"] = "<" + mid + "@operonsi.invalid>"
    msg["Subject"] = "OperonSI"
    msg.set_content(text)
    try:
        with _relay() as relay:
            rejected = relay.send_message(msg)
            return "rejected" if rejected else "accepted"
    except smtplib.SMTPRecipientsRefused:
        return "rejected"
    except smtplib.SMTPDataError as exc:
        return "rejected" if 500 <= exc.smtp_code < 600 else "failed"
    except (OSError, ValueError, smtplib.SMTPException):
        return "failed"


def _read(path):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}


def _paths(ws):
    return ws.storage.state / "notices.json", FileLock(ws.storage.state / "notices.lock", timeout=15)


def _configuration():
    # Keep an old probe from describing a new relay or a changed allowlist.
    if not os.getenv("OPERONSI_SMTP_HOST"):
        return None
    keys = ("SMTP_HOST", "SMTP_PORT", "SMTP_MODE", "SMTP_FROM", "SMTP_USER", "MAIL_PROBES")
    data = [os.getenv("OPERONSI_" + key) for key in keys] + [sorted(_DOMAINS)]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def _status(row, path):
    current = _configuration()
    health = _read(path.parent.parent / "relay.json") if current else {}
    if current and health.get("configuration") != current:
        health = {"status": "unverified"}
    pending = row.get("pending")
    address = row.get("address")
    return {"address": address, "pending": pending if _allowed(pending) and row.get("until", 0) > time.time() else None,
            "delivery": row.get("delivery"), "attempted": row.get("attempted"),
            "domains": sorted(_DOMAINS), "relay": health.get("status", "unconfigured"),
            "checked": health.get("checked"), "relay_ms": health.get("relay_ms"),
            "routes": {domain: health.get("routes", {}).get(domain, "unverified") for domain in _DOMAINS}}


def settings(ws, action, args, authorize):
    path, lock = _paths(ws)
    with lock:
        authorize()
        row = _read(path)
        if action == "settings":
            return _status(row, path)
        if action == "unbind":
            row = {}
        elif action == "bind":
            address = args["address"]
            if not _allowed(address):
                raise AnalysisError("permission_denied", "Address outside the permitted domains")
            code = secrets.token_urlsafe(12)
            status = _attempt(path, row, address, "OperonSI verification code\n" + code)
            if status == "accepted":
                row.update(pending=address, until=time.time() + 600, verification=hashlib.sha256(code.encode()).hexdigest())
        elif action == "verify":
            code = args["code"]
            if (not isinstance(code, str) or not _allowed(row.get("pending")) or row.get("until", 0) <= time.time()
                    or not secrets.compare_digest(hashlib.sha256(code.encode()).hexdigest(), row.get("verification", ""))):
                raise AnalysisError("invalid_argument", "Incorrect or expired verification code")
            row = {"address": row["pending"]}
        else:
            raise ValueError
        authorize()
        atomic_json(path, row)
        return _status(row, path)


def notify(ws, sender):
    """An external transport error cannot unwind an internal delivery."""
    try:
        path, lock = _paths(ws)
        with lock:
            row = _read(path)
            if row.get("address") and ws.storage.account().get("status") == "active":
                _attempt(path, row, row["address"], f"您收到了一封来自 {sender} 的站内邮件。")
                atomic_json(path, row)
    except (AnalysisError, OSError, ValueError, TimeoutError, smtplib.SMTPException):
        return


def _attempt(path, row, address, text):
    mid = secrets.token_hex(16)
    now = int(time.time())
    result = _deliver(address, text, mid)
    row.update(delivery=result, attempted=now, latest=mid)
    if result == "accepted":
        # The relay supplies reports out of band. Keep only an opaque correlation ID.
        index = path.parent.parent / "outbound" / (mid + ".json")
        atomic_json(index, {"account": path.parent.name, "attempted": now,
                            "recipient": hashlib.sha256(address.encode()).hexdigest()})
    return result


def _report(path, storage):
    from email import policy
    from email.parser import BytesParser

    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        return
    message = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    if message.get_content_type() != "multipart/report" or message.get_param("report-type") != "delivery-status":
        return
    status = next((p for p in message.iter_parts() if p.get_content_type() == "message/delivery-status"), None)
    original = next((p for p in message.iter_parts()
                     if p.get_content_type() in ("message/rfc822", "text/rfc822-headers")), None)
    if not status or not original:
        return
    headers = (original.get_payload(0) if original.is_multipart() else
               BytesParser(policy=policy.default).parsebytes(original.get_payload(decode=True)))
    match = re.fullmatch(r"<([0-9a-f]{32})@operonsi\.invalid>", str(headers.get("Message-ID", "")))
    if not match:
        return
    mid = match[1]
    index = storage / "outbound" / (mid + ".json")
    item = _read(index)
    if not item or not re.fullmatch("[0-9a-f]{64}", item["account"]):
        return
    for report in status.get_payload()[1:]:
        address = str(report.get("Final-Recipient", "")).partition(";")[2].strip()
        if (report.get("Action") != "failed" or not str(report.get("Status", "")).startswith("5.")
                or hashlib.sha256(address.encode()).hexdigest() != item["recipient"]):
            continue
        target = storage / item["account"]
        with FileLock(target / "notices.lock", timeout=5):
            notices = target / "notices.json"
            personal = _read(notices)
            if personal.get("latest") == mid and personal.get("delivery") != "bounced":
                personal["delivery"] = "bounced"
                atomic_json(notices, personal)
            if not item.get("bounced"):
                item["bounced"] = int(time.time())
                atomic_json(index, item)
        break


def _check_routes(client):
    # Only test explicitly configured relay probes. Never submit a DATA command.
    routes = {name: "unverified" for name in _DOMAINS}
    for address in os.environ.get("OPERONSI_MAIL_PROBES", "").split(","):
        address = address.strip()
        if not _allowed(address):
            continue
        domain = address.rsplit("@", 1)[1].lower()
        try:
            code = client.mail(os.environ.get("OPERONSI_SMTP_FROM", "operonsi@localhost"))[0]
            if code == 250:
                code = client.rcpt(address)[0]
            routes[domain] = "accepted" if code in (250, 251) else "rejected" if code >= 500 else "deferred"
        finally:
            client.rset()
    return routes


def monitor(data_root, stopping):
    storage = data_root / "accounts" / "storage"
    path = storage / "relay.json"
    reports = data_root / "root" / "mail-reports"
    while not stopping.is_set():
        if data_root.name == "data" and data_root.parent.name == "workspace":
            from .root_removal import retry_notices
            try:
                retry_notices(data_root.parent)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                pass
        configuration = _configuration()
        if configuration:
            routes = {name: "unverified" for name in _DOMAINS}
            relay_ms = None
            try:
                with _relay() as client:
                    client.ehlo_or_helo_if_needed()
                    started = time.monotonic()
                    status = "available" if client.noop()[0] == 250 else "unavailable"
                    if status == "available":
                        relay_ms = round((time.monotonic() - started) * 1000, 2)
                        routes = _check_routes(client)
            except (OSError, ValueError, smtplib.SMTPException):
                status = "unavailable"
                relay_ms = None
            try:
                atomic_json(path, {"status": status, "checked": int(time.time()), "routes": routes,
                                   "relay_ms": relay_ms, "configuration": configuration})
            except OSError:
                pass
        if reports.is_dir() and reports.resolve() == reports.absolute():
            for report in reports.glob("*.eml"):
                if stopping.is_set():
                    return
                try:
                    _report(report, storage)
                except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
                    continue
        stopping.wait(60)
