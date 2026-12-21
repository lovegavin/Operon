"""Remote plan and capsule operations.

The asymmetry here is deliberate: the *host* only ever sends a plan document
plus its hashes.  Asset files are downloaded by the remote, against that plan,
and the host only sees receipts and status.  Nothing in this module browses or
reads remote files, and no asset byte ever crosses the transport in either
direction.

The real transport is the existing SSH/pool peer (``RemoteManager``); tests use
``LocalGatewayTransport``, a small in-process gateway implementing the same
protocol so the orchestration is exercised without a live peer.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import inspect
import io
import json
import os
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from .capsule.errors import CapsuleError
from .capsule.run_model import parse as parse_run_state
from .capsule.service import CapsuleService
from .version import PRODUCT

PLAN_LIMIT = 4 * 1024 * 1024
CAPSULE_LIMIT = 8 * 1024 * 1024 * 1024

REMOTE_NOT_CONNECTED = "remote_not_connected"
REMOTE_PERMISSION_DENIED = "remote_permission_denied"
REMOTE_CONFLICT = "remote_conflict"
REMOTE_PLAN_INVALID = "remote_plan_invalid"
REMOTE_ASSETS_NOT_READY = "remote_assets_not_ready"
REMOTE_CAPSULE_UNCHANGED = "remote_capsule_refused"
REMOTE_STEP_FAILED = "remote_step_failed"
REMOTE_TIMEOUT = "remote_timeout"
REMOTE_UNREACHABLE = "remote_unreachable"

STEP_NAMES = ("upload_capsule", "import_capsule", "accept_capsule", "run_capsule", "receipt",
              "capsule_archive", "capsule_return")


class RemoteOpsError(Exception):
    """One stable remote failure code with a message and structured details."""

    def __init__(self, code: str, message: str, details: Mapping[str, Any] | None = None):
        self.code = code
        self.message = message
        self.details = dict(details or {})
        super().__init__(f"{code}: {message}")

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "details": self.details}


class Transport(Protocol):
    """What remote operations need from a peer connection."""

    def connect(self) -> dict:  # pragma: no cover - protocol
        ...

    def call(self, method: str, params: Mapping[str, Any] | None = None) -> dict:  # pragma: no cover
        ...

    def close(self) -> None:  # pragma: no cover
        ...


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


ASSET_PAYLOAD_KEYS = frozenset({"content", "asset_bytes", "archive", "archive_b64", "blob"})


def _contains_asset_payload(value: Any) -> bool:
    if isinstance(value, Mapping):
        return any(str(key) in ASSET_PAYLOAD_KEYS or _contains_asset_payload(item)
                   for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return any(_contains_asset_payload(item) for item in value)
    return False


def _contains_bytes(value: Any) -> bool:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return True
    if isinstance(value, Mapping):
        return any(_contains_bytes(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_bytes(item) for item in value)
    return False


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class UploadedPlan:
    plan_id: str
    sha256: str
    size: int
    path: str = ""

    def to_dict(self) -> dict:
        return {"plan_id": self.plan_id, "sha256": self.sha256, "size": self.size, "path": self.path}


class ManagerTransport:
    """Adapt ``RemoteManager.call`` to the transport protocol.

    ``RemoteManager`` speaks JSON-RPC-like calls to the peer server; the plan
    and capsule methods below are the contract the peer must implement.  It is
    not implemented in the 6.0 peer yet, which is the documented stub limit.
    """

    def __init__(self, manager, key: str):
        self.manager = manager
        self.key = key

    def connect(self) -> dict:
        try:
            ensure = getattr(self.manager, "ensure_connection", None)
            if callable(ensure):
                return {"profile_id": self.key, "result": ensure(self.key)}
            try:
                parameters = inspect.signature(self.manager.connect).parameters
            except (TypeError, ValueError):
                parameters = {}
            if "credentials" in parameters:
                # RemoteManager.connect(key, credentials) reuses credentials it
                # already remembered for the profile when given None.
                result = self.manager.connect(self.key, None)
            else:
                result = self.manager.connect(self.key)
            return {"profile_id": self.key, "result": result}
        except Exception as error:  # noqa: BLE001 - mapped to a stable code
            raise _translate(error, self.key) from None

    def call(self, method: str, params: Mapping[str, Any] | None = None) -> dict:
        try:
            return self.manager.call(self.key, method, dict(params or {}))
        except Exception as error:  # noqa: BLE001
            raise _translate(error, self.key) from None

    def close(self) -> None:
        try:
            self.manager.disconnect(self.key)
        except Exception:  # noqa: BLE001 - closing is best effort
            pass

def _translate(error: Exception, key: str) -> RemoteOpsError:
    code = str(getattr(error, "code", "") or "")
    text = str(error) or type(error).__name__
    if code in {"not_connected", "no_active_session", "remote_disconnected"} or "not connected" in text.lower():
        return RemoteOpsError(REMOTE_NOT_CONNECTED, f"peer {key!r} is not connected: {text}", {"connection": key})
    if code in {"permission_denied", "forbidden"} or "permission" in text.lower() or "denied" in text.lower():
        return RemoteOpsError(REMOTE_PERMISSION_DENIED, f"peer {key!r} denied the operation: {text}", {"connection": key})
    if code in {"conflict", "stale"} or "conflict" in text.lower():
        return RemoteOpsError(REMOTE_CONFLICT, f"peer {key!r} reported a conflict: {text}", {"connection": key})
    return RemoteOpsError(REMOTE_STEP_FAILED, text, {"connection": key, "remote_code": code})


class RemoteOps:
    """Plan upload, remote asset verification, and capsule submission."""

    def __init__(
        self,
        transport: Transport,
        *,
        key: str = "",
        capsule_service: CapsuleService | None = None,
        timeout: float = 120.0,
        sleeper: Callable[[float], None] = time.sleep,
        ledger: Any = None,
    ):
        self.transport = transport
        self.key = key
        self.capsule_service = capsule_service
        self.timeout = timeout
        self.sleeper = sleeper
        self.ledger = ledger

    # -- connection -----------------------------------------------------
    def connected(self) -> bool:
        """Best-effort view of the transport's session state."""
        value = getattr(self.transport, "connected", None)
        try:
            return bool(value() if callable(value) else value)
        except Exception:  # noqa: BLE001 - state is advisory
            return False

    def ensure_connection(self) -> dict:
        """Open a session when idle; a live session is never re-authenticated.

        Connection failures surface as :data:`REMOTE_UNREACHABLE` so callers can
        tell "no network yet" apart from a peer that answered with a refusal.
        """
        if self.connected():
            return {"connection": self.key, "connected": True, "reused": True}
        try:
            result = self.transport.connect()
        except RemoteOpsError as error:
            if error.code == REMOTE_PERMISSION_DENIED:
                raise
            raise RemoteOpsError(
                REMOTE_UNREACHABLE, f"peer {self.key!r} is unreachable: {error.message}",
                {"connection": self.key, "cause": error.code}) from None
        except Exception as error:  # noqa: BLE001 - normalize every connect failure
            raise RemoteOpsError(
                REMOTE_UNREACHABLE, f"peer {self.key!r} is unreachable: {error}",
                {"connection": self.key}) from None
        return {"connection": self.key, "connected": True, "reused": False, "result": result}

    # -- ledger ---------------------------------------------------------
    def _remember(self, job_id: str, *, capsule_id: str = "", status: str = "running", **fields) -> None:
        if self.ledger is None or not job_id:
            return
        try:
            existing = self.ledger.get(job_id, connection=self.key)
            if existing is None:
                self.ledger.upsert(connection=self.key, job_id=job_id, capsule_id=capsule_id,
                                   run_id=job_id, status=status, **fields)
            else:
                self.ledger.update(job_id, connection=self.key, status=status, **fields)
        except Exception:  # noqa: BLE001 - bookkeeping never breaks a submission
            pass

    def test(self, *, attempts: int = 1) -> dict:
        last: RemoteOpsError | None = None
        for attempt in range(max(1, attempts)):
            try:
                started = time.monotonic()
                info = self.transport.call("test", {"connection": self.key})
                return {
                    "connected": bool(info.get("ok", True)),
                    "connection": self.key,
                    "latency_ms": int((time.monotonic() - started) * 1000),
                    "server": info.get("server") or info,
                    "roots": info.get("roots") or [],
                    "attempts": attempt + 1,
                }
            except RemoteOpsError as error:
                last = error
                if attempt + 1 < attempts:
                    self.sleeper(0.2 * (attempt + 1))
        assert last is not None
        raise last

    def reconnect(self, *, attempts: int = 3) -> dict:
        history: list[dict] = []
        last: RemoteOpsError | None = None
        for attempt in range(1, max(1, attempts) + 1):
            try:
                self.transport.close()
            except Exception:  # noqa: BLE001 - reconnect ignores a broken close
                pass
            try:
                connected = self.transport.connect()
                info = self.test(attempts=1)
                history.append({"attempt": attempt, "ok": True})
                return {"connected": True, "attempts": attempt, "history": history, "server": info.get("server")}
            except RemoteOpsError as error:
                last = error
                history.append({"attempt": attempt, "ok": False, "code": error.code, "message": error.message})
                self.sleeper(0.5 * attempt)
        assert last is not None
        raise RemoteOpsError(last.code, f"reconnect failed after {len(history)} attempt(s): {last.message}",
                             {"connection": self.key, "history": history})

    # -- plans ----------------------------------------------------------
    def upload_plan(self, plan: Mapping[str, Any], *, capsule_id: str = "") -> dict:
        document = plan if isinstance(plan, Mapping) else {"plan": plan}
        if _contains_bytes(document) or _contains_asset_payload(document):
            raise RemoteOpsError(REMOTE_PLAN_INVALID, "asset bytes cannot cross the plan transport")
        body = _canonical(document)
        if len(body) > PLAN_LIMIT:
            raise RemoteOpsError(REMOTE_PLAN_INVALID, f"plan document exceeds {PLAN_LIMIT} bytes",
                                 {"size": len(body), "limit": PLAN_LIMIT})
        digest = _sha256(body)
        answer = self.transport.call("upload_plan", {
            "connection": self.key,
            "capsule_id": capsule_id,
            "sha256": digest,
            "size": len(body),
            "plan": json.loads(body.decode("utf-8")),
        })
        remote = str(answer.get("sha256") or "")
        if remote and remote != digest:
            raise RemoteOpsError(REMOTE_STEP_FAILED, "peer reported a different plan hash",
                                 {"expected": digest, "remote": remote})
        return {"plan_id": str(answer.get("plan_id") or digest), "sha256": digest, "size": len(body),
                "path": str(answer.get("path") or ""), "accepted": bool(answer.get("accepted", True))}

    def check_assets(self, plan_id: str) -> dict:
        self.ensure_connection()
        answer = self.transport.call("check_assets", {"connection": self.key, "plan_id": plan_id})
        return {
            "plan_id": plan_id,
            "verified": bool(answer.get("verified", not answer.get("missing"))),
            "present": list(answer.get("present") or []),
            "missing": list(answer.get("missing") or []),
        }

    def fetch_assets(self, plan_id: str, *, wait: bool = True) -> dict:
        self.ensure_connection()
        answer = self.transport.call("fetch_assets", {"connection": self.key, "plan_id": plan_id})
        receipt = {
            "plan_id": plan_id,
            "job_id": str(answer.get("job_id") or ""),
            "status": str(answer.get("status") or "accepted"),
            "downloaded": list(answer.get("downloaded") or []),
            "failed": list(answer.get("failed") or []),
            "location": "remote",
        }
        if wait and receipt["job_id"] and receipt["status"] not in {"completed", "failed"}:
            receipt = {**receipt, **self.wait_receipt(receipt["job_id"], kind="assets")}
        return receipt

    def capsule_inventory(self) -> dict:
        """Read imported capsules and their run summaries; never sends bytes.

        This is the one-way progress channel the builder polls.  The peer
        exposes identifiers and timestamps only -- no paths and no inputs.
        """
        self.ensure_connection()
        answer = self.transport.call("capsule_inventory", {"connection": self.key})
        capsules = []
        for item in answer.get("capsules") or ():
            if not isinstance(item, Mapping):
                continue
            runs = []
            for run in item.get("runs") or ():
                if not isinstance(run, Mapping):
                    continue
                runs.append({
                    "run_id": str(run.get("run_id") or ""),
                    "state": parse_run_state(run.get("state")).value,
                    "started_at": str(run.get("started_at") or ""),
                    "finished_at": str(run.get("finished_at") or ""),
                    "receipt_sha256": str(run.get("receipt_sha256") or ""),
                })
            capsules.append({
                "capsule_id": str(item.get("capsule_id") or ""),
                "plan_sha256": str(item.get("plan_sha256") or ""),
                "imported_at": str(item.get("imported_at") or ""),
                "runs": runs,
            })
        return {"capsules": capsules,
                "generated_at": str(answer.get("generated_at") or "")}

    def environment(self, plan_id: str | None = None) -> dict:
        params = {"connection": self.key}
        if plan_id:
            params["plan_id"] = plan_id
        answer = self.transport.call("environment", params)
        return {"environment": answer.get("environment") or answer, "plan_id": plan_id}

    def roots(self) -> dict:
        answer = self.transport.call("roots", {"connection": self.key, "path": ""})
        return {"roots": list(answer.get("roots") or [])}

    # -- capsules -------------------------------------------------------
    def preflight(self, source: str | Path) -> dict:
        """Three checks before a capsule may be uploaded: identity, clean, runnable."""

        if self.capsule_service is None:
            raise RemoteOpsError(REMOTE_CAPSULE_UNCHANGED, "no local capsule service is attached")
        try:
            preview = self.capsule_service.open_preview(source)
        except CapsuleError as error:
            raise RemoteOpsError(error.code, error.message, error.details) from None
        checks = preview.get("checks") or []
        refused = [check for check in checks if check.get("ok") is False and check.get("name") in {"results", "plan", "identity", "archive"}]
        if refused:
            first = refused[0]
            raise RemoteOpsError(str(first.get("code") or REMOTE_CAPSULE_UNCHANGED),
                                 f"capsule is not runnable: {first.get('detail')}", {"checks": refused})
        return preview

    def upload_capsule(self, archive: bytes, *, sha256: str) -> dict:
        if len(archive) > CAPSULE_LIMIT:
            raise RemoteOpsError(REMOTE_PLAN_INVALID, "capsule archive is too large", {"size": len(archive)})
        answer = self.transport.call("upload_capsule", {
            "connection": self.key, "sha256": sha256, "size": len(archive), "archive_b64": base64.b64encode(archive).decode("ascii"),
        })
        remote = str(answer.get("sha256") or "")
        if remote and remote != sha256:
            raise RemoteOpsError(REMOTE_STEP_FAILED, "peer reported a different capsule hash",
                                 {"expected": sha256, "remote": remote})
        return {"upload_id": str(answer.get("upload_id") or sha256), "sha256": sha256, "size": len(archive),
                "capsule_id": str(answer.get("capsule_id") or ""), "imported": bool(answer.get("imported", False))}

    def submit_capsule(
        self,
        source: str | Path,
        *,
        plan: Mapping[str, Any] | None = None,
        plan_id: str = "",
        wait: bool = True,
        max_wait: float | None = None,
        fetch: bool = True,
        download_dir: str | Path | None = None,
    ) -> dict:
        """upload -> import -> accept -> run -> receipt -> fetch the result capsule.

        The executor never connects back to this machine: after ``run_capsule``
        the builder calls ``capsule_archive`` over the same session, stores the
        archive under ``download_dir`` and imports it as ``trust="returned"``.
        """

        self.ensure_connection()
        preview = self.preflight(source)
        capsule_id = str(preview.get("capsule_id") or "")
        steps: list[dict] = []
        if plan is not None:
            uploaded = self.upload_plan(plan, capsule_id=capsule_id)
            plan_id = uploaded["plan_id"]
            steps.append({"step": "upload_plan", **uploaded})
        if plan_id:
            assets = self.check_assets(plan_id)
            steps.append({"step": "check_assets", **assets})
            if not assets["verified"]:
                fetched = self.fetch_assets(plan_id)
                steps.append({"step": "fetch_assets", **fetched})
                if fetched.get("status") == "failed":
                    raise RemoteOpsError(REMOTE_ASSETS_NOT_READY, "peer could not download every planned asset",
                                         {"missing": assets.get("missing"), "fetch": fetched})
            environment = self.environment(plan_id)
            steps.append({"step": "environment", "ok": True, "environment": environment.get("environment")})
        archive_path = Path(source)
        cleanup: Path | None = None
        try:
            if archive_path.is_file() and archive_path.suffix == ".capsule":
                archive = archive_path.read_bytes()
            else:
                destination = Path(tempfile.mkdtemp(prefix="capsule-submit-")) / f"{capsule_id or 'capsule'}.capsule"
                subject = capsule_id if archive_path.is_dir() else str(source)
                exported = self.capsule_service.export(subject, str(destination)) if self.capsule_service else None
                if not exported:
                    raise RemoteOpsError(REMOTE_CAPSULE_UNCHANGED, "capsule could not be exported for upload")
                archive = Path(exported.get("archive") or exported["path"]).read_bytes()
                cleanup = destination.parent
            digest = _sha256(archive)
            uploaded = self.upload_capsule(archive, sha256=digest)
            steps.append({"step": "upload_capsule", **uploaded})
            imported = self.transport.call("import_capsule", {
                "connection": self.key, "upload_id": uploaded["upload_id"], "sha256": digest,
            })
            steps.append({"step": "import_capsule", "ok": True, "capsule_id": imported.get("capsule_id"),
                          "plan_sha256": imported.get("plan_sha256")})
            accepted = self.transport.call("accept_capsule", {
                "connection": self.key, "capsule_id": imported.get("capsule_id") or capsule_id, "sha256": digest,
            })
            steps.append({"step": "accept_capsule", "ok": True, "record": accepted.get("record")})
            run = self.transport.call("run_capsule", {
                "connection": self.key, "capsule_id": imported.get("capsule_id") or capsule_id,
                "execute": True,
            })
            steps.append({"step": "run_capsule", "ok": True, "job_id": run.get("job_id"), "status": run.get("status")})
            job_id = str(run.get("job_id") or "")
            local_capsule_id = str(imported.get("capsule_id") or capsule_id)
            self._remember(job_id, capsule_id=local_capsule_id, status="running")
            receipt = self.wait_receipt(job_id, kind="capsule", max_wait=max_wait) if wait and job_id else run.get("receipt") or {}
            steps.append({"step": "receipt", "ok": True, "receipt": receipt})
            returned: dict | None = None
            if fetch and job_id:
                try:
                    returned = self.fetch_capsule(
                        local_capsule_id,
                        run_id=job_id,
                        download_dir=download_dir,
                    )
                except RemoteOpsError as error:
                    # The runtime poller retries this entry instead of failing it:
                    # the peer keeps the archive until it is pulled.
                    self._remember(job_id, capsule_id=local_capsule_id,
                                   status="awaiting_pull", last_error=error.message)
                    raise
                self._remember(job_id, capsule_id=local_capsule_id, status="pulled",
                               receipt_path=str(returned.get("receipt") or ""),
                               last_error="")
                steps.append({"step": "capsule_archive", "ok": True,
                              "sha256": returned["archive_sha256"],
                              "size": returned["archive_size"]})
                steps.append({"step": "capsule_return", "ok": True,
                              "trust": returned["trust"], "run_id": returned["run_id"],
                              "outputs": returned["outputs"],
                              "receipt": returned["receipt"]})
            elif job_id:
                self._remember(job_id, capsule_id=local_capsule_id, status="awaiting_pull")
            return {
                "status": str(receipt.get("status") or run.get("status") or "submitted"),
                "connection": self.key,
                "capsule_id": local_capsule_id,
                "plan_id": plan_id,
                "job_id": job_id,
                "steps": steps,
                "receipt": receipt,
                "returned": returned,
                "local_capsule": (returned or {}).get("local_path", ""),
            }
        finally:
            if cleanup is not None:
                import shutil

                shutil.rmtree(cleanup, ignore_errors=True)

    def wait_receipt(self, job_id: str, *, kind: str = "capsule", max_wait: float | None = None) -> dict:
        deadline = time.monotonic() + float(max_wait if max_wait is not None else self.timeout)
        last: dict = {}
        while time.monotonic() < deadline:
            last = self.receipt(job_id, kind=kind)
            if last.get("status") in {"completed", "failed", "cancelled"}:
                return last
            self.sleeper(0.2)
        return {**last, "status": last.get("status") or "timeout", "timed_out": True}

    def receipt(self, job_id: str, *, kind: str = "capsule") -> dict:
        """Read the executor's receipt, falling back to the returned capsule copy.

        A returned capsule carries ``runs/<run_id>/receipt.json`` precisely so
        the building side stays auditable while the executor is unreachable;
        the executor's own ledger remains the authority when it answers.
        """
        try:
            answer = self.transport.call("receipt", {"connection": self.key, "job_id": job_id, "kind": kind})
        except RemoteOpsError as error:
            if error.code not in (REMOTE_NOT_CONNECTED, REMOTE_TIMEOUT):
                raise
            fallback = self._capsule_receipt(job_id, kind)
            if fallback is None:
                raise
            return fallback
        return dict(answer.get("receipt") or answer)

    def _capsule_receipt(self, job_id: str, kind: str) -> dict | None:
        """Find ``runs/<run_id>/receipt.json`` in a locally imported capsule."""
        if kind != "capsule" or self.capsule_service is None:
            return None
        root = getattr(self.capsule_service, "root", None)
        if root is None:
            return None
        for path in sorted(Path(root).glob("*/runs/*/receipt.json")):
            if path.parent.name != job_id:
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            capsule_id = path.parents[2].name
            return {**payload, "capsule_id": payload.get("capsule_id") or capsule_id,
                    "source": "capsule-return", "local": True, "path": str(path)}
        return None

    def capsule_archive(self, capsule_id: str, *, run_id: str = "") -> dict:
        """Ask the executor for its result capsule over the existing session.

        This is the only direction the return leg travels: the executor stores
        the archive locally and answers this request; it never opens a
        connection, poll or webhook towards the builder.
        """
        answer = self.transport.call("capsule_archive", {
            "connection": self.key, "capsule_id": capsule_id, "run_id": run_id or "",
        })
        encoded = answer.get("archive_b64")
        if not isinstance(encoded, str) or not encoded:
            raise RemoteOpsError(REMOTE_STEP_FAILED,
                                 "peer returned no result archive",
                                 {"capsule_id": capsule_id, "run_id": run_id})
        try:
            data = base64.b64decode(encoded.encode("ascii"), validate=True)
        except (binascii.Error, UnicodeEncodeError, ValueError) as error:
            raise RemoteOpsError(REMOTE_STEP_FAILED, f"result archive is not valid base64: {error}") from None
        digest = _sha256(data)
        remote = str(answer.get("sha256") or "")
        if remote and remote != digest:
            raise RemoteOpsError(REMOTE_STEP_FAILED, "result archive hash does not match the peer report",
                                 {"expected": remote, "computed": digest})
        size = answer.get("size")
        if isinstance(size, int) and size != len(data):
            raise RemoteOpsError(REMOTE_STEP_FAILED, "result archive size does not match the peer report",
                                 {"expected": size, "received": len(data)})
        if not data:
            raise RemoteOpsError(REMOTE_STEP_FAILED, "result archive is empty")
        return {
            "archive": data,
            "sha256": digest,
            "size": len(data),
            "capsule_id": str(answer.get("capsule_id") or capsule_id),
            "run_id": str(answer.get("run_id") or run_id),
            "runs": list(answer.get("runs") or []),
            "plan_sha256": str(answer.get("plan_sha256") or ""),
            "path": str(answer.get("path") or ""),
        }

    def fetch_capsule(
        self,
        capsule_id: str,
        *,
        run_id: str = "",
        download_dir: str | Path | None = None,
    ) -> dict:
        """Pull, persist and import the executor's result capsule.

        ``trust="returned"`` is set by :meth:`CapsuleService.import_archive`,
        which re-verifies the plan digest against the local capsule and every
        run tree digest against the receipt that travelled inside the archive.
        """
        service = self.capsule_service
        if service is None:
            raise RemoteOpsError(REMOTE_CAPSULE_UNCHANGED,
                                 "no local capsule store is attached; pass --data-dir or fetch through the server")
        if not capsule_id:
            raise RemoteOpsError(REMOTE_PLAN_INVALID, "capsule_id is required")
        fetched = self.capsule_archive(capsule_id, run_id=run_id)
        selected = fetched["run_id"] or (fetched["runs"][0] if fetched["runs"] else str(run_id or ""))
        directory = Path(download_dir) if download_dir else Path(service.root).parent / "returns" / capsule_id
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{capsule_id}-{selected or 'latest'}.capsule"
        temporary = target.with_name("." + target.name + ".part")
        temporary.write_bytes(fetched["archive"])
        os.replace(temporary, target)
        try:
            expected_plan = str(service.inspect(capsule_id).get("plan_sha256") or "")
        except CapsuleError:
            expected_plan = ""
        try:
            record = service.import_archive(
                target,
                trust="returned",
                created_by=self.key or "remote",
                source_name=f"{self.key or 'remote'}:{selected}",
                expected_plan_sha256=expected_plan or None,
                expected_run_id=selected or None,
                require_runs=True,
                source_meta={"executor": self.key, "job_id": selected},
            )
        except CapsuleError as error:
            raise RemoteOpsError(error.code, error.message, error.details) from None
        returned = dict(record.get("returned") or {})
        runs = [dict(item) for item in returned.get("runs") or () if isinstance(item, Mapping)]
        receipt_path = service.runs_dir(capsule_id) / selected / "receipt.json" if selected else None
        return {
            "capsule_id": str(record.get("capsule_id") or capsule_id),
            "plan_sha256": str(record.get("plan_sha256") or ""),
            "trust": "returned",
            "imported": bool(record.get("imported")),
            "already_present": bool(record.get("already_present")),
            "local_path": str(target),
            "archive_sha256": fetched["sha256"],
            "archive_size": fetched["size"],
            "run_id": selected,
            "runs": list(record.get("runs") or fetched["runs"]),
            "outputs": int(returned.get("outputs") or 0),
            "output_paths": [str(path) for item in runs for path in item.get("outputs") or ()],
            "tree_sha256": next((str(item.get("tree_sha256") or "") for item in runs
                                 if str(item.get("run_id") or "") == selected), ""),
            "receipt": str(receipt_path) if receipt_path else "",
            "executor": self.key,
            "connection": self.key,
        }


# ---------------------------------------------------------------------------
# In-process gateway used by tests and by ``operon remote --local`` demos


class LocalGatewayTransport:
    """A tiny peer: plan store + asset stub + a real capsule store.

    It implements the same methods as the future peer server, so the host-side
    orchestration (and its refusal paths) is exercised end to end without SSH.
    """

    def __init__(self, root: Path, *, installed: set[str] | None = None, downloadable: set[str] | None = None,
                 denied: bool = False, library_check=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.installed = set(installed or ())
        self.downloadable = set(downloadable or ())
        self.denied = denied
        self.connected = False
        self.plans: dict[str, dict] = {}
        self.uploads: dict[str, Path] = {}
        self.jobs: dict[str, dict] = {}
        self.capsules = CapsuleService(self.root / "capsules", created_by="remote-gateway",
                                      library_check=library_check)
        self.calls: list[tuple[str, dict]] = []

    def connect(self) -> dict:
        self.connected = True
        return {"connected": True}

    def close(self) -> None:
        self.connected = False

    def _guard(self) -> None:
        if self.denied:
            raise RemoteOpsError(REMOTE_PERMISSION_DENIED, "gateway denies this operation")
        if not self.connected:
            raise RemoteOpsError(REMOTE_NOT_CONNECTED, "gateway is not connected")

    def call(self, method: str, params: Mapping[str, Any] | None = None) -> dict:
        self._guard()
        params = dict(params or {})
        self.calls.append((method, params))
        handler = getattr(self, f"_rpc_{method}", None)
        if handler is None:
            raise RemoteOpsError(REMOTE_STEP_FAILED, f"gateway has no method {method!r}", {"method": method})
        return handler(params)

    # -- server methods -------------------------------------------------
    def _rpc_test(self, params):
        return {"ok": True, "server": {"application": "operon", f"version": f"{PRODUCT}-local-gateway"},
                "roots": self._rpc_roots({})["roots"]}

    def _rpc_roots(self, params):
        managed = self.root / "managed"
        managed.mkdir(parents=True, exist_ok=True)
        return {"roots": [{"path": str(managed), "label": "managed", "writable": True}]}

    def _rpc_upload_plan(self, params):
        body = _canonical(params["plan"])
        if _sha256(body) != params.get("sha256"):
            raise RemoteOpsError(REMOTE_PLAN_INVALID, "plan hash does not match the uploaded bytes")
        if "content" in params or "asset_bytes" in params:
            raise RemoteOpsError(REMOTE_PLAN_INVALID, "asset bytes must not be uploaded")
        plan_id = str(params.get("sha256"))
        path = self.root / "plans" / f"{plan_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        self.plans[plan_id] = dict(params["plan"])
        return {"plan_id": plan_id, "sha256": plan_id, "path": str(path), "accepted": True}

    def _requirements(self, plan_id: str) -> list[str]:
        plan = self.plans.get(plan_id) or {}
        names = []
        for key in ("requirements", "assets", "dependencies"):
            value = plan.get(key)
            if isinstance(value, list):
                for item in value:
                    names.append(item if isinstance(item, str) else str(item.get("name") or ""))
            elif isinstance(value, Mapping):
                names.extend(str(name) for name in value)
        return sorted({name for name in names if name})

    def _rpc_check_assets(self, params):
        names = self._requirements(str(params.get("plan_id") or ""))
        missing = [name for name in names if name not in self.installed]
        return {"verified": not missing, "present": [name for name in names if name in self.installed], "missing": missing}

    def _rpc_fetch_assets(self, params):
        plan_id = str(params.get("plan_id") or "")
        names = self._requirements(plan_id)
        unavailable = [name for name in names if name not in self.downloadable]
        if unavailable:
            job = {"plan_id": plan_id, "status": "failed", "downloaded": [], "failed": unavailable}
            job_id = "assets-" + plan_id[:12]
            self.jobs[job_id] = job
            return {"job_id": job_id, **job}
        self.installed.update(names)
        job = {"plan_id": plan_id, "status": "completed", "downloaded": names, "failed": [],
               "receipt": {"schema": "assets.receipt/1", "plan_id": plan_id, "downloaded": names}}
        job_id = "assets-" + plan_id[:12]
        self.jobs[job_id] = job
        return {"job_id": job_id, **job}

    def _rpc_environment(self, params):
        return {"environment": {"python": "3.12", "gateway": "local", "operon": PRODUCT, "install_root": str(self.root)}}

    def _rpc_upload_capsule(self, params):
        import base64

        data = base64.b64decode(str(params.get("archive_b64") or ""))
        if _sha256(data) != params.get("sha256"):
            raise RemoteOpsError(REMOTE_PLAN_INVALID, "capsule hash does not match the uploaded bytes")
        upload_id = str(params["sha256"])
        path = self.root / "uploads" / f"{upload_id}.capsule"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.uploads[upload_id] = path
        return {"upload_id": upload_id, "sha256": upload_id, "capsule_id": ""}

    def _rpc_import_capsule(self, params):
        upload = self.uploads.get(str(params.get("upload_id") or ""))
        if upload is None:
            raise RemoteOpsError(REMOTE_STEP_FAILED, "unknown upload id")
        record = self.capsules.import_(str(upload))
        return {"capsule_id": record["capsule_id"], "plan_sha256": record.get("plan_sha256")}

    def _rpc_accept_capsule(self, params):
        capsule_id = str(params.get("capsule_id") or "")
        try:
            record = self.capsules.accept(capsule_id, note="remote gateway accept")
        except CapsuleError as error:
            if error.code == "capsule_already_accepted":
                raise RemoteOpsError(REMOTE_CONFLICT, "capsule was already accepted by this gateway") from None
            raise RemoteOpsError(REMOTE_STEP_FAILED, error.message, error.details) from None
        return {"record": record}

    def _rpc_run_capsule(self, params):
        capsule_id = str(params.get("capsule_id") or "")

        def runner(context):
            results = Path(str(context["run_dir"])) / "results"
            results.mkdir(parents=True, exist_ok=True)
            (results / "gateway.txt").write_text("remote gateway stub run\n", encoding="utf-8")
            return {"status": "completed", "job_id": "gw-" + capsule_id[:10], "receipt": {"stub": True}}

        try:
            record = self.capsules.run(capsule_id, execute=bool(params.get("execute", True)), runner=runner)
        except CapsuleError as error:
            raise RemoteOpsError(error.code, error.message, error.details) from None
        job_id = str(record.get("run_id") or "")
        self.jobs[job_id] = {"status": record.get("status") or "completed", "run_id": record.get("run_id"),
                             "capsule_id": capsule_id,
                             "receipt": {"schema": "capsule-run-receipt/1", "capsule_id": capsule_id,
                                         "run_id": record.get("run_id"), "status": record.get("status"),
                                         "results": record.get("results"), "location": "remote"}}
        return {"job_id": job_id, "run_id": job_id, "status": record.get("status")}

    def _rpc_capsule_archive(self, params):
        capsule_id = str(params.get("capsule_id") or "")
        run_id = str(params.get("run_id") or "") or None
        try:
            exported = self.capsules.export_result(capsule_id, run_id)
        except CapsuleError as error:
            raise RemoteOpsError(error.code, error.message, error.details) from None
        data = Path(str(exported["archive"])).read_bytes()
        return {"capsule_id": capsule_id, "run_id": exported.get("run_id") or "",
                "runs": list(exported.get("runs") or ()),
                "plan_sha256": exported.get("plan_sha256") or "",
                "sha256": _sha256(data), "size": len(data),
                "path": str(exported["archive"]),
                "archive_b64": base64.b64encode(data).decode("ascii")}

    def _rpc_capsule_inventory(self, params):
        capsules = []
        for item in self.capsules.list():
            capsule_id = str(item.get("capsule_id") or "")
            runs = []
            for run_id in self.capsules.runs(capsule_id):
                try:
                    record = json.loads((self.capsules.runs_dir(capsule_id) / run_id /
                                         "run.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    record = {}
                if not isinstance(record, Mapping):
                    record = {}
                try:
                    state = parse_run_state(record.get("state") or
                                            record.get("status")).value
                except CapsuleError:
                    state = "submitted"
                try:
                    receipt = hashlib.sha256(self.capsules.run_receipt_path(
                        capsule_id, run_id).read_bytes()).hexdigest()
                except OSError:
                    receipt = ""
                runs.append({"run_id": run_id, "state": state,
                             "started_at": str(record.get("started_at") or ""),
                             "finished_at": str(record.get("finished_at") or ""),
                             "receipt_sha256": receipt})
            capsules.append({"capsule_id": capsule_id,
                             "plan_sha256": str(item.get("plan_sha256") or ""),
                             "imported_at": str(item.get("created_at") or ""),
                             "runs": runs})
        return {"capsules": capsules, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def _rpc_receipt(self, params):
        job = self.jobs.get(str(params.get("job_id") or ""))
        if job is None:
            raise RemoteOpsError(REMOTE_STEP_FAILED, "unknown job id")
        return {"receipt": job.get("receipt") or job}


# ---------------------------------------------------------------------------
# CLI adapter (HTTP client; the CLI is not a peer)


def execute_remote(args) -> dict:
    from .client import Client, data_directory

    client = Client(
        Path(data_directory(getattr(args, "profile_dir", None), getattr(args, "workspace", None), getattr(args, "data_dir", None))),
        name="remote CLI", scopes=["context", "edit", "run"], auto_start=True, require_api=1,
    )
    action = getattr(args, "remote_action", None)
    key = getattr(args, "connection", None) or ""
    if action == "test":
        return client.request(f"/v1/connections/{key}/test", {"attempts": 1})
    if action == "roots":
        return client.request(f"/v1/connections/{key}/roots")
    if action == "reconnect":
        return client.request(f"/v1/connections/{key}/reconnect", {"attempts": 3})
    if action == "plan-upload":
        payload = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        return client.request("/v1/remote/plans", {"connection": key, "plan": payload,
                                                  "capsule_id": getattr(args, "capsule_id", "") or ""})
    if action == "plan-check":
        return client.request(f"/v1/remote/plans/{args.plan_id}/check", {"connection": key})
    if action == "plan-fetch":
        return client.request(f"/v1/remote/plans/{args.plan_id}/download", {"connection": key, "wait": True})
    if action == "environment":
        return client.request(f"/v1/remote/plans/{args.plan_id}/environment?connection={key}")
    if action == "submit":
        payload = {"connection": key, "source": args.source, "plan_id": getattr(args, "plan_id", "") or "",
                   "wait": True, "fetch": bool(getattr(args, "fetch", True)),
                   "download_dir": getattr(args, "download_dir", "") or ""}
        if getattr(args, "plan", None):
            payload["plan"] = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        return client.request("/v1/remote/capsules", payload)
    if action == "capsule-fetch":
        payload = {"connection": key, "run_id": getattr(args, "run_id", "") or "",
                   "download_dir": getattr(args, "download_dir", "") or ""}
        return client.request(f"/v1/remote/capsules/{args.capsule_id}/fetch", payload)
    if action == "receipt":
        return client.request(f"/v1/remote/capsules/{args.job_id}/receipt?connection={key}")
    raise SystemExit(f"unknown remote action {action!r}")


def remote_parser(subparsers):
    remote = subparsers.add_parser("remote", help="Remote plans, assets and capsule submission")
    commands = remote.add_subparsers(dest="remote_action", required=True)
    common = {"help": "Connection key (profile id) on the local server"}
    for name, text in (("test", "Test a connection"), ("roots", "List remote install roots"),
                       ("reconnect", "Reconnect a dropped peer")):
        parser = commands.add_parser(name, help=text)
        parser.add_argument("--connection", **common)
        parser.add_argument("--profile-dir")
        parser.add_argument("--workspace")
        parser.add_argument("--data-dir")
    upload = commands.add_parser("plan-upload", help="Upload a plan document (no asset bytes)")
    upload.add_argument("--plan", required=True)
    upload.add_argument("--capsule-id", default="")
    upload.add_argument("--connection", **common)
    upload.add_argument("--profile-dir")
    upload.add_argument("--workspace")
    upload.add_argument("--data-dir")
    for name, text in (("plan-check", "Query whether planned assets are in place"),
                       ("plan-fetch", "Ask the peer to download planned assets"),
                       ("environment", "Read the peer environment for a plan")):
        parser = commands.add_parser(name, help=text)
        parser.add_argument("plan_id")
        parser.add_argument("--connection", **common)
        parser.add_argument("--profile-dir")
        parser.add_argument("--workspace")
        parser.add_argument("--data-dir")
    submit = commands.add_parser("submit", help="Upload, import, accept and run a capsule on a peer")
    submit.add_argument("source")
    submit.add_argument("--plan")
    submit.add_argument("--plan-id", default="")
    submit.add_argument("--fetch", dest="fetch", action="store_true", default=True,
                        help="Pull and import the result capsule after the run (default)")
    submit.add_argument("--no-fetch", dest="fetch", action="store_false",
                        help="Leave the result capsule on the peer")
    submit.add_argument("--download-dir", default="",
                        help="Where to keep the returned archive (default: <data_dir>/returns/<capsule_id>/)")
    submit.add_argument("--connection", **common)
    submit.add_argument("--profile-dir")
    submit.add_argument("--workspace")
    submit.add_argument("--data-dir")
    fetch = commands.add_parser("capsule-fetch",
                                help="Fetch and import the result capsule already run on a peer")
    fetch.add_argument("capsule_id")
    fetch.add_argument("--run-id", default="")
    fetch.add_argument("--download-dir", default="")
    fetch.add_argument("--connection", **common)
    fetch.add_argument("--profile-dir")
    fetch.add_argument("--workspace")
    fetch.add_argument("--data-dir")
    receipt = commands.add_parser("receipt", help="Read a submitted capsule receipt")
    receipt.add_argument("job_id")
    receipt.add_argument("--profile-dir")
    receipt.add_argument("--workspace")
    receipt.add_argument("--data-dir")
    return remote
