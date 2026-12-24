"""Inspect installed bytes for a saved selection (docs/protocol/asset-library.md)."""

from __future__ import annotations

from collections import Counter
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


def _candidates(data, identifier):
    for directory in (plan.ASSET_PLAN_DIR, plan.PLAN_DIR):
        try:
            files._lstat(data / directory, None)
        except FileNotFoundError:
            continue
        with files._pinned_directory(data, (directory,)) as (folder, fd, _):
            for name in os.listdir(io_path(folder) if os.name == "nt" else fd):
                if not plan._PLAN_NAME.fullmatch(name):
                    continue
                suffix = name[:-5].rsplit("-", 1)[-1]
                if not identifier.startswith(suffix):
                    continue
                doc = plan.validate_plan(strict_loads(_read(folder / name, fd)))
                if doc["plan_id"] == identifier:
                    yield doc


def _selection(data, requested, access):
    try:
        matches = list(_candidates(data, requested["plan_id"]))
        if len(matches) > 1:
            raise ValueError
    except _READ_ERRORS:
        raise AnalysisError("asset_plan_invalid", "Cannot identify a single intact saved plan") from None
    if not matches or not access.allows(matches[0]):
        raise AnalysisError("asset_plan_not_found", "No saved asset plan with this ID is available") from None
    if reference(matches[0]) != requested:
        raise AnalysisError("asset_plan_changed", "Reload the saved plan before checking its assets")
    return matches[0]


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


def _indexed(store, entries, stamps):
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
                checks.append(integrity.verify_entry(store, entry, records, observe=observed.remember))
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
            checks = _indexed(store, entries, stamps)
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


def verify(data: Path, *, plan_id, content_sha256, authorize):
    """Read the current saved plan and local store only, without changing either."""
    if not all(isinstance(value, str) and _DIGEST.fullmatch(value) for value in (plan_id, content_sha256)):
        raise AnalysisError("invalid_argument", "Use the full saved plan ID and its current SHA-256")
    requested = {"plan_id": plan_id, "content_sha256": content_sha256}
    document = _selection(data, requested, authorize())
    store = AssetStore(data / "assets")
    entries = document["entries"]
    checks = _installed(store, document)
    rows = [_public(entry, check) for entry, check in zip(entries, checks, strict=True)]
    if _selection(data, requested, authorize()) != document:
        raise AnalysisError("asset_plan_changed", "Reload the saved plan before checking its assets")
    return {**requested, "entry_count": len(rows), "verified_count": sum(r["state"] == "verified" for r in rows),
            "entries": rows}
