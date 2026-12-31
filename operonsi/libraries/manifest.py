"""Validate stored library.json declarations without importing any payload code."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

# Identifier stored in historical library.json files.
SCHEMA_ID = "operator-sdk/1"
LIBRARY_MANIFEST_FILE = "library.json"

NAME_RE = re.compile(r"^(?:[a-z][a-z0-9-]{0,63}|cap_[0-9a-f]{64})$")
# Semantic version ordering ignores build metadata.
SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
SLOT_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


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
    """Check the source without importing it. Admission is separate."""
    module, attribute = _split_entry(value, field)
    if attribute != "run":
        raise invalid("expected the run function", field)
    if payload_files is not None:
        relative = module.replace(".", "/")
        candidates = [name for name in (f"{relative}.py", f"{relative}/__init__.py") if name in payload_files]
        if len(candidates) != 1:
            raise invalid(f"expected one entry module in the payload: {module}", field)
        try:
            text = payload_files[candidates[0]].decode("utf-8")
            tree = ast.parse(text, filename=candidates[0])
            compile(tree, candidates[0], "exec")
        except (SyntaxError, UnicodeError, TypeError, ValueError, OverflowError, RecursionError):
            raise invalid(f"invalid operator source: {module}", field) from None
        entries = [node for node in tree.body
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == attribute]
        if len(entries) != 1 or not isinstance(entries[0], ast.FunctionDef):
            raise invalid("expected one synchronous run function", field)
        args = entries[0].args
        if (len(args.posonlyargs) + len(args.args) != 2 or args.kwonlyargs or
                args.vararg or args.kwarg or entries[0].decorator_list):
            raise invalid("expected run(inputs, params)", field)
    return f"{module}.{attribute}"


def _check_keys(record, allowed, field):
    extra = set(record) - allowed
    if extra:
        key = min(extra, key=str)
        raise invalid(f"unsupported field: {key}", f"{field}.{key}" if field else str(key))


def operator_declaration(operator: Mapping[str, Any], library: Mapping[str, str]) -> dict:
    """Bind a manifest entry to its enclosing release per docs/protocol/operator.md."""
    return {
        **operator.get("origin", {"library_id": library["name"], "library_version": library["version"],
                                  "operator_id": operator["id"]}),
        **({"python_runtime": operator["python_runtime"]} if "python_runtime" in operator else {}),
        **{key: operator[key] for key in ("inputs", "outputs", "parameters", "environment", "assets")},
    }


def operator_entries(manifest, payload):
    """Resolve the module paths already checked by _operator_entry."""
    for item in manifest["operators"]:
        module = item["entry"].rsplit(".", 1)[0].replace(".", "/")
        entry = module + ".py" if module + ".py" in payload else module + "/__init__.py"
        yield operator_declaration(item, manifest["library"]), entry, item


def _operators(
    value: Any, library: Mapping[str, str], payload_files: Mapping[str, bytes] | None
) -> list[dict]:
    from ..graphs.bindings import validate_declaration

    if not isinstance(value, list) or not value:
        raise invalid("operators must be a non-empty list", "operators")
    operators: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        field = f"operators[{index}]"
        if not isinstance(item, Mapping):
            raise invalid("operator must be an object", field)
        _check_keys(item, {"id", "title", "entry", "inputs", "outputs", "parameters",
                           "environment", "assets", "python_runtime"}, field)
        identifier = item.get("id")
        if not isinstance(identifier, str) or not identifier:
            raise invalid("expected an operator ID", f"{field}.id")
        if identifier in seen:
            raise invalid(f"duplicate operator: {identifier}", f"{field}.id")
        seen.add(identifier)
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise invalid("operator title must be a non-empty string", f"{field}.title")
        try:
            validate_declaration(operator_declaration(item, library))
        except (TypeError, ValueError, KeyError, RecursionError) as error:
            raise invalid(f"{field}: {error}", field) from None
        operators.append({
            **deepcopy(item), "title": title.strip(),
            "entry": _operator_entry(item.get("entry"), f"{field}.entry", payload_files),
        })
    return operators


def validate_manifest(
    document: Any,
    payload_files: Mapping[str, bytes] | None = None,
    *,
    where: str = LIBRARY_MANIFEST_FILE,
) -> dict:
    """Validate a collection of declarations per docs/protocol/operator-library.md."""
    if not isinstance(document, Mapping):
        raise invalid(f"{where} must be a JSON object")
    _check_keys(document, {"library", "operators", "package_sha256", "capsule_id"}, "")
    library = document.get("library")
    if not isinstance(library, Mapping):
        raise invalid("library must be an object", "library")
    _check_keys(library, {"name", "version"}, "library")
    name = validate_library_name(library.get("name"), "library.name")
    version = validate_library_version(library.get("version"), "library.version")
    if payload_files is not None and any(path.split("/")[0].casefold() == "vendor" for path in payload_files):
        raise invalid("supply dependencies through the asset library", "vendor")
    if "capsule_id" in document:
        from .adoption import validate_collection
        return validate_collection(document, payload_files, {"name": name, "version": version})
    if name.startswith("cap_"):
        raise invalid("Capsule identifiers are reserved for extracted collections")
    return {
        "library": {"name": name, "version": version},
        "operators": _operators(document.get("operators"), library, payload_files),
    }


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate field: {key}")
        result[key] = value
    return result


def parse_manifest(raw: bytes) -> dict:
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as exc:
        raise invalid(f"invalid {LIBRARY_MANIFEST_FILE}: {exc}", LIBRARY_MANIFEST_FILE) from None


def read_manifest_document(path: str | Path) -> Any:
    """Read one manifest as JSON, raising a field-bearing error on failure."""
    manifest_path = Path(path)
    try:
        return parse_manifest(manifest_path.read_bytes())
    except OSError as exc:
        raise invalid(f"cannot read {manifest_path}: {exc}", str(manifest_path)) from None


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

    document = deepcopy({"library": manifest["library"], "operators": manifest["operators"]})
    if "capsule_id" in manifest:
        document["capsule_id"] = manifest["capsule_id"]
    if package_sha256 is not None:
        document["package_sha256"] = package_sha256
    return document
