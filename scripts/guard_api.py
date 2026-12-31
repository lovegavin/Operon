#!/usr/bin/env python3
"""API surface guard: the routes 6.0.0 acceptance requires exist as real decorators.

The guard parses `operonsi/control_api.py` with `ast` and requires an
``@app.<method>('<path>')`` decorator for every route.  A string that merely
mentions the path no longer passes (r10 code audit P1-6).
"""
from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("OPERONSI_GUARD_ROOT") or Path(__file__).resolve().parents[1])
CONTROL = ROOT / "operonsi" / "control_api.py"

REQUIRED = {
    "libraries/restore": "POST",
    "updates/check": "GET",
    "settings/network": "GET",
    "capabilities": "GET",
}


def declared_routes(source: str) -> set[tuple[str, str]]:
    tree = ast.parse(source)
    routes: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            func = decorator.func
            if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name):
                continue
            if func.value.id != "app" or func.attr not in {"get", "post", "put", "delete", "patch"}:
                continue
            if decorator.args and isinstance(decorator.args[0], ast.Constant):
                path = str(decorator.args[0].value)
                routes.add((func.attr.upper(), path))
    return routes


def main() -> int:
    routes = declared_routes(CONTROL.read_text(encoding="utf-8"))
    problems = []
    for suffix, method in REQUIRED.items():
        if not any(path.endswith("/api/v1/" + suffix) and verb == method
                   for verb, path in routes):
            problems.append(f"{method} /api/v1/{suffix} is not a declared route")
    if not (ROOT / "tests" / "test_libraries_restore.py").is_file():
        problems.append("restore acceptance test missing")
    if problems:
        print("FAIL guard_api")
        for problem in problems:
            print("-", problem)
        return 1
    print(f"PASS guard_api ({len(routes)} declared routes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
