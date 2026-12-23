"""Build an unpack-and-run application from a Studio wheel and a verified CPython archive."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def publish_table_data(out: Path) -> dict:
    """Publish the independent file for docs/protocol/asset-library.md beside the application."""
    operator = ROOT / "library/tables/table.m49_region/operator.json"
    asset, = json.loads(operator.read_bytes())["assets"]
    name, selector = "m49-regions.csv", asset["selector"]
    path = ROOT / "assets/tables" / name

    def ordinary(path):
        info = path.lstat()
        return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)

    if name != asset["mount"] or not ordinary(path):
        raise ValueError("expected an independent table data file")
    with path.open("rb") as stream:
        payload = stream.read(selector["max_bytes"] + 1)
    sha = hashlib.sha256(payload).hexdigest()
    if sha != selector["sha256"] or not selector["min_bytes"] <= len(payload) <= selector["max_bytes"]:
        raise ValueError("table data does not match the operator declaration")
    dest = out / name
    with tempfile.TemporaryDirectory(dir=out) as stage:
        candidate = Path(stage) / name
        candidate.write_bytes(payload)
        try:
            os.link(candidate, dest)
        except FileExistsError:
            if not ordinary(dest) or dest.stat().st_size != len(payload) or dest.read_bytes() != payload:
                raise
    return {"name": name, "bytes": len(payload), "sha256": sha}


def launcher(directory: Path, name: str, command: str) -> None:
    if os.name == "nt":
        path = directory / (name + ".cmd")
        text = (
            '@echo off\nsetlocal DisableDelayedExpansion\n'
            'set "OPERON_ROOT=%~dp0workspace"\nset "OPERON_DATA="\nset "OPERON_SECRETS="\n'
            '"%~dp0python\\python.exe" -I -B -X utf8 ' + command + ' %*\n'
        )
    else:
        path = directory / name
        text = (
            '#!/bin/sh\nset -eu\n'
            'here="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\n'
            'export OPERON_ROOT="$here/workspace"\nunset OPERON_DATA OPERON_SECRETS\n'
            'exec "$here/python/bin/python3" -I -B -X utf8 ' + command + ' "$@"\n'
        )
    path.write_text(text, encoding="ascii")
    path.chmod(0o755)


def archive_target(system: str, machine: str) -> str:
    cpu = machine.lower()
    if cpu == "amd64":
        cpu = "x86_64"
    if system == "darwin" and cpu in ("x86_64", "arm64"):
        return f"macos-{cpu}.tar.gz"
    if system == "win32" and cpu == "x86_64":
        return "windows-x86_64.zip"
    if system == "linux" and cpu == "x86_64":
        return "linux-x86_64.tar.gz"
    raise ValueError(f"unsupported native build target {system}/{machine}")


def verify_runtime(command, directory: Path, target: str) -> None:
    # A translated runtime can start successfully on macOS with a different CPU.
    probe = "import json, platform, sys; print(json.dumps([sys.platform, platform.machine()]))"
    info = subprocess.run([*command, "-c", probe], cwd=directory, capture_output=True, check=True, timeout=30)
    runtime = archive_target(*json.loads(info.stdout))
    if runtime != target:
        raise ValueError(f"runtime target {runtime} differs from build target {target}")


def build(runtime: Path, sha256: str, wheel: Path, out: Path, wheelhouse: Path | None = None,
          *, include_table_data: bool = False) -> dict:
    target = archive_target(sys.platform, platform.machine())
    if digest(runtime) != sha256:
        raise ValueError("standalone CPython archive SHA256 mismatch")
    if not wheel.match("operon_studio-*-py3-none-any.whl") or not wheel.is_file():
        raise ValueError("expected the Operon Studio application wheel")
    out.mkdir(parents=True, exist_ok=True)
    windows = os.name == "nt"
    version = wheel.name.split("-")[1]
    archive = out / f"operon-{version}-portable-{target}"
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        directory = Path(tmp).resolve() / "Operon"
        directory.mkdir()
        with tarfile.open(runtime, "r:gz") as bundle:
            bundle.extractall(directory, filter="data")
        python = directory / ("python/python.exe" if windows else "python/bin/python3")
        if set(directory.iterdir()) != {directory / "python"} or not python.is_file():
            raise ValueError("expected python-build-standalone install_only for the target system")
        command = [python, "-I", "-B", "-X", "utf8"]
        verify_runtime(command, directory, target)
        pip = [*command, "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir"]
        options = ["--no-index", "--find-links", str(wheelhouse.resolve())] if wheelhouse else []
        # Resolve once, then install by distribution name. Direct wheel URLs and
        # pip-generated command shims otherwise embed the build machine's paths.
        downloads = Path(tmp).resolve() / "wheels"
        subprocess.run([*pip, "download", "--quiet", "--only-binary=:all:", "--dest", downloads,
                        *options, wheel.resolve()], cwd=directory, check=True, timeout=600)
        scripts = directory / ("python/Scripts" if windows else "python/bin")
        original = set(scripts.glob("*"))
        subprocess.run([*pip, "install", "--quiet", "--no-compile", "--no-warn-script-location",
                        "--no-index", "--find-links", downloads, f"operon-studio=={version}"],
                       cwd=directory, check=True, timeout=120)
        for path in set(scripts.glob("*")) - original:
            if path.is_file():
                path.unlink()
        subprocess.run([*pip, "check"], cwd=directory, check=True, timeout=60)
        # Verify the installed package from outside the source checkout, before publishing it.
        probe = """
import sys
from pathlib import Path
from operon import analysis, serve
from mcp.server import Server
assert Path(analysis.__file__).resolve().is_relative_to(Path.cwd())
assert not analysis.TABLES.exists()
assert all(Path(p).resolve().is_relative_to(Path.cwd()) for p in sys.path)
"""
        subprocess.run([*command, "-c", probe], cwd=directory, check=True, timeout=60)
        for name in ("LICENSE", "NOTICE"):
            shutil.copyfile(ROOT / name, directory / name)
        shutil.copytree(ROOT / "THIRD_PARTY_NOTICES", directory / "THIRD_PARTY_NOTICES")
        shutil.copyfile(ROOT / "scripts/portable_tables.py", directory / "tables.py")
        launcher(directory, "operon", "-m operon.entry")
        launcher(directory, "studio", "-m operon.entry host serve --open")
        launcher(directory, "tables", '"%~dp0tables.py"' if windows else '"$here/tables.py"')
        if not windows:
            # RemoteAdapter invokes <remote-root>/bin/operon with --root.
            # Keep it relocatable and use the same runtime as the local CLI.
            remote = directory / "workspace/bin/operon"
            remote.parent.mkdir(parents=True)
            remote.write_text(
                '#!/bin/sh\nset -eu\n'
                'here="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"\n'
                'exec "$here/operon" "$@"\n',
                encoding="ascii",
            )
            remote.chmod(0o755)
        temp_archive = Path(tmp) / archive.name
        if windows:
            with zipfile.ZipFile(temp_archive, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as bundle:
                for path in sorted(directory.rglob("*")):
                    if path.is_file() and "__pycache__" not in path.parts:
                        bundle.write(path, path.relative_to(directory.parent))
        else:
            with tarfile.open(temp_archive, "w:gz", compresslevel=3) as bundle:
                bundle.add(directory, arcname="Operon",
                           filter=lambda info: None if Path(info.name).name == "__pycache__" else info)
        extra = {"table_data": publish_table_data(out)} if include_table_data else {}
        temp_archive.replace(archive)
    return {"target": target, "archive": str(archive), "sha256": digest(archive), "bytes": archive.stat().st_size,
            "runtime_sha256": sha256, "app_sha256": digest(wheel), **extra}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True, help="python-build-standalone install_only tar.gz")
    parser.add_argument("--sha256", required=True, help="published digest of the standalone runtime archive")
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--wheelhouse", type=Path, help="resolve dependencies offline from this directory")
    parser.add_argument("--include-table-data", action="store_true",
                        help="publish the verified M49 file separately beside the archive")
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(build(**vars(parser.parse_args()))))
