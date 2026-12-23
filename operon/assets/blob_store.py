"""Content-addressed asset store used by the root asset handlers.

This is intentionally separate from :mod:`operon.assets.store`, which is the
legacy materialised *resource* store for operator libraries.  The asset store
here is the portable ``asset-store/1`` document in ``$DATA/assets/store.json``
whose payload bytes live at ``$DATA/assets/blobs/<sha256>``.
"""

from __future__ import annotations

import errno
import hashlib
import json
import mimetypes
import os
import stat
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Mapping

from .errors import AssetError
from .manifest import strict_loads
from .plan import _exclusive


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


def _check_paths(data: str | Path) -> None:
    root = _root(data)
    # During concurrent first imports, Windows can retain an extended path prefix
    # when a missing parent appears between resolve() calls. Inspect each entry directly.
    for path in (root, root / "store.json", root / "blobs", root / ".assets.lock"):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise BlobStoreError("asset_store_invalid", "cannot check local asset paths") from exc
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise BlobStoreError("asset_store_invalid", "unexpected link in local asset library")


def _load_store(data: str | Path) -> dict[str, Any]:
    _check_paths(data)
    path = _store_path(data)
    if not path.exists():
        return {"schema": SCHEMA, "assets": []}
    try:
        document = strict_loads(path.read_bytes())
    except (AssetError, OSError, ValueError, RecursionError) as error:
        raise BlobStoreError("asset_store_invalid", "assets/store.json cannot be read") from error
    if (
        not isinstance(document, dict)
        or document.get("schema") != SCHEMA
        or not isinstance(document.get("assets"), list)
        or any(not isinstance(row, dict) for row in document["assets"])
    ):
        raise BlobStoreError("asset_store_invalid", "assets/store.json has an invalid shape")
    seen = set()
    for row in document["assets"]:
        sha = _digest(row.get("sha256"))
        if (sha in seen or type(row.get("size")) is not int or row["size"] < 0
                or not isinstance(row.get("media_type"), str) or not row["media_type"].strip()):
            raise BlobStoreError("asset_store_invalid", "invalid or duplicate asset registration")
        seen.add(sha)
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
    for root in ("analysis", "incoming"):
        for path in sorted((base / root).glob("*/capsules/cap_*/plan.json")):
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                files = json.loads(path.read_bytes())["files"]
                # Only frozen declarations refer to assets. Raw inputs may contain arbitrary text.
                if isinstance(files, dict) and any(
                    _contains_digest(json.loads(text).get("assets"), sha256)
                    for name, text in files.items()
                    if name.startswith("operators/") and name.endswith("/operator.json")
                ):
                    found.append(str(path))
            except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
                continue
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


def check_selector(selector: Mapping[str, Any], size: int, media_type: str) -> None:
    if (size < selector.get("min_bytes", 0) or size > selector.get("max_bytes", size)
            or selector.get("media_type", media_type) != media_type):
        raise BlobStoreError("asset_mismatch", "file does not match the size or media type requirement")


def supply(data: str | Path, selector: Mapping[str, Any], writer: BinaryIO | None) -> int:
    """Verify exactly the bytes supplied to the root, per docs/protocol/asset-library.md."""
    sha = _digest(selector["sha256"])
    try:
        doc = _load_store(data)
        record = next((row for row in doc["assets"] if row["sha256"] == sha), None)
        if record is None:
            raise BlobStoreError("asset_not_found", "asset is not registered: " + sha)
        check_selector(selector, record["size"], record["media_type"])
        blob = _blob_path(data, sha)
        if blob.is_symlink() or not blob.is_file() or blob.stat().st_size != record["size"]:
            raise BlobStoreError("asset_store_corrupt", "missing or invalid asset: " + sha)
        digest = hashlib.sha256()
        size = 0
        with blob.open("rb") as reader:
            for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                size += len(chunk)
                if size > record["size"]:
                    raise BlobStoreError("asset_store_corrupt", "asset size changed: " + sha)
                digest.update(chunk)
                if writer is not None and writer.write(chunk) != len(chunk):
                    raise BlobStoreError("asset_unavailable", "incomplete asset write: " + sha)
        if size != record["size"] or digest.hexdigest() != sha:
            raise BlobStoreError("asset_store_corrupt", "asset digest mismatch: " + sha)
        return size
    except (OSError, RuntimeError) as exc:
        raise BlobStoreError("asset_unavailable", "cannot supply local asset: " + sha) from exc


@dataclass(frozen=True)
class _Incoming:
    source: Path
    media_type: str
    sha: str
    size: int
    temporary: Path | None = None


_SAME_VOLUME = "Choose a source on the same volume as the asset library"


def _storage_error(exc: OSError) -> BlobStoreError:
    if exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)) or getattr(exc, "winerror", None) in (39, 112):
        return BlobStoreError("asset_disk_full", "Free space in the asset library and retry")
    if exc.errno == errno.EXDEV or getattr(exc, "winerror", None) == 17:
        return BlobStoreError("asset_link_unavailable", _SAME_VOLUME)
    return BlobStoreError("asset_link_unavailable", "Cannot register the selected file in the asset library")


def _check_link(source: Path, target: Path) -> None:
    if target.is_symlink() or source.is_symlink():
        raise BlobStoreError("asset_store_corrupt", "unexpected link in the blob store")
    if target.exists():
        if not target.is_file() or not target.samefile(source):
            raise BlobStoreError("asset_link_mismatch", "Existing blob is not linked to the selected file")
        return
    parent = target.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    if source.stat().st_dev != parent.stat().st_dev:
        raise BlobStoreError("asset_link_unavailable", _SAME_VOLUME)


def _register(data: str | Path, items: list[_Incoming]) -> tuple[dict, set[str]]:
    """Publish all new digests together. An unsuccessful batch owns only its new paths."""
    if not items:
        return {}, set()
    _check_paths(data)
    with _exclusive(_root(data)):
        document = _load_store(data)
        records = {row["sha256"]: row for row in document["assets"]}
        additions = set()
        created = []
        try:
            for item in items:
                sha = _digest(item.sha)
                existing = records.get(sha)
                if existing and (existing["size"] != item.size or
                                 (item.temporary is None and existing["media_type"] != item.media_type)):
                    raise BlobStoreError("asset_mismatch", "existing registration disagrees with source")
                target = _blob_path(data, sha)
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists() and not target.is_symlink():
                    if item.temporary is None:
                        os.link(item.source, target)
                    else:
                        os.replace(item.temporary, target)
                    created.append(target)
                if (target.is_symlink() or not target.is_file() or target.stat().st_size != item.size
                        or _sha256_file(target) != sha):
                    raise BlobStoreError("asset_store_corrupt", "blob does not match its digest: " + sha)
                if existing is not None:
                    continue
                if item.temporary is None:
                    _check_link(item.source, target)
                records[sha] = {"sha256": sha, "size": item.size, "media_type": item.media_type,
                                "added_at": _now(), "origin_note": str(item.source), "ref_count": 0}
                additions.add(sha)
            if additions:
                document["assets"] = [records[key] for key in sorted(records)]
                _write_atomic(_store_path(data), document)
        except Exception:
            for path in reversed(created):
                path.unlink(missing_ok=True)
            raise
        return records, additions


def link_assets(data: str | Path, entries: list[dict], *, dry_run: bool = False) -> set[str]:
    """Return the digests newly registered by this writer, excluding concurrent installs."""
    items = [_Incoming(Path(row["path"]), row["media_type"], _digest(row["sha256"]), row["size"])
             for row in entries]
    try:
        if dry_run:
            existing = {row["sha256"] for row in _load_store(data)["assets"]}
            for item in items:
                if item.sha not in existing:
                    _check_link(item.source, _blob_path(data, item.sha))
            return set()
        return _register(data, items)[1]
    except OSError as exc:
        raise _storage_error(exc) from exc


def link_asset(data: str | Path, source: Path, media_type: str, sha256: str, size: int) -> None:
    """Hardlink one approved plan entry into the same library as local imports."""
    link_assets(data, [{"path": source, "media_type": media_type, "sha256": sha256, "size": size}])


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

    _check_paths(data)
    blobs = _root(data) / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".incoming.", dir=blobs)
    digest = hashlib.sha256()
    size = 0
    try:
        with os.fdopen(descriptor, "wb") as writer, source.open("rb") as reader:
            for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        media = media_type.strip() if media_type else mimetypes.guess_type(source.name)[0]
        item = _Incoming(source, media or "application/octet-stream", digest.hexdigest(), size, Path(temporary))
        records, _ = _register(data, [item])
        return _public_record(data, records[item.sha])
    finally:
        Path(temporary).unlink(missing_ok=True)


def remove_asset(data: str | Path, sha256: Any, force: Any = False) -> dict[str, Any]:
    digest = _digest(sha256)
    if not isinstance(force, bool):
        raise BlobStoreError("invalid_plan", "plan.force must be a boolean")
    _check_paths(data)
    with _exclusive(_root(data)):
        return _remove_asset(data, digest, force)


def _remove_asset(data: str | Path, digest: str, force: bool) -> dict[str, Any]:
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
