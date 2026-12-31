"""Capsule verification (CAPSULE-MANIFEST-v1 section 4)."""

import hashlib
import json

from operonsi.assets.canonical import canonical_bytes

from .digest import plan_digest, subtree_digest
from .encoding import check_plan_encoding
from .identity import CAPSULE_ID_PREFIXES, load_identity, verify_identity
from .errors import (
    CAPSULE_CONTENT_VIOLATION,
    CAPSULE_IDENTITY_MISMATCH,
    CAPSULE_MANIFEST_INVALID,
    MANIFEST_DUPLICATE_KEY,
    NEEDS_SLOT,
    CapsuleError,
)

_FORBIDDEN_MANIFEST_KEYS = {
    "capsule_id", "plan_sha256", "content_sha256", "archive_sha256", "tree_sha256",
}


def _strict_load(path: str) -> dict:
    def _pairs(pairs):
        seen = set()
        for key, _ in pairs:
            if key in seen:
                raise CapsuleError(MANIFEST_DUPLICATE_KEY, f"duplicate key {key!r}")
            seen.add(key)
        return dict(pairs)

    with open(path, "rb") as handle:
        return json.load(handle, object_pairs_hook=_pairs)


def verify_capsule(root: str, *, expected_plan_sha256: str | None = None,
                   sdk_sha256: str | None = None,
                   slot_sdk_sha256: str | None = None,
                   trust: str = "built-local",
                   identity_path: str | None = None) -> dict:
    """Recompute identity and enforce the manifest contract; fail closed."""
    manifest_path = f"{root}/manifest.json"
    manifest = _strict_load(manifest_path)
    if manifest.get("schema") != "capsule-manifest/1":
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "unsupported manifest schema")
    for key in _FORBIDDEN_MANIFEST_KEYS:
        if key in manifest:
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"manifest must not carry {key}")
    check_plan_encoding(root)
    recomputed = plan_digest(root)
    if expected_plan_sha256 is not None and recomputed != expected_plan_sha256:
        code = CAPSULE_CONTENT_VIOLATION if trust == "returned" else CAPSULE_IDENTITY_MISMATCH
        raise CapsuleError(code, f"plan digest {recomputed} != {expected_plan_sha256}")
    required_sdk = manifest.get("sdk", {}).get("required_sdk_sha256")
    if sdk_sha256 and required_sdk and sdk_sha256 != required_sdk:
        raise CapsuleError(NEEDS_SLOT, "slot SDK build does not match the capsule")
    if slot_sdk_sha256 and required_sdk and slot_sdk_sha256 != required_sdk:
        raise CapsuleError(NEEDS_SLOT, "slot presents a different SDK build")
    import os

    if identity_path is None:
        identities = os.path.join(os.path.dirname(os.path.abspath(root)), ".studio", "capsules")
        for prefix in CAPSULE_ID_PREFIXES:
            candidate = os.path.join(identities, f"{prefix}{recomputed}", "identity.json")
            if os.path.isfile(candidate):
                identity_path = candidate
                break
        if identity_path is None:
            identity_path = os.path.join(identities, f"sbx1_{recomputed}", "identity.json")
    identity = None
    if os.path.isfile(identity_path):
        identity = load_identity(identity_path)
        verify_identity(identity, recomputed, trust=trust)
    return {
        "identity": identity,
        "capsule_id": identity["capsule_id"] if identity is not None else f"sbx1_{recomputed}",
        "plan_sha256": recomputed,
        "manifest": manifest,
        "manifest_sha256": hashlib.sha256(canonical_bytes(manifest)).hexdigest(),
    }


def verify_step(root: str, manifest: dict, step_id: str,
                node: str | None = None) -> dict:
    """Recompute one step's declared digests before execution (design section 7).

    ``node`` is the graph node whose inputs the step consumes; the manifest does
    not carry it (CAPSULE-MANIFEST-v1 section 7), so the caller passes the node
    it resolved from the graph.  Defaults to ``step_id`` for the common
    one-node-per-step capsule.
    """
    steps = [step for step in manifest.get("steps", ()) if step.get("step_id") == step_id]
    if not steps:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"step {step_id} is not in the manifest")
    step = steps[0]
    operator_root = f"{root}/operators/{step['operator']}"
    operator_digest = subtree_digest(operator_root)
    if operator_digest != step.get("operator_sha256"):
        raise CapsuleError(CAPSULE_IDENTITY_MISMATCH,
                           f"operator digest changed for step {step_id}")
    params_root = f"{root}/params/{step_id}"
    inputs_root = f"{root}/inputs/{node or step_id}"
    digests = {
        "params_sha256": subtree_digest(params_root),
        "inputs_sha256": subtree_digest(inputs_root),
    }
    for field, digest in digests.items():
        if digest != step.get(field):
            raise CapsuleError(CAPSULE_IDENTITY_MISMATCH,
                               f"{field} changed for step {step_id}")
    return {"step_id": step_id, **digests}
