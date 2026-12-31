"""Capsule builder (M2 deliverables).

Creates the plan tree described by ``docs/design/sandbox-capsule.md`` section 6 and
writes ``manifest.json``; identity is derived afterwards and returned to the caller.
"""

import datetime
import os
from pathlib import Path

from operonsi.assets.canonical import canonical_bytes

from .digest import plan_digest, subtree_digest
from .errors import CAPSULE_MANIFEST_INVALID, CapsuleError
from .identity import make_identity, write_identity
from .paths import validate_relative

MANIFEST_SCHEMA = "capsule-manifest/1"


def capsule_id_for(plan_sha256: str) -> str:
    """``sbx1_`` + ``plan_sha256`` (CAPSULE-MANIFEST-v1 section 2)."""
    if not isinstance(plan_sha256, str) or len(plan_sha256) != 64:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "plan_sha256 must be 64 hex chars")
    return f"sbx1_{plan_sha256}"


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def _write_slice(base: Path, mapping: dict) -> None:
    from .paths import check_collisions

    try:
        check_collisions(list(mapping))
    except CapsuleError as error:
        raise CapsuleError(
            CAPSULE_MANIFEST_INVALID,
            f"{base.name}: file names collide ({error})",
        ) from error
    for relative, data in sorted(mapping.items()):
        validate_relative(relative)
        _write_bytes(base / relative, data)


def build_manifest(*, graph_sha256: str, steps, slots, sdk_sha256: str,
                   environment_lock_sha256: str, created_by: str,
                   tool_version: str, created_at: str | None = None,
                   required_dependencies=None, required_resources=None) -> dict:
    """Assemble the manifest object; no digest of the manifest itself appears."""
    created_at = created_at or datetime.datetime.now(datetime.timezone.utc).isoformat()
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "capsule": {
            "created_by": created_by,
            "created_at": created_at,
            "tool_version": tool_version,
        },
        "graph_sha256": graph_sha256,
        "steps": list(steps),
        "slots": list(slots),
        "sdk": {"required_sdk_sha256": sdk_sha256},
        "environment_lock_sha256": environment_lock_sha256,
        # D22: the capsule declares what admission must validate; the values are
        # derived from the graph/lock, never from the executor's installation.
        "required_slots": [dict(slot) for slot in slots],
        "required_dependencies": list(required_dependencies or []),
        "required_resources": list(required_resources or []),
    }
    return manifest


def default_capsules_root(destination) -> str:
    """Identity records live beside, never inside, the capsule (design section 7)."""
    from pathlib import Path as _Path

    return str(_Path(destination).resolve().parent / ".studio" / "capsules")


def stage_capsule(dest: str, *, graph: dict, steps, operators: dict, params: dict,
                  inputs: dict, environment_lock: dict, slots, sdk_sha256: str,
                  created_by: str, tool_version: str,
                  created_at: str | None = None,
                  capsules_root: str | None = None, archive_sha256: str = "",
                  trust: str = "built-local", slot_abi: int = 1,
                  asset_plan: dict | None = None) -> dict:
    """Materialise a plan tree and return ``{capsule_id, plan_sha256, identity?}``.

    ``operators`` maps package name to ``{relative_path: bytes}``; ``params`` maps step
    id to the same shape; ``inputs`` maps node id to ``{relative_path: bytes}``.
    """
    destination = Path(dest)
    if destination.exists() and any(destination.iterdir()):
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"destination {dest} is not empty")
    destination.mkdir(parents=True, exist_ok=True)

    graph_bytes = canonical_bytes(graph)
    lock_bytes = canonical_bytes(environment_lock)
    _write_bytes(destination / "graph.json", graph_bytes)
    _write_bytes(destination / "environment.lock.json", lock_bytes)

    operator_digests = {}
    for package, mapping in operators.items():
        base = destination / "operators" / package
        _write_slice(base, mapping)
        operator_digests[package] = subtree_digest(str(base))

    params_digests = {}
    for step_id, mapping in params.items():
        base = destination / "params" / step_id
        _write_slice(base, mapping)
        params_digests[step_id] = subtree_digest(str(base))

    # CAPSULE-MANIFEST-v1 keeps ``inputs/`` as original files only; the file list
    # and hashes live in the manifest instead of a second JSON index beside them.
    inputs_manifest = {}
    for node, mapping in inputs.items():
        base = destination / "inputs" / node
        _write_slice(base, mapping)
        digest = subtree_digest(str(base))
        inputs_manifest[node] = {
            "sha256": digest,
            "files": [
                {"path": f"inputs/{node}/{relative}",
                 "sha256": __import__("hashlib").sha256(data).hexdigest(),
                 "size": len(data)}
                for relative, data in sorted(mapping.items())
            ],
        }
    if asset_plan is not None:
        _write_bytes(destination / "asset-plan.json", canonical_bytes(asset_plan))

    resolved_steps = []
    for step in steps:
        step_id = step["step_id"]
        operator = step["operator"]
        if operator not in operator_digests:
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"step {step_id} has no operator")
        if step_id not in params_digests:
            # Every step carries a params tree, even when it is empty: the digest
            # must be a real tree digest, never an empty string (design section 7).
            empty = destination / "params" / step_id
            empty.mkdir(parents=True, exist_ok=True)
            params_digests[step_id] = subtree_digest(str(empty))
        inputs_node = step.get("node", step_id)
        if inputs_node not in inputs_manifest:
            empty_inputs = destination / "inputs" / inputs_node
            empty_inputs.mkdir(parents=True, exist_ok=True)
            inputs_manifest[inputs_node] = {"sha256": subtree_digest(str(empty_inputs)),
                                            "files": []}
        resolved_steps.append({
            "step_id": step_id,
            "operator": operator,
            "operator_sha256": operator_digests[operator],
            "params_sha256": params_digests[step_id],
            "inputs_sha256": inputs_manifest[inputs_node]["sha256"],
            # Additive v1 field: the exact input files and hashes for this step,
            # paths relative to the plan root.  The files themselves stay under
            # ``inputs/`` with their original names.
            "inputs": [dict(item) for item in inputs_manifest[inputs_node]["files"]],
            "effects": step.get("effects", "pure"),
        })

    lock_dependencies = environment_lock.get("dependencies") or []
    if isinstance(lock_dependencies, dict):
        lock_dependencies = list(lock_dependencies)
    required_dependencies = sorted(
        {str(dep.get("id") if isinstance(dep, dict) else dep) for dep in lock_dependencies}
    ) if lock_dependencies else []
    lock_resources = environment_lock.get("resources") or []
    if isinstance(lock_resources, dict):
        lock_resources = list(lock_resources)
    required_resources = sorted(
        {str(res.get("id") if isinstance(res, dict) else res) for res in lock_resources}
    ) if lock_resources else []

    # A ``operonsi.graph/1`` envelope declares its own ``graph_sha256``; pin that
    # declared value so the capsule graph and the manifest cannot drift.  Older
    # raw graph objects keep the canonical file digest.
    graph_sha = ""
    if isinstance(graph, dict) and isinstance(graph.get("graph"), dict):
        if graph.get("format") == "operonsi.graph/1":
            graph_sha = str(graph.get("graph_sha256") or "")
    if not graph_sha:
        graph_sha = __import__("hashlib").sha256(graph_bytes).hexdigest()
    manifest = build_manifest(
        graph_sha256=graph_sha,
        steps=resolved_steps,
        slots=slots,
        sdk_sha256=sdk_sha256,
        environment_lock_sha256=__import__("hashlib").sha256(lock_bytes).hexdigest(),
        required_dependencies=required_dependencies,
        required_resources=required_resources,
        created_by=created_by,
        tool_version=tool_version,
        created_at=created_at,
    )
    _write_bytes(destination / "manifest.json", canonical_bytes(manifest))

    plan_sha256 = plan_digest(str(destination))
    result = {"capsule_id": capsule_id_for(plan_sha256), "plan_sha256": plan_sha256}
    if not capsules_root:
        capsules_root = default_capsules_root(destination)
    identity = make_identity(
        result["capsule_id"], plan_sha256,
        created_at=manifest["capsule"]["created_at"],
        created_by=created_by, archive_sha256=archive_sha256,
        trust=trust, slot_abi=slot_abi,
    )
    write_identity(capsules_root, identity)
    result["identity"] = identity
    return result
