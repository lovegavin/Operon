"""Build an unpack-and-run application from a Studio wheel and a verified CPython archive."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from operon.analysis import parse_table_metadata
from operon.table_data import REGION_FILE, read_reference
from operon.table_wheel import present, release_bytes


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build_stamp(build: int) -> bytes:
    if type(build) is not int or build <= 0:
        raise ValueError("expected a positive build number")
    return f"BUILD = {build}\n".encode("ascii")


def verify_build(archive: Path, build: int) -> str:
    """Read the embedded identity from the wheel or the packaged Python installation."""
    expected = build_stamp(build)
    module = "operon/__build__.py"
    if archive.suffix == ".whl":
        pattern = re.compile(re.escape(module))
    else:
        pattern = re.compile(r"Operon/python/(?:Lib|lib/python[0-9]+\.[0-9]+t?)/site-packages/" + re.escape(module))
    matches = []
    if archive.suffix in (".zip", ".whl"):
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.infolist():
                if pattern.fullmatch(item.filename):
                    if (stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                            or item.file_size != len(expected) or bundle.read(item) != expected):
                        raise ValueError(f"build mismatch in {archive.name}")
                    matches.append(item.filename)
    else:
        with tarfile.open(archive, "r|gz") as bundle:
            for item in bundle:
                if pattern.fullmatch(item.name):
                    if not item.isfile() or item.size != len(expected) or bundle.extractfile(item).read() != expected:
                        raise ValueError(f"build mismatch in {archive.name}")
                    matches.append(item.name)
    if len(matches) != 1:
        raise ValueError(f"missing or duplicate build identity in {archive.name}")
    return matches[0]


def _table_data() -> bytes:
    operator = ROOT / "library/tables/table.m49_region/operator.json"
    asset, = parse_table_metadata(operator.read_bytes())["assets"]
    selector = asset["selector"]
    payload = read_reference(ROOT / "assets/tables" / REGION_FILE)
    if (asset["mount"] != REGION_FILE or payload is None
            or hashlib.sha256(payload).hexdigest() != selector["sha256"]
            or not selector["min_bytes"] <= len(payload) <= selector["max_bytes"]):
        raise ValueError("table data does not match the operator declaration")
    return payload


def _publish(out: Path, entries: dict[str, bytes]) -> dict:
    metadata = {}
    with tempfile.TemporaryDirectory(dir=out) as stage:
        pending = []
        for name, payload in entries.items():
            dest = out / name
            if os.path.lexists(dest):
                if not present(dest) or dest.stat().st_size != len(payload) or dest.read_bytes() != payload:
                    raise FileExistsError(dest)
            else:
                candidate = Path(stage) / name
                candidate.write_bytes(payload)
                pending.append((candidate, dest))
            metadata[name] = {"name": name, "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
        created = []
        try:
            for candidate, dest in pending:
                os.link(candidate, dest)
                created.append((candidate, dest))
        except OSError:
            for candidate, dest in created:
                if os.path.lexists(dest) and os.path.samestat(candidate.stat(), dest.lstat()):
                    dest.unlink()
            raise
    return metadata


def publish_table_data(out: Path) -> dict:
    """Publish the independent file for docs/protocol/asset-library.md beside the application."""
    return _publish(out, {REGION_FILE: _table_data()})[REGION_FILE]


def publish_table_files(out: Path, wheel: Path) -> dict:
    """Publish two separate, verified downloads. Neither is installed into the application."""
    rows = _publish(out, {wheel.name: release_bytes(wheel, require_region=True), REGION_FILE: _table_data()})
    return {"table_library": rows[wheel.name], "table_data": rows[REGION_FILE]}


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
          *, include_table_data: bool = False, table_wheel: Path | None = None, build: int | None = None) -> dict:
    target = archive_target(sys.platform, platform.machine())
    if build is not None:
        verify_build(wheel, build)
    if digest(runtime) != sha256:
        raise ValueError("standalone CPython archive SHA256 mismatch")
    if not wheel.match("operon_studio-*-py3-none-any.whl") or not wheel.is_file():
        raise ValueError("expected the Operon Studio application wheel")
    if include_table_data and table_wheel is None:
        candidates = list(wheel.parent.glob("operon_table_library-*-py3-none-any.whl"))
        if len(candidates) != 1:
            raise ValueError("specify --table-wheel or supply one table wheel beside the application wheel")
        table_wheel, = candidates
    out.mkdir(parents=True, exist_ok=True)
    windows = os.name == "nt"
    version = wheel.name.split("-")[1]
    archive = out / f"operon-{version}-portable-{target}"
    # The unpacked Unix runtime needs native symlink and case semantics even
    # when the release directory is a mounted Windows drive. Only the completed
    # archive needs staging on the destination filesystem for atomic replace.
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory(dir=out) as stage:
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
        if build is not None:
            probe += """
from src.web.v0.status import product
assert product()["build"] == int(sys.argv[1]), "Installed Studio build mismatch"
"""
        env = os.environ.copy()
        env.pop("OPERON_BUILD", None)
        subprocess.run([*command, "-c", probe, *([str(build)] if build is not None else [])],
                       cwd=directory, check=True, timeout=60, env=env if build is not None else None)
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
        temp_archive = Path(stage) / archive.name
        if windows:
            # Reproducible tar inputs can use the Unix epoch, before the ZIP timestamp range.
            with zipfile.ZipFile(temp_archive, "w", zipfile.ZIP_DEFLATED, compresslevel=3,
                                 strict_timestamps=False) as bundle:
                for path in sorted(directory.rglob("*")):
                    if path.is_file() and "__pycache__" not in path.parts:
                        bundle.write(path, path.relative_to(directory.parent))
        else:
            with tarfile.open(temp_archive, "w:gz", compresslevel=3) as bundle:
                bundle.add(directory, arcname="Operon",
                           filter=lambda info: None if Path(info.name).name == "__pycache__" else info)
        extra = {}
        if build is not None:
            extra.update(build=build, build_member=verify_build(temp_archive, build))
        if table_wheel is not None:
            extra.update(publish_table_files(out, table_wheel))
        temp_archive.replace(archive)
    return {"target": target, "archive": str(archive), "sha256": digest(archive), "bytes": archive.stat().st_size,
            "runtime_sha256": sha256, "app_sha256": digest(wheel), **extra}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True, help="python-build-standalone install_only tar.gz")
    parser.add_argument("--sha256", required=True, help="published digest of the standalone runtime archive")
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--build", type=int, help="require this positive build in the wheel, Studio and final archive")
    parser.add_argument("--wheelhouse", type=Path, help="resolve dependencies offline from this directory")
    parser.add_argument("--include-table-data", action="store_true",
                        help="publish the sibling table wheel and M49 file separately beside the archive")
    parser.add_argument("--table-wheel", type=Path, help="publish this table wheel and the separate M49 file")
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(build(**vars(parser.parse_args()))))
