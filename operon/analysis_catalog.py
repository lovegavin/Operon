"""Read installed declarations and source together for docs/protocol/operator-library.md."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import re
import stat
import sys

from . import analysis_files as files
from .analysis import AnalysisError
from .bytecode import io_path
from .libraries.manifest import (
    LIBRARY_MANIFEST_FILE, LibraryError, operator_declaration, parse_manifest,
    validate_library_name, validate_library_version, validate_manifest,
)
from .libraries.package import DIGEST_FILE, WHEEL_DIST, canonical_json_bytes, payload_digest


def _names(folder, fd):
    return sorted(os.listdir(io_path(folder) if os.name == "nt" else fd))


def _read(path, fd):
    before = files._lstat(path, fd)
    if not files._regular(before):
        raise ValueError("Unexpected library file")
    with os.fdopen(files._open(path, fd, folder=False), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not files._regular(opened) or not os.path.samestat(before, opened):
            raise ValueError("Library file changed")
        content = stream.read()
        after = os.fstat(stream.fileno())
        if (not files._regular(after) or not os.path.samestat(after, files._lstat(path, fd))
                or opened.st_size != len(content) or after.st_size != len(content)
                or opened.st_mtime_ns != after.st_mtime_ns or opened.st_ctime_ns != after.st_ctime_ns):
            raise ValueError("Library file changed")
    return content


def _snapshot(data, name, release):
    """Read one pinned installation. Never reopen its entry module after validation."""
    parts = ("libraries", name, release)
    payload = {}
    with files._pinned_directory(data, parts) as (folder, fd, _):
        if (set(_names(folder, fd)) != {DIGEST_FILE, WHEEL_DIST}
                or not re.fullmatch(rb"[0-9a-f]{64}\r?\n", _read(folder / DIGEST_FILE, fd))):
            raise ValueError("Unexpected library installation")
        with files._pinned_directory(data, (*parts, WHEEL_DIST)) as (dist, parent, _):
            if _names(dist, parent) != [name]:
                raise ValueError("Unexpected library distribution")
        pending = [()]
        while pending:
            relative = pending.pop()
            with files._pinned_directory(data, (*parts, WHEEL_DIST, name, *relative)) as (path, parent, _):
                for child in _names(path, parent):
                    entry = path / child
                    info = files._lstat(entry, parent)
                    if not files._plain(info):
                        raise ValueError("Unexpected library link")
                    if stat.S_ISDIR(info.st_mode):
                        pending.append((*relative, child))
                    else:
                        payload["/".join((*relative, child))] = _read(entry, parent)

    document = parse_manifest(payload.pop(LIBRARY_MANIFEST_FILE))
    manifest = validate_manifest(document, payload)
    if (manifest["library"] != {"name": name, "version": release}
            or payload_digest(manifest, payload) != document.get("package_sha256")):
        raise ValueError("Installed library does not match its declared contents")
    operators = []
    for item in manifest["operators"]:
        module = item["entry"].rsplit(".", 1)[0].replace(".", "/")
        # validate_manifest established that exactly one of these variants exists.
        source = payload.get(module + ".py")
        if source is None:
            source = payload[module + "/__init__.py"]
        operators.append((operator_declaration(item), source.decode("utf-8"), item["title"]))
    modules = {path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
               for path in payload if path.endswith(".py")}
    return operators, modules


def _literal_imports(tree):
    """Match explicit standard loader names and literal targets without running source."""
    loaders = {"importlib": "import_module", "builtins": "__import__"}
    functions = {"__import__": "__import__"}
    modules = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in loaders:
                    modules[alias.asname or alias.name] = loaders[alias.name]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module in loaders:
            for alias in node.names:
                if alias.name == loaders[node.module]:
                    functions[alias.asname or alias.name] = alias.name
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        func = call.func
        if isinstance(func, ast.Name) and func.id in functions:
            loader = functions[func.id]
        elif (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
              and modules.get(func.value.id) == func.attr):
            loader = func.attr
        else:
            continue
        keywords = {keyword.arg: keyword.value for keyword in call.keywords}
        target = call.args[0] if call.args else keywords.get("name")
        if not isinstance(target, ast.Constant) or not isinstance(target.value, str):
            continue
        yield target.value
        if loader == "__import__":
            level = call.args[4] if len(call.args) > 4 else keywords.get("level")
            if isinstance(level, ast.Constant) and isinstance(level.value, int) and level.value > 0:
                yield "." + target.value
            members = call.args[3] if len(call.args) > 3 else keywords.get("fromlist")
            if isinstance(members, (ast.List, ast.Tuple)):
                for item in members.elts:
                    if isinstance(item, ast.Constant) and isinstance(item.value, str):
                        yield target.value + "." + item.value


def _needs_library(source, modules):
    """A frozen operator has one source file and no containing Python package."""
    tree = ast.parse(source)
    # A sibling may be missing, including in a package without __init__.py.
    # Use only namespaces present in this wheel, never the host's import paths.
    local = {name.partition(".")[0] for name in modules} - sys.stdlib_module_names

    def in_library(name):
        return name.partition(".")[0] in local

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.level or in_library(node.module)):
            return True
        if isinstance(node, ast.Import) and any(in_library(alias.name) for alias in node.names):
            return True
    return any(name.startswith(".") or in_library(name) for name in _literal_imports(tree))


def _children(data, parts, validate):
    try:
        with files._pinned_directory(data, parts) as (folder, fd, _):
            children = _names(folder, fd)
    except (AnalysisError, OSError, ValueError):
        return
    for child in children:
        try:
            yield validate(child)
        except LibraryError:
            continue


def select(data: Path, standalone: dict, *, requested=None, building=False):
    """Resolve only exact implementation identities. Conflicts affect their own key."""
    selected = dict(standalone)
    titles, ambiguous, incomplete = {}, set(), set()
    relevant = None if requested is None else {key[0].partition(".")[0] for key in requested}
    for name in _children(data, ("libraries",), validate_library_name):
        if relevant is not None and name not in relevant:
            continue
        for release in _children(data, ("libraries", name), validate_library_version):
            try:
                snapshot, modules = _snapshot(data, name, release)
            except (AnalysisError, LibraryError, KeyError, OSError, ValueError, RecursionError):
                continue
            for metadata, source, title in snapshot:
                key = metadata["name"], metadata["version"]
                if key in ambiguous or (requested is not None and key not in requested):
                    continue
                if building and _needs_library(source, modules):
                    incomplete.add(key)
                if key in selected:
                    previous, code = selected[key]
                    if source != code or canonical_json_bytes(metadata) != canonical_json_bytes(previous):
                        ambiguous.add(key)
                        del selected[key]
                    continue
                selected[key] = metadata, source
                titles[key] = title
    if incomplete and not ambiguous:
        key = min(incomplete)
        raise AnalysisError("build_failed",
                            f"{key[0]} {key[1]} requires library modules outside its source file")
    return selected, titles, ambiguous
