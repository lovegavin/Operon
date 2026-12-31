"""Dedicated interpreter environments for operators with conflicting pins."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path


def _manifest_root(root=None) -> Path | None:
    value = root if root is not None else os.environ.get("OPERONSI_LIBRARY_SOURCE")
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == "none":
        return None
    return Path(text).expanduser()


def _installed_library_manifest() -> Path | None:
    """The manifest persisted beside the installed, version-scoped library."""
    try:
        from .installation import library_root
        base = library_root()
    except Exception:
        base = None
    if base is None:
        return None
    candidate = Path(base) / "environments.json"
    return candidate if candidate.is_file() else None


def manifest_path(root=None) -> Path:
    """Return the active imported library manifest, else the application seed.

    An imported root wins even when the file is absent, so an old library tree
    never silently reports environments it did not declare. A root that does not
    exist yet means no library has been imported, so the installed library or the
    bundled seed applies. An empty or literal "None" root is treated as absent;
    installed applications have no source tree and used to fail on that string.
    """
    base = _manifest_root(root)
    if base is not None:
        seed = base / "operonsi/environments.json"
        installed = base / "environments.json"
        if seed.is_file():
            return seed
        if installed.is_file():
            return installed
        if base.exists():
            return seed
    installed = _installed_library_manifest()
    if installed is not None:
        return installed
    from .library_location import asset_path
    return asset_path('operonsi/environments.json')


def load(root=None) -> dict:
    path = manifest_path(root)
    if not path.is_file():
        return {}
    document = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(document, dict) or not isinstance(document.get('environments'), dict):
        raise ValueError(f"Invalid isolated environment manifest: {path}")
    return document['environments']


def _native_path(value) -> Path:
    """Strip Windows' extended-length prefix before spawning a child process.

    ``Path.resolve()`` can return an extended-length ``\\\\?\\`` path for an install root
    that was opened through a junction or a long path.  A child started from that
    form reports ``sys.prefix`` with the same prefix, and the OpenMM extension then
    fails to find its dependent DLLs.  Native paths behave correctly.
    """
    if os.name != 'nt':
        return Path(value)
    text = str(value)
    if text.startswith('\\\\?\\UNC\\'):
        return Path('\\\\' + text[8:])
    if text.startswith('\\\\?\\'):
        return Path(text[4:])
    return Path(text)


MARKER = 'operonsi-environment.json'
_MIGRATION_PENDING = '.migration-pending'
_ADOPTED: set[tuple[str, str]] = set()
_ADOPT_LOCK = threading.Lock()
# Cache directories that live next to environments but are not environments.
_ENVIRONMENT_CACHE_NAMES = frozenset({'packages', 'logs', 'progress', 'errors', 'external', 'mamba'})


def _interpreter(directory) -> Path | None:
    """Return one environment's interpreter, when the directory holds one."""
    directory = Path(directory)
    for layout in ('bin/python', 'Scripts/python.exe', 'python.exe'):
        candidate = directory / layout
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _installation_roots():
    """Return ``(layout, stable)`` for the running installation, when any."""
    from operonsi.installation import installed_root as _layout, stable_root as _stable
    try:
        layout = _layout()
    except Exception:  # pragma: no cover - a broken record must not hide the fallback
        layout = None
    try:
        stable = _stable()
    except Exception:  # pragma: no cover
        stable = None
    return layout, stable


def root() -> Path:
    """Return the stable directory that keeps isolated interpreters.

    Environments must survive application upgrades, so they always live in the
    stable root (``data/environments`` on desktop and managed layouts alike) and
    never inside the replaceable ``versions/<ver>`` or ``code-<id>`` tree.
    Directories an older build left in those trees are copied in once; the old
    tree is never deleted, so a failed copy leaves the source readable.
    """
    value = os.environ.get('OPERONSI_ENVIRONMENTS_ROOT')
    if value:
        return _native_path(Path(value).expanduser())
    layout, stable = _installation_roots()
    if stable is not None:
        target = _native_path(stable / 'environments')
        if layout is not None:
            _adopt_legacy_environments(target, layout)
        return target
    # Source checkouts and unbundled runtimes have no installation layout.
    from operonsi.installation import library_root as _version_library
    try:
        version_library = _version_library()
    except Exception:  # pragma: no cover
        version_library = None
    if version_library is not None:
        return version_library / 'environments'
    return _native_path(Path(sys.prefix).resolve().parent / 'external')


def _environment_sources(layout: Path):
    """Yield every legacy directory that may still hold isolated environments."""
    layout = Path(layout)
    candidates = []
    if layout.name == 'managed-v1':
        candidates.append(layout / 'environments')
        for code in sorted(layout.glob('code-*'), reverse=True):
            candidates.append(code / 'library' / 'environments')
            candidates.extend(sorted(code.glob('external/*')))
    else:
        candidates.append(layout / 'environments')
        candidates.append(layout / 'external')
        try:
            versions = sorted((layout / 'versions').iterdir(), reverse=True)
        except OSError:
            versions = []
        for version in versions:
            if version.is_dir():
                candidates.append(version / 'library' / 'environments')
    seen = set()
    for candidate in candidates:
        try:
            key = candidate.resolve()
        except OSError:
            continue
        if key in seen or not candidate.is_dir():
            continue
        seen.add(key)
        yield candidate


def _adopt_legacy_environments(target: Path, layout: Path) -> None:
    """Copy environments out of a replaceable code tree into the stable root once.

    The source is never removed: a failed copy leaves it readable and is listed
    in ``.migration-pending`` so the next start retries.  Nothing is reported as
    installed unless the stable root actually holds a working interpreter.
    """
    key = (str(target), str(layout))
    with _ADOPT_LOCK:
        if key in _ADOPTED:
            return
        _ADOPTED.add(key)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:  # pragma: no cover - an unwritable stable root must not crash startup
        return
    failed = []
    for source in _environment_sources(layout):
        if source == target:
            continue
        try:
            children = sorted(source.iterdir())
        except OSError:
            continue
        for child in children:
            try:
                if not child.is_dir() or child.name in _ENVIRONMENT_CACHE_NAMES:
                    continue
                if _interpreter(child) is None:
                    continue
                destination = target / child.name
                if _interpreter(destination) is not None:
                    # A version that adopted environments before 1.0.0 shipped had
                    # no state file; record it now so status and the library's
                    # per-environment metadata agree.
                    if not environment_marker(destination):
                        mark_environment(destination, migrated_from='legacy')
                    continue
                shutil.copytree(child, destination, dirs_exist_ok=True)
                mark_environment(destination, migrated_from=str(child))
            except OSError:
                failed.append(child.name)
                continue
    pending = target / _MIGRATION_PENDING
    try:
        if failed:
            pending.write_text(json.dumps(sorted(set(failed)), indent=2) + '\n', encoding='utf-8')
        else:
            pending.unlink(missing_ok=True)
    except OSError:  # pragma: no cover
        pass


def _marker(directory) -> dict:
    try:
        value = json.loads((Path(directory) / MARKER).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _fingerprint(directory: Path, python: Path | None) -> str:
    """Hash the interpreter identity plus its ``pyvenv.cfg`` links."""
    payload = {'interpreter': '', 'size': 0, 'mtime': 0, 'pyvenv': ''}
    if python is not None:
        try:
            payload['interpreter'] = python.relative_to(directory).as_posix()
            payload['size'] = python.stat().st_size
            payload['mtime'] = python.stat().st_mtime_ns
        except (OSError, ValueError):
            pass
    config = directory / 'pyvenv.cfg'
    try:
        if config.is_file():
            payload['pyvenv'] = hashlib.sha256(config.read_bytes()).hexdigest()
    except OSError:  # pragma: no cover
        pass
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode('utf-8')).hexdigest()


def mark_environment(directory, *, migrated_from=None, **extra) -> dict:
    """Write the per-environment state file that must survive an upgrade."""
    directory = Path(directory)
    python = _interpreter(directory)
    value = {
        'schema': 1,
        'installed': python is not None,
        'interpreter': python.relative_to(directory).as_posix() if python else '',
        'fingerprint': _fingerprint(directory, python),
        'migrated_from': str(migrated_from or ''),
        'updated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
    }
    value.update({key: item for key, item in extra.items() if item not in (None, '')})
    try:
        (directory / MARKER).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    except OSError:  # pragma: no cover - the marker is advisory
        pass
    return value


def environment_marker(directory) -> dict:
    """Return the recorded state for one environment directory."""
    return _marker(directory)


def describe(name: str, root=None) -> dict:
    value = load(root).get(name)
    if value is None:
        raise ValueError(f'unknown isolated environment: {name}')
    return value


def resolve(name: str) -> Path | None:
    """Return the interpreter of a declared environment, when it exists."""
    env_var = 'OPERONSI_ENV_' + name.upper()
    layouts = ('bin/python', 'Scripts/python.exe', 'python.exe')
    candidates = []
    if os.environ.get(env_var):
        candidates.append(Path(os.environ[env_var]).expanduser())
    base = root() / name
    candidates.extend(base / layout for layout in layouts)
    layout, _ = _installation_roots()
    if layout is not None:
        # A failed migration keeps the old tree readable: look there too so the
        # environment still works until the copy succeeds on a later start.
        for source in _environment_sources(layout):
            candidates.extend(source / name / layout for layout in layouts)
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return _native_path(path)
    return None


def _probe_cwd(python):
    """Neutral working directory outside the environment.

    Holding the environment as a probe's current directory blocks the
    installer from renaming it on Windows (WinError 5).
    """
    return tempfile.gettempdir()


def _probe_environment_variables(python: Path) -> dict[str, str]:
    """Run probes with the same DLL search directories as the real worker."""
    python = Path(str(python))
    env = os.environ.copy()
    for name in ('PYTHONPATH', 'PYTHONHOME'):
        env.pop(name, None)
    env['PYTHONNOUSERSITE'] = '1'
    base = python.parent.parent if python.parent.name.lower() in {'scripts', 'bin'} else python.parent
    folders = [python.parent, base, base / 'Library' / 'bin', base / 'bin']
    env['PATH'] = os.pathsep.join(
        [*(str(item) for item in folders if item.is_dir()), env.get('PATH', '')])
    libs = [item for item in (base / 'lib', base / 'lib64') if item.is_dir()]
    if libs:
        # Some environments (torch in particular) load the host libstdc++ before
        # numpy gets a chance to use the one shipped with the environment, which
        # turns a working environment into a probe failure.
        previous = env.get('LD_LIBRARY_PATH', '')
        env['LD_LIBRARY_PATH'] = os.pathsep.join(
            [*(str(item) for item in libs), *([previous] if previous else [])])
    return env


def probe(name: str, imports=None, root=None) -> tuple[bool, str, str]:
    entry = describe(name, root)
    resolved = resolve(name)
    python = Path(str(resolved)) if resolved is not None else None
    if python is None:
        return False, '', f'isolated environment {name!r} is not installed under {root() / name}'
    names = imports or entry.get('imports', [])
    script = ';'.join('import ' + module for module in names) or 'pass'
    env = _probe_environment_variables(python)
    result = subprocess.run([str(python), '-X', 'utf8', '-c', script], capture_output=True, text=True, errors='replace',
                            encoding='utf-8', timeout=300, env=env, cwd=_probe_cwd(python))
    if result.returncode:
        tail = (result.stderr or result.stdout).strip().splitlines()[-1:] or ['import failed']
        return False, str(python), tail[0]
    return True, str(python), ''


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description='Inspect isolated operator environments.')
    parser.add_argument('name', nargs='?')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    names = [args.name] if args.name else sorted(load())
    report = {}
    for name in names:
        ok, python, error = probe(name)
        report[name] = {'ok': ok, 'python': python, 'error': error}
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for name, value in report.items():
            print(('OK   ' if value['ok'] else 'FAIL ') + name, value['python'], value['error'])
    return 0 if all(value['ok'] for value in report.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())

import json
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import numpy as np


def code_root() -> Path:
    """Locate the checkout that provides both ``operonsi`` and ``src``.

    Managed installs copy the package into ``site-packages`` while the sources
    live in a sibling ``code-<digest>`` directory, so the package parent alone is
    not enough for the worker's ``PYTHONPATH``.
    """
    import os
    import sys
    import operonsi
    candidates = []
    if os.environ.get("OPERONSI_CODE_ROOT"):
        candidates.append(Path(os.environ["OPERONSI_CODE_ROOT"]))
    package = Path(operonsi.__file__).resolve()
    candidates.append(package.parent.parent)
    candidates.extend(Path(prefix) for prefix in sys.path if prefix)
    # Managed installs keep the sources beside the runtime (``versions/<v>`` or
    # ``managed-v1/code-<digest>``), never inside site-packages.
    for parent in package.parents:
        candidates.append(parent)
        try:
            candidates.extend(sorted(parent.glob("code-*")))
        except OSError:
            continue
    candidates.extend(Path(sys.prefix).resolve().parent.glob("code-*"))
    for candidate in candidates:
        # A wheel-only install ships ``operonsi`` and ``src`` side by side in
        # site-packages; that layout is the bridge's source tree and must be
        # accepted. Candidates without ``src/task`` are filtered below.
        if (candidate / "src/task").is_dir() and (candidate / "operonsi").is_dir():
            return candidate
    raise RuntimeError("cannot locate the OperonSI source tree for the environment bridge")


def _write_form(directory: Path, index: int, form) -> dict:
    from src.core.files import FileArtifact
    if isinstance(form, FileArtifact):
        meta = {"kind": "file", "format": form.format,
                "files": {str(key): str(value) for key, value in form.files.items()},
                "info": _jsonable(form.info),
                "fingerprints": {str(key): dict(value) for key, value in form.fingerprints.items()}}
        (directory / f"input{index}.json").write_text(json.dumps(meta), encoding="utf-8")
        return meta
    data_path = directory / f"input{index}.npy"
    np.save(data_path, np.asarray(form.data))
    meta = {"dims": list(form.dims), "labels": {k: dict(v) for k, v in form.labels.items()},
            "info": _jsonable(form.info), "axis_info": _jsonable(form.axis_info)}
    (directory / f"input{index}.json").write_text(json.dumps(meta), encoding="utf-8")
    return meta


def _jsonable(value):
    if hasattr(value, "mapping") and hasattr(value, "inverse"):
        return {"__labelencoder__": dict(value.mapping)}
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.generic):
        return _jsonable(value.item())
    if isinstance(value, np.ndarray):
        return _jsonable(value.tolist())
    if isinstance(value, float) and not np.isfinite(value):
        return {"__float__": str(value)}
    return value


def _artifacts_root() -> Path:
    """Where files produced by an isolated step live after the bridge exits."""
    configured = os.environ.get('OPERONSI_ARTIFACTS_DIR', '').strip()
    if configured:
        return Path(configured).expanduser()
    return Path.cwd() / '.operonsi-artifacts'


def _relocate_files(files, directory, outputs=None):
    """Copy files written inside the throw-away bridge directory somewhere stable."""
    if not files:
        return files
    try:
        root = Path(directory).resolve()
    except OSError:
        return files
    target = None
    moved = {}
    for role, value in files.items():
        try:
            path = Path(value).resolve()
        except OSError:
            moved[role] = value
            continue
        if not path.is_file() or root not in path.parents:
            moved[role] = str(path)
            continue
        if target is None:
            base = Path(outputs) if outputs else _artifacts_root()
            target = base / uuid.uuid4().hex
            target.mkdir(parents=True, exist_ok=True)
        destination = target / str(role) / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        moved[role] = str(destination)
    return moved


def _relocate_export(export, directory, outputs=None, artifacts_root=None):
    """Copy the native files an export reports out of the throw-away bridge directory.

    A step that publishes files without registering a ``FileArtifact`` (a designer returning
    its result files, for example) otherwise hands the pipeline a path inside the directory
    the bridge deletes on exit, so the next step finds nothing to export.  The files are
    re-homed under the artifact root and the export keeps the new paths.
    """
    if not isinstance(export, (dict, list)):
        return export
    try:
        root = Path(directory).resolve()
    except OSError:
        return export
    state = {"target": None}

    def target_for(name):
        if state["target"] is None:
            base = Path(outputs) if outputs else (Path(artifacts_root) if artifacts_root else _artifacts_root())
            state["target"] = base / uuid.uuid4().hex
            state["target"].mkdir(parents=True, exist_ok=True)
        destination = state["target"] / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        return destination

    def walk(value):
        if isinstance(value, dict):
            moved = {key: walk(item) for key, item in value.items()}
            reported = moved.get("path")
            if not isinstance(reported, str) or not reported:
                return moved
            try:
                path = Path(reported)
                resolved = (path if path.is_absolute() else Path.cwd() / path).resolve()
            except OSError:
                return moved
            if not resolved.is_file() or root not in resolved.parents:
                return moved
            destination = target_for(resolved.name)
            if destination != resolved:
                shutil.copy2(resolved, destination)
            moved["path"] = str(destination)
            if "filename" in moved:
                moved["filename"] = destination.name
            return moved
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value

    return walk(export)


def run_step(descriptor: dict, inputs, params: dict, python: Path, *, timeout: int = 3600, paths=(),
             outputs=None, lock=None, tools=None, cancel=None, artifacts_root=None, out_dir=None,
             exports=None, console=None):
    """Execute one step in ``python`` and return (form, export, console tail)."""
    with tempfile.TemporaryDirectory(prefix="envbridge-") as temporary:
        return _run_step(Path(temporary), descriptor, inputs, params, python, timeout=timeout, paths=paths,
                         outputs=outputs, lock=lock, tools=tools, cancel=cancel,
                         artifacts_root=artifacts_root, out_dir=out_dir, exports=exports, console=console)


def _execute(command, directory, python, paths, *, timeout, tools=None, cancel=None):
    """Run the bridge process, honouring a cancellation callback while it runs."""
    from types import SimpleNamespace
    from src.core.errors import StepError
    from .bytecode import executable_path
    env = worker_environment(python, paths, tools)
    # CreateProcess refuses a current directory beyond MAX_PATH (and also rejects
    # the extended-length spelling), so a deep bridge scratch directory falls
    # back to the interpreter's own short directory. The bridge receives the
    # scratch directory as an absolute argument, so semantics do not change.
    cwd = str(directory)
    if os.name == 'nt' and len(cwd) >= 240:
        cwd = str(Path(python).parent)
    executable = executable_path(python)
    if cancel is None:
        return subprocess.run(command, capture_output=True, text=True, errors='replace', encoding='utf-8',
                              executable=executable, timeout=timeout,
                              env=env, cwd=cwd)
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding='utf-8',
                               env=env, cwd=cwd, executable=executable)
    deadline = time.monotonic() + timeout
    while True:
        try:
            out, err = process.communicate(timeout=0.5)
            return SimpleNamespace(returncode=process.returncode, stdout=out, stderr=err)
        except subprocess.TimeoutExpired:
            if cancel():
                process.kill()
                process.communicate()
                raise StepError("Run cancelled by user")
            if time.monotonic() > deadline:
                process.kill()
                process.communicate()
                raise StepError(f"environment bridge timed out after {timeout}s")


TEMP_LIMIT = 75
"""Longest temp root that still leaves room for a multiprocessing manager socket.

``multiprocessing.Manager`` binds ``<temp>/pymp-XXXXXXXX/listener-XXXXXXXX``; the
Linux ``sun_path`` budget is 107 bytes, so a temp root past 75 characters makes
every manager-backed tool die with ``OSError: AF_UNIX path too long`` while the
parent only sees ``EOFError``.
"""

SHORT_TEMP_ROOTS = ('/tmp', '/var/tmp')


def short_temp_root(env=None) -> str | None:
    """Return a short temp root when the inherited one is too long to be safe."""
    values = os.environ if env is None else env
    longest = max((str(values.get(key) or '') for key in ('TMPDIR', 'TEMP', 'TMP')), key=len)
    if len(longest) <= TEMP_LIMIT or os.name == 'nt':
        return None
    for root in SHORT_TEMP_ROOTS:
        if os.path.isdir(root) and os.access(root, os.W_OK):
            return root
    return None


def worker_environment(python: Path, paths=(), tools=None) -> dict[str, str]:
    """Keep OS/DLL/download settings while isolating Python module resolution."""
    env = os.environ.copy()
    env.pop('PYTHONHOME', None)
    entries = [str(code_root())]
    entries.extend(str(value) for value in paths if value)
    env['PYTHONPATH'] = os.pathsep.join(entries)
    env['PYTHONNOUSERSITE'] = '1'
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    base = python.parent.parent if python.parent.name in {'bin', 'Scripts'} else python.parent
    paths = [python.parent, base / 'Scripts', base / 'Library/bin', base / 'bin']
    env['PATH'] = os.pathsep.join([*(str(p) for p in paths if p.is_dir()), env.get('PATH', '')])
    libs = [p for p in (base / 'lib', base / 'lib64') if p.is_dir()]
    if libs:
        previous = env.get('LD_LIBRARY_PATH', '')
        env['LD_LIBRARY_PATH'] = os.pathsep.join(
            [*(str(p) for p in libs), *([previous] if previous else [])]
        )
    # The bridge runs inside one isolated environment; library steps that need a
    # sibling environment (for example AlphaFold-2's own interpreter) resolve it
    # through the stable environments root, which must therefore travel with the
    # worker instead of being re-derived from sys.prefix.
    env.setdefault('OPERONSI_ENVIRONMENTS_ROOT', str(root()))
    short = short_temp_root(env)
    if short:
        # A job directory under the studio tree easily exceeds the AF_UNIX
        # budget once a tool nests its own socket inside TMPDIR.
        for key in ('TMPDIR', 'TEMP', 'TMP'):
            env[key] = short
    bindings = {str(name): str(value) for name, value in (tools or {}).items() if value}
    if bindings:
        # The bridge resolves tools from the server's managed environments; the
        # worker interpreter lives inside one of them and cannot see the others.
        env['OPERONSI_PACKED_TOOLS'] = json.dumps(bindings)
    return env


def _run_step(directory, descriptor, inputs, params, python, *, timeout, paths=(), outputs=None, lock=None, tools=None, cancel=None, artifacts_root=None, out_dir=None, exports=None, console=None):
    from src.core.errors import StepError
    request = {"entry_point": descriptor["entry_point"], "params": params, "inputs": [],
               "output_name": params.get("output") or descriptor.get("id")}
    if artifacts_root:
        # Files the step publishes must outlive this temporary directory: the pipeline reads
        # them again (export_results copies them out) after the bridge has returned.
        request["artifacts_root"] = str(artifacts_root)
    if out_dir is not None:
        # A step such as export_results resolves the native files an earlier step published
        # from reports under the task output root. The bridge directory is a temporary one,
        # so hand the real root over instead of letting the child guess.
        request["out_dir"] = str(out_dir)
    if exports:
        # The export registry is the parent runner's list; a consuming step has to see it or
        # native_results always answers "no matching original file".
        request["exports"] = exports
    for index, form in enumerate(inputs):
        request["inputs"].append(_write_form(directory, index, form))
    (directory / "request.json").write_text(json.dumps(request), encoding="utf-8")
    if lock:
        # The worker process never imports the pipeline runtime, so the reader table has to
        # travel with the request. Otherwise src.reader.pick_reader sees an empty registry.
        (directory / "readers.json").write_text(json.dumps(lock), encoding="utf-8")
    command = [str(python), "-m", "operonsi.env_worker", str(directory)]
    completed = _execute(command, directory, python, paths, timeout=timeout, tools=tools, cancel=cancel)
    if console is not None and completed.stdout:
        # The bridge captures the operator's own console output; surface it in
        # the job console exactly like an in-process step would.
        console.write(completed.stdout)
        console.flush()
    if completed.returncode:
        tail = (completed.stderr or completed.stdout).strip().splitlines()[-6:]
        raise StepError("environment bridge failed with exit code " + str(completed.returncode) + ": " + " | ".join(tail))
    message = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    if "error" in message:
        try:
            _log = Path(tempfile.gettempdir()) / 'operonsi-envbridge-error.log'
            _log.write_text(json.dumps({
                'python': str(python),
                'pythonpath': worker_environment(python, paths).get('PYTHONPATH', ''),
                'command': command,
                'cwd': str(directory),
                'returncode': completed.returncode,
                'stdout': completed.stdout,
                'stderr': completed.stderr,
                'error': message['error'],
                'descriptor': descriptor.get('id'),
            }, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception:
            pass
        raise StepError(message["error"])
    from src.core.forms import Form
    from operonsi.env_worker import _revive
    if message.get("kind") == "none":
        export = _relocate_export(_revive(message.get("export", {})), directory, outputs=outputs,
                                  artifacts_root=artifacts_root)
        return None, export, "\n".join((completed.stderr or "").strip().splitlines()[-4:])
    if message.get("kind") == "file":
        from src.core.files import FileArtifact
        placed = _relocate_files({str(key): str(value) for key, value in message["files"].items()},
                                 directory, outputs)
        form = FileArtifact(format=message["format"], files=placed,
                            info=_revive(message.get("info", {})), fingerprints={})
    else:
        data = np.load(directory / "output.npy", allow_pickle=False)
        form = Form(data=data, dims=message["dims"], labels=message["labels"],
                    info=_revive(message.get("info", {})), axis_info=message.get("axis_info", {}))
    return form, _revive(message.get("export", {})), "\n".join((completed.stderr or "").strip().splitlines()[-4:])


def _materialize_stream(chunks, stream):
    """Join streamed chunks so the out-of-process bridge can serialize one form.

    ``src.task.memory`` yields flat one-dimensional blocks; the stream carries
    the shape and metadata, so the bridge input is rebuilt here rather than
    silently ignoring the stream.  The bridge has no partial-serialization
    protocol, so this materializes the whole form.
    """
    import numpy as np
    from src.core.errors import StepError
    from src.core.forms import Form

    shape = tuple(stream.get("shape") or ())
    blocks = [np.asarray(chunk).reshape(-1) for chunk in chunks]
    data = np.concatenate(blocks) if blocks else np.empty(0, dtype=np.float64)
    if shape and data.size != int(np.prod(shape)):
        raise StepError(f"streamed input has {data.size} values but announced shape {shape}")
    data = data.reshape(shape) if shape else data
    metadata = stream.get("metadata") or {}
    dims = [str(value) for value in metadata.get("dims") or []]
    if not dims:
        dims = [f"dim{index}" for index in range(len(shape))]
    labels = {str(key): value for key, value in (metadata.get("labels") or {}).items()}
    return Form(data=data, dims=dims, labels=labels,
                info=metadata.get("info") or {}, axis_info=metadata.get("axis_info") or {})


def proxy_step(descriptor: dict, paths=(), lock=None):
    """Build a Step-compatible proxy that executes in the environment interpreter."""
    from src.task.step.base import Step
    from src.core.errors import StepError
    from .dependencies import find_tool
    _paths = tuple(paths)
    _lock = lock
    _tools = {name: find_tool(name) for name in ((descriptor.get("resources") or {}).get("external_tools") or [])}
    from copy import deepcopy as _deepcopy
    from operonsi_sdk.protocol import Descriptor as _Descriptor
    _declaration = {key: _deepcopy(value) for key, value in descriptor.items()
                    if key in _Descriptor.model_fields}

    class EnvironmentStep(Step):
        name = descriptor["id"]
        definition = descriptor
        version = str(descriptor.get("version") or "1.0.0")
        inputs_arity = descriptor.get("inputs_arity", 0)
        outputs = list(descriptor.get("outputs") or [])
        output_parameter = descriptor.get("output_parameter")
        parameters_schema = descriptor.get("parameters_schema")
        dependencies = descriptor.get("dependencies")
        dependency_imports = descriptor.get("dependency_imports")
        category = descriptor.get("category")
        icon = descriptor.get("icon")
        input_contracts = descriptor["contracts"]["inputs"]
        output_contract = descriptor["contracts"]["output"]
        # Mirror the SDK declaration: the class advertises streaming when the
        # package declares a stream memory mode, even though the bridge cannot
        # yet feed chunked input to an out-of-process step.
        supports_streaming = "stream" in (
            (descriptor.get("resources") or {}).get("memory_modes") or []
        )
        # The bridge validates streaming at run time; a subclass that rewrites
        # input contracts must not fail plugin registration up front.
        _bridge_proxy = True
        _environment = (descriptor.get("resources") or {}).get("environment")

        def __init__(self):
            self._export_data = {}

        def run(self, ctx, inputs):
            python = resolve(self._environment)
            if python is None:
                raise StepError(f"{descriptor['id']}: isolated environment {self._environment!r} is not installed")
            task_dir = getattr(ctx, "task_dir", None)
            cancel = None
            if task_dir is not None:
                marker = Path(task_dir) / "cancel.requested"

                def cancel(marker=marker):
                    return marker.exists()
            out_dir = getattr(ctx, "out_dir", None)
            artifacts_root = Path(out_dir) / "artifacts" if out_dir is not None else None
            # Older environment interpreters still ship the previous bridge that only
            # serialized ``params["output"]``; hand the resolved name over explicitly so
            # both sides agree on the key the runner expects.
            if self.output_parameter:
                params = {**ctx.step_params, "output": ctx.step_params.get("output") or self.name}
            else:
                params = dict(ctx.step_params)
            form, export, tail = run_step(descriptor, inputs, params, python,
                                          timeout=int(ctx.step_params.get("timeout_seconds", 3600)) + 60,
                                          paths=_paths, lock=_lock, tools=_tools, cancel=cancel,
                                          artifacts_root=artifacts_root, out_dir=out_dir,
                                          exports=getattr(ctx, "artifacts", {}).get("exports"),
                                          console=sys.stdout)
            # The parameter names the output only when the workflow overrides
            # it; otherwise the step's declared id is the output key, exactly
            # like an in-process step. Registering nothing here made the runner
            # report "declared output ... but did not register it" for every
            # environment step that relied on the default name.
            name = ctx.step_params.get("output") or self.name
            if form is not None:
                ctx[name] = form
            self._export_data = export
            if tail:
                print(tail, file=sys.stderr)

        def run_stream(self, ctx, stream):
            chunks = list(stream.get("chunks") or [])
            self.run(ctx, [_materialize_stream(chunks, stream)])

        def export(self, ctx):
            return self._export_data

    EnvironmentStep._declaration = _declaration
    return EnvironmentStep
