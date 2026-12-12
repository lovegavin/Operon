"""``slot-manifest/1`` parsing and validation (model section 3.3)."""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
import os
from typing import Any, Mapping

from operon.protocols import protocol_id

SCHEMA_ID = protocol_id("slot-manifest")
SDK_PROTOCOL = protocol_id("operator-sdk")
SLOT_MANIFEST_FILE = "slot-manifest.json"

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
CAPABILITY_RE = re.compile(r"^(?:[a-z][a-z0-9-]*\.)?[a-z][a-z0-9_]*$")
ADAPTER_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")

LIMIT_DEFAULTS = {"max_seconds": 3600, "max_memory_mb": 4096, "max_output_mb": 64}
LIMIT_KEYS = tuple(LIMIT_DEFAULTS)


class SlotError(Exception):
    """A slot contract violation with a stable ``code`` token."""

    def __init__(
        self,
        code: str,
        message: str,
        field: str | None = None,
        detail: dict | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.detail = dict(detail or {})

    def as_dict(self) -> dict:
        body: dict = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        if self.detail:
            body["detail"] = dict(self.detail)
        return body


def invalid(message: str, field: str | None = None) -> SlotError:
    return SlotError("slot_manifest_invalid", message, field)


def version_major(version: str) -> int:
    """Return the semantic major number of ``version`` (raises on invalid)."""
    if not isinstance(version, str) or not SEMVER_RE.match(version):
        raise invalid(f"invalid semantic version: {version!r}", "version")
    return int(version.split(".", 1)[0])


def _string(document: Mapping[str, Any], key: str, *, pattern=None) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value.strip():
        raise invalid(f"{key} must be a non-empty string", key)
    if pattern is not None and not pattern.match(value):
        raise invalid(f"{key} has an invalid format: {value!r}", key)
    return value


def _timestamp(value: Any, field: str) -> str:
    if value is None:
        return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    if not isinstance(value, str):
        raise invalid(f"{field} must be an ISO-8601 string", field)
    try:
        _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise invalid(f"{field} is not an ISO-8601 timestamp: {value!r}", field) from None
    return value


def _entry(command: Any, payload_dir: Path | None) -> dict:
    if not isinstance(command, Mapping):
        raise invalid("entry must be an object", "entry")
    argv = command.get("command")
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(item, str) and item for item in argv)
    ):
        raise invalid("entry.command must be a non-empty list of strings", "entry.command")
    if command.get("mode") != "stdio":
        raise invalid("entry.mode must be 'stdio'", "entry.mode")
    if payload_dir is not None:
        first = argv[0]
        if first not in {"python", "python3", "py", "bash", "sh"}:
            candidate = Path(first)
            if not candidate.is_absolute():
                candidate = Path(payload_dir) / candidate
            if not candidate.exists():
                raise invalid(
                    f"entry.command[0] does not exist in the payload: {first}", "entry.command"
                )
    return {"command": list(argv), "mode": "stdio"}


def _capabilities(value: Any) -> list[str]:
    if not isinstance(value, list) or not value:
        raise invalid("capabilities must be a non-empty list", "capabilities")
    result: list[str] = []
    for item in value:
        if item == "*":
            result.append(item)
            continue
        if not isinstance(item, str) or not CAPABILITY_RE.match(item):
            raise invalid(f"invalid capability: {item!r}", "capabilities")
        result.append(item)
    if "*" in result:
        if len(result) != 1:
            raise invalid(
                'capabilities ["*"] must be the only entry', "capabilities"
            )
        return ["*"]
    if len(set(result)) != len(result):
        raise invalid("capabilities must not contain duplicates", "capabilities")
    return sorted(result)


def _adapter(value: Any, wildcard: bool) -> str | None:
    if value is None:
        if wildcard:
            raise invalid(
                'capabilities ["*"] requires adapter', "adapter"
            )
        return None
    if not isinstance(value, str) or not ADAPTER_RE.match(value):
        raise invalid("adapter must look like a module path", "adapter")
    if not wildcard:
        raise invalid(
            "adapter is only allowed with capabilities [\"*\"]", "adapter"
        )
    return value


def _limits(value: Any) -> dict:
    limits = dict(LIMIT_DEFAULTS)
    if value is None:
        return limits
    if not isinstance(value, Mapping):
        raise invalid("limits must be an object", "limits")
    for key, item in value.items():
        if key not in LIMIT_DEFAULTS:
            raise invalid(f"unknown limits key: {key!r}", "limits")
        if not isinstance(item, int) or isinstance(item, bool) or item <= 0:
            raise invalid(f"limits.{key} must be a positive integer", f"limits.{key}")
        limits[key] = item
    return limits


def validate_manifest(
    document: Any,
    payload_dir: str | os.PathLike[str] | None = None,
    *,
    where: str = SLOT_MANIFEST_FILE,
) -> dict:
    """Validate and normalise one ``slot-manifest/1`` document."""
    if not isinstance(document, Mapping):
        raise invalid(f"{where} must be a JSON object")
    if document.get("schema") != SCHEMA_ID:
        raise invalid(f"{where} schema must be {SCHEMA_ID!r}", "schema")
    name = _string(document, "name", pattern=NAME_RE)
    version = _string(document, "version", pattern=SEMVER_RE)
    protocol = document.get("protocol")
    if not isinstance(protocol, int) or isinstance(protocol, bool) or protocol < 1:
        raise invalid("protocol must be an integer >= 1", "protocol")
    if protocol != version_major(version):
        raise invalid(
            f"protocol {protocol} must equal the major version of {version}", "protocol"
        )
    sdk = document.get("sdk")
    if not isinstance(sdk, Mapping) or sdk.get("required") != SDK_PROTOCOL:
        raise invalid(f"sdk.required must be {SDK_PROTOCOL!r}", "sdk.required")
    entry = _entry(document.get("entry"), Path(payload_dir) if payload_dir is not None else None)
    capabilities = _capabilities(document.get("capabilities"))
    adapter = _adapter(document.get("adapter"), capabilities == ["*"])
    stateful = document.get("stateful", False)
    if not isinstance(stateful, bool):
        raise invalid("stateful must be a boolean", "stateful")
    created_at = _timestamp(document.get("created_at"), "created_at")
    built_by = _string(document, "built_by")
    result = {
        "schema": SCHEMA_ID,
        "name": name,
        "version": version,
        "protocol": protocol,
        "sdk": {"required": SDK_PROTOCOL},
        "entry": entry,
        "capabilities": capabilities,
        "stateful": stateful,
        "limits": _limits(document.get("limits")),
        "created_at": created_at,
        "built_by": built_by,
    }
    if adapter is not None:
        result["adapter"] = adapter
    return result


def canonical_manifest(manifest: Mapping[str, Any]) -> dict:
    """Return the normalised manifest used for canonical hashing."""
    result = {
        "schema": manifest["schema"],
        "name": manifest["name"],
        "version": manifest["version"],
        "protocol": manifest["protocol"],
        "sdk": dict(manifest["sdk"]),
        "entry": {"command": list(manifest["entry"]["command"]), "mode": "stdio"},
        "capabilities": list(manifest["capabilities"]),
        "stateful": bool(manifest["stateful"]),
        "limits": dict(manifest["limits"]),
        "created_at": manifest["created_at"],
        "built_by": manifest["built_by"],
    }
    if manifest.get("adapter"):
        result["adapter"] = manifest["adapter"]
    return result
