"""Build a deterministic application archive. Operator libraries install separately."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

RELEASE_SCHEMA = "release/1"

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
from operonsi.version import DATA_SCHEMA, PRODUCT

#: Internal evidence directories never enter a distributable (kept for the
#: legacy packaging helpers that still import them).
DOC_EXCLUDED = ("verification", "coverage")

_FIXED_TIME = (1980, 1, 1, 0, 0, 0)
_SKIP_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".git", ".venv"}
_SKIP_SUFFIXES = (".pyc", ".pyo", ".swp")


def _ignore_docs(directory, names):
    return {name for name in names if name in DOC_EXCLUDED}


def repo_root() -> Path:
    """Repository root of this checkout."""
    return Path(__file__).resolve().parent.parent


def resolve_build(explicit: int | None = None) -> int:
    """Resolve the build integer: argument, ``OPERONSI_BUILD``, then zero."""
    if explicit is not None:
        return max(0, int(explicit))
    raw = os.environ.get("OPERONSI_BUILD", "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    from operonsi.version import build_int

    return max(0, int(build_int()))


def built_at() -> str:
    """Deterministic build timestamp (SOURCE_DATE_EPOCH, default epoch)."""
    raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    seconds = 0
    if raw:
        try:
            seconds = max(0, int(raw))
        except ValueError:
            seconds = 0
    return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _wanted(path: Path) -> bool:
    if path.suffix in _SKIP_SUFFIXES:
        return False
    return True


def _walk(base: Path, *, allow_any: bool = False) -> list[Path]:
    files: list[Path] = []
    if not base.exists():
        return files
    for child in base.rglob("*"):
        if not child.is_file():
            continue
        if any(part in _SKIP_DIRS for part in child.relative_to(base).parts):
            continue
        if not allow_any and child.suffix not in (".py", ".json"):
            continue
        files.append(child)
    return sorted(files, key=lambda item: item.as_posix())


def payload_entries(source: Path, build: int) -> list[tuple[str, bytes]]:
    """Return ``(archive name, content)`` pairs in a stable order."""
    entries: list[tuple[str, bytes]] = []

    for path in _walk(source / "operonsi"):
        if path.name in ("__build__.py",):
            continue
        arcname = "operonsi/" + path.relative_to(source / "operonsi").as_posix()
        entries.append((arcname, path.read_bytes()))

    manifests = source / "operonsi" / "module_manifests"
    for path in _walk(manifests, allow_any=True):
        arcname = "operonsi/module_manifests/" + path.relative_to(manifests).as_posix()
        if not any(entry[0] == arcname for entry in entries):
            entries.append((arcname, path.read_bytes()))

    # Operator libraries are installed separately per docs/protocol/operator-library.md.
    for package in ("operonsi_sdk", "src"):
        base = source / package
        for path in _walk(base, allow_any=True):
            entries.append((package + "/" + path.relative_to(base).as_posix(), path.read_bytes()))

    for script in ("host_entry.py", "host_http.py", "install_server.py", "package_release.py",
                   "portable_tables.py", "tables_entry.py"):
        candidate = source / "scripts" / script
        if candidate.is_file():
            entries.append(("scripts/" + script, candidate.read_bytes()))

    synthetic = {
        "operonsi/_version.txt": (PRODUCT + "\n").encode("utf-8"),
        "operonsi/__build__.py": ("BUILD = %d\n" % int(build)).encode("utf-8"),
    }
    entries = [entry for entry in entries if entry[0] not in synthetic]
    entries.extend(sorted(synthetic.items()))

    entries.sort(key=lambda entry: entry[0])
    names = {entry[0] for entry in entries}
    if len(names) != len(entries):
        raise ValueError("duplicate archive member names")
    return entries


def manifest(source: Path, build: int, entries: list[tuple[str, bytes]]) -> dict:
    return {
        "schema": RELEASE_SCHEMA,
        "product": "operonsi",
        "version": PRODUCT,
        "build": int(build),
        "data_schema": DATA_SCHEMA,
        "built_at": built_at(),
        "entry": "scripts/host_entry.py",
        "files": [
            {"path": name, "sha256": sha256_bytes(content), "mode": "0644"}
            for name, content in entries
        ],
    }


def _zip_bytes(entries: list[tuple[str, bytes]], document: dict) -> bytes:
    buffer = __import__("io").BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
        info = zipfile.ZipInfo("release.json", date_time=_FIXED_TIME)
        info.external_attr = 0o100644 << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, json.dumps(document, indent=2, sort_keys=True) + "\n")
    return buffer.getvalue()


def attribution_files(source: Path) -> dict[str, bytes]:
    source = source.resolve()
    notices = _walk(source / "THIRD_PARTY_NOTICES", allow_any=True)
    if not notices:
        raise ValueError("missing third-party attributions")
    files = {}
    for path in (source / "LICENSE", source / "NOTICE", *notices):
        if not path.is_file() or path.resolve() != path or not path.stat().st_size:
            raise ValueError(f"missing, linked or empty attribution: {path}")
        files[path.relative_to(source).as_posix()] = path.read_bytes()
    return files


def build_release(source: Path | None = None, build: int | None = None,
                  out_dir: Path | None = None) -> dict:
    """Build ``operonsi-1.0.0-<build>.zip`` and ``SHA256SUMS``; return a report."""
    root = Path(source) if source else repo_root()
    number = resolve_build(build)
    entries = sorted(payload_entries(root, number) + list(attribution_files(root).items()))
    document = manifest(root, number, entries)
    data = _zip_bytes(entries, document)
    digest = sha256_bytes(data)

    target_dir = Path(out_dir) if out_dir else root / "dist"
    target_dir.mkdir(parents=True, exist_ok=True)
    archive_path = target_dir / ("operonsi-%s-%d.zip" % (PRODUCT, number))
    archive_path.write_bytes(data)
    sums = target_dir / "SHA256SUMS"
    sums.write_text("%s  %s\n" % (digest, archive_path.name), encoding="utf-8")
    return {
        "path": str(archive_path),
        "sha256": digest,
        "build": number,
        "files": len(entries) + 1,
        "sums": str(sums),
    }


def check_release(path: Path, source: Path | None = None) -> dict:
    """Verify an existing archive against its own ``release.json``.

    The check is a package-integrity check (every declared member present with
    the recorded digest, nothing undeclared): rebuilding would compare a live
    checkout, which legitimately changes between packaging and verification.
    Determinism is covered separately by building twice from one snapshot.
    """
    archive = Path(path)
    if not archive.is_file():
        raise FileNotFoundError(str(archive))
    from scripts import install_server

    try:
        document = install_server.read_manifest(archive)
        install_server.verify_archive(archive, document)
    except install_server.InstallerError as error:
        raise SystemExit("release archive is corrupt: %s" % error) from None
    return {"path": str(archive), "sha256": sha256_file(archive),
            "build": int(document["build"]), "files": len(document["files"])}

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="package_release.py")
    parser.add_argument("--build", type=int, default=None)
    parser.add_argument("--source", default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--check", default=None, help="verify an existing archive")
    args = parser.parse_args(argv)
    source = Path(args.source) if args.source else None
    if args.check:
        report = check_release(Path(args.check), source)
        print("ok %s sha256=%s build=%d" % (report["path"], report["sha256"], report["build"]))
        return 0
    report = build_release(source, args.build, Path(args.output_dir) if args.output_dir else None)
    print("built %s sha256=%s build=%d files=%d" % (
        report["path"], report["sha256"], report["build"], report["files"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
