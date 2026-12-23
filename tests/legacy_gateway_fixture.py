"""In-process fixtures for historical peer serialization tests only."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Mapping

from operon.capsule.errors import CapsuleError
from operon.capsule.run_model import parse as parse_run_state
from operon.capsule.service import CapsuleService
from operon.remote_ops import (
    REMOTE_CONFLICT, REMOTE_NOT_CONNECTED, REMOTE_PERMISSION_DENIED,
    REMOTE_PLAN_INVALID, REMOTE_STEP_FAILED, RemoteOpsError, _canonical, _sha256,
)
from operon.version import PRODUCT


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
