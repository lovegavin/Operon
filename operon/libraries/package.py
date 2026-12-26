"""Deterministic wheel packaging for operator libraries.

A library wheel is a plain ``py3-none-any`` zip.  The same source tree must
always produce the same bytes, so members are sorted, timestamps are pinned to
1980-01-01, modes are pinned to 0644 and ``library.json`` is canonical JSON.

``library.json`` records ``package_sha256``: a digest over the canonical
manifest (without that field) plus every payload file.  The digest cannot cover
its own file, otherwise it would be self-referential, so the manifest digest is
computed first and embedded afterwards.  The wheel keeps no ``WHEEL``/``RECORD``
metadata files: the root never runs ``pip`` and installs by validating the
payload directly.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zipfile
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any

from .manifest import (
    LIBRARY_MANIFEST_FILE,
    LibraryError,
    canonical_library,
    invalid,
    parse_manifest,
    read_manifest_document,
    validate_library_name,
    validate_library_version,
    validate_manifest,
)

WHEEL_DIST = "operon_library"
WHEEL_SUFFIX = ".whl"
WHEEL_TAG = "py3-none-any"
DIGEST_FILE = "wheel.sha256"

# Reproducible builds: every member carries this fixed timestamp and mode.
FIXED_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
FILE_MODE = 0o644


def canonical_json_bytes(document: Any) -> bytes:
    """Encode JSON deterministically: sorted keys, no whitespace, UTF-8."""

    return json.dumps(
        document, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def wheel_filename(name: str, version: str) -> str:
    """Return the one valid wheel file name for a library version."""

    validate_library_name(name)
    validate_library_version(version)
    return f"{WHEEL_DIST}-{name}-{version}-{WHEEL_TAG}{WHEEL_SUFFIX}"


def file_sha256(path: str | Path) -> str:
    """Hash a wheel artifact (the ``digest`` reported by the installer)."""

    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise LibraryError(
            "library_wheel_invalid", f"cannot read {path}: {exc}", "wheel"
        ) from None
    return digest.hexdigest()


def _validate_member_name(relative: str) -> None:
    """Reject absolute, traversing or platform-ambiguous payload paths."""

    parts = relative.split("/")
    if (
        not relative
        or relative.startswith("/")
        or "\\" in relative
        or re.match(r"^[A-Za-z]:", relative)
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise LibraryError(
            "library_wheel_invalid",
            f"invalid payload member name: {relative!r}",
            "payload",
        )


def payload_files(payload_dir: str | Path) -> dict[str, bytes]:
    """Read a payload tree into ``{relative POSIX path: bytes}``.

    The root ``library.json`` is not payload code and is skipped; symlinks are
    rejected so a build can never escape the source tree.
    """

    root = Path(payload_dir)
    files: dict[str, bytes] = {}
    try:
        candidates = sorted(root.rglob("*"))
    except OSError as exc:
        raise LibraryError(
            "library_wheel_invalid", f"cannot read payload {root}: {exc}", "payload"
        ) from None
    for path in candidates:
        if path.is_symlink():
            raise LibraryError(
                "library_wheel_invalid",
                f"payload must not contain symlinks: {path}",
                "payload",
            )
        if path.is_dir():
            continue
        if not path.is_file():
            raise LibraryError(
                "library_wheel_invalid", f"payload entry is not a file: {path}", "payload"
            )
        relative = path.relative_to(root).as_posix()
        if relative == LIBRARY_MANIFEST_FILE:
            continue
        _validate_member_name(relative)
        try:
            files[relative] = path.read_bytes()
        except OSError as exc:
            raise LibraryError(
                "library_wheel_invalid", f"cannot read payload file {path}: {exc}", "payload"
            ) from None
    return files


def payload_digest(manifest: Mapping[str, Any], files: Mapping[str, bytes]) -> str:
    """Digest the canonical manifest (minus ``package_sha256``) and payload."""

    digest = hashlib.sha256()
    digest.update(LIBRARY_MANIFEST_FILE.encode("utf-8") + b"\0")
    digest.update(canonical_json_bytes(canonical_library(manifest)) + b"\n")
    for relative in sorted(files):
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update(files[relative] + b"\n")
    return digest.hexdigest()


def _payload_layout(source: Path) -> tuple[Path, Path]:
    """Return ``(manifest path, payload root)`` for a supported source layout."""

    flat = source / LIBRARY_MANIFEST_FILE
    if flat.is_file():
        return flat, source
    distribution = source / WHEEL_DIST
    if distribution.is_dir():
        candidates = sorted(
            child
            for child in distribution.iterdir()
            if child.is_dir() and (child / LIBRARY_MANIFEST_FILE).is_file()
        )
        if len(candidates) == 1:
            return candidates[0] / LIBRARY_MANIFEST_FILE, candidates[0]
        raise invalid(
            f"expected exactly one {WHEEL_DIST}/<name>/{LIBRARY_MANIFEST_FILE} under {source}",
            LIBRARY_MANIFEST_FILE,
        )
    raise invalid(
        f"{LIBRARY_MANIFEST_FILE} is missing under {source}", LIBRARY_MANIFEST_FILE
    )


def _zip_info(member: str) -> zipfile.ZipInfo:
    """Build one reproducible zip member header."""

    info = zipfile.ZipInfo(member, date_time=FIXED_TIMESTAMP)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = FILE_MODE << 16
    return info


def _write_wheel(destination: Path, members: Mapping[str, bytes]) -> None:
    """Write a wheel atomically, sorted by member name."""

    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, raw = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    os.close(handle)
    staged = Path(raw)
    try:
        with zipfile.ZipFile(
            staged, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True
        ) as archive:
            for member in sorted(members):
                archive.writestr(_zip_info(member), members[member])
        os.replace(staged, destination)
    finally:
        if staged.exists():
            staged.unlink()


def _destination(
    source: Path, name: str, version: str, out: str | Path | None
) -> Path:
    """Resolve the output path without ever defaulting to the current directory."""

    filename = wheel_filename(name, version)
    if out is None:
        return source.parent / filename
    destination = Path(out)
    if str(destination).lower().endswith(".whl"):
        destination.parent.mkdir(parents=True, exist_ok=True)
        return destination
    destination.mkdir(parents=True, exist_ok=True)
    return destination / filename


def build_library_wheel(source_dir: str | Path, out: str | Path | None = None) -> str:
    """Validate a source tree and write its wheel; return the wheel path.

    ``source_dir`` may be either a flat tree (``library.json`` plus code at the
    top level) or an already packaged tree (``operon_library/<name>/``).  With
    ``out=None`` the wheel lands next to the source directory, never in the
    current working directory.
    """

    return _build_library_wheel(source_dir, out, check=partial(_check_operators, creating=True))


def _check_operators(manifest: dict, files: dict[str, bytes], *, creating: bool = False) -> None:
    from ..capsules.validation import check_release

    try:
        check_release(manifest, files, creating=creating)
    except ValueError as exc:
        raise invalid(str(exc), "operators") from exc


def _build_library_wheel(
    source_dir: str | Path,
    out: str | Path | None,
    *,
    check: Callable[[dict, dict[str, bytes]], None],
) -> str:
    source = Path(source_dir)
    if not source.is_dir():
        raise invalid(f"library source is not a directory: {source}", "source")
    source = source.resolve()
    manifest_path, payload_root = _payload_layout(source)
    document = read_manifest_document(manifest_path)
    files = payload_files(payload_root)
    manifest = validate_manifest(document, files, where=str(manifest_path))
    name = manifest["library"]["name"]
    version = manifest["library"]["version"]
    if payload_root != source and payload_root.name != name:
        raise invalid(
            f"payload directory {payload_root.name!r} does not match library name {name!r}",
            "library.name",
        )
    check(manifest, files)
    package_sha256 = payload_digest(manifest, files)
    manifest_bytes = canonical_json_bytes(
        canonical_library(manifest, package_sha256=package_sha256)
    )
    prefix = f"{WHEEL_DIST}/{name}/"
    members = {prefix + LIBRARY_MANIFEST_FILE: manifest_bytes}
    for relative, data in files.items():
        members[prefix + relative] = data
    destination = _destination(source, name, version, out)
    _write_wheel(destination, members)
    return str(destination)


def read_library_wheel(wheel: str | Path) -> dict:
    """Validate a wheel's layout, manifest and embedded digest.

    Returns ``{name, version, digest, package_sha256, manifest, files, path}``
    where ``digest`` hashes the wheel artifact and ``package_sha256`` hashes the
    payload.  Installation never needs to import or execute payload code.
    """

    path = Path(wheel)
    if not path.is_file():
        raise LibraryError(
            "library_wheel_invalid", f"library wheel not found: {path}", "wheel"
        )
    digest = file_sha256(path)
    try:
        with zipfile.ZipFile(path) as archive:
            if any(item.filename.startswith("library/tables/") for item in archive.infolist()):
                raise LibraryError(
                    "standalone_table_library",
                    "Manage the standalone CSV wheel on the Studio host. "
                    r"From the unpacked Operon folder, use .\tables.cmd on Windows or ./tables on Linux and macOS. "
                    r"For a standard installation, use .\bin\tables.cmd on Windows or ./bin/tables on Linux. "
                    'Run the launcher with install "path-to-wheel". For pip, use the same Python environment as Studio.',
                    "wheel",
                )
            members: dict[str, bytes] = {}
            for info in archive.infolist():
                if info.is_dir():
                    continue
                member = info.filename
                _validate_member_name(member)
                if member in members:
                    raise LibraryError(
                        "library_wheel_invalid",
                        f"wheel contains duplicate member {member!r}",
                        "wheel",
                    )
                members[member] = archive.read(info)
    except (OSError, zipfile.BadZipFile) as exc:
        raise LibraryError(
            "library_wheel_invalid", f"cannot read wheel {path}: {exc}", "wheel"
        ) from None
    candidates = [
        member
        for member in members
        if member.startswith(f"{WHEEL_DIST}/")
        and member.endswith("/" + LIBRARY_MANIFEST_FILE)
        and member.count("/") == 2
    ]
    if len(candidates) != 1:
        raise LibraryError(
            "library_wheel_invalid",
            f"wheel must contain exactly one {WHEEL_DIST}/<name>/{LIBRARY_MANIFEST_FILE}",
            "wheel",
        )
    manifest_member = candidates[0]
    library_name = manifest_member.split("/")[1]
    validate_library_name(library_name, "wheel")
    prefix = f"{WHEEL_DIST}/{library_name}/"
    files: dict[str, bytes] = {}
    for member, data in members.items():
        if not member.startswith(prefix):
            raise LibraryError(
                "library_wheel_invalid",
                f"wheel member is outside the library payload: {member}",
                "wheel",
            )
        if member == manifest_member:
            continue
        files[member[len(prefix):]] = data
    document = parse_manifest(members[manifest_member])
    manifest = validate_manifest(
        document, files, where=f"{path.name}:{manifest_member}"
    )
    if manifest["library"]["name"] != library_name:
        raise invalid(
            f"library name {manifest['library']['name']!r} disagrees with payload directory {library_name!r}",
            "library.name",
        )
    recorded = document.get("package_sha256")
    computed = payload_digest(manifest, files)
    if not isinstance(recorded, str) or recorded != computed:
        raise LibraryError(
            "library_digest_mismatch",
            "wheel payload digest does not match library.json package_sha256",
            "package_sha256",
            {"recorded": recorded, "computed": computed},
        )
    _check_operators(manifest, files)
    return {
        "name": manifest["library"]["name"],
        "version": manifest["library"]["version"],
        "digest": digest,
        "package_sha256": computed,
        "manifest": manifest,
        "files": files,
        "path": str(path),
    }
