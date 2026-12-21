"""Plan and capsule RPC handlers for a remote Operon workspace.

The remote daemon owns exactly one workspace.  These handlers move plan and
capsule *contracts* (JSON documents and archives), never absolute host paths:
plan ids, capsule ids and job ids are re-validated before they become part of
a path below ``<workspace>/.operon`` and callers may not address another
workspace.

The transport is the existing JSON-RPC channel (``operon/remote/server.py``);
this module only implements the verbs the desktop client already calls from
``operon/remote_ops.py``.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from operon.assets.errors import AssetError
from operon.assets.install import install_plan
from operon.assets.materialize import tree_sha256
from operon.assets.plan import load_plan, validate_plan
from operon.assets.store import AssetStore
from operon.capsule.errors import (
    CAPSULE_ARCHIVE_INVALID,
    CAPSULE_ARCHIVE_TOO_LARGE,
    CAPSULE_RUN_FAILED,
    CapsuleError,
)
from operon.capsule.run_model import CapsuleRunState, parse as parse_run_state
from operon.capsule.service import CapsuleService, library_check_for
from operon.documents import CommandError

PLAN_LIMIT = 4 * 1024 * 1024
CAPSULE_LIMIT = 8 * 1024 * 1024 * 1024
# A returned result capsule travels back through the JSON-RPC channel as
# base64, so the executor caps it instead of silently truncating: 64 MB of
# archive is roughly 85 MB of base64 and far below the 8 GiB upload limit.
RESULT_ARCHIVE_LIMIT = 64 * 1024 * 1024
PLAN_ID_PATTERN = re.compile(r"^[0-9a-f]{64}$")
CAPSULE_ID_PATTERN = re.compile(r"^(?:cap1|sbx1)_[0-9a-f]{64}$")
JOB_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

METHODS = frozenset({
    "upload_plan", "check_assets", "fetch_assets", "environment",
    "upload_capsule", "import_capsule", "accept_capsule", "run_capsule",
    "capsule_archive", "capsule_inventory",
    "receipt", "capsule_receipt", "job_status",
})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _write_atomic(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    descriptor, temporary = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _write_json(path: Path, value: Any, mode: int = 0o600) -> None:
    _write_atomic(path, _canonical(value) + b"\n", mode=mode)


def _read_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dict(payload) if isinstance(payload, Mapping) else {}


def _failed_entries(error: AssetError) -> list[dict]:
    """Turn an install failure into per-entry failed rows when possible."""

    try:
        parsed = json.loads(error.message or "")
    except (TypeError, ValueError):
        parsed = None
    if isinstance(parsed, list):
        rows = []
        for item in parsed:
            if isinstance(item, Mapping):
                rows.append(dict(item))
            else:
                rows.append({"code": error.code, "message": str(item)})
        if rows:
            return rows
    return [{"code": error.code, "message": error.message or error.code}]


def _verify_entry(store: AssetStore, entry: Mapping[str, Any]) -> tuple[bool, str, Path]:
    """Check one plan entry against this workspace's asset store.

    Entries without a recorded digest can never be verified: they are the
    pre-download rows a plan publishes before any bytes exist.
    """

    sha256 = entry.get("sha256")
    record = store.lookup(sha256) if sha256 else None
    raw_path = (record or {}).get("path") if isinstance(record, Mapping) else None
    path = Path(str(raw_path)) if raw_path else store.entry_path(entry)
    if not sha256:
        return False, "unverified", path
    if not path.exists():
        return False, "missing", path
    stored = ""
    if isinstance(record, Mapping):
        stored = str(record.get("tree_sha256") or record.get("sha256") or "")
    if stored == sha256:
        return True, "", path
    if path.is_file():
        try:
            if _file_sha256(path) == sha256:
                return True, "", path
        except OSError:
            return False, "missing", path
    elif path.is_dir():
        try:
            if tree_sha256(path) == sha256:
                return True, "", path
        except OSError:
            return False, "missing", path
    return False, "digest_mismatch", path


def _entry_payload(entry: Mapping[str, Any], path: Path) -> dict:
    return {
        "id": entry.get("id"),
        "version": entry.get("version"),
        "kind": entry.get("kind"),
        "platform": entry.get("platform"),
        "sha256": entry.get("sha256"),
        "size": entry.get("size", 0),
        "path": str(path),
    }


class RemotePlans:
    """Handler object bound to one remote workspace."""

    def __init__(self, workspace, *, application: Any = None,
                 snapshot: Callable[[], Mapping[str, Any]] | None = None,
                 runner: Callable[..., Any] | None = None):
        self.workspace = Path(workspace).resolve()
        self.application = application
        self.snapshot = snapshot
        self.runner = runner
        self.plans_root = self.workspace / ".operon" / "remote-plans"
        self.store_root = self.workspace / ".operon" / "assets"
        self.capsules_root = self.workspace / ".operon" / "remote-capsules"
        self.jobs_root = self.workspace / ".operon" / "remote-jobs"
        self.capsule_store = self.workspace / ".operon" / "capsules"
        self._capsule_service: CapsuleService | None = None

    # -- dispatch ---------------------------------------------------------
    def handle(self, method: str, params: Mapping[str, Any] | None) -> dict:
        if method not in METHODS:
            raise ValueError("Unknown remote operation")
        params = dict(params or {})
        self._guard(params)
        if method in ("receipt", "capsule_receipt"):
            return self._receipt(params)
        if method == "job_status":
            return self._job_status(params)
        handler = getattr(self, "_" + method)
        return handler(params)

    def _guard(self, params: Mapping[str, Any]) -> None:
        raw = params.get("workspace")
        if raw not in (None, ""):
            try:
                target = Path(str(raw)).expanduser().resolve()
            except (OSError, ValueError) as error:
                raise CommandError("unauthorized", f"unusable workspace: {error}", status=403)
            if target != self.workspace:
                raise CommandError("unauthorized",
                                   "request targets another workspace", status=403)
        connection = params.get("connection")
        if connection is not None and not isinstance(connection, str):
            raise CommandError("bad_request", "connection must be a label string")

    def _plan_id(self, params: Mapping[str, Any]) -> str:
        plan_id = str(params.get("plan_id") or "").strip()
        if not PLAN_ID_PATTERN.match(plan_id):
            raise CommandError("plan_invalid", "plan_id must be a 64-character lowercase hex digest", status=400)
        return plan_id

    def _plan(self, params: Mapping[str, Any]) -> dict:
        plan_id = self._plan_id(params)
        path = self.plans_root / f"{plan_id}.json"
        if not path.is_file():
            raise CommandError("plan_not_found",
                               f"no plan {plan_id} in this workspace", status=404)
        try:
            return load_plan(path)
        except AssetError as error:
            raise CommandError(error.code, error.message) from error

    def _capsule_id(self, params: Mapping[str, Any]) -> str:
        capsule_id = str(params.get("capsule_id") or "").strip()
        if not CAPSULE_ID_PATTERN.match(capsule_id):
            raise CommandError("capsule_id_invalid", f"not a capsule id: {capsule_id!r}")
        return capsule_id

    def _capsules(self) -> CapsuleService:
        if self._capsule_service is None:
            application = self.application
            library_check = library_check_for(application) if application is not None else None
            self._capsule_service = CapsuleService(
                self.capsule_store,
                created_by="remote",
                application=application,
                library_check=library_check,
            )
        return self._capsule_service

    # -- plans ------------------------------------------------------------
    def _upload_plan(self, params: Mapping[str, Any]) -> dict:
        plan = params.get("plan")
        if not isinstance(plan, Mapping):
            raise CommandError("plan_invalid", "plan must be a JSON object", status=400)
        try:
            body = _canonical(dict(plan))
        except (TypeError, ValueError) as error:
            raise CommandError("plan_invalid", f"plan is not JSON-serializable: {error}", status=400)
        if len(body) > PLAN_LIMIT:
            raise CommandError("plan_too_large",
                               f"plan exceeds {PLAN_LIMIT} bytes", status=413)
        digest = _sha256(body)
        declared = str(params.get("sha256") or "").strip().lower()
        if declared and declared != digest:
            raise CommandError("plan_invalid", "sha256 does not match the canonical plan bytes", status=400)
        try:
            validated = validate_plan(dict(plan), require_complete=False)
        except AssetError as error:
            raise CommandError("plan_invalid", f"{error.code}: {error.message}", status=400) from error
        plan_id = str(validated["plan_id"])
        path = self.plans_root / f"{plan_id}.json"
        _write_atomic(path, _canonical(validated))
        return {"plan_id": plan_id, "sha256": digest, "size": len(body),
                "path": str(path), "accepted": True}

    def _check_assets(self, params: Mapping[str, Any]) -> dict:
        plan = self._plan(params)
        store = AssetStore(self.store_root)
        present: list[dict] = []
        missing: list[dict] = []
        for entry in plan.get("entries") or ():
            ok, reason, path = _verify_entry(store, entry)
            payload = _entry_payload(entry, path)
            if ok:
                present.append(payload)
            else:
                missing.append({**payload, "reason": reason})
        return {"plan_id": plan["plan_id"], "present": present,
                "missing": missing, "verified": not missing}

    def _fetch_assets(self, params: Mapping[str, Any]) -> dict:
        plan = self._plan(params)
        plan_id = str(plan["plan_id"])
        job_id = f"assets-{plan_id[:12]}"
        downloaded: list[dict] = []
        failed: list[dict] = []
        status = "completed"
        try:
            result = install_plan(plan, self.store_root, base_dir=self.workspace)
            downloaded = [dict(item) for item in result.get("installed") or ()
                          if isinstance(item, Mapping)]
        except AssetError as error:
            status = "failed"
            failed = _failed_entries(error)
        except (OSError, ValueError) as error:
            status = "failed"
            failed = [{"code": "asset_install_failed", "message": str(error)}]
        job = {
            "schema": "remote-job/1", "kind": "assets", "job_id": job_id,
            "plan_id": plan_id, "status": status, "downloaded": downloaded,
            "failed": failed, "location": "remote", "created_at": _now(),
        }
        _write_json(self.jobs_root / f"{job_id}.json", job)
        return {"plan_id": plan_id, "job_id": job_id, "status": status,
                "downloaded": downloaded, "failed": failed, "location": "remote"}

    def _environment(self, params: Mapping[str, Any]) -> dict:
        environment: dict = {}
        if callable(self.snapshot):
            try:
                environment = dict(self.snapshot() or {})
            except Exception:  # a probe failure must not hide the plan contract
                environment = {}
        plan_id = str(params.get("plan_id") or "").strip()
        requirements: list[dict] = []
        if plan_id:
            plan = self._plan({"plan_id": plan_id})
            requirements = [
                {"id": entry.get("id"), "version": entry.get("version"),
                 "kind": entry.get("kind"), "platform": entry.get("platform"),
                 "sha256": entry.get("sha256"), "size": entry.get("size", 0)}
                for entry in plan.get("entries") or ()
            ]
        else:
            plan_id = ""
        return {"environment": environment, "plan_id": plan_id,
                "requirements": requirements}

    # -- capsules ---------------------------------------------------------
    def _upload_capsule(self, params: Mapping[str, Any]) -> dict:
        encoded = params.get("archive_b64")
        if not isinstance(encoded, str) or not encoded:
            raise CommandError(CAPSULE_ARCHIVE_INVALID,
                               "archive_b64 must be a base64 string")
        try:
            data = base64.b64decode(encoded.encode("ascii"), validate=True)
        except (binascii.Error, UnicodeEncodeError, ValueError) as error:
            raise CommandError(CAPSULE_ARCHIVE_INVALID,
                               f"archive_b64 is not valid base64: {error}")
        if len(data) > CAPSULE_LIMIT:
            raise CommandError(CAPSULE_ARCHIVE_TOO_LARGE,
                               f"capsule exceeds {CAPSULE_LIMIT} bytes", status=413)
        digest = _sha256(data)
        declared = str(params.get("sha256") or "").strip().lower()
        if declared and declared != digest:
            raise CommandError(CAPSULE_ARCHIVE_INVALID,
                               "sha256 does not match the uploaded capsule")
        size = params.get("size")
        if isinstance(size, int) and size and size != len(data):
            raise CommandError(CAPSULE_ARCHIVE_INVALID,
                               "declared size does not match the uploaded capsule")
        capsule_id = ""
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "identity.json" in archive.namelist():
                    identity = json.loads(archive.read("identity.json").decode("utf-8"))
                    value = str(identity.get("capsule_id") or "")
                    capsule_id = value if CAPSULE_ID_PATTERN.match(value) else ""
        except (zipfile.BadZipFile, OSError, ValueError, KeyError):
            capsule_id = ""
        path = self.capsules_root / f"{digest}.capsule"
        _write_atomic(path, data)
        _write_json(self.capsules_root / f"{digest}.upload.json", {
            "schema": "remote-capsule-upload/1", "upload_id": digest,
            "sha256": digest, "size": len(data), "capsule_id": capsule_id,
            "imported": False, "uploaded_at": _now(),
        })
        return {"upload_id": digest, "sha256": digest, "size": len(data),
                "capsule_id": capsule_id, "imported": False, "path": str(path)}

    def _import_capsule(self, params: Mapping[str, Any]) -> dict:
        sha256 = str(params.get("sha256") or params.get("upload_id") or "").strip().lower()
        if not PLAN_ID_PATTERN.match(sha256):
            raise CommandError(CAPSULE_ARCHIVE_INVALID,
                               "sha256 must be a 64-character lowercase hex digest")
        path = self.capsules_root / f"{sha256}.capsule"
        if not path.is_file():
            raise CommandError("capsule_not_found",
                               f"no uploaded capsule {sha256} in this workspace", status=404)
        try:
            result = self._capsules().import_archive(
                path, trust="imported", created_by="remote")
        except CapsuleError as error:
            raise CommandError(error.code, error.message, details=error.details)
        except (OSError, ValueError) as error:
            raise CommandError(CAPSULE_ARCHIVE_INVALID, str(error))
        return {"capsule_id": result.get("capsule_id"),
                "plan_sha256": result.get("plan_sha256"),
                "imported": bool(result.get("imported")),
                "already_present": bool(result.get("already_present"))}

    def _accept_capsule(self, params: Mapping[str, Any]) -> dict:
        capsule_id = self._capsule_id(params)
        try:
            report = self._capsules().accept(
                capsule_id, accepted_by="remote",
                note=str(params.get("note") or ""))
        except CapsuleError as error:
            raise CommandError(error.code, error.message, details=error.details)
        record = dict(report.get("acceptance") or {})
        if not record:
            record = dict(self._capsules()._acceptance(capsule_id) or {})
        identity = dict(report.get("identity") or {})
        sha256 = (str(params.get("sha256") or "").strip().lower()
                  or str(identity.get("archive_sha256")
                         or identity.get("plan_sha256") or ""))
        accepted_at = str(record.get("decided_at") or _now())
        plan_sha256 = str(record.get("plan_sha256")
                          or identity.get("plan_sha256") or "")
        payload = {
            "schema": "remote-capsule-acceptance/1", "capsule_id": capsule_id,
            "sha256": sha256, "plan_sha256": plan_sha256,
            "accepted_at": accepted_at, "record": record,
        }
        path = self.capsules_root / "accept" / f"{capsule_id}.json"
        _write_json(path, payload)
        return {"record": record, "capsule_id": capsule_id, "path": str(path)}

    def _run_capsule(self, params: Mapping[str, Any]) -> dict:
        capsule_id = self._capsule_id(params)
        execute = bool(params.get("execute", False))
        if execute and self.runner is None and self.application is None:
            raise CommandError("run_unavailable",
                               "no capsule runner is available on this workspace",
                               status=409)
        try:
            result = self._capsules().run(
                capsule_id, mode="local", execute=execute,
                runner=self.runner, requested_by="remote")
        except CapsuleError as error:
            code = error.code
            if execute and "needs an application or an explicit runner" in error.message:
                code = "run_unavailable"
            raise CommandError(code, error.message, details=error.details)
        job_id = str(result.get("run_id") or "")
        status = str(result.get("status") or "prepared")
        run_receipt: dict = {}
        archive: dict = {}
        if job_id:
            # The result capsule is the only channel back to the builder: it is
            # never pushed from here (one-way link, no callback), only published
            # in this workspace for the builder's next ``capsule_archive`` call.
            try:
                run_receipt = self._capsules().write_run_receipt(capsule_id, job_id)
                archive = self._result_archive(capsule_id, job_id)
            except CapsuleError as error:
                raise CommandError(error.code, error.message, details=error.details)
        receipt = {
            "schema": "remote-receipt/1", "kind": "capsule", "job_id": job_id,
            "capsule_id": capsule_id, "status": status, "capsule": result,
            "run_id": job_id,
            "records": run_receipt.get("records") or {},
            "run_receipt": {
                "path": str(self._capsules().runs_dir(capsule_id) / job_id / "receipt.json") if job_id else "",
                "tree_sha256": str(run_receipt.get("tree_sha256") or ""),
                "outputs": len(run_receipt.get("outputs") or []),
            },
            "archive_sha256": str(archive.get("sha256") or ""),
            "archive_size": int(archive.get("size") or 0),
            "archive": str(archive.get("path") or ""),
            "created_at": _now(),
        }
        if job_id:
            _write_json(self.jobs_root / f"{job_id}.json", receipt)
        return {"job_id": job_id, "status": status, "receipt": receipt,
                "capsule_id": capsule_id, "run_id": job_id,
                "archive_sha256": str(archive.get("sha256") or ""),
                "records": run_receipt.get("records") or {}}

    def _result_archive(self, capsule_id: str, run_id: str) -> dict:
        """Publish ``exports/<capsule_id>-<run_id>.capsule`` in this workspace."""
        destination = self._capsules().export_dir() / f"{capsule_id}-{run_id}.capsule"
        return self._capsules().export_result(capsule_id, run_id, destination=destination)

    def _capsule_inventory(self, params: Mapping[str, Any]) -> dict:
        """Read-only list of imported capsules and their runs.

        This is the builder's progress channel: identifiers, states and
        timestamps only.  Input bytes, outputs and filesystem paths stay on
        this machine, so the answer is safe over the authenticated transport.
        """
        service = self._capsules()
        capsules: list[dict] = []
        for item in service.list():
            capsule_id = str(item.get("capsule_id") or "")
            if not capsule_id:
                continue
            runs: list[dict] = []
            for run_id in service.runs(capsule_id):
                record = _read_json(service.runs_dir(capsule_id) / run_id / "run.json")
                if not isinstance(record, Mapping):
                    record = {}
                raw_state = record.get("state") or record.get("status")
                try:
                    state = parse_run_state(raw_state).value
                except CapsuleError:
                    state = CapsuleRunState.PREPARED.value
                receipt_sha256 = ""
                try:
                    receipt_sha256 = hashlib.sha256(
                        service.run_receipt_path(capsule_id, run_id).read_bytes()).hexdigest()
                except OSError:
                    receipt_sha256 = ""
                runs.append({
                    "run_id": run_id,
                    "state": state,
                    "started_at": str(record.get("started_at") or ""),
                    "finished_at": str(record.get("finished_at") or ""),
                    "receipt_sha256": receipt_sha256,
                })
            capsules.append({
                "capsule_id": capsule_id,
                "plan_sha256": str(item.get("plan_sha256") or ""),
                "imported_at": str(item.get("created_at") or ""),
                "runs": runs,
            })
        return {"capsules": capsules, "generated_at": _now()}

    def _capsule_archive(self, params: Mapping[str, Any]) -> dict:
        """Return the plan tree plus one (or every) run tree as a .capsule.

        The executor never connects back: the builder pulls this archive inside
        the same session that submitted the capsule, then imports it as a
        ``trust="returned"`` capsule of its own.
        """
        capsule_id = self._capsule_id(params)
        run_id = str(params.get("run_id") or "").strip()
        if run_id and not JOB_ID_PATTERN.match(run_id):
            raise CommandError("capsule_run_invalid", "run_id must be a simple identifier")
        try:
            exported = self._capsules().export_result(capsule_id, run_id or None)
        except CapsuleError as error:
            raise CommandError(error.code, error.message, details=error.details)
        path = Path(str(exported["archive"]))
        size = int(exported["size"])
        if size > RESULT_ARCHIVE_LIMIT:
            # Never truncate: an unreadable archive is worse than a clear refusal.
            path.unlink(missing_ok=True)
            raise CommandError(
                "archive_too_large",
                f"result archive is {size} bytes, over the {RESULT_ARCHIVE_LIMIT} byte limit",
                status=413,
                details={"size": size, "limit": RESULT_ARCHIVE_LIMIT},
            )
        data = path.read_bytes()
        return {
            "schema": "remote-capsule-archive/1",
            "capsule_id": capsule_id,
            "run_id": str(exported.get("run_id") or ""),
            "runs": list(exported.get("runs") or []),
            "plan_sha256": str(exported.get("plan_sha256") or ""),
            "sha256": str(exported.get("sha256") or _sha256(data)),
            "size": len(data),
            "path": str(path),
            "archive_b64": base64.b64encode(data).decode("ascii"),
        }

    # -- receipts ---------------------------------------------------------
    def _job_id(self, params: Mapping[str, Any]) -> str:
        job_id = str(params.get("job_id") or "").strip()
        if not JOB_ID_PATTERN.match(job_id):
            raise CommandError("bad_request", "job_id must be a simple identifier")
        return job_id

    def _receipt(self, params: Mapping[str, Any]) -> dict:
        job_id = self._job_id(params)
        path = self.jobs_root / f"{job_id}.json"
        if not path.is_file():
            raise CommandError("job_not_found",
                               f"no job {job_id} in this workspace", status=404)
        record = _read_json(path)
        return {"receipt": record, "job_id": job_id,
                "kind": str(record.get("kind") or params.get("kind") or "")}

    def _job_status(self, params: Mapping[str, Any]) -> dict:
        receipt = self._receipt(params)
        return {"job": receipt["receipt"], "job_id": receipt["job_id"],
                "kind": receipt["kind"]}
