"""``environment.lock.json``: the single definition of a healthy environment.

A lock names the interpreter build (id + sha256), the full dependency
fingerprint (id, version, sha256) and resource shas. A lock that only names a
python tag is rejected (design §10, M1).
"""

from __future__ import annotations

import hashlib
from typing import Any, Iterable, Mapping

from .canonical import canonical_bytes
from .errors import AssetError
from .manifest import AssetManifest, resolve_requires, select_entry

SCHEMA_ID = "environment-lock/1"
_HEX = set("0123456789abcdef")


def _fail(message: str, code: str = "environment_incomplete") -> AssetError:
    return AssetError(code, message)


def _sha(entry: Mapping[str, Any]) -> str:
    value = entry.get("sha256")
    if not isinstance(value, str) or len(value) != 64 or any(ch not in _HEX for ch in value):
        raise _fail(f"asset {entry.get('id')!r} has no sha256")
    return value


def _summary(entry: Mapping[str, Any]) -> dict[str, Any]:
    summary = {"id": entry["id"], "version": entry["version"], "sha256": _sha(entry)}
    if entry.get("kind"):
        summary["kind"] = entry["kind"]
    return summary


def build_environment_lock(
    manifest: AssetManifest | Mapping[str, Any],
    interpreter_id: str,
    dependency_ids: Iterable[str] = (),
    resource_ids: Iterable[str] = (),
    platforms: Iterable[str] = (),
    platform: str = "any",
) -> dict[str, Any]:
    """Derive a lock from a verified manifest.

    Dependencies/resources are expanded through ``requires`` so the lock is a
    closed description: nothing a step needs may be missing from it.
    """

    document = manifest.document if isinstance(manifest, AssetManifest) else manifest
    interpreter = select_entry(document, interpreter_id, platform)
    if interpreter.get("kind") != "interpreter":
        raise _fail(f"{interpreter_id!r} is not an interpreter entry")

    deps: list[Mapping[str, Any]] = []
    resources: list[Mapping[str, Any]] = []
    for asset_id in dependency_ids:
        for entry in resolve_requires(document, asset_id, platform):
            if entry.get("kind") == "dependency-set" and entry not in deps:
                deps.append(entry)
            elif entry.get("kind") == "resource" and entry not in resources:
                resources.append(entry)
    for asset_id in resource_ids:
        for entry in resolve_requires(document, asset_id, platform):
            if entry.get("kind") == "resource" and entry not in resources:
                resources.append(entry)

    info = interpreter.get("interpreter", {})
    lock: dict[str, Any] = {
        "schema": SCHEMA_ID,
        "interpreter": {
            "id": interpreter["id"],
            "version": interpreter["version"],
            "sha256": _sha(interpreter),
        },
        "dependencies": [_summary(entry) for entry in deps],
        "resources": [_summary(entry) for entry in resources],
        "platforms": sorted({platform} if platform != "any" else set(platforms)),
    }
    if isinstance(info, Mapping):
        if info.get("python"):
            lock["interpreter"]["python"] = str(info["python"])
        if info.get("abi_tag"):
            lock["interpreter"]["abi_tag"] = str(info["abi_tag"])
    for item in lock["dependencies"]:
        item["wheel_sha256"] = _sha(item)
    lock_id_input = {k: v for k, v in lock.items() if k != "fingerprint"}
    lock["lock_id"] = hashlib.sha256(canonical_bytes(lock_id_input)).hexdigest()
    lock["fingerprint"] = "sha256:" + hashlib.sha256(canonical_bytes(lock)).hexdigest()
    validate_lock(lock)
    return lock


def validate_lock(lock: Mapping[str, Any]) -> None:
    if not isinstance(lock, Mapping) or lock.get("schema") != SCHEMA_ID:
        raise _fail(f"lock schema must be {SCHEMA_ID}")
    interpreter = lock.get("interpreter")
    if not isinstance(interpreter, Mapping):
        raise _fail("lock has no interpreter record")
    _sha(interpreter)
    if not isinstance(interpreter.get("python"), str) or not interpreter["python"]:
        raise _fail("lock does not record the interpreter python tag")
    for field in ("dependencies", "resources"):
        items = lock.get(field)
        if not isinstance(items, (list, tuple)):
            raise _fail(f"lock {field} must be a list")
        for item in items:
            if not isinstance(item, Mapping):
                raise _fail(f"lock {field} item must be an object")
            _sha(item)
            if not item.get("id") or not item.get("version"):
                raise _fail(f"lock {field} item needs id and version")
    lock_id = lock.get("lock_id")
    if not isinstance(lock_id, str) or len(lock_id) != 64:
        raise _fail("lock has no lock_id")
    expected_id = hashlib.sha256(
        canonical_bytes({k: v for k, v in lock.items()
                         if k not in ("lock_id", "fingerprint")})
    ).hexdigest()
    if lock_id != expected_id:
        raise _fail("lock_id does not match its content")
    for item in lock["dependencies"]:
        _require_hex_field(item.get("wheel_sha256"), "dependency wheel_sha256")
    fingerprint = lock.get("fingerprint")
    if fingerprint is not None:
        expected = "sha256:" + hashlib.sha256(
            canonical_bytes({k: v for k, v in lock.items() if k != "fingerprint"})
        ).hexdigest()
        if fingerprint != expected:
            raise _fail("lock fingerprint does not match its content")


def _require_hex_field(value: Any, name: str) -> None:
    if not isinstance(value, str) or len(value) != 64 or any(ch not in _HEX for ch in value):
        raise _fail(f"lock {name} must be 64 hex chars")
