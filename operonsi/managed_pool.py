"""Per-account discovery and lifecycle of the shared history and transfer service.

Run admission is independent of this process. See docs/protocol/capsule-run.md.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time

from . import __version__
from .engine.facade import owner_identity
from .engine.fs import FileLock, atomic_json
from .pool_service import RETIRED_SUBMISSIONS, PoolClient, PoolClientError, PoolControlServer, PoolError, PoolService
from src.web.admission import process_alive
from .installation_maintenance import start_guard, maintenance_active, InstallationBusy


@lru_cache(maxsize=8)
def implementation(root):
    """Application code identity, excluding the independently installed library."""
    root = Path(root)
    digest = hashlib.sha256(__version__.encode())
    for directory in ('operonsi', 'operonsi_sdk', 'src'):
        for path in sorted((root / directory).rglob('*.py')):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def locations(settings=None):
    explicit = getattr(settings, 'admission_dir', None)
    admission = Path(explicit or os.environ.get('OPERONSI_ADMISSION_DIR') or
                     Path.home() / '.operonsi' / 'admission' / socket.gethostname()).resolve()
    return admission, admission / 'managed-pool'


def _read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        raise PoolClientError(f'Cannot read shared pool state: {path}', code='engine_unavailable') from exc


def _alive(record):
    return bool(record and process_alive(record.get('owner') or {}))


def _identified(owner):
    if not isinstance(owner, dict):
        return False
    pid, created = owner.get('pid'), owner.get('created')
    return (type(pid) is int and 0 < pid <= 2**31 - 1
            and type(created) in (int, float) and 0 < created < math.inf)


def _announcement(root):
    missing = object()
    record = _read(root / 'instance.json', missing)
    if record is missing:
        return None
    if not isinstance(record, dict) or not _identified(record.get('owner')):
        raise PoolClientError('The shared pool owner cannot be verified', code='pool_busy')
    return record


def _admission_state_path(admission):
    return Path(admission) / 'resources.json'


def _admission_state(path):
    state = _read(path, {})
    if not isinstance(state, dict):
        raise PoolClientError('The admission record cannot be verified', code='pool_busy')
    coordinator = state.get('coordinator')
    if coordinator is not None and (
            not isinstance(coordinator, dict) or not _identified(coordinator.get('owner'))):
        raise PoolClientError('The admission owner cannot be verified', code='pool_busy')
    return state


def _coordinator_owner(admission):
    """The owner the admission ledger still counts as alive, if any.

    A pool process can outlive its discovery record: an upgrade retires the
    record while an older build's process keeps the admission domain.  Reading
    the ledger is the only reliable answer to "is something still there".
    """
    coordinator = _admission_state(_admission_state_path(admission)).get('coordinator')
    return dict(coordinator['owner']) if _alive(coordinator) else None


def _release_dead_coordinator(admission):
    path = _admission_state_path(admission)
    directory = Path(admission)
    with FileLock(directory / 'resources.lock', timeout=10):
        state = _admission_state(path)
        coordinator = state.get('coordinator')
        if coordinator and not _alive(coordinator):
            state['coordinator'] = None
            atomic_json(path, state)
            return True
    return False


def _client(record, root, timeout=30):
    address = record.get('address') or []
    if len(address) != 2 or address[0] != '127.0.0.1':
        raise PoolClientError('Invalid local pool discovery address', code='engine_unavailable')
    token = (root / 'token').read_text(encoding='utf-8')
    return PoolClient(address, token, timeout=timeout, capabilities=record.get('capabilities'))


def _spawn(root, admission, code_root):
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1',
               OPERONSI_REGISTRY_MAINTENANCE='1')
    # Internal workspace adapters must not recursively connect to their pool.
    for key in ('OPERONSI_POOL_ADDRESS', 'OPERONSI_POOL_TOKEN', 'OPERONSI_POOL_PRINCIPAL',
                'OPERONSI_ENGINE_MODE'):
        env.pop(key, None)
    env['PYTHONPATH'] = str(code_root)
    command = [sys.executable, '-m', 'operonsi.managed_pool', '--start',
               '--root', str(root), '--admission', str(admission), '--code-root', str(code_root)]
    with (root / 'pool.log').open('ab') as log:
        # A short-lived launcher removes the daemon from the desktop/backend
        # process tree. A later forced client exit cannot kill other clients' pool.
        helper = subprocess.Popen(command, cwd=code_root, env=env, stdin=subprocess.DEVNULL,
                                  stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        if helper.wait(timeout=20) != 0:
            raise PoolClientError(f'Shared pool launcher failed; see {root / "pool.log"}',
                                  code='engine_unavailable')


def ensure_pool(settings):
    admission, root = locations(settings)
    code_root = Path(__file__).resolve().parents[1]
    expected = implementation(str(code_root))
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(root / 'start.lock', timeout=90), start_guard(code_root):
        record = _read(root / 'instance.json')
        if _alive(record):
            if record.get('implementation') != expected:
                # The old server may still be alive with an idle session. Ask
                # the pool to retire itself: pool.retire refuses while work is
                # active, so a real job is never cancelled by an upgrade.
                try:
                    _client(record, root, timeout=5).request('pool.retire')
                except PoolClientError as exc:
                    if exc.code == 'pool_busy':
                        raise PoolClientError(
                            'Another OperonSI version still has active tasks in the shared pool. '
                            'Wait for them to finish before switching versions.',
                            code='pool_upgrade_required') from exc
                    # A transport failure usually means the old owner is already
                    # leaving; the liveness wait below confirms that.
                deadline = time.monotonic() + 15
                while _alive(record) and time.monotonic() < deadline:
                    time.sleep(.05)
                if _alive(record):
                    raise PoolClientError(
                        'The previous OperonSI shared pool is stopping but has not exited; retry shortly.',
                        code='pool_upgrade_required')
                record = None
            if record and record.get('closing'):
                # A confirmed draining process still owns the epoch. Do not
                # start a second authority while it releases resources.
                deadline = time.monotonic() + 10
                while _alive(record) and time.monotonic() < deadline:
                    time.sleep(.05)
                if _alive(record):
                    raise PoolClientError('Shared pool is still stopping; retry shortly', code='engine_unavailable')
            elif record and _alive(record):
                return record, root
        error_path = root / 'startup-error.json'
        error_path.unlink(missing_ok=True)
        _spawn(root, admission, code_root)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            record = _read(root / 'instance.json')
            if _alive(record) and not record.get('closing') and record.get('implementation') == expected:
                return record, root
            error = _read(error_path)
            if error:
                raise PoolClientError(error.get('error') or 'Shared pool startup failed',
                                      code=error.get('code') or 'engine_unavailable',
                                      details={**(error.get('details') or {}), 'log': str(root / 'pool.log')})
            time.sleep(.05)
        raise PoolClientError(f'Shared pool startup timed out; see {root / "pool.log"}',
                              code='engine_unavailable')


class ManagedPoolClient(PoolClient):
    def __init__(self, settings, *, principal):
        super().__init__(('127.0.0.1', 0), '', timeout=60)
        self.settings, self.principal = settings, principal
        self.record = None
        self._binding_lock = threading.RLock()

    def close_session(self, session_id=None, *, workspace=None, principal=None):
        # A shutdown must neither start a daemon nor resurrect a subscription.
        # Reconnection can have replaced the client's original session id.
        with self._binding_lock:
            current = self.session_id
            try:
                if current and _alive(self.record):
                    plain = _client(self.record, locations(self.settings)[1], timeout=5)
                    return plain.close_session(current, workspace=workspace, principal=principal)
                return {'closed': True, 'pool_closed': False}
            finally:
                self.session_id = None
                self._session_context = None

    def _bind(self):
        if maintenance_active(Path(__file__).resolve().parents[1]):
            raise InstallationBusy('OperonSI is being updated or uninstalled; reconnect after maintenance')
        with self._binding_lock:
            if _alive(self.record):
                return
            record, root = ensure_pool(self.settings)
            plain = _client(record, root, timeout=60)
            plain.request('workspace.register', {
                'root': str(self.settings.root.resolve()),
                'data_dir': str(self.settings.data_dir.resolve()),
                'code_root': str((self.settings.code_root or Path(__file__).resolve().parents[1]).resolve()),
                'principal': self.principal,
                'worker_python': self.settings.worker_python or sys.executable,
                'manifest_only_registry': self.settings.manifest_only_registry,
                'library_root': (str(self.settings.library_root.resolve())
                                 if getattr(self.settings, 'library_root', None) else None),
                'input_roots': [str(p.resolve()) for p in self.settings.input_roots or []],
                'implementation': implementation(str(Path(__file__).resolve().parents[1])),
                'force': os.environ.get('OPERONSI_FORCE_POOL_REBIND') == '1',
            })
            self.address, self.token, self.record = plain.address, plain.token, record
            self.lifecycle_address = plain.lifecycle_address
            if self._session_context:
                reopened = plain.open_session(**self._session_context)
                self.session_id = reopened['session_id']

    def request(self, method, params=None, *, _retry_session=True):
        self._check_method(method)
        self._bind()
        try:
            return super().request(method, params, _retry_session=_retry_session)
        except PoolClientError as exc:
            if exc.code == 'pool_draining':
                # Rejected before dispatch: reconnect safely. Accepted/unknown
                # run submissions are never blindly retried on transport errors.
                with self._binding_lock:
                    self.record = None
                if _retry_session:
                    self._bind()
                    return super().request(method, params, _retry_session=False)
            raise


class ManagedControlServer(PoolControlServer):
    def __init__(self, pool, *, token, root, code_root):
        self.root, self.code_root = root, code_root
        self.identity = implementation(str(code_root))
        self.lifecycle = threading.RLock()
        self.inflight = 0
        self.closing = False
        self.gateway_error = None
        self.last_activity = time.monotonic()
        super().__init__(pool, token=token)

    def announcement(self):
        return {'version': __version__, 'implementation': self.identity,
                'address': list(self.address), 'owner': self.pool.owner,
                'closing': self.closing, 'managed': True, 'capabilities': self.capabilities()}

    def _work_active(self):
        # Archived rows are not activity. Only current subscriptions, active
        # transfers and verified outstanding leases can keep a viewer open.
        engine = self.pool.engine
        engine.store.reconcile_transport_leases(engine.spec.pool_id)
        return bool(engine.resources.snapshot().active)

    def try_idle_close(self, *, grace=2):
        with self.lifecycle:
            if self.closing:
                return True
            with self.pool._state_lock:
                for key, session in list(self.pool.sessions.items()):
                    owner = session.get('owner')
                    if owner and not process_alive(owner):
                        self.pool.sessions.pop(key, None)
                observed = bool(self.pool.sessions)
            maintenance = maintenance_active(self.code_root)
            if self.inflight or (observed and not maintenance) or self._work_active():
                self.last_activity = time.monotonic()
                return False
            if not maintenance and time.monotonic() - self.last_activity < grace:
                return False
            self.closing = True
            atomic_json(self.root / 'instance.json', self.announcement())
            return True

    def dispatch(self, method, params):
        self._check(params or {})
        if method in RETIRED_SUBMISSIONS:
            return super().dispatch(method, params)
        if method in ('workspace.register', 'pool.retire'):
            from .engine.facade import pool_owner
            with self.principal_limiter.admit(pool_owner(), lane='lifecycle' if method == 'pool.retire' else 'normal'):
                return self._managed_dispatch(method, params)
        return self._managed_dispatch(method, params)

    def _touch_gateway(self):
        try:
            from . import gateway
            gateway.touch(root=self.root)
        except Exception as exc:
            self.gateway_error = f'{type(exc).__name__}: {exc}'

    def _managed_dispatch(self, method, params):
        if method in ('workspace.register', 'session.open', 'transport.lease') and maintenance_active(self.code_root):
            raise InstallationBusy('OperonSI installation maintenance is draining this pool')
        with self.lifecycle:
            if self.closing:
                raise PoolError('The idle shared pool is stopping; reconnect', code='pool_draining')
            self.inflight += 1
            self.last_activity = time.monotonic()
        self._touch_gateway()
        try:
            if method == 'workspace.register':
                force = params.get('force') is True
                if params.get('implementation') != self.identity:
                    raise PoolError('Client and pool application versions differ', code='pool_upgrade_required')
                spec = {key: params.get(key) for key in ('root', 'data_dir', 'code_root', 'principal', 'input_roots', 'worker_python', 'library_root')}
                spec['manifest_only_registry'] = params.get('manifest_only_registry', True)
                if not isinstance(spec['manifest_only_registry'], bool):
                    raise PoolError('Catalog policy must be a boolean')
                if not all(isinstance(spec[k], str) and Path(spec[k]).is_absolute()
                           for k in ('root', 'data_dir', 'code_root')):
                    raise PoolError('Workspace registration needs absolute local paths')
                if not Path(spec['root']).is_dir() or not Path(spec['code_root']).is_dir():
                    raise PoolError('Workspace and application directories must exist')
                if spec['library_root'] is not None and (not isinstance(spec['library_root'], str)
                        or not Path(spec['library_root']).is_absolute()):
                    raise PoolError('Workspace library root must be an absolute local path or null')
                if spec['worker_python'] is not None and (not isinstance(spec['worker_python'], str)
                        or not Path(spec['worker_python']).is_absolute() or not Path(spec['worker_python']).is_file()):
                    raise PoolError('Workspace interpreter must be an existing absolute executable path')
                # Persist bindings before acknowledging. Only registration owns
                # this lock; slow job dispatch/status never waits on registry I/O.
                with self.pool._registration_lock:
                    service = self.pool.add_workspace(**spec, force=force)
                    records = _read(self.root / 'workspaces.json', {})
                    spec['input_roots'] = [str(p) for p in service.settings.input_roots]
                    # Persist the effective binding, not the request: a client
                    # that omits library_root still gets the version-scoped one.
                    spec['library_root'] = (str(service.settings.library_root)
                                            if getattr(service.settings, 'library_root', None) else None)
                    spec['manifest_only_registry'] = bool(service.settings.manifest_only_registry)
                    records[str(service.root)] = spec
                    atomic_json(self.root / 'workspaces.json', records)
                return {'workspace_id': service.engine.workspace_id, 'registered': True}
            if method == 'pool.retire':
                with self.lifecycle:
                    if self.inflight != 1 or self._work_active():
                        raise PoolError('Finish or cancel active tasks before stopping the shared pool',
                                        code='pool_busy')
                    self.closing = True
                    atomic_json(self.root / 'instance.json', self.announcement())
                return {'stopping': True, 'active_tasks_cancelled': False}
            value = super().dispatch(method, params)
            if method == 'pool.status':
                value.update(managed=True, version=__version__, implementation=self.identity,
                             discovery_file=str(self.root / 'instance.json'))
            return value
        finally:
            with self.lifecycle:
                self.inflight -= 1


def serve(root, admission, code_root):
    root, admission, code_root = Path(root), Path(admission), Path(code_root)
    service = server = None
    # A lifetime lock prevents duplicate history daemons,
    # including a caller that timed out while the first daemon was still starting.
    with FileLock(root / 'owner.lock', timeout=1):
        try:
            token_path = root / 'token'
            if not token_path.exists():
                fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    stream.write(secrets.token_urlsafe(32))
            saved = _read(root / 'workspaces.json', {})
            workspaces = [spec for spec in saved.values()
                          if Path(spec['root']).is_dir() and Path(spec['data_dir']).is_dir()]
            service = PoolService(root=root, admission_dir=admission, workspaces=workspaces, code_root=code_root)
            server = ManagedControlServer(service, token=token_path.read_text(encoding='utf-8'),
                                          root=root, code_root=code_root).start()
            atomic_json(root / 'instance.json', server.announcement())
            # Give the bootstrapping client time to register and subscribe.
            server.last_activity = time.monotonic() + 10
            while not server.try_idle_close():
                time.sleep(.2)
        except Exception as exc:
            atomic_json(root / 'startup-error.json', {'error': f'{type(exc).__name__}: {exc}',
                        'code': getattr(exc, 'code', 'engine_unavailable'),
                        'details': getattr(exc, 'details', {})})
            raise
        finally:
            if server is not None:
                server.close()
            if service is not None:
                service.shutdown()


def inspect_pool(*, stop=False, settings=None):
    """CLI observation never starts a daemon just to display its status."""
    admission, root = locations(settings)
    record = _announcement(root)
    if not _alive(record):
        stale = _coordinator_owner(admission)
        if stale is not None:
            return {'available': True, 'managed': True, 'mode': 'pool', 'running': True,
                    'stale': True, 'owner': stale,
                    'discovery_file': str(root / 'instance.json')}
        lock = root / 'owner.lock'
        if lock.is_file():
            try:
                with FileLock(lock, timeout=0):
                    pass
            except TimeoutError:
                return {'available': False, 'managed': True, 'mode': 'pool', 'running': True, 'stale': True}
        return {'available': False, 'managed': True, 'mode': 'pool', 'running': False}
    if record.get('closing'):
        return {'available': False, 'managed': True, 'mode': 'pool', 'stopping': True}
    client = _client(record, root)
    return client.request('pool.retire') if stop else client.status()


def _same_instance(root, record):
    current = _announcement(root)
    if current is None or record is None:
        return current is record
    # The service publishes this one change when acknowledging retirement.
    return current == record or current == {**record, 'closing': True}


def _terminate(record, root, admission):
    """Force-stop only the exact local service started by this installation."""
    import psutil

    owner = record.get('owner') or {}
    code_root = Path(__file__).resolve().parents[1]
    if (not _identified(owner) or record.get('managed') is not True or not owner.get('service_id')
            or owner.get('host') != socket.gethostname() or owner['pid'] == os.getpid()
            or record.get('implementation') != implementation(str(code_root))):
        return False

    def matches(process):
        if process.create_time() != owner['created'] or not _same_instance(root, record):
            return False
        args = process.cmdline()
        # Require the daemon form. Neither a launcher nor a process that
        # incidentally mentions the module is the owner of this pool.
        return (len(args) == 9 and args[1:4] == ['-m', 'operonsi.managed_pool', '--root']
                and args[5] == '--admission' and args[7] == '--code-root'
                and all(Path(args[i]).is_absolute() for i in (0, 4, 6, 8))
                and Path(args[0]).resolve() == Path(sys.executable).resolve()
                and Path(args[4]).resolve() == root.resolve()
                and Path(args[6]).resolve() == admission.resolve()
                and Path(args[8]).resolve() == code_root)

    try:
        process = psutil.Process(owner['pid'])
        if not matches(process):
            return False
        process.terminate()
        try:
            process.wait(timeout=5)
        except psutil.TimeoutExpired:
            if not matches(process):
                return False
            process.kill()
            process.wait(timeout=5)
    except psutil.NoSuchProcess:
        return True
    except (psutil.Error, OSError, ValueError):
        return False
    return not _alive(record)


def _stop_gateway_quiet(root):
    """Leave an unverified gateway and its discovery evidence intact."""
    try:
        from . import gateway
        return gateway.stop_gateway(root=root, timeout=3, reason='pool_stop', quiet=True)
    except Exception as exc:
        return {'stopped': False, 'error': f'{type(exc).__name__}: {exc}'}


def stop_pool(*, force=False, settings=None):
    """Ask the managed viewer to retire, preserving workspaces and other owners."""
    admission, root = locations(settings)
    if root.is_symlink() or (hasattr(root, 'is_junction') and root.is_junction()):
        raise PoolClientError('The shared pool directory is a link', code='pool_busy')
    if not root.exists():
        if _coordinator_owner(admission):
            raise PoolClientError('A separate coordinator still owns this admission domain', code='pool_busy')
        return {'available': False, 'running': False, 'stopped': True, 'forced': False}
    try:
        # Use the same lock as ensure_pool. The owner may exit and rewrite its
        # closing flag while we wait, but a replacement must not be stopped.
        with FileLock(root / 'start.lock', timeout=10):
            return _stop_instance(admission, root, force=force is True)
    except TimeoutError as exc:
        raise PoolClientError('The shared pool is still starting or stopping', code='pool_busy') from exc


def _stop_instance(admission, root, *, force):
    record = _announcement(root)
    coordinator = _coordinator_owner(admission)
    if coordinator and coordinator != (record or {}).get('owner'):
        raise PoolClientError('A separate coordinator still owns this admission domain', code='pool_busy')

    retired = False
    terminated = []
    if _alive(record):
        try:
            reply = _client(record, root, timeout=5).request('pool.retire')
            retired = isinstance(reply, dict) and reply.get('stopping') is True
        except (PoolClientError, OSError) as exc:
            if not force:
                if isinstance(exc, PoolClientError):
                    raise
                raise PoolClientError('The shared pool could not confirm retirement', code='pool_busy') from exc
        if retired:
            deadline = time.monotonic() + 20
            while _alive(record) and time.monotonic() < deadline:
                time.sleep(.1)
        if _alive(record):
            if not force or not _same_instance(root, record) or not _terminate(record, root, admission):
                raise PoolClientError('The shared pool did not confirm exit', code='pool_busy')
            terminated.append(record['owner']['pid'])

    # A missing announcement is not proof that the process has stopped. The
    # lifetime lock also covers a daemon that has not yet published its address.
    with FileLock(root / 'owner.lock', timeout=1):
        if _alive(record) or _coordinator_owner(admission) or not _same_instance(root, record):
            raise PoolClientError('The shared pool owner changed or is still running', code='pool_busy')
        gateway = _stop_gateway_quiet(root)
        if not gateway or not gateway.get('stopped') or gateway.get('running'):
            raise PoolClientError('The gateway did not confirm exit', code='pool_busy')
        if record:
            if not _same_instance(root, record):
                raise PoolClientError('The shared pool owner changed', code='pool_busy')
            (root / 'instance.json').unlink(missing_ok=True)
        _release_dead_coordinator(admission)
    return {'available': False, 'running': False, 'stopped': True, 'forced': bool(terminated),
            'active_tasks_cancelled': False, 'retired': retired, 'terminated': terminated,
            'gateway': gateway, 'path': str(root)}


def _windows_pool_flags():
    """Leave an OperonSI desktop job, while respecting an enclosing host job.

    BREAKAWAY_FROM_JOB is rejected by Windows when the current job does not
    grant it (for example a CI runner or service container). Such an external
    job remains the host's lifetime boundary, not the submitting client's.
    OperonSI's own desktop job always grants explicit breakaway. Never retry a
    failed breakaway by launching inside that desktop job.
    """
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [('times', ctypes.c_int64 * 2), ('flags', wintypes.DWORD),
                    ('minimum', ctypes.c_size_t), ('maximum', ctypes.c_size_t),
                    ('active', wintypes.DWORD), ('affinity', ctypes.c_size_t),
                    ('priority', wintypes.DWORD), ('scheduling', wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6),
                    ('memory', ctypes.c_size_t * 4)]

    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.GetCurrentProcess.restype = wintypes.HANDLE
    api.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    api.IsProcessInJob.restype = wintypes.BOOL
    api.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                              wintypes.DWORD, ctypes.c_void_p]
    api.QueryInformationJobObject.restype = wintypes.BOOL
    member = wintypes.BOOL()
    if not api.IsProcessInJob(api.GetCurrentProcess(), None, ctypes.byref(member)):
        raise ctypes.WinError(ctypes.get_last_error())
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    if member.value:
        limits = Extended()
        if not api.QueryInformationJobObject(None, 9, ctypes.byref(limits), ctypes.sizeof(limits), None):
            raise ctypes.WinError(ctypes.get_last_error())
        print(f'Windows pool host job limits=0x{limits.basic.flags:x}', flush=True)
        if limits.basic.flags & (0x0800 | 0x1000):  # BREAKAWAY_OK | SILENT_BREAKAWAY_OK
            flags |= subprocess.CREATE_BREAKAWAY_FROM_JOB
        # Request explicit breakaway even for a silent inner job: an ancestor
        # (such as the desktop) may require the explicit flag. Windows stops
        # at an ancestor that forbids breakaway, preserving external containment.
    print(f'Windows pool process flags=0x{flags:x}; in_job={bool(member.value)}', flush=True)
    return flags


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', action='store_true')
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--admission', type=Path, required=True)
    parser.add_argument('--code-root', type=Path, required=True)
    args = parser.parse_args()
    if args.start:
        command = [sys.executable, '-m', 'operonsi.managed_pool', '--root', str(args.root),
                   '--admission', str(args.admission), '--code-root', str(args.code_root)]
        with (args.root / 'pool.log').open('ab') as log:
            subprocess.Popen(command, cwd=args.code_root, stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=os.name != 'nt',
                             creationflags=_windows_pool_flags() if os.name == 'nt' else 0)
            # DETACHED_PROCESS only detaches the console. The desktop explicitly
            # permits Job Object breakaway; request it so closing that client's
            # KILL_ON_JOB_CLOSE handle cannot stop the pool or other clients' work.
            # External host jobs (CI runners / service containers) keep their
            # own lifetime boundary. No retry weakens a failed desktop escape.
    else:
        serve(args.root, args.admission, args.code_root)


if __name__ == '__main__':
    main()
