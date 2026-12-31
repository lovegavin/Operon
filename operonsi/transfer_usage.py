"""Shared payload accounting for docs/protocol/security.md."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import secrets
from datetime import datetime, timezone
import json
import os
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .analysis import AnalysisError
from .engine.fs import FileLock, atomic_json


def month(at=None):
    zone = os.environ.get("OPERONSI_TIMEZONE", "UTC")
    try:
        calendar = timezone.utc if zone == "UTC" else ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise AnalysisError("state_corrupt", "Cannot load the configured root time zone") from error
    return (at or datetime.now(timezone.utc)).astimezone(calendar).strftime("%Y-%m")


def _location(ws, shared):
    base = ws.storage.state.parent / "shared" if shared else ws.storage.state
    return base / "traffic.json", FileLock(base / "traffic.lock", timeout=15)


def _ledger(path):
    try:
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or any(type(data.get(k)) is not int or data[k] < 0 for k in
                                            ("uploaded_bytes", "downloaded_bytes")):
            raise ValueError
    except FileNotFoundError:
        data = {}
    except (ValueError, OSError):
        raise AnalysisError("state_corrupt", "Cannot verify transfer usage") from None
    current = month()
    if data.get("month") != current:
        return {"month": current, "uploaded_bytes": 0, "downloaded_bytes": 0}
    return data


def usage(ws, shared=False):
    path, lock = _location(ws, shared)
    with lock:
        row = _ledger(path)
        return {k: row[k] for k in ("month", "uploaded_bytes", "downloaded_bytes")}


@contextmanager
def reserve_download(ws, count, shared=False):
    """Reserve capacity before sending HTTP headers, release the unsent balance on close."""
    ticket = secrets.token_hex(16)
    path, lock = _location(ws, shared)
    _budget(ws, "download", count, shared, ticket=ticket, begin=True)
    try:
        yield ticket
    finally:
        with lock:
            row = _ledger(path)
            if row.get("reservations", {}).pop(ticket, None):
                atomic_json(path, row)


def _budget(ws, direction, count, shared, *, reserve_rate=False, check_only=False, ticket=None, begin=False):
    if direction not in ("upload", "download") or type(count) is not int or count < 0:
        raise ValueError
    path, lock = _location(ws, shared)
    with lock:
        account = ws.storage.account()
        if account["status"] != "active":
            raise AnalysisError("permission_denied", "Account unavailable")
        if shared:
            from .file_browse import maintenance_root
            if maintenance_root(ws) is None:
                raise AnalysisError("permission_denied", "Administrator required")
        row = _ledger(path)
        limit = 0 if shared else account.get(f"monthly_{direction}_bytes", 0)
        key = direction + "ed_bytes"
        held = 0
        if direction == "download":
            now = time.time()
            leases = row["reservations"] = {k: v for k, v in row.get("reservations", {}).items()
                                            if v["until"] > now}
            held = sum(v["remaining"] for k, v in leases.items() if k != ticket)
        if limit and row[key] + held + count > limit:
            raise AnalysisError("transfer_quota_exceeded", f"Monthly {direction} allowance exhausted")
        if ticket is not None:
            if begin:
                leases[ticket] = {"remaining": count, "until": now + 60}
                atomic_json(path, row)
                return
            if ticket in leases:
                lease = leases[ticket]
                if count > lease["remaining"]:
                    raise ValueError
                if reserve_rate:
                    if lease["until"] < now + 30:
                        lease["until"] = now + 60
                        atomic_json(path, row)
                else:
                    lease["remaining"] -= count
                    lease["until"] = now + 60
        if check_only:
            return
        if reserve_rate:
            rate = (int(os.environ.get(f"OPERONSI_ROOT_{direction.upper()}_BPS", "0"))
                    if shared else account.get(direction + "_bytes_per_second", 0))
            if not rate:
                return count, 0
            now = time.time()
            slot = direction + "_available"
            # At most one second of a cancelled transfer can be outstanding.
            due = min(now + 1, max(now, row.get(slot, now)))
            portion = min(count, int(max(0, 1 - (due - now)) * rate))
            if portion:
                due += portion / rate
                row[slot] = due
                atomic_json(path, row)
            return portion, due - now
        row[key] += count
        if shared:
            actor = row.setdefault("actors", {}).setdefault(ws.base.name, {
                "username": ws.username, "created_at": ws.created_at})
            actor[key] = actor.get(key, 0) + count
        atomic_json(path, row)


def preflight(ws, direction, count, shared=False):
    _budget(ws, direction, count, shared, check_only=True)


def wait_for_rate(ws, direction, count, shared=False, verify=None):
    remaining = count
    while remaining:
        if verify:
            verify()
        part, delay = _budget(ws, direction, remaining, shared, reserve_rate=True)
        if delay:
            time.sleep(delay)
        remaining -= part
    if verify:
        verify()


def record_payload(ws, direction, count, shared=False):
    _budget(ws, direction, count, shared)


def charge(ws, direction, count, shared=False, verify=None):
    wait_for_rate(ws, direction, count, shared, verify)
    record_payload(ws, direction, count, shared)


async def charge_async(ws, direction, count, shared=False, verify=None, *, ticket=None):
    remaining = count
    while remaining:
        if verify:
            verify()
        part, delay = await asyncio.to_thread(_budget, ws, direction, remaining, shared, reserve_rate=True, ticket=ticket)
        if delay:
            await asyncio.sleep(delay)
        remaining -= part
    if verify:
        verify()
    await asyncio.to_thread(_budget, ws, direction, count, shared, ticket=ticket)
