"""Local capsule execution: reuse the graph executor, never a second engine.

A capsule run is one invocation of the 6.0 execution path: compile the graph
that lives inside the capsule's *plan* tree, submit it, collect the receipt and
copy the produced files into the capsule's *run* tree.  Nothing here writes to
the immutable plan tree.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable, Mapping

from .errors import CAPSULE_RUN_FAILED, CapsuleError


def _load_graph(plan_root: Path) -> dict:
    payload = json.loads((plan_root / "graph.json").read_text(encoding="utf-8"))
    graph = payload.get("graph") if isinstance(payload, Mapping) and isinstance(payload.get("graph"), Mapping) else payload
    if not isinstance(graph, Mapping):
        raise CapsuleError(CAPSULE_RUN_FAILED, "capsule graph.json does not contain a graph")
    return dict(graph)


def _graph_values(graph: Mapping[str, Any]) -> dict:
    values = graph.get("values")
    return dict(values) if isinstance(values, Mapping) else {}


def _copy_artifacts(application, job_id: str, destination: Path) -> list[dict]:
    destination.mkdir(parents=True, exist_ok=True)
    copied: list[dict] = []
    try:
        listing = application.artifacts.list(job_id)
    except Exception:  # noqa: BLE001 - a missing report must not hide a finished run
        listing = {}
    seen: set[str] = set()
    for index, item in enumerate(listing.get("artifacts") or []):
        if not isinstance(item, Mapping) or not item.get("available"):
            continue
        artifact_id = str(item.get("artifact_id") or "")
        if not artifact_id:
            continue
        try:
            source = Path(application.artifacts.file(job_id, artifact_id))
        except Exception:  # noqa: BLE001 - best effort collection
            continue
        if not source.is_file():
            continue
        name = Path(str(item.get("name") or item.get("path") or artifact_id)).name
        if name in seen:
            name = f"{index}-{name}"
        seen.add(name)
        target = destination / name
        shutil.copyfile(source, target)
        copied.append({"name": name, "artifact_id": artifact_id, "size": target.stat().st_size})
    return copied


def application_runner(application, *, timeout: float | None = None) -> Callable[[Mapping[str, Any]], dict]:
    """Return a capsule runner backed by a live :class:`Application`."""

    def run(context: Mapping[str, Any]) -> dict:
        plan_root = Path(str(context["plan_root"]))
        run_dir = Path(str(context["run_dir"]))
        graph = _load_graph(plan_root)
        # Compile through the same preparation boundary as the execution runner.
        # Passing an explicit values mapping skips ``Application.prepare`` and
        # yields a different plan identity, which the run boundary rejects.
        plan = application.compile_plan(graph, require_files=True)
        receipt = application.run_plan(plan, run_id=str(context["run_id"]))
        if receipt.status != "succeeded":
            raise CapsuleError(
                CAPSULE_RUN_FAILED,
                f"capsule run {context.get('run_id')} finished as {receipt.status}",
                {"run_id": context.get("run_id"), "job_id": receipt.job_id, "status": receipt.status},
            )
        copied = _copy_artifacts(application, receipt.job_id, run_dir / "results")
        return {
            "status": "completed",
            "job_id": receipt.job_id,
            "plan_id": plan.plan_id,
            "receipt": receipt.to_json(),
            "artifacts": copied,
        }

    return run
