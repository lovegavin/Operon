"""Preflight isolated Python dependencies per docs/protocol/capsule-run.md."""

from __future__ import annotations

import ast
from base64 import urlsafe_b64encode
import csv
import dis
from email.parser import BytesParser
import hashlib
from io import StringIO
import os
from pathlib import Path
import stat
import sys
import zipfile
import zlib

from packaging.metadata import Metadata
from packaging.tags import compatible_tags, parse_tag
from packaging.utils import canonicalize_name, parse_wheel_filename

from .sources import _loader_targets, check_imports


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


def _handles_missing_import(handler):
    if any(isinstance(statement, ast.Raise) for statement in handler.body):
        return False
    kind = handler.type
    errors = kind.elts if isinstance(kind, ast.Tuple) else (kind,)
    return any(isinstance(exc, ast.Name) and exc.id in {"ImportError", "ModuleNotFoundError"} for exc in errors)


def _bindings(tree):
    """Top-level names and explicit aliases, without importing the module."""
    names = {}
    for statement in tree.body:
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                name = alias.name.partition(".")[0]
                names[alias.asname or name] = alias.name if alias.asname else name
        elif isinstance(statement, ast.ImportFrom) and statement.module:
            for alias in statement.names:
                origin = None if statement.level else f"{statement.module}.{alias.name}"
                names[alias.asname or alias.name] = origin
        elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[statement.name] = None
        elif isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None:
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            names.update((target.id, None) for target in targets if isinstance(target, ast.Name))
    return names


def _branch(test, names):
    # Only recognize literal guards on the executing platform. An unknown
    # condition leaves both branches subject to the dependency checks.
    def origin(node):
        if isinstance(node, ast.Name):
            return names.get(node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            return f"{names.get(node.value.id)}.{node.attr}"

    if isinstance(test, ast.Constant):
        return bool(test.value)
    if origin(test) == "typing.TYPE_CHECKING":
        return False
    if (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.Eq, ast.NotEq))
            and isinstance(test.comparators[0], ast.Constant)):
        actual = {"sys.platform": sys.platform, "os.name": os.name}.get(origin(test.left))
        if actual is not None:
            return (actual == test.comparators[0].value) == isinstance(test.ops[0], ast.Eq)


def _required_nodes(tree, names):
    # Inspect deferred code without importing a dependency. An explicit fallback
    # for an unavailable platform module may run inside the isolated worker.
    pending = [(tree, False)]
    while pending:
        node, optional = pending.pop()
        if isinstance(node, (ast.Try, ast.TryStar)) and any(map(_handles_missing_import, node.handlers)):
            pending.extend((child, True) for child in node.body)
            children = [*node.handlers, *node.orelse, *node.finalbody]
        elif isinstance(node, ast.If) and (active := _branch(node.test, names)) is not None:
            children = node.body if active else node.orelse
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and optional:
            # An exception handler around a definition cannot catch imports when the function runs.
            body = [node.body] if isinstance(node, ast.Lambda) else node.body
            pending.extend((child, False) for child in body)
            continue
        else:
            children = ast.iter_child_nodes(node)
        pending.extend((child, optional) for child in children)
        if not optional and isinstance(node, (ast.Import, ast.ImportFrom, ast.Call)):
            yield node


def _imports(tree, package, names, members=None):
    nodes = list(_required_nodes(tree, names))
    for target in _loader_targets(tree, nodes=nodes):
        yield target, ""
    for node in nodes:
        if isinstance(node, ast.Import):
            yield from ((alias.name, "") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if not node.level:
                for alias in node.names:
                    yield node.module, alias.name
            elif node.level > len(package):
                raise ValueError("invalid relative import in dependency")
            else:
                base = ".".join(package[:len(package) + 1 - node.level])
                if node.module:
                    for alias in node.names:
                        yield f"{base}.{node.module}", alias.name
                else:
                    # "from . import x" can name a package attribute or a submodule.
                    members.update(f"{base}.{a.name}" for a in node.names if a.name != "*")


def _exports(code, package):
    """Inspect module-level stores without running wheel initializers in the root."""
    names = {"__builtins__", "__cached__", "__doc__", "__file__", "__loader__",
             "__name__", "__package__", "__spec__"}
    if package:
        names.add("__path__")
    names.update(i.argval for i in dis.get_instructions(code) if i.opname in {"STORE_NAME", "STORE_GLOBAL"})
    return names


def _contents(filename, archive, python_version, stdlib_names):
    members = _members(archive)
    info, = {name.split("/")[0] for name in members if name.split("/")[0].endswith(".dist-info")}
    headers, modules, packages, required = {}, {}, set(), set()
    attributes, relative = set(), set()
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
        code = compile(tree, name, "exec", dont_inherit=True)
        names = _bindings(tree)
        if module in packages:
            attributes.update(f"{module}.{name}" for name in names)
        required.update(_imports(tree, parts if module in packages else parts[:-1], names, relative))
        modules[module] = _exports(code, module in packages)
    required.update((module, "") for module in relative - attributes)
    if not modules or any("." in m and m.rpartition(".")[0] not in packages for m in modules):
        raise ValueError("missing wheel module or package")
    project, meta = _metadata(filename, info, headers, python_version)
    return project, meta, modules, required


def validate_environment(directory: Path, wheels: dict[str, str], assets: list, source: str, *,
                         python_version: tuple[int, int, int], stdlib_names: frozenset[str],
                         missing_stdlib: frozenset[str]) -> list[tuple[str, str]]:
    """Check wheels and imports before execution per docs/protocol/capsule-run.md."""
    full_version = ".".join(map(str, python_version))
    markers = {"implementation_name": "cpython", "implementation_version": full_version,
               "platform_python_implementation": "CPython", "python_full_version": full_version,
               "python_version": f"{python_version[0]}.{python_version[1]}"}
    distributions, available, roots, required = {}, {}, set(), set()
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
    required.update(_imports(tree, (), _bindings(tree)))
    standard = []
    for name, member in sorted(required):
        root = name.partition(".")[0]
        if root in stdlib_names:
            if root in missing_stdlib:
                raise ValueError(f"standard library module unavailable: {root}")
            standard.append((name, member))
        elif name not in available:
            raise ValueError(f"missing import in wheel dependency: {name}")
        elif (member and member != "*" and member not in available[name]
              and f"{name}.{member}" not in available):
            raise ValueError(f"missing import in wheel dependency: {name}.{member}")
    return standard
