"""Build the Windows and Linux trial packages for a release build.

The root ZIP is platform neutral (pure Python entry points); this script wraps
it into two clearly named, checksummed trial packages:

* ``operonsi-1.1.1-<build>-windows-x86_64.zip`` - the release ZIP plus
  ``install.cmd`` (runs the bundled ``install.py`` using Python on PATH).
* ``operonsi-1.1.1-<build>-linux-x86_64.tar.gz`` - the release ZIP, bundled
  portable Python runtime, Studio, optional docs and ``install.sh`` for a clean
  Linux root install, with fixed tar metadata.

The Linux archive is self-contained: it does not depend on the host Python
packages.  Installation and uninstallation do not require sudo; when started by
root (for example through sudo) the installer records that and protects the
program tree, otherwise the files simply remain owned by the installing user.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import tarfile
import zipfile
from pathlib import Path

FIXED = (1980, 1, 1, 0, 0, 0)
TAR_MTIME = 315532800  # 1980-01-01 UTC; GNU tar 1.26 warns on mtime 0

INSTALL_CMD = """@echo off
setlocal
if "%~1"=="" (
  echo usage: install.cmd INSTALL_ROOT
  exit /b 2
)
python -I -S -B -X utf8 "%~dp0install.py" "%~1"
"""

INSTALL_SH = """#!/bin/sh
set -eu
root="${1:-/opt/operonsi}"
here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
PY="$here/python/bin/python3"
if [ ! -x "$PY" ]; then
    PY=python3
fi
"$PY" - "$here/operonsi-1.1.1-%BUILD%.zip" "$tmp" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as handle:
    handle.extractall(sys.argv[2])
PY
set -- install --install-root "$root" --source "$here/operonsi-1.1.1-%BUILD%.zip"
if [ -f "$here/studio-1.1.1-%BUILD%.zip" ]; then
    set -- "$@" --studio "$here/studio-1.1.1-%BUILD%.zip"
fi
if [ -d "$here/python" ]; then
    set -- "$@" --runtime "$here/python"
fi
if [ -d "$here/docs" ]; then
    set -- "$@" --docs "$here/docs"
fi
if [ -t 0 ]; then
    set -- "$@" --interactive-admin
fi
"$PY" "$tmp/scripts/install_server.py" "$@"
"""

UNINSTALL_SH = """#!/bin/sh
set -eu
root="/opt/operonsi"
if [ "$#" -gt 0 ]; then
    case "$1" in
        -*) ;;
        *) root="$1"; shift ;;
    esac
fi
entry="$root/uninstall.sh"
if [ ! -x "$entry" ]; then
    echo "error: no executable uninstall.sh in $root" >&2
    exit 3
fi
exec "$entry" "$@"
"""

INSTALL_PY = """import pathlib, subprocess, sys, tempfile, zipfile

here = pathlib.Path(__file__).resolve().parent
archive = here / "operonsi-1.1.1-%BUILD%.zip"
target = sys.argv[1] if len(sys.argv) > 1 else str(pathlib.Path.home() / "OperonSI")
with tempfile.TemporaryDirectory(prefix="operonsi-install-") as work:
    with zipfile.ZipFile(archive) as handle:
        handle.extractall(work)
    installer = pathlib.Path(work) / "scripts" / "install_server.py"
    raise SystemExit(subprocess.call([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(installer),
                                      "install", "--install-root", target, "--source", str(archive)]))
"""

OWNER_GUIDANCE = (
    "The owner manages this OperonSI root. The default username is admin.\n"
    "Add an administrator only if you want to delegate maintenance.\n"
)

README_LINUX = (
    'Run ./install.sh "<INSTALL_ROOT>" with a writable directory for a personal installation.\n'
    "The installer uses the bundled Python runtime when available, otherwise python3 on PATH.\n"
    "With sudo, root owns the program files and the invoking user owns the data and secrets.\n"
    f"{OWNER_GUIDANCE}"
    "In a terminal, choose the owner's username and password during installation.\n"
    "For a fresh unattended installation, run the following command once and store the\n"
    "one-time password and recovery secret securely.\n"
    '  "<INSTALL_ROOT>/bin/operonsi" account bootstrap\n'
    "To open Studio in a browser on this computer, run\n"
    '  "<INSTALL_ROOT>/bin/operonsi" host serve --open\n'
)

README_WINDOWS = (
    'In Command Prompt, run install.cmd "<INSTALL_ROOT>" with Python 3.12+ on PATH.\n'
    f"{OWNER_GUIDANCE}"
    "After a fresh install.cmd installation, run the following command once and store the\n"
    "one-time password and recovery secret securely.\n"
    '  "<INSTALL_ROOT>\\bin\\operonsi.cmd" account bootstrap\n'
    "The separate Windows Setup wizard includes Python and lets you choose the owner's\n"
    "username and password during installation.\n"
)


def _read(path: Path) -> bytes:
    return path.read_bytes()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _add_tree(tar: tarfile.TarFile, source: Path, arcroot: str) -> None:
    """Add a directory tree with fixed tar metadata.

    Symlinks that resolve inside the tree are embedded as regular files with
    the same content.  Links that leave the tree are skipped (for example the
    host's /etc/python3.12/sitecustomize.py symlink).
    """
    source = Path(source).resolve()
    for path in sorted(source.rglob("*")):
        rel = path.relative_to(source)
        if "__pycache__" in rel.parts or path.suffix == ".pyc":
            continue
        arcname = f"{arcroot}/{rel.as_posix()}"
        info = tarfile.TarInfo(arcname)
        info.mtime = TAR_MTIME
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        target = path
        if path.is_symlink():
            try:
                target = path.resolve(strict=True)
            except OSError:
                continue
            if not target.is_relative_to(source) or not target.is_file():
                continue
        elif path.is_dir():
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            tar.addfile(info)
            continue
        if not target.is_file():
            continue
        stat = target.stat()
        info.size = stat.st_size
        with target.open("rb") as handle:
            executable = bool(stat.st_mode & 0o111)
            if os.name == "nt":
                # Windows has no POSIX execute bits and os.access(X_OK) accepts data files.
                executable = rel.parts[0] == "bin" and handle.peek(4).startswith((b"#!", b"\x7fELF"))
            info.mode = 0o755 if executable else 0o644
            tar.addfile(info, handle)


def build_windows(release_zip: Path, out_dir: Path, build: int) -> Path:
    target = out_dir / f"operonsi-1.1.1-{build}-windows-x86_64.zip"
    payload = _read(release_zip)
    members = {
        f"operonsi-1.1.1-{build}.zip": payload,
        "install.cmd": INSTALL_CMD.replace("\n", "\r\n").encode("utf-8"),
        "install.py": INSTALL_PY.replace("%BUILD%", str(build)).encode("utf-8"),
        "README-WINDOWS.txt": README_WINDOWS.encode("utf-8"),
    }
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as handle:
        for name, data in members.items():
            info = zipfile.ZipInfo(name, FIXED)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            handle.writestr(info, data)
    return target


def build_linux(
    release_zip: Path,
    out_dir: Path,
    build: int,
    *,
    runtime: Path | None = None,
    studio: Path | None = None,
    docs: Path | None = None,
) -> Path:
    payload = _read(release_zip)
    install = INSTALL_SH.replace("%BUILD%", str(build)).encode("utf-8")
    target = out_dir / f"operonsi-1.1.1-{build}-linux-x86_64.tar.gz"
    if runtime is not None and not (Path(runtime) / "bin" / "python3").is_file():
        raise SystemExit(f"missing Linux Python runtime: {runtime}")
    if studio is not None and not Path(studio).is_file():
        raise SystemExit(f"missing studio bundle: {studio}")
    if docs is not None and not Path(docs).is_dir():
        raise SystemExit(f"missing documentation directory: {docs}")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.GNU_FORMAT) as tar:
        def add(name: str, data: bytes, mode: int) -> None:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = TAR_MTIME
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = mode
            tar.addfile(info, io.BytesIO(data))

        root = f"operonsi-{build}"
        add(f"{root}/operonsi-1.1.1-{build}.zip", payload, 0o644)
        add(f"{root}/install.sh", install, 0o755)
        add(f"{root}/uninstall.sh", UNINSTALL_SH.encode("utf-8"), 0o755)
        add(f"{root}/README-LINUX.txt", README_LINUX.encode("utf-8"), 0o644)
        if studio is not None:
            add(f"{root}/{Path(studio).name}", _read(Path(studio)), 0o644)
        if docs is not None:
            _add_tree(tar, Path(docs), f"{root}/docs/user")
        if runtime is not None:
            _add_tree(tar, Path(runtime), f"{root}/python")
    target.write_bytes(buffer.getvalue())
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=int, required=True)
    parser.add_argument("--release-dir", default=".release")
    parser.add_argument("--linux-runtime", default="build/python-runtime-linux",
                        help="bundled portable Linux Python runtime (default: build/python-runtime-linux)")
    parser.add_argument("--studio", default=None,
                        help="Studio bundle (default: <release-dir>/studio-1.1.1-<build>.zip)")
    parser.add_argument("--docs", default="docs/user",
                        help="documentation directory to bundle (default: docs/user)")
    args = parser.parse_args(argv)
    release_dir = Path(args.release_dir)
    release_zip = release_dir / f"operonsi-1.1.1-{args.build}.zip"
    if not release_zip.is_file():
        raise SystemExit(f"missing {release_zip}")
    runtime = Path(args.linux_runtime) if args.linux_runtime else None
    if runtime is not None and not (runtime / "bin" / "python3").is_file():
        raise SystemExit(f"missing Linux Python runtime: {runtime}")
    studio = Path(args.studio) if args.studio else release_dir / f"studio-1.1.1-{args.build}.zip"
    if not studio.is_file():
        raise SystemExit(f"missing studio bundle: {studio}")
    docs = Path(args.docs) if args.docs else None
    if docs is not None and not docs.is_dir():
        raise SystemExit(f"missing documentation directory: {docs}")
    windows = build_windows(release_zip, release_dir, args.build)
    linux = build_linux(release_zip, release_dir, args.build,
                        runtime=runtime, studio=studio, docs=docs)
    for path in (windows, linux):
        print(f"built {path} sha256={_sha(_read(path))} bytes={path.stat().st_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
