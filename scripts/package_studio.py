"""Build the deterministic Studio (React UI) release archive.

Studio ships as a standalone web bundle, separately from the root application:
``studio-1.0.0-<build>.zip`` holds the Vite production build rooted at
``index.html``; the machine-readable manifest is written next to the archive as
``studio-<build>.json`` (schema ``studio-release/1``) and the archive digest is
added to the shared ``SHA256SUMS`` file without dropping the lines of other
products already recorded there.

The archive is byte-for-byte reproducible for the same v0 shell snapshot
and build integer: members are sorted, timestamps are fixed at
1980-01-01, every member is mode 0644 and the zip system field is pinned so a
Windows and a POSIX build of the same tree agree.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

_SRC_ROOT = Path(__file__).resolve().parent.parent
if str(_SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(_SRC_ROOT))
from operonsi.version import PRODUCT as VERSION

STUDIO_SCHEMA = "studio-release/1"
PRODUCT = "studio"
ENTRY = "index.html"

_FIXED_TIME = (1980, 1, 1, 0, 0, 0)
_ZIP_SYSTEM_POSIX = 3
_JUNK_NAMES = frozenset({".DS_Store", "Thumbs.db", "desktop.ini"})


def repo_root() -> Path:
    """Repository root of this checkout."""
    return Path(__file__).resolve().parent.parent


def built_at() -> str:
    """Deterministic build timestamp (``SOURCE_DATE_EPOCH``, default epoch)."""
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


def _version_build() -> int:
    """Build integer of the checkout (``operonsi.version``), zero if unreadable."""
    sys.path.insert(0, str(repo_root()))
    try:
        from operonsi.version import build_int

        return max(0, int(build_int()))
    except Exception:  # noqa: BLE001 - a source checkout may not be importable
        return 0
    finally:
        sys.path.pop(0)


def resolve_build(explicit: int | None = None) -> int:
    """Resolve the build integer: argument, ``OPERONSI_BUILD``, then checkout."""
    if explicit is not None:
        return max(0, int(explicit))
    raw = os.environ.get("OPERONSI_BUILD", "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return _version_build()


def safe_member(name: str) -> str:
    """Reject archive names that could escape the extraction directory."""
    if not name or name.startswith("/") or "\\" in name or "\x00" in name:
        raise ValueError("unsafe studio member name: %r" % name)
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("unsafe studio member name: %r" % name)
    if ":" in parts[0]:
        raise ValueError("unsafe studio member name: %r" % name)
    return "/".join(parts)


def collect(source: Path) -> list[tuple[str, bytes]]:
    """Read ``source`` into sorted ``(archive name, content)`` pairs."""
    base = Path(source)
    if not base.is_dir():
        raise FileNotFoundError("studio dist not found: %s" % base)

    entries: list[tuple[str, bytes]] = []
    for directory, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames.sort()
        for filename in sorted(filenames):
            path = Path(directory) / filename
            if path.is_symlink():
                raise ValueError("studio dist contains a symlink: %s" % path)
            if filename in _JUNK_NAMES:
                continue
            name = safe_member(path.relative_to(base).as_posix())
            entries.append((name, path.read_bytes()))

    entries.sort(key=lambda entry: entry[0])
    names = [name for name, _ in entries]
    if len(set(names)) != len(names):
        raise ValueError("duplicate studio member names")
    if ENTRY not in names:
        raise FileNotFoundError("studio dist has no entry %s: %s" % (ENTRY, base))
    return entries


def manifest(build: int, entries: list[tuple[str, bytes]]) -> dict:
    return {
        "schema": STUDIO_SCHEMA,
        "product": PRODUCT,
        "version": VERSION,
        "build": int(build),
        "built_at": built_at(),
        "entry": ENTRY,
        "files": [
            {"path": name, "sha256": sha256_bytes(content)}
            for name, content in entries
        ],
    }


def _zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.create_system = _ZIP_SYSTEM_POSIX
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    return buffer.getvalue()


def _write_atomic(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def update_sums(path: Path, name: str, digest: str) -> Path:
    """Add one archive line to ``SHA256SUMS`` while keeping other products."""
    lines: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            fields = line.split(None, 1)
            if len(fields) != 2:
                continue
            lines[fields[1].lstrip("*").strip()] = fields[0]
    lines[name] = digest
    payload = "".join("%s  %s\n" % (lines[key], key) for key in sorted(lines))
    _write_atomic(path, payload.encode("utf-8"))
    return path


def build_studio(source: Path | None = None, build: int | None = None,
                 out_dir: Path | None = None) -> dict:
    """Build ``studio-1.0.0-<build>.zip``, its metadata and ``SHA256SUMS``."""
    root = repo_root()
    dist = Path(source) if source else root / "src" / "web" / "v0" / "studio"
    number = resolve_build(build)
    entries = collect(dist)
    document = manifest(number, entries)
    data = _zip_bytes(entries)
    digest = sha256_bytes(data)

    target_dir = Path(out_dir) if out_dir else root / "dist"
    target_dir.mkdir(parents=True, exist_ok=True)
    archive_path = target_dir / ("studio-%s-%d.zip" % (VERSION, number))
    _write_atomic(archive_path, data)
    metadata_path = target_dir / ("studio-%d.json" % number)
    _write_atomic(
        metadata_path,
        (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    sums_path = update_sums(target_dir / "SHA256SUMS", archive_path.name, digest)
    return {
        "path": str(archive_path),
        "sha256": digest,
        "build": number,
        "files": len(entries),
        "size": len(data),
        "entry": ENTRY,
        "metadata": str(metadata_path),
        "sums": str(sums_path),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="package_studio.py")
    parser.add_argument("--build", type=int, default=None,
                        help="build integer (default: OPERONSI_BUILD or operonsi.version)")
    parser.add_argument("--source", default=None,
                        help="Studio shell directory (default: src/web/v0/studio)")
    parser.add_argument("--output-dir", default=None,
                        help="output directory (default: <repo>/dist)")
    args = parser.parse_args(argv)
    try:
        report = build_studio(
            Path(args.source) if args.source else None,
            args.build,
            Path(args.output_dir) if args.output_dir else None,
        )
    except (FileNotFoundError, ValueError) as error:
        print("package_studio: %s" % error, file=sys.stderr)
        return 2
    print("built %s sha256=%s build=%d files=%d size=%d entry=%s" % (
        report["path"], report["sha256"], report["build"], report["files"],
        report["size"], report["entry"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
