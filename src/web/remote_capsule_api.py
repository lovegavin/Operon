"""Authorized local snapshots of historical connections and jobs."""

import re

from fastapi import HTTPException, Request

from operonsi import history_files
from operonsi.plan_store import strict_object
from operonsi.remote.runtime import LEDGER_SCHEMA, STATUSES


def job_history(path):
    """Read local summaries without starting a poller or quarantining the ledger."""
    if path is None:
        return []
    try:
        with history_files.directory(path.parent) as (folder, fd):
            record = strict_object(history_files.read_text(folder, fd, path.name))
        if record.get("schema") != LEDGER_SCHEMA or not isinstance(record.get("jobs"), list):
            raise ValueError
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError):
        raise HTTPException(404, "Local job history unavailable") from None
    jobs = []
    seen = set()
    for job in record["jobs"]:
        if not isinstance(job, dict) or job.get("status") not in STATUSES:
            continue
        row = {key: job[key] for key in ("connection", "job_id", "run_id", "capsule_id")
               if isinstance(job.get(key), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", job[key])}
        if "connection" in row and "job_id" in row:
            key = (row["connection"], row["job_id"])
            if key in seen:
                raise HTTPException(404, "Local job history unavailable")
            seen.add(key)
            jobs.append({**row, "status": job["status"]})
    return jobs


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
        if request.query_params.multi_items() != [("connection", connection)] and request.query_params:
            raise HTTPException(400, "Invalid history query")
        if connection:
            for record in job_history(getattr(app.state, "remote_job_history", None)):
                if record["connection"] == connection and record["job_id"] == job_id:
                    return record
        raise HTTPException(404, {"code": "not_found", "message": "No local job record"})
