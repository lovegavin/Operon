"""``asset-requirements/1``: what a capsule needs, without any concrete path.

A requirements document is authored next to a graph and copied verbatim into a
capsule header; it is resolved into an ``asset-plan/1`` later by ``asset
resolve``.  The vocabulary is deliberately small and path-free: ``mount`` is a
basename exposed to the operator, and ``selector.path_hint`` is a hint the
resolver resolves under the actor's workspace.

Normative design: docs/design/OPERON-MODEL-0.0.0.md sections 5.1 and 5.2.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping

from .canonical import canonical_bytes
from .errors import AssetError

SCHEMA_ID = "asset-requirements/1"

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
KINDS = ("file", "directory", "dataset")
SELECTOR_FIELDS = (
    "path_hint",
    "format",
    "sha256",
    "media_type",
    "min_bytes",
    "max_bytes",
)
ENTRY_FIELDS = ("id", "kind", "mount", "required", "selector")

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _fail(message: str) -> AssetError:
    return AssetError("asset_requirements_invalid", message)


def empty() -> dict[str, Any]:
    """Return an empty, valid requirements document."""

    return {"schema": SCHEMA_ID, "requirements": []}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_selector(selector: Any, where: str) -> dict[str, Any]:
    if not isinstance(selector, Mapping):
        raise _fail(where + ".selector must be an object")
    unknown = sorted(set(selector) - set(SELECTOR_FIELDS))
    if unknown:
        raise _fail(where + ".selector has unknown field(s): " + ", ".join(unknown))
    result: dict[str, Any] = {}
    for field in ("path_hint", "format", "media_type"):
        if field in selector:
            value = selector[field]
            if not isinstance(value, str) or not value.strip():
                raise _fail(where + ".selector." + field + " must be a non-empty string")
            result[field] = value.strip()
    if "sha256" in selector:
        digest = selector["sha256"]
        if not isinstance(digest, str) or not _SHA256_PATTERN.fullmatch(digest):
            raise _fail(where + ".selector.sha256 must be 64 lowercase hex characters")
        result["sha256"] = digest
    for field in ("min_bytes", "max_bytes"):
        if field in selector:
            value = selector[field]
            if not _is_int(value) or value < 0:
                raise _fail(where + ".selector." + field + " must be a non-negative integer")
            result[field] = value
    if "min_bytes" in result and "max_bytes" in result:
        if result["min_bytes"] > result["max_bytes"]:
            raise _fail(where + ".selector.min_bytes must not exceed max_bytes")
    return result


def _validate_mount(mount: Any, where: str) -> str:
    if not isinstance(mount, str) or not mount.strip():
        raise _fail(where + ".mount must be a non-empty string")
    value = mount.strip()
    if "/" in value or "\\" in value or value in (".", "..") or "\x00" in value:
        raise _fail(where + ".mount must be a bare basename without '/', '\\' or '..'")
    return value


def validate_requirement(entry: Any, index: int = 0) -> dict[str, Any]:
    """Validate one requirement and return its normalized copy."""

    where = "requirements[" + str(index) + "]"
    if not isinstance(entry, Mapping):
        raise _fail(where + " must be an object")
    unknown = sorted(set(entry) - set(ENTRY_FIELDS))
    if unknown:
        raise _fail(where + " has unknown field(s): " + ", ".join(unknown))
    missing = [field for field in ("id", "kind", "mount") if field not in entry]
    if missing:
        raise _fail(where + " is missing field(s): " + ", ".join(missing))
    identifier = entry["id"]
    if not isinstance(identifier, str) or not ID_PATTERN.fullmatch(identifier):
        raise _fail(where + ".id must match " + ID_PATTERN.pattern)
    kind = entry["kind"]
    if kind not in KINDS:
        raise _fail(where + ".kind must be one of " + ", ".join(KINDS))
    mount = _validate_mount(entry["mount"], where)
    required = entry.get("required")
    if not isinstance(required, bool):
        raise _fail(where + ".required must be a boolean")
    result: dict[str, Any] = {
        "id": identifier,
        "kind": kind,
        "mount": mount,
        "required": required,
    }
    if "selector" in entry:
        result["selector"] = _validate_selector(entry["selector"], where)
    return result


def validate(document: Any) -> dict[str, Any]:
    """Validate an ``asset-requirements/1`` document and return a normalized copy."""

    if not isinstance(document, Mapping):
        raise _fail("the requirements document must be an object")
    if document.get("schema") != SCHEMA_ID:
        raise _fail("schema must be " + repr(SCHEMA_ID))
    unknown = sorted(set(document) - {"schema", "requirements"})
    if unknown:
        raise _fail("unknown top-level field(s): " + ", ".join(unknown))
    raw = document.get("requirements")
    if not isinstance(raw, list):
        raise _fail("requirements must be an array")
    entries = [validate_requirement(entry, index) for index, entry in enumerate(raw)]
    identifiers = [entry["id"] for entry in entries]
    duplicates = sorted({value for value in identifiers if identifiers.count(value) > 1})
    if duplicates:
        raise _fail("duplicate requirement id(s): " + ", ".join(duplicates))
    return {"schema": SCHEMA_ID, "requirements": entries}


def canonical(document: Any) -> bytes:
    """Canonical JSON bytes of a validated requirements document."""

    return canonical_bytes(validate(document))


def sha256(document: Any) -> str:
    """``sha256`` of the canonical requirements document."""

    return hashlib.sha256(canonical(document)).hexdigest()


def from_graph_requirements(graph: Mapping[str, Any] | None) -> dict[str, Any]:
    """Convert a graph's ``requirements`` into an ``asset-requirements/1`` document.

    The requirement entries have the same shape in both documents, so the only
    work here is validation and a stable order: entries are sorted by ``id`` so
    that the same graph always produces byte-identical requirements.
    """

    raw = []
    if isinstance(graph, Mapping):
        raw = graph.get("requirements") or []
    if not isinstance(raw, list):
        raise _fail("graph requirements must be an array")
    entries = [validate_requirement(entry, index) for index, entry in enumerate(raw)]
    entries.sort(key=lambda entry: entry["id"])
    return {"schema": SCHEMA_ID, "requirements": entries}
