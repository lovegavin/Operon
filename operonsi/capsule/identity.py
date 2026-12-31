"""Capsule identity records (CAPSULE-MANIFEST-v1 sections 3 and 4)."""

import json
import os
from pathlib import Path

from .errors import CAPSULE_IDENTITY_MISMATCH, CAPSULE_MANIFEST_INVALID, CapsuleError

SCHEMA_ID = "capsule-identity/1"
TRUST_LEVELS = ("built-local", "imported", "returned")
CAPSULE_ID_PREFIXES = ("cap1_", "sbx1_")


def capsule_id_digest(capsule_id: object) -> str | None:
    """Return the digest carried by a current or legacy capsule id."""
    if isinstance(capsule_id, str):
        for prefix in CAPSULE_ID_PREFIXES:
            if capsule_id.startswith(prefix):
                return capsule_id[len(prefix):]
    return None


def identity_dir(capsules_root: str | os.PathLike[str], capsule_id: str) -> Path:
    """``<workspace>/.studio/capsules/<capsule_id>/`` (design section 7.1)."""
    return Path(capsules_root) / capsule_id


def identity_path(capsules_root: str | os.PathLike[str], capsule_id: str) -> Path:
    return identity_dir(capsules_root, capsule_id) / "identity.json"


def make_identity(capsule_id: str, plan_sha256: str, *, created_at: str,
                  created_by: str, archive_sha256: str = "", size: int = 0,
                  trust: str = "built-local", slot_abi: int = 1) -> dict:
    """Build the identity record; identity is derived, never self-declared."""
    digest = capsule_id_digest(capsule_id)
    if digest is None:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "capsule_id must start with cap1_ or sbx1_")
    if digest != plan_sha256:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "capsule_id does not match plan_sha256")
    if trust not in TRUST_LEVELS:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"unknown trust level {trust!r}")
    if not isinstance(size, int) or size < 0:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "identity size must be a non-negative int")
    return {
        "schema": SCHEMA_ID,
        "capsule_id": capsule_id,
        "plan_sha256": plan_sha256,
        "archive_sha256": archive_sha256,
        "size": size,
        "created_at": created_at,
        "created_by": created_by,
        "trust": trust,
        "slot_abi": int(slot_abi),
    }


def write_identity(capsules_root: str | os.PathLike[str], identity: dict) -> Path:
    """Write ``identity.json`` atomically; the record is not capsule content."""
    from operonsi.assets.canonical import canonical_bytes

    verify_identity_record_structure(identity)
    directory = identity_dir(capsules_root, identity["capsule_id"])
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "identity.json"
    temporary = directory / ".identity.json.tmp"
    temporary.write_bytes(canonical_bytes(identity))
    os.replace(temporary, path)
    return path


def verify_identity_record_structure(record: dict) -> None:
    if not isinstance(record, dict) or record.get("schema") != SCHEMA_ID:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "identity schema must be capsule-identity/1")
    capsule_id = record.get("capsule_id")
    plan = record.get("plan_sha256")
    digest = capsule_id_digest(capsule_id)
    if digest is None:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "identity capsule_id is invalid")
    if not isinstance(plan, str) or len(plan) != 64:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "identity plan_sha256 is invalid")
    if digest != plan:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "identity capsule_id digest != plan_sha256")
    if record.get("trust") not in TRUST_LEVELS:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "identity trust is invalid")
    if not isinstance(record.get("size"), int) or record["size"] < 0:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "identity size is invalid")
    if not isinstance(record.get("slot_abi"), int):
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "identity slot_abi must be an int")


def load_identity(path: str | os.PathLike[str]) -> dict:
    with open(path, "rb") as handle:
        record = json.load(handle)
    verify_identity_record_structure(record)
    return record


def verify_identity(record: dict, recomputed_plan_sha256: str, *,
                    trust: str | None = None) -> dict:
    """Compare the stored identity with the recomputed plan digest."""
    verify_identity_record_structure(record)
    if record["plan_sha256"] != recomputed_plan_sha256:
        raise CapsuleError(CAPSULE_IDENTITY_MISMATCH,
                           f"identity {record['plan_sha256']} != {recomputed_plan_sha256}")
    if trust is not None and record["trust"] != trust:
        raise CapsuleError(CAPSULE_IDENTITY_MISMATCH,
                           f"identity trust {record['trust']} != {trust}")
    return record
