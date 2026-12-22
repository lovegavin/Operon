"""Status, bootstrap and health projections for the v0 HTTP API."""

from __future__ import annotations

import json
import os

from operon.paths import data_dir, secrets_dir
from pathlib import Path
from typing import Any

PRODUCT_NAME = "operon"
from operon.version import PRODUCT as PRODUCT_VERSION
BOOTSTRAP_SCHEMA = "bootstrap/1"
STATUS_SCHEMA = "status/1"


def build_number() -> int:
    """The monotonic build integer, or 0 before the first release build."""
    try:
        from operon.version import build_int

        return int(build_int())
    except Exception:  # pragma: no cover - defensive
        pass
    try:
        from operon import build_info

        info = build_info.info()
    except Exception:  # pragma: no cover - defensive
        return 0
    value = info.get("build") if isinstance(info, dict) else None
    if isinstance(value, int):
        return value
    text = str(value or "").strip()
    try:
        return int(text, 16) if not text.isdigit() else int(text)
    except (TypeError, ValueError):
        return 0


def root_id(root: Path) -> str | None:
    """Read the persistent root id without creating one."""
    try:
        from operon import root_state

        value = root_state.read_root_id(root)
    except Exception:  # pragma: no cover - defensive
        return None
    return str(value) if value else None


def product() -> dict[str, Any]:
    return {"name": PRODUCT_NAME, "version": PRODUCT_VERSION, "build": build_number()}


def mode(root: Path) -> str:
    """``local`` unless the root carries a remote profile."""
    try:
        if (data_dir(root) / "root" / "remotes").is_dir():
            return "external"
    except OSError:  # pragma: no cover - defensive
        pass
    return "local"


def _pid_alive(pid: Any) -> bool:
    if os.name == "nt":  # pragma: no cover - exercised on Windows only
        import ctypes

        try:
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        except Exception:
            return False
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError):
        return False
    return True


def host_state(root: Path) -> dict[str, Any]:
    """Best-effort view of the root host loop, never creating files."""
    document_path = data_dir(root) / "root" / "host.json"
    try:
        document = json.loads(document_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "stopped", "pid": None, "since": None}
    if not isinstance(document, dict):
        return {"state": "stopped", "pid": None, "since": None}
    pid = document.get("pid")
    alive = _pid_alive(pid) if pid else False
    return {
        "state": "running" if alive else "stopped",
        "pid": int(pid) if alive and str(pid).isdigit() else (pid if alive else None),
        "since": document.get("started_at"),
        "root": document.get("root"),
    }


def _count(path: Path) -> int:
    try:
        return sum(1 for entry in path.iterdir() if not entry.name.startswith("."))
    except OSError:
        return 0


def _count_nested(path: Path) -> int:
    try:
        total = 0
        for first in path.iterdir():
            if first.is_dir() and not first.name.startswith("."):
                total += sum(1 for second in first.iterdir() if second.is_dir())
        return total
    except OSError:
        return 0


def counts(root: Path) -> dict[str, int]:
    data = data_dir(root)
    accounts = 0
    try:
        from operon.accounts import Accounts

        accounts = len(Accounts(data, secrets_dir(root)).list())
    except Exception:  # pragma: no cover - defensive
        accounts = 0
    receipts = 0
    try:
        from operon.receipts import ReceiptStore

        receipts = len(ReceiptStore(data).list())
    except Exception:  # pragma: no cover - defensive
        receipts = 0
    slots = 0
    libraries = 0
    try:
        from operon.libraries.installer import list_libraries

        libraries = len(list_libraries(data))
    except Exception:  # pragma: no cover - defensive
        libraries = 0
    try:
        from operon.slots.installer import list_slots

        slots = len(list_slots(data))
    except Exception:  # pragma: no cover - defensive
        slots = 0
    return {
        "accounts": accounts,
        "slots": slots,
        "libraries": libraries,
        "receipts": receipts,
        "runs": _count(data / "runs"),
    }


def status_document(
    root: Path,
    *,
    authenticated: bool = True,
    mode_name: str | None = None,
    serving_pid: int | None = None,
    serving_since: str | None = None,
) -> dict[str, Any]:
    host = host_state(root)
    if serving_pid is not None:
        # The HTTP layer calls this while its process is actively answering.
        # A manually started root API host has no root_loop host.json file, so
        # the absence of that file must not label the live server as stopped.
        host = {"state": "running", "pid": int(serving_pid), "since": serving_since}
    warnings: list[str] = []
    if host.get("state") != "running":
        warnings.append("host_not_running")
    if build_number() == 0:
        warnings.append("build_unknown")
    return {
        "schema": STATUS_SCHEMA,
        "product": product(),
        "root_id": root_id(root),
        "mode": mode_name or mode(root),
        "host": {
            "state": host.get("state"),
            "pid": host.get("pid"),
            "since": host.get("since"),
        },
        "counts": counts(root),
        "warnings": warnings,
        "authenticated": bool(authenticated),
    }


def bootstrap_required(root: Path) -> bool:
    """True when the root has no usable administrator yet."""
    try:
        from operon.accounts import Accounts

        document = Accounts(data_dir(root), secrets_dir(root)).list()
    except Exception:  # pragma: no cover - defensive
        return True
    return not document


def public_status(root: Path) -> dict[str, Any]:
    """The unauthenticated ``root.status`` public fields only."""
    return {
        "schema": STATUS_SCHEMA,
        "product": product(),
        "root_id": root_id(root),
        "mode": mode(root),
        "authenticated": False,
    }


def bootstrap_document(root: Path, *, authenticated: bool = False) -> dict[str, Any]:
    return {
        "schema": BOOTSTRAP_SCHEMA,
        "product": product(),
        "root_id": root_id(root),
        "mode": mode(root),
        "bootstrap_required": bootstrap_required(root),
        "authenticated": bool(authenticated),
        "links": {"login": "/api/auth/login", "catalog": "/api/catalog"},
    }
