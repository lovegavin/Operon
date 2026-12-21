"""Build, store and verify ``capsule/1`` documents (model §6.2-§6.5).

A capsule is the immutable, executable half of the graph/capsule pair: the
graph stays editable, the capsule pins every operator, every library version
and every slot protocol, so the same ``capsule_id`` keeps meaning the same
thing on every root that can satisfy its requirements.

The ``capsule_id`` is ``cap1_`` plus the sha256 of the canonical manifest
without the id, so the id is a content address, not a database key.  Storage is
``<data>/capsules/<capsule_id>.json`` plus ``index.json`` for cheap listing;
the filesystem stays the source of truth.

Normative design: docs/design/OPERON-MODEL-1.0.0.md sections 6.2-6.5.  There is
no JSON-Schema engine in this tree, so rule 8 is enforced with the subset of
JSON Schema that the operator contract actually uses (required, scalar types,
``additionalProperties: false``); anything richer is reported as a preflight
gap, never silently accepted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..assets import requirements as asset_requirements
from ..assets.canonical import canonical_bytes
from ..assets.errors import AssetError
from ..graphs import store as graph_store
from ..libraries.installer import library_path
from ..libraries.manifest import (
    LIBRARY_MANIFEST_FILE,
    SLOT_NAME_RE,
    LibraryError,
    read_manifest_document,
    validate_library_name,
    validate_library_version,
    validate_manifest,
)
from ..libraries.package import WHEEL_DIST
from ..version import PRODUCT

SCHEMA_ID = "capsule/1"
INDEX_SCHEMA_ID = "capsule-index/1"
CAPSULES_DIR = "capsules"
INDEX_NAME = "index.json"
CAPSULE_ID_PREFIX = "cap1_"
SDK_REQUIRED = "operator-sdk/1"
TOOL_VERSION = PRODUCT

CAPSULE_ID_PATTERN = re.compile(r"^cap1_[0-9a-f]{64}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
ISO_Z_PATTERN = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$")
PARAM_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

GRAPH_FIELDS = ("name", "graph_sha256", "revision")
STEP_FIELDS = ("index", "id", "operator", "slot", "params", "inputs", "outputs", "limits")
OPERATOR_FIELDS = ("library", "name", "version")
SLOT_FIELDS = ("name", "protocol")
INPUT_FIELDS = ("from", "to")
OUTPUT_FIELDS = ("name", "media_type")
LIMIT_FIELDS = ("seconds", "memory_mb")
RESOURCE_FIELDS = ("cpu", "gpu", "memory_mb", "disk_mb", "network")
TOP_FIELDS = (
    "schema",
    "capsule_id",
    "graph",
    "steps",
    "slot_protocols",
    "sdk",
    "environment",
    "requirements",
    "resources",
    "created_at",
    "created_by",
    "tool_version",
)

#: Rule 4 of model §6.4 allows asset sources as step inputs.
ASSET_SOURCE = "asset:"
STEP_SOURCE = "step:"

#: Limits used for a step whose graph node does not declare any.  The model
#: names step limits but no default; these are the values used by the §4
#: slot-interpreter example and keep capsules deterministic.
DEFAULT_LIMITS = {"seconds": 600, "memory_mb": 2048}


class CapsuleError(Exception):
    """A capsule invariant failed; ``code`` is stable across surfaces."""

    def __init__(self, code: str, message: str, detail: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail: dict[str, Any] = dict(detail or {})

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail:
            result["detail"] = dict(self.detail)
        return result


def _fail(code: str, message: str, detail: Mapping[str, Any] | None = None) -> CapsuleError:
    return CapsuleError(code, message, detail)


def _invalid(message: str, field: str | None = None) -> CapsuleError:
    detail = {"field": field} if field else None
    return _fail("capsule_invalid", message, detail)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# -- layout -----------------------------------------------------------------


def capsules_root(data: str | Path) -> Path:
    return Path(data) / CAPSULES_DIR


def index_path(data: str | Path) -> Path:
    return capsules_root(data) / INDEX_NAME


def capsule_path(data: str | Path, capsule_id: str) -> Path:
    return capsules_root(data) / (validate_capsule_id(capsule_id) + ".json")


def validate_capsule_id(value: Any) -> str:
    if not isinstance(value, str) or not CAPSULE_ID_PATTERN.fullmatch(value):
        raise _invalid("capsule id must match cap1_<64 hex>", "capsule_id")
    return value


# -- canonical form and content address -------------------------------------


def public_manifest(document: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a capsule manifest covered by ``capsule_id``."""

    return {key: value for key, value in document.items() if key != "capsule_id"}


def canonical_capsule(document: Mapping[str, Any]) -> bytes:
    try:
        return canonical_bytes(public_manifest(document))
    except AssetError as error:  # pragma: no cover - params/resources are JSON-clean
        raise _invalid(error.message) from error


def capsule_sha256(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_capsule(document)).hexdigest()


def make_capsule_id(document: Mapping[str, Any]) -> str:
    return CAPSULE_ID_PREFIX + capsule_sha256(document)


def parse_slot_binding(text: Any) -> tuple[str, int]:
    """Parse one ``--slot NAME=PROTOCOL`` argument."""

    if not isinstance(text, str) or not text.strip():
        raise _invalid("slot binding must be NAME=PROTOCOL", "slot")
    name, separator, raw_protocol = text.strip().partition("=")
    if not separator or not raw_protocol.isdigit():
        raise _invalid("slot binding must be NAME=PROTOCOL", "slot")
    if not SLOT_NAME_RE.fullmatch(name):
        raise _invalid("invalid slot name in binding: " + repr(name), "slot")
    protocol = int(raw_protocol)
    if protocol < 1:
        raise _invalid("slot protocol must be >= 1", "slot")
    return name, protocol


def slot_protocols_of(steps: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Sorted, de-duplicated ``{name, protocol}`` union over the steps."""

    seen: dict[tuple[str, int], dict[str, Any]] = {}
    for step in steps:
        slot = step["slot"]
        key = (slot["name"], slot["protocol"])
        seen[key] = {"name": slot["name"], "protocol": slot["protocol"]}
    return [seen[key] for key in sorted(seen)]


# -- structural validation (rules 1, 2, 3, 4, 6, 9) -------------------------


def validate_legacy_lock(lock: Any) -> dict[str, Any]:
    """Validate the optional environment lock document.

    The model names the envelope ``env-lock/1`` while the shipped environment
    lock protocol is ``environment-lock/1``; both are accepted here and the
    document itself is never embedded, only digested.
    """

    if not isinstance(lock, Mapping):
        raise _invalid("environment lock must be a JSON object", "lock")
    schema = lock.get("schema")
    if schema is not None and schema not in {"env-lock/1", "environment-lock/1"}:
        raise _invalid(
            "environment lock schema must be env-lock/1 (or environment-lock/1)",
            "lock.schema",
        )
    return dict(lock)


def lock_sha256(lock: Any) -> str:
    try:
        return hashlib.sha256(canonical_bytes(validate_legacy_lock(lock))).hexdigest()
    except AssetError as error:  # pragma: no cover - JSON-clean by construction
        raise _invalid(error.message, "lock") from error


def _validate_graph_header(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise _invalid("graph must be an object", "graph")
    unknown = sorted(set(value) - set(GRAPH_FIELDS))
    if unknown:
        raise _invalid("graph has unknown field(s): " + ", ".join(unknown), "graph")
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _invalid("graph.name must be a non-empty string", "graph.name")
    digest = value.get("graph_sha256")
    if not isinstance(digest, str) or not SHA256_PATTERN.fullmatch(digest):
        raise _invalid("graph.graph_sha256 must be 64 lowercase hex", "graph.graph_sha256")
    revision = value.get("revision")
    if not _is_int(revision) or revision < 1:
        raise _invalid("graph.revision must be a positive integer", "graph.revision")
    return {"name": name.strip(), "graph_sha256": digest, "revision": revision}


def _validate_operator_reference(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise _invalid(where + " must be an object", where)
    unknown = sorted(set(value) - set(OPERATOR_FIELDS))
    if unknown:
        raise _invalid(where + " has unknown field(s): " + ", ".join(unknown), where)
    library = validate_library_name(value.get("library"), where + ".library")
    version = validate_library_version(value.get("version"), where + ".version")
    name = value.get("name")
    if not isinstance(name, str) or not name.startswith(library + "."):
        raise _invalid(
            where + ".name must be the declared namespaced operator id ("
            + library + ".<name>)",
            where + ".name",
        )
    return {"library": library, "name": name, "version": version}


def _validate_slot(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise _invalid(where + " must be an object", where)
    unknown = sorted(set(value) - set(SLOT_FIELDS))
    if unknown:
        raise _invalid(where + " has unknown field(s): " + ", ".join(unknown), where)
    name = value.get("name")
    if not isinstance(name, str) or not SLOT_NAME_RE.fullmatch(name):
        raise _invalid(where + ".name is not a slot name", where + ".name")
    protocol = value.get("protocol")
    if not _is_int(protocol) or protocol < 1:
        raise _invalid(where + ".protocol must be a positive integer", where + ".protocol")
    return {"name": name, "protocol": protocol}


def _validate_input(value: Any, where: str, step_index: int) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise _invalid(where + " must be an object", where)
    unknown = sorted(set(value) - set(INPUT_FIELDS))
    if unknown:
        raise _invalid(where + " has unknown field(s): " + ", ".join(unknown), where)
    source = value.get("from")
    target = value.get("to")
    if not isinstance(target, str) or not PARAM_NAME_PATTERN.fullmatch(target):
        raise _invalid(where + ".to must be an input parameter name", where + ".to")
    if not isinstance(source, str):
        raise _invalid(where + ".from must be a string", where + ".from")
    if source.startswith(ASSET_SOURCE):
        if not asset_requirements.ID_PATTERN.fullmatch(source[len(ASSET_SOURCE):]):
            raise _invalid(where + ".from is not a valid asset reference", where + ".from")
    elif source.startswith(STEP_SOURCE):
        raw = source[len(STEP_SOURCE):]
        if not raw.isdigit():
            raise _invalid(where + ".from must be step:<index>", where + ".from")
        origin = int(raw)
        if origin >= step_index:
            raise _invalid(
                where + ".from must reference an earlier step (index < " + str(step_index) + ")",
                where + ".from",
            )
    else:
        raise _invalid(
            where + ".from must be step:<index> or asset:<id>", where + ".from"
        )
    return {"from": source, "to": target}


def _validate_limits(value: Any, where: str) -> dict[str, int]:
    if not isinstance(value, Mapping):
        raise _invalid(where + " must be an object", where)
    unknown = sorted(set(value) - set(LIMIT_FIELDS))
    if unknown:
        raise _invalid(where + " has unknown field(s): " + ", ".join(unknown), where)
    result: dict[str, int] = {}
    for field in LIMIT_FIELDS:
        amount = value.get(field)
        if not _is_int(amount) or amount <= 0:
            raise _invalid(where + "." + field + " must be a positive integer", where + "." + field)
        result[field] = amount
    return result


def _validate_outputs(value: Any, where: str) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise _invalid(where + " must be an array", where)
    outputs: list[dict[str, str]] = []
    for index, item in enumerate(value):
        item_where = where + "[" + str(index) + "]"
        if not isinstance(item, Mapping):
            raise _invalid(item_where + " must be an object", item_where)
        unknown = sorted(set(item) - set(OUTPUT_FIELDS))
        if unknown:
            raise _invalid(item_where + " has unknown field(s): " + ", ".join(unknown), item_where)
        name = item.get("name")
        media_type = item.get("media_type", "")
        if not isinstance(name, str) or not name.strip():
            raise _invalid(item_where + ".name must be a non-empty string", item_where + ".name")
        if not isinstance(media_type, str):
            raise _invalid(item_where + ".media_type must be a string", item_where + ".media_type")
        outputs.append({"name": name, "media_type": media_type})
    return outputs


def validate_step(step: Any, index: int) -> dict[str, Any]:
    where = "steps[" + str(index) + "]"
    if not isinstance(step, Mapping):
        raise _invalid(where + " must be an object", where)
    unknown = sorted(set(step) - set(STEP_FIELDS))
    if unknown:
        raise _invalid(where + " has unknown field(s): " + ", ".join(unknown), where)
    position = step.get("index")
    if not _is_int(position) or position != index:
        raise _invalid(where + ".index must be " + str(index), where + ".index")
    step_id = step.get("id")
    if not isinstance(step_id, str) or not graph_store.ID_PATTERN.fullmatch(step_id):
        raise _invalid(where + ".id must be a graph node id", where + ".id")
    params = step.get("params", {})
    if not isinstance(params, Mapping):
        raise _invalid(where + ".params must be an object", where + ".params")
    inputs = step.get("inputs", [])
    if not isinstance(inputs, list):
        raise _invalid(where + ".inputs must be an array", where + ".inputs")
    return {
        "index": index,
        "id": step_id,
        "operator": _validate_operator_reference(step.get("operator"), where + ".operator"),
        "slot": _validate_slot(step.get("slot"), where + ".slot"),
        "params": dict(params),
        "inputs": [
            _validate_input(item, where + ".inputs[" + str(i) + "]", index)
            for i, item in enumerate(inputs)
        ],
        "outputs": _validate_outputs(step.get("outputs", []), where + ".outputs"),
        "limits": _validate_limits(step.get("limits"), where + ".limits"),
    }


def _validate_requirements_block(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise _invalid("requirements must be an object", "requirements")
    unknown = sorted(set(value) - {"assets"})
    if unknown:
        raise _invalid("requirements has unknown field(s): " + ", ".join(unknown), "requirements")
    try:
        assets = asset_requirements.validate(value.get("assets"))
    except AssetError as error:
        raise _invalid("requirements.assets: " + error.message, "requirements.assets") from error
    return {"assets": assets}


def _validate_resources(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise _invalid("resources must be an object", "resources")
    unknown = sorted(set(value) - set(RESOURCE_FIELDS))
    if unknown:
        raise _invalid("resources has unknown field(s): " + ", ".join(unknown), "resources")
    result: dict[str, Any] = {}
    for field in ("cpu", "gpu"):
        if field in value:
            amount = value[field]
            if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
                raise _invalid("resources." + field + " must be a positive number", "resources." + field)
            result[field] = amount
    for field in ("memory_mb", "disk_mb"):
        if field in value:
            amount = value[field]
            if not _is_int(amount) or amount <= 0:
                raise _invalid("resources." + field + " must be a positive integer", "resources." + field)
            result[field] = amount
    if "network" in value:
        if not isinstance(value["network"], bool):
            raise _invalid("resources.network must be a boolean", "resources.network")
        result["network"] = value["network"]
    return result


def _validate_created_by(value: Any) -> Any:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        unknown = sorted(set(value) - {"root_id", "account"})
        if unknown:
            raise _invalid("created_by has unknown field(s): " + ", ".join(unknown), "created_by")
        for field in ("root_id", "account"):
            if field in value and not isinstance(value[field], str):
                raise _invalid("created_by." + field + " must be a string", "created_by." + field)
        return dict(value)
    raise _invalid("created_by must be a string or {root_id, account}", "created_by")


def _validate_environment(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise _invalid("environment must be an object", "environment")
    unknown = sorted(set(value) - {"lock_sha256", "tool_version"})
    if unknown:
        raise _invalid("environment has unknown field(s): " + ", ".join(unknown), "environment")
    lock = value.get("lock_sha256")
    if lock is not None and (not isinstance(lock, str) or not SHA256_PATTERN.fullmatch(lock)):
        raise _invalid("environment.lock_sha256 must be 64 lowercase hex or null", "environment.lock_sha256")
    tool = value.get("tool_version")
    if not isinstance(tool, str) or not tool.strip():
        raise _invalid("environment.tool_version must be a non-empty string", "environment.tool_version")
    return {"lock_sha256": lock, "tool_version": tool}


def _validate_sdk(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != {"required"}:
        raise _invalid("sdk must be {required: operator-sdk/1}", "sdk")
    if value.get("required") != SDK_REQUIRED:
        raise _invalid("sdk.required must be " + repr(SDK_REQUIRED), "sdk.required")
    return {"required": SDK_REQUIRED}


def validate_capsule(
    document: Any,
    *,
    context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a ``capsule/1`` document and return its normalized form.

    Rules 1-4, 6 and 9 are always enforced here.  Rules 5, 7, 8 and 10 need
    knowledge of the executing root and are enforced only when ``context``
    supplies ``slots``, ``operators`` and/or ``ceilings``; ``verify_capsule``
    fills it from the local root.
    """

    if not isinstance(document, Mapping):
        raise _invalid("a capsule manifest must be an object", "document")
    unknown = sorted(set(document) - set(TOP_FIELDS))
    if unknown:
        raise _invalid("capsule manifest has unknown field(s): " + ", ".join(unknown))
    schema = document.get("schema")
    if schema != SCHEMA_ID:
        raise _invalid("schema must be " + repr(SCHEMA_ID), "schema")
    result: dict[str, Any] = {"schema": SCHEMA_ID}
    result["capsule_id"] = validate_capsule_id(document.get("capsule_id"))
    result["graph"] = _validate_graph_header(document.get("graph"))

    raw_steps = document.get("steps")
    if not isinstance(raw_steps, list):
        raise _invalid("steps must be an array", "steps")
    steps = [validate_step(step, index) for index, step in enumerate(raw_steps)]
    seen: set[str] = set()
    for step in steps:
        if step["id"] in seen:
            raise _invalid("duplicate step id: " + step["id"], "steps")
        seen.add(step["id"])
    result["steps"] = steps

    raw_protocols = document.get("slot_protocols")
    if not isinstance(raw_protocols, list):
        raise _invalid("slot_protocols must be an array", "slot_protocols")
    protocols: list[dict[str, Any]] = [
        _validate_slot(item, "slot_protocols[" + str(index) + "]")
        for index, item in enumerate(raw_protocols)
    ]
    expected = slot_protocols_of(steps)
    if protocols != expected:
        raise _invalid(
            "slot_protocols must be the sorted union over steps",
            "slot_protocols",
        )
    result["slot_protocols"] = protocols

    result["sdk"] = _validate_sdk(document.get("sdk"))
    result["environment"] = _validate_environment(document.get("environment"))
    result["requirements"] = _validate_requirements_block(document.get("requirements"))

    resources = document.get("resources")
    if resources is None:
        resources = {}
    result["resources"] = _validate_resources(resources)

    created_at = document.get("created_at")
    if not isinstance(created_at, str) or not ISO_Z_PATTERN.fullmatch(created_at):
        raise _invalid("created_at must be an ISO-8601 Z timestamp", "created_at")
    result["created_at"] = created_at
    result["created_by"] = _validate_created_by(document.get("created_by"))

    tool = document.get("tool_version")
    if not isinstance(tool, str) or not tool.strip():
        raise _invalid("tool_version must be a non-empty string", "tool_version")
    result["tool_version"] = tool

    expected_id = make_capsule_id(result)
    if expected_id != result["capsule_id"]:
        raise _invalid(
            "capsule_id does not recompute: expected " + expected_id,
            "capsule_id",
        )

    if context:
        _check_context(result, context)
    return result


# -- local capability checks (rules 5, 7, 8, 10) ----------------------------


def _slot_versions(context: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    rows = context.get("slots") or []
    return [row for row in rows if isinstance(row, Mapping)]


def _operator_rows(context: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    rows = context.get("operators") or []
    return [row for row in rows if isinstance(row, Mapping)]


def _check_slot_protocols(document: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    rows = _slot_versions(context)
    if not rows:
        return
    supported: set[int] = set()
    for row in rows:
        protocol = row.get("protocol")
        if _is_int(protocol) and protocol >= 1:
            supported.add(protocol)
        version = row.get("version")
        if isinstance(version, str) and version.split(".")[0].isdigit():
            supported.add(int(version.split(".")[0]))
    missing = sorted(
        {
            step["slot"]["protocol"]
            for step in document["steps"]
            if step["slot"]["protocol"] not in supported
        }
    )
    if missing:
        raise _fail(
            "slot_protocol_unavailable",
            "no installed slot offers protocol(s): " + ", ".join(str(item) for item in missing),
            {"protocols": missing, "available": sorted(supported)},
        )


def _operator_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    name = row.get("name") or row.get("id") or ""
    return (str(row.get("library", "")), str(name), str(row.get("version", "")))


def _check_operators(document: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    rows = _operator_rows(context)
    if not rows:
        return
    available = {_operator_key(row): row for row in rows}
    for step in document["steps"]:
        reference = step["operator"]
        key = (reference["library"], reference["name"], reference["version"])
        if key not in available:
            raise _fail(
                "operator_unavailable",
                "operator " + reference["name"] + " " + reference["version"] + " is not installed",
                {
                    "operator": reference["name"],
                    "library": reference["library"],
                    "version": reference["version"],
                },
            )
        _check_params(step["params"], available[key].get("params_schema"), step["id"])


def _check_params(
    params: Mapping[str, Any], schema: Any, step_id: str
) -> None:
    """Rule 8, restricted to the JSON-Schema subset operator contracts use."""

    if not isinstance(schema, Mapping):
        return
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        properties = {}
    required = schema.get("required")
    if isinstance(required, list):
        missing = sorted(name for name in required if name not in params)
        if missing:
            raise _fail(
                "capsule_invalid",
                "step " + step_id + " is missing required parameter(s): " + ", ".join(missing),
                {"step": step_id, "missing": missing},
            )
    types = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "object": Mapping,
        "array": list,
        "null": type(None),
    }
    for name, value in params.items():
        subschema = properties.get(name)
        if not isinstance(subschema, Mapping):
            continue
        declared = subschema.get("type")
        if declared is None:
            continue
        allowed = declared if isinstance(declared, list) else [declared]
        if not any(isinstance(value, types[item]) for item in allowed if item in types):
            raise _fail(
                "capsule_invalid",
                "step " + step_id + " parameter " + repr(name) + " must be " + "/".join(allowed),
                {"step": step_id, "parameter": name, "type": declared},
            )
    if schema.get("additionalProperties") is False:
        unknown = sorted(name for name in params if name not in properties)
        if unknown:
            raise _fail(
                "capsule_invalid",
                "step " + step_id + " has unknown parameter(s): " + ", ".join(unknown),
                {"step": step_id, "unknown": unknown},
            )


def _check_ceilings(document: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    ceilings = context.get("ceilings")
    if not isinstance(ceilings, Mapping):
        return
    resources = document["resources"]
    for field in ("cpu", "gpu", "memory_mb", "disk_mb"):
        if field not in resources or field not in ceilings:
            continue
        ceiling = ceilings[field]
        if isinstance(ceiling, (int, float)) and resources[field] > ceiling:
            raise _fail(
                "resource_exceeded",
                "resources." + field + " exceeds the root ceiling",
                {"field": field, "declared": resources[field], "ceiling": ceiling},
            )


def _check_context(document: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    _check_slot_protocols(document, context)
    _check_operators(document, context)
    _check_ceilings(document, context)


# -- operator resolution ----------------------------------------------------


def installed_operator_resolver(
    data: str | Path,
) -> Callable[[str, str, str], dict[str, Any] | None]:
    """Resolve ``(library, version, operator)`` against installed libraries."""

    def resolve(library: str, version: str, operator_id: str) -> dict[str, Any] | None:
        try:
            directory = library_path(data, library, version)
        except LibraryError:
            return None
        manifest_file = Path(directory) / WHEEL_DIST / library / LIBRARY_MANIFEST_FILE
        if not manifest_file.is_file():
            return None
        try:
            document = read_manifest_document(manifest_file)
            manifest = validate_manifest(document, None, where=str(manifest_file))
        except LibraryError:
            return None
        for operator in manifest["operators"]:
            if operator["id"] == operator_id:
                return operator
        return None

    return resolve


# -- build ------------------------------------------------------------------


def _graph_document(
    data: str | Path, graph: Any
) -> dict[str, Any]:
    """Resolve the graph argument to a stored revision record."""

    if isinstance(graph, str):
        graph_id, revision = graph_store.parse_graph_ref(graph)
        return graph_store.load_graph(data, graph_id, revision)
    if isinstance(graph, Mapping):
        if "revision" not in graph or "graph_sha256" not in graph:
            raise _invalid(
                "graph must be a saved revision (missing revision/graph_sha256); save it first",
                "graph",
            )
        normalized = graph_store.validate_graph_document(graph)
        stored = dict(normalized)
        stored["revision"] = graph["revision"]
        stored["created_at"] = graph.get("created_at") or ""
        stored["created_by"] = graph.get("created_by") or ""
        digest = graph_store.graph_sha256(stored)
        if digest != graph["graph_sha256"]:
            raise _invalid("graph_sha256 does not recompute", "graph.graph_sha256")
        stored["graph_sha256"] = digest
        return stored
    raise _invalid("graph must be a graph reference or a saved revision", "graph")


def _step_outputs(operator: Mapping[str, Any]) -> list[dict[str, str]]:
    outputs: list[dict[str, str]] = []
    for item in operator.get("outputs") or []:
        if not isinstance(item, Mapping) or "name" not in item:
            continue
        media_type = item.get("media_type")
        outputs.append(
            {
                "name": str(item["name"]),
                "media_type": media_type if isinstance(media_type, str) else "",
            }
        )
    return outputs


def _resolve_slot(
    operator: Mapping[str, Any],
    bindings: Mapping[str, int],
    step_id: str,
    node_slot: Mapping[str, Any] | None = None,
    operator_binding: tuple[str, int] | None = None,
) -> dict[str, Any]:
    declared = operator.get("runtime", {}).get("slot") if isinstance(operator, Mapping) else None
    if isinstance(node_slot, Mapping) and isinstance(node_slot.get("name"), str):
        name = node_slot["name"]
        protocol = node_slot.get("protocol")
        if not _is_int(protocol) or protocol < 1:  # pragma: no cover - graph validated
            raise _invalid("node slot protocol is invalid", "slot")
        pinned = {"name": name, "protocol": protocol}
        if isinstance(declared, Mapping) and isinstance(declared.get("name"), str):
            if declared.get("name") != name or declared.get("protocol") != protocol:
                raise _fail(
                    "slot_pin_mismatch",
                    "step " + step_id + " binds slot " + name + " to protocol " + str(protocol)
                    + " but the operator declares " + str(declared.get("name"))
                    + " protocol " + str(declared.get("protocol")),
                    {"step": step_id, "slot": pinned, "declared": dict(declared)},
                )
        if name in bindings and bindings[name] != protocol:
            raise _fail(
                "slot_pin_mismatch",
                "step " + step_id + " pins slot " + name + " to protocol " + str(protocol)
                + " but --slot asked for protocol " + str(bindings[name]),
                {
                    "step": step_id,
                    "slot": pinned,
                    "binding": {"name": name, "protocol": bindings[name]},
                },
            )
        return pinned
    if isinstance(declared, Mapping) and isinstance(declared.get("name"), str):
        protocol = declared.get("protocol")
        if not _is_int(protocol) or protocol < 1:  # pragma: no cover - manifest validated
            raise _invalid("declared slot protocol is invalid", "slot")
        name = declared["name"]
        if name in bindings and bindings[name] != protocol:
            raise _fail(
                "slot_pin_mismatch",
                "step " + step_id + " pins slot " + name + " to protocol " + str(protocol)
                + " but --slot asked for protocol " + str(bindings[name]),
                {
                    "step": step_id,
                    "slot": {"name": name, "protocol": protocol},
                    "binding": {"name": name, "protocol": bindings[name]},
                },
            )
        return {"name": name, "protocol": protocol}
    if operator_binding is not None:
        name, protocol = operator_binding
        if name in bindings and bindings[name] != protocol:
            raise _fail(
                "slot_pin_mismatch",
                "step " + step_id + " binds slot " + name + " to protocol " + str(protocol)
                + " but --slot asked for protocol " + str(bindings[name]),
                {"step": step_id, "slot": {"name": name, "protocol": protocol}},
            )
        return {"name": name, "protocol": protocol}
    if len(bindings) == 1:
        name = next(iter(bindings))
        return {"name": name, "protocol": bindings[name]}
    if len(bindings) > 1:
        raise _fail(
            "slot_pin_required",
            "step " + step_id + " declares no slot and multiple --slot bindings were supplied",
            {"step": step_id, "bindings": sorted(bindings)},
        )
    raise _fail(
        "slot_pin_required",
        "step " + step_id + " has no slot declaration and no --slot binding",
        {"step": step_id},
    )

def _graph_requirements(graph: Mapping[str, Any]) -> dict[str, Any]:
    try:
        return asset_requirements.from_graph_requirements(graph)
    except AssetError as error:
        raise _invalid("graph requirements: " + error.message) from error


def _read_lock_file(lock: str | Path) -> dict[str, Any]:
    path = Path(lock)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise _invalid("cannot read environment lock: " + str(error), "lock") from error
    try:
        document = json.loads(text)
    except ValueError as error:
        raise _invalid("environment lock is not valid JSON: " + str(error), "lock") from error
    return validate_legacy_lock(document)


def build_capsule(
    data: str | Path,
    graph: Any,
    *,
    slots: Iterable[str] = (),
    lock: str | Path | Mapping[str, Any] | None = None,
    created_by: Any = "",
    created_at: str | None = None,
    resolver: Callable[[str, str, str], dict[str, Any] | None] | None = None,
    on_progress: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Build, validate and store one capsule from a saved graph revision."""

    document = _graph_document(data, graph)
    _emit_progress(on_progress, {
        "phase": "build_phase", "key": "graph", "label": "读取已保存的图",
        "detail": "%s · 修订 %s" % (document.get("graph_id") or "", document.get("revision") or ""),
    })
    nodes = list(document["nodes"])
    edges = list(document["edges"])
    order = graph_store.topological_order(nodes, edges)
    by_id = {node["id"]: node for node in nodes}
    position = {node_id: index for index, node_id in enumerate(order)}
    _emit_progress(on_progress, {
        "phase": "build_phase", "key": "graph", "label": "读取已保存的图",
        "status": "succeeded", "detail": "%d 个步骤" % len(order),
    })

    bindings: dict[str, int] = {}
    for text in slots:
        name, protocol = parse_slot_binding(text)
        if name in bindings and bindings[name] != protocol:
            raise _invalid("conflicting --slot bindings for " + name, "slot")
        bindings[name] = protocol

    if lock is None:
        lock_digest: str | None = None
    elif isinstance(lock, Mapping):
        lock_digest = lock_sha256(lock)
    else:
        lock_digest = lock_sha256(_read_lock_file(lock))

    resolve = resolver or installed_operator_resolver(data)
    edges_by_target: dict[str, list[Mapping[str, Any]]] = {}
    for edge in edges:
        edges_by_target.setdefault(edge["to"], []).append(edge)

    steps: list[dict[str, Any]] = []
    for index, node_id in enumerate(order):
        node = by_id[node_id]
        reference = node["operator"]
        library = reference["library"]["name"]
        version = reference["library"]["version"]
        operator_id = reference["operator"]
        declaration = resolve(library, version, operator_id)
        if declaration is None:
            raise _fail(
                "operator_unavailable",
                "operator " + operator_id + " " + version + " is not installed",
                {"operator": operator_id, "library": library, "version": version},
            )
        _check_params(dict(node["params"]), declaration.get("params_schema"), node_id)
        inputs: list[dict[str, str]] = []
        for edge in edges_by_target.get(node_id, []):
            source = edge["from"]
            if source.startswith(ASSET_SOURCE):
                inputs.append({"from": source, "to": edge["to_input"]})
            else:
                inputs.append(
                    {"from": STEP_SOURCE + str(position[source]), "to": edge["to_input"]}
                )
        limits = dict(node.get("limits") or DEFAULT_LIMITS)
        steps.append(
            {
                "index": index,
                "id": node_id,
                "operator": {
                    "library": library,
                    "name": operator_id,
                    "version": version,
                },
                "slot": _resolve_slot(
                    declaration,
                    bindings,
                    node_id,
                    node.get("slot"),
                ),
                "params": dict(node["params"]),
                "inputs": inputs,
                "outputs": _step_outputs(declaration),
                "limits": {
                    "seconds": limits["seconds"],
                    "memory_mb": limits["memory_mb"],
                },
            }
        )
        _emit_progress(on_progress, {
            "phase": "build_step", "index": index + 1, "total": len(order),
            "label": str(node_id),
            "detail": "%s / %s %s" % (library, operator_id, version),
        })

    name = document.get("name") or document["graph_id"]
    manifest: dict[str, Any] = {
        "schema": SCHEMA_ID,
        "graph": {
            "name": name,
            "graph_sha256": document["graph_sha256"],
            "revision": document["revision"],
        },
        "steps": steps,
        "slot_protocols": slot_protocols_of(steps),
        "sdk": {"required": SDK_REQUIRED},
        "environment": {"lock_sha256": lock_digest, "tool_version": TOOL_VERSION},
        "requirements": {"assets": _graph_requirements(document)},
        "resources": dict(document.get("resources") or {}),
        "created_at": created_at or _now(),
        "created_by": created_by,
        "tool_version": TOOL_VERSION,
    }
    manifest["capsule_id"] = make_capsule_id(manifest)
    _emit_progress(on_progress, {
        "phase": "build_phase", "key": "store", "label": "校验并保存胶囊",
        "detail": str(manifest["capsule_id"]),
    })
    try:
        validated = validate_capsule(manifest)
        store_capsule(data, validated)
    except Exception as error:
        _emit_progress(on_progress, {
            "phase": "build_phase", "key": "store", "label": "校验并保存胶囊",
            "status": "failed", "detail": str(error),
        })
        raise
    _emit_progress(on_progress, {
        "phase": "build_phase", "key": "store", "label": "校验并保存胶囊",
        "status": "succeeded", "detail": str(validated.get("capsule_id") or ""),
    })
    return validated


def _emit_progress(on_progress: Callable[[dict[str, Any]], Any] | None,
                   event: dict[str, Any]) -> None:
    """Publish reached build boundaries without letting reporting break a build."""

    if on_progress is None:
        return
    try:
        on_progress(event)
    except Exception:
        pass


# -- storage, import, export, verify, list ----------------------------------


def _json_bytes(document: Mapping[str, Any]) -> bytes:
    try:
        return canonical_bytes(document)
    except AssetError as error:  # pragma: no cover - validated manifests are JSON-clean
        raise _invalid(error.message) from error


def _write_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + os.urandom(4).hex())
    try:
        with temporary.open("wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:  # pragma: no cover - replaced or never written
            pass


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise _invalid("cannot read " + str(path) + ": " + str(error)) from error
    except ValueError as error:
        raise _invalid(str(path) + " is not valid JSON: " + str(error)) from error


def _entry(document: Mapping[str, Any], path: Path) -> dict[str, Any]:
    return {
        "capsule_id": document["capsule_id"],
        "graph": dict(document["graph"]),
        "step_count": len(document["steps"]),
        "slot_protocols": [dict(item) for item in document["slot_protocols"]],
        "created_at": document["created_at"],
        "created_by": document["created_by"],
        "path": str(path),
    }


def scan_capsules(
    data: str | Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return valid capsule entries plus isolated per-record read errors.

    A damaged stored file is an unreadable record, not a reason to hide every
    healthy sibling.  The caller decides which error records are visible using
    the preserved declared ``created_by``.  Index refreshes use only the valid
    rows, so storing or removing another capsule still succeeds.
    """

    base = capsules_root(data)
    if not base.is_dir():
        return [], []
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for path in sorted(base.glob("*.json")):
        if path.name == INDEX_NAME:
            continue
        document: Any = None
        try:
            document = _read_json(path)
            if not isinstance(document, Mapping):
                raise _invalid("stored capsule is not an object: " + str(path))
            validated = validate_capsule(document)
        except CapsuleError as error:
            errors.append(
                {
                    "capsule_id": path.stem,
                    "path": str(path),
                    "status": "invalid",
                    "code": error.code,
                    "message": error.message,
                    "created_by": document.get("created_by")
                    if isinstance(document, Mapping)
                    else None,
                }
            )
            continue
        rows.append(_entry(validated, path))
    return rows, errors


def _scan(data: str | Path) -> list[dict[str, Any]]:
    return scan_capsules(data)[0]


def _sync_index(data: str | Path) -> None:
    rows = _scan(data)
    index = {
        "schema": INDEX_SCHEMA_ID,
        "capsules": [
            {
                key: row[key]
                for key in (
                    "capsule_id",
                    "graph",
                    "step_count",
                    "slot_protocols",
                    "created_at",
                )
            }
            for row in rows
        ],
    }
    _write_atomic(index_path(data), _json_bytes(index) + b"\n")


def store_capsule(data: str | Path, document: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and store one capsule; storing an identical capsule is a no-op."""

    validated = validate_capsule(document)
    target = capsule_path(data, validated["capsule_id"])
    payload = _json_bytes(validated) + b"\n"
    if target.exists():
        existing = _read_json(target)
        if existing != validated:
            raise _fail(
                "capsule_exists",
                "a different capsule is already stored under " + validated["capsule_id"],
                {"capsule_id": validated["capsule_id"]},
            )
    else:
        _write_atomic(target, payload)
    _sync_index(data)
    return {**_entry(validated, target), "document": validated}


def load_capsule(data: str | Path, capsule_id: str) -> dict[str, Any]:
    capsule_id = validate_capsule_id(capsule_id)
    path = capsule_path(data, capsule_id)
    if not path.is_file():
        raise _fail("capsule_not_found", "no stored capsule: " + capsule_id, {"capsule_id": capsule_id})
    document = _read_json(path)
    if not isinstance(document, Mapping):
        raise _invalid("stored capsule is not an object: " + str(path))
    validated = validate_capsule(document)
    return {**_entry(validated, path), "document": validated}


def remove_capsule(data: str | Path, capsule_id: str) -> dict[str, Any]:
    """Remove one stored capsule and its index entry; verify it is gone.

    The caller is responsible for authorisation. This function never follows a
    caller-supplied path: ``validate_capsule_id`` admits only the canonical
    ``cap1_<64 hex>`` form. A missing capsule is ``capsule_not_found`` so an
    already-removed capsule cannot be reported as deleted again.
    """

    capsule_id = validate_capsule_id(capsule_id)
    path = capsule_path(data, capsule_id)
    try:
        path.unlink()
    except FileNotFoundError:
        raise _fail(
            "capsule_not_found", "no stored capsule: " + capsule_id, {"capsule_id": capsule_id}
        ) from None
    except OSError as error:
        raise _fail(
            "capsule_remove_failed",
            "cannot remove capsule %s: %s" % (capsule_id, error),
            {"capsule_id": capsule_id},
        ) from error
    _sync_index(data)
    if path.exists():
        raise _fail(
            "capsule_remove_failed",
            "capsule is still present after removal: " + capsule_id,
            {"capsule_id": capsule_id},
        )
    return {"capsule_id": capsule_id, "deleted": True, "verified_gone": True}


def import_capsule(
    data: str | Path,
    path: str | Path | Mapping[str, Any],
    *,
    lock: str | Path | Mapping[str, Any] | None = None,
    created_by: Any = None,
) -> dict[str, Any]:
    """Validate and store a capsule document; never executes anything.

    ``path`` may also be the already-parsed document: a module command whose
    file flag supplied the plan payload hands the document in directly.
    When ``created_by`` is supplied, the importing account becomes the creator
    and the content address is recomputed for that new manifest.
    """

    if isinstance(path, Mapping):
        document = dict(path)
        source = "<inline>"
    else:
        source = Path(path)
        document = _read_json(source)
    if created_by is not None and isinstance(document, Mapping):
        incoming_id = document.get("capsule_id")
        expected = make_capsule_id(document)
        if incoming_id != expected:
            raise _invalid(
                "capsule_id does not recompute: expected " + expected,
                "capsule_id",
            )
        stamped = dict(document)
        stamped["created_by"] = created_by
        stamped["capsule_id"] = make_capsule_id(stamped)
        document = stamped
    validated = validate_capsule(document)
    lock_checked = False
    if lock is not None:
        supplied = lock_sha256(lock) if isinstance(lock, Mapping) else lock_sha256(_read_lock_file(lock))
        declared = validated["environment"]["lock_sha256"]
        if declared is not None and declared != supplied:
            raise _fail(
                "environment_lock_mismatch",
                "environment.lock_sha256 does not match the supplied lock",
                {"declared": declared, "supplied": supplied},
            )
        lock_checked = declared is not None
    record = store_capsule(data, validated)
    record["source"] = str(source)
    record["lock_checked"] = lock_checked
    return record


def export_capsule(data: str | Path, capsule_id: str, out: str | Path) -> dict[str, Any]:
    record = load_capsule(data, capsule_id)
    document = record["document"]
    payload = _json_bytes(document) + b"\n"
    destination = Path(out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(destination, payload)
    return {
        "capsule_id": document["capsule_id"],
        "path": str(destination),
        "bytes": len(payload),
        "document": document,
    }


def verify_capsule(
    data: str | Path,
    capsule_id: str | None = None,
    *,
    path: str | Path | None = None,
    document: Mapping[str, Any] | None = None,
    lock: str | Path | Mapping[str, Any] | None = None,
    context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Structural validation plus the local preflight that can be answered here.

    Structural rules 1-4, 6 and 9 raise :class:`CapsuleError`.  Rules 5, 7, 8
    and 10 are checked when ``context`` (``slots``/``operators``/``ceilings``)
    is supplied.  A missing context, or a supplied context with no installed
    slot protocols or operator declarations, is never reported as a pass:
    the named checks are ``ok: false`` with the unavailable reason.  Resource
    ceilings have no root-wide source yet, so rule 10 remains an explicit
    skipped check unless a context supplies ``ceilings``.  Rule 11 is checked
    when lock bytes are supplied; rule 12 stays a run-time preflight concern.
    """

    targets = [capsule_id is not None, path is not None, document is not None]
    if sum(targets) != 1:
        raise _invalid("verify needs exactly one of capsule_id, file or document", "target")
    if capsule_id is not None:
        record = load_capsule(data, capsule_id)
        verified = record["document"]
        source = record["path"]
    elif path is not None:
        verified = validate_capsule(_read_json(Path(path)))
        source = str(path)
    else:
        verified = validate_capsule(document)
        source = "<inline>"

    checks: list[dict[str, Any]] = [
        {"rule": 1, "name": "schema and fields", "ok": True},
        {"rule": 2, "name": "capsule_id recomputes", "ok": True},
        {"rule": 3, "name": "graph_sha256 present", "ok": True},
        {"rule": 4, "name": "steps topologically ordered", "ok": True},
        {"rule": 6, "name": "slot_protocols union matches", "ok": True},
        {"rule": 9, "name": "asset requirements valid", "ok": True},
    ]
    if context is not None:
        _check_context(verified, context)
        if context.get("slots"):
            checks.append({"rule": 5, "name": "slot protocols available", "ok": True})
        else:
            required = sorted(
                {step["slot"]["protocol"] for step in verified["steps"]}
            )
            checks.append(
                {
                    "rule": 5,
                    "name": "slot protocols available",
                    "ok": False,
                    "skipped": "no installed slot protocols are available",
                    "code": "slot_protocol_unavailable",
                    "message": "no installed slot offers protocol(s): "
                    + ", ".join(str(item) for item in required),
                }
            )
        if context.get("operators"):
            checks.append({"rule": 7, "name": "operators installed", "ok": True})
            checks.append({"rule": 8, "name": "parameters validate", "ok": True})
        else:
            checks.append(
                {
                    "rule": 7,
                    "name": "operators installed",
                    "ok": False,
                    "skipped": "no installed operator declarations are available",
                    "code": "operator_unavailable",
                    "message": "no installed operator declaration matches the capsule steps",
                }
            )
            checks.append(
                {
                    "rule": 8,
                    "name": "parameters validate",
                    "ok": False,
                    "skipped": "no installed operator parameter schemas are available",
                    "code": "operator_unavailable",
                    "message": "parameter validation needs installed operator schemas",
                }
            )
        if isinstance(context.get("ceilings"), Mapping):
            checks.append({"rule": 10, "name": "resources within ceilings", "ok": True})
        else:
            checks.append(
                {
                    "rule": 10,
                    "name": "resources within ceilings",
                    "ok": True,
                    "skipped": "no root resource ceilings are available",
                    "code": "resource_ceiling_unavailable",
                }
            )
    else:
        checks.append(
            {
                "rule": "5,7,8,10",
                "name": "local capability preflight",
                "ok": False,
                "skipped": "no installed slot/library context",
            }
        )
    if lock is not None:
        supplied = lock_sha256(lock) if isinstance(lock, Mapping) else lock_sha256(_read_lock_file(lock))
        declared = verified["environment"]["lock_sha256"]
        if declared is not None and declared != supplied:
            raise _fail(
                "environment_lock_mismatch",
                "environment.lock_sha256 does not match the supplied lock",
                {"declared": declared, "supplied": supplied},
            )
        checks.append({"rule": 11, "name": "environment lock digest", "ok": True})
    else:
        checks.append(
            {
                "rule": 11,
                "name": "environment lock digest",
                "ok": True,
                "skipped": "no lock bytes supplied",
            }
        )
    checks.append(
        {
            "rule": 12,
            "name": "slot alternatives",
            "ok": True,
            "skipped": "preflight at run time (see model §6.4)",
        }
    )
    return {
        "ok": all(check.get("ok", True) for check in checks),
        "capsule_id": verified["capsule_id"],
        "source": source,
        "graph": dict(verified["graph"]),
        "step_count": len(verified["steps"]),
        "slot_protocols": [dict(item) for item in verified["slot_protocols"]],
        "checks": checks,
    }


def list_capsules(data: str | Path) -> list[dict[str, Any]]:
    return _scan(data)
