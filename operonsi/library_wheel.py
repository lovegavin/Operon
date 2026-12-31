"""Operator-library wheel format ``operonsi.library.wheel/1``.

An *operonsi library wheel* is a PEP 427 compatible zip archive (tag
``py3-none-any``) that carries a complete, self-contained OperonSI operator
library, or a single operator extracted from one.  It is deliberately not a
Python distribution in the importable sense: the payload lives under
``operonsi_library/<name>/<version>/`` and installation rebuilds the provider
wheels from the bundled sources.

Layout::

    lib-<name>-<version>-py3-none-any.whl
      lib_<name>-<version>.dist-info/
        METADATA            PEP 566 metadata (Name/Version/Summary)
        WHEEL               PEP 427 wheel metadata (Tag: py3-none-any)
        RECORD              every archive member with sha256/size
      operonsi_library/<name>/<version>/
        operonsi-library.json wheel metadata (scope, protocol, digests)
        manifest.json       operator/reader inventory with written paths
        descriptors/<id>.json
        operators/<id>.py, <id>.md
        parameters/<id>.json
        assets/<id>.asset-plan.json
        assets-plan.json    library level plan (library scope only)
        sources/...         exact ``library/seed`` source tree used to build

The archive is deterministic: members are sorted, timestamps are fixed at the
DOS epoch, permissions are ``0644``, JSON is canonical, and no build time or
host name is embedded.  Building the same sources twice therefore produces the
same SHA-256 digest.

Security: all archive member names pass through
:mod:`operonsi.capsule.paths` (``validate_relative`` / ``check_collisions`` /
``reject_link``) before anything is written, so ``..`` segments, absolute
paths, drive letters, duplicate/case-folded names and links are rejected.  The
destination is assembled in a temporary sibling directory and published with
:func:`os.replace`, so a failed extraction never leaves a partial library.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterable, Mapping

from operonsi.capsule.paths import check_collisions, reject_link, validate_relative
from operonsi.dropins import PROTOCOL_VERSION

WHEEL_FORMAT = "operonsi.library.wheel"
WHEEL_FORMAT_VERSION = 1
PAYLOAD_ROOT = "operonsi_library"
METADATA_NAME = "operonsi-library.json"
MANIFEST_NAME = "manifest.json"
DIST_INFO_SUFFIX = ".dist-info"
WHEEL_SUFFIX = ".whl"
WHEEL_TAG = "py3-none-any"
SCOPE_LIBRARY = "library"
SCOPE_OPERATOR = "operator"
_DIST_PREFIX = "lib-"

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_OPERATOR_PATTERN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,95}$")
_VERSION_PATTERN = re.compile(
    r"^(?P<epoch>[0-9]+!)?(?P<release>[0-9]+(?:\.[0-9]+)*)"
    r"(?P<pre>[-_.]?(?:a|b|c|rc|alpha|beta|pre|preview)[-_.]?[0-9]*)?"
    r"(?P<post>-[0-9]+|[-_.]?(?:post|rev|r)[-_.]?[0-9]*)?"
    r"(?P<dev>[-_.]?dev[-_.]?[0-9]*)?"
    r"(?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?$",
    re.IGNORECASE,
)
_REQUIRED_DIST_FILES = ("METADATA", "WHEEL", "RECORD")
_HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")

#: Hard limits applied to every wheel before it is inspected or extracted.
#: They bound resource use for hostile archives (zip bombs, member flooding).
MAX_WHEEL_BYTES = 512 * 1024 * 1024
MAX_MEMBERS = 20000
MAX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_COMPRESSION_RATIO = 1000
_SPECIAL_FILE_MODES = {
    stat.S_IFLNK: "symbolic link",
    stat.S_IFCHR: "character device",
    stat.S_IFBLK: "block device",
    stat.S_IFIFO: "FIFO",
    stat.S_IFSOCK: "socket",
}


class LibraryWheelError(ValueError):
    """Raised when a library wheel cannot be built, inspected or extracted."""

    def __init__(self, message: str, *, code: str = "library_wheel_invalid") -> None:
        super().__init__(message)
        self.code = code


class LibraryWheelFormatError(LibraryWheelError):
    """The wheel is structurally valid but its format or protocol is unknown."""

    def __init__(self, message: str, *, code: str = "library_wheel_format_unsupported") -> None:
        super().__init__(message, code=code)


# ---------------------------------------------------------------------------
# small helpers


def _canonical_json(value: Any) -> bytes:
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        + b"\n"
    )


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise LibraryWheelError(f"Missing file: {path.name}") from error
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LibraryWheelError(f"{path.name} is not valid UTF-8 JSON: {error}") from error


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _record_hash(data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode("ascii")
    return "sha256=" + digest.rstrip("=")


def _library_digest(entries: Mapping[str, bytes]) -> str:
    """Digest of payload members keyed by their path *inside* the payload."""

    digest = hashlib.sha256()
    for name in sorted(entries):
        data = entries[name]
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\0")
        digest.update(data)
    return digest.hexdigest()


def _distribution(name: str, operator: str | None) -> str:
    if operator:
        return operator
    return _DIST_PREFIX + name


def _wheel_file_name(name: str, version: str, operator: str | None) -> str:
    return f"{_distribution(name, operator)}-{version}-{WHEEL_TAG}.whl"


def _normalise_name(name: str) -> str:
    candidate = str(name or "").strip()
    if not _NAME_PATTERN.match(candidate):
        raise LibraryWheelError(
            f"Invalid library name {name!r}: use letters, digits, '.', '_' or '-' "
            "(starting with a letter or digit, at most 64 characters)",
        )
    return candidate


def _normalise_operator(operator: str | None) -> str | None:
    if operator is None:
        return None
    candidate = str(operator).strip()
    if not _OPERATOR_PATTERN.match(candidate):
        raise LibraryWheelError(
            f"Invalid operator id {operator!r}: use letters, digits, '.', '_' or '-' "
            "(starting with a letter, digit or underscore, at most 96 characters)",
        )
    return candidate


def _normalise_version(version: str) -> str:
    candidate = str(version or "").strip()
    if not _VERSION_PATTERN.match(candidate):
        raise LibraryWheelError(f"Invalid library version: {version!r}")
    try:
        from packaging.version import Version, InvalidVersion
    except ImportError:  # pragma: no cover - packaging ships with OperonSI
        return candidate
    try:
        return str(Version(candidate))
    except InvalidVersion as error:  # noqa: PERF203 - explicit mapping
        raise LibraryWheelError(f"Invalid library version: {version!r}") from error


def _tool_name() -> str:
    try:
        from operonsi import __version__ as application_version
    except ImportError:  # pragma: no cover - defensive
        application_version = "unknown"
    return f"operonsi.library_wheel/{application_version}"


def _unique_members(names: Iterable[str]) -> list[str]:
    seen: dict[str, str] = {}
    for name in names:
        folded = name.casefold()
        previous = seen.get(folded)
        if previous is not None:
            raise LibraryWheelError(
                f"Duplicate archive member {name!r} (also {previous!r})",
                code="library_wheel_conflict",
            )
        seen[folded] = name
    return list(seen.values())


def _unsafe_member(label: str, name: str, reason: str) -> LibraryWheelError:
    return LibraryWheelError(
        f"{label}: unsafe archive member {name!r}: {reason}",
        code="library_wheel_unsafe_member",
    )


def _check_member_info(info: zipfile.ZipInfo, label: str) -> None:
    """Reject hostile members before any payload byte is trusted."""

    from operonsi.capsule.paths import CapsuleError

    name = info.filename
    if not name:
        raise _unsafe_member(label, name, "empty name")
    if name.endswith("/") or info.is_dir():
        raise LibraryWheelError(
            f"{label}: directory entries are not supported in library wheels ({name!r})",
        )
    if "\\" in name or "\x00" in name:
        raise _unsafe_member(label, name, "backslash or NUL in member name")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise _unsafe_member(label, name, "absolute path")
    if any(part in ("", ".", "..") for part in name.split("/")):
        raise _unsafe_member(label, name, "empty, '.' or '..' path segment")
    try:
        validate_relative(name)
    except CapsuleError as error:
        raise _unsafe_member(label, name, str(error)) from error
    if info.flag_bits & 0x1:
        raise _unsafe_member(label, name, "encrypted member")
    mode = (info.external_attr >> 16) & 0xFFFF
    file_type = stat.S_IFMT(mode)
    if file_type in _SPECIAL_FILE_MODES:
        raise _unsafe_member(label, name, _SPECIAL_FILE_MODES[file_type])
    if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise _unsafe_member(label, name, f"unsupported file mode {oct(mode)}")
    if info.file_size > MAX_MEMBER_BYTES:
        raise LibraryWheelError(
            f"{label}: archive member {name!r} exceeds {MAX_MEMBER_BYTES} bytes",
            code="library_wheel_limits",
        )
    if (
        info.file_size > 1024 * 1024
        and info.compress_size
        and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
    ):
        raise LibraryWheelError(
            f"{label}: archive member {name!r} has a suspicious compression ratio",
            code="library_wheel_limits",
        )


def _archive_infos(archive: zipfile.ZipFile, label: str) -> list[zipfile.ZipInfo]:
    from operonsi.capsule.paths import CapsuleError

    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise LibraryWheelError(
            f"{label}: archive has more than {MAX_MEMBERS} members",
            code="library_wheel_limits",
        )
    total = 0
    for info in infos:
        _check_member_info(info, label)
        total += info.file_size
    if total > MAX_UNCOMPRESSED_BYTES:
        raise LibraryWheelError(
            f"{label}: archive expands to more than {MAX_UNCOMPRESSED_BYTES} bytes",
            code="library_wheel_limits",
        )
    names = [info.filename for info in infos]
    try:
        check_collisions(names)
    except CapsuleError as error:
        raise LibraryWheelError(
            f"{label}: conflicting archive members: {error}",
            code="library_wheel_conflict",
        ) from error
    _unique_members(names)
    return infos


def _archive_members(archive: zipfile.ZipFile, label: str) -> list[str]:
    return [info.filename for info in _archive_infos(archive, label)]


def _check_wheel_filename(
    filename: str, name: str, version: str, operator: str | None, label: str
) -> None:
    """Require the filename to carry the manifest name/version and v1 tag."""

    if not filename.endswith(WHEEL_SUFFIX):
        raise LibraryWheelFormatError(
            f"{label}: not a wheel filename", code="library_format_unsupported"
        )
    parts = filename[: -len(WHEEL_SUFFIX)].rsplit("-", 3)
    if len(parts) != 4:
        raise LibraryWheelError(
            f"{label}: cannot parse wheel filename {filename!r}",
            code="library_wheel_invalid",
        )
    prefix, python_tag, abi_tag, platform_tag = parts
    if (python_tag, abi_tag, platform_tag) != ("py3", "none", "any"):
        raise LibraryWheelFormatError(
            f"{label}: unsupported wheel tag "
            f"{python_tag}-{abi_tag}-{platform_tag} (expected py3-none-any)",
            code="library_format_unsupported",
        )

    def token(value: str) -> str:
        return re.sub(r"[-_.]+", "_", value).casefold()

    expected = f"{_distribution(name, operator)}-{version}"
    if token(prefix) != token(expected):
        raise LibraryWheelError(
            f"{label}: wheel filename does not match the manifest "
            f"({prefix!r} != {expected!r})",
            code="library_wheel_invalid",
        )


def _read_member(archive: zipfile.ZipFile, name: str, label: str) -> bytes:
    try:
        return archive.read(name)
    except KeyError as error:
        raise LibraryWheelError(f"{label}: missing {name}") from error
    except (OSError, zipfile.BadZipFile) as error:
        raise LibraryWheelError(f"{label}: cannot read {name}: {error}") from error


def _parse_record(data: bytes, label: str) -> dict[str, tuple[str, str]]:
    import csv

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise LibraryWheelError(f"{label}: RECORD is not UTF-8") from error
    rows: dict[str, tuple[str, str]] = {}
    for row in csv.reader(io.StringIO(text)):
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        if len(row) != 3:
            raise LibraryWheelError(
                f"{label}: malformed RECORD row {row!r}",
                code="library_wheel_record_mismatch",
            )
        path, digest, size = row
        if path in rows:
            raise LibraryWheelError(
                f"{label}: RECORD lists {path!r} twice",
                code="library_wheel_record_mismatch",
            )
        rows[path] = (digest, size)
    return rows


def _dist_info_files(members: list[str], distribution: str, version: str) -> str:
    expected = f"{distribution.replace('-', '_')}-{version}{DIST_INFO_SUFFIX}"
    folders = {
        name.split("/", 1)[0]
        for name in members
        if name.split("/", 1)[0].endswith(DIST_INFO_SUFFIX)
    }
    if len(folders) != 1:
        raise LibraryWheelError(
            f"Expected exactly one {DIST_INFO_SUFFIX} directory, found {sorted(folders)!r}",
        )
    folder = next(iter(folders))

    def _token(value: str) -> str:
        return re.sub(r"[-_.]+", "_", value).casefold()

    expected_folder = f"{distribution}-{version}{DIST_INFO_SUFFIX}"
    if _token(folder) != _token(expected_folder):
        raise LibraryWheelError(
            f"Wheel filename does not match {DIST_INFO_SUFFIX} directory: {folder!r} != {expected_folder!r}",
            code="library_wheel_record_mismatch",
        )
    for required in _REQUIRED_DIST_FILES:
        if f"{folder}/{required}" not in members:
            raise LibraryWheelError(f"{folder}/{required} is missing")
    return folder


def library_wheel_name(name: str, version: str, operator: str | None = None) -> str:
    """Return the canonical wheel filename for a library or operator payload."""

    return _wheel_file_name(
        _normalise_name(name),
        _normalise_version(version),
        _normalise_operator(operator),
    )


def is_library_wheel(path: str | os.PathLike[str]) -> bool:
    """Cheaply decide whether *path* looks like an operonsi library wheel."""

    candidate = Path(path)
    if not candidate.is_file() or candidate.suffix != WHEEL_SUFFIX:
        return False
    try:
        with zipfile.ZipFile(candidate) as archive:
            return METADATA_NAME in archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


# ---------------------------------------------------------------------------
# source inventory


def _steps_directory(root: Path) -> Path:
    return root / "src" / "task" / "step" / "steps"


def _readers_directory(root: Path) -> Path:
    return root / "src" / "reader" / "readers"


def _read_tree(directory: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    if not directory.is_dir():
        return files
    for current, subdirectories, names in os.walk(directory):
        subdirectories[:] = sorted(
            name for name in subdirectories if name != "__pycache__"
        )
        for name in sorted(names):
            if name.endswith((".pyc", ".pyo")) or name == "__pycache__":
                continue
            path = Path(current) / name
            if path.is_symlink():
                raise LibraryWheelError(
                    f"Source tree contains a link, which cannot be packed: {path}",
                    code="library_wheel_invalid",
                )
            files[path.relative_to(directory).as_posix()] = path.read_bytes()
    return files


def _local_helpers(operator_source: bytes, load: Callable[[str], bytes | None]) -> set[str]:
    """Return local step modules imported by *operator_source* (transitively)."""

    import ast

    try:
        tree = ast.parse(operator_source.decode("utf-8"))
    except (UnicodeDecodeError, SyntaxError):
        return set()
    pending: list[ast.AST] = list(tree.body)
    found: set[str] = set()
    while pending:
        node = pending.pop()
        for child in ast.iter_child_nodes(node):
            pending.append(child)
        names: list[str] = []
        if isinstance(node, ast.ImportFrom) and node.level and node.module:
            names.append(node.module.split(".")[0])
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if len(parts) >= 5 and parts[0] == "src" and parts[1] == "task":
                    names.append(parts[4])
        for name in names:
            module = name.split(".")[0]
            if module in found:
                continue
            data = load(module)
            if data is None:
                continue
            found.add(module)
            try:
                nested = ast.parse(data.decode("utf-8"))
            except (UnicodeDecodeError, SyntaxError):
                continue
            pending.extend(nested.body)
    return found


def _operator_tree(root: Path, operator: str) -> dict[str, bytes]:
    """Collect the files needed to describe a single operator.

    Returns paths relative to a library root (``src/task/step/steps/...`` etc.).
    Reads only the files the operator needs: walking the 1,000+ operator library
    file by file is far too slow over a network share.
    """

    directory = _steps_directory(root)
    cache: dict[str, bytes | None] = {}

    def load(name: str) -> bytes | None:
        if name in cache:
            return cache[name]
        path = directory / name
        if not path.is_file() or path.is_symlink():
            cache[name] = None
            return None
        data = path.read_bytes()
        cache[name] = data
        return data

    source = load(f"{operator}.py")
    if source is None:
        raise LibraryWheelError(
            f"Operator source not found: {operator}.py under {directory}",
        )
    selected: dict[str, bytes] = {f"{operator}.py": source}
    for module in _local_helpers(source, load):
        data = load(f"{module}.py")
        if data is not None:
            selected[f"{module}.py"] = data
    init = load("__init__.py")
    if init is not None:
        selected["__init__.py"] = init
    # sidecars belonging to the operator
    for path in sorted(directory.glob(f"{operator}.*")):
        if path.is_symlink() or not path.is_file():
            continue
        name = path.name
        if name in selected:
            continue
        if name.endswith((".md", ".parameters.json", ".asset-plan.json")):
            selected[name] = path.read_bytes()
    return {f"src/task/step/steps/{name}": data for name, data in selected.items()}


def _descriptor_records(root: Path) -> list[dict[str, Any]]:
    document = _load_json(root / "operonsi" / "builtin_packages.json")
    packages = document.get("packages") if isinstance(document, dict) else None
    if not isinstance(packages, list) or not packages:
        raise LibraryWheelError("operonsi/builtin_packages.json has no packages")
    records: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for package in packages:
        if not isinstance(package, dict):
            raise LibraryWheelError("operonsi/builtin_packages.json contains a non-object package")
        for descriptor in package.get("descriptors") or []:
            if not isinstance(descriptor, dict) or not descriptor.get("id"):
                raise LibraryWheelError("A package descriptor is missing its id")
            identifier = str(descriptor["id"])
            kind = str(descriptor.get("kind") or "operator")
            previous = seen.get(identifier)
            if previous is not None:
                if kind == "operator":
                    raise LibraryWheelError(
                        f"Duplicate operator name {identifier!r} in library sources "
                        f"{previous!r} and {package.get('name')!r}; operator names must be "
                        "unique within one library name/version",
                        code="duplicate_operator_in_library",
                    )
                raise LibraryWheelError(
                    f"Duplicate descriptor id {identifier!r} in {previous!r} and "
                    f"{package.get('name')!r}",
                    code="library_wheel_conflict",
                )
            seen[identifier] = str(package.get("name"))
            records.append(
                {
                    "package": package,
                    "descriptor": descriptor,
                    "kind": str(descriptor.get("kind") or "operator"),
                }
            )
    if not records:
        raise LibraryWheelError("operonsi/builtin_packages.json has no descriptors")
    return records


def _check_unique_operator_records(records: list[dict[str, Any]], *, label: str) -> None:
    """Reject duplicate operator names inside one (library name, version).

    Operators do not carry an independent version: the enclosing library wheel
    is the version.  Two declarations with the same operator name would make
    the installed identity ambiguous, so no wheel is produced.
    """

    seen: dict[str, str] = {}
    duplicates: dict[str, list[str]] = {}
    for record in records:
        if record["kind"] != "operator":
            continue
        identifier = str(record["descriptor"]["id"])
        source = str(record["package"].get("name"))
        if identifier in seen:
            duplicates.setdefault(identifier, [seen[identifier]]).append(source)
        else:
            seen[identifier] = source
    if duplicates:
        detail = ", ".join(
            f"{identifier!r} from {', '.join(sources)}"
            for identifier, sources in sorted(duplicates.items())
        )
        raise LibraryWheelError(
            f"{label}: duplicate operator names within one library version: {detail}",
            code="duplicate_operator_in_library",
        )


def _manifest_document(records: list[dict[str, Any]], *, name: str, version: str,
                       scope: str, operator: str | None) -> dict[str, Any]:
    operators = [
        record for record in records if record["kind"] == "operator"
    ]
    readers = [record for record in records if record["kind"] != "operator"]
    return {
        "format": WHEEL_FORMAT,
        "format_version": WHEEL_FORMAT_VERSION,
        "name": name,
        "version": version,
        "scope": scope,
        "operator": operator,
        "protocol_version": PROTOCOL_VERSION,
        "operators": [str(record["descriptor"]["id"]) for record in operators],
        "readers": [str(record["descriptor"]["id"]) for record in readers],
        "packages": [
            {
                "name": str(package.get("name")),
                "version": str(package.get("version") or ""),
                "origin": str(package.get("origin") or ""),
            }
            for package in {id(record["package"]): record["package"] for record in records}.values()
        ],
    }


def _descriptor_bytes(descriptor: Mapping[str, Any]) -> bytes:
    return _canonical_json(dict(descriptor))


def _payload_entries(
    root: Path,
    records: list[dict[str, Any]],
    *,
    name: str,
    version: str,
    scope: str,
    operator: str | None,
    library_root: bool,
) -> dict[str, bytes]:
    """Build payload members keyed relative to ``operonsi_library/<name>/<version>``."""

    steps = _read_tree(_steps_directory(root))
    readers = _read_tree(_readers_directory(root))
    payload: dict[str, bytes] = {}
    source: dict[str, bytes] = {}

    operators = [record for record in records if record["kind"] == "operator"]
    keep_readers = scope == SCOPE_LIBRARY

    for record in operators:
        identifier = str(record["descriptor"]["id"])
        filename = f"{identifier}.py"
        code = steps.get(filename)
        if code is None:
            raise LibraryWheelError(
                f"Descriptor {identifier!r} has no implementation {filename!r}",
            )
        payload[f"operators/{identifier}.py"] = code
        source[f"src/task/step/steps/{filename}"] = code
        for sidecar in sorted(steps):
            if not sidecar.startswith(f"{identifier}."):
                continue
            data = steps[sidecar]
            if sidecar.endswith(".parameters.json"):
                payload[f"parameters/{identifier}.json"] = _canonical_json(
                    json.loads(data.decode("utf-8"))
                )
                source[f"src/task/step/steps/{sidecar}"] = data
            elif sidecar.endswith(".asset-plan.json"):
                payload[f"assets/{identifier}.asset-plan.json"] = _canonical_json(
                    json.loads(data.decode("utf-8"))
                )
                source[f"src/task/step/steps/{sidecar}"] = data
            elif sidecar.endswith(".md"):
                payload[f"operators/{identifier}.md"] = data
                source[f"src/task/step/steps/{sidecar}"] = data
        payload[f"descriptors/{identifier}.json"] = _descriptor_bytes(record["descriptor"])

    # helper modules required by the packed operators
    helpers: set[str] = set()
    if scope == SCOPE_OPERATOR:
        assert operator is not None
        helpers = _local_helpers(steps[f"{operator}.py"], steps.get)
        helpers |= {
            name.rsplit(".", 1)[0]
            for name in steps
            if name == "__init__.py" or name.rsplit("/", 1)[-1].startswith("_")
        }
    for filename in sorted(steps):
        if filename in source or f"src/task/step/steps/{filename}" in source:
            continue
        stem = filename.rsplit(".", 1)[0]
        if scope == SCOPE_OPERATOR and stem not in helpers:
            continue
        source[f"src/task/step/steps/{filename}"] = steps[filename]

    if keep_readers:
        for filename in sorted(readers):
            source[f"src/reader/readers/{filename}"] = readers[filename]
        for record in records:
            if record["kind"] != "operator":
                identifier = str(record["descriptor"]["id"])
                payload[f"descriptors/{identifier}.json"] = _descriptor_bytes(
                    record["descriptor"]
                )

    # source snapshot: manifest, optional environments, source files
    manifest = _manifest_document(
        records, name=name, version=version, scope=scope, operator=operator
    )
    source["operonsi/builtin_packages.json"] = _canonical_json(
        {
            "protocol_version": PROTOCOL_VERSION,
            "packages": [
                {
                    **package,
                    "descriptors": [
                        descriptor
                        for descriptor in package.get("descriptors") or []
                        if any(
                            record["descriptor"] is descriptor
                            for record in records
                        )
                    ],
                }
                for package in {id(record["package"]): record["package"]
                                for record in records}.values()
            ],
        }
    )
    environments = root / "operonsi" / "environments.json"
    if environments.is_file():
        source["operonsi/environments.json"] = environments.read_bytes()
    for relative, data in source.items():
        payload[f"sources/{relative}"] = data

    if library_root:
        plan = root / "asset-plan.json"
        if plan.is_file():
            payload["assets-plan.json"] = _canonical_json(
                json.loads(plan.read_text(encoding="utf-8"))
            )

    payload[MANIFEST_NAME] = _canonical_json(manifest)
    return payload


# ---------------------------------------------------------------------------
# archive writing


def _zip_entries(entries: Mapping[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(
        stream, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # POSIX
            info.external_attr = 0o100644 << 16
            archive.writestr(info, entries[name], compresslevel=9)
    return stream.getvalue()


def _dist_info_entries(
    payload: Mapping[str, bytes],
    *,
    name: str,
    version: str,
    scope: str,
    operator: str | None,
    library_sha256: str,
    summary: Mapping[str, Any],
    created_by: str,
    tool: str,
) -> dict[str, bytes]:
    distribution = _distribution(name, operator)
    folder = f"{distribution.replace('-', '_')}-{version}{DIST_INFO_SUFFIX}"
    metadata = {
        "format": WHEEL_FORMAT,
        "format_version": WHEEL_FORMAT_VERSION,
        "name": name,
        "version": version,
        "scope": scope,
        "operator": operator,
        "protocol_version": PROTOCOL_VERSION,
        "library_sha256": library_sha256,
        "payload": f"{PAYLOAD_ROOT}/{name}/{version}",
        "created_by": created_by,
        "tool": tool,
        "summary": dict(summary),
    }
    metadata_bytes = _canonical_json(metadata)
    wheel_metadata = (
        "Wheel-Version: 1.0\n"
        f"Generator: {tool}\n"
        "Root-Is-Purelib: true\n"
        f"Tag: {WHEEL_TAG}\n"
    ).encode("utf-8")
    dist_metadata = (
        "Metadata-Version: 2.1\n"
        f"Name: {distribution}\n"
        f"Version: {version}\n"
        f"Summary: OperonSI {scope} payload {name} {version}\n"
        "Requires-Python: >=3.10\n"
        f"Generator: {tool}\n"
    ).encode("utf-8")
    entries = {
        f"{folder}/METADATA": dist_metadata,
        f"{folder}/WHEEL": wheel_metadata,
        METADATA_NAME: metadata_bytes,
    }
    entries.update({f"{PAYLOAD_ROOT}/{name}/{version}/{rel}": data
                    for rel, data in payload.items()})
    record_path = f"{folder}/RECORD"
    lines = []
    for member in sorted(entries):
        data = entries[member]
        lines.append(f"{member},{_record_hash(data)},{len(data)}\n")
    lines.append(f"{record_path},,\n")
    entries[record_path] = "".join(lines).encode("utf-8")
    return entries


# ---------------------------------------------------------------------------
# public API


def _enclosing_library_root(root: Path) -> Path | None:
    """Return the library root containing *root*, if it is inside one."""
    for candidate in (root, *root.parents):
        if (candidate / "operonsi" / "builtin_packages.json").is_file() and (
            _steps_directory(candidate)
        ).is_dir():
            return candidate
    return None


def _scan_operator_root(root: Path, operator: str, staging: Path) -> tuple[list[dict[str, Any]], Path]:
    """Declare an operator directory that has no library manifest of its own."""
    from operonsi.registry import package_manifest, scan_sources

    tree = staging / "tree"
    steps = _steps_directory(tree)
    steps.mkdir(parents=True, exist_ok=True)
    _readers_directory(tree).mkdir(parents=True, exist_ok=True)
    for path in sorted(root.iterdir()):
        if path.is_file():
            (steps / path.name).write_bytes(path.read_bytes())
    records, errors = scan_sources(tree, require_plans=True)
    if errors:
        raise LibraryWheelError(
            "Operator source is not a valid library tree: "
            + "; ".join(f"{error['source']}: {error['error']}" for error in errors)
        )
    manifest = package_manifest(records, {"packages": []}, tree)
    owners = {
        id(descriptor): package
        for package in manifest["packages"]
        for descriptor in package.get("descriptors") or []
    }
    selected = [
        {
            "package": owners.get(id(descriptor), {"name": provider, "version": "1.0.0"}),
            "descriptor": descriptor,
            "kind": str(descriptor.get("kind") or "operator"),
        }
        for descriptor, provider, _ in records
        if descriptor.get("kind", "operator") == "operator"
        and str(descriptor.get("id")) == operator
    ]
    if not selected:
        raise LibraryWheelError(
            f"Operator {operator!r} is not declared under {root}",
            code="library_wheel_invalid",
        )
    return selected, tree


def build_library_wheel(
    root: str | os.PathLike[str],
    output: str | os.PathLike[str],
    *,
    name: str,
    version: str,
    operator: str | None = None,
    created_by: str | None = None,
    tool: str | None = None,
) -> dict[str, Any]:
    """Package a library root (or one operator) as an ``operonsi_library`` wheel.

    ``root`` is a library root (the directory that contains ``src`` and
    ``operonsi/builtin_packages.json``) or an operator root (a directory holding
    the operator and its sidecars).  The source tree is never modified: the
    wheel is written to ``output`` as ``lib-<name>-<version>-py3-none-any.whl``
    for whole libraries, or ``output/operators/<id>-<version>-py3-none-any.whl``
    for a single operator.
    """

    root_path = Path(root).resolve()
    if root_path.is_file() and root_path.suffix == ".py":
        operator = operator or root_path.stem
        root_path = root_path.parent
    if not root_path.is_dir():
        raise LibraryWheelError(f"Library root is not a directory: {root_path}")

    library_name = _normalise_name(name)
    library_version = _normalise_version(version)
    operator_id = _normalise_operator(operator)
    if operator_id is not None and not (
        root_path / "operonsi" / "builtin_packages.json"
    ).is_file():
        enclosing = _enclosing_library_root(root_path)
        if enclosing is not None:
            root_path = enclosing
    scope = SCOPE_OPERATOR if operator_id else SCOPE_LIBRARY
    is_library_root = (_steps_directory(root_path)).is_dir() and (
        root_path / "operonsi" / "builtin_packages.json"
    ).is_file()

    output_path = Path(output)
    output_path.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".operonsi-library-wheel-", dir=output_path))
    try:
        if operator_id is not None:
            if not is_library_root:
                records, tree = _scan_operator_root(root_path, operator_id, staging)
                root_for_payload = tree
            else:
                records = _descriptor_records(root_path)
                matching = [
                    record for record in records
                    if record["kind"] == "operator"
                    and str(record["descriptor"]["id"]) == operator_id
                ]
                if not matching:
                    raise LibraryWheelError(
                        f"Operator {operator_id!r} is not declared in "
                        f"{root_path / 'operonsi' / 'builtin_packages.json'}",
                        code="library_wheel_invalid",
                    )
                records = matching
                tree = staging / "tree"
                for relative, data in _operator_tree(root_path, operator_id).items():
                    target = tree / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                root_for_payload = tree
        else:
            if not is_library_root:
                raise LibraryWheelError(
                    f"Not a library root: {root_path} (missing src/task/step/steps or "
                    "operonsi/builtin_packages.json). Pass operator=<id> for a single operator.",
                )
            records = _descriptor_records(root_path)
            root_for_payload = root_path

        _check_unique_operator_records(records, label=f"library {library_name} {library_version}")
        payload = _payload_entries(
            root_for_payload,
            records,
            name=library_name,
            version=library_version,
            scope=scope,
            operator=operator_id,
            library_root=is_library_root if operator_id is None else False,
        )
        digest = _library_digest(payload)
        operators = [str(record["descriptor"]["id"]) for record in records
                     if record["kind"] == "operator"]
        readers = [str(record["descriptor"]["id"]) for record in records
                   if record["kind"] != "operator"]
        summary = {
            "operators": len(operators),
            "readers": len(readers),
            "files": len(payload),
            "bytes": sum(len(data) for data in payload.values()),
        }
        entries = _dist_info_entries(
            payload,
            name=library_name,
            version=library_version,
            scope=scope,
            operator=operator_id,
            library_sha256=digest,
            summary=summary,
            created_by=created_by or "operonsi",
            tool=tool or _tool_name(),
        )
        archive = _zip_entries(entries)
        directory = output_path / "operators" if operator_id else output_path
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / _wheel_file_name(library_name, library_version, operator_id)
        temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_bytes(archive)
            os.replace(temporary, destination)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
        return inspect_library_wheel(destination)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def inspect_library_wheel(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Validate a library wheel and return its metadata and file digest."""

    candidate = Path(path)
    if not candidate.is_file():
        raise LibraryWheelError(f"Library wheel not found: {candidate}")
    if candidate.suffix != WHEEL_SUFFIX:
        raise LibraryWheelError(
            f"Not a wheel file: {candidate.name}",
            code="library_format_unsupported",
        )
    label = candidate.name
    if candidate.stat().st_size > MAX_WHEEL_BYTES:
        raise LibraryWheelError(
            f"{label}: wheel is larger than {MAX_WHEEL_BYTES} bytes",
            code="library_wheel_limits",
        )
    try:
        archive = zipfile.ZipFile(candidate)
    except (OSError, zipfile.BadZipFile) as error:
        raise LibraryWheelError(f"{label}: not a valid zip archive: {error}") from error
    with archive:
        members = _archive_members(archive, label)
        if METADATA_NAME not in members:
            raise LibraryWheelFormatError(
                f"{label}: missing {METADATA_NAME} (not an OperonSI library wheel)",
                code="library_format_unsupported",
            )
        try:
            metadata = json.loads(_read_member(archive, METADATA_NAME, label).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LibraryWheelError(f"{label}: {METADATA_NAME} is not valid JSON") from error
        if not isinstance(metadata, dict):
            raise LibraryWheelError(f"{label}: {METADATA_NAME} must be an object")
        if metadata.get("format") != WHEEL_FORMAT:
            raise LibraryWheelFormatError(
                f"{label}: unsupported wheel format {metadata.get('format')!r}",
                code="library_format_unsupported",
            )
        if metadata.get("format_version") != WHEEL_FORMAT_VERSION:
            raise LibraryWheelFormatError(
                f"{label}: unsupported wheel format version "
                f"{metadata.get('format_version')!r}",
            )
        if metadata.get("protocol_version") != PROTOCOL_VERSION:
            raise LibraryWheelFormatError(
                f"{label}: library protocol {metadata.get('protocol_version')!r} is not "
                f"supported (this OperonSI reads protocol {PROTOCOL_VERSION})",
            )
        name = metadata.get("name")
        version = metadata.get("version")
        scope = metadata.get("scope")
        operator = metadata.get("operator")
        if scope not in (SCOPE_LIBRARY, SCOPE_OPERATOR):
            raise LibraryWheelError(f"{label}: invalid scope {scope!r}")
        if scope == SCOPE_OPERATOR and not operator:
            raise LibraryWheelError(f"{label}: operator scope requires an operator id")
        if scope == SCOPE_LIBRARY and operator:
            raise LibraryWheelError(f"{label}: library scope must not name an operator")
        if name != _normalise_name(str(name)) or version != _normalise_version(str(version)):
            raise LibraryWheelError(f"{label}: inconsistent name/version metadata")
        distribution = _distribution(str(name), str(operator) if operator else None)
        _check_wheel_filename(candidate.name, str(name), str(version), operator, label)
        dist_info = _dist_info_files(
            members, distribution, str(version)
        )
        payload_prefix = f"{PAYLOAD_ROOT}/{name}/{version}"
        if metadata.get("payload") != payload_prefix:
            raise LibraryWheelError(
                f"{label}: payload root {metadata.get('payload')!r} != {payload_prefix!r}",
            )
        validate_relative(payload_prefix)
        digest = metadata.get("library_sha256")
        if not isinstance(digest, str) or not _HEX_SHA256.match(digest):
            raise LibraryWheelError(f"{label}: invalid library_sha256")
        record_data = _read_member(archive, f"{dist_info}/RECORD", label)
        rows = _parse_record(record_data, label)
        payload_entries: dict[str, bytes] = {}
        for member in members:
            if member == f"{dist_info}/RECORD":
                if rows.get(member) != ("", ""):
                    raise LibraryWheelError(
                        f"{label}: RECORD entry for RECORD must have empty hash and size",
                        code="library_wheel_record_mismatch",
                    )
                continue
            expected = rows.get(member)
            if expected is None:
                raise LibraryWheelError(
                    f"{label}: {member} is not listed in RECORD",
                    code="library_wheel_record_mismatch",
                )
            data = _read_member(archive, member, label)
            hashed, size = expected
            if hashed != _record_hash(data) or str(size) != str(len(data)):
                raise LibraryWheelError(
                    f"{label}: RECORD digest mismatch for {member}",
                    code="library_wheel_record_mismatch",
                )
            if member.startswith(payload_prefix + "/"):
                payload_entries[member[len(payload_prefix) + 1:]] = data
        unexpected = sorted(set(rows) - set(members))
        if unexpected:
            raise LibraryWheelError(
                f"{label}: RECORD lists missing members: {unexpected[:3]}",
                code="library_wheel_record_mismatch",
            )
        if MANIFEST_NAME not in payload_entries:
            raise LibraryWheelError(f"{label}: payload is missing {MANIFEST_NAME}")
        if f"sources/operonsi/builtin_packages.json" not in payload_entries:
            raise LibraryWheelError(f"{label}: payload is missing sources/operonsi/builtin_packages.json")
        if scope == SCOPE_OPERATOR:
            if f"operators/{operator}.py" not in payload_entries:
                raise LibraryWheelError(
                    f"{label}: operator payload is missing operators/{operator}.py",
                )
            operator_ids = [
                str(descriptor.get("id"))
                for descriptor in _iter_descriptors(payload_entries)
                if descriptor.get("kind", "operator") == "operator"
            ]
            if operator_ids != [str(operator)]:
                raise LibraryWheelError(
                    f"{label}: operator wheel must contain exactly one operator "
                    f"({operator!r}), found {operator_ids!r}",
                )
        actual_digest = _library_digest(payload_entries)
        if actual_digest != digest:
            raise LibraryWheelError(
                f"{label}: library_sha256 does not match payload "
                f"({actual_digest} != {digest})",
                code="library_wheel_record_mismatch",
            )
        try:
            manifest = json.loads(payload_entries[MANIFEST_NAME].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LibraryWheelError(f"{label}: payload manifest is not valid JSON") from error
        if not isinstance(manifest, dict):
            raise LibraryWheelError(f"{label}: payload manifest must be an object")
        if manifest.get("name") != name or manifest.get("version") != version:
            raise LibraryWheelError(
                f"{label}: payload manifest name/version "
                f"({manifest.get('name')!r} {manifest.get('version')!r}) "
                f"does not match wheel metadata ({name!r} {version!r})",
                code="library_wheel_manifest_mismatch",
            )
        if manifest.get("scope") != scope or (manifest.get("operator") or None) != (
            operator or None
        ):
            raise LibraryWheelError(
                f"{label}: payload manifest scope/operator does not match wheel metadata",
                code="library_wheel_manifest_mismatch",
            )
        if manifest.get("protocol_version") != PROTOCOL_VERSION:
            raise LibraryWheelError(
                f"{label}: payload manifest protocol does not match this OperonSI",
                code="library_wheel_manifest_mismatch",
            )
        try:
            packages = json.loads(
                payload_entries["sources/operonsi/builtin_packages.json"].decode("utf-8")
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LibraryWheelError(
                f"{label}: builtin package manifest is not valid JSON"
            ) from error
        if (packages or {}).get("protocol_version") != PROTOCOL_VERSION:
            raise LibraryWheelError(
                f"{label}: packaged provider protocol is not "
                f"{PROTOCOL_VERSION}",
                code="library_wheel_manifest_mismatch",
            )
        descriptors = list(_iter_descriptors(payload_entries))
        descriptor_operators = [
            str(descriptor.get("id"))
            for descriptor in descriptors
            if str(descriptor.get("kind") or "operator") == "operator"
        ]
        duplicates = sorted({
            identifier for identifier in descriptor_operators
            if descriptor_operators.count(identifier) > 1
        })
        if duplicates:
            raise LibraryWheelError(
                f"{label}: duplicate operator names within one library version: "
                f"{duplicates!r}",
                code="duplicate_operator_in_library",
            )
        manifest_operators = manifest.get("operators")
        manifest_readers = manifest.get("readers")
        if not isinstance(manifest_operators, list) or not isinstance(manifest_readers, list):
            raise LibraryWheelError(
                f"{label}: payload manifest operators/readers must be lists",
                code="library_wheel_manifest_mismatch",
            )
        if len(set(map(str, manifest_operators))) != len(manifest_operators):
            raise LibraryWheelError(
                f"{label}: payload manifest lists duplicate operator names",
                code="duplicate_operator_in_library",
            )
        if sorted(map(str, manifest_operators)) != sorted(descriptor_operators):
            raise LibraryWheelError(
                f"{label}: payload manifest operators do not match descriptor payload "
                f"({sorted(map(str, manifest_operators))!r} != {sorted(descriptor_operators)!r})",
                code="library_wheel_manifest_mismatch",
            )
        descriptor_readers = [
            str(descriptor.get("id"))
            for descriptor in descriptors
            if str(descriptor.get("kind") or "operator") != "operator"
        ]
        if sorted(map(str, manifest_readers)) != sorted(descriptor_readers):
            raise LibraryWheelError(
                f"{label}: payload manifest readers do not match descriptor payload",
                code="library_wheel_manifest_mismatch",
            )
        if scope == SCOPE_OPERATOR and operator not in manifest_operators:
            raise LibraryWheelError(
                f"{label}: operator wheel manifest does not list {operator!r}",
                code="library_wheel_manifest_mismatch",
            )
        return {
            "path": str(candidate),
            "sha256": _file_sha256(candidate),
            "size": candidate.stat().st_size,
            "name": str(name),
            "version": str(version),
            "scope": scope,
            "operator": operator,
            "protocol_version": PROTOCOL_VERSION,
            "library_sha256": digest,
            "distribution": distribution,
            "payload": payload_prefix,
            "files": len(payload_entries),
            "operators": manifest.get("operators") or [],
            "readers": manifest.get("readers") or [],
            "metadata": metadata,
        }


def _iter_descriptors(payload_entries: Mapping[str, bytes]) -> Iterable[dict[str, Any]]:
    for name in sorted(payload_entries):
        if not name.startswith("descriptors/") or not name.endswith(".json"):
            continue
        try:
            descriptor = json.loads(payload_entries[name].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LibraryWheelError(f"Invalid descriptor {name}: {error}") from error
        if isinstance(descriptor, dict):
            yield descriptor


def extract_library_wheel(
    path: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    verify: bool = True,
) -> dict[str, Any]:
    """Extract a library wheel into *destination* atomically.

    With ``verify=True`` (default) the archive is fully validated first via
    :func:`inspect_library_wheel`.  Member names are always checked for path
    traversal, collisions and links; extraction happens in a temporary sibling
    directory and is published with :func:`os.replace`.
    """

    candidate = Path(path)
    target = Path(destination)
    if target.exists():
        if not target.is_dir():
            raise LibraryWheelError(f"Extraction destination is a file: {target}")
        if any(target.iterdir()):
            raise LibraryWheelError(f"Extraction destination is not empty: {target}")
    if candidate.stat().st_size > MAX_WHEEL_BYTES:
        raise LibraryWheelError(
            f"{candidate.name}: wheel is larger than {MAX_WHEEL_BYTES} bytes",
            code="library_wheel_limits",
        )
    try:
        archive = zipfile.ZipFile(candidate)
    except (OSError, zipfile.BadZipFile) as error:
        raise LibraryWheelError(f"{candidate.name}: not a valid zip archive: {error}") from error
    with archive:
        infos = _archive_infos(archive, candidate.name)
        members = [info.filename for info in infos]
        if verify:
            metadata = inspect_library_wheel(candidate)
        else:
            if METADATA_NAME not in members:
                raise LibraryWheelFormatError(
                    f"{candidate.name}: missing {METADATA_NAME}",
                    code="library_format_unsupported",
                )
            metadata = json.loads(_read_member(archive, METADATA_NAME, candidate.name))
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(
            tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent)
        )
        try:
            root = temporary.resolve()
            for member in members:
                relative = validate_relative(member)
                destination_path = temporary / Path(relative)
                if not destination_path.resolve().is_relative_to(root):
                    raise _unsafe_member(candidate.name, member, "escapes the destination")
                destination_path.parent.mkdir(parents=True, exist_ok=True)
                data = _read_member(archive, member, candidate.name)
                destination_path.write_bytes(data)
                reject_link(destination_path)
            if target.exists():
                target.rmdir()
            os.replace(temporary, target)
        except BaseException:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
    payload = target / str(metadata.get("payload") or "")
    return {
        "directory": str(target),
        "payload": str(payload),
        "metadata": metadata,
    }


__all__ = [
    "LibraryWheelError",
    "LibraryWheelFormatError",
    "MANIFEST_NAME",
    "METADATA_NAME",
    "PAYLOAD_ROOT",
    "SCOPE_LIBRARY",
    "SCOPE_OPERATOR",
    "WHEEL_FORMAT",
    "WHEEL_FORMAT_VERSION",
    "build_library_wheel",
    "extract_library_wheel",
    "inspect_library_wheel",
    "is_library_wheel",
    "library_wheel_name",
]
