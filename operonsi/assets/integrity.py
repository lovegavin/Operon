"""Verify installed artifacts per docs/protocol/asset-library.md."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from .errors import AssetError
from .materialize import _file_sha256, _measure_file, measure_tree
from .plan import STATUS_MISMATCH, STATUS_MISSING, STATUS_READY, STATUS_STALE
from .sources import declared_size, entry_sources, file_groups
from .store import AssetStore


def _source_matches(entry, digest, size):
    if entry.get("sha256") and entry["sha256"] != digest:
        return False
    if declared_size(entry) not in (None, size):
        return False
    sources = entry_sources(entry)
    return not sources or any(
        source.get("sha256") in (None, digest) and source.get("size") in (None, size)
        for source in sources
    )


def _declared(entry, digest, size):
    if entry.get("sha256") == digest:
        return True
    sources = entry_sources(entry)
    return any(source.get("sha256") == digest and source.get("size") in (None, size)
               for source in sources)


def _check_bytes(path, entry, record, observed, observe):
    digest = record.get("sha256")
    size = record.get("size")
    if (not isinstance(digest, str) or len(digest) != 64 or not set(digest) <= set("0123456789abcdef")
            or type(size) is not int or size < 0):
        return STATUS_MISMATCH, "incomplete asset index record"
    if record.get("layout") != "files" and not _source_matches(entry, digest, size):
        return STATUS_MISMATCH, "store record does not match the plan entry"
    if not path.exists():
        return STATUS_STALE, "indexed path is gone"
    if path.is_symlink():
        origin = record.get("link_target")
        if record.get("actual_mode") != "symlink" or not origin or path.resolve() != Path(origin).resolve():
            return STATUS_STALE, "asset link changed"
    if observe is not None:
        observe(path)
        if path.is_symlink():
            observe(path.resolve())
    pinned = _declared(entry, digest, size)
    if path.is_file():
        if (entry.get("unpack", "none") != "none" or record.get("layout") == "files"
                or record.get("actual_mode") == "materialize"):
            return STATUS_MISMATCH, "expected a directory"
        actual, length = _measure_file(path)
        form = "file"
        if actual != digest or length != size or path.stat().st_size != size:
            return STATUS_STALE, "file digest or size changed"
    elif path.is_dir():
        if not record.get("tree_sha256"):
            return STATUS_MISMATCH, "missing installed tree digest"
        actual, length = measure_tree(path, observe=observe)
        form = "tree"
        if actual != record["tree_sha256"]:
            return STATUS_STALE, "tree digest changed"
        unpack = entry.get("unpack", "none")
        if record.get("actual_mode") == "materialize":
            if record.get("unpack") != unpack:
                return STATUS_MISMATCH, "materialized layout differs from the plan"
            if unpack == "none":
                name = entry.get("filename") or f"{entry['id']}-{entry['version']}.bin"
                raw = path / name
                if (not raw.is_file() or not raw.resolve().is_relative_to(path.resolve())
                        or raw.stat().st_size != size or _file_sha256(raw) != digest):
                    return STATUS_STALE, "materialized file changed"
        elif record.get("layout") == "files":
            groups = file_groups(entry)
            if (set(groups) != {p.name for p in path.iterdir()} or record["sha256"] != actual
                    or length != size):
                return STATUS_MISMATCH, "file set layout differs from the plan"
            members_pinned = bool(groups)
            for name, alternatives in groups.items():
                member = path / name
                if not member.is_file():
                    return STATUS_MISMATCH, "installed file differs from the plan"
                member_hash, member_size = _measure_file(member)
                selection = {"sources": alternatives}
                if not _source_matches(selection, member_hash, member_size):
                    return STATUS_MISMATCH, "installed file differs from the plan"
                members_pinned &= _declared(selection, member_hash, member_size)
            pinned = entry.get("sha256") == actual or members_pinned
            if declared_size(entry) not in (None, size):
                return STATUS_MISMATCH, "file set size differs from the plan"
            if entry.get("sha256") and entry["sha256"] != actual:
                return STATUS_MISMATCH, "installed file set differs from the plan"
        elif unpack != "none" or actual != digest or length != size:
            return STATUS_MISMATCH, "unverified directory layout"
    else:
        return STATUS_STALE, "no readable artifact"
    if record.get("content_sha256", actual) != actual:
        return STATUS_STALE, "installed content changed"
    observed.update(artifact_type=form, sha256=actual, bytes=length, pinned=pinned)
    if record.get("actual_mode") == "materialize":
        observed.update(recorded_source_bytes=size, recorded_source_sha256=digest)
    return STATUS_READY, ""


def verify_entry(store: AssetStore, entry: Mapping[str, Any], records=None, *, observe=None,
                 file_set=False) -> dict[str, Any]:
    """Look up the exact selector, then verify only its own store location."""
    observed = {}
    path = store.entry_path(entry)
    selector = (entry["kind"], entry["id"], entry["version"], entry.get("platform", "any"))
    if records is None:
        records = store.load_index()["entries"]
    record = records.get(":".join(selector))
    unreadable = False
    if record is None:
        state, reason = STATUS_MISSING, "not registered in this store"
    elif (not isinstance(record, Mapping)
          or tuple(record.get(k) for k in ("kind", "id", "version", "platform")) != selector
          or not isinstance(record.get("path"), str)
          or os.path.abspath(record["path"]) != os.path.abspath(path)):
        state, reason = STATUS_MISMATCH, "index selector or path differs from the store layout"
    else:
        try:
            if file_set and record.get("layout") != "files" and len(file_groups(entry)) > 1:
                state, reason = STATUS_MISMATCH, "expected the complete file set"
            else:
                state, reason = _check_bytes(path, entry, record, observed, observe)
        except (OSError, RuntimeError, ValueError, TypeError, AssetError):
            state, reason = STATUS_STALE, "cannot verify installed bytes"
            unreadable = True
    result = {"id": entry["id"], "state": state, "path": str(path)}
    if reason:
        result["reason"] = reason
        if unreadable and observe is not None:
            result["unreadable"] = True
    else:
        result["content_sha256"] = observed["sha256"]
        if observe is not None:
            result["observed"] = observed
    return result
