"""Read installed declarations and source together for docs/protocol/operator-library.md."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat

from . import analysis_files as files
from .analysis import AnalysisError, _MATRIX_RELEASES
from .assets import AssetError, library_files
from .bytecode import io_path
from .capsules import frozen, validation
from .capsules.sources import SourceTree, collect, entry_text
from .graphs.bindings import _identity, form_counts, operator_ref
from .libraries.installer import INDEX_FILE, _index_records, _parse_version, _unavailable
from .libraries.manifest import (
    LIBRARY_MANIFEST_FILE, LibraryError, operator_entries, parse_manifest,
    validate_library_name, validate_library_version, validate_manifest,
)
from .libraries.package import DIGEST_FILE, WHEEL_DIST, canonical_json_bytes, payload_digest


def _names(folder, fd):
    return sorted(os.listdir(io_path(folder) if os.name == "nt" else fd))


def _read(path, fd):
    before = files._lstat(path, fd)
    if not files._regular(before):
        raise ValueError("Unexpected library file")
    with os.fdopen(files._open(path, fd, folder=False), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not files._regular(opened) or not os.path.samestat(before, opened):
            raise ValueError("Library file changed")
        content = stream.read()
        after = os.fstat(stream.fileno())
        if (not files._regular(after) or not os.path.samestat(after, files._lstat(path, fd))
                or opened.st_size != len(content) or after.st_size != len(content)
                or opened.st_mtime_ns != after.st_mtime_ns or opened.st_ctime_ns != after.st_ctime_ns):
            raise ValueError("Library file changed")
    return content


def _snapshot(data, name, release):
    """Read one pinned installation. Never reopen its entry module after validation."""
    parts = ("libraries", name, release)
    payload = {}
    with files._pinned_directory(data, parts) as (folder, fd, _):
        if (set(_names(folder, fd)) != {DIGEST_FILE, WHEEL_DIST}
                or not re.fullmatch(rb"[0-9a-f]{64}\r?\n", _read(folder / DIGEST_FILE, fd))):
            raise ValueError("Unexpected library installation")
        with files._pinned_directory(data, (*parts, WHEEL_DIST)) as (dist, parent, _):
            if _names(dist, parent) != [name]:
                raise ValueError("Unexpected library distribution")
        pending = [()]
        while pending:
            relative = pending.pop()
            with files._pinned_directory(data, (*parts, WHEEL_DIST, name, *relative)) as (path, parent, _):
                for child in _names(path, parent):
                    entry = path / child
                    info = files._lstat(entry, parent)
                    if not files._plain(info):
                        raise ValueError("Unexpected library link")
                    if stat.S_ISDIR(info.st_mode):
                        pending.append((*relative, child))
                    else:
                        payload["/".join((*relative, child))] = _read(entry, parent)

    document = parse_manifest(payload.pop(LIBRARY_MANIFEST_FILE))
    manifest = validate_manifest(document, payload)
    if (manifest["library"] != {"name": name, "version": release}
            or payload_digest(manifest, payload) != document.get("package_sha256")):
        raise ValueError("Installed library does not match its declared contents")
    validation.check_release(manifest, payload)
    return list(operator_entries(manifest, payload)), payload, document["package_sha256"]


def _release_pins(data):
    with files._pinned_directory(data, ("libraries",)) as (folder, fd, _):
        try:
            raw = _read(folder / INDEX_FILE, fd)
        except FileNotFoundError:
            return {}
    return _index_records(parse_manifest(raw), read_only=True)[1]


def _children(data, parts, validate):
    try:
        with files._pinned_directory(data, parts) as (folder, fd, _):
            children = _names(folder, fd)
    except (AnalysisError, OSError, ValueError):
        return
    for child in children:
        try:
            yield validate(child)
        except LibraryError:
            continue


def select(data: Path, standalone: dict, *, requested=None, building=False, sources=None, entry_points=None,
           original_catalog=None, library_id=None, library_version=None):
    """Resolve only exact implementation identities. Conflicts affect their own key."""
    selected = frozen.Operators(standalone)
    titles, ambiguous, incomplete = {}, set(), set()
    freezing = building and sources is not None
    projections = {}
    relevant = None if requested is None else {(library, version) for library, version, _ in requested}
    if freezing:
        for key, files_for_key in selected.companions.items():
            if requested is None or key in requested:
                projections[key] = validation.asset_sources(selected[key][0], files_for_key)
    names = ()
    if data is not None and os.path.lexists(data / "libraries"):
        try:
            releases = _release_pins(data)
            names = _children(data, ("libraries",), validate_library_name)
        except (AnalysisError, LibraryError, KeyError, OSError, TypeError, ValueError):
            pass
    for name in names:
        if library_id is not None and name != library_id:
            continue
        for release in _children(data, ("libraries", name), validate_library_version):
            if library_version is not None and release != library_version:
                continue
            if relevant is not None and (name, release) not in relevant:
                continue
            try:
                snapshot, payload, digest = _snapshot(data, name, release)
                if releases.get((name, release), digest) != digest:
                    continue
            except (AnalysisError, LibraryError, KeyError, OSError, ValueError, RecursionError):
                continue
            # This is a read-only directory, never a source of graph bindings.
            if original_catalog is not None and name == "operon-seed" and release in _MATRIX_RELEASES:
                index = payload.get("catalog/original.json", b"")
                if hashlib.sha256(index).hexdigest() == "385f5988d355104fd2fb549f6e76513dfe92fac505cf9e0ed8d3e1e2d830af44":
                    original_catalog.update(parse_manifest(index))
            if freezing:
                try:
                    library = {"name": name, "version": release}
                    packaged = library_files.snapshot_sources(payload, library, snapshot, requested)
                except (AssetError, KeyError, TypeError, ValueError, RecursionError):
                    raise AnalysisError("build_failed", "Invalid or non-portable operator asset sources") from None
            entries = {entry for _, entry, _ in snapshot}
            for metadata, entry, item in snapshot:
                key = _identity(metadata)
                if key in ambiguous or (requested is not None and key not in requested):
                    continue
                try:
                    source = collect(entry, payload, assets=metadata["assets"], other_entries=entries)
                except ValueError:
                    # Allow editing its graph, but never approve or publish an incomplete source.
                    incomplete.add(key)
                    source = SourceTree(entry, {entry: payload[entry].decode("utf-8")})
                companions = validation.companions(payload, entry)
                if key in selected:
                    previous, code = selected[key]
                    different = entry_text(source) != entry_text(code) if key in incomplete else source != code
                    if (different or canonical_json_bytes(metadata) != canonical_json_bytes(previous)
                            or selected.companions.get(key, {}) != companions
                            or (freezing and projections.get(key, {}) != packaged[key])):
                        ambiguous.add(key)
                        del selected[key]
                    continue
                selected[key] = metadata, source
                selected.companions[key] = companions
                titles[key] = item["title"]
                if entry_points is not None:
                    entry_points[key] = item["entry"]
                if freezing:
                    projections[key] = packaged[key]
    if building and incomplete and not ambiguous:
        key = min(incomplete)
        raise AnalysisError("build_failed",
                            f"{key} has incomplete or ambiguous library source")
    if freezing and not ambiguous and (requested is None or set(requested) <= selected.keys()):
        try:
            sources.update(library_files.combine_sources(selected, projections))
        except AssetError:
            raise AnalysisError("build_failed", "Conflicting operator asset sources") from None
    return selected, titles, ambiguous


def operator_rows(data, library, library_version, *, operator_id=None):
    """Use the graph catalog's verified snapshot for both operator list and show."""
    from . import analysis, form_info_help

    if library is not None:
        validate_library_name(library, "library")
    if library_version is not None:
        if library is None:
            raise LibraryError("library_name_invalid", "--library-version requires --library", "library")
        validate_library_version(library_version, "library_version")
    tables = analysis._catalog()
    entry_points = {}
    # Keep other verified versions of this library for the unavailable-version diagnostic.
    catalog, titles, conflicts = analysis._available(Path(data), tables, entry_points=entry_points,
                                                    library_id=library)
    if operator_id is not None:
        key = library, library_version, operator_id
        if key in conflicts:
            raise analysis._ambiguous(key)
        tables.check(key, catalog)
    if library_version is not None:
        available = {version for name, version, _ in catalog.keys() | conflicts if name == library}
        if library_version not in available:
            raise _unavailable(library, version=library_version, available=sorted(available))
    rows = []
    for key, pair in catalog.items():
        name, version, identifier = key
        if ((library is not None and name != library) or (library_version is not None and version != library_version)
                or (operator_id is not None and identifier != operator_id)):
            continue
        if (key == analysis._table_key(identifier) and identifier in tables.invalid
                and not analysis._supported(key, pair)):
            continue
        declaration, _ = pair
        row = {**operator_ref(key), "title": titles.get(key, identifier), "form_counts": form_counts(declaration),
               "entry": entry_points.get(key, "run"), "parameters": declaration["parameters"]}
        if operator_id is not None:
            row["declaration"] = declaration
            row.update(validation.details(catalog.companions.get(key, {})))
            info_help = form_info_help.description(key)
            if info_help and analysis._supported(key, pair):
                row["form_info"] = info_help
        rows.append(row)
    if operator_id is not None and not rows:
        available = sorted(k[2] for k in catalog if k[:2] == (library, library_version))
        raise LibraryError("library_not_installed", f"operator {operator_id!r} is not installed by library {library}",
                           "operator_id", {"available": available})
    return sorted(rows, key=lambda row: (row["library_id"], _parse_version(row["library_version"]), row["operator_id"]))
