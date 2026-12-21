"""Deterministic ``.opslot`` packaging for slot products."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import uuid
import zipfile
from pathlib import Path

from operon.assets.canonical import canonical_bytes
from operon.version import PRODUCT

from .manifest import (
    SLOT_MANIFEST_FILE,
    SlotError,
    canonical_manifest,
    validate_manifest,
)

PACKAGE_EXTENSION = ".opslot"
DIGEST_FILE = "package.sha256"
PAYLOAD_DIR = "payload"


def _invalid(message: str) -> SlotError:
    return SlotError("slot_package_invalid", message, "package")


def canonical_json_bytes(document) -> bytes:
    return json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def member_bytes(path: Path) -> bytes:
    return path.read_bytes()


def payload_files(payload_dir: Path) -> dict[str, bytes]:
    """Sorted relative POSIX path -> bytes for a payload tree (no symlinks)."""
    files: dict[str, bytes] = {}
    if not payload_dir.is_dir():
        raise _invalid(f"payload directory missing: {payload_dir}")
    for path in sorted(payload_dir.rglob("*")):
        if path.is_symlink():
            raise _invalid(f"payload must not contain symlinks: {path}")
        if path.is_file():
            files[path.relative_to(payload_dir).as_posix()] = path.read_bytes()
    if not files:
        raise _invalid("payload directory is empty")
    return files


def payload_digest(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(files[name])
        digest.update(b"\n")
    return digest.hexdigest()


def _zip_info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    info.create_system = 3
    return info


def _destination(out: str | os.PathLike[str] | None, name: str, version: str) -> Path:
    filename = f"{name}-{version}{PACKAGE_EXTENSION}"
    if out is None:
        return Path.cwd() / filename
    target = Path(out)
    if str(target).lower().endswith(PACKAGE_EXTENSION):
        target.parent.mkdir(parents=True, exist_ok=True)
        return target
    target.mkdir(parents=True, exist_ok=True)
    return target / filename



def _build_timestamp() -> str:
    """Timestamp stamped into manifests produced by this builder.

    Deterministic packages need a fixed clock: set ``SOURCE_DATE_EPOCH``
    (seconds since the Unix epoch) when byte-identical packages matter.
    """

    import time

    override = os.environ.get("SOURCE_DATE_EPOCH")
    if override:
        try:
            return datetime.datetime.fromtimestamp(
                int(override), datetime.timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError):
            pass
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def build_slot_package(
    source_dir: str | os.PathLike[str],
    out: str | os.PathLike[str] | None = None,
    *,
    force: bool = False,
) -> dict:
    """Build one deterministic slot package from ``source_dir``."""
    source = Path(source_dir)
    if not source.is_dir():
        raise _invalid(f"source directory missing: {source}")
    manifest_path = source / SLOT_MANIFEST_FILE
    if not manifest_path.is_file():
        raise _invalid(f"{SLOT_MANIFEST_FILE} missing in {source}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise _invalid(f"{SLOT_MANIFEST_FILE} is not valid JSON: {exc}") from None
    if not isinstance(raw, dict):
        raise _invalid(f"{SLOT_MANIFEST_FILE} must contain a JSON object")
    raw = dict(raw)
    raw.setdefault("created_at", _build_timestamp())
    raw.setdefault("built_by", f"operon.slots/{PRODUCT}")
    payload_dir = source / PAYLOAD_DIR
    manifest = validate_manifest(raw, payload_dir, where=str(manifest_path))
    files = payload_files(payload_dir)
    digest = payload_digest(files)
    destination = _destination(
        out if out is not None else source.parent, manifest["name"], manifest["version"]
    )
    if destination.exists() and not force:
        raise SlotError(
            "slot_exists",
            f"package already exists: {destination}",
            str(destination),
        )
    manifest_bytes = canonical_json_bytes(canonical_manifest(manifest))
    staging = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}")
    try:
        with zipfile.ZipFile(staging, "w") as archive:
            archive.writestr(_zip_info(SLOT_MANIFEST_FILE), manifest_bytes)
            for name in sorted(files):
                archive.writestr(_zip_info(f"{PAYLOAD_DIR}/{name}"), files[name])
            archive.writestr(_zip_info(DIGEST_FILE), (digest + "\n").encode("ascii"))
        os.replace(staging, destination)
    finally:
        if staging.exists():
            staging.unlink()
    return {
        "name": manifest["name"],
        "version": manifest["version"],
        "protocol": manifest["protocol"],
        "digest": digest,
        "path": str(destination),
    }


def read_slot_package(file: str | os.PathLike[str]) -> dict:
    """Read a slot package back into ``{manifest, files, digest}``."""
    path = Path(file)
    if not path.is_file():
        raise SlotError("slot_package_invalid", f"package not found: {path}", str(path))
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if SLOT_MANIFEST_FILE not in names:
                raise _invalid(f"{SLOT_MANIFEST_FILE} missing from {path}")
            raw = json.loads(archive.read(SLOT_MANIFEST_FILE).decode("utf-8"))
            manifest = validate_manifest(raw, where=str(path))
            files: dict[str, bytes] = {}
            for name in names:
                if not name.startswith(PAYLOAD_DIR + "/"):
                    continue
                relative = name[len(PAYLOAD_DIR) + 1 :]
                if not relative or relative.endswith("/"):
                    continue
                files[relative] = archive.read(name)
    except zipfile.BadZipFile as exc:
        raise _invalid(f"not a slot package: {path}: {exc}") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _invalid(f"slot manifest unreadable in {path}: {exc}") from None
    if not files:
        raise _invalid(f"package payload is empty: {path}")
    digest = payload_digest(files)
    recorded = None
    with zipfile.ZipFile(path) as archive:
        if DIGEST_FILE in archive.namelist():
            recorded = archive.read(DIGEST_FILE).decode("ascii").strip()
    if recorded is not None and recorded != digest:
        raise _invalid(f"package digest mismatch: recorded {recorded}, computed {digest}")
    return {"manifest": manifest, "files": files, "digest": digest}
