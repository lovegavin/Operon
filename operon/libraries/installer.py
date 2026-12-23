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

import time

import json
import re
import statistics
import os
import shutil
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .manifest import (
    LIBRARY_MANIFEST_FILE,
    SEMVER_RE,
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


def _parse_version(value: str) -> tuple:
    """Sort product releases by semantic version, ignoring build labels."""
    match = SEMVER_RE.fullmatch(validate_library_version(value))
    numbers = tuple(int(part) for part in match.groups()[:3])
    prerelease = match.group(4)
    labels = tuple((0, int(part)) if part.isdigit() else (1, part)
                   for part in prerelease.split(".")) if prerelease else ()
    return numbers, prerelease is None, labels


def _parse_constraint(value: str) -> list:
    predicates = []
    for token in re.split(r"[,\s]+", value.strip()):
        if token in ("", "*"):
            continue
        operator = next((op for op in (">=", "<=", "==", ">", "<", "=") if token.startswith(op)), "")
        version = token[len(operator):]
        partial = re.fullmatch(r"(0|[1-9]\d*)(?:\.(0|[1-9]\d*))?(\.\*)?", version)
        if partial:
            major, minor, wildcard = partial.groups()
            lower = _parse_version(f"{major}.{minor or 0}.0")
            if operator in ("", "=", "==") or wildcard:
                upper = f"{major}.{int(minor) + 1}.0" if minor else f"{int(major) + 1}.0.0"
                predicates.extend([(">=", lower), ("<", _parse_version(upper))])
            else:
                predicates.append((operator, lower))
        else:
            try:
                predicates.append((operator or "=", _parse_version(version)))
            except LibraryError:
                raise LibraryError("library_version_invalid", "invalid library version constraint",
                                   "constraint", {"constraint": value}) from None
    return predicates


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
            try:
                entries.append(
                    _installed_state(version_dir, name_dir.name, version_dir.name)
                )
            except (LibraryError, OSError, UnicodeError, ValueError):
                # A partial or tampered install is not an installed library.
                # Read-only catalog views must remain usable while it is repaired.
                continue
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

    Capsule manifests produced by the 1.0.0 capsule service name the pinned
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


def _library_asset_plan(root: str | Path, name: str, version: str) -> Path | None:
    base = library_path(root, name, version)
    preferred = base / "operon_library" / name / "asset-plan.json"
    if preferred.is_file():
        return preferred
    for candidate in sorted(base.rglob("asset-plan.json")):
        return candidate
    return None


def _library_from_entry(root: str | Path, entry: Path) -> tuple[str, str] | None:
    """Recover ``(name, version)`` from ``<libraries>/<name>/<version>/...``."""
    base = libraries_root(root).resolve()
    try:
        relative = entry.resolve().relative_to(base)
    except ValueError:
        return None
    parts = relative.parts
    if len(parts) < 2:
        return None
    return parts[0], parts[1]


def _read_asset_plan(path: Path) -> dict:
    from ..assets.errors import AssetError
    from ..assets.plan import load_any_plan

    try:
        return load_any_plan(path)
    except AssetError as error:
        raise LibraryError(error.code, str(error), "plan") from error
    except (OSError, ValueError) as error:
        raise LibraryError("asset_plan_invalid", f"unreadable asset plan: {path}", "plan") from error


def _find_deploy_plan(
    root: str | Path,
    *,
    library: str | None,
    version: str | None,
    plan: str | None,
) -> tuple[dict, str | None, str | None, Path]:
    if plan is not None:
        path = Path(plan)
        return _read_asset_plan(path), library, version, path
    rows = list_libraries(root, name=library)
    if version is not None:
        rows = [row for row in rows if row.get("version") == version]
    if not rows:
        raise LibraryError(
            "library_not_installed",
            f"library {library or '<only>'} {version or ''}".strip() + " is not installed",
            "library",
        )
    if library is None and len(rows) > 1:
        raise LibraryError(
            "library_ambiguous",
            "several libraries are installed; pass --library",
            "library",
            {"available": [row.get("name") for row in rows]},
        )
    row = rows[-1]
    name = str(row.get("name"))
    selected = str(row.get("version"))
    path = _library_asset_plan(root, name, selected)
    if path is None:
        raise LibraryError(
            "asset_plan_missing",
            f"library {name} {selected} carries no asset-plan.json",
            "library",
        )
    return _read_asset_plan(path), name, selected, path


REGISTRIES_SCHEMA = "asset-registries/1"


def _artifact_matches(artifact: dict[str, Any], args: dict[str, Any]) -> bool:
    if args.get("id") and str(artifact.get("id") or "") != str(args["id"]):
        return False
    if args.get("version") and str(artifact.get("version") or "") != str(args["version"]):
        return False
    if args.get("platform") and str(artifact.get("platform") or "any") != "any":
        if str(artifact.get("platform")) != str(args["platform"]):
            return False
    if args.get("name") and str(args["name"]).lower() not in str(artifact.get("id") or "").lower():
        return False
    if args.get("query") and str(args["query"]).lower() not in str(artifact.get("id") or "").lower():
        return False
    return True


def _artifact_result(artifact: dict[str, Any], registry: str, base_url: str) -> dict[str, Any]:
    url = str(artifact.get("url") or "")
    if base_url and url and not url.startswith(("http://", "https://")):
        url = base_url.rstrip("/") + "/" + url.lstrip("/")
    return {
        "registry": registry,
        "id": artifact.get("id"),
        "version": artifact.get("version"),
        "platform": artifact.get("platform") or "any",
        "url": url,
        "size_bytes": artifact.get("size_bytes"),
        "sha256": artifact.get("sha256"),
    }


def search_library_asset(
    data_root: Path,
    *,
    name: str | None = None,
    query: str | None = None,
    id: str | None = None,
    version: str | None = None,
    platform: str | None = None,
    registries_path: Path | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Read-only lookup over configured registries (``data/asset-registries.json``)."""

    root = Path(data_root)
    path = registries_path or root / "asset-registries.json"
    if not path.is_file():
        raise LibraryError("asset_registry_missing", f"no registries file: {path}")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LibraryError("asset_registry_invalid", f"registry file is not JSON: {error}") from error
    if not isinstance(document, dict) or document.get("schema") != REGISTRIES_SCHEMA:
        raise LibraryError("asset_registry_invalid", f"schema must be {REGISTRIES_SCHEMA}")
    filters = {"name": name, "query": query, "id": id, "version": version, "platform": platform}
    results: list[dict[str, Any]] = []
    for registry in document.get("registries") or []:
        if not isinstance(registry, dict):
            continue
        base_url = str(registry.get("base_url") or "")
        manifest_url = str(registry.get("manifest_url") or "")
        if not manifest_url:
            continue
        try:
            from ..assets.download import Downloader

            downloaded = Downloader(max_bytes=32 * 1024 * 1024).download(
                manifest_url, path.parent / ".asset-registry-manifest.json"
            )
            manifest = json.loads(Path(downloaded).read_text(encoding="utf-8"))
        except Exception as error:  # noqa: BLE001 - one broken registry must not hide the rest
            results.append({"registry": registry.get("name"), "error": str(error)[:200]})
            continue
        for artifact in manifest.get("artifacts") or []:
            if not isinstance(artifact, dict) or not _artifact_matches(artifact, filters):
                continue
            results.append(_artifact_result(artifact, str(registry.get("name") or "registry"), base_url))
            if len([row for row in results if "id" in row]) >= max(1, int(limit)):
                break
    return {"registries": path.parent.name and str(path), "results": results}


def fetch_library_assets(
    root: str | Path,
    *,
    library: str | None = None,
    version: str | None = None,
    plan: str | None = None,
    dest: str | Path | None = None,
    concurrency: int = 8,
    resume: bool = True,
    dry_run: bool = False,
    only: list[str] | None = None,
    max_entries: int | None = None,
    on_progress=None,
) -> dict:
    """Materialise every file a library's asset plan declares."""
    from ..assets.errors import AssetError
    from ..assets.fetch import fetch_assets

    document, name, selected, path = _find_deploy_plan(
        root, library=library, version=version, plan=plan
    )
    destination = Path(dest) if dest else Path(root) / "asset-files"
    try:
        result = fetch_assets(
            document,
            destination,
            concurrency=concurrency,
            resume=resume,
            dry_run=dry_run,
            only=only,
            max_entries=max_entries,
            on_progress=on_progress,
        )
    except AssetError as error:
        raise LibraryError(getattr(error, "code", "asset_fetch_failed"), str(error), "plan") from error
    result.update(library=name, library_version=selected, plan_path=str(path))
    return result



def _plan_with_fetched_sources(document: dict, destination: Path) -> dict:
    """Return a copy of *document* whose sources point at already fetched files."""
    import hashlib

    from ..assets.fetch import _basename

    derived = json.loads(json.dumps(document))
    entries: list[dict] = []
    for entry in derived.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        names: list[str] = []
        for source in entry.get("sources") or []:
            if not isinstance(source, dict) or not source.get("url"):
                continue
            name = str(source.get("path") or _basename(source["url"]))
            if name not in names:
                names.append(name)
        # A library entry is complete only when every distinct required file
        # is present; partial directories must not become a smaller "complete"
        # plan and silently pass readiness.
        sources: list[dict] = []
        complete = bool(names)
        for name in names:
            target = destination / str(entry.get("id")) / name
            if not target.is_file():
                complete = False
                break
            sources.append(
                {"type": "local", "path": str(target), "size": target.stat().st_size}
            )
        if complete:
            entry["sources"] = sources
            # The concrete fetched files are the measured truth. The original
            # plan may only declare sizes on mirror sources or omit them.
            entry["size"] = sum(int(source.get("size") or 0) for source in sources)
            entries.append(entry)
    derived["entries"] = entries
    derived["bytes_total"] = sum(int(entry.get("size") or 0) for entry in entries)
    from ..assets.plan import _digest

    derived.pop("asset_plan_id", None)
    derived["created_at"] = derived.get("created_at") or "2026-12-13T00:00:00Z"
    derived["plan_id"] = _digest(
        {key: value for key, value in derived.items()
         if key not in ("plan_id", "created_at", "origin")}
    )
    return derived


def deploy_assets(
    root: str | Path,
    *,
    library: str | None = None,
    version: str | None = None,
    plan: str | None = None,
    store: str | Path | None = None,
    mode: str = "auto",
    max_bytes: int | None = None,
    budget_bytes: int | None = None,
    force: bool = False,
    dry_run: bool = False,
    record_sha256: bool = True,
    fetched_dir: str | Path | None = None,
    account=None,
    on_progress=None,
) -> dict:
    """Materialise one library's asset plan into the asset store.

    The command is a thin, deterministic wrapper over
    :func:`operon.assets.install.install_plan`: the plan is read from the
    installed library payload (or ``--plan``), every source is handled by the
    same install pipeline the resolver already trusts, and the ``skipped`` list
    is preserved verbatim.  No network step happens for local sources, and
    entries above ``max_bytes`` are reported as skipped instead of failing the
    whole deployment.
    """
    from ..assets.errors import AssetError
    from ..assets.install import install_plan

    document, name, selected, path = _find_deploy_plan(
        root, library=library, version=version, plan=plan
    )
    store_root = Path(store) if store else Path(root) / "assets"
    selected_files = isinstance(document.get("source"), dict) and "files" in document["source"]
    if selected_files:
        if (store is not None or fetched_dir is not None or mode not in ("link", "auto") or force):
            raise LibraryError("invalid_argument", "Use the root's shared library and hardlinks", "plan")
    elif fetched_dir is not None:
        document = _plan_with_fetched_sources(document, Path(fetched_dir))
    try:
        if selected_files:
            from ..assets.local_files import deploy_selection

            result = deploy_selection(Path(root), account, document, dry_run=dry_run,
                                      max_bytes=max_bytes, budget_bytes=budget_bytes)
        else:
            result = install_plan(
                document,
                store_root,
                force=force,
                mode=mode,
                dry_run=dry_run,
                max_bytes=max_bytes,
                budget_bytes=budget_bytes,
                record_sha256=record_sha256,
                base_dir=Path(path).resolve().parent if path is not None else None,
                file_set=(document.get("source") or {}).get("type") == "library",
                on_progress=on_progress,
            )
    except AssetError as error:
        raise LibraryError(getattr(error, "code", "asset_install_failed"), str(error), "plan") from error
    payload = dict(result)
    payload.update(
        library=name,
        library_version=selected,
        plan_path=str(path),
    )
    payload["bytes_installed"] = sum(
        int(item.get("size") or 0) for item in payload.get("installed", [])
    )
    payload["bytes_skipped"] = sum(
        int(item.get("size") or 0) for item in payload.get("skipped", [])
    )
    payload["unverified"] = bool(payload.get("recorded_sha256"))
    return payload


def verify_library_assets(
    root: str | Path,
    *,
    library: str | None = None,
    version: str | None = None,
    plan: str | None = None,
    dest: str | Path | None = None,
    digest_limit: int | None = None,
) -> dict:
    """Check every fetched file against an asset plan without touching the network.

    ``_entry_files`` resolves each entry into distinct payload paths, treating
    mirror URLs for the same path as one payload.  Rows and counts therefore
    describe files rather than entries; ``no_source`` remains an entry-level
    placeholder.  Expected and checked totals keep length and digest coverage
    explicit: a file without a declared sha256 (or one beyond ``digest_limit``)
    can be structurally okay without being presented as digest-verified.
    """
    import hashlib

    from ..assets.fetch import _entry_files

    document, name, selected, path = _find_deploy_plan(
        root, library=library, version=version, plan=plan
    )
    destination = Path(dest) if dest else Path(root) / "asset-files"
    entries = [item for item in document.get("entries") or [] if isinstance(item, dict)]
    counts = {"ok": 0, "missing": 0, "size_mismatch": 0, "digest_mismatch": 0, "no_source": 0}
    results: list[dict] = []
    digest_checked = 0
    bytes_seen = 0
    files_total = 0
    bytes_expected = 0
    length_expected = 0
    length_checked = 0
    digest_expected = 0
    for entry in entries:
        files = _entry_files(entry)
        if not files:
            counts["no_source"] += 1
            results.append({"id": entry.get("id"), "status": "no_source"})
            continue
        entry_dir = destination / str(entry.get("id") or "")
        for item in files:
            files_total += 1
            relative = str(item.get("path") or "")
            target = entry_dir / relative
            declared = int(item["size"]) if item.get("size") is not None else None
            digest = str(item.get("sha256") or "")
            if declared is not None:
                length_expected += 1
                bytes_expected += declared
            if digest:
                digest_expected += 1
            row = {
                "id": entry.get("id"),
                "path": relative,
                "status": "ok",
                "target": str(target),
                "bytes": None,
                "expected_bytes": declared,
                "sha256": digest or None,
                "observed_sha256": None,
            }
            if not target.is_file():
                counts["missing"] += 1
                row["status"] = "missing"
                results.append(row)
                continue
            actual = target.stat().st_size
            bytes_seen += actual
            row["bytes"] = actual
            status = "ok"
            if declared is not None:
                length_checked += 1
                if actual != declared:
                    status = "size_mismatch"
            observed = ""
            if status == "ok" and digest and (digest_limit is None or digest_checked < digest_limit):
                digest_checked += 1
                sha = hashlib.sha256()
                with open(target, "rb") as handle:
                    for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
                        sha.update(chunk)
                observed = sha.hexdigest()
                row["observed_sha256"] = observed or None
                if observed != digest:
                    status = "digest_mismatch"
            if status == "ok" and item.get("mirror_size_mismatch"):
                status = "size_mismatch"
            row["mirror_size_mismatch"] = bool(item.get("mirror_size_mismatch"))
            row["status"] = status
            counts[status] += 1
            results.append(row)
    return {
        "plan_id": document.get("asset_plan_id") or document.get("plan_id"),
        "plan_path": str(path),
        "library": name,
        "library_version": selected,
        "dest": str(destination),
        "entries": len(entries),
        "files": files_total,
        "files_total": files_total,
        "counts": counts,
        "bytes_seen": bytes_seen,
        "bytes_expected": bytes_expected,
        "length_expected": length_expected,
        "length_checked": length_checked,
        "digest_expected": digest_expected,
        "digest_checked": digest_checked,
        "digest_unchecked": digest_expected - digest_checked,
        "failures": [row for row in results if row.get("status") != "ok"],
        "results": results,
    }

def _read_samples(destination: Path, state: dict) -> list[dict[str, int]]:
    """Load progress samples from the sidecar, falling back to old state rows."""
    rows: list[dict[str, int]] = []
    sidecar = destination / ".fetch-samples.jsonl"
    if sidecar.is_file():
        try:
            for line in sidecar.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row.get("t"), int) and isinstance(row.get("bytes"), int):
                    rows.append({"t": row["t"], "bytes": row["bytes"]})
        except OSError:
            rows = []
    if not rows:
        rows = [row for row in state.get("samples") or []
                if isinstance(row, dict) and isinstance(row.get("t"), int)
                and isinstance(row.get("bytes"), int)]
    rows.sort(key=lambda row: row["t"])
    return rows


def fetch_status(
    root: str | Path,
    *,
    library: str | None = None,
    version: str | None = None,
    plan: str | None = None,
    dest: str | Path | None = None,
) -> dict:
    """Summarise a fetch loop's durable state without touching the network."""
    document, name, selected, path = _find_deploy_plan(
        root, library=library, version=version, plan=plan
    )
    destination = Path(dest) if dest else Path(root) / "asset-files"
    state_path = destination / ".fetch-state.json"
    state: dict = {}
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
    files = state.get("files") or {}
    done = [row for row in files.values() if row.get("status") == "done"]
    failed = [row for row in files.values() if row.get("status") == "failed"]
    partial = [row for row in files.values() if row.get("status") not in ("done", "failed")]
    from ..assets.fetch import _basename, ledger_covered

    plan_targets: list[tuple[str, dict, int]] = []
    seen_targets: set[str] = set()
    for entry in document.get("entries") or []:
        entry_id = str(entry.get("id") or "")
        for source in entry.get("sources") or []:
            if not isinstance(source, dict) or not source.get("url"):
                continue
            target = destination / entry_id / (
                source.get("path") or _basename(source["url"]))
            key = target.as_posix()
            if key in seen_targets:
                continue
            seen_targets.add(key)
            plan_targets.append((entry_id, source, int(
                source.get("size") or entry.get("size") or 0)))
    expected = len(plan_targets)
    declared = sum(
        int(source.get("size") or 0)
        for entry in document.get("entries") or []
        for source in entry.get("sources") or []
        if source.get("url")
    )
    done_paths = {str(row.get("target") or "") for row in done}
    done_paths |= {str(path) for path, row in files.items()
                   if isinstance(row, dict) and row.get("status") == "done"}
    state_partial_paths = {
        str(path) for path, row in files.items()
        if isinstance(row, dict) and row.get("status") not in ("done", "failed")}

    bytes_done = 0
    covered_files = 0
    partial_files = 0
    for entry_id, source, declared_bytes in plan_targets:
        target = destination / entry_id / (
            source.get("path") or _basename(source["url"]))
        if target.as_posix() in done_paths:
            covered = declared_bytes
        else:
            covered = ledger_covered(target, declared_bytes)
        if declared_bytes > 0 and covered >= declared_bytes:
            covered_files += 1
            bytes_done += declared_bytes
        elif covered or target.as_posix() in state_partial_paths:
            partial_files += 1
            bytes_done += min(covered, declared_bytes)
    rate = None
    eta = None
    samples = _read_samples(destination, state)
    if len(samples) >= 2:
        # Average over the recent window instead of a single delta: coverage is
        # updated in 8 MiB sub-range steps, so minute samples are bursty.
        window = [row for row in samples[-31:]
                  if isinstance(row.get("bytes"), int)]
        if len(window) >= 2:
            span = window[-1]["t"] - window[0]["t"]
            grown = window[-1]["bytes"] - window[0]["bytes"]
            if span >= 120 and grown > 0:
                speed = grown / span
                if speed <= 50 * 1024 * 1024:
                    rate = speed
        remaining = max(declared - bytes_done, 0) if declared else None
        if rate and remaining is not None:
            eta = int(remaining / rate)
    if not state.get("updated_at") and samples:
        state["updated_at"] = time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(samples[-1]["t"]))
    return {
        "plan_id": document.get("asset_plan_id") or document.get("plan_id"),
        "plan_path": str(path),
        "library": name,
        "library_version": selected,
        "dest": str(destination),
        "state_path": str(state_path),
        "updated_at": state.get("updated_at"),
        "files_expected": expected,
        "files_done": covered_files,
        "files_partial": partial_files,
        "files_failed": len(failed),
        "bytes_done": bytes_done,
        "bytes_declared": declared,
        "remaining_bytes": max(declared - bytes_done, 0) if declared else None,
        "bytes_per_second": round(rate, 1) if rate else None,
        "eta_seconds": eta,
        "failures": [
            {"path": row.get("path"), "error": row.get("error")} for row in failed
        ],
    }
