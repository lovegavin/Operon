"""Validate and stage the Studio archives produced by scripts/build_portable.py."""

from __future__ import annotations

import ast
from contextlib import contextmanager
from dataclasses import dataclass
from email.parser import BytesHeaderParser
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import zipfile
import zlib

from . import github_release as gh, version
from .graphs.bindings import _filename
from .studio_bootstrap import plain, python_for
from .updates import (
    STUDIO_MAX_DOWNLOAD as MAX_DOWNLOAD,
    STUDIO_RELEASES as RELEASES,
    STUDIO_TARGETS,
    StudioRelease,
    UpdateError,
    UnsupportedPlatform,
    studio_asset,
    studio_release,
    studio_stamp,
)

MAX_UNPACKED = 4 * 1024**3
_PORTABLE = re.compile(
    r"(?P<brand>operonsi|operonai|operon)-(?P<product>[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5})-portable-"
    r"(?P<target>(?:linux|macos)-[a-z0-9_]+\.tar\.gz|windows-[a-z0-9_]+\.zip)"
)


def portable_suffix() -> str:
    suffix = STUDIO_TARGETS.get(gh.current_platform())
    if not suffix:
        raise UnsupportedPlatform("No portable target")
    return suffix


def check_archive_name(name: str, installed: str | None = None) -> str:
    """Allow a historical filename only for non-installable version comparisons."""
    match = _PORTABLE.fullmatch(name) if isinstance(name, str) else None
    if not match:
        raise UpdateError("Expected a Studio portable archive filename")
    stamp = studio_stamp(match["product"])
    if match["brand"] != "operonsi" and (installed is None or stamp > studio_stamp(installed)):
        raise UpdateError("Expected an OperonSI portable archive filename")
    if match["target"] != portable_suffix():
        raise UnsupportedPlatform("The portable archive is for another platform")
    return match["product"]


@dataclass(frozen=True)
class Package(StudioRelease):
    asset: gh.Asset

    def confirmation(self):
        return {"tag": self.tag, "sha256": self.asset.sha256}


def latest(client, installed: str | None = None) -> StudioRelease:
    release = client.latest_release(channel="stable", refresh=True)
    published = studio_release(client, release)
    if installed is not None and not published.newer(installed):
        return published
    name = f"operonsi-{published.product}-portable-{portable_suffix()}"
    try:
        asset = studio_asset(release, name, MAX_DOWNLOAD)
    except gh.DigestMismatch as exc:
        raise UpdateError("Unverified Studio package") from exc
    return Package(published.tag, published.product, published.build, asset)


def _entry(name, is_dir):
    parts = name.removesuffix("/").split("/")
    if parts[0] != "OperonSI":
        raise ValueError("Unexpected package root")
    for part in parts[1:]:
        _filename(part, "Studio package")
    path = Path(*parts[1:])
    # Launchers at the installation root remain stable. Never extract any workspace.
    if not path.parts or path.parts[0] == "workspace":
        if ((name in ("OperonSI", "OperonSI/workspace", "OperonSI/workspace/bin") and is_dir)
                or (name == "OperonSI/workspace/bin/operonsi" and not is_dir)):
            return None
        raise ValueError("Unexpected workspace entry")
    if (path.parts[0] not in ("python", "THIRD_PARTY_NOTICES")
            and (len(path.parts) != 1 or path.name not in
                 ("LICENSE", "NOTICE", "studio", "studio.cmd", "operonsi", "operonsi.cmd", "service.cmd", "service.sh",
                  "uninstall.cmd", "uninstall.sh"))):
        raise ValueError("Unexpected installation file")
    return path


@contextmanager
def _bundle(stream, windows):
    if windows:
        with zipfile.ZipFile(stream) as archive:
            yield archive
        return
    # Finish the gzip stream so even a truncated footer or bad CRC fails.
    with gzip.GzipFile(fileobj=stream, mode="rb") as raw:
        with tarfile.open(fileobj=raw, mode="r|") as archive:
            yield archive
        padding = raw.read(tarfile.RECORDSIZE + 1)
        if len(padding) > tarfile.RECORDSIZE or any(padding):
            raise ValueError("Unexpected data after the installation")


def unpack(archive, dest):
    """Extract to a new private directory. Create verified Python links last."""
    with archive.open("rb") as stream:
        _unpack(stream, dest, archive.suffix == ".zip")


def _unpack(stream, dest, windows):
    dest.mkdir(mode=0o700)
    dest = dest.resolve(strict=True)
    seen, links = set(), []
    total = 0
    with _bundle(stream, windows) as bundle:
        for index, item in enumerate(bundle.infolist() if windows else bundle):
            if index >= 100000:
                raise ValueError("Too many package entries")
            if windows:
                name, size, directory = item.orig_filename, item.file_size, item.is_dir()
                mode = item.external_attr >> 16
                if (directory or item.flag_bits & 1 or stat.S_IFMT(mode) not in (0, stat.S_IFREG)
                        or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError("Unexpected Windows archive entry")
            else:
                name, size, directory, mode = item.name, item.size, item.isdir(), item.mode
                if (item.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE, tarfile.SYMTYPE)
                        or item.sparse is not None or ((directory or item.issym()) and size)):
                    raise ValueError("Unexpected tar entry")
            total += size
            key = name.casefold() if windows else name
            if size < 0 or total > MAX_UNPACKED or key in seen:
                raise ValueError("Invalid package size or duplicate path")
            seen.add(key)
            path = _entry(name, directory)
            if path is None:
                if not windows and item.issym():
                    raise ValueError("Unexpected link")
                continue
            target = dest / path
            if directory:
                target.mkdir(parents=True, exist_ok=True, mode=0o700)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if not windows and item.issym():
                link = item.linkname
                if (path.parts[0] != "python" or not link or link.startswith("/") or "\\" in link
                        or ":" in link or not (target.parent / link).resolve().is_relative_to(dest / "python")):
                    raise ValueError("Invalid Python link")
                links.append((target, link))
                continue
            with (bundle.open(item) if windows else bundle.extractfile(item)) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024**2)
                if dst.tell() != size:
                    raise ValueError("Incomplete package")
            if not windows:
                target.chmod(0o700 if mode & 0o111 else 0o600)
    for target, link in links:
        target.symlink_to(link)
    for target, _ in links:
        try:
            resolved = target.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError("Broken Python link") from exc
        if not resolved.is_relative_to(dest / "python") or not resolved.is_file():
            raise ValueError("Invalid Python link target")


def _read(path, limit):
    if not plain(path) or not path.is_file() or path.stat().st_size > limit:
        raise UpdateError("Unexpected Studio metadata file")
    return path.read_bytes()


def _runtime_matches(path, suffix):
    """Read the native file header without invoking the staged interpreter."""
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) != 64:
            return False
        if suffix.endswith(".zip"):
            if not header.startswith(b"MZ"):
                return False
            stream.seek(int.from_bytes(header[60:64], "little"))
            return stream.read(6) == b"PE\0\0\x64\x86"
        if suffix.startswith("linux-"):
            return header.startswith(b"\x7fELF\x02\x01\x01") and header[18:20] == b"\x3e\x00"
        cpu = 0x0100000C if suffix.startswith("macos-arm64") else 0x01000007
        return header.startswith(b"\xcf\xfa\xed\xfe" + cpu.to_bytes(4, "little"))


def _version_fields(path):
    # Parse only the declarations in operonsi/version.py. Never import the upload.
    tree = ast.parse(_read(path, 64 * 1024).decode("utf-8"))
    fields = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in ("PRODUCT", "DATA_SCHEMA"):
                if name in fields or not isinstance(node.value, ast.Constant):
                    raise UpdateError("Ambiguous Studio version")
                fields[name] = node.value.value
    return fields


def _static_build(dest, product):
    """Validate release identity and layout without executing any staged code."""
    dest = dest.resolve(strict=True)
    suffix = portable_suffix()
    windows = suffix.endswith(".zip")
    runtime = dest / "python"
    python = runtime / ("python.exe" if windows else "bin/python3")
    if (not plain(runtime) or not python.is_file() or not python.resolve().is_relative_to(runtime)
            or (os.name != "nt" and not windows and not python.stat().st_mode & 0o111)):
        raise UpdateError("Missing bundled runtime")
    if not _runtime_matches(python, suffix):
        raise UnsupportedPlatform("Unexpected bundled runtime platform")
    launchers = ("studio.cmd", "operonsi.cmd") if windows else ("studio", "operonsi")
    if not all((dest / name).is_file() for name in (*launchers, "LICENSE", "NOTICE")):
        raise UpdateError("Missing Studio launcher or attribution")
    sites = list(runtime.glob("Lib/site-packages" if windows else "lib/python*/site-packages"))
    if len(sites) != 1 or (not windows and not re.fullmatch(r"python3\.[0-9]+t?", sites[0].parent.name)):
        raise UpdateError("Unexpected site layout")
    site, = sites
    if not all((site / name).is_file() for name in ("operonsi/__init__.py", "operonsi/entry.py", "src/web/v0/app.py")):
        raise UpdateError("Missing Studio entry point")
    studio = site / "operonsi"
    stamp = re.fullmatch(rb"BUILD = ([1-9][0-9]{0,17})\n", _read(studio / "__build__.py", 32))
    if not stamp:
        raise UpdateError("Unexpected build identity")
    if _version_fields(studio / "version.py") != {"PRODUCT": product, "DATA_SCHEMA": version.DATA_SCHEMA}:
        raise UpdateError("Unexpected Studio version or data schema")
    bundled = studio / "_version.txt"
    if (site / "pyproject.toml").exists() or (bundled.exists() and _read(bundled, 64).strip() != product.encode()):
        raise UpdateError("Unexpected version override")
    metadata = site / f"operonsi_studio-{product}.dist-info"
    if list(site.glob("operonsi_studio-*.dist-info")) != [metadata]:
        raise UpdateError("Unexpected Studio distribution")
    headers = BytesHeaderParser().parsebytes(_read(metadata / "METADATA", 1024**2))
    if headers.defects or headers.get_all("Name") != ["operonsi-studio"] or headers.get_all("Version") != [product]:
        raise UpdateError("Unexpected package version")
    # docs/protocol/capsule-run.md fixes the root's embedded interpreter, including approvals.
    embedded = Path("capsules/interpreter.py")
    expected = (Path(__file__).parent / embedded).read_bytes()
    if _read(studio / embedded, len(expected)) != expected:
        raise UpdateError("Incompatible embedded interpreter")
    return int(stamp[1])


def inspect_archive(archive: Path, dest: Path) -> Package:
    """Inspect an offline package. Its digest identifies bytes, not their publisher."""
    return _inspect(archive, archive.name, dest, None)


def inspect_local(archive: Path, name: str, expected_sha256: str | None = None) -> Package:
    """Check a local upload saved under a temporary name. Discard all staged files."""
    check_archive_name(name)
    with tempfile.TemporaryDirectory(prefix="operonsi-preview-") as temporary:
        return _inspect(archive, name, Path(temporary) / "staged", expected_sha256)


def _inspect(archive, name, dest, expected_sha256):
    product = check_archive_name(name)
    try:
        info = archive.lstat()
        if not plain(archive) or not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_DOWNLOAD:
            raise UpdateError("Invalid portable archive or size")
        with archive.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise UpdateError("Portable archive changed")
            digest = hashlib.sha256()
            remaining = info.st_size
            while remaining:
                chunk = stream.read(min(1024**2, remaining))
                if not chunk:
                    raise UpdateError("Truncated portable archive")
                digest.update(chunk)
                remaining -= len(chunk)
            if stream.read(1):
                raise UpdateError("Portable archive grew")
            if expected_sha256 is not None and digest.hexdigest() != expected_sha256:
                raise gh.DigestMismatch("Unexpected Studio archive digest")
            stream.seek(0)
            _unpack(stream, dest, name.endswith(".zip"))
            after = archive.lstat()
            if (not os.path.samestat(info, after) or info.st_size != after.st_size
                    or info.st_mtime_ns != after.st_mtime_ns or info.st_ctime_ns != after.st_ctime_ns):
                raise UpdateError("Portable archive changed")
        build = _static_build(dest, product)
    except gh.DigestMismatch:
        raise
    except (OSError, EOFError, ValueError, SyntaxError, RuntimeError, tarfile.TarError,
            zipfile.BadZipFile, zlib.error) as exc:
        raise UpdateError("Invalid Studio portable archive") from exc
    tag = f"studio-v{product}"
    if build != studio_stamp(product):
        tag += f"-build.{build}"
    return Package(tag, product, build, gh.Asset(name, "", info.st_size, digest.hexdigest()))


def verify(dest, package):
    if _static_build(dest, package.product) != package.build:
        raise UpdateError("Unexpected build identity")
    python = python_for(dest)
    probe = """
import json, sys
from pathlib import Path
import bcrypt, nacl.bindings, numpy, paramiko, uvicorn
from mcp.server import Server
from operonsi import analysis, serve, __version__
from operonsi.version import DATA_SCHEMA, identity
from operonsi.transfer_usage import month
from src.web.v0.app import create_app
month()
if not Path(analysis.__file__).resolve().is_relative_to(Path.cwd()):
    raise ValueError("External package")
print(json.dumps([__version__, identity()]))
"""
    env = os.environ.copy()
    env.pop("OPERONSI_BUILD", None)
    result = subprocess.run([str(python), "-I", "-B", "-X", "utf8", "-c", probe], cwd=dest,
                            env=env, check=True, timeout=60, capture_output=True)
    expected = dict(version=package.product, product=package.product, build=package.build,
                    data_schema=version.DATA_SCHEMA)
    if json.loads(result.stdout) != [package.product, expected]:
        raise UpdateError("Unexpected runtime identity")


def prepare(client, package, directory, progress):
    archive = directory / package.asset.name
    client.download(package.asset, archive, expected_sha256=package.asset.sha256, progress=progress)
    if archive.stat().st_size != package.asset.size_bytes or gh.file_digest(archive) != package.asset.sha256:
        raise gh.DigestMismatch("Unexpected download")
    progress(package.asset.size_bytes, package.asset.size_bytes)
    dest = directory / "staged"
    unpack(archive, dest)
    verify(dest, package)
    return dest
