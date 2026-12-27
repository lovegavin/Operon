"""Collect operator source without importing it, per docs/protocol/capsule.md."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import re
import sys


@dataclass(frozen=True)
class SourceTree:
    entry: str
    files: dict[str, str]


_PATH = re.compile(r"(?:[a-zA-Z_]\w*/)*[a-zA-Z_]\w*\.py", re.ASCII)


def entry_text(source: str | SourceTree) -> str:
    return source.files[source.entry] if isinstance(source, SourceTree) else source


def _loader_targets(tree, *, nodes=None):
    """Identify direct standard loader calls without evaluating their arguments."""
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
    for call in ast.walk(tree) if nodes is None else nodes:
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
        if (not isinstance(target, ast.Constant) or not isinstance(target.value, str)
                or None in keywords or any(isinstance(a, ast.Starred) for a in call.args)):
            raise ValueError("cannot determine dynamic import target")
        if loader == "__import__":
            level = call.args[4] if len(call.args) > 4 else keywords.get("level")
            if level is not None and (not isinstance(level, ast.Constant) or level.value != 0):
                raise ValueError("cannot freeze dynamic relative import")
        yield target.value


def _dependencies(assets):
    # A file requirement alone (e.g. rates.csv) doesn't declare a Python package.
    # This checks only the declaration, never wheel contents or the host environment.
    names = set()
    for item in assets:
        filename = item["mount"]
        if filename.endswith(".whl"):
            from packaging.utils import InvalidWheelFilename, parse_wheel_filename

            names.add(item["id"])
            try:
                project, _, _, _ = parse_wheel_filename(filename)
            except InvalidWheelFilename:
                continue  # An existing declaration may use a short mount such as ledger_rates.whl.
            names.add(project.replace("-", "_"))
    return names


def check_imports(tree, assets, *, package=(), local=frozenset(), available=None,
                  stdlib_names=sys.stdlib_module_names):
    """Resolve absolute names the same way on the builder and the receiving root."""
    external = _dependencies(assets)

    def library(name):
        root = name.partition(".")[0]
        if root in stdlib_names:
            return False
        if root in local:
            if root in external:
                raise ValueError("ambiguous local and external module")
            return True
        if root not in external:
            raise ValueError("missing source or undeclared external module")
        if available is not None and name not in available:
            raise ValueError("missing module in operator environment")
        return False

    for name in _loader_targets(tree):
        if name.startswith(".") or library(name):
            raise ValueError("cannot freeze dynamic library import")
    references = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if library(alias.name):
                    references.append((alias.name, ()))
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if node.level:
                if node.level > len(package):
                    raise ValueError("relative import outside operator package")
                base = package[:len(package) + 1 - node.level]
                name = ".".join([*base, name] if name else base)
            elif not library(name):
                continue
            if any(a.name == "*" for a in node.names):
                raise ValueError("cannot determine wildcard library imports")
            references.append((name, tuple(a.name for a in node.names)))
    return references


def collect(entry: str, payload: dict, *, assets=(), other_entries=()) -> str | SourceTree:
    """Follow explicit Python imports in the verified bytes, never the host import path."""
    if not _PATH.fullmatch(entry) or entry not in payload:
        raise ValueError("missing or invalid operator entry path")
    local = {n.removesuffix(".py").partition("/")[0] for n in payload if n.endswith(".py")}
    found = {}
    pending = [entry]
    folded = set()
    local_imports = False

    def module(stem):
        file, package = stem + ".py", stem + "/__init__.py"
        if file in payload and package in payload:
            raise ValueError("ambiguous Python module")
        if file in payload:
            return file
        if package in payload:
            return package
        return None

    while pending:
        path = pending.pop()
        if path in found:
            continue
        if (not _PATH.fullmatch(path) or path.casefold() in folded
                or path in other_entries and path != entry):
            raise ValueError("invalid or conflicting operator module")
        folded.add(path.casefold())
        parts = path.split("/")
        package = parts[:-1]
        for depth in range(1, len(package) + 1):
            parent = module("/".join(package[:depth]))
            if parent:
                if not parent.endswith("/__init__.py"):
                    raise ValueError("expected a package for parent module")
                pending.append(parent)
        text = payload[path]
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        if type(text) is not str:
            raise ValueError("expected Python source text")
        found[path] = text
        try:
            tree = ast.parse(text, path)
            compile(tree, path, "exec", dont_inherit=True)
        except (SyntaxError, OverflowError, RecursionError) as error:
            raise ValueError("invalid Python module") from error
        for name, members in check_imports(tree, assets, package=package, local=local):
            local_imports = True
            stem = name.replace(".", "/")
            target = module(stem)
            if target:
                pending.append(target)
            elif not members:
                raise ValueError("missing imported library module")
            # A plain module provides attributes. For a package or namespace
            # require explicit child modules rather than guessing its exports.
            if not target or target.endswith("/__init__.py"):
                for member in members:
                    child = module(stem + "/" + member)
                    if not child:
                        raise ValueError("missing or indeterminate package member")
                    pending.append(child)
    # Empty namespace markers carry no code for a standalone implementation.
    if not local_imports and all(n == entry or not text for n, text in found.items()):
        return found[entry]
    if len(found) == 1:
        raise ValueError("operator entry depends on its own module")
    return SourceTree(entry, found)
