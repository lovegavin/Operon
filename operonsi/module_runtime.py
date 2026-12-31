"""Execute runtime module interpreters declared by a root; the root never imports module code."""

from __future__ import annotations
import json, os, subprocess, sys
from pathlib import Path


class ModuleRuntimeError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _dirs(root, module):
    base = Path(root) / "modules" / module
    return sorted((p for p in base.iterdir() if p.is_dir()), reverse=True) if base.is_dir() else []


def run_external(root, module, version, kind, payload):
    dirs = [p for p in _dirs(root, module) if p.name == version] if version else _dirs(root, module)
    directory = next((p for p in dirs if (p / "module.json").is_file()), None)
    if directory is None:
        raise ModuleRuntimeError("module_not_found", "no runtime module: " + str(module))
    spec = json.loads((directory / "interpreter.json").read_text(encoding="utf-8"))
    argv = [sys.executable if item == "{python}" else str(item) for item in spec["entry"]]
    plan = {"module": module, "version": directory.name, "kind": kind, "payload": dict(payload)}
    env = dict(os.environ, OPERONSI_ROOT=str(root), OPERONSI_MODULE=module, OPERONSI_VERSION=directory.name)
    try:
        proc = subprocess.run(argv, input=json.dumps(plan), capture_output=True, text=True,
                              cwd=str(directory), env=env, timeout=float(spec.get("timeout", 60)))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ModuleRuntimeError("module_unavailable", str(error))
    if proc.returncode != 0:
        raise ModuleRuntimeError("module_failed", (proc.stderr or proc.stdout or "interpreter failed").strip()[:2000])
    try:
        return json.loads(proc.stdout or "{}")
    except ValueError:
        raise ModuleRuntimeError("module_failed", "interpreter output is not JSON: " + proc.stdout[:500])
