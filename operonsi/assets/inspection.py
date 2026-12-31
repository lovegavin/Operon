"""Inspect installed bytes for an exact selection (docs/protocol/asset-library.md)."""

from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import re

from .. import analysis_files as files
from ..analysis import AnalysisError
from ..bytecode import io_path
from . import blob_store, integrity, local_files, plan
from .errors import AssetError
from .manifest import strict_loads
from .store import AssetStore

_DIGEST = re.compile("[a-f0-9]{64}")
_READ_ERRORS = (OSError, RuntimeError, TypeError, ValueError, KeyError, AttributeError, OverflowError,
                AssetError, AnalysisError, blob_store.BlobStoreError)


def reference(document):
    identifier = document["plan_id"]
    return {"plan_id": identifier, "content_sha256": document.get("content_sha256") or identifier}


def _read(path, parent):
    before = files._lstat(path, parent)
    if not files._regular(before):
        raise ValueError
    with os.fdopen(files._open(path, parent, folder=False), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not files._regular(opened) or not os.path.samestat(before, opened):
            raise ValueError
        raw = stream.read()
        after = os.fstat(stream.fileno())
        current = files._lstat(path, parent)
        if (not files._regular(current) or not os.path.samestat(opened, current)
                or len(raw) != opened.st_size or len(raw) != after.st_size
                or opened.st_mtime_ns != after.st_mtime_ns or opened.st_ctime_ns != after.st_ctime_ns):
            raise ValueError
    return raw


def _same_publication(previous, path, doc):
    # Standalone, unowned plans can be published under distinct origin names.
    other_path, other = previous
    return (path.parent == other_path.parent and path.name != other_path.name
            and "created_by" not in doc and "files" not in doc.get("source", {})
            and all(p.get("origin") and filename == plan._published_name(p, p["origin"])
                    for filename, p in ((path.name, doc), (other_path.name, other)))
            and {**doc, "origin": None} == {**other, "origin": None})


def _scan(data, identifier=None, *, group_publications=False):
    """Use the same pinned files for lookup, listing and saved-plan edits."""
    candidates = {}
    uncertain = set()
    data = Path(data)
    for directory in (Path("root-workspace") / "asset-plans",):
        try:
            files._lstat(data / directory, None)
        except FileNotFoundError:
            continue
        with files._pinned_directory(data, directory.parts) as (folder, fd, _):
            for name in sorted(os.listdir(io_path(folder) if os.name == "nt" else fd)):
                if plan._RESOLVED_PLAN_NAME.fullmatch(name):
                    prefix = name[:-5]
                elif plan._PLAN_NAME.fullmatch(name):
                    prefix = name[:-5].rsplit("-", 1)[-1]
                else:
                    continue
                if identifier is not None and not identifier.startswith(prefix):
                    continue
                path = folder / name
                try:
                    from .managed import check_record

                    raw = _read(path, fd)
                    doc = plan.validate_plan(strict_loads(raw))
                    check_record(data, path, doc, raw)
                    # Metadata excluded from the digest must also survive a JSON response.
                    json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    key = doc["plan_id"]
                    if not key.startswith(prefix):
                        raise ValueError
                except _READ_ERRORS:
                    uncertain.add(prefix)
                    continue
                if key in candidates:
                    if group_publications and _same_publication(candidates[key], path, doc):
                        continue
                    uncertain.add(key)
                if identifier is None or identifier == key:
                    candidates[key] = path, doc
    # A damaged file with a matching short name could hold the same selection.
    widths = {len(prefix) for prefix in uncertain}
    for key in list(candidates):
        if any(key[:n] in uncertain for n in widths):
            del candidates[key]
    return candidates, bool(uncertain)


def saved_records(data, *, group_publications=False):
    try:
        return _scan(data, group_publications=group_publications)
    except _READ_ERRORS:
        return {}, True


def saved_inventory(data, *, group_publications=False):
    """Return intact, unambiguous plans and a flag without revealing damaged records."""
    records, incomplete = saved_records(data, group_publications=group_publications)
    items = sorted((doc for _, doc in records.values()), key=lambda doc: (doc["created_at"], doc["plan_id"]))
    return items, incomplete


def saved_match(data, identifier):
    if (not isinstance(identifier, str) or
            not (_DIGEST.fullmatch(identifier) or re.fullmatch("asp1_[a-f0-9]{32}", identifier))):
        return None
    try:
        records, incomplete = _scan(data, identifier)
        if not incomplete:
            return records.get(identifier)
    except _READ_ERRORS:
        pass
    raise AssetError("asset_plan_invalid", "Cannot identify a single intact saved plan")


def _selection(data, requested, access):
    try:
        match = saved_match(data, requested["plan_id"])
    except AssetError:
        raise AnalysisError("asset_plan_invalid", "Cannot identify a single intact saved plan") from None
    if not match or not access.allows(match[1]):
        raise AnalysisError("asset_plan_not_found", "No saved asset plan with this ID is available") from None
    document = match[1]
    if plan.historical_record(document):
        raise AnalysisError("asset_plan_read_only", "Extract a new plan from the library or capsule")
    if reference(document) != requested:
        raise AnalysisError("asset_plan_changed", "Reload the saved plan before checking its assets")
    return document


def _stamp(path):
    try:
        stat = io_path(path).lstat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class _Observed(dict):
    def remember(self, path):
        self[path] = _stamp(path)

    def unchanged(self):
        try:
            return all(_stamp(path) == before for path, before in self.items())
        except OSError:
            return False


def _indexed(store, entries, stamps, *, file_set):
    try:
        with files._pinned_directory(store.root.parent, (store.root.name,)) as (_, fd, _):
            raw = _read(store.index_file, fd)
        records = store.index.decode(raw)["entries"]
    except FileNotFoundError:
        records = {}
    except _READ_ERRORS:
        return [None] * len(entries)
    owners = Counter(os.path.normcase(os.path.abspath(r["path"])) for r in records.values()
                     if isinstance(r.get("path"), str))
    checks = []
    for entry, observed in zip(entries, stamps, strict=True):
        try:
            path = store.entry_path(entry)
            if owners[os.path.normcase(os.path.abspath(path))] > 1:
                checks.append({"state": plan.STATUS_MISMATCH})
            else:
                checks.append(integrity.verify_entry(store, entry, records, observe=observed.remember,
                                                     file_set=file_set))
        except _READ_ERRORS:
            checks.append(None)
    return checks


def _installed(store, document):
    entries = document["entries"]
    if not entries:
        return []
    stamps = [_Observed() for _ in entries]
    initial = _Observed()
    try:
        store._check_directory(store.root)
        if "files" in document["source"]:
            blob_store._check_paths(store.root.parent)
            initial.remember(blob_store._store_path(store.root.parent))
            for entry, observed in zip(entries, stamps, strict=True):
                observed.remember(blob_store._blob_path(store.root.parent, entry["sha256"]))
            checks = local_files.verify_selection(store.root, document, measure=True)
        else:
            initial.remember(store.index_file)
            checks = _indexed(store, entries, stamps, file_set=document["source"]["type"] == "library")
    except _READ_ERRORS:
        return [None] * len(entries)
    # Recheck the registry and observed file identities after the last hash.
    # This is a point-in-time report. It never substitutes for supply during a run.
    if not initial.unchanged():
        return [None] * len(entries)
    return [check if paths.unchanged() else {"state": plan.STATUS_STALE}
            for paths, check in zip(stamps, checks, strict=True)]


def _public(entry, check):
    row = {key: entry[key] for key in ("kind", "id", "version", "platform")}
    if not check:
        return {**row, "state": "unavailable"}
    if check["state"] == plan.STATUS_READY:
        measured = check["observed"].copy()
        state = "verified" if measured.pop("pinned") else "unconfirmed"
        return {**row, **measured, "state": state}
    state = {plan.STATUS_MISSING: "missing", plan.STATUS_MISMATCH: "mismatch"}.get(check["state"])
    if not state:
        unavailable = check.get("unreadable") or check.get("reason") in {"asset_store_invalid", "asset_unavailable"}
        state = "unavailable" if unavailable else "changed"
    return {**row, "state": state}


def _measure(data, document):
    checks = _installed(AssetStore(data / "assets"), document)
    rows = [_public(entry, check) for entry, check in zip(document["entries"], checks, strict=True)]
    return {"entry_count": len(rows), "verified_count": sum(r["state"] == "verified" for r in rows),
            "entries": rows}


def verify_library(data: Path, *, library, version, digest):
    """Check the complete release in memory. Never publish, acquire, or edit a plan."""
    from ..analysis import _TABLE_VERSION, _table_assets
    from ..libraries.installer import resolve_library
    from ..libraries.manifest import LibraryError
    from . import library_files

    standalone = library == "tables" and version == _TABLE_VERSION and digest is None
    if not (isinstance(library, str) and library and isinstance(version, str) and version and
            (standalone or isinstance(digest, str) and _DIGEST.fullmatch(digest))):
        raise AssetError("invalid_argument", "Choose an installed library release")

    def selection():
        if standalone:
            operators = _table_assets(data)
            return library_files.standalone_selection(operators, None)
        release = resolve_library(data, library, version=version)
        if release["digest"] != digest:
            raise AssetError("library_digest_mismatch", "Reload the installed libraries")
        return library_files.installed_selection(data, library, version, None, None)

    try:
        document = selection()
        result = _measure(data, document)
        if standalone:
            unchanged = selection()["source"] == document["source"]
        else:
            current = resolve_library(data, library, version=version)
            unchanged = current["digest"] == digest
        if not unchanged:
            raise AssetError("library_digest_mismatch", "Reload the installed libraries")
    except (LibraryError, AnalysisError, OSError, KeyError, ValueError) as error:
        raise AssetError("library_unavailable", "Cannot verify the selected library") from error
    return {"library": library, "version": version, "digest": digest,
            "operator_count": len(document["operators"]), **result}


def verify(data: Path, *, plan_id, content_sha256, authorize):
    """Read the current saved plan and local store only, without changing either."""
    if not all(isinstance(value, str) and _DIGEST.fullmatch(value) for value in (plan_id, content_sha256)):
        raise AnalysisError("invalid_argument", "Use the full saved plan ID and its current SHA-256")
    requested = {"plan_id": plan_id, "content_sha256": content_sha256}
    document = _selection(data, requested, authorize())
    report = _measure(data, document)
    if _selection(data, requested, authorize()) != document:
        raise AnalysisError("asset_plan_changed", "Reload the saved plan before checking its assets")
    return {**requested, **report}
