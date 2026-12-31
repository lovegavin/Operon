"""Install, remove, list and resolve operator libraries.

Installed libraries live under ``<root>/libraries/<name>/<version>/`` and hold a
canonical ``operonsi_library/<name>/`` payload plus ``wheel.sha256``.  An index
(``library-index/1``) retains release digests even after uninstall. Listing
still scans the installed files; a retained digest never supplies an operator.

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
import stat
import tempfile
import uuid
from contextlib import contextmanager
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..bytecode import io_path
from ..graphs.bindings import form_counts
from .manifest import (
    LIBRARY_MANIFEST_FILE,
    SEMVER_RE,
    LibraryError,
    canonical_library,
    operator_declaration,
    operator_entries,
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


def _remember_release(releases, entry):
    name = validate_library_name(entry["name"])
    version = validate_library_version(entry["version"])
    digest = entry["package_sha256"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise LibraryError("library_index_invalid", "Invalid library release digest", "package_sha256")
    if releases.setdefault((name, version), digest) != digest:
        raise LibraryError(
            "library_identity_conflict",
            f"library {name} {version} already has different contents; publish a new library version",
            "library.version",
        )


def _index_records(document, *, read_only=False):
    timestamps, releases = {}, {}
    installed = document["libraries"]
    history = document.get("releases", [])
    if (document["schema"] != INDEX_SCHEMA or not isinstance(installed, list)
            or not isinstance(history, list)):
        raise ValueError
    for entry in [*history, *installed]:
        try:
            _remember_release(releases, entry)
        except (KeyError, TypeError, LibraryError):
            if not read_only:
                raise
            # Conflicting pins cannot hide independent releases from a catalog.
            if isinstance(entry, dict) and all(isinstance(entry.get(k), str) for k in ("name", "version")):
                releases[entry["name"], entry["version"]] = None
    if not read_only:
        timestamps = {(entry["name"], entry["version"]): entry["installed_at"]
                      for entry in installed if isinstance(entry.get("installed_at"), str)}
    return timestamps, releases


def _index_snapshot(root: str | Path, *, read_only=False):
    """Carry existing release pins forward, including the first uninstall of an indexed library."""
    path = libraries_root(root) / INDEX_FILE
    if not _entry(path, directory=False):
        return {}, {}
    try:
        return _index_records(read_manifest_document(path), read_only=read_only)
    except (KeyError, TypeError, ValueError, LibraryError) as error:
        if isinstance(error, LibraryError) and error.code == "library_identity_conflict":
            raise
        raise LibraryError("library_index_invalid", "Cannot read the library release history", "path") from error


def _write_index(root: str | Path, previous, releases, fresh) -> None:
    """Publish the installed set and immutable release pins in the same rename."""
    base = libraries_root(root)
    libraries = []
    for entry in _scan_libraries(root, releases=releases):
        _remember_release(releases, entry)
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
    if fresh.keys() - {(item["name"], item["version"]) for item in libraries}:
        raise LibraryError("library_not_installed", "Cannot index the published library", "path")
    history = [{"name": name, "version": version, "package_sha256": digest}
               for (name, version), digest in sorted(releases.items())]
    document = {"schema": INDEX_SCHEMA, "libraries": libraries, "releases": history}
    temporary = tempfile.NamedTemporaryFile(dir=base, prefix=f".{INDEX_FILE}.", suffix=".tmp", delete=False)
    try:
        with temporary:
            temporary.write(canonical_json_bytes(document))
        os.replace(temporary.name, base / INDEX_FILE)
    except BaseException:
        Path(temporary.name).unlink(missing_ok=True)
        raise


def _tree_path(directory: Path) -> Path:
    # A capsule ID appears twice above the operator digest. Use the same native
    # paths as the graph catalog for deep reads, staging, rollback and cleanup.
    return io_path(directory) if os.name == "nt" else directory


def _installed_state(directory: Path, name: str, version: str) -> dict:
    """Validate one install tree and return its record."""

    native = _tree_path(directory)
    payload_root = native / WHEEL_DIST / name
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
        digest = (native / DIGEST_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        digest = ""
    return {
        "name": name,
        "version": version,
        "digest": digest,
        "package_sha256": computed,
        "operators": [operator["id"] for operator in manifest["operators"]],
        "path": str(directory),
    }


def _scan_libraries(root: str | Path, name: str | None = None, *, releases=None) -> list[dict]:
    """Walk installed libraries, skipping staging and trash directories."""

    base = libraries_root(root)
    if not base.is_dir():
        return []
    if releases is None:
        try:
            _, releases = _index_snapshot(root, read_only=True)
        except (LibraryError, OSError):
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
                entry = _installed_state(version_dir, name_dir.name, version_dir.name)
                pin = releases.get((name_dir.name, version_dir.name), entry["package_sha256"])
                if pin == entry["package_sha256"]:
                    entries.append(entry)
            except (LibraryError, OSError, UnicodeError, ValueError):
                # A partial or tampered install is not an installed library.
                # Read-only catalog views must remain usable while it is repaired.
                continue
    entries.sort(key=lambda entry: (entry["name"], _parse_version(entry["version"])))
    return entries


def _installed_manifest(entry: Mapping[str, Any], *, companions=None) -> dict:
    """Re-read the manifest of an already validated install tree."""

    path = _tree_path(Path(entry["path"])) / WHEEL_DIST / entry["name"] / LIBRARY_MANIFEST_FILE
    document = read_manifest_document(path)
    files = payload_files(path.parent)
    manifest = validate_manifest(document, files, where=str(path))
    if (manifest["library"] != {"name": entry["name"], "version": entry["version"]}
            or document.get("package_sha256") != entry["package_sha256"]
            or payload_digest(manifest, files) != entry["package_sha256"]):
        raise LibraryError("library_digest_mismatch", "installed library changed", "package_sha256")
    if companions is not None:
        from ..capsules import validation
        from .package import _check_operators
        _check_operators(manifest, files)
        for meta, module, _ in operator_entries(manifest, files):
            companions[meta["library_id"], meta["library_version"], meta["operator_id"]] = validation.companions(files, module)
    return manifest


def _write_payload(directory: Path, package: Mapping[str, Any]) -> None:
    """Materialize a validated wheel payload under a staging directory."""

    name = package["name"]
    directory = _tree_path(directory)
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


def _unexpected(path: Path) -> LibraryError:
    return LibraryError("library_path_conflict", f"Unexpected library storage entry: {path}", "path")


def _entry(path: Path, *, directory: bool = True) -> bool:
    """Only traverse plain directories and files, including on Windows."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(info.st_mode) if directory else
                    stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise _unexpected(path)
    return True


@contextmanager
def _library_writer(base: Path):
    """All versions share one index, so serialize the entire update across processes."""
    _entry(base)
    base.mkdir(parents=True, exist_ok=True)
    lock = base / ".maintenance.lock"
    _entry(lock, directory=False)
    with lock.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        _entry(base / INDEX_FILE, directory=False)
        _entry(base / TRASH_DIR)
        yield


def _managed_version(path: Path, name: str, version: str) -> dict:
    """Confirm ownership of every entry before retiring an installation."""
    path = _tree_path(path)
    dist, digest = path / WHEEL_DIST, path / DIGEST_FILE
    if (not _entry(path) or set(path.iterdir()) != {dist, digest}
            or not _entry(digest, directory=False) or not _entry(dist)
            or set(dist.iterdir()) != {dist / name}):
        raise _unexpected(path)
    # The payload digest covers files, but not empty directories or reparse points.
    pending = [dist / name]
    while pending:
        folder = pending.pop()
        _entry(folder)
        children = list(folder.iterdir())
        if not children:
            raise _unexpected(folder)
        for child in children:
            if child.is_dir():
                pending.append(child)
            else:
                _entry(child, directory=False)
    if not re.fullmatch(rb"[0-9a-f]{64}\r?\n", digest.read_bytes()):
        raise _unexpected(digest)
    return _installed_state(path, name, version)


def _discard(path: Path, identity, previous=None) -> None:
    """Best-effort cleanup must leave a reused path or changed backup alone."""
    try:
        if not os.path.samestat(identity, path.lstat()):
            return
        if previous is not None:
            current = _managed_version(path, previous["name"], previous["version"])
            if any(current[key] != previous[key] for key in ("digest", "package_sha256")):
                return
        shutil.rmtree(_tree_path(path))
    except (OSError, LibraryError, ValueError):
        pass


def _commit_version(root, target: Path, *, staging: Path | None, replace: bool,
                    package_sha256: str | None = None) -> None:
    """Keep the old directory recoverable until the index rename succeeds."""
    base = libraries_root(root)
    name, version = target.parent.name, target.name
    timestamps, releases = _index_snapshot(root)
    backup = None
    published = False
    if staging is not None:
        _remember_release(releases, {"name": name, "version": version, "package_sha256": package_sha256})
        prepared = staging.lstat()
    if replace:
        original = target.lstat()
        previous = _managed_version(target, name, version)
        _remember_release(releases, previous)
        backup = base / TRASH_DIR / uuid.uuid4().hex
        backup.parent.mkdir(exist_ok=True)
        if os.path.lexists(backup):
            raise _unexpected(backup)
        os.replace(target, backup)
    try:
        if staging is not None:
            if os.path.lexists(target):
                raise _unexpected(target)
            os.replace(staging, target)
            published = True
        _write_index(root, timestamps, releases, fresh={(name, version): _now()} if published else {})
    except BaseException:
        try:
            if published:
                if os.path.lexists(staging) or not os.path.samestat(prepared, target.lstat()):
                    raise _unexpected(target)
                _managed_version(target, name, version)
                os.replace(target, staging)
            if backup is not None:
                if os.path.lexists(target):
                    raise _unexpected(target)
                os.replace(backup, target)
        except (OSError, LibraryError) as error:
            detail = {"path": str(target)}
            if backup is not None:
                detail["backup"] = str(backup)
            raise LibraryError("library_rollback_failed", "Could not restore the library directory",
                               "path", detail) from error
        raise
    if backup is not None:
        _discard(backup, original, previous)


def _check_registered_identities(manifest, files):
    """A library cannot change a known operator's source or declaration under its existing key."""
    from ..capsules import interpreter
    from ..capsules.sources import collect
    from ..graphs.bindings import _identity

    declarations = list(operator_entries(manifest, files))
    entries = {entry for _, entry, _ in declarations}
    for metadata, entry, item in declarations:
        key = _identity(metadata)
        if interpreter.has_approved_identity(key):
            try:
                if "origin" in item:
                    from .adoption import read_operator
                    source = read_operator(files, key)[0][1]
                else:
                    source = collect(entry, files, assets=metadata["assets"], other_entries=entries)
                interpreter.check_trusted({key: (metadata, source)})
            except ValueError as error:
                raise LibraryError("library_identity_conflict",
                                   f"Operator {key} already has different contents", "operators") from error


def _workspace_package(path):
    """Index the original five files of the table distribution in the same workspace store."""
    if not path.name.startswith("operonsi_table_library-"):
        package = read_library_wheel(path)
        return package, wheel_filename(package["name"], package["version"])

    from hashlib import sha256
    from io import BytesIO
    from zipfile import ZipFile

    from .. import table_wheel
    from .package import _check_operators

    try:
        raw = table_wheel.release_bytes(path, require_region=True)
        with ZipFile(BytesIO(raw)) as archive:
            parts = table_wheel._contents(archive)
    except (OSError, ValueError, KeyError) as exc:
        raise LibraryError("library_wheel_invalid", str(exc), "wheel") from exc
    files, entries = {}, []
    for name in sorted(table_wheel.ALL):
        folder = name.replace(".", "_")
        for member in table_wheel.OPERATOR_FILES:
            files[f"{folder}/{member}"] = parts[f"{name}/{member}"]
        meta = json.loads(files[f"{folder}/operator.json"])
        version = meta.pop("library_version")
        meta.pop("library_id")
        identifier = meta.pop("operator_id")
        entries.append(dict(meta, id=identifier, title=name, entry=f"{folder}.operator:run"))
    library = dict(name="tables", version=version)
    manifest = validate_manifest(dict(library=library, operators=entries), files)
    _check_operators(manifest, files, creating=True)
    return (dict(**library, manifest=manifest, files=files, digest=sha256(raw).hexdigest(),
                 package_sha256=payload_digest(manifest, files)),
            f"operonsi_table_library-{version}-py3-none-any.whl")


def install_library(
    root: str | Path,
    wheel: str | Path,
    *,
    replace: bool = False,
    expected_sha256: str | None = None,
    confirm=None,
) -> dict:
    """Install one wheel into ``root`` and return its installed record.

    ``expected_sha256`` pins the wheel artifact hash (the ``digest`` field); it
    is checked before anything is staged.  Installing an existing pair fails
    with ``library_exists`` unless ``replace=True`` reinstalls the same payload.
    """

    path = Path(wheel)
    if path.suffix != ".whl":
        raise LibraryError("library_wheel_invalid", "Select a .whl operator library", "wheel")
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
    package, expected_name = _workspace_package(path)
    if package["digest"] != digest or file_sha256(path) != digest:
        raise LibraryError("library_digest_mismatch", "Wheel changed while reading it", "sha256")
    _check_registered_identities(package["manifest"], package["files"])
    name = package["name"]
    version = package["version"]
    if path.name != expected_name:
        raise LibraryError(
            "library_wheel_invalid",
            f"wheel file name must be {expected_name}",
            "wheel",
            {"actual": path.name},
        )
    base = libraries_root(root)
    final = library_path(root, name, version)
    with _library_writer(base):
        _entry(final.parent)
        replaced = _entry(final)
        if replaced and not replace:
            raise LibraryError(
                "library_exists",
                f"library {name} {version} is already installed",
                "path",
            )
        _entry(base / STAGING_DIR)
        (base / STAGING_DIR).mkdir(exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=base / STAGING_DIR))
        identity = staging.lstat()
        try:
            _write_payload(staging, package)
            staged = _managed_version(staging, name, version)
            if staged["digest"] != digest or staged["package_sha256"] != package["package_sha256"]:
                raise LibraryError("library_digest_mismatch", "Staged library changed", "package_sha256")
            if confirm is not None:
                from .adoption import _check_conflicts
                _check_conflicts(root, package["manifest"], package["files"])
                confirm()
            final.parent.mkdir(exist_ok=True)
            _commit_version(root, final, staging=staging, replace=replaced,
                            package_sha256=package["package_sha256"])
        finally:
            _discard(staging, identity)
    return {
        "name": name,
        "version": version,
        "digest": digest,
        "path": str(final),
        "package_sha256": package["package_sha256"],
        "replaced": replaced,
    }


def _document_references(node: Any, name: str, version: str) -> bool:
    """Find a bound operator from the selected library release."""

    if isinstance(node, Mapping):
        if (node.get("library_id") == name and node.get("library_version") == version
                and isinstance(node.get("operator_id"), str) and node["operator_id"]):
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
        # Frozen plans carry their own source (docs/protocol/operator-library.md).
        paths.extend(sorted(capsules.rglob("manifest.json")))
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
    with _library_writer(libraries_root(root)):
        if not _entry(target.parent) or not _entry(target):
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
        _commit_version(root, target, staging=None, replace=True)
        try:
            target.parent.rmdir()
        except OSError:
            pass
    return {"name": name, "version": version, "path": str(target)}


def list_libraries(root: str | Path, *, name: str | None = None) -> list[dict]:
    """List installed libraries sorted by name and then semantic version."""

    if name is not None:
        validate_library_name(name, "name")
    fields = ("name", "version", "digest", "package_sha256", "operators")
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


def _operator_entries(root, library, library_version):
    if library is not None:
        validate_library_name(library, "library")
    if library_version is None:
        return _scan_libraries(root, name=library)
    if library is None:
        raise LibraryError("library_name_invalid", "--library-version requires --library", "library")
    return [resolve_library(root, library, version=library_version)]


def _operator_rows(entry, *, details=False):
    companions = {} if details else None
    try:
        operators = _installed_manifest(entry, companions=companions)["operators"]
    except (LibraryError, OSError, ValueError):
        raise LibraryError(
            "library_digest_mismatch", "installed library changed during catalog lookup", "library"
        ) from None
    for operator in operators:
        row = {
            **operator.get("origin", {"library_id": entry["name"], "library_version": entry["version"],
                                        "operator_id": operator["id"]}),
            "form_counts": form_counts(operator),
            "title": operator["title"],
            "entry": operator["entry"],
            "parameters": operator["parameters"],
        }
        if details:
            from ..capsules import validation
            row.update(validation.details(companions[row["library_id"], row["library_version"], row["operator_id"]]))
        yield row, operator


def list_operators(
    root: str | Path, *, library: str | None = None, library_version: str | None = None,
) -> list[dict]:
    """List installed operators by library, release and operator ID."""

    rows = [
        row
        for entry in _operator_entries(root, library, library_version)
        for row, _ in _operator_rows(entry)
    ]
    rows.sort(
        key=lambda row: (row["library_id"], _parse_version(row["library_version"]), row["operator_id"])
    )
    return rows


def show_operator(
    root: str | Path, library: str, operator_id: str, *, library_version: str | None = None,
) -> dict:
    """Return the unique matching declaration per docs/protocol/operator-library.md."""

    name = validate_library_name(library, "library")
    entries = _operator_entries(root, name, library_version)
    if not entries:
        raise LibraryError(
            "library_not_installed", f"library {name} is not installed", "library"
        )
    candidates = [
        (row, operator, entry)
        for entry in entries if operator_id in entry["operators"]
        for row, operator in _operator_rows(entry, details=True) if row["operator_id"] == operator_id
    ]
    if not candidates:
        raise LibraryError(
            "library_not_installed",
            f"operator {operator_id!r} is not installed by library {name}",
            "operator_id",
            {"available": sorted({item for entry in entries for item in entry["operators"]})},
        )
    if len(candidates) > 1:
        versions = [row["library_version"] for row, _, _ in candidates]
        raise LibraryError(
            "operator_ambiguous",
            f"{operator_id} occurs in multiple library versions. "
            f"Select --library-version from {', '.join(versions)}.",
            "library_version", {"available": versions},
        )
    row, operator, entry = candidates[0]
    return {**row, "declaration": operator_declaration(operator, entry)}


def _read_asset_plan(path: Path) -> dict:
    from ..assets.errors import AssetError
    from ..assets.plan import load_plan

    try:
        return load_plan(path)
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
) -> tuple[dict, str | None, str | None, Path | None]:
    from ..assets.errors import AssetError
    from ..assets.library_files import installed_selection

    if plan is not None:
        if library is not None or version is not None:
            raise LibraryError("invalid_argument", "Choose either a plan or an installed library", "plan")
        path = Path(plan)
        return _read_asset_plan(path), None, None, path
    rows = list_libraries(root, name=library)
    if version is not None:
        rows = [row for row in rows if row.get("version") == version]
    if not rows:
        raise LibraryError(
            "library_not_installed",
            f"library {library or '<only>'} {version or ''}".strip() + " is not installed",
            "library",
        )
    if library is None and len({row["name"] for row in rows}) > 1:
        raise LibraryError(
            "library_ambiguous",
            "several libraries are installed; pass --library",
            "library",
            {"available": sorted({row["name"] for row in rows})},
        )
    row = rows[-1]
    name = str(row.get("name"))
    selected = str(row.get("version"))
    try:
        document = installed_selection(root, name, selected, None, None)
    except AssetError as error:
        raise LibraryError(error.code, str(error), "library") from error
    return document, name, selected, None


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


def _fetch_destination(root, document, path, dest, account):
    """Keep installed selections in the current workspace, ready for offline deployment."""
    if dest is not None or not account:
        return Path(dest) if dest else Path(root) / "asset-files"

    from ..assets.errors import AssetError
    from ..assets.resolver import _workspace_root
    from ..assets.store import AssetStore

    try:
        workspace = _workspace_root(root, account["username"], created_at=account["created_at"])
        base = workspace / "asset-files"
        directory = base / document["plan_id"]
        AssetStore._check_directory(base)
        AssetStore._check_directory(directory)
        return directory
    except (AssetError, KeyError, OSError, RuntimeError, ValueError) as error:
        raise LibraryError("asset_path_denied", "Invalid workspace download directory", "dest") from error


def fetch_library_assets(
    root: str | Path,
    *,
    library: str | None = None,
    version: str | None = None,
    plan: str | None = None,
    dest: str | Path | None = None,
    account=None,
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
    destination = _fetch_destination(root, document, path, dest, account)
    try:
        result = fetch_assets(
            document,
            destination,
            concurrency=concurrency,
            resume=resume,
            dry_run=dry_run,
            only=only,
            max_entries=max_entries,
            installed_data=Path(root) if path is None else None,
            on_progress=on_progress,
        )
    except AssetError as error:
        raise LibraryError(error.code, str(error), "plan") from error
    except OSError as error:
        raise LibraryError("asset_fetch_failed", str(error), "dest") from error
    result.update(library=name, library_version=selected, plan_path=str(path) if path is not None else None)
    return result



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
    expected_plan=None,
    accounts=None,
    install_root=None,
) -> dict:
    """Supply declared files per docs/protocol/asset-library.md or install an explicit resource plan."""
    from ..assets.errors import AssetError
    from ..assets.install import install_plan

    document, name, selected, path = _find_deploy_plan(
        root, library=library, version=version, plan=plan
    )
    # Check the validated document that will actually be used, including
    # edits which retain a saved plan's id (docs/protocol/asset-plan.md).
    if expected_plan is not None:
        if path is None:
            raise LibraryError("asset_plan_changed", "Approval requires the exact saved plan", "plan")
        digest = document.get("content_sha256") or document["plan_id"]
        if (document["plan_id"] != expected_plan["plan_id"]
                or digest != expected_plan["content_sha256"]):
            raise LibraryError("asset_plan_changed", "Deployment plan changed after approval", "plan")
    store_root = Path(store) if store else Path(root) / "assets"
    selected_files = isinstance(document.get("source"), dict) and "files" in document["source"]
    offline_selection = selected_files and path is not None and fetched_dir is not None
    if selected_files and (store is not None or mode not in ("link", "auto") or force):
        raise LibraryError("invalid_argument", "Use the root's shared library and hardlinks", "plan")
    if fetched_dir is not None and path is not None:
        if selected_files and not document["source"].get("packaged"):
            raise LibraryError("invalid_argument", "Choose a saved selection from an installed library", "plan")
        if not selected_files and expected_plan and expected_plan.get("request_sha256"):
            raise LibraryError("invalid_argument", "Offline tasks need a saved library selection", "plan")
    try:
        if selected_files:
            from ..assets.local_files import deploy_selection

            if offline_selection:
                from ..assets.inspection import reference, saved_match

                # A workspace copy may outlive edits to the published selection.
                current = saved_match(root, document["plan_id"])
                if not current or reference(current[1]) != reference(document):
                    raise AssetError("asset_plan_changed", "Reload the saved selection before linking files")
            result = deploy_selection(Path(root), account, document, dry_run=dry_run,
                                      max_bytes=max_bytes, budget_bytes=budget_bytes,
                                      approved=expected_plan is not None, fetched_dir=fetched_dir,
                                      accounts=accounts, install_root=install_root)
            result.update(store=str(store_root), store_kind="root_files")
            if offline_selection:
                result.update(reference(document))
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
                fetched_dir=fetched_dir,
                on_progress=on_progress,
            )
    except AssetError as error:
        raise LibraryError(getattr(error, "code", "asset_install_failed"), str(error), "plan") from error
    payload = dict(result)
    payload.update(
        library=name,
        library_version=selected,
        plan_path=str(path) if path is not None else None,
    )
    payload["bytes_installed"] = sum(
        int(item.get("size") or 0) for item in payload.get("installed", [])
    )
    payload["bytes_skipped"] = sum(
        int(item.get("size") or 0) for item in payload.get("skipped", [])
    )
    payload["unverified"] = bool(payload.get("recorded_sha256"))
    if fetched_dir is not None:
        from ..assets.sources import supply_files

        single_file = "files" in document["source"]
        payload["unverified"] = any(not item.get("sha256") for entry in document["entries"]
                                    for group in supply_files(entry, single_file=single_file) for item in group)
    return payload


def verify_library_assets(
    root: str | Path,
    *,
    library: str | None = None,
    version: str | None = None,
    plan: str | None = None,
    dest: str | Path | None = None,
    account=None,
    digest_limit: int | None = None,
) -> dict:
    """Check every fetched file against an asset plan without touching the network.

    ``supply_files`` resolves each entry into distinct payload paths, treating
    mirror URLs for the same path as one payload.  Rows and counts therefore
    describe files rather than entries; ``no_source`` remains an entry-level
    placeholder.  Expected and checked totals keep length and digest coverage
    explicit: a file without a declared sha256 (or one beyond ``digest_limit``)
    can be structurally okay without being presented as digest-verified.
    """
    import hashlib

    from ..assets.errors import AssetError
    from ..assets.fetch import _download_layout, _file_limits, _file_target, _size_matches
    from ..assets.sources import supply_files

    document, name, selected, path = _find_deploy_plan(
        root, library=library, version=version, plan=plan
    )
    destination = _fetch_destination(root, document, path, dest, account)
    entries = [item for item in document.get("entries") or [] if isinstance(item, dict)]
    limits = _file_limits(document)
    counts = {"ok": 0, "missing": 0, "size_mismatch": 0, "digest_mismatch": 0, "no_source": 0}
    results: list[dict] = []
    digest_checked = 0
    bytes_seen = 0
    files_total = link_files = 0
    bytes_expected = 0
    length_expected = 0
    length_checked = 0
    digest_expected = 0
    try:
        layout = _download_layout(entries)
    except AssetError as error:
        raise LibraryError(error.code, str(error), "plan") from error
    for entry in entries:
        try:
            files, links = supply_files(entry, layout=layout, single_file=entry["id"] in limits)
            link_files += len(links)
        except AssetError as error:
            raise LibraryError(error.code, str(error), "plan") from error
        if not files and not links:
            counts["no_source"] += 1
            results.append({"id": entry.get("id"), "status": "no_source"})
            continue
        for item in files:
            files_total += 1
            relative = str(item.get("path") or "")
            try:
                target = _file_target(destination.resolve(), item)
            except AssetError as error:
                raise LibraryError(error.code, str(error), "plan") from error
            declared = int(item["size"]) if item.get("size") is not None else None
            digest = str(item.get("sha256") or "")
            bounds = limits.get(entry["id"], {})
            if declared is not None or bounds:
                length_expected += 1
                bytes_expected += declared or 0
            if digest:
                digest_expected += 1
            row = {
                "id": entry.get("id"),
                "platform": entry["platform"],
                "version": entry["version"],
                "path": relative,
                "status": "ok",
                "target": str(target),
                "bytes": None,
                "expected_bytes": declared,
                **bounds,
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
            if declared is not None or bounds:
                length_checked += 1
                if not _size_matches({**item, **bounds}, actual):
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
        "plan_path": str(path) if path is not None else None,
        "library": name,
        "library_version": selected,
        "dest": str(destination),
        "entries": len(entries),
        "files": files_total,
        "link_files": link_files,
        "files_total": files_total,
        "counts": counts,
        "bytes_seen": bytes_seen,
        "bytes_expected": bytes_expected,
        "length_expected": length_expected,
        "length_checked": length_checked,
        "digest_expected": digest_expected,
        "digest_checked": digest_checked,
        "digest_unchecked": digest_expected - digest_checked,
        "verified": files_total > 0 and counts["ok"] == files_total == digest_checked and not counts["no_source"],
        "failures": [row for row in results if row.get("status") != "ok"],
        "results": results,
    }

def _read_samples(destination: Path, state: dict) -> list[dict[str, int]]:
    """Use samples from the current transfer, ignoring incomplete writes."""
    from collections import deque

    def valid(row):
        return (isinstance(row, dict) and type(row.get("t")) is int and 0 <= row["t"] < 2**34
                and type(row.get("bytes")) is int and 0 <= row["bytes"] < 2**63)

    transfer = state.get("transfer")
    if isinstance(transfer, str) and transfer:
        recent = deque(maxlen=31)
        try:
            with (destination / ".fetch-samples.jsonl").open("rb") as sidecar:
                for line in sidecar:
                    try:
                        row = json.loads(line)
                    except (ValueError, RecursionError):
                        continue
                    if valid(row) and row.get("transfer") == transfer:
                        recent.append({"t": row["t"], "bytes": row["bytes"]})
        except OSError:
            return []
        rows = list(recent)
    else:
        samples = state.get("samples")
        rows = [row for row in samples if valid(row)] if isinstance(samples, list) else []
    rows.sort(key=lambda row: row["t"])
    return rows


def fetch_status(
    root: str | Path,
    *,
    library: str | None = None,
    version: str | None = None,
    plan: str | None = None,
    dest: str | Path | None = None,
    account=None,
) -> dict:
    """Summarise a fetch loop's durable state without touching the network."""
    document, name, selected, path = _find_deploy_plan(
        root, library=library, version=version, plan=plan
    )
    from ..assets.errors import AssetError
    from ..assets.fetch import _file_limits, _intact, _load_state, _partial_bytes, _plan_files, _private_file

    destination = _fetch_destination(root, document, path, dest, account).resolve()
    state_path = destination / ".fetch-state.json"
    bytes_done = covered_files = partial_files = declared = verified = 0
    failed = []
    try:
        state = _load_state(destination, document)
        _private_file(destination / ".fetch-samples.jsonl")
        files = state.get("files", {})
        items, link_files = _plan_files(document.get("entries") or [], destination, limits=_file_limits(document))
        expected = len(items)
        for item in items:
            declared += item.get("size") or 0
            record = files.get(item["target"])
            if not isinstance(record, dict):
                continue
            if _intact(item, record):
                covered_files += 1
                verified += int(bool(item.get("sha256")))
                bytes_done += record["bytes"]
                continue
            if record.get("status") == "done":
                failed.append({"path": item["path"], "error": "Missing or changed after download"})
                continue
            if record.get("status") == "failed":
                failed.append({"path": item["path"], "error": record.get("error")})
            covered = _partial_bytes(item)
            if covered or record.get("status") == "partial":
                partial_files += 1
                bytes_done += covered
    except AssetError as error:
        raise LibraryError(error.code, str(error), "plan") from error
    rate = None
    eta = None
    samples = _read_samples(destination, state) if state else []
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
        "plan_path": str(path) if path is not None else None,
        "library": name,
        "library_version": selected,
        "dest": str(destination),
        "state_path": str(state_path),
        "updated_at": state.get("updated_at"),
        "files_expected": expected,
        "link_files": link_files,
        "files_done": covered_files,
        "files_verified": verified,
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
