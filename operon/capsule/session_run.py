"""Session runs are capsules too.

The canvas Run button, ``operon run`` and the MCP run action used to hand the
session graph straight to the executor.  A graph is not an execution unit: it
has no frozen operator slices, no library lock and no receipt.  This module
closes that seam by turning the graph into an ephemeral capsule and handing it
to the one dispatch entry (:func:`operon.dispatch.dispatch_capsule`).

The capsule is built from the *prepared* graph the compiler produced, so the
frozen values, implementation pins and validated file bindings are exactly the
ones the run would have used.  The graph itself still lives in the session
document; the capsule only exists for the duration of the execution.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, Mapping

from ..documents import CommandError
from .provenance import capsule_execution
from .service import CapsuleService, library_check_for

ORIGIN_SESSION_RUN = "session-run"
_NO_TREE_CODES = {"slot_abi_unavailable", "tree_unknown"}


def _failed(message: str, details: Mapping[str, Any] | None = None) -> CommandError:
    return CommandError("capsule_build_failed", message, 422, dict(details or {}))


def _library_source_root() -> Path:
    from .. import library_location

    root = library_location.source_root()
    if root is None:
        raise _failed("the operator library source is not available; cannot freeze the run into a capsule")
    return Path(root)


def _library_check(application):
    """The running library that compiled this graph is the capsule's library."""
    check = library_check_for(application)
    if check is not None:
        return check

    def always(operators) -> dict:
        return {
            "ok": True,
            "code": "",
            "detail": "the session graph was compiled against the live catalog",
            "missing": [],
        }

    return always


def session_service(application) -> CapsuleService:
    """The capsule store shared with ``/api/v1/capsules`` execution."""
    existing = getattr(application, "capsules", None)
    if isinstance(existing, CapsuleService):
        return existing
    directory = Path(getattr(application.service, "directory", application.service.root))
    service = CapsuleService(
        directory / "capsules",
        created_by=ORIGIN_SESSION_RUN,
        library_check=_library_check(application),
    )
    application.capsules = service
    return service


def _prepared_graph(application, graph, *, allow_version_mismatch: bool = False) -> dict:
    """Compile the session graph and return the canonical prepared document."""
    try:
        # Binding feedback (when this build has it) also resolves the graph's
        # library bindings; without it the original graph is compiled as-is.
        check = getattr(application.jobs, '_require_bindings', None)
        if allow_version_mismatch and callable(check):
            resolved = check(graph, allow_version_mismatch=True)
            if isinstance(resolved, dict) and isinstance(resolved.get('graph'), dict):
                graph = resolved['graph']
        plan = application.compile_plan(graph, require_files=True)
    except CommandError:
        raise
    except Exception as error:  # noqa: BLE001 - any preflight refusal is a build failure
        raise _failed(f"the graph cannot be frozen into a capsule: {error}") from error
    payload = plan.units[0].payload
    prepared = payload.get("graph") if isinstance(payload, Mapping) else None
    if not isinstance(prepared, dict):
        raise _failed("the compiler returned no prepared graph to freeze")
    return prepared


def _write_tree(base: Path, tree: Mapping[str, bytes]) -> None:
    for relative, data in tree.items():
        target = base / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def build_session_capsule(
    application,
    graph,
    *,
    request_id: str | None = None,
    allow_version_mismatch: bool = False,
) -> str:
    """Freeze one graph into an ephemeral capsule and return its id.

    Raises :class:`CommandError` with code ``capsule_build_failed`` when the
    graph cannot be validated, an operator slice is missing, or the manifest
    cannot be written.  There is no direct-execution fallback.
    """
    from .. import library_wheel

    prepared = _prepared_graph(application, graph, allow_version_mismatch=allow_version_mismatch)
    root = _library_source_root()
    nodes = [
        node
        for node in prepared.get("nodes") or []
        if isinstance(node, Mapping) and str(node.get("operator") or "").strip()
    ]
    if not nodes:
        raise _failed("the graph has no operator steps; there is nothing to run")

    workspace = Path(tempfile.mkdtemp(prefix="operon-session-run-"))
    try:
        (workspace / "graph.json").write_text(
            json.dumps(
                {
                    "schema": "operon.graph/1",
                    "graph": prepared,
                    "origin": {"kind": ORIGIN_SESSION_RUN},
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        operators: set[str] = set()
        for node in nodes:
            operator = str(node["operator"])
            if operator in operators:
                continue
            operators.add(operator)
            try:
                tree = library_wheel._operator_tree(root, operator)
            except library_wheel.LibraryWheelError as error:
                raise _failed(
                    f"operator {operator!r} has no source slice in the installed library",
                    {"operator": operator, "cause": str(error)},
                ) from error
            _write_tree(workspace / "operators" / operator, tree)
            params = node.get("params") if isinstance(node.get("params"), Mapping) else {}
            (workspace / "params" / str(node["id"])).mkdir(parents=True, exist_ok=True)
            (workspace / "params" / str(node["id"]) / "parameters.json").write_text(
                json.dumps(params, ensure_ascii=False, sort_keys=True), encoding="utf-8"
            )
        (workspace / "environment.lock.json").write_text("{}", encoding="utf-8")
        asset_plan = root / "asset-plan.json"
        if asset_plan.is_file():
            shutil.copyfile(asset_plan, workspace / "asset-plan.json")
        try:
            built = session_service(application).build(str(workspace), created_by=ORIGIN_SESSION_RUN)
        except CommandError:
            raise
        except Exception as error:  # noqa: BLE001 - manifest refusals are build failures
            code = getattr(error, "code", "")
            details = getattr(error, "details", None)
            raise _failed(
                f"the capsule manifest was refused: {error}",
                {"cause": code or type(error).__name__, "details": details},
            ) from error
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
    capsule_id = str(built.get("capsule_id") or "")
    if not capsule_id:
        raise _failed("the capsule store returned no id")
    return capsule_id


def _submitting_runner(application, *, request_id: str | None, capsule_id_hint=None):
    """Runner that hands the prepared graph to the ordinary task service.

    The service seam only accepts this call inside the provenance marker, so the
    submission is provably the capsule's, not a graph run in disguise.
    """

    def run(context: Mapping[str, Any]) -> dict:
        plan_root = Path(str(context["plan_root"]))
        raw = json.loads((plan_root / "graph.json").read_text(encoding="utf-8"))
        graph = raw.get("graph") if isinstance(raw, Mapping) and isinstance(raw.get("graph"), Mapping) else raw
        plan = application.compile_plan(graph, require_files=True)
        payload: dict[str, Any] = {"graph": graph}
        if request_id:
            payload["request_id"] = request_id
        marker_context = capsule_execution(str(context["capsule_id"]), run_id=str(context.get("run_id") or ""))
        with marker_context:
            job = application.jobs.submit(payload)
        return {"status": "submitted", "job_id": job["id"], "plan_id": plan.plan_id}

    return run


def _execute(application, capsule_id: str, *, request_id: str | None, requested_by: str | None) -> dict:
    """Dispatch the capsule to this root's pool (or execute it in-process)."""
    from ..dispatch import DispatchError, dispatch_capsule

    service = session_service(application)
    # Tree registry and live pool live under the gateway root, exactly as the
    # capsule HTTP adapter resolves them.
    root = Path(application.service.root)
    run_id = "session-" + uuid.uuid4().hex
    runner = _submitting_runner(application, request_id=request_id, capsule_id_hint=capsule_id)
    try:
        return dispatch_capsule(
            root,
            capsule_id,
            target="self",
            execute=True,
            runner=runner,
            pool=service,
            run_id=run_id,
            requested_by=requested_by,
        )
    except DispatchError as error:
        if error.code not in _NO_TREE_CODES:
            raise CommandError(
                "capsule_dispatch_failed",
                f"the capsule could not be dispatched: {error}",
                422,
                {"capsule_id": capsule_id, "dispatch": error.as_dict()},
            ) from error
        # This root has no installed tree (development checkout or a gateway
        # that never installed one).  The gateway process still owns the
        # capsule execution: the capsule store runs it with the same runner,
        # never the graph.  The fallback is recorded in the response below.
        run = service.run(
            capsule_id,
            execute=True,
            runner=runner,
            run_id=run_id,
            requested_by=requested_by,
            target="local",
        )
        return {
            "ok": True,
            "kind": "local",
            "tree": None,
            "run": run,
            "resolution": {"kind": "local", "tree": None, "fallback": error.code},
        }


def _job_from_dispatch(application, capsule_id: str, routed: Mapping[str, Any]) -> dict:
    record = routed.get("run") if isinstance(routed.get("run"), Mapping) else routed
    outcome = record.get("outcome") if isinstance(record, Mapping) else None
    job_id = (outcome or {}).get("job_id")
    if not job_id:
        raise CommandError(
            "capsule_run_failed",
            "the capsule finished without a job receipt",
            422,
            {"capsule_id": capsule_id, "run": record},
        )
    job = application.jobs.details(str(job_id))
    job["capsule"] = {
        "id": capsule_id,
        "run_id": record.get("run_id") if isinstance(record, Mapping) else None,
        "tree": (routed.get("tree") or {}).get("tree_fp") if isinstance(routed.get("tree"), Mapping) else None,
    }
    return job


def run_graph_as_capsule(
    application,
    graph,
    *,
    request_id: str | None = None,
    requested_by: str | None = None,
) -> dict:
    """Build a capsule for ``graph``, dispatch it and return the job record."""
    capsule_id = build_session_capsule(application, graph, request_id=request_id)
    return _job_from_dispatch(application, capsule_id, _execute(
        application, capsule_id, request_id=request_id, requested_by=requested_by))


def submit_payload_as_capsule(application, payload: Mapping[str, Any]) -> dict:
    """``TaskService.submit`` adapter: same payload, capsule execution."""
    if not isinstance(payload, Mapping):
        raise CommandError("invalid_request", "the submission payload must be an object", 422)
    if payload.get("capsule"):
        # An explicit marker is never trusted from the outside; only the store
        # path above may carry one, and it never serializes the token.
        raise CommandError("capsule_required", "graphs are not executed directly; wrap the run in a capsule first", 422)
    graph = payload.get("graph")
    if not isinstance(graph, Mapping):
        raise CommandError("invalid_request", "the submission payload has no graph", 422)
    return run_graph_as_capsule(
        application,
        graph,
        request_id=payload.get("request_id"),
        requested_by=str(payload.get("requested_by") or "") or None,
    )


def launch_graph_as_capsule(application, graph, *, allow_version_mismatch: bool = False) -> dict:
    """``TaskService.launch`` adapter for callers that hand over a live graph."""
    capsule_id = build_session_capsule(
        application, graph, allow_version_mismatch=allow_version_mismatch)
    result = _job_from_dispatch(application, capsule_id, _execute(
        application, capsule_id, request_id=None, requested_by=None))
    return {**result, "binding_override": True} if allow_version_mismatch else result
