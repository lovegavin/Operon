"""Content-addressed asset store used by the root asset handlers.

This is intentionally separate from :mod:`operonsi.assets.store`, which is the
legacy materialised *resource* store for operator libraries.  The asset store
here is the portable ``asset-store/1`` document in ``$DATA/assets/store.json``
whose payload bytes live at ``$DATA/assets/blobs/<sha256>``.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import stat
import tempfile
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Mapping

from .errors import AssetError
from .manifest import strict_loads
from .media import guess_media_type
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


def _load_store(data: str | Path, *, for_update=False) -> dict[str, Any]:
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
    if "_removing" in document:
        # Removal takes effect at unlink. A stopped writer never authorizes a
        # second unlink, even when the same file is installed again.
        removing = document.pop("_removing")
        if not isinstance(removing, str) or removing not in seen:
            raise BlobStoreError("asset_store_invalid", "invalid pending asset removal")
        try:
            _blob_path(data, removing).lstat()
        except FileNotFoundError:
            document["assets"] = [row for row in document["assets"] if row["sha256"] != removing]
        except OSError as exc:
            raise BlobStoreError("asset_unavailable", "cannot check pending asset removal") from exc
        if for_update:
            # Only the next locked writer may compact the resolved record.
            _write_atomic(path, document)
    return document


def _referenced(value, digests):
    if isinstance(value, dict):
        digest = value.get("sha256")
        if isinstance(digest, str) and digest in digests:
            yield digest
        value = value.values()
    elif not isinstance(value, list):
        return
    for item in value:
        yield from _referenced(item, digests)


def _reference_index(data, digests):
    """Count each referencing document once, independent of the number of file selectors."""
    from .. import analysis_files as files
    from ..capsules import frozen
    from ..bytecode import io_path
    from . import inspection, plan

    data = Path(data)
    references = {digest: set() for digest in digests}
    if not references:
        return {}, False

    def remember(path, value):
        for digest in _referenced(value, references):
            references[digest].add(str(path))

    records, incomplete = inspection.saved_records(data)
    for path, document in records.values():
        remember(path, document["entries"])

    def children(parts):
        try:
            with files._pinned_directory(data, parts) as (folder, fd, _):
                return sorted(os.listdir(io_path(folder) if os.name == "nt" else fd))
        except FileNotFoundError:
            return []

    def read(path):
        with files._pinned_directory(data, path.parent.relative_to(data).parts) as (_, fd, _):
            return strict_loads(inspection._read(path, fd))

    def legacy(parts):
        nonlocal incomplete
        for name in children(parts):
            path = data.joinpath(*parts, name)
            try:
                info = files._lstat(path, None)
                if not files._plain(info):
                    raise ValueError
                if stat.S_ISDIR(info.st_mode):
                    legacy((*parts, name))
                elif name.endswith(".json"):
                    if parts == (plan.PLAN_DIR,) and (plan._PLAN_NAME.fullmatch(name)
                                                     or plan._RESOLVED_PLAN_NAME.fullmatch(name)):
                        continue  # Already read and checked in the saved inventory.
                    remember(path, read(path))
            except inspection._READ_ERRORS:
                incomplete = True

    for directory in ((plan.PLAN_DIR,), ("assets", plan.ASSET_PLAN_DIR), ("capsules",)):
        try:
            legacy(directory)
        except inspection._READ_ERRORS:
            incomplete = True
    for root in ("analysis", "incoming"):
        try:
            for account in children((root,)):
                for name in children((root, account, "capsules")):
                    if not name.startswith("cap_"):
                        continue
                    path = data / root / account / "capsules" / name / "plan.json"
                    try:
                        document = read(path)
                        if document["capsule_id"] != name:
                            raise ValueError
                        # Only frozen operator requirements count, never raw inputs or run outputs.
                        for declaration in frozen.asset_declarations(document):
                            remember(path, declaration)
                    except inspection._READ_ERRORS:
                        incomplete = True
        except inspection._READ_ERRORS:
            incomplete = True
    return {digest: sorted(paths) for digest, paths in references.items()}, incomplete


def _unknown_references():
    return BlobStoreError("asset_references_incomplete", "Cannot confirm all references. Check saved plans and capsules.")


def referencing_files(data: str | Path, sha256: str) -> list[str]:
    references, incomplete = _reference_index(data, [sha256])
    if incomplete:
        raise _unknown_references()
    return references[sha256]


def _public_record(data, row, references, incomplete):
    # Reference counts are a live observation, never trusted registration fields.
    record = {key: value for key, value in row.items() if key not in ("ref_count", "references_incomplete")}
    digest = record["sha256"]
    if references is not None:
        record["ref_count"] = None if incomplete else len(references[digest])
        if incomplete:
            record["references_incomplete"] = True
    record["blob_present"] = _blob_path(data, digest).is_file()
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


def list_assets(data: str | Path, *, include_references=True) -> list[dict[str, Any]]:
    rows = _load_store(data)["assets"]
    references, incomplete = None, False
    if include_references:
        references, incomplete = _reference_index(data, (row["sha256"] for row in rows))
    return [_public_record(data, row, references, incomplete) for row in rows]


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


def _check_link(source: Path, target: Path, parent_fd=None) -> None:
    from .. import analysis_files as files

    info = files._lstat(source, parent_fd)
    if target.is_symlink() or not files._plain(info) or not stat.S_ISREG(info.st_mode):
        raise BlobStoreError("asset_store_corrupt", "unexpected link in the blob store")
    if target.exists():
        if not target.is_file() or not os.path.samestat(target.stat(), info):
            raise BlobStoreError("asset_link_mismatch", "Existing blob is not linked to the selected file")
        return
    parent = target.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    if info.st_dev != parent.stat().st_dev:
        raise BlobStoreError("asset_link_unavailable", _SAME_VOLUME)


def _register(data: str | Path, items: list[_Incoming], *, pin_source=None) -> tuple[dict, set[str]]:
    """Publish all new digests together. An unsuccessful batch owns only its new paths."""
    if not items:
        return {}, set()
    _check_paths(data)
    with _exclusive(_root(data)):
        document = _load_store(data, for_update=True)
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
                with pin_source(item.source) if pin_source else nullcontext() as parent_fd:
                    if not target.exists() and not target.is_symlink():
                        if item.temporary is not None:
                            os.replace(item.temporary, target)
                        elif parent_fd is not None and os.name != "nt":
                            os.link(item.source.name, target, src_dir_fd=parent_fd, follow_symlinks=False)
                        else:
                            os.link(item.source, target)
                        created.append(target)
                    if (target.is_symlink() or not target.is_file() or target.stat().st_size != item.size
                            or _sha256_file(target) != sha):
                        raise BlobStoreError("asset_store_corrupt", "blob does not match its digest: " + sha)
                    if existing is not None:
                        continue
                    if item.temporary is None:
                        _check_link(item.source, target, parent_fd)
                # Keep the selected link path in the private plan (docs/protocol/identity.md).
                records[sha] = {"sha256": sha, "size": item.size, "media_type": item.media_type,
                                "added_at": _now()}
                if item.temporary is not None:
                    records[sha]["origin_note"] = str(item.source)
                additions.add(sha)
            if additions:
                document["assets"] = [records[key] for key in sorted(records)]
                _write_atomic(_store_path(data), document)
        except Exception:
            for path in reversed(created):
                path.unlink(missing_ok=True)
            raise
        return records, additions


def link_assets(data: str | Path, entries: list[dict], *, dry_run: bool = False, pin_source=None) -> set[str]:
    """Return the digests newly registered by this writer, excluding concurrent installs."""
    items = [_Incoming(Path(row["path"]), row["media_type"], _digest(row["sha256"]), row["size"])
             for row in entries]
    try:
        if dry_run:
            existing = {row["sha256"] for row in _load_store(data)["assets"]}
            for item in items:
                if item.sha not in existing:
                    with pin_source(item.source) if pin_source else nullcontext() as parent_fd:
                        _check_link(item.source, _blob_path(data, item.sha), parent_fd)
            return set()
        return _register(data, items, pin_source=pin_source)[1]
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
        media = media_type.strip() if media_type else guess_media_type(source.name)
        item = _Incoming(source, media or "application/octet-stream", digest.hexdigest(), size, Path(temporary))
        records, _ = _register(data, [item])
        return _public_record(data, records[item.sha], *_reference_index(data, [item.sha]))
    finally:
        Path(temporary).unlink(missing_ok=True)


def remove_asset(data: str | Path, sha256: Any, force: Any = False) -> dict[str, Any]:
    digest = _digest(sha256)
    if not isinstance(force, bool):
        raise BlobStoreError("invalid_plan", "plan.force must be a boolean")
    _check_paths(data)
    # Plan writers take the outer lock. Hold it until the removal is published.
    try:
        with _exclusive(data), _exclusive(_root(data)):
            return _remove_asset(data, digest, force)
    except OSError as exc:
        error = _storage_error(exc)
        if error.code == "asset_disk_full":
            raise error from exc
        raise BlobStoreError("asset_unavailable", "Cannot remove the asset. Check storage access and retry.") from exc


def _check_removal(data, folders, intent):
    _check_paths(data)
    try:
        for folder, observed in folders:
            if not os.path.samestat(observed, folder.lstat()):
                raise ValueError
        if strict_loads(_store_path(data).read_bytes()) != intent:
            raise ValueError
    except (AssetError, OSError, ValueError, RecursionError) as exc:
        raise BlobStoreError("asset_store_invalid", "Asset library changed during removal") from exc


def _remove_asset(data: str | Path, digest: str, force: bool) -> dict[str, Any]:
    document = _load_store(data)
    matches = [row for row in document["assets"] if row.get("sha256") == digest]
    if not matches:
        raise BlobStoreError("asset_not_found", "asset is not in the store: " + digest)
    index, incomplete = _reference_index(data, [digest])
    references = index[digest]
    if incomplete and not force:
        raise _unknown_references()
    if references and not force:
        raise BlobStoreError(
            "asset_in_use",
            "asset is still referenced by " + str(len(references)) + " plan/capsule document(s); use force to remove it",
        )
    blob = _blob_path(data, digest)
    path = _store_path(data)
    remaining = {**document, "assets": [row for row in document["assets"] if row["sha256"] != digest]}
    try:
        original = blob.lstat()
    except FileNotFoundError:
        _write_atomic(path, remaining)
        removed_blob = False
    else:
        if (not stat.S_ISREG(original.st_mode)
                or getattr(original, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise BlobStoreError("asset_store_corrupt", "unexpected asset file type")
        folders = [(folder, folder.lstat()) for folder in (path.parent, blob.parent)]
        intent = {**document, "_removing": digest}
        _write_atomic(path, intent)
        _check_removal(data, folders, intent)
        removed_blob = False
        try:
            current = blob.lstat()
            if (not os.path.samestat(original, current) or current.st_size != original.st_size
                    or current.st_mtime_ns != original.st_mtime_ns or current.st_ctime_ns != original.st_ctime_ns):
                raise BlobStoreError("asset_store_corrupt", "asset changed during removal")
            blob.unlink()
            removed_blob = True
        finally:
            try:
                _check_removal(data, folders, intent)
                _write_atomic(path, remaining if removed_blob else document)
            except OSError:
                # The published intent and the directory entry already describe the outcome.
                pass
    return {
        "sha256": digest,
        "removed": True,
        "removed_blob": removed_blob,
        "forced": bool(force),
        "references_at_removal": references,
        **({"references_incomplete": True} if incomplete else {}),
    }
