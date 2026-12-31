"""Session-scoped dependency readiness. Successful checks never expire by time.

Dependency installation publishes immutable directories, never changes the
running interpreter, and keeps shared versions constrained. Conflicts use a
private target and subprocess with the same Python executable.
Only dependency requirements, implementation code or execution paths invalidate
a successful check. Parameter and presentation edits do not.
"""
from copy import deepcopy
from hashlib import sha256
import importlib
from importlib import metadata
import json
import os
import subprocess
import tempfile
from pathlib import Path
import sys
import threading
from datetime import datetime, timezone

from packaging.requirements import Requirement
from operonsi.bytecode import io_path


def find_tool(name, environment=None):
    """Resolve an external tool from PATH or any managed environment bin directory."""
    packed = os.environ.get('OPERONSI_PACKED_TOOLS')
    if packed is not None:
        selected = json.loads(packed).get(name)
        return selected if selected and Path(selected).is_file() else None
    import shutil
    found = shutil.which(name)
    if found:
        return found
    import sys
    roots = [Path(sys.prefix) / 'bin', Path(sys.prefix) / 'Scripts']
    managed = Path(sys.prefix).resolve().parent
    roots.extend(sorted(managed.glob('env-*/bin')))
    roots.extend(sorted(managed.glob('env-*/Scripts')))
    # Named environments live in <managed>/environments/<name>/bin.
    roots.extend(sorted(managed.glob('environments/*/bin')))
    roots.extend(sorted(managed.glob('environments/*/Scripts')))
    if environment:
        from operonsi import environments as _environments
        for candidate_root in (_environments.root(), managed / 'environments'):
            base = Path(candidate_root) / str(environment)
            roots.extend([base, base / 'bin', base / 'Scripts'])
            roots.extend(sorted(base.glob('envs/*/bin')))
    for root in roots:
        candidate = root / name
        if candidate.is_file():
            if os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def scope():
    """Temporarily restrict dependency checks to a declared id list.

    ``OPERONSI_DEPENDENCY_SCOPE`` (comma separated) wins; otherwise
    ``~/.config/operonsi/dependency_scope.json`` (list of ids) is used. An empty
    or missing scope means the full library.
    """
    import os
    value = os.environ.get('OPERONSI_DEPENDENCY_SCOPE', '').strip()
    if value:
        return {item.strip() for item in value.split(',') if item.strip()}
    path = Path(os.path.expanduser('~/.config/operonsi/dependency_scope.json'))
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            return {str(item) for item in data if str(item).strip()}
        except Exception:
            return set()
    return set()


def _probe_cwd(python):
    """Neutral working directory outside the environment.

    A probe must never hold the environment directory as its current directory:
    Windows refuses to rename a directory that is a live process working
    directory, which made an environment refresh fail with WinError 5 while a
    readiness probe was running. The temporary directory is empty, so -c cannot
    import a stray package from it either.
    """
    return tempfile.gettempdir()


def probe_environment(entry_id, environment, imports):
    """Check an operator that declares a dedicated interpreter environment."""
    from operonsi.environments import resolve, _native_path
    from operonsi import environment_install
    resolved = resolve(environment)
    python = _native_path(resolved) if resolved is not None else None
    if python is not None:
        try:
            installation = environment_install.state(environment)
        except Exception:
            installation = {}
        if installation.get('status') == 'installing':
            return {'status': 'failed',
                    'error': f'isolated environment {environment!r} is still being installed; '
                             'wait for it to become ready before checking this operator',
                    'environment': str(python)}
        if installation.get('status') == 'incomplete':
            return {'status': 'failed',
                    'error': f'isolated environment {environment!r} is incomplete: '
                             f'{installation.get("error") or "declared dependencies are missing"}',
                    'environment': str(python)}
    if python is None:
        return {'status': 'failed',
                'error': f'isolated environment {environment!r} is not installed; '
                         f'configure OPERONSI_ENV_{environment.upper()} with its Python executable '
                         'or use Linux server environment repair (docs/agent_environment_repair.md)'}
    names = imports or []
    script = ';'.join(f'import {name}' for name in names) or 'pass'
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
        # A probe that imports torch first makes the host libstdc++ sticky, so
        # numpy's own copy can no longer be resolved and a ready environment
        # looks broken. Put the environment libraries in front of the host.
        previous = env.get('LD_LIBRARY_PATH', '')
        env['LD_LIBRARY_PATH'] = os.pathsep.join(
            [*(str(item) for item in libs), *([previous] if previous else [])])
    result = subprocess.run([str(python), '-X', 'utf8', '-c', script], capture_output=True, text=True, errors='replace',
                            encoding='utf-8', timeout=300, env=env, cwd=_probe_cwd(python))
    if result.returncode:
        detail = result.stderr or result.stdout or ''
        tail = detail.strip().splitlines()[-3:] or ['import failed']
        return {'status': 'failed', 'error': f'{environment}: ' + ' | '.join(tail),
                'environment_python': str(python), 'command': f'{python} -c {script!r}',
                'stderr': (result.stderr or '')[-2000:]}
    return {'status': 'passed', 'error': '', 'environment': str(python)}


def probe(entries):
    results = {}
    for entry in entries:
        resources = entry.get('resources') or {}
        tools = resources.get('external_tools') or []
        if tools:
            environment = resources.get('environment')
            missing = [name for name in tools if find_tool(name, environment) is None]
            if environment:
                from operonsi.environments import resolve as _resolve
                if _resolve(environment) is None:
                    results[entry['id']] = {
                        'status': 'failed',
                        'error': f'isolated environment {environment!r} is not installed; '
                                 'prepare it before running this operator'}
                    continue
            results[entry['id']] = {'status': 'failed' if missing else 'passed',
                                    'error': ', '.join(f'{name}: not on PATH' for name in missing)}
            continue
        environment = (entry.get('resources') or {}).get('environment')
        if environment:
            results[entry['id']] = probe_environment(entry['id'], environment,
                                                     entry.get('dependency_imports', []))
            continue
        errors = []
        queue = list(entry.get('dependencies', []))
        seen = set()
        while queue:
            value = queue.pop()
            if value in seen:
                continue
            seen.add(value)
            req = Requirement(value)
            if req.marker and not req.marker.evaluate():
                continue
            try:
                version = metadata.version(req.name)
                if req.specifier and not req.specifier.contains(version, prereleases=True):
                    errors.append(f'{req}: installed {version}')
                # Validate enabled extras and transitive metadata without
                # importing arbitrary parsers in the HTTP process.
                for child in metadata.requires(req.name) or []:
                    dependency = Requirement(child)
                    if not dependency.marker or any(dependency.marker.evaluate({'extra': extra}) for extra in ['', *req.extras]):
                        dependency.marker = None
                        queue.append(str(dependency))
            except metadata.PackageNotFoundError:
                errors.append(f'{req}: not installed')
        if not errors:
            for name in entry.get('dependency_imports', []):
                try:
                    importlib.import_module(name)
                except Exception as exc:
                    errors.append(f'{name}: {type(exc).__name__}: {exc}')
        results[entry['id']] = {'status': 'failed' if errors else 'passed', 'error': '\n'.join(errors)}
    return results


def inspect_environment(python, entries, directory):
    from operonsi.plugins import run_process
    import tempfile
    directory = io_path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='dependency-', dir=directory) as tmp:
        request, response = Path(tmp) / 'request.json', Path(tmp) / 'response.json'
        request.write_text(json.dumps(entries), encoding='utf-8')
        run_process([python, '-m', 'operonsi.dependencies', request, response], timeout=180)
        return json.loads(response.read_text(encoding='utf-8'))


class DependencySession:
    def __init__(self, manager, *, inspector=inspect_environment):
        self.manager, self.inspector = manager, inspector
        self.entries = {}
        self.lock = threading.RLock()
        self.running = False
        self.cancel = threading.Event()
        self.log = manager.directory.parent / 'logs/dependencies.jsonl'

    def sync(self, state):
        from operonsi.plugins import active_descriptors
        with self.lock:
            current = {}
            for descriptor in active_descriptors(state):
                identity = {k: descriptor.get(k) for k in ('id', 'kind', 'version', 'entry_point', 'implementation', 'dependencies', 'dependency_imports', 'execution')}
                identity['implementation'] = {k: v for k, v in (descriptor.get('implementation') or {}).items() if k not in {'declaration_sha', 'sha256'}}
                resources = descriptor.get('resources') or {}
                identity['r'] = resources.get('r')
                identity['resources'] = {key: resources.get(key) for key in ('environment', 'external_tools')}
                fingerprint = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
                old = self.entries.get(descriptor['id'], {})
                current[descriptor['id']] = old if old.get('fingerprint') == fingerprint else {
                    'id': descriptor['id'], 'title': descriptor['title'], 'fingerprint': fingerprint,
                    'status': 'unchecked', 'error': '', 'execution': descriptor.get('execution', {'mode': 'shared'}),
                    'dependencies': descriptor.get('dependencies', []),
                    'dependency_imports': descriptor.get('dependency_imports', []),
                    'resources': {key: (descriptor.get('resources') or {}).get(key)
                                  for key in ('environment', 'external_tools')},
                    'r': (descriptor.get('resources') or {}).get('r')}
            allowed = scope()
            if allowed:
                current = {key: value for key, value in current.items() if key in allowed}
            self.entries = current

    def snapshot(self):
        with self.lock:
            return {'running': self.running, 'entries': deepcopy(list(self.entries.values()))}

    def _update(self, ids, status, error=''):
        with self.lock:
            for key in ids:
                self.entries[key].update(status=status, error=error)
                record = {**self.entries[key], 'time': datetime.now(timezone.utc).isoformat()}
                io_path(self.log.parent).mkdir(parents=True, exist_ok=True)
                with io_path(self.log).open('a', encoding='utf-8') as output:
                    output.write(json.dumps(record, ensure_ascii=False) + '\n')

    def _inspect(self, state, entries):
        self._log_round(state, entries)
        if state.get('runtime_protocol') == 1:
            from operonsi.targets import inspect_entries
            return inspect_entries(state, entries, self.manager.directory / 'staging')
        return self.inspector(self.manager.python_for(state), entries, self.manager.directory / 'staging')

    def _log_round(self, state, entries):
        try:
            python = self.manager.python_for(state)
        except Exception:
            python = 'unknown'
        path = io_path(self.log.parent / 'dependency-checks.log')
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps({'time': datetime.now(timezone.utc).isoformat(),
                                     'python': str(python),
                                     'ids': [entry['id'] for entry in entries]}, ensure_ascii=False) + '\n')

    def check(self, *, repair=True, repair_r=None, ids=None):
        # Shared with source/wheel transactions so the runtime cannot change
        # between probing and committing a repair. HTTP reads remain lock-free.
        if self.cancel.is_set():
            return self.snapshot()
        repair_r = repair if repair_r is None else repair_r
        self.manager.state()
        lock = self.manager.lock
        lock.__enter__()
        released = False
        try:
            if self.cancel.is_set():
                return self.snapshot()
            state = self.manager.state()
            self.sync(state)
            selected = None if ids is None else set(ids)
            if selected is not None and selected - self.entries.keys():
                raise ValueError('Unknown dependency declarations: ' + ', '.join(sorted(selected - self.entries.keys())))
            with self.lock:
                if self.running:
                    return self.snapshot()
                self.running = True
                pending = deepcopy([v for v in self.entries.values()
                                    if v['status'] != 'passed' and (selected is None or v['id'] in selected)])
            from operonsi.plugins import process_context
            previous_cancel = getattr(process_context, 'cancel', None)
            process_context.cancel = self.cancel
            try:
                if not pending:
                    with self.lock:
                        self.running = False
                    return self.snapshot()
                self._update([v['id'] for v in pending], 'checking')
                results = self._inspect(state, pending)
                failed = [v for v in pending if results[v['id']]['status'] != 'passed']
                for entry in pending:
                    result = results[entry['id']]
                    status = 'checking' if entry.get('r') is not None and result['status'] == 'passed' else result['status']
                    self._update([entry['id']], status, '' if status == 'checking' else result.get('error', ''))
                if repair and failed:
                    # Never hold the runtime transaction lock while an
                    # isolated environment is prepared: that path takes its
                    # own per-environment lock and can wait for minutes.
                    lock.__exit__(None, None, None)
                    released = True
                if repair:
                    from operonsi.install_targets import repair_entries
                    for entry in failed:
                        if self.cancel.is_set():
                            raise ValueError('Dependency preparation cancelled: Studio is closing')
                        environment = (entry.get('resources') or {}).get('environment')
                        if environment:
                            from operonsi import environment_install
                            from operonsi.environments import root as environments_root
                            self._update([entry['id']], 'installing')
                            try:
                                source = getattr(self.manager, 'source_root', None)
                                result = environment_install.prepare(
                                    environment, environments_root(),
                                    source=str(source) if source else None)
                                if result.get('status') != 'ready':
                                    raise ValueError(result.get('error') or f'environment {environment} is not ready')
                                checked = self._inspect(state, [entry])[entry['id']]
                                if checked['status'] != 'passed':
                                    raise ValueError(checked['error'])
                                self._update([entry['id']], checked.get('status', 'passed'), checked.get('error', ''))
                            except Exception as exc:
                                self._update([entry['id']], 'failed', str(exc))
                            continue
                        if not entry['dependencies']:
                            continue
                        self._update([entry['id']], 'installing')
                        try:
                            candidate = repair_entries(self.manager, state, [entry])
                            selected = [d for d in candidate['descriptors'] if d['id'] == entry['id']]
                            checked = self._inspect(candidate, selected)[entry['id']]
                            if checked['status'] != 'passed':
                                raise ValueError(checked['error'])
                            state = self.manager._publish(candidate)
                            self.sync(state)
                            self._update([entry['id']], checked.get('status', 'passed'), checked.get('error', ''))
                        except Exception as exc:
                            self._update([entry['id']], 'failed', str(exc))
                from operonsi.r_runtime import RRuntime
                r_runtime = RRuntime(self.manager.directory.parent / 'runtimes/r')
                for entry in pending:
                    if self.cancel.is_set():
                        raise ValueError('Dependency preparation cancelled: Studio is closing')
                    if entry.get('r') is not None and self.entries[entry['id']]['status'] in ('passed', 'checking'):
                        self._update([entry['id']], 'installing' if repair_r else 'checking')
                        try:
                            r_runtime.ensure(entry['r'], repair=repair_r, verify=True)
                            self._update([entry['id']], 'passed')
                        except Exception as exc:
                            self._update([entry['id']], 'failed', str(exc))
            except Exception as exc:
                self._update([v['id'] for v in pending if self.entries[v['id']]['status'] != 'passed'], 'failed', str(exc))
            finally:
                process_context.cancel = previous_cancel
                with self.lock:
                    self.running = False
        finally:
            if not released:
                lock.__exit__(None, None, None)
        return self.snapshot()


if __name__ == '__main__':
    request, response = map(Path, sys.argv[1:])
    entries = json.loads(request.read_text(encoding='utf-8'))
    results = probe(entries)
    log = io_path(os.environ.get('OPERONSI_DEPENDENCY_LOG', response.with_suffix('.log')))
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps({'time': datetime.now(timezone.utc).isoformat(),
                                 'python': sys.executable, 'entries': len(entries)}, ensure_ascii=False) + '\n')
        for entry in entries:
            handle.write(json.dumps({'id': entry['id'], **results.get(entry['id'], {})}, ensure_ascii=False) + '\n')
    response.write_text(json.dumps(results, ensure_ascii=False), encoding='utf-8')
