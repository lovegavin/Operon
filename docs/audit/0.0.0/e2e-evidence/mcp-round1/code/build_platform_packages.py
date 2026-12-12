"""Build the Windows and Linux trial packages for a release build.

The root ZIP is platform neutral (pure Python entry points); this script wraps
it into two clearly named, checksummed trial packages:

* ``operon-0.0.0-<build>-windows-x86_64.zip`` - the release ZIP plus
  ``install.cmd`` (calls the installer through ``python -m``).
* ``operon-0.0.0-<build>-linux-x86_64.tar.gz`` - the release ZIP plus
  ``install.sh`` for a clean Linux root install, with fixed tar metadata so the
  archive is reproducible.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import tarfile
import zipfile
from pathlib import Path

FIXED = (1980, 1, 1, 0, 0, 0)

INSTALL_CMD = """@echo off
setlocal
if "%~1"=="" (
  echo usage: install.cmd INSTALL_ROOT
  exit /b 2
)
pushd "%~dp0"
python scripts\install_server.py install --install-root "%~1" --source "%~dp0operon-%BUILD%.zip"
popd
"""

INSTALL_SH = """#!/bin/sh
set -eu
root="${1:-/opt/operon}"
here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
python3 - "$here/operon-0.0.0-%BUILD%.zip" "$tmp" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as handle:
    handle.extractall(sys.argv[2])
PY
python3 "$tmp/scripts/install_server.py" install --install-root "$root" --source "$here/operon-0.0.0-%BUILD%.zip"
python3 "$tmp/scripts/install_server.py" status --install-root "$root"
"""


def _read(path: Path) -> bytes:
    return path.read_bytes()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_windows(release_zip: Path, out_dir: Path, build: int) -> Path:
    data = _read(release_zip)
    target = out_dir / f"operon-0.0.0-{build}-windows-x86_64.zip"
    install = INSTALL_CMD.replace("%BUILD%", str(build)).encode("utf-8")
    with zipfile.ZipFile(release_zip) as source, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as handle:
        for name in sorted(source.namelist()):
            info = zipfile.ZipInfo(name, FIXED)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            handle.writestr(info, source.read(name))
        for name, payload in (("install.cmd", install), ("README-WINDOWS.txt", b"Run install.cmd <INSTALL_ROOT>; bin\\operon.cmd is the CLI.\n")):
            info = zipfile.ZipInfo(name, FIXED)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            handle.writestr(info, payload)
    return target


def build_linux(release_zip: Path, out_dir: Path, build: int) -> Path:
    payload = _read(release_zip)
    install = INSTALL_SH.replace("%BUILD%", str(build)).encode("utf-8")
    target = out_dir / f"operon-0.0.0-{build}-linux-x86_64.tar.gz"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.GNU_FORMAT) as tar:
        def add(name: str, data: bytes, mode: int) -> None:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = mode
            tar.addfile(info, io.BytesIO(data))

        add(f"operon-{build}/operon-0.0.0-{build}.zip", payload, 0o644)
        add(f"operon-{build}/install.sh", install, 0o755)
        add(f"operon-{build}/README-LINUX.txt", b"Run install.sh <INSTALL_ROOT>; <INSTALL_ROOT>/bin/operon is the CLI.\n", 0o644)
    target.write_bytes(buffer.getvalue())
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=int, required=True)
    parser.add_argument("--release-dir", default=".release")
    args = parser.parse_args(argv)
    release_dir = Path(args.release_dir)
    release_zip = release_dir / f"operon-0.0.0-{args.build}.zip"
    if not release_zip.is_file():
        raise SystemExit(f"missing {release_zip}")
    windows = build_windows(release_zip, release_dir, args.build)
    linux = build_linux(release_zip, release_dir, args.build)
    for path in (windows, linux):
        print(f"built {path} sha256={_sha(_read(path))} bytes={path.stat().st_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
