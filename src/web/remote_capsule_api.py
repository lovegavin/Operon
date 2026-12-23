"""Authorized local snapshots of historical connections and jobs."""

import json
import re
import stat

from fastapi import HTTPException, Request

from operon.remote.runtime import STATUSES


def _manager(application):
    from .remote_service import RemoteManager

    service = application.service
    manager = getattr(service, "remotes", None)
    if manager is None:
        manager = RemoteManager(service)
        service.remotes = manager
    return manager


def _job(path, connection, job_id):
    # RemoteJobLedger.get quarantines corrupt files. History reads must leave them alone.
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            return None
        document = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("jobs"), list):
        return None
    for item in document["jobs"]:
        if (isinstance(item, dict) and item.get("job_id") == job_id
                and item.get("connection") == connection and item.get("status") in STATUSES):
            view = {"job_id": job_id, "connection": connection, "status": item["status"]}
            for field in ("run_id", "capsule_id"):
                value = item.get(field)
                if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
                    view[field] = value
            return view
    return None


def mount_remote_capsules(app, application, bridge):
    @app.get("/api/v1/connections")
    def connections(request: Request):
        bridge.actor(request, "context")
        manager = getattr(application.service, "remotes", None)
        if manager is None:
            return []
        return [{"profile": {"id": key}, "connected": bool(getattr(manager.connections.get(key), "connected", False))}
                for key in manager.state.get("profiles", {})]

    @app.get("/api/v1/remote/capsules/{job_id}")
    @app.get("/api/v1/remote/capsules/{job_id}/receipt")
    def capsule_status(job_id: str, request: Request, connection: str = ""):
        bridge.actor(request, "context")
        runtime = getattr(app.state, "remote_runtime", None)
        ledger = getattr(runtime, "ledger", None)
        record = _job(ledger.path, connection, job_id) if connection and ledger is not None else None
        if record is None:
            raise HTTPException(404, {"code": "not_found", "message": "No local job record"})
        return record
