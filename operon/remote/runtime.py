"""Persistent remote-job ledger and the application-lifetime poller.

The builder never calls back into a peer: after a capsule is submitted, the
result travels back over the *next* request (``capsule_archive``).  Something
must therefore remember outstanding submissions across application restarts
and keep asking.  This module owns that memory (:class:`RemoteJobLedger`) and
the background loop that advances it (:class:`RemoteRuntime`).

Design constraints:

* the ledger is a small JSON document under the Studio profile, written with
  ``tmp + os.replace`` so a crash never leaves a half file behind;
* polling never blocks startup, never busy-waits and never retries forever in
  one cycle -- consecutive failures push the next attempt out exponentially;
* every exception raised while talking to a peer is recorded, never raised
  out of the thread.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from ..capsule.run_model import CapsuleRunState, parse as parse_run_state
from ..remote_ops import RemoteOps

LOGGER = logging.getLogger(__name__)

LEDGER_NAME = "remote-jobs.json"
LEDGER_SCHEMA = "remote-job-ledger/1"
RUNTIME_SCHEMA = "remote-runtime/1"

SUBMITTED = "submitted"
RUNNING = "running"
AWAITING_PULL = "awaiting_pull"
PULLED = "pulled"
FAILED = "failed"
UNREACHABLE = "unreachable"

STATUSES = (SUBMITTED, RUNNING, AWAITING_PULL, PULLED, FAILED, UNREACHABLE)
# Stuck jobs may be retried only while they are not terminal on this machine.
_REPOLL = {SUBMITTED, RUNNING, UNREACHABLE, AWAITING_PULL}
# Consecutive-failure schedule: 30s, 60s, 120s, 240s, then 5 minutes.
BACKOFF_SECONDS = (30.0, 60.0, 120.0, 240.0, 300.0)
DEFAULT_POLL_SECONDS = 20.0
INVENTORY_CACHE_SECONDS = 5.0
CONNECT_TIMEOUT = 60.0


def utc_now() -> str:
    """Wall-clock timestamp with an explicit ``Z`` suffix."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(float(timestamp), timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _backoff(attempt: int) -> float:
    return BACKOFF_SECONDS[min(max(0, attempt - 1), len(BACKOFF_SECONDS) - 1)]


def profile_dir(settings=None) -> Path:
    """Directory holding per-profile runtime state.

    ``settings.profile`` is the dict published by ``src.web.profile``; older or
    test settings have no profile and fall back to the data directory.
    """
    profile = getattr(settings, "profile", None)
    if isinstance(profile, Mapping) and profile.get("profile_dir"):
        return Path(str(profile["profile_dir"]))
    data_dir = getattr(settings, "data_dir", None)
    if data_dir:
        return Path(str(data_dir))
    return Path.cwd()


def poll_seconds(settings=None, environ: Mapping[str, str] | None = None) -> float:
    """Resolve ``operon.remote.poll_seconds`` with a sane fallback.

    Accepted sources, first match wins: ``OPERON_REMOTE_POLL_SECONDS``, a
    ``remote`` mapping in ``settings.profile``, ``config.json`` in the profile
    directory (nested ``remote.poll_seconds`` or the flat dotted keys), and
    finally :data:`DEFAULT_POLL_SECONDS`.
    """
    env = os.environ if environ is None else environ
    raw = env.get("OPERON_REMOTE_POLL_SECONDS")
    profile = getattr(settings, "profile", None)
    if raw is None and isinstance(profile, Mapping):
        remote = profile.get("remote")
        if isinstance(remote, Mapping):
            raw = remote.get("poll_seconds")
    if raw is None:
        path = profile_dir(settings) / "config.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
        if isinstance(payload, Mapping):
            remote = payload.get("remote")
            if isinstance(remote, Mapping):
                raw = remote.get("poll_seconds")
            for key in ("operon.remote.poll_seconds", "remote.poll_seconds"):
                if raw is None and key in payload:
                    raw = payload[key]
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_POLL_SECONDS
    return value if value > 0 else DEFAULT_POLL_SECONDS


def ledger_path(settings=None) -> Path:
    """``<profile_dir>/remote-jobs.json`` as required by the Studio contract."""
    return profile_dir(settings) / LEDGER_NAME


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _shared_lock(path: Path) -> threading.RLock:
    key = os.path.normcase(str(Path(path).absolute()))
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.RLock()
        return lock


class RemoteJobLedger:
    """Thread-safe, crash-tolerant record of remote submissions.

    Every mutation re-reads the file under a process-wide lock shared by all
    ledger instances pointing at the same path, so two components appending in
    the same process cannot lose each other's entries.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = _shared_lock(self.path)
        self._corrupt_backup: Path | None = None

    # -- file primitives -------------------------------------------------
    def _read(self) -> list[dict]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return []
        try:
            payload = json.loads(text)
        except ValueError:
            self._quarantine()
            return []
        jobs = payload.get("jobs") if isinstance(payload, Mapping) else None
        if not isinstance(jobs, list):
            if text.strip():
                self._quarantine()
            return []
        return [dict(item) for item in jobs if isinstance(item, Mapping)]

    def _quarantine(self) -> None:
        """Move one unreadable file aside, keeping exactly one backup."""
        if self._corrupt_backup is not None:
            return
        suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = self.path.with_name(f"{self.path.name}.corrupt-{suffix}")
        try:
            os.replace(self.path, destination)
            self._corrupt_backup = destination
            LOGGER.warning("remote job ledger was unreadable; kept %s", destination)
        except OSError:
            LOGGER.warning("remote job ledger was unreadable and could not be moved", exc_info=True)

    def _write(self, jobs: Iterable[Mapping[str, Any]]) -> None:
        payload = {
            "schema": LEDGER_SCHEMA,
            "updated_at": utc_now(),
            "jobs": sorted((dict(item) for item in jobs),
                           key=lambda item: (str(item.get("submitted_at") or ""),
                                             str(item.get("job_id") or ""))),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.path.parent,
                    prefix=".remote-jobs-", suffix=".tmp", delete=False) as output:
                temporary = Path(output.name)
                json.dump(payload, output, indent=2, sort_keys=True)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    # -- public API ------------------------------------------------------
    def entries(self) -> list[dict]:
        with self._lock:
            return self._read()

    def get(self, job_id: str, *, connection: str | None = None) -> dict | None:
        with self._lock:
            for item in self._read():
                if item.get("job_id") != job_id:
                    continue
                if connection is not None and item.get("connection") != connection:
                    continue
                return item
        return None

    def upsert(self, *, connection: str, job_id: str, capsule_id: str = "",
               run_id: str = "", status: str = SUBMITTED,
               submitted_at: str | None = None, **fields: Any) -> dict:
        """Insert or update one ``(connection, job_id)`` entry atomically."""
        if status not in STATUSES:
            raise ValueError(f"unknown remote job status: {status!r}")
        if not job_id:
            raise ValueError("job_id is required")
        with self._lock:
            jobs = self._read()
            found = None
            for item in jobs:
                if item.get("job_id") == job_id and item.get("connection") == connection:
                    found = item
                    break
            if found is None:
                found = {
                    "connection": connection,
                    "job_id": job_id,
                    "capsule_id": capsule_id,
                    "run_id": run_id,
                    "submitted_at": submitted_at or utc_now(),
                    "last_poll_at": "",
                    "status": status,
                    "last_error": "",
                    "receipt_path": "",
                }
                jobs.append(found)
            else:
                found["status"] = status
                if capsule_id:
                    found["capsule_id"] = capsule_id
                if run_id:
                    found["run_id"] = run_id
            for key, value in fields.items():
                found[key] = value
            self._write(jobs)
            return dict(found)

    def update(self, job_id: str, *, connection: str | None = None, **fields: Any) -> dict | None:
        """Patch one entry; unknown jobs are ignored (returns ``None``)."""
        status = fields.get("status")
        if status is not None and status not in STATUSES:
            raise ValueError(f"unknown remote job status: {status!r}")
        with self._lock:
            jobs = self._read()
            for item in jobs:
                if item.get("job_id") != job_id:
                    continue
                if connection is not None and item.get("connection") != connection:
                    continue
                item.update(fields)
                self._write(jobs)
                return dict(item)
        return None

    def mark_unreachable(self, connection: str, error: str) -> list[dict]:
        """Flag in-flight jobs of one peer; already pulled jobs stay pulled."""
        updated: list[dict] = []
        with self._lock:
            jobs = self._read()
            changed = False
            for item in jobs:
                if item.get("connection") != connection:
                    continue
                if item.get("status") in (SUBMITTED, RUNNING):
                    item["status"] = UNREACHABLE
                    item["last_error"] = str(error)
                    updated.append(dict(item))
                    changed = True
                elif item.get("status") == AWAITING_PULL:
                    # Keep the pending pull: it must survive a reconnect.
                    item["last_error"] = str(error)
                    changed = True
            if changed:
                self._write(jobs)
        return updated

    def snapshot(self) -> dict:
        jobs = self.entries()
        return {"schema": LEDGER_SCHEMA, "generated_at": utc_now(), "jobs": jobs}


class RemoteRuntime:
    """Poll every configured peer and advance the ledger.

    One ``poll_once`` pass, per connection: auto-connect (with exponential
    backoff), read ``capsule_inventory``, reconcile the ledger, then pull the
    result capsule of every run that finished.  Pull failure leaves the entry
    at ``awaiting_pull`` so the next pass retries; success moves it to
    ``pulled`` exactly once.
    """

    def __init__(
        self,
        manager,
        *,
        ledger: RemoteJobLedger,
        capsule_service: Callable[[], Any] | Any | None = None,
        interval: float | None = None,
        ops_factory: Callable[[str, RemoteJobLedger], Any] | None = None,
        now: Callable[[], float] = time.time,
        clock: Callable[[], float] = time.monotonic,
        logger: logging.Logger | None = None,
    ):
        self.manager = manager
        self.ledger = ledger
        self._capsule_service = capsule_service
        self.interval = float(interval or DEFAULT_POLL_SECONDS)
        self._ops_factory = ops_factory
        self._now = now
        self._clock = clock
        self.log = logger or LOGGER
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._poll_lock = threading.Lock()
        self._status: dict[str, dict] = {}
        self._backoff_attempt: dict[str, int] = {}
        self._backoff_until: dict[str, float] = {}
        self._pull_attempt: dict[tuple[str, str], int] = {}
        self._pull_until: dict[tuple[str, str], float] = {}
        self._inventory: dict[str, tuple[float, dict]] = {}
        self._last_poll_at = ""

    # -- lifecycle -------------------------------------------------------
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> "RemoteRuntime":
        if self.running:
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="remote-runtime", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:  # noqa: BLE001 - a poll must never kill the app
                self.log.exception("remote runtime poll failed")
            self._stop.wait(self.interval)

    # -- configuration ---------------------------------------------------
    def connections(self) -> list[str]:
        state = getattr(self.manager, "state", None)
        if isinstance(state, Mapping) and isinstance(state.get("profiles"), Mapping):
            return list(state["profiles"])
        status = getattr(self.manager, "status", None)
        if callable(status):
            try:
                rows = status(brief=True)
            except Exception:  # noqa: BLE001 - status is advisory
                return []
            names = []
            for row in rows or ():
                profile = row.get("profile") if isinstance(row, Mapping) else None
                name = (profile or {}).get("name") if isinstance(profile, Mapping) else None
                if name:
                    names.append(str(name))
            return names
        return []

    def _local_capsules(self):
        value = self._capsule_service
        return value() if callable(value) else value

    def _ops(self, connection: str):
        if self._ops_factory is not None:
            return self._ops_factory(connection, self.ledger)
        from ..remote_ops import ManagerTransport

        return RemoteOps(
            ManagerTransport(self.manager, connection),
            key=connection,
            capsule_service=self._local_capsules(),
            timeout=CONNECT_TIMEOUT,
            ledger=self.ledger,
        )

    # -- polling ---------------------------------------------------------
    def poll_once(self) -> dict:
        if not self._poll_lock.acquire(blocking=False):
            return {"skipped": True, "generated_at": utc_now()}
        try:
            summary: dict[str, Any] = {"generated_at": utc_now(), "connections": [],
                                       "pulled": [], "errors": []}
            for name in self.connections():
                try:
                    summary["connections"].append(self.poll_connection(name))
                except Exception as error:  # noqa: BLE001 - isolate peers
                    self.log.exception("remote runtime could not poll %s", name)
                    summary["errors"].append({"connection": name, "error": str(error)})
            self._last_poll_at = utc_now()
            return summary
        finally:
            self._poll_lock.release()

    def poll_connection(self, connection: str) -> dict:
        now = self._clock()
        remaining = self._backoff_until.get(connection, 0.0) - now
        if remaining > 0:
            return {"connection": connection, "state": "backoff", "retry_in": round(remaining, 1)}
        try:
            ops = self._ops(connection)
            ops.ensure_connection()
            inventory = ops.capsule_inventory()
        except Exception as error:  # noqa: BLE001 - connectivity is the expected failure
            return self._failed(connection, error)
        self._backoff_attempt.pop(connection, None)
        self._backoff_until.pop(connection, None)
        stamps = utc_now()
        self._status[connection] = {
            "connected": True,
            "last_poll_at": stamps,
            "last_error": "",
            "capsules": len(inventory.get("capsules") or ()),
        }
        self._inventory[connection] = (now, dict(inventory))
        self._reconcile(connection, inventory)
        pulled = self._pull_ready(connection, ops)
        return {
            "connection": connection,
            "state": "ok",
            "capsules": len(inventory.get("capsules") or ()),
            "pulled": pulled,
        }

    def _failed(self, connection: str, error: Exception) -> dict:
        attempt = self._backoff_attempt.get(connection, 0) + 1
        delay = _backoff(attempt)
        self._backoff_attempt[connection] = attempt
        self._backoff_until[connection] = self._clock() + delay
        message = getattr(error, "message", None) or str(error) or type(error).__name__
        self._status[connection] = {
            "connected": False,
            "last_poll_at": utc_now(),
            "last_error": message,
            "capsules": 0,
        }
        self.ledger.mark_unreachable(connection, message)
        self.log.warning("remote peer %s unavailable: %s (retry in %.0fs)", connection, message, delay)
        return {"connection": connection, "state": "unreachable", "error": message,
                "retry_in": delay}

    def _reconcile(self, connection: str, inventory: Mapping[str, Any]) -> None:
        capsules = {}
        for capsule in inventory.get("capsules") or ():
            if isinstance(capsule, Mapping) and capsule.get("capsule_id"):
                capsules[str(capsule["capsule_id"])] = capsule
        stamps = utc_now()
        for job in self.ledger.entries():
            if job.get("connection") != connection or job.get("status") == PULLED:
                continue
            capsule = capsules.get(str(job.get("capsule_id") or ""))
            run = _select_run(capsule, str(job.get("run_id") or ""))
            if run is None:
                if job.get("status") == UNREACHABLE:
                    self.ledger.update(job["job_id"], connection=connection,
                                       status=SUBMITTED, last_poll_at=stamps)
                continue
            state = parse_run_state(run.get("state"))
            fields: dict[str, Any] = {"last_poll_at": stamps,
                                      "run_id": str(run.get("run_id") or job.get("run_id") or "")}
            if state.succeeded:
                fields["status"] = AWAITING_PULL
                fields["last_error"] = ""
            elif state.terminal:
                fields["status"] = FAILED
                fields["last_error"] = f"run {field_run(run)} ended as {state.value}"
            elif state is CapsuleRunState.RUNNING:
                fields["status"] = RUNNING
            else:
                fields["status"] = SUBMITTED
            self.ledger.update(job["job_id"], connection=connection, **fields)

    def _pull_ready(self, connection: str, ops) -> list[dict]:
        pulled: list[dict] = []
        stamps = utc_now()
        for job in self.ledger.entries():
            if job.get("connection") != connection or job.get("status") != AWAITING_PULL:
                continue
            key = (connection, str(job.get("job_id") or ""))
            if self._pull_until.get(key, 0.0) > self._clock():
                continue
            try:
                result = ops.fetch_capsule(str(job.get("capsule_id") or ""),
                                           run_id=str(job.get("run_id") or ""))
            except Exception as error:  # noqa: BLE001 - keep the job pending
                attempt = self._pull_attempt.get(key, 0) + 1
                self._pull_attempt[key] = attempt
                self._pull_until[key] = self._clock() + _backoff(attempt)
                self.ledger.update(job["job_id"], connection=connection,
                                   last_poll_at=stamps,
                                   last_error=getattr(error, "message", None) or str(error))
                self.log.warning("remote result for %s/%s not pulled yet: %s",
                                 connection, job.get("job_id"), error)
                continue
            self._pull_attempt.pop(key, None)
            self._pull_until.pop(key, None)
            receipt_path = str(result.get("receipt") or "")
            self.ledger.update(
                job["job_id"], connection=connection, status=PULLED,
                run_id=str(result.get("run_id") or job.get("run_id") or ""),
                receipt_path=receipt_path, last_error="", last_poll_at=stamps)
            pulled.append({"job_id": job.get("job_id"),
                           "capsule_id": result.get("capsule_id") or job.get("capsule_id"),
                           "run_id": result.get("run_id") or job.get("run_id"),
                           "receipt_path": receipt_path,
                           "local_path": str(result.get("local_path") or "")})
        return pulled

    # -- Studio surface --------------------------------------------------
    def state(self) -> dict:
        """JSON-safe snapshot for ``GET /api/studio/remote/jobs``."""
        connections = {}
        for name in self.connections():
            observed = self._status.get(name) or {}
            connections[name] = {
                "connected": bool(observed.get("connected")),
                "last_poll_at": str(observed.get("last_poll_at") or ""),
                "last_error": str(observed.get("last_error") or ""),
            }
        return {
            "schema": RUNTIME_SCHEMA,
            "running": self.running,
            "interval": self.interval,
            "last_poll_at": self._last_poll_at,
            "generated_at": utc_now(),
            "connections": connections,
            "jobs": self.ledger.entries(),
        }

    def inventory(self, connection: str, *, max_age: float = INVENTORY_CACHE_SECONDS) -> dict:
        """Live ``capsule_inventory`` with a short cache for the Studio view."""
        now = self._clock()
        cached = self._inventory.get(connection)
        if cached and now - cached[0] <= max_age:
            return dict(cached[1])
        ops = self._ops(connection)
        inventory = ops.capsule_inventory()
        self._inventory[connection] = (now, dict(inventory))
        self._status.setdefault(connection, {})["last_poll_at"] = utc_now()
        self._status[connection]["connected"] = True
        return dict(inventory)


def _select_run(capsule: Mapping[str, Any] | None, run_id: str) -> Mapping[str, Any] | None:
    if not isinstance(capsule, Mapping):
        return None
    runs = [item for item in capsule.get("runs") or () if isinstance(item, Mapping)]
    if run_id:
        return next((item for item in runs if str(item.get("run_id") or "") == run_id), None)
    return runs[0] if runs else None


def field_run(run: Mapping[str, Any]) -> str:
    return str(run.get("run_id") or "?")


__all__ = [
    "RemoteJobLedger", "RemoteRuntime", "ledger_path", "poll_seconds",
    "profile_dir", "utc_now", "SUBMITTED", "RUNNING", "AWAITING_PULL", "PULLED",
    "FAILED", "UNREACHABLE", "STATUSES", "DEFAULT_POLL_SECONDS",
]
