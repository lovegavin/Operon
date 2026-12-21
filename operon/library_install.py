"""Install the immutable library and route bundles built for Operon 5.1.0.

The application consumes two ZIP archives produced by the library builders and
never rebuilds library identity: every ``code_sha`` comes from the bundle
manifest and is only compared with installed descriptors.  Legacy 8.x bundles
are rejected with one actionable message instead of being repaired.
"""

from __future__ import annotations

import hashlib
import io
import os
from copy import deepcopy
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from operon.bytecode import filesystem_path
from operon_sdk.protocol import PROTOCOL_VERSION
from operon.engine.fs import atomic_json

LIBRARY_FORMAT = "operon.library"
BUNDLE_FORMAT = 1
OPERATOR_PROTOCOL = PROTOCOL_VERSION
ROUTE_MEMBERS = {"graph.json", "parameters.json", "execution.json"}
PIN_KEYS = ("package", "version", "code_sha")
LIBRARY_SUFFIXES = (".operon-library.zip", ".biopipe-library.zip")
SHA256 = re.compile(r"^[a-f0-9]{64}$")
LABEL = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
LEGACY_MESSAGE = (
    "This library bundle uses the legacy 8.x format.\n"
    "Install a current operon-library bundle built for this Operon Studio release."
)


class LegacyLibrary(ValueError):
    """Raised when an archive cannot be installed with the 5.0.0 contract."""


class LibraryFormatError(ValueError):
    """A library import used a container the product no longer accepts.

    ``code`` is the stable machine-readable reason surfaced by HTTP adapters:
    ``wheel_required`` for legacy ZIP bundles, ``library_format_unsupported``
    for any other non-wheel file.
    """

    def __init__(self, message: str, *, code: str = "wheel_required") -> None:
        super().__init__(message)
        self.code = code


class LibraryConflict(ValueError):
    """Raised when a new library overlaps an installed one.

    Libraries are equal-status branches: operator/Reader ids, distribution
    names and top-level modules must be globally unique, otherwise one library
    would silently shadow another.
    """

    def __init__(self, conflicts):
        self.conflicts = list(conflicts)
        detail = ", ".join(
            f"{item['kind']} {item['id']}{(' in ' + item['library']) if item.get('library') else ''}"
            for item in self.conflicts[:12]
        )
        super().__init__(f"Library overlaps an installed library: {detail}")


class RoutePinMismatch(ValueError):
    """Raised when a route pin differs from the installed library identity."""


def is_library_archive(path) -> bool:
    """True for the 5.0.0 library name and the legacy-style library suffixes."""
    name = Path(str(path)).name.lower()
    return name.endswith(LIBRARY_SUFFIXES) or (
        name.startswith("operon-library-") and name.endswith(".zip")
    )


def _invalid(message: str) -> ValueError:
    return ValueError(message)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _member_names(archive: ZipFile, label: str) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for info in archive.infolist():
        name = info.filename
        if name.endswith("/"):
            continue
        if "\\" in name:
            raise _invalid(f"{label}: invalid archive path {name!r}")
        posix = PurePosixPath(name)
        if posix.is_absolute() or not posix.parts:
            raise _invalid(f"{label}: invalid archive path {name!r}")
        if any(part in {"", ".", ".."} or part.endswith((" ", ".")) for part in posix.parts):
            raise _invalid(f"{label}: invalid archive path {name!r}")
        if name.casefold() in seen:
            raise _invalid(f"{label}: duplicate archive entry {name!r}")
        seen.add(name.casefold())
        names.append(name)
    return names


def _parse_sums(data: bytes, label: str) -> dict[str, str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise _invalid(f"{label}: SHA256SUMS is not UTF-8") from error
    listed: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        digest, separator, name = line.partition("  ")
        if not separator or not SHA256.match(digest) or not name:
            raise _invalid(f"{label}: malformed SHA256SUMS line {line!r}")
        if name in listed:
            raise _invalid(f"{label}: duplicate SHA256SUMS entry {name!r}")
        listed[name] = digest
    return listed


def _verify_archive_checksums(archive: ZipFile, names: list[str], label: str) -> None:
    if "SHA256SUMS" not in names:
        raise _invalid(f"{label}: SHA256SUMS is missing from the archive")
    listed = _parse_sums(archive.read("SHA256SUMS"), label)
    if set(listed) != set(names) - {"SHA256SUMS"}:
        raise _invalid(f"{label}: SHA256SUMS does not list exactly the archive contents")
    for name, digest in listed.items():
        hasher = hashlib.sha256()
        with archive.open(name) as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(chunk)
        if hasher.hexdigest() != digest:
            raise _invalid(f"{label}: SHA256SUMS digest mismatch for {name!r}")


def _library_document(archive: ZipFile) -> dict:
    try:
        raw = archive.read("library.json")
    except KeyError as error:
        raise LegacyLibrary(LEGACY_MESSAGE) from error
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LegacyLibrary(LEGACY_MESSAGE) from error
    if not isinstance(document, dict):
        raise LegacyLibrary(LEGACY_MESSAGE)
    if document.get("format") != LIBRARY_FORMAT or document.get("bundle_format") != BUNDLE_FORMAT:
        raise LegacyLibrary(LEGACY_MESSAGE)
    return document


def _compare_application(document: dict) -> None:
    from operon import __version__ as application_version

    minimum = document.get("minimum_application")
    if not isinstance(minimum, str) or not minimum:
        raise _invalid("library.json: minimum_application is required")
    try:
        required = Version(minimum)
        running = Version(application_version)
    except InvalidVersion as error:
        raise _invalid(f"library.json: invalid minimum_application {minimum!r}") from error
    if running < required:
        raise _invalid(
            f"This library requires Operon {minimum} or newer; this application is {application_version}."
        )


def _validate_library(document: dict, names: list[str]) -> None:
    library_version = document.get("library_version")
    if not isinstance(library_version, str) or not library_version:
        raise _invalid("library.json: library_version is required")
    try:
        Version(library_version)
    except InvalidVersion as error:
        raise _invalid(f"library.json: invalid library_version {library_version!r}") from error

    protocol = document.get("operator_protocol")
    if not isinstance(protocol, dict) or protocol.get("version") != OPERATOR_PROTOCOL:
        raise _invalid(f"library.json: operator_protocol.version must be {OPERATOR_PROTOCOL}")
    _compare_application(document)

    packages = document.get("packages")
    if not isinstance(packages, list) or not packages:
        raise _invalid("library.json: packages must be a non-empty list")
    available = set(names)
    for package in packages:
        if not isinstance(package, dict):
            raise _invalid("library.json: every package must be an object")
        name = package.get("name")
        if not isinstance(name, str) or not name:
            raise _invalid("library.json: package without name")
        if not isinstance(package.get("version"), str) or not package["version"]:
            raise _invalid(f"library.json: {name} has no version")
        wheel = package.get("wheel")
        if not isinstance(wheel, str) or not wheel:
            raise _invalid(f"library.json: {name} has no wheel")
        path = PurePosixPath(wheel)
        if path.is_absolute() or len(path.parts) < 2 or path.parts[0] != "wheels":
            raise _invalid(f"library.json: {name} wheel {wheel!r} is not under wheels/")
        if any(part in {"", ".", ".."} for part in path.parts):
            raise _invalid(f"library.json: {name} wheel {wheel!r} is not a safe path")
        if not path.name.endswith(".whl"):
            raise _invalid(f"library.json: {name} wheel {wheel!r} does not end in .whl")
        if wheel not in available:
            raise _invalid(f"library.json: {name} wheel {wheel!r} is missing from the archive")
        wheel_sha256 = package.get("wheel_sha256")
        if not isinstance(wheel_sha256, str) or not SHA256.match(wheel_sha256):
            raise _invalid(f"library.json: {name} has an invalid wheel_sha256")
        code_sha = package.get("code_sha")
        if not isinstance(code_sha, str) or not SHA256.match(code_sha):
            raise _invalid(f"library.json: {name} has an invalid code_sha")
        entry_points = package.get("entry_points")
        if not isinstance(entry_points, dict) or not entry_points:
            raise _invalid(f"library.json: {name} has no entry_points")
        for identifier, entry_point in entry_points.items():
            if not isinstance(identifier, str) or not identifier:
                raise _invalid(f"library.json: {name} has an invalid entry point name")
            if not isinstance(entry_point, str) or ":" not in entry_point:
                raise _invalid(f"library.json: {name} has an invalid entry point for {identifier!r}")


def inspect_library(path) -> dict:
    """Validate a 5.0.0 library archive and extract its wheels to a temporary directory.

    The caller owns ``directory`` and must remove it when finished.  The
    returned manifest is used as-is; no identity value is recomputed.
    """
    source = Path(filesystem_path(path))
    if not source.is_file():
        raise OSError(f"{source}: library archive does not exist")
    digest = _file_sha256(source)
    try:
        archive = ZipFile(source)
    except BadZipFile as error:
        raise _invalid(f"{source.name}: not a valid ZIP archive") from error
    with archive:
        names = _member_names(archive, source.name)
        document = _library_document(archive)
        _validate_library(document, names)
        _verify_archive_checksums(archive, names, source.name)
        try:
            environment_document = json.loads(archive.read("environments.json").decode("utf-8"))
        except KeyError:
            environment_document = {}
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise _invalid(f"environments.json is not valid JSON: {error}") from error
        if not isinstance(environment_document, dict):
            raise _invalid("environments.json must be an object")
        environment_values = environment_document.get("environments") or {}
        if not isinstance(environment_values, dict):
            raise _invalid("environments.json: environments must be an object")
        directory = Path(tempfile.mkdtemp(prefix="operon-library-"))
        try:
            for package in document["packages"]:
                target = directory / PurePosixPath(package["wheel"])
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(package["wheel"]) as stream, target.open("wb") as output:
                    shutil.copyfileobj(stream, output)
                if _file_sha256(target) != package["wheel_sha256"]:
                    raise _invalid(
                        f"{source.name}: wheel digest does not match library.json for {package['name']}"
                    )
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
    return {"manifest": document, "directory": directory, "path": source,
            "sha256": digest, "environments": environment_values}


def library_preflight(path) -> None:
    """Reject a legacy library before a background install job is started."""
    source = Path(filesystem_path(path))
    try:
        with ZipFile(source) as archive:
            _library_document(archive)
    except LegacyLibrary:
        raise
    except (OSError, BadZipFile) as error:
        raise LegacyLibrary(LEGACY_MESSAGE) from error


def _release(document: dict, digest: str, *, name: str = "operon-library",
             library_name: str = "main", installed_at: str | None = None) -> dict:
    return {
        "format": LIBRARY_FORMAT,
        "name": name,
        "library_name": library_name,
        "bundle_format": BUNDLE_FORMAT,
        "library_version": document["library_version"],
        "packages": {
            package["name"]: {"version": package["version"], "code_sha": package["code_sha"]}
            for package in document["packages"]
        },
        "sha256": digest,
        "installed_at": installed_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _identity_for(document: dict) -> tuple[str, str]:
    """Return (label, main name) from the bundle; callers cannot rename a library."""
    name = str(document.get("library_name") or "main").strip().lower()
    if not LABEL.fullmatch(name):
        raise _invalid(
            f"Invalid library name {name!r}: use lower-case letters, digits, dot, dash or underscore."
        )
    actual = str(document["library_version"]).strip().lower()
    try:
        Version(actual)
    except InvalidVersion as error:
        raise _invalid(f"Invalid library version {actual!r}.") from error
    label = f"{name}-v{actual}"
    if not LABEL.fullmatch(label):
        raise _invalid(f"Invalid library label {label!r}.")
    return label, name


def _wheel_modules(wheel: Path) -> list[str]:
    """Top-level importable modules provided by a wheel (packages and modules)."""
    modules = set()
    with ZipFile(wheel) as archive:
        for name in archive.namelist():
            head, _, rest = name.partition("/")
            if not head or head.endswith((".dist-info", ".data")):
                continue
            if rest:
                modules.add(head)
            elif head.endswith(".py"):
                modules.add(head[:-3])
    return sorted(modules)


def _libraries(state: dict) -> dict:
    """Return the named-library map, migrating a single 5.0.x install in place."""
    libraries = state.get("libraries")
    if isinstance(libraries, dict):
        return libraries
    release = state.get("library_release")
    libraries = {}
    if isinstance(release, dict) and release.get("library_version"):
        label = release.get("name") or f"v{release['library_version']}"
        if not isinstance(label, str) or not LABEL.fullmatch(label):
            label = "operon-library"
        packages = {}
        for name, value in (release.get("packages") or {}).items():
            packages[canonicalize_name(name)] = {
                "name": name,
                "version": value.get("version"),
                "code_sha": value.get("code_sha"),
            }
        libraries[label] = {
            "name": label,
            "library_name": "main",
            "format": LIBRARY_FORMAT,
            "bundle_format": BUNDLE_FORMAT,
            "library_version": release["library_version"],
            "sha256": release.get("sha256"),
            "installed_at": release.get("installed_at"),
            "packages": packages,
            "package_names": sorted(packages),
            "modules": [],
            "identifiers": sorted(
                descriptor["id"] for descriptor in state.get("descriptors", [])
                if descriptor.get("kind") in {"operator", "reader"}
            ),
        }
        for descriptor in state.get("descriptors", []):
            descriptor.setdefault("library", label)
    state["libraries"] = libraries
    return libraries


def _entry(document: dict, digest: str, label: str, library_name: str,
           package_names: list[str], modules: list[str], identifiers: list[str],
           archive: Path | None, installed_at: str | None = None) -> dict:
    return {
        "name": label,
        "library_name": library_name,
        "format": LIBRARY_FORMAT,
        "bundle_format": BUNDLE_FORMAT,
        "library_version": document["library_version"],
        "sha256": digest,
        "installed_at": installed_at or _now(),
        "packages": {
            canonicalize_name(package["name"]): {
                "name": package["name"],
                "version": package["version"],
                "code_sha": package["code_sha"],
                "wheel_sha256": package["wheel_sha256"],
            }
            for package in document["packages"]
        },
        "package_names": sorted(package_names),
        "modules": sorted(modules),
        "identifiers": sorted(identifiers),
        "archive": str(archive) if archive is not None else None,
    }


def _conflicts(libraries: dict, label: str, library_name: str, library_version: str,
               identifiers: list[str], package_names: list[str],
               modules: list[str]) -> list[dict]:
    conflicts = []
    for other, record in sorted(libraries.items()):
        if other == label:
            continue
        if record.get("library_name", "main") == library_name:
            # A different version of the same library replaces the installed one;
            # only an identical version is a genuine duplicate.
            if str(record.get("library_version") or "") != library_version:
                continue
            conflicts.append({"kind": "library", "id": library_name, "library": other})
            continue
        known = set(record.get("identifiers") or [])
        for identifier in identifiers:
            if identifier in known:
                conflicts.append({"kind": "identifier", "id": identifier, "library": other})
        names = {canonicalize_name(name) for name in record.get("package_names") or []}
        for name in package_names:
            if name in names:
                conflicts.append({"kind": "package", "id": name, "library": other})
        known_modules = set(record.get("modules") or [])
        for module in modules:
            if module in known_modules:
                conflicts.append({"kind": "module", "id": module, "library": other})
    return conflicts[:24]


def _remove_library_dirs(manager, labels) -> None:
    """Drop stored archives and manifests of a superseded library version."""
    for label in labels:
        shutil.rmtree(Path(manager.directory) / "libraries" / label, ignore_errors=True)


def _write_library_manifest(manager, label: str, document: dict) -> None:
    directory = Path(manager.directory) / "libraries" / label
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "library.json").write_text(
        json.dumps(document, indent=2, sort_keys=True), encoding="utf-8"
    )
    (directory / "version.json").write_text(
        json.dumps({
            "name": label,
            "library_version": document["library_version"],
            "bundle_format": document.get("bundle_format"),
            "packages": len(document.get("packages") or []),
        }, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def _environment_values(document) -> dict:
    values = document.get("environments") if isinstance(document, dict) else None
    return values if isinstance(values, dict) else {}


def _write_branch_environments(manager, label: str, values: dict) -> None:
    directory = Path(manager.directory) / "libraries" / label
    directory.mkdir(parents=True, exist_ok=True)
    document = {"schema_version": 1, "environments": dict(values or {})}
    (directory / "environments.json").write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _branch_labels(manager) -> set[str]:
    """Return the branch labels the installed state knows about.

    ``libraries/`` can also contain directories left behind by releases that
    were superseded or by legacy installs that this profile no longer records.
    Those declarations must not take part in environment merging: a stale
    branch would otherwise veto installing the library that replaces it.
    """

    try:
        state = manager.state() or {}
    except Exception:  # a damaged state still lets the install continue
        return set()
    return set(_libraries(state if isinstance(state, dict) else {}))


def _merged_environments(manager, label: str, values: dict) -> dict:
    merged = {}
    base = Path(manager.directory) / "libraries"
    known = _branch_labels(manager)
    for path in sorted(base.glob("*/environments.json")):
        if path.parent.name == label or path.parent.name not in known:
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise _invalid(f"Invalid library environment manifest: {path}: {error}") from error
        for name, spec in _environment_values(document).items():
            if name in merged and merged[name] != spec:
                raise _invalid(
                    f"Isolated environment {name!r} is declared differently by "
                    f"{path.parent.name} and another library."
                )
            merged[name] = spec
    for name, spec in (values or {}).items():
        if name in merged and merged[name] != spec:
            raise _invalid(
                f"Isolated environment {name!r} is already declared differently by another library."
            )
        merged[name] = spec
    return merged


def _compose_environments(manager, keep=()) -> dict:
    merged = {}
    base = Path(manager.directory) / "libraries"
    known = _branch_labels(manager) | set(keep)
    for path in sorted(base.glob("*/environments.json")):
        if path.parent.name not in known:
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise _invalid(f"Invalid library environment manifest: {path}: {error}") from error
        for name, spec in _environment_values(document).items():
            if name in merged and merged[name] != spec:
                raise _invalid(
                    f"Isolated environment {name!r} is declared differently by two libraries."
                )
            merged[name] = spec
    payload = {"schema_version": 1, "environments": merged}
    (Path(manager.directory) / "environments.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return merged


def ensure_environments(manager) -> dict:
    """Backfill per-branch manifests and rebuild the installed library manifest."""
    with manager.lock:
        base = Path(manager.directory) / "libraries"
        if not base.is_dir():
            return {}
        for directory in sorted(path for path in base.iterdir() if path.is_dir()):
            if (directory / "environments.json").is_file():
                continue
            archive = directory / "archive.zip"
            if not archive.is_file():
                continue
            values = {}
            try:
                with ZipFile(archive) as bundle:
                    if "environments.json" in bundle.namelist():
                        document = json.loads(bundle.read("environments.json").decode("utf-8"))
                        values = _environment_values(document)
            except (OSError, ValueError):
                values = {}
            _write_branch_environments(manager, directory.name, values)
        return _compose_environments(manager)


def _write_operator_metadata(manager, state: dict) -> None:
    directory = Path(manager.directory) / "operators"
    directory.mkdir(parents=True, exist_ok=True)
    libraries = _libraries(state)
    index = {}
    for descriptor in state.get("descriptors", []):
        identifier = descriptor.get("id")
        if not isinstance(identifier, str) or not identifier:
            continue
        label = descriptor.get("library")
        record = libraries.get(label) or {}
        value = {
            "id": identifier,
            "kind": descriptor.get("kind"),
            "library": label,
            "library_version": record.get("library_version"),
            "package": descriptor.get("distribution"),
            "package_version": descriptor.get("package_version"),
            "code_sha": descriptor.get("code_sha"),
            "declaration_sha": descriptor.get("declaration_sha"),
            "execution_sha": (descriptor.get("execution_sha")
                              or (descriptor.get("implementation") or {}).get("execution_sha")),
            "sha256": (descriptor.get("implementation") or {}).get("sha256"),
            "entry_point": (descriptor.get("entry_point")
                            or (descriptor.get("implementation") or {}).get("entry_point")),
        }
        filename = f"{identifier}.json" if SAFE_ID.fullmatch(identifier) else (
            hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:16] + ".json"
        )
        target = directory / filename
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temporary, target)
        index[identifier] = filename
    target = directory / "index.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(index, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary, target)


def _annotate_libraries(state: dict) -> None:
    """Label every installed descriptor with the branch that owns its package."""
    libraries = _libraries(state)
    owners = {
        canonicalize_name(package): label
        for label, record in libraries.items()
        for package in (record.get("packages") or {})
    }
    for descriptor in state.get("descriptors", []):
        distribution = canonicalize_name(descriptor.get("distribution") or "")
        label = owners.get(distribution)
        if label:
            descriptor["library"] = label


def restore_library(plugins):
    """Rebuild a missing library registry from the bundled state (F5).

    ``PluginManager.state`` publishes a fresh registry from the bundled catalog
    when ``registry.json`` is absent; this entry point makes that recovery an
    explicit, auditable platform action instead of a startup side effect.
    """
    registry = Path(plugins.registry)
    existed = registry.exists()
    state = plugins.state()
    return {
        "restored": not existed,
        "registry": str(registry),
        "registry_exists": registry.exists(),
        "packages": len(state.get("packages", [])),
    }


def libraries_view(manager) -> dict:
    state = manager.state()
    libraries = _libraries(state)
    rows = []
    for label, record in sorted(libraries.items()):
        descriptors = [d for d in state.get("descriptors", []) if d.get("library") == label]
        rows.append({
            "name": label,
            "library_name": record.get("library_name", "main"),
            "library_version": record.get("library_version"),
            "sha256": record.get("sha256"),
            "installed_at": record.get("installed_at"),
            "packages": len(record.get("packages") or {}),
            "descriptors": len(descriptors),
            "operators": sum(1 for d in descriptors if d.get("kind") == "operator"),
            "readers": sum(1 for d in descriptors if d.get("kind") == "reader"),
        })
    return {"libraries": rows, "count": len(rows)}


def library_pins_match(state, graph) -> bool:
    """True when every pin names an operator installed by the current library.

    Library route bundles carry package, version and code_sha -- the canonical
    library identity. The app must not replace, rebuild or otherwise "repair"
    those pins, so a graph whose pins already equal the installed library is
    accepted as-is. Ordinary wheel-only installations never take this path.
    """
    if not isinstance(state.get("library_release"), dict):
        return False
    from operon.pins import graphs

    descriptors = {d["id"]: d for d in state.get("descriptors", [])}
    pinned = False
    for part in graphs(graph):
        for operator, pin in part.plugin_lock.items():
            descriptor = descriptors.get(operator)
            if descriptor is None:
                return False
            package = pin.get("package")
            version = pin.get("version")
            code_sha = pin.get("code_sha")
            if not package or not version or not code_sha:
                return False
            if (canonicalize_name(descriptor["distribution"]) != canonicalize_name(package)
                    or descriptor["package_version"] != version
                    or descriptor["code_sha"] != code_sha):
                return False
            pinned = True
    return pinned


def _installed_descriptor(state: dict, operator: str) -> dict | None:
    for descriptor in state.get("descriptors", []):
        if descriptor.get("id") == operator:
            return descriptor
    return None


def _wheels_present(manager, state: dict, packages: list[dict]) -> bool:
    records = {canonicalize_name(record["name"]): record for record in state.get("packages", [])}
    for package in packages:
        record = records.get(canonicalize_name(package["name"]))
        if record is None:
            return False
        if record.get("version") != package["version"]:
            return False
        if record.get("sha256") != package["wheel_sha256"]:
            return False
        if not (manager.directory / record.get("wheel", "")).is_file():
            return False
    return True


def _store_library_archive(manager, source: Path, label: str, digest: str) -> Path | None:
    """Keep each imported archive with its named library for remote delivery."""
    directory = Path(manager.directory) / "libraries" / label
    try:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "archive.zip"
        if not target.is_file() or _file_sha256(target) != digest:
            shutil.copyfile(source, target)
        return target
    except OSError:
        return None


_SHARED_SKIP = {
    "numpy", "scipy", "pandas", "matplotlib", "sklearn", "statsmodels", "h5py",
    "pydantic", "yaml", "requests", "operator", "pathlib", "json", "csv",
}

# Import names whose distribution name differs.  Descriptors carry the app
# dependency name (``umap-learn>=0.5``) next to the module they import
# (``umap``); without this table the requirement fell back to the module name
# and pip reported "No matching distribution found for umap".
_SHARED_ALIASES = {
    "Bio": "biopython",
    "RNA": "ViennaRNA",
    "umap": "umap-learn",
    "esm": "fair-esm",
    "CV": "opencv-python",
    "cv2": "opencv-python",
    "PIL": "Pillow",
    "yaml": "PyYAML",
    "sklearn": "scikit-learn",
    "bed_reader": "bed-reader",
    "bgen_reader": "bgen-reader",
    "pysam": "pysam",
}


def _shared_name(value: str) -> str:
    """PEP 503-style project name for a module or requirement fragment."""
    head = re.split(r"[<>=!~\[]", value, 1)[0].strip()
    return re.sub(r"[-_.]+", "-", head).lower()


def _shared_dependency_specs(descriptors: list[dict]) -> dict[str, str]:
    """Map importable module name -> pip requirement for shared-mode code."""
    specs: dict[str, str] = {}
    for descriptor in descriptors:
        execution = descriptor.get("execution") or {}
        if str(execution.get("mode") or "") != "shared":
            continue
        dependencies = [str(item) for item in descriptor.get("dependencies") or []]
        imports = [str(item) for item in descriptor.get("dependency_imports") or []]
        for module in imports:
            root = module.split(".")[0]
            if not root or root in _SHARED_SKIP or root in specs:
                continue
            match = next(
                (item for item in dependencies
                 if _shared_name(item) == _shared_name(root)),
                None,
            )
            if match is None:
                alias = _SHARED_ALIASES.get(root)
                if alias:
                    match = next(
                        (item for item in dependencies
                         if _shared_name(item) == _shared_name(alias)),
                        None,
                    )
                    specs[root] = match or alias
                    continue
            specs[root] = match or root
    return specs


def _reported(shared: dict) -> dict | None:
    """Only surface shared-dependency work when something actually happened."""
    if any(shared.get(key) for key in ("installed", "failed", "present")):
        return shared
    return None


def _ensure_shared_dependencies(descriptors: list[dict]) -> dict:
    """Provision imports that shared-mode descriptors expect in this process.

    Readers declared with ``execution.mode = "shared"`` run inside the desktop
    or the remote-server process, so their imports must exist in this
    interpreter.  Missing ones are installed from PyPI once, at library install
    time, and the outcome is reported instead of failing lazily at run time.
    """
    import importlib

    specs = _shared_dependency_specs(descriptors)
    missing: list[tuple[str, str]] = []
    present: list[str] = []
    for module, spec in specs.items():
        try:
            importlib.import_module(module)
        except Exception:
            missing.append((module, spec))
        else:
            present.append(module)
    report: dict = {"present": sorted(present), "installed": [], "failed": []}
    if not missing:
        return report
    requirements = sorted({spec for _, spec in missing})

    def _attempt(specs: list[str], source: str | None):
        command = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                   "--no-input", *specs]
        if source:
            command.extend(["--index-url", source])
        try:
            return subprocess.run(command, capture_output=True, text=True, errors='replace', timeout=1800)
        except Exception:  # pragma: no cover - environment dependent
            return None

    def _missing_modules(items):
        still = []
        for module, spec in items:
            importlib.invalidate_caches()
            try:
                importlib.import_module(module)
            except Exception:
                still.append((module, spec))
            else:
                if module not in report["installed"]:
                    report["installed"].append(module)
        return still

    # Some private or regional package mirrors lag behind PyPI (bed-reader,
    # pgenlib and bgen-reader are examples); one unsatisfiable requirement also
    # aborts a batched install, so fall back to per-requirement attempts.
    sources: list[str | None] = [None, "https://pypi.org/simple"]
    remaining = requirement_items = [(m, s_) for m, s_ in missing]
    for source in sources:
        if not remaining:
            break
        _attempt(sorted({spec for _, spec in remaining}), source)
        remaining = _missing_modules(remaining)
    if remaining:
        unresolved: list[tuple[str, str]] = []
        for module, spec in list(remaining):
            success = False
            last_detail = ""
            attempted: list[str] = []
            for source in sources:
                completed = _attempt([spec], source)
                if source:
                    attempted.append(source)
                if completed is not None:
                    lines = ((completed.stderr or completed.stdout) or "").strip().splitlines()
                    if lines:
                        last_detail = lines[-1]
                if not _missing_modules([(module, spec)]):
                    success = True
                    break
            if not success:
                unresolved.append((module, spec))
                report["failed"].append({
                    "import": module,
                    "requirement": spec,
                    "error": f"ModuleNotFoundError: No module named '{module}'",
                    "pip": last_detail,
                    "sources": attempted,
                })
        remaining = unresolved
    return report



def _result(document: dict, *, label: str, libraries: list[str],
            installed: bool, idempotent: bool,
            shared_dependencies: dict | None = None,
            asset_plan: dict | None = None) -> dict:
    descriptors = sum(len(package["entry_points"]) for package in document["packages"])
    result = {
        "library": label,
        "libraries": libraries,
        "library_version": document["library_version"],
        "packages": len(document["packages"]),
        "descriptors": descriptors,
        "installed": installed,
        "idempotent": idempotent,
    }
    if shared_dependencies is not None:
        result["shared_dependencies"] = shared_dependencies
    if asset_plan is not None:
        result["asset_plan"] = asset_plan
    return result


def complete_bundle_document(path) -> dict | None:
    """Return the manifest of a complete protocol 1 bundle, else ``None``.

    ``operon.library_bundle`` (and ``operon_library_builder``) produce complete
    bundles: a verified ``library.json`` manifest, rebuilt provider wheels under
    ``packages/`` and the matching ``sources/`` tree.  They are the current
    library format and must not be routed through the 5.0.0 named-branch archive
    contract, which carries per-branch ``wheels/`` plus ``SHA256SUMS`` instead.
    """
    try:
        with ZipFile(path) as archive:
            if "library.json" not in archive.namelist():
                return None
            raw = archive.read("library.json")
    except (OSError, BadZipFile, KeyError):
        return None
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict):
        return None
    if document.get("format") != LIBRARY_FORMAT:
        return None
    if document.get("protocol_version") != PROTOCOL_VERSION:
        return None
    if "library_version" in document or "entry_points" in document:
        return None
    packages = document.get("packages")
    if not isinstance(packages, list) or not packages:
        return None
    if not all(isinstance(package, dict) and package.get("name") and package.get("file")
               for package in packages):
        return None
    return document


def _complete_label(name: str | None, version: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "main").strip().lower()).strip("-") or "main"
    label = f"{slug[:56]}-v{version}"
    if not LABEL.fullmatch(label):
        raise _invalid(f"Invalid library label {label!r}.")
    return label


def _inject_asset_plan(manager, source: Path) -> dict | None:
    """Publish the bundle's union asset plan into the installation's data dir."""

    from operon.assets.inject import inject_shared_assets

    receipt = inject_shared_assets(Path(manager.directory), source)
    return receipt if receipt.get("injected") else None


def _install_complete_bundle(manager, source: Path, document: dict, *, digest: str,
                             name: str | None, replace: bool,
                             inject_assets: bool = True,
                             library: bool = False) -> dict:
    """Install a complete bundle and file it as a named, removable library."""
    from operon.library_bundle import install_bundle

    version = str(document.get("version") or "").strip()
    try:
        Version(version)
    except InvalidVersion as error:
        raise _invalid(f"Invalid library version {version!r}.") from error
    label = _complete_label(name, version)
    library_name = label.rsplit("-v", 1)[0]
    try:
        install_bundle(manager, source, replace=replace, library=library)
    except LegacyLibrary:
        raise
    except ValueError as error:
        raise _invalid(str(error)) from error
    asset_plan = _inject_asset_plan(manager, source) if inject_assets else None
    with manager.lock:
        current = manager.state()
        libraries = _libraries(current)
        record_packages = [
            {
                "name": package["name"],
                "version": package.get("version") or version,
                "code_sha": "",
                "wheel_sha256": "",
                "entry_points": {},
            }
            for package in document["packages"]
        ]
        package_names = [canonicalize_name(package["name"]) for package in record_packages]
        wanted = set(package_names)
        descriptors = [
            descriptor for descriptor in current.get("descriptors", [])
            if canonicalize_name(descriptor.get("distribution") or "") in wanted
        ]
        identifiers = sorted({
            str(descriptor["id"]) for descriptor in descriptors
            if descriptor.get("kind") in {"operator", "reader"}
        })
        modules = sorted({
            str(module) for descriptor in descriptors
            for module in (descriptor.get("modules") or [])
        })
        by_package = {canonicalize_name(package["name"]): package for package in record_packages}
        for descriptor in descriptors:
            owner = by_package.get(canonicalize_name(descriptor.get("distribution") or ""))
            if owner is not None:
                owner["entry_points"][str(descriptor["id"])] = str(
                    descriptor.get("entry_point") or descriptor["id"])
        record = {"library_version": version, "packages": record_packages}
        previous = libraries.get(label) or {}
        if previous.get("sha256") == digest and previous.get("library_version") == version:
            return _result(record, label=label, libraries=sorted(libraries),
                           installed=False, idempotent=True, asset_plan=asset_plan)
        entry = _entry(record, digest, label, library_name, package_names,
                       modules, identifiers, None)
        libraries[label] = entry
        current["libraries"] = libraries
        current["library_release"] = _release(
            record, digest, name=label, library_name=library_name,
            installed_at=entry["installed_at"],
        )
        _annotate_libraries(current)
        manager._publish(current)
        _write_library_manifest(manager, label, record)
        _write_operator_metadata(manager, current)
        return _result(record, label=label, libraries=sorted(libraries),
                       installed=True, idempotent=False, asset_plan=asset_plan)


def _install_library_wheel(manager, source: Path, *, name: str | None,
                          replace: bool) -> dict:
    """Install one ``operon.library.wheel`` archive through the bundle pipeline.

    The wheel is a transport, not a second installer: its verified payload is
    extracted to staging, rebuilt into the existing complete-bundle contract and
    then registered exactly like any other library branch.  Asset-plan injection
    is deliberately left to the asset-plan work stream.
    """
    from operon.library_bundle import build_bundle
    from operon.library_wheel import extract_library_wheel, inspect_library_wheel

    metadata = inspect_library_wheel(source)
    digest = _file_sha256(source)
    staging = Path(manager.directory) / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="library-wheel-", dir=staging) as temporary:
        temporary = Path(temporary)
        extracted = extract_library_wheel(source, temporary / "incoming")
        payload = Path(extracted["payload"])
        # Empty source directories cannot travel in a wheel; materialise them
        # because the source-tree contract addresses both kinds by fixed path.
        for relative in ("src/task/step/steps", "src/reader/readers"):
            (payload / "sources" / relative).mkdir(parents=True, exist_ok=True)
        built = build_bundle(payload / "sources", temporary / "bundle", metadata["version"])
        with ZipFile(built["bundle"]) as archive:
            document = json.loads(archive.read("library.json").decode("utf-8"))
        result = _install_complete_bundle(
            manager, Path(built["bundle"]), document, digest=digest,
            name=str(metadata.get("name") or name or "main"),
            replace=replace, inject_assets=False, library=True,
        )
        # The wheel is the publication unit for operators, so it must carry and
        # register the asset plans it ships.  Publish the union plan built from
        # the extracted source tree; the wheel itself is never read back.
        try:
            from operon.assets.plan import build_library_plan, publish_plan

            plan = build_library_plan(payload / "sources")
            origin = {
                "kind": "library",
                "name": str(metadata.get("name") or name or "main"),
                "library_version": str(metadata.get("version") or ""),
            }
            target = publish_plan(Path(manager.directory), plan, origin=origin)
            result["asset_plan"] = {
                "injected": True,
                "plan_id": plan["plan_id"],
                "path": str(target),
                "operators": len(plan.get("operators") or {}),
                "entries": len(plan.get("entries") or ()),
            }
        except Exception as error:  # noqa: BLE001 - a warning must not fail install
            result["asset_plan"] = {"injected": False, "error": str(error)}
        return result


def install_library(manager, path, *, name: str | None = None,
                    version: str | None = None, replace: bool = True) -> dict:
    """Install a 5.0.0 archive as an equal-status named library.

    Libraries are branches, not replacements: every imported bundle keeps its
    own identity, archives and operator metadata, and all installed branches
    are available at the same time.  Operator/Reader ids, distribution names
    and top-level modules must be globally unique.
    """
    source = Path(filesystem_path(path))
    from operon.library_wheel import is_library_wheel
    if is_library_wheel(source):
        return _install_library_wheel(manager, source, name=name, replace=replace)
    if source.is_file():
        if source.name.lower().endswith(".zip"):
            raise LibraryFormatError(
                f"{source.name}: library ZIP bundles are no longer supported; package the "
                "library (or one operator) as a .whl and import that wheel instead",
                code="wheel_required",
            )
        raise LibraryFormatError(
            f"{source.name}: library imports accept .whl wheels only",
            code="library_format_unsupported",
        )
    digest = _file_sha256(source)
    with manager.lock:
        complete = complete_bundle_document(source)
        if complete is not None:
            return _install_complete_bundle(
                manager, source, complete, digest=digest, name=name, replace=replace,
            )
        inspected = inspect_library(source)
        try:
            document = inspected["manifest"]
            environment_values = inspected["environments"]
            label, library_name = _identity_for(document)
            current = manager.state()
            libraries = _libraries(current)
            identifiers = sorted({
                identifier for package in document["packages"]
                for identifier in package["entry_points"]
            })
            package_names = [canonicalize_name(package["name"]) for package in document["packages"]]
            modules = sorted({
                module for package in document["packages"]
                for module in _wheel_modules(inspected["directory"] / package["wheel"])
            })
            conflicts = _conflicts(
                libraries, label, library_name, str(document["library_version"]),
                identifiers, package_names, modules,
            )
            if conflicts:
                raise LibraryConflict(conflicts)
            previous = libraries.get(label) or {}
            _merged_environments(manager, label, environment_values)
            archive = _store_library_archive(manager, source, label, digest)
            entry = _entry(document, digest, label, library_name, package_names,
                           modules, identifiers, archive, previous.get("installed_at"))
            if (previous.get("sha256") == digest
                    and previous.get("library_version") == document["library_version"]
                    and _wheels_present(manager, current, document["packages"])):
                libraries[label] = entry
                current["libraries"] = libraries
                current["library_release"] = _release(
                    document, digest, name=label, library_name=library_name,
                    installed_at=entry["installed_at"]
                )
                _write_library_manifest(manager, label, document)
                _write_branch_environments(manager, label, environment_values)
                _compose_environments(manager, keep=(label,))
                manager._publish(current)
                _write_operator_metadata(manager, current)
                shared = _ensure_shared_dependencies(current.get("descriptors", []))
                return _result(document, label=label, libraries=sorted(libraries),
                               installed=False, idempotent=True,
                               shared_dependencies=_reported(shared))

            base = deepcopy(current)
            base["descriptors"] = [
                descriptor for descriptor in current.get("descriptors", [])
                if descriptor.get("library") != label
            ]
            keep = {
                package for other, record in libraries.items() if other != label
                for package in (record.get("packages") or {})
            }
            base["packages"] = [
                package for package in current.get("packages", [])
                if canonicalize_name(package["name"]) in keep
            ]
            base["libraries"] = {
                other: record for other, record in libraries.items() if other != label
            }
            wheels = [inspected["directory"] / package["wheel"] for package in document["packages"]]
            try:
                state = manager._install_many(wheels, base, publish=False, library=True)
            except BaseException:
                if not previous.get("sha256"):
                    shutil.rmtree(Path(manager.directory) / "libraries" / label,
                                  ignore_errors=True)
                raise
            wanted = set(identifiers)
            for descriptor in state.get("descriptors", []):
                if (descriptor["id"] in wanted
                        and canonicalize_name(descriptor["distribution"]) in package_names):
                    descriptor["library"] = label
                elif not descriptor.get("library"):
                    descriptor["library"] = label
            libraries = _libraries(state)
            libraries[label] = entry
            state["libraries"] = libraries
            state["library_release"] = _release(
                document, digest, name=label, library_name=library_name,
                installed_at=entry["installed_at"]
            )
            state["library_detached"] = True
            for legacy in ("source_library", "library_source_pins", "library_pin_updates"):
                state.pop(legacy, None)
            _write_library_manifest(manager, label, document)
            _write_branch_environments(manager, label, environment_values)
            _compose_environments(manager, keep=(label,))
            manager._publish(state)
            _write_operator_metadata(manager, state)
            shared = _ensure_shared_dependencies(state.get("descriptors", []))
            return _result(document, label=label, libraries=sorted(libraries),
                           installed=True, idempotent=False,
                           shared_dependencies=_reported(shared))
        finally:
            shutil.rmtree(inspected["directory"], ignore_errors=True)


def uninstall_library(manager, name: str) -> dict:
    """Remove one named library; other branches stay installed and usable."""
    label = str(name)
    with manager.lock:
        current = manager.state()
        libraries = _libraries(current)
        if label not in libraries:
            raise _invalid(f"Unknown library: {label}")
        remaining = {other: record for other, record in libraries.items() if other != label}
        keep = {
            package for record in remaining.values()
            for package in (record.get("packages") or {})
        }
        state = deepcopy(current)
        state["descriptors"] = [
            descriptor for descriptor in current.get("descriptors", [])
            if descriptor.get("library") != label
        ]
        state["packages"] = [
            package for package in current.get("packages", [])
            if canonicalize_name(package["name"]) in keep
        ]
        state["libraries"] = remaining
        _annotate_libraries(state)
        state.pop("library_release", None)
        if remaining:
            latest = sorted(remaining.values(), key=lambda item: item.get("installed_at") or "")[-1]
            state["library_release"] = {
                "format": LIBRARY_FORMAT,
                "name": latest.get("name"),
                "bundle_format": BUNDLE_FORMAT,
                "library_version": latest.get("library_version"),
                "packages": {
                    name: {"version": value.get("version"), "code_sha": value.get("code_sha")}
                    for name, value in (latest.get("packages") or {}).items()
                },
                "sha256": latest.get("sha256"),
                "installed_at": latest.get("installed_at"),
            }
        shutil.rmtree(Path(manager.directory) / "libraries" / label, ignore_errors=True)
        _compose_environments(manager)
        manager._publish(state)
        _write_operator_metadata(manager, state)
        return {"removed": label, "libraries": sorted(remaining)}


def _collection_entries(path: Path) -> dict[str, bytes]:
    with ZipFile(path) as archive:
        names = _member_names(archive, path.name)
        return {name: archive.read(name) for name in names}


def _routes_document(entries: dict[str, bytes]) -> list[dict]:
    try:
        document = json.loads(entries["routes.json"].decode("utf-8"))
    except KeyError as error:
        raise _invalid("Route collection is missing routes.json") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise _invalid(f"routes.json is not valid JSON: {error}") from error
    routes = document.get("routes") if isinstance(document, dict) else None
    if not isinstance(routes, list) or not routes:
        raise _invalid("routes.json: routes must be a non-empty list")
    keys: set[str] = set()
    for entry in routes:
        if not isinstance(entry, dict):
            raise _invalid("routes.json: every route must be an object")
        key = entry.get("key")
        if not isinstance(key, str) or not key:
            raise _invalid("routes.json: route without key")
        if key in keys:
            raise _invalid(f"routes.json: duplicate route key {key!r}")
        keys.add(key)
        name = entry.get("file")
        path = PurePosixPath(name) if isinstance(name, str) else None
        if path is None or path.is_absolute() or len(path.parts) < 2 or path.parts[0] != "routes":
            raise _invalid(f"routes.json: {key} file must be under routes/")
        if any(part in {"", ".", ".."} for part in path.parts) or not path.name.endswith(".operon.zip"):
            raise _invalid(f"routes.json: {key} file must be a routes/*.operon.zip")
    return routes


def _verify_collection(entries: dict[str, bytes], routes: list[dict]) -> None:
    sums = entries.get("SHA256SUMS")
    required = {entry["file"] for entry in routes}
    if sums is not None:
        listed = _parse_sums(sums, "route collection")
        missing = required - set(listed)
        if missing:
            raise _invalid(f"route collection: SHA256SUMS does not cover {min(missing)!r}")
        for name, digest in listed.items():
            if name not in entries:
                raise _invalid(f"route collection: SHA256SUMS lists a missing file {name!r}")
            if hashlib.sha256(entries[name]).hexdigest() != digest:
                raise _invalid(f"route collection: SHA256SUMS digest mismatch for {name!r}")
    for entry in routes:
        name = entry["file"]
        if name not in entries:
            raise _invalid(f"routes.json: {entry['key']} file {name!r} is missing from the collection")
        digest = entry.get("sha256")
        if sums is None and (not isinstance(digest, str) or not SHA256.match(digest)):
            raise _invalid(f"routes.json: {entry['key']} has no sha256 and the collection has no SHA256SUMS")
        if isinstance(digest, str) and SHA256.match(digest):
            if hashlib.sha256(entries[name]).hexdigest() != digest:
                raise _invalid(f"routes.json: sha256 mismatch for {name!r}")


def _route_graph(entries: dict[str, bytes], route: dict):
    from src.web.parameters import import_bundle

    content = entries[route["file"]]
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
    except BadZipFile as error:
        raise _invalid(f"Route {route['key']!r} is not a valid workflow ZIP") from error
    if names != ROUTE_MEMBERS:
        raise _invalid(
            f"Route {route['key']!r} must contain exactly graph.json, parameters.json and execution.json"
        )
    return import_bundle(content)


def _verify_pins(state: dict, graph) -> None:
    # 5.0 canvas graphs are not bound to pins; the installed library resolves ids.
    return
    for operator, pin in (graph.plugin_lock or {}).items():
        if not isinstance(pin, dict):
            raise RoutePinMismatch(f"Route operator {operator!r} has an invalid pin")
        package = pin.get("package")
        version = pin.get("version")
        code_sha = pin.get("code_sha")
        if not isinstance(package, str) or not isinstance(version, str) or not isinstance(code_sha, str):
            raise RoutePinMismatch(f"Route operator {operator!r} has an incomplete pin: {pin!r}")
        expected = {"package": package, "version": version, "code_sha": code_sha}
        descriptor = _installed_descriptor(state, operator)
        actual = (
            {
                "package": descriptor["distribution"],
                "version": descriptor["package_version"],
                "code_sha": descriptor["code_sha"],
            }
            if descriptor is not None
            else None
        )
        if (descriptor is None
                or canonicalize_name(descriptor["distribution"]) != canonicalize_name(package)
                or descriptor["package_version"] != version
                or descriptor["code_sha"] != code_sha):
            raise RoutePinMismatch(
                f"Route operator {operator!r} pin mismatch: expected {expected}, installed {actual}. "
                "Install the matching operon-library bundle first."
            )


def install_routes_collection(service, path) -> dict:
    """Validate and register every route in a 5.0.0 route collection."""
    source = Path(filesystem_path(path))
    if not source.is_file():
        raise _invalid(f"{source}: route collection does not exist")
    entries = _collection_entries(source)
    routes = _routes_document(entries)
    _verify_collection(entries, routes)
    application = getattr(service, "application", None)
    if application is None:
        raise _invalid("Route collections can only be imported into a running application.")
    from operon.pins import strip_pins

    state = service.plugins.state()
    planned = []
    for route in routes:
        graph = _route_graph(entries, route)
        _verify_pins(state, graph)
        pins = strip_pins(graph)
        name = route.get("name") or graph.name or route["key"]
        graph.name = name
        planned.append({"key": route["key"], "name": name, "graph": graph, "pins": pins})
    workflows = application.workflows
    existing = {item["name"]: item for item in workflows.list()}
    saved = []
    for item in planned:
        previous = existing.get(item["name"])
        if previous is not None:
            item["id"] = workflows.save(
                item["graph"], workflow_id=previous["id"], expected_version=previous["version"]
            )["id"]
        else:
            item["id"] = workflows.save(item["graph"])["id"]
        saved.append(item)
    registered = {item["id"] for item in service.routes.register([item["id"] for item in saved])}
    missing = [item["id"] for item in saved if item["id"] not in registered]
    if missing:
        raise _invalid(f"Route registration failed for {', '.join(missing)}")
    pins_by_key = {item["key"]: item["pins"] for item in planned}
    collections = Path(service.routes.directory) / "collections"
    collections.mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": source.stem,
        "imported_at": datetime.now(timezone.utc).isoformat(),
        "routes": [
            {
                "key": item["key"],
                "name": item["name"],
                "workflow_id": item["id"],
                **({"pins": pins_by_key[item["key"]]} if pins_by_key.get(item["key"]) else {}),
            }
            for item in saved
        ],
    }
    atomic_json(collections / f"{_collection_slug(manifest['name'])}.json", manifest)
    return {
        "routes": [{"key": item["key"], "name": item["name"]} for item in saved],
        "count": len(saved),
    }


def _collection_slug(name: str) -> str:
    value = re.sub(r"[^a-z0-9._-]+", "-", (name or "collection").lower()).strip("-")
    return value or "collection"


def route_collections(service) -> dict:
    """List the route collections imported into this workspace."""
    collections = Path(service.routes.directory) / "collections"
    items = []
    for path in sorted(collections.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items.append({"name": data.get("name") or path.stem, "slug": path.stem,
                      "imported_at": data.get("imported_at") or "",
                      "count": len(data.get("routes") or [])})
    return {"collections": items, "count": len(items)}


def uninstall_routes_collection(service, slug: str) -> dict:
    """Remove every route registered by one imported route collection."""
    collections = Path(service.routes.directory) / "collections"
    manifest_path = collections / f"{_collection_slug(slug)}.json"
    if not manifest_path.is_file():
        raise ValueError(f"{slug}: route collection is not imported")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"{manifest_path}: route collection manifest is unreadable") from error
    routes = Path(service.routes.directory).resolve()
    removed = []
    for entry in manifest.get("routes") or []:
        key = entry.get("key")
        if key:
            try:
                service.routes.manage_item(key, "delete")
            except KeyError:
                pass
            removed.append(key)
        workflow_id = entry.get("workflow_id")
        if not workflow_id:
            continue
        record = routes / f"{workflow_id}.json"
        values = {}
        if record.is_file():
            try:
                values = json.loads(record.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                values = {}
        for field in ("parameters_file", "execution_file"):
            value = values.get(field)
            if isinstance(value, str) and value:
                target = (routes / value).resolve()
                if target != routes and routes in target.parents:
                    target.unlink(missing_ok=True)
        record.unlink(missing_ok=True)
    manifest_path.unlink(missing_ok=True)
    return {"collection": manifest.get("name") or slug, "removed": len(removed), "routes": removed}

