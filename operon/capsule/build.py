"""Capsule builder (M2 deliverables).

Creates the plan tree described by ``docs/design/sandbox-capsule.md`` section 6 and
writes ``manifest.json``; identity is derived afterwards and returned to the caller.
"""

import datetime
import os
from pathlib import Path

from operon.assets.canonical import canonical_bytes

from .digest import plan_digest, subtree_digest
from .errors import CAPSULE_MANIFEST_INVALID, CapsuleError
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
    for relative, data in sorted(mapping.items()):
        validate_relative(relative)
        _write_bytes(base / relative, data)


def build_manifest(*, graph_sha256: str, steps, slots, sdk_sha256: str,
                   environment_lock_sha256: str, created_by: str,
                   tool_version: str, created_at: str | None = None) -> dict:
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
    }
    return manifest


def stage_capsule(dest: str, *, graph: dict, steps, operators: dict, params: dict,
                  inputs: dict, environment_lock: dict, slots, sdk_sha256: str,
                  created_by: str, tool_version: str,
                  created_at: str | None = None) -> dict:
    """Materialise a plan tree and return ``{capsule_id, plan_sha256}``.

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

    inputs_manifest = {}
    for node, mapping in inputs.items():
        base = destination / "inputs" / node
        _write_slice(base, mapping)
        digest = subtree_digest(str(base))
        inputs_manifest[node] = {
            "sha256": digest,
            "files": [
                {"path": relative, "sha256": __import__("hashlib").sha256(data).hexdigest(),
                 "size": len(data)}
                for relative, data in sorted(mapping.items())
            ],
        }
    _write_bytes(destination / "inputs.json", canonical_bytes(inputs_manifest))

    resolved_steps = []
    for step in steps:
        step_id = step["step_id"]
        operator = step["operator"]
        if operator not in operator_digests:
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"step {step_id} has no operator")
        resolved_steps.append({
            "step_id": step_id,
            "operator": operator,
            "operator_sha256": operator_digests[operator],
            "params_sha256": params_digests.get(step_id, ""),
            "inputs_sha256": inputs_manifest.get(step.get("node", step_id), {}).get(
                "sha256", ""
            ),
            "effects": step.get("effects", "pure"),
        })

    manifest = build_manifest(
        graph_sha256=__import__("hashlib").sha256(graph_bytes).hexdigest(),
        steps=resolved_steps,
        slots=slots,
        sdk_sha256=sdk_sha256,
        environment_lock_sha256=__import__("hashlib").sha256(lock_bytes).hexdigest(),
        created_by=created_by,
        tool_version=tool_version,
        created_at=created_at,
    )
    _write_bytes(destination / "manifest.json", canonical_bytes(manifest))

    plan_sha256 = plan_digest(str(destination))
    return {"capsule_id": capsule_id_for(plan_sha256), "plan_sha256": plan_sha256}
