"""Per-run directory contract for analysis jobs.

Every submitted job owns exactly one run directory::

    <task_base>/results/req-<id>/
        graphs/    graph snapshot used for this run
        results/   operator and engine outputs
        reports/   agent/user written reports
        figures/   agent/user written figures
        work/      scratch space, never mirrored

The worker runs with ``cwd`` inside ``work/`` and receives the run directory
through ``--run-dir``.  Python-level writes outside that directory are rejected
by an audit hook, so a free-form ``out_dir`` parameter cannot scatter files
across the task folder or the workspace.
"""

from __future__ import annotations

import os
import re
import site
import sys
import tempfile
from pathlib import Path

RUN_SUBDIRS = ("graphs", "results", "reports", "figures", "work")
OUTPUT_SUBDIR = "results"
WORK_SUBDIR = "work"
GRAPHS_SUBDIR = "graphs"
WRITE_GUARD_ENV = "OPERONSI_WRITE_GUARD"


_WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")


def task_base_path(value, root=None) -> Path:
    """Resolve a task base directory for the host that runs the job.

    A graph may name a Windows base directory but execute on a POSIX host.
    Joining that string verbatim creates a drive-letter folder inside the
    workspace, so foreign drive-letter paths are mirrored to the base name
    of the task under the host workspace instead.
    """
    raw = str(value or ".")
    if os.name != "nt" and _WINDOWS_ABSOLUTE.match(raw):
        return (Path(root or os.getcwd()) / Path(raw.replace("\\", "/")).name).resolve()
    path = Path(raw)
    if not path.is_absolute():
        path = Path(root or os.getcwd()) / path
    return path.resolve()


def run_dir_for(task_base, key) -> Path:
    return (Path(task_base) / "results" / str(key)).resolve()


def ensure_run_skeleton(run_dir) -> dict:
    base = Path(run_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    paths = {name: (base / name) for name in RUN_SUBDIRS}
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    return {"run_dir": base,
            "output_dir": paths[OUTPUT_SUBDIR],
            "work_dir": paths[WORK_SUBDIR],
            "graphs_dir": paths[GRAPHS_SUBDIR],
            "reports_dir": paths["reports"],
            "figures_dir": paths["figures"]}


def run_environment(run_dir, task_dir=None) -> dict:
    base = Path(run_dir).resolve()
    environment = {
        "OPERONSI_RUN_DIR": str(base),
        "OPERONSI_OUTPUT_DIR": str(base / OUTPUT_SUBDIR),
        "OPERONSI_WORK_DIR": str(base / WORK_SUBDIR),
        "OPERONSI_GRAPHS_DIR": str(base / GRAPHS_SUBDIR),
        "OPERONSI_REPORTS_DIR": str(base / "reports"),
        "OPERONSI_FIGURES_DIR": str(base / "figures"),
        "OPERONSI_RUN_ID": base.name,
    }
    if task_dir:
        environment["OPERONSI_TASK_DIR"] = str(Path(task_dir).resolve())
    return environment


def assert_inside(path, root, *, label="write") -> Path:
    candidate = Path(path).resolve()
    base = Path(root).resolve()
    if candidate != base and base not in candidate.parents:
        raise PermissionError(
            f"{label} refused: {candidate} is outside the run directory {base}. "
            "Operators may only write below results/; scratch files belong in work/.")
    return candidate


_WRITE_EVENTS = {
    "open": (0,),
    "os.remove": (0,),
    "os.rename": (0, 1),
    "os.replace": (0, 1),
    "os.mkdir": (0,),
    "os.rmdir": (0,),
    "os.link": (0, 1),
    "os.symlink": (1,),
    "os.truncate": (0,),
    "os.chmod": (0,),
    "shutil.copyfile": (1,),
    "shutil.copytree": (1,),
    "shutil.move": (0, 1),
}


def _system_roots(run_dir) -> list:
    roots = []
    for value in (sys.prefix, sys.base_prefix, os.environ.get("MPLCONFIGDIR"),
                  os.environ.get("TEMP"), os.environ.get("TMP"), tempfile.gettempdir()):
        if value:
            roots.append(Path(str(value)))
    try:
        roots.extend(Path(part) for part in site.getsitepackages())
    except Exception:
        pass
    try:
        roots.append(Path(site.getusersitepackages()))
    except Exception:
        pass
    home = Path.home()
    for name in (".cache", ".conda", ".local", ".matplotlib", ".config", ".npm", ".jupyter"):
        roots.append(home / name)
    return roots


def _plain_path(value):
    """Strip a Windows extended-length prefix so both sides compare equal."""
    raw = os.fspath(value)
    if raw.startswith('\\\\?\\UNC\\'):
        raw = '\\\\' + raw[len('\\\\?\\UNC\\'):]
    elif raw.startswith('\\\\?\\'):
        raw = raw[len('\\\\?\\'):]
    return raw


def install_write_guard(run_dir, *, allow=(), mode=None):
    run_dir = Path(_plain_path(run_dir)).resolve()
    extra = [Path(_plain_path(item)).resolve() for item in allow if item]
    system = [Path(_plain_path(path)).resolve() for path in _system_roots(run_dir) if path]
    allowed = [run_dir, *extra, *system]
    mode = (mode or os.environ.get(WRITE_GUARD_ENV) or "strict").lower()
    if mode == "off":
        return None
    violations = []

    def _inside(path):
        try:
            # Windows long-path prefixes are the same files as their plain
            # spelling; both the allow-list root and the candidate must be
            # normalised, otherwise a prefixed scratch root never matches.
            candidate = Path(_plain_path(path)).resolve()
        except (OSError, ValueError, TypeError):
            return True
        for root in allowed:
            if candidate == root or root in candidate.parents:
                return True
        return False

    def _record(path):
        message = (f"write outside the run directory: {path} (allowed: {run_dir}); "
                   "results belong in results/, scratch files in work/")
        violations.append(message)
        try:
            target = run_dir / "work" / "write_guard.log"
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "a", encoding="utf-8") as stream:
                stream.write(message + "\n")
        except OSError:
            pass
        if mode == "warn":
            print("OperonSI warning: " + message, file=sys.stderr, flush=True)
            return
        raise PermissionError(message)

    def _hook(event, args):
        positions = _WRITE_EVENTS.get(event)
        if not positions:
            return
        if event == "open":
            path, open_mode = (list(args) + [None, None])[:2]
            if not open_mode or not any(char in str(open_mode) for char in "wax+"):
                return
        for index in positions:
            try:
                value = args[index]
            except (IndexError, TypeError):
                continue
            if isinstance(value, (bytes, str, os.PathLike)):
                if not _inside(value):
                    _record(os.fspath(value))

    sys.addaudithook(_hook)
    return violations


def execution_target(graph) -> str:
    """Return the execution kind a graph declares ('local' or 'ssh')."""
    runtime = graph.get("runtime") if isinstance(graph, dict) else getattr(graph, "runtime", None)
    if runtime is None:
        return "local"
    execution = (runtime.get("execution") if isinstance(runtime, dict)
                 else getattr(runtime, "execution", None)) or {}
    if isinstance(execution, dict):
        return str(execution.get("kind") or "local")
    return str(getattr(execution, "kind", "local") or "local")


def require_absolute_base(graph) -> None:
    """SSH workflows must name one absolute local task folder.

    The engine mirrors the local task folder into the remote workspace, so a
    relative value is ambiguous once it crosses hosts.  Fail before any file is
    copied instead of silently creating a folder under the workspace root.
    """
    if execution_target(graph) != "ssh":
        return
    base = graph.get("base_dir") if isinstance(graph, dict) else getattr(graph, "base_dir", None)
    raw = str(base or "").strip()
    if not raw:
        raise ValueError("ssh workflow requires base_dir to be an absolute local task path; got none")
    if not (Path(raw).is_absolute() or _WINDOWS_ABSOLUTE.match(raw) or raw.startswith("/")):
        raise ValueError(f"ssh workflow requires base_dir to be an absolute local task path; got {raw!r}")
