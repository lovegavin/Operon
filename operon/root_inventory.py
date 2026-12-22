"""Local, actor-scoped capability discovery (docs/protocol/README.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import nodes as compute_nodes
from . import run_service
from .assets import resolver as asset_resolver
from .capsules import build as capsule_build
from .libraries.installer import list_libraries

SCHEMA = "root-inventory/1"


def _capsule_rows(
    data: Path, *, account: str = "", role: str = "", root_id: str = ""
) -> list[dict[str, Any]]:
    from .root_modules import _owner_value, _visible_owner

    ctx = {"data": str(data), "account": account, "role": role, "root_id": root_id}
    try:
        rows = list(capsule_build.list_capsules(data))
    except Exception:
        return []
    try:
        runs = run_service.list_runs(data)
    except Exception:
        runs = []
    result: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        capsule_id = str(row.get("capsule_id") or "")
        if not capsule_id:
            continue
        owner = _owner_value(row.get("created_by"), ctx)
        if not _visible_owner(owner, ctx):
            continue
        unresolved: int | None = None
        try:
            capsule = capsule_build.load_capsule(data, capsule_id)
            requirements = (
                capsule.get("document", {}).get("requirements", {}).get("assets", {})
                if isinstance(capsule.get("document"), dict)
                else {}
            )
            plan = asset_resolver.resolve(
                data,
                requirements if isinstance(requirements, dict) else {},
                "root-inventory",
                capsule_id=capsule_id,
            )
            unresolved = len(plan.get("unresolved") or [])
        except Exception:
            unresolved = None
        matching = [
            item
            for item in runs
            if isinstance(item, dict) and str(item.get("capsule_id") or "") == capsule_id
        ]
        matching.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
        succeeded = sum(1 for item in matching if item.get("status") == "succeeded")
        result.append(
            {
                "capsule_id": capsule_id,
                "step_count": int(row.get("step_count") or 0),
                "created_at": row.get("created_at") or "",
                "created_by": owner,
                "asset_unresolved": unresolved,
                "runs_succeeded": succeeded,
                "last_run_status": (
                    matching[0].get("status") if matching else None
                ),
            }
        )
    return result


def _compute_nodes(data: Path) -> dict[str, Any]:
    """Return batch compute nodes ranked by the existing operon.nodes scoring."""
    try:
        marker = Path(data).expanduser().parent / "environments" / "core" / "bin" / "python"
        snap = compute_nodes.snapshot(
            Path(data),
            ready_marker=str(marker) if marker.is_file() else None,
        )
    except Exception as error:  # a failed probe must not hide a healthy root
        return {
            "host": "",
            "host_score": 0.0,
            "slurm_available": False,
            "compute_nodes": [],
            "compute_error": str(error),
        }
    slurm = snap.get("slurm") or {}
    rows = [dict(row) for row in (slurm.get("nodes") or []) if isinstance(row, dict)]
    return {
        "host": str(snap.get("host") or ""),
        "host_score": float(compute_nodes.score(snap)),
        "slurm_available": bool(slurm.get("available")),
        "compute_nodes": rows,
        "preferred_compute_node": str(rows[0].get("name") or "") if rows else "",
    }



def inventory(
    data: str | Path, *, account: str = "", role: str = "", root_id: str = ""
) -> dict[str, Any]:
    """Return the actor-visible libraries and capsules for one root.

    Capsule rows follow the ownership boundary of ``capsule.list``: admins see
    every capsule and other accounts see only their own.  An omitted identity
    is anonymous and therefore sees no capsules.
    """

    data_path = Path(data)
    try:
        libraries = [
            {
                "name": item.get("name"),
                "version": item.get("version"),
                "digest": item.get("digest"),
                "operators": list(item.get("operators") or []),
            }
            for item in list_libraries(data_path)
        ]
    except Exception:
        libraries = []
    document = {
        "schema": SCHEMA,
        "libraries": libraries,
        "capsules": _capsule_rows(data_path, account=account, role=role, root_id=root_id),
    }
    document.update(_compute_nodes(data_path))
    return document


__all__ = ["SCHEMA", "inventory"]
