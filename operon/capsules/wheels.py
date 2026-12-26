"""Preflight isolated Python dependencies per docs/protocol/capsule-run.md."""

from __future__ import annotations

import ast
from base64 import urlsafe_b64encode
import csv
from email.parser import BytesParser
import hashlib
import importlib.util
from io import StringIO
from pathlib import Path
import stat
import sys
import zipfile
import zlib

from packaging.metadata import Metadata
from packaging.tags import compatible_tags, parse_tag
from packaging.utils import canonicalize_name, parse_wheel_filename

from .sources import check_imports


def _members(archive):
    entries = archive.infolist()
    # Bound the work before decompressing source or parsing the metadata.
    if len(entries) >= 65535 or sum(e.file_size for e in entries) > 64 * 1024 * 1024:
        raise ValueError("oversized Python dependency")
    members = {}
    seen = set()
    for entry in entries:
        path = entry.filename
        name = path.removesuffix("/")
        if (path != entry.orig_filename or "\\" in path or ":" in path
                or any(part in ("", "..", ".") for part in name.split("/"))
                or name.casefold() in seen or entry.flag_bits & 1
                or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)):
            raise ValueError("invalid or duplicate wheel entry")
        seen.add(name.casefold())
        if not entry.is_dir():
            members[path] = entry
    return members


def _verified_files(archive, members, record):
    if record not in members:
        raise ValueError("missing wheel RECORD")
    rows = StringIO(archive.read(record).decode("utf-8"), newline="")
    pending = set(members)
    for name, digest, size in csv.reader(rows, strict=True):
        if name not in pending:
            raise ValueError("unexpected wheel RECORD entry")
        pending.remove(name)
        if name == record:
            if digest or size:
                raise ValueError("invalid wheel RECORD self-entry")
            continue
        algorithm, _, expected = digest.partition("=")
        if algorithm not in ("sha256", "sha384", "sha512") or size != str(members[name].file_size):
            raise ValueError("invalid wheel RECORD size or algorithm")
        payload = archive.read(members[name])
        actual = urlsafe_b64encode(hashlib.new(algorithm, payload).digest()).rstrip(b"=").decode()
        if actual != expected:
            raise ValueError("wheel RECORD digest mismatch")
        yield name, payload
    if pending:
        raise ValueError("incomplete wheel RECORD")


def _metadata(filename, info, files, python_version):
    if "METADATA" not in files or "WHEEL" not in files:
        raise ValueError("missing wheel metadata")
    meta = Metadata.from_email(files["METADATA"])
    project = canonicalize_name(meta.name)
    wheel = BytesParser().parsebytes(files["WHEEL"], headersonly=True)
    if (wheel.defects or wheel.get_all("Wheel-Version") != ["1.0"]
            or wheel.get_all("Root-Is-Purelib") != ["true"]):
        raise ValueError("expected a pure Python wheel")
    fields = wheel.get_all("Tag", [])
    if any(not isinstance(t, str) or len(t) > 255 or not t.endswith("-none-any") for t in fields):
        raise ValueError("invalid pure Python wheel tag")
    tags = {tag for field in fields for tag in parse_tag(field)}
    interpreter = f"cp{python_version[0]}{python_version[1]}"
    compatible = compatible_tags(python_version[:2], interpreter, platforms=["any"])
    if (tags.isdisjoint(compatible)
            or meta.requires_python and not meta.requires_python.contains(".".join(map(str, python_version)))):
        raise ValueError("incompatible Python dependency")
    identity = info.removesuffix(".dist-info")
    name, version, build, _ = parse_wheel_filename(identity + "-py3-none-any.whl")
    if build or (name, version) != (project, meta.version):
        raise ValueError("invalid wheel identity")
    if "-" in filename:
        name, version, _, advertised = parse_wheel_filename(filename)
        if (name, version, advertised) != (project, meta.version, tags):
            raise ValueError("wheel filename and metadata differ")
    elif canonicalize_name(filename.removesuffix(".whl")) != project:
        raise ValueError("invalid short wheel name")
    return project, meta


def _inspect(path, expected, python_version, stdlib_names):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("cached wheel digest mismatch")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            return _contents(path.name, archive, python_version, stdlib_names)


def _imports(tree, package):
    # Only unconditional module-level imports; optional branches run in the worker.
    for node in tree.body:
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if not node.level:
                yield node.module
            elif node.level > len(package):
                raise ValueError("invalid relative import in dependency")
            elif node.module:
                yield ".".join([*package[:len(package) + 1 - node.level], node.module])


def _contents(filename, archive, python_version, stdlib_names):
    members = _members(archive)
    info, = {name.split("/")[0] for name in members if name.split("/")[0].endswith(".dist-info")}
    headers, modules, packages, required = {}, set(), set(), set()
    for name, payload in _verified_files(archive, members, info + "/RECORD"):
        if name.startswith(info + "/"):
            if name in (info + "/METADATA", info + "/WHEEL"):
                headers[name.split("/")[1]] = payload
            continue
        if (name.split("/")[0].endswith(".data")
                or name.lower().endswith((".pyc", ".pyo", ".pyd", ".pth", ".so", ".dll", ".dylib"))):
            raise ValueError("unsupported wheel content")
        if not name.endswith(".py"):
            continue
        parts = name[:-3].split("/")
        if parts[-1] == "__init__":
            parts.pop()
            packages.add(".".join(parts))
        module = ".".join(parts)
        if (not parts or not all(part.isidentifier() for part in parts)
                or parts[0] in stdlib_names or module in modules):
            raise ValueError("invalid or conflicting Python module")
        tree = ast.parse(payload, name, feature_version=python_version[:2])
        compile(tree, name, "exec", dont_inherit=True)
        required.update(_imports(tree, parts if module in packages else parts[:-1]))
        modules.add(module)
    if not modules or any("." in m and m.rpartition(".")[0] not in packages for m in modules):
        raise ValueError("missing wheel module or package")
    project, meta = _metadata(filename, info, headers, python_version)
    return project, meta, modules, required


def validate_environment(directory: Path, wheels: dict[str, str], assets: list, source: str, *,
                         python_version: tuple[int, int, int] | None = None,
                         stdlib_names: frozenset[str] | None = None,
                         missing_stdlib: frozenset[str] | None = None) -> None:
    """Read only this operator's verified cache. Do not import or install its dependencies."""
    if python_version is None:
        python_version = sys.version_info[:3]
    if stdlib_names is None:
        stdlib_names = sys.stdlib_module_names
    full_version = ".".join(map(str, python_version))
    markers = {"implementation_name": "cpython", "implementation_version": full_version,
               "platform_python_implementation": "CPython", "python_full_version": full_version,
               "python_version": f"{python_version[0]}.{python_version[1]}"}
    distributions, available, roots, required = {}, set(), set(), set()
    for filename, expected in wheels.items():
        try:
            project, meta, modules, imports = _inspect(directory / filename, expected, python_version, stdlib_names)
        except (ValueError, SyntaxError, LookupError, ExceptionGroup, RuntimeError, OverflowError,
                EOFError, csv.Error, zipfile.BadZipFile, zlib.error) as exc:
            raise ValueError(f"invalid Python wheel: {filename}") from exc
        provided = {name.partition(".")[0] for name in modules}
        if project in distributions or not roots.isdisjoint(provided):
            raise ValueError("conflicting wheels in operator environment")
        distributions[project] = meta
        available.update(modules)
        roots.update(provided)
        required.update(imports)
    if any(name not in available and name.partition(".")[0] not in stdlib_names for name in required):
        raise ValueError("missing import in wheel dependency")
    for meta in distributions.values():
        for dependency in meta.requires_dist or ():
            if dependency.marker and not dependency.marker.evaluate(markers):
                continue
            supplied = distributions.get(canonicalize_name(dependency.name))
            if (dependency.url or dependency.extras or supplied is None
                    or supplied.version not in dependency.specifier):
                raise ValueError("missing or incompatible wheel dependency")
    try:
        tree = ast.parse(source, feature_version=python_version[:2])
    except (SyntaxError, OverflowError) as exc:
        raise ValueError("operator requires a different Python version") from exc
    check_imports(tree, assets, available=available, stdlib_names=stdlib_names)
    # The CPython catalog includes modules built only on other platforms.
    # Probe top-level names only, without importing packages or optional branches.
    required.update(_imports(tree, ()))
    for root in sorted({name.partition(".")[0] for name in required} & stdlib_names):
        if missing_stdlib is None:
            unavailable = importlib.util.find_spec(root) is None
        else:
            unavailable = root in missing_stdlib
        if unavailable:
            raise ValueError(f"standard library module unavailable: {root}")
