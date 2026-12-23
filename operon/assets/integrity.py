"""Verify installed artifacts per docs/protocol/asset-library.md."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from .errors import AssetError
from .materialize import _file_sha256, tree_sha256
from .plan import STATUS_MISMATCH, STATUS_MISSING, STATUS_READY, STATUS_STALE
from .store import AssetStore


def _source_matches(entry, digest, size):
    if entry.get("sha256") and entry["sha256"] != digest:
        return False
    if entry.get("size") and entry["size"] != size:
        return False
    sources = entry.get("sources") or entry.get("urls") or ()
    return not sources or any(
        source.get("sha256") in (None, digest) and source.get("size") in (None, 0, size)
        for source in sources
    )


def _check_bytes(path, entry, record):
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
    if path.is_file():
        if (entry.get("unpack", "none") != "none" or record.get("layout") == "files"
                or record.get("actual_mode") == "materialize"):
            return STATUS_MISMATCH, "expected a directory"
        actual = _file_sha256(path)
        if actual != digest or path.stat().st_size != size:
            return STATUS_STALE, "file digest or size changed"
    elif path.is_dir():
        if not record.get("tree_sha256"):
            return STATUS_MISMATCH, "missing installed tree digest"
        actual = tree_sha256(path)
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
            from .install import _file_set_sources

            groups = _file_set_sources(entry)
            if (set(groups) != {p.name for p in path.iterdir()} or record["sha256"] != actual
                    or sum(p.stat().st_size for p in path.iterdir()) != size):
                return STATUS_MISMATCH, "file set layout differs from the plan"
            for name, alternatives in groups.items():
                member = path / name
                if (not member.is_file() or not _source_matches(
                        {"sources": alternatives}, _file_sha256(member), member.stat().st_size)):
                    return STATUS_MISMATCH, "installed file differs from the plan"
            if entry.get("size") and entry["size"] != size:
                return STATUS_MISMATCH, "file set size differs from the plan"
            if entry.get("sha256") and entry["sha256"] != actual:
                return STATUS_MISMATCH, "installed file set differs from the plan"
        elif (unpack != "none" or actual != digest
              or sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) != size):
            return STATUS_MISMATCH, "unverified directory layout"
    else:
        return STATUS_STALE, "no readable artifact"
    if record.get("content_sha256", actual) != actual:
        return STATUS_STALE, "installed content changed"
    return STATUS_READY, ""


def verify_entry(store: AssetStore, entry: Mapping[str, Any], records=None) -> dict[str, Any]:
    """Look up the exact selector, then verify only its own store location."""
    path = store.entry_path(entry)
    selector = (entry["kind"], entry["id"], entry["version"], entry.get("platform", "any"))
    if records is None:
        records = store.load_index()["entries"]
    record = records.get(":".join(selector))
    if record is None:
        state, reason = STATUS_MISSING, "not registered in this store"
    elif (not isinstance(record, Mapping)
          or tuple(record.get(k) for k in ("kind", "id", "version", "platform")) != selector
          or not isinstance(record.get("path"), str)
          or os.path.abspath(record["path"]) != os.path.abspath(path)):
        state, reason = STATUS_MISMATCH, "index selector or path differs from the store layout"
    else:
        try:
            state, reason = _check_bytes(path, entry, record)
        except (OSError, RuntimeError, ValueError, TypeError, AssetError):
            state, reason = STATUS_STALE, "cannot verify installed bytes"
    result = {"id": entry["id"], "state": state, "path": str(path)}
    if reason:
        result["reason"] = reason
    else:
        result["content_sha256"] = record.get("tree_sha256") if path.is_dir() else record["sha256"]
    return result
