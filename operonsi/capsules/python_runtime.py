"""Prepare a declared Python asset for one operator (docs/protocol/capsule-run.md)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib

from ..bytecode import io_path
from ..graphs.bindings import _filename

_EXECUTABLE = "python.exe" if os.name == "nt" else "bin/python3"
# A runtime asset can contain one native distribution or distinct distributions
# for several platforms. Only the local distribution enters the run cache.
_PLATFORM = "windows" if os.name == "nt" else sys.platform
_PROBE = """
import sys, os, json, hashlib, zlib, importlib.util
compile(sys.stdin.buffer.read().decode('utf-8'), '<frozen operator>', 'exec')
if hasattr(sys, 'stdlib_module_names'):
    names = sys.stdlib_module_names
else:
    import pkgutil
    names = set(sys.builtin_module_names) | {m.name for m in pkgutil.iter_modules()}
missing = [name for name in names if importlib.util.find_spec(name) is None]
print(json.dumps([sys.implementation.name, list(sys.version_info[:3]), sys.executable,
                  sys.prefix, sys.base_prefix, sys.path, sorted(names), sorted(missing)]))
"""
_IMPORTS = """
import json, sys
for index, (name, member) in enumerate(json.loads(sys.stdin.buffer.read())):
    try:
        if member and member != "*":
            module = __import__(name, fromlist=(member,))
            getattr(module, member)
        else:
            __import__(name)
    except Exception:
        print(index)
        break
else:
    print(-1)
"""


def executable(directory: Path) -> Path:
    binary = directory / ".python" / _EXECUTABLE
    if os.name == "nt" and len(str(binary).encode("utf-16-le")) // 2 >= 259:
        return io_path(binary)
    return binary


def _probe(env, timeout, program, payload):
    directory = Path(env["HOME"])
    binary = executable(directory)
    return subprocess.run([str(binary), "-I", "-B", "-S", "-c", program],
                          executable=str(binary) if os.name == "nt" else None,
                          env=env, input=payload, capture_output=True, timeout=timeout,
                          cwd=directory if os.name != "nt" else None)


def verify_standard_imports(env, timeout, imports):
    """Probe the declared runtime before wheels or operator code per docs/protocol/capsule-run.md."""
    if not imports:
        return
    process = _probe(env, timeout, _IMPORTS, json.dumps(imports).encode())
    if process.returncode == 0:
        index = json.loads(process.stdout)
        if type(index) is int and index == -1:
            return
        if type(index) is int and 0 <= index < len(imports):
            name, member = imports[index]
            target = f"{name}.{member}" if member else name
            raise ValueError(f"standard library import unavailable: {target}")
    raise ValueError("cannot verify declared Python standard library imports")


def _unpack(stream, directory):
    with ZipFile(stream) as archive:
        entries = archive.infolist()
        if len(entries) > 65535 or sum(item.file_size for item in entries) > 1024 ** 3:
            raise ValueError("oversized Python runtime")
        prefix = "" if _EXECUTABLE in archive.namelist() else _PLATFORM + "/"
        if prefix + _EXECUTABLE not in archive.namelist():
            raise ValueError("missing Python runtime for this platform")
        root = directory / ".python"
        root.mkdir(mode=0o700)
        seen = set()
        for item in entries:
            name = item.filename.removesuffix("/")
            parts = name.split("/")
            if (item.orig_filename != item.filename or item.flag_bits & 1 or
                    item.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or len(parts) > 64 or
                    stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
                    or name.casefold() in seen):
                raise ValueError("invalid or duplicate Python runtime member")
            for part in parts:
                _filename(part, "Python runtime member")
            seen.add(name.casefold())
            if item.is_dir() or not name.startswith(prefix):
                continue
            path = root / name.removeprefix(prefix)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with archive.open(item) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            if name.removeprefix(prefix) == _EXECUTABLE:
                path.chmod(0o500)


def prepare(metadata, env, source, timeout):
    """Called after trust and asset checks. No Python from PATH or package installation."""
    requirement = metadata["python_runtime"]
    asset = next(a for a in metadata["assets"] if a["id"] == requirement["asset"])
    directory = Path(env["HOME"])
    try:
        with (directory / asset["mount"]).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != asset["selector"]["sha256"]:
                raise ValueError("cached runtime digest mismatch")
            stream.seek(0)
            _unpack(stream, directory)
    except (BadZipFile, EOFError, RuntimeError, OverflowError, zlib.error) as exc:
        raise ValueError("invalid Python runtime archive") from exc
    binary = executable(directory)
    process = _probe(env, timeout, _PROBE, source.encode("utf-8"))
    if process.returncode:
        raise ValueError("cannot prepare declared Python runtime or compile operator")
    try:
        name, version, program, prefix, base, paths, modules, missing = json.loads(process.stdout)
        wanted = [int(part) for part in requirement["version"].split(".")]
        # Windows can return both extended and ordinary names in one probe.
        root = io_path((directory / ".python").resolve())
        def isolated(path):
            if not isinstance(path, str) or not Path(path).is_absolute():
                return False
            relative = io_path(Path(path).resolve()).relative_to(root)
            return not {"site-packages", "dist-packages"} & {part.casefold() for part in relative.parts}

        if (name != "cpython" or type(version) is not list or len(version) != 3
                or not all(type(v) is int for v in version) or version[:len(wanted)] != wanted
                or io_path(Path(program).resolve()) != io_path(binary.resolve())
                or io_path(Path(prefix).resolve()) != root or io_path(Path(base).resolve()) != root
                or not isinstance(paths, list) or not paths
                or not all(isolated(path) for path in paths)
                or not isinstance(modules, list) or not all(isinstance(m, str) for m in modules)
                or not isinstance(missing, list) or not set(missing).issubset(modules)):
            raise ValueError
    except (ValueError, TypeError, OSError, RecursionError) as exc:
        raise ValueError("Python runtime does not match the declared version or isolated environment") from exc
    return tuple(version), frozenset(modules), frozenset(missing)
