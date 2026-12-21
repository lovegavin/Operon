"""Content-addressed asset store used by the root asset handlers.

This is intentionally separate from :mod:`operon.assets.store`, which is the
legacy materialised *resource* store for operator libraries.  The asset store
here is the portable ``asset-store/1`` document in ``$DATA/assets/store.json``
whose payload bytes live at ``$DATA/assets/blobs/<sha256>``.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping


SCHEMA = "asset-store/1"
_HEX = frozenset("0123456789abcdef")


class BlobStoreError(Exception):
    """A user-visible asset-store failure with a stable machine code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _root(data: str | Path) -> Path:
    return Path(data) / "assets"


def _store_path(data: str | Path) -> Path:
    return _root(data) / "store.json"


def _blob_path(data: str | Path, sha256: str) -> Path:
    return _root(data) / "blobs" / sha256


def _digest(value: Any) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(c not in _HEX for c in value):
        raise BlobStoreError("invalid_sha256", "sha256 must be 64 lowercase hexadecimal characters")
    return value


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _write_atomic(path: Path, document: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".store.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _load_store(data: str | Path) -> dict[str, Any]:
    path = _store_path(data)
    if not path.exists():
        return {"schema": SCHEMA, "assets": []}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BlobStoreError("asset_store_invalid", "assets/store.json cannot be read") from error
    if (
        not isinstance(document, dict)
        or document.get("schema") != SCHEMA
        or not isinstance(document.get("assets"), list)
        or any(not isinstance(row, dict) for row in document["assets"])
    ):
        raise BlobStoreError("asset_store_invalid", "assets/store.json has an invalid shape")
    return document


def _contains_digest(value: Any, sha256: str) -> bool:
    if isinstance(value, str):
        return value == sha256
    if isinstance(value, list):
        return any(_contains_digest(item, sha256) for item in value)
    if isinstance(value, dict):
        return any(_contains_digest(k, sha256) or _contains_digest(v, sha256) for k, v in value.items())
    return False


def referencing_files(data: str | Path, sha256: str) -> list[str]:
    """Return plan/capsule documents that still mention ``sha256``.

    Plans and capsules are JSON documents and small relative to asset bytes.
    Checking their parsed values (not a raw text search) avoids counting the
    store bookkeeping itself.  Missing directories simply have no references.
    """

    base = Path(data)
    roots = (base / "plans", base / "assets" / "asset-plans", base / "capsules")
    found: list[str] = []
    for directory in roots:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.json")):
            if not path.is_file():
                continue
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValueError):
                continue
            if _contains_digest(document, sha256):
                found.append(str(path))
    return found


def _public_record(data: str | Path, row: Mapping[str, Any]) -> dict[str, Any]:
    record = dict(row)
    sha256 = record.get("sha256")
    if isinstance(sha256, str):
        record["ref_count"] = len(referencing_files(data, sha256))
        record["blob_present"] = _blob_path(data, sha256).is_file()
    return record


def summary(data: str | Path) -> dict[str, Any]:
    document = _load_store(data)
    rows = document["assets"]
    blob_files = 0
    blobs_dir = _root(data) / "blobs"
    if blobs_dir.is_dir():
        blob_files = sum(1 for entry in blobs_dir.iterdir() if entry.is_file() and not entry.name.startswith("."))
    return {
        "schema": SCHEMA,
        "assets": len(rows),
        "blobs": blob_files,
        "bytes": sum(int(row.get("size") or 0) for row in rows),
        "store_root": str(_root(data)),
    }


def list_assets(data: str | Path) -> list[dict[str, Any]]:
    document = _load_store(data)
    return [_public_record(data, row) for row in document["assets"]]


def add_asset(data: str | Path, file: Any, media_type: Any = None) -> dict[str, Any]:
    if not isinstance(file, str) or not file.strip():
        raise BlobStoreError("invalid_plan", "plan.file must be a non-empty path string")
    if media_type is not None and (not isinstance(media_type, str) or not media_type.strip()):
        raise BlobStoreError("invalid_plan", "plan.media_type must be a non-empty string when given")
    try:
        source = Path(file).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise BlobStoreError("asset_source_missing", "asset source file does not exist: " + file) from error
    if not source.is_file():
        raise BlobStoreError("asset_source_not_file", "asset source must be a regular file: " + file)

    document = _load_store(data)
    blobs = _root(data) / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".incoming.", dir=blobs)
    digest = hashlib.sha256()
    size = 0
    try:
        with source.open("rb") as reader, os.fdopen(descriptor, "wb") as writer:
            for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        sha256 = digest.hexdigest()
        target = _blob_path(data, sha256)
        existing = next((row for row in document["assets"] if row.get("sha256") == sha256), None)
        if target.exists():
            if not target.is_file() or target.stat().st_size != size or _sha256_file(target) != sha256:
                raise BlobStoreError("asset_store_corrupt", "existing blob does not match its digest: " + sha256)
            os.unlink(temporary)
            temporary = ""
            record = dict(existing) if existing else {
                "sha256": sha256,
                "size": size,
                "media_type": media_type.strip() if isinstance(media_type, str) and media_type.strip() else (mimetypes.guess_type(source.name)[0] or "application/octet-stream"),
                "added_at": _now(),
                "origin_note": str(source),
                "ref_count": 0,
            }
            if existing is None:
                document["assets"].append(record)
                document["assets"].sort(key=lambda row: str(row.get("sha256", "")))
                _write_atomic(_store_path(data), document)
            return _public_record(data, record)
        os.replace(temporary, target)
        temporary = ""
        record = existing or {
            "sha256": sha256,
            "size": size,
            "media_type": media_type.strip() if isinstance(media_type, str) and media_type.strip() else (mimetypes.guess_type(source.name)[0] or "application/octet-stream"),
            "added_at": _now(),
            "origin_note": str(source),
            "ref_count": 0,
        }
        if existing is None:
            document["assets"].append(record)
            document["assets"].sort(key=lambda row: str(row.get("sha256", "")))
        _write_atomic(_store_path(data), document)
        return _public_record(data, record)
    finally:
        if temporary:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def remove_asset(data: str | Path, sha256: Any, force: Any = False) -> dict[str, Any]:
    digest = _digest(sha256)
    if not isinstance(force, bool):
        raise BlobStoreError("invalid_plan", "plan.force must be a boolean")
    document = _load_store(data)
    matches = [row for row in document["assets"] if row.get("sha256") == digest]
    if not matches:
        raise BlobStoreError("asset_not_found", "asset is not in the store: " + digest)
    references = referencing_files(data, digest)
    if references and not force:
        raise BlobStoreError(
            "asset_in_use",
            "asset is still referenced by " + str(len(references)) + " plan/capsule document(s); use force to remove it",
        )
    blob = _blob_path(data, digest)
    removed_blob = False
    try:
        blob.unlink()
        removed_blob = True
    except FileNotFoundError:
        pass
    document["assets"] = [row for row in document["assets"] if row.get("sha256") != digest]
    _write_atomic(_store_path(data), document)
    return {
        "sha256": digest,
        "removed": True,
        "removed_blob": removed_blob,
        "forced": bool(force),
        "references_at_removal": references,
    }
