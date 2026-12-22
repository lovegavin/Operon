"""Manifest contract for installed operator libraries (``operator-sdk/1``).

A library is a separately installed wheel: it carries its own semantic version,
publishes one or more namespaced operators and vendors the third-party code it
needs.  The root never imports library code; it validates the declarations in
``library.json`` and hands execution to a slot interpreter.

Validation is pure: :func:`validate_manifest` only reads payload files when a
payload tree is supplied (build and install), so the same function serves the
manifest reader, the wheel builder and the installer.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from operon.protocols import protocol_id

SCHEMA_ID = protocol_id("operator-sdk")
LIBRARY_MANIFEST_FILE = "library.json"
VENDOR_DIR = "vendor"
DEFAULT_REQUIRES = {"python": ">=3.10", "sdk": SCHEMA_ID}

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
# Same grammar the slots product accepts: build metadata is allowed but, as in
# semver, it never participates in ordering.
SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
OPERATOR_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
VENDOR_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SLOT_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_JSON_TYPES = frozenset(
    {"object", "array", "string", "number", "integer", "boolean", "null"}
)
_OPERATOR_KEYS = ("id", "title", "entry", "params_schema", "outputs", "artifacts", "runtime")


class LibraryError(Exception):
    """A library declaration, wheel or installed state is invalid."""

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


def invalid(message: str, field: str | None = None) -> LibraryError:
    """Return a ``library_manifest_invalid`` error with a stable field path."""

    return LibraryError("library_manifest_invalid", message, field)


def validate_library_name(value: Any, field: str = "name") -> str:
    """Validate a library distribution name (lowercase, hyphenated)."""

    if not isinstance(value, str) or not NAME_RE.fullmatch(value):
        raise LibraryError(
            "library_name_invalid",
            f"invalid library name: {value!r} (expected {NAME_RE.pattern})",
            field,
        )
    return value


def validate_library_version(value: Any, field: str = "version") -> str:
    """Validate a library semantic version (``MAJOR.MINOR.PATCH`` plus suffixes)."""

    if not isinstance(value, str) or not SEMVER_RE.fullmatch(value):
        raise LibraryError(
            "library_version_invalid",
            f"invalid library version: {value!r} (expected MAJOR.MINOR.PATCH)",
            field,
        )
    return value


def _json_copy(value: Any, field: str) -> Any:
    """Return a JSON-clean deep copy, or fail with a field-bearing error."""

    try:
        return json.loads(json.dumps(value, ensure_ascii=False))
    except (TypeError, ValueError) as exc:
        raise invalid(f"{field} must be JSON-serialisable: {exc}", field) from None


def _split_entry(value: Any, field: str) -> tuple[str, str]:
    """Split ``pkg.module.attr`` or ``pkg.module:attr`` into module and attribute."""

    if not isinstance(value, str) or not value.strip():
        raise invalid("operator entry must be a non-empty dotted import path", field)
    text = value.strip()
    if ":" in text:
        module_text, _, attribute = text.partition(":")
    else:
        module_text, _, attribute = text.rpartition(".")
    parts = module_text.split(".") if module_text else []
    if not attribute or not _IDENTIFIER_RE.match(attribute):
        raise invalid("operator entry must end in a Python identifier", field)
    if not parts or any(not _IDENTIFIER_RE.match(part) for part in parts):
        raise invalid("operator entry module must be a dotted Python identifier", field)
    return ".".join(parts), attribute


def _operator_entry(
    value: Any, field: str, payload_files: Mapping[str, bytes] | None
) -> str:
    """Validate the entry path and, when a payload exists, prove it resolves."""

    module, attribute = _split_entry(value, field)
    if payload_files is not None:
        relative = module.replace(".", "/")
        source: bytes | None = None
        for candidate in (f"{relative}.py", f"{relative}/__init__.py"):
            if candidate in payload_files:
                source = payload_files[candidate]
                break
        if source is None:
            raise invalid(f"entry module is missing from the payload: {module}", field)
        try:
            text = source.decode("utf-8")
        except UnicodeDecodeError:
            raise invalid(f"entry module is not UTF-8: {module}", field) from None
        if not re.search(rf"\b{re.escape(attribute)}\b", text):
            raise invalid(
                f"entry attribute is missing from module {module}: {attribute}", field
            )
    return f"{module}.{attribute}"


def _params_schema(value: Any, field: str) -> Any:
    """Validate the operator parameter contract (a JSON Schema object)."""

    schema = _json_copy(value, field)
    if not isinstance(schema, Mapping):
        raise invalid("params_schema must be a JSON Schema object", field)
    if schema.get("type") != "object":
        raise invalid("params_schema must declare type 'object'", f"{field}.type")
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        raise invalid(
            "params_schema must declare a properties object", f"{field}.properties"
        )
    for key, subschema in properties.items():
        subfield = f"{field}.properties.{key}"
        if not isinstance(key, str):
            raise invalid("property names must be strings", f"{field}.properties")
        if not isinstance(subschema, Mapping):
            raise invalid("property schema must be an object", subfield)
        declared = subschema.get("type")
        if declared is not None:
            types = declared if isinstance(declared, list) else [declared]
            if not types or any(
                not isinstance(item, str) or item not in _JSON_TYPES for item in types
            ):
                raise invalid(
                    f"property schema type must be one of {sorted(_JSON_TYPES)}",
                    f"{subfield}.type",
                )
    required = schema.get("required")
    if required is not None:
        if not isinstance(required, list) or any(
            not isinstance(item, str) for item in required
        ):
            raise invalid(
                "params_schema.required must be a list of property names",
                f"{field}.required",
            )
        missing = sorted(item for item in required if item not in properties)
        if missing:
            raise invalid(
                f"params_schema.required names unknown properties: {', '.join(missing)}",
                f"{field}.required",
            )
    return schema


def _runtime(value: Any, field: str) -> dict:
    """Validate the slot requirement owned by an operator."""

    if value is None:
        raise invalid(
            "runtime must declare the operator's slot requirement",
            field,
        )
    if not isinstance(value, Mapping):
        raise invalid("runtime must be an object", field)
    unknown = sorted(set(value) - {"slot"})
    if unknown:
        raise invalid(f"unsupported runtime keys: {', '.join(unknown)}", f"{field}.{unknown[0]}")
    slot = value.get("slot")
    if slot is None:
        raise invalid(
            "runtime.slot must declare the operator's slot requirement",
            f"{field}.slot",
        )
    if not isinstance(slot, Mapping):
        raise invalid("runtime.slot must be an object", f"{field}.slot")
    name = slot.get("name")
    if not isinstance(name, str) or not SLOT_NAME_RE.fullmatch(name):
        raise invalid(f"runtime.slot.name is invalid: {name!r}", f"{field}.slot.name")
    protocol = slot.get("protocol")
    if not isinstance(protocol, int) or isinstance(protocol, bool) or protocol < 1:
        raise invalid(
            "runtime.slot.protocol must be a positive integer",
            f"{field}.slot.protocol",
        )
    extra = sorted(set(slot) - {"name", "protocol"})
    if extra:
        raise invalid(
            f"unsupported runtime.slot keys: {', '.join(extra)}",
            f"{field}.slot.{extra[0]}",
        )
    return {"slot": {"name": name, "protocol": protocol}}


def _operators(
    value: Any, library_name: str, payload_files: Mapping[str, bytes] | None
) -> list[dict]:
    """Validate the operator declarations and their common namespace."""

    if not isinstance(value, list) or not value:
        raise invalid("operators must be a non-empty list", "operators")
    operators: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        field = f"operators[{index}]"
        if not isinstance(item, Mapping):
            raise invalid("operator must be an object", field)
        operator_id = item.get("id")
        prefix = f"{library_name}."
        if not isinstance(operator_id, str) or not operator_id.startswith(prefix):
            raise invalid(
                f"operator id must be namespaced to the library: {prefix}<name>",
                f"{field}.id",
            )
        if not OPERATOR_ID_RE.fullmatch(operator_id[len(prefix):]):
            raise invalid(f"invalid operator id: {operator_id!r}", f"{field}.id")
        if operator_id in seen:
            raise invalid(f"duplicate operator id: {operator_id}", f"{field}.id")
        seen.add(operator_id)
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise invalid("operator title must be a non-empty string", f"{field}.title")
        outputs = _json_copy(item.get("outputs", []), f"{field}.outputs")
        artifacts = _json_copy(item.get("artifacts", []), f"{field}.artifacts")
        if not isinstance(outputs, list):
            raise invalid("operator outputs must be a list", f"{field}.outputs")
        if not isinstance(artifacts, list):
            raise invalid("operator artifacts must be a list", f"{field}.artifacts")
        operators.append(
            {
                "id": operator_id,
                "title": title.strip(),
                "entry": _operator_entry(
                    item.get("entry"), f"{field}.entry", payload_files
                ),
                "params_schema": _params_schema(
                    item.get("params_schema"), f"{field}.params_schema"
                ),
                "outputs": outputs,
                "artifacts": artifacts,
                "runtime": _runtime(item.get("runtime"), f"{field}.runtime"),
            }
        )
    return operators


def _vendor(value: Any, payload_files: Mapping[str, bytes] | None) -> list[dict]:
    """Validate vendored dependencies and prove each one is present."""

    if value is None:
        return []
    if not isinstance(value, list):
        raise invalid("vendor must be a list", "vendor")
    entries: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        field = f"vendor[{index}]"
        if not isinstance(item, Mapping):
            raise invalid("vendored dependency must be an object", field)
        name = item.get("name")
        if not isinstance(name, str) or not VENDOR_NAME_RE.fullmatch(name):
            raise invalid(f"invalid vendored dependency name: {name!r}", f"{field}.name")
        if name in seen:
            raise invalid(f"duplicate vendored dependency: {name}", f"{field}.name")
        seen.add(name)
        version = item.get("version")
        if not isinstance(version, str) or not version.strip():
            raise invalid(
                "vendored dependency version must be a non-empty string",
                f"{field}.version",
            )
        if payload_files is not None:
            prefix = f"{VENDOR_DIR}/{name}/"
            if not any(relative.startswith(prefix) for relative in payload_files):
                raise invalid(
                    f"vendored dependency is missing from the payload: {name}",
                    f"{field}.name",
                )
        entries.append({"name": name, "version": version.strip()})
    return entries


def _requires(value: Any) -> dict:
    """Validate (or default) the runtime requirements of the library."""

    if value is None:
        return dict(DEFAULT_REQUIRES)
    if not isinstance(value, Mapping):
        raise invalid("requires must be an object", "requires")
    python = value.get("python")
    if not isinstance(python, str) or not python.strip():
        raise invalid("requires.python must be a non-empty string", "requires.python")
    sdk = value.get("sdk")
    if sdk != SCHEMA_ID:
        raise invalid(f"requires.sdk must be {SCHEMA_ID}", "requires.sdk")
    return {"python": python.strip(), "sdk": sdk}


def validate_manifest(
    document: Any,
    payload_files: Mapping[str, bytes] | None = None,
    *,
    where: str = LIBRARY_MANIFEST_FILE,
) -> dict:
    """Validate a ``library.json`` document and return its canonical form.

    ``payload_files`` maps payload-relative POSIX paths to bytes; when supplied,
    every operator entry and vendored dependency is proved to exist.  The
    returned document never carries ``package_sha256``: the digest is computed
    over the payload and stored next to it.
    """

    if not isinstance(document, Mapping):
        raise invalid(f"{where} must be a JSON object")
    schema = document.get("schema")
    if schema != SCHEMA_ID:
        raise invalid(f"schema must be {SCHEMA_ID}, got {schema!r}", "schema")
    library = document.get("library")
    if not isinstance(library, Mapping):
        raise invalid("library must be an object", "library")
    name = validate_library_name(library.get("name"), "library.name")
    version = validate_library_version(library.get("version"), "library.version")
    return {
        "schema": SCHEMA_ID,
        "library": {"name": name, "version": version},
        "operators": _operators(document.get("operators"), name, payload_files),
        "vendor": _vendor(document.get("vendor"), payload_files),
        "requires": _requires(document.get("requires")),
    }


def read_manifest_document(path: str | Path) -> Any:
    """Read one manifest as JSON, raising a field-bearing error on failure."""

    manifest_path = Path(path)
    try:
        text = manifest_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise invalid(f"cannot read {manifest_path}: {exc}", str(manifest_path)) from None
    try:
        return json.loads(text)
    except ValueError as exc:
        raise invalid(f"{manifest_path} is not valid JSON: {exc}", LIBRARY_MANIFEST_FILE) from None


def load_manifest(
    path: str | Path, payload_files: Mapping[str, bytes] | None = None
) -> dict:
    """Read and validate one ``library.json`` file."""

    manifest_path = Path(path)
    return validate_manifest(
        read_manifest_document(manifest_path), payload_files, where=str(manifest_path)
    )


def canonical_library(manifest: Mapping[str, Any], *, package_sha256: str | None = None) -> dict:
    """Return the canonical document written inside a wheel or install tree."""

    document = {
        "schema": SCHEMA_ID,
        "library": {
            "name": manifest["library"]["name"],
            "version": manifest["library"]["version"],
        },
        "operators": [
            {key: operator[key] for key in _OPERATOR_KEYS}
            for operator in manifest.get("operators", [])
        ],
        "vendor": [
            {"name": item["name"], "version": item["version"]}
            for item in manifest.get("vendor", [])
        ],
        "requires": {
            "python": manifest["requires"]["python"],
            "sdk": manifest["requires"]["sdk"],
        },
    }
    if package_sha256 is not None:
        document["package_sha256"] = package_sha256
    return document
