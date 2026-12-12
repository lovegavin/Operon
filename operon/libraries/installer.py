"""Install, remove, list and resolve operator libraries.

Installed libraries live under ``<root>/libraries/<name>/<version>/`` and hold a
canonical ``operon_library/<name>/`` payload plus ``wheel.sha256``.  An index
(``library-index/1``) records the installed set for cheap listing; the
filesystem remains the source of truth and the index is regenerated after every
successful mutation.

Installation is staged under ``libraries/.staging/`` and swapped in with
``os.replace``; a replacement moves the previous version into ``.trash/`` and
restores it if the swap fails.  No step touches the network and no payload code
is imported.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..slots.installer import parse_constraint, parse_version
from ..slots.manifest import SlotError
from .manifest import (
    LIBRARY_MANIFEST_FILE,
    LibraryError,
    canonical_library,
    read_manifest_document,
    validate_library_name,
    validate_library_version,
    validate_manifest,
)
from .package import (
    DIGEST_FILE,
    WHEEL_DIST,
    canonical_json_bytes,
    file_sha256,
    payload_digest,
    payload_files,
    read_library_wheel,
    wheel_filename,
)

INDEX_FILE = "index.json"
INDEX_SCHEMA = "library-index/1"
STAGING_DIR = ".staging"
TRASH_DIR = ".trash"


def libraries_root(root: str | Path) -> Path:
    """Return ``<root>/libraries``; ``root`` is the data root owning libraries."""

    return Path(root) / "libraries"


def library_path(root: str | Path, name: str, version: str) -> Path:
    """Return the install directory of one exact library version."""

    validate_library_name(name, "name")
    validate_library_version(version, "version")
    return libraries_root(root) / name / version


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_version(value: str):
    """Parse an installed version, translating slots errors to library errors."""

    try:
        return parse_version(value)
    except SlotError as exc:
        raise LibraryError(
            "library_version_invalid", exc.message, "version", {"value": value}
        ) from None


def _parse_constraint(value: str) -> list:
    try:
        return parse_constraint(value)
    except SlotError as exc:
        raise LibraryError(
            "library_version_invalid",
            f"invalid version constraint {value!r}: {exc.message}",
            "constraint",
            {"constraint": value},
        ) from None


def _satisfies(version, predicates: list) -> bool:
    for operator, bound in predicates:
        if operator == ">=":
            if not version >= bound:
                return False
        elif operator == ">":
            if not version > bound:
                return False
        elif operator == "<=":
            if not version <= bound:
                return False
        elif operator == "<":
            if not version < bound:
                return False
        elif not version == bound:
            return False
    return True


def _index_timestamps(root: str | Path) -> dict[tuple[str, str], str]:
    """Read the recorded install timestamps (best effort; index is disposable)."""

    path = libraries_root(root) / INDEX_FILE
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(document, Mapping) or document.get("schema") != INDEX_SCHEMA:
        return {}
    entries = document.get("libraries")
    if not isinstance(entries, list):
        return {}
    timestamps: dict[tuple[str, str], str] = {}
    for entry in entries:
        if (
            isinstance(entry, Mapping)
            and isinstance(entry.get("name"), str)
            and isinstance(entry.get("version"), str)
            and isinstance(entry.get("installed_at"), str)
            and entry.get("installed_at")
        ):
            timestamps[(entry["name"], entry["version"])] = entry["installed_at"]
    return timestamps


def _write_index(
    root: str | Path, fresh: Mapping[tuple[str, str], str] | None = None
) -> None:
    """Rewrite ``index.json`` from the filesystem, preserving timestamps."""

    base = libraries_root(root)
    base.mkdir(parents=True, exist_ok=True)
    previous = _index_timestamps(root)
    fresh = fresh or {}
    libraries = []
    for entry in _scan_libraries(root):
        key = (entry["name"], entry["version"])
        libraries.append(
            {
                "name": entry["name"],
                "version": entry["version"],
                "digest": entry["digest"],
                "package_sha256": entry["package_sha256"],
                "installed_at": fresh.get(key) or previous.get(key) or _now(),
            }
        )
    document = {"schema": INDEX_SCHEMA, "libraries": libraries}
    path = base / INDEX_FILE
    staged = base / f".{INDEX_FILE}.{uuid.uuid4().hex}.tmp"
    try:
        staged.write_bytes(canonical_json_bytes(document))
        os.replace(staged, path)
    finally:
        if staged.exists():
            staged.unlink()


def _installed_state(directory: Path, name: str, version: str) -> dict:
    """Validate one install tree and return its record."""

    payload_root = directory / WHEEL_DIST / name
    manifest_path = payload_root / LIBRARY_MANIFEST_FILE
    document = read_manifest_document(manifest_path)
    files = payload_files(payload_root)
    manifest = validate_manifest(document, files, where=str(manifest_path))
    if manifest["library"]["name"] != name or manifest["library"]["version"] != version:
        raise LibraryError(
            "library_manifest_invalid",
            "installed manifest declares "
            f"{manifest['library']['name']} {manifest['library']['version']}, "
            f"expected {name} {version}",
            "library",
        )
    recorded = document.get("package_sha256")
    computed = payload_digest(manifest, files)
    if not isinstance(recorded, str) or recorded != computed:
        raise LibraryError(
            "library_digest_mismatch",
            "installed payload digest does not match library.json package_sha256",
            "package_sha256",
            {"recorded": recorded, "computed": computed},
        )
    try:
        digest = (directory / DIGEST_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        digest = ""
    return {
        "name": name,
        "version": version,
        "digest": digest,
        "package_sha256": computed,
        "operators": [operator["id"] for operator in manifest["operators"]],
        "requires": dict(manifest["requires"]),
        "path": str(directory),
    }


def _scan_libraries(root: str | Path, name: str | None = None) -> list[dict]:
    """Walk installed libraries, skipping staging and trash directories."""

    base = libraries_root(root)
    if not base.is_dir():
        return []
    entries: list[dict] = []
    try:
        name_dirs = sorted(base.iterdir())
    except OSError as exc:
        raise LibraryError(
            "library_not_installed", f"cannot read {base}: {exc}", "path"
        ) from None
    for name_dir in name_dirs:
        if not name_dir.is_dir() or name_dir.name in {STAGING_DIR, TRASH_DIR}:
            continue
        if name is not None and name_dir.name != name:
            continue
        try:
            validate_library_name(name_dir.name, "name")
        except LibraryError:
            continue
        try:
            version_dirs = sorted(name_dir.iterdir())
        except OSError:
            continue
        for version_dir in version_dirs:
            if not version_dir.is_dir():
                continue
            try:
                validate_library_version(version_dir.name, "version")
            except LibraryError:
                continue
            entries.append(_installed_state(version_dir, name_dir.name, version_dir.name))
    entries.sort(key=lambda entry: (entry["name"], _parse_version(entry["version"])))
    return entries


def _installed_manifest(entry: Mapping[str, Any]) -> dict:
    """Re-read the manifest of an already validated install tree."""

    path = Path(entry["path"]) / WHEEL_DIST / entry["name"] / LIBRARY_MANIFEST_FILE
    return validate_manifest(read_manifest_document(path), None, where=str(path))


def _write_payload(directory: Path, package: Mapping[str, Any]) -> None:
    """Materialize a validated wheel payload under a staging directory."""

    name = package["name"]
    payload_root = directory / WHEEL_DIST / name
    for relative, data in sorted(package["files"].items()):
        target = payload_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest_bytes = canonical_json_bytes(
        canonical_library(package["manifest"], package_sha256=package["package_sha256"])
    )
    (payload_root / LIBRARY_MANIFEST_FILE).write_bytes(manifest_bytes)
    (directory / DIGEST_FILE).write_text(package["digest"] + "\n", encoding="utf-8")


def install_library(
    root: str | Path,
    wheel: str | Path,
    *,
    replace: bool = False,
    expected_sha256: str | None = None,
) -> dict:
    """Install one wheel into ``root`` and return its installed record.

    ``expected_sha256`` pins the wheel artifact hash (the ``digest`` field); it
    is checked before anything is staged.  Installing an existing pair fails
    with ``library_exists`` unless ``replace=True``.
    """

    path = Path(wheel)
    if not path.is_file():
        raise LibraryError(
            "library_wheel_invalid", f"library wheel not found: {path}", "wheel"
        )
    digest = file_sha256(path)
    if expected_sha256 is not None:
        expected = str(expected_sha256).strip().lower()
        if expected != digest:
            raise LibraryError(
                "library_digest_mismatch",
                "wheel digest does not match expected_sha256",
                "sha256",
                {"expected": expected, "computed": digest},
            )
    package = read_library_wheel(path)
    name = package["name"]
    version = package["version"]
    expected_name = wheel_filename(name, version)
    if path.name != expected_name:
        raise LibraryError(
            "library_wheel_invalid",
            f"wheel file name must be {expected_name}",
            "wheel",
            {"actual": path.name},
        )
    base = libraries_root(root)
    final = library_path(root, name, version)
    if final.exists() and not replace:
        raise LibraryError(
            "library_exists",
            f"library {name} {version} is already installed",
            "path",
        )
    base.mkdir(parents=True, exist_ok=True)
    staging = base / STAGING_DIR / uuid.uuid4().hex
    trash = base / TRASH_DIR / uuid.uuid4().hex
    replaced = False
    try:
        _write_payload(staging, package)
        _installed_state(staging, name, version)
        final.parent.mkdir(parents=True, exist_ok=True)
        if final.exists():
            trash.parent.mkdir(parents=True, exist_ok=True)
            os.replace(final, trash)
            replaced = True
        os.replace(staging, final)
    except BaseException:
        if replaced:
            if final.exists():
                shutil.rmtree(final, ignore_errors=True)
            os.replace(trash, final)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(trash, ignore_errors=True)
    _write_index(root, fresh={(name, version): _now()})
    return {
        "name": name,
        "version": version,
        "digest": digest,
        "path": str(final),
        "package_sha256": package["package_sha256"],
        "replaced": replaced,
    }


def _document_references(node: Any, name: str, version: str) -> bool:
    """Find any nested ``{library: name, version: version}`` pair.

    Capsule manifests produced by the 0.0.0 capsule service name the pinned
    version ``library_version``; both spellings count as a live reference.
    """

    if isinstance(node, Mapping):
        if node.get("library") == name and version in (
            node.get("version"),
            node.get("library_version"),
        ):
            return True
        return any(
            _document_references(value, name, version) for value in node.values()
        )
    if isinstance(node, list):
        return any(_document_references(item, name, version) for item in node)
    return False


def _referenced(root: str | Path, name: str, version: str) -> bool:
    """Check capsules and run journals for a live reference to the pair."""

    base = Path(root)
    paths: list[Path] = []
    capsules = base / "capsules"
    if capsules.is_dir():
        paths.extend(sorted(capsules.rglob("*.json")))
    runs = base / "runs"
    if runs.is_dir():
        paths.extend(sorted(runs.glob("*/journal.json")))
    for path in paths:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if _document_references(document, name, version):
            return True
    return False


def uninstall_library(
    root: str | Path, name: str, version: str, *, force: bool = False
) -> dict:
    """Remove one installed version; refuse while a capsule/run references it."""

    name = validate_library_name(name, "name")
    version = validate_library_version(version, "version")
    target = library_path(root, name, version)
    if not target.is_dir():
        raise LibraryError(
            "library_not_installed",
            f"library {name} {version} is not installed",
            "path",
        )
    if not force and _referenced(root, name, version):
        raise LibraryError(
            "library_in_use",
            f"library {name} {version} is referenced by a capsule or run journal",
            "version",
            {"name": name, "version": version},
        )
    shutil.rmtree(target)
    try:
        target.parent.rmdir()
    except OSError:
        pass
    _write_index(root)
    return {"name": name, "version": version, "path": str(target)}


def list_libraries(root: str | Path, *, name: str | None = None) -> list[dict]:
    """List installed libraries sorted by name and then semantic version."""

    if name is not None:
        validate_library_name(name, "name")
    fields = ("name", "version", "digest", "package_sha256", "operators", "requires")
    return [
        {field: entry[field] for field in fields}
        for entry in _scan_libraries(root, name=name)
    ]


def _unavailable(
    name: str,
    *,
    version: str | None = None,
    constraint: str | None = None,
    available: list[str],
) -> LibraryError:
    if version is None and constraint is None:
        message = f"library {name} is not installed"
        field = "name"
    else:
        wanted = version if version is not None else constraint
        message = f"no installed library {name} satisfies {wanted!r}"
        field = "version" if version is not None else "constraint"
    ordered = sorted(available, key=_parse_version)
    return LibraryError(
        "library_version_unavailable", message, field, {"available": ordered}
    )


def resolve_library(
    root: str | Path,
    name: str,
    *,
    version: str | None = None,
    constraint: str | None = None,
) -> dict:
    """Pick one installed version by exact pin or semver constraint."""

    name = validate_library_name(name, "name")
    candidates = _scan_libraries(root, name=name)
    available = [entry["version"] for entry in candidates]
    if version is not None:
        version = validate_library_version(version, "version")
        candidates = [entry for entry in candidates if entry["version"] == version]
        if not candidates:
            raise _unavailable(name, version=version, available=available)
    if constraint:
        predicates = _parse_constraint(constraint)
        candidates = [
            entry
            for entry in candidates
            if _satisfies(_parse_version(entry["version"]), predicates)
        ]
        if not candidates:
            raise _unavailable(name, constraint=constraint, available=available)
    if not candidates:
        raise _unavailable(name, available=available)
    return dict(max(candidates, key=lambda entry: _parse_version(entry["version"])))


def list_operators(
    root: str | Path, *, library: str | None = None
) -> list[dict]:
    """Flatten operator declarations of installed libraries into rows."""

    if library is not None:
        validate_library_name(library, "library")
    rows: list[dict] = []
    for entry in _scan_libraries(root, name=library):
        for operator in _installed_manifest(entry)["operators"]:
            rows.append(
                {
                    "library": entry["name"],
                    "version": entry["version"],
                    "id": operator["id"],
                    "title": operator["title"],
                    "entry": operator["entry"],
                    "params_schema": operator["params_schema"],
                }
            )
    rows.sort(
        key=lambda row: (row["library"], _parse_version(row["version"]), row["id"])
    )
    return rows


def show_operator(root: str | Path, library: str, operator_id: str) -> dict:
    """Return one operator declaration from the newest installed version."""

    name = validate_library_name(library, "library")
    entries = _scan_libraries(root, name=name)
    if not entries:
        raise LibraryError(
            "library_not_installed", f"library {name} is not installed", "library"
        )
    available: list[str] = []
    ordered = sorted(
        entries, key=lambda entry: _parse_version(entry["version"]), reverse=True
    )
    for entry in ordered:
        operators = _installed_manifest(entry)["operators"]
        available.extend(operator["id"] for operator in operators)
        for operator in operators:
            if operator["id"] == operator_id:
                return {
                    "library": name,
                    "version": entry["version"],
                    "id": operator["id"],
                    "title": operator["title"],
                    "entry": operator["entry"],
                    "params_schema": operator["params_schema"],
                    "outputs": operator["outputs"],
                    "artifacts": operator["artifacts"],
                    "runtime": operator["runtime"],
                }
    raise LibraryError(
        "library_not_installed",
        f"operator {operator_id!r} is not installed by library {name}",
        "operator",
        {"available": sorted(available)},
    )
