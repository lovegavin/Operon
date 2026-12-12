"""Editor-side remote references and on-demand, bounded result transfers."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import threading
import time
import uuid

from pydantic import Field, field_validator, model_validator
from .models import StrictModel, Graph
from .storage import atomic_json
from .service import read_json
from .source_paths import remote_profile
from operon.remote.client import SSHConnection, HostKeyRequired, RemoteError

# A connect or install worker that never finishes would otherwise answer every
# later attempt with 422; older attempts are treated as stale and replaced.
CONNECT_CEILING = 45 * 60
# P0-1: automatic retries after the tunnel drops mid-install.
INSTALL_RETRIES = 4


class ConnectionProfile(StrictModel):
    id: str | None = Field(default=None, pattern='^[a-f0-9]{32}$')
    name: str = Field(min_length=1, max_length=80)
    host: str = Field(min_length=1, max_length=253, pattern=r'^[A-Za-z0-9.:\[\]-]+$')
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=128)
    auth: str = Field(default='password', pattern='^(password|key|agent)$')
    key_path: str = ''
    python: str = 'python3'
    app_dir: str = ''
    workspace: str = ''
    environment: str = Field(default='existing', pattern='^(existing|managed)$')
    managed_root: str = ''
    mode: str = Field(default='exec', pattern='^(exec|shell)$')
    menu_choice: str = Field(default='', pattern='^([0-9]{1,4})?$')
    # Informational only.  A profile may name the local gateway: there is no
    # self-connection rejection anywhere in save or connect.
    role: str = Field(default='client', pattern='^(client|peer)$')
    peer: bool = False

    @field_validator('username', 'key_path', 'python', 'app_dir', 'workspace', 'managed_root')
    @classmethod
    def no_control(cls, value):
        if any(ord(char) < 32 for char in value):
            raise ValueError('Connection fields cannot contain control characters')
        return value

    @field_validator('app_dir', 'workspace', 'managed_root')
    @classmethod
    def absolute_server_path(cls, value):
        if value and (not PurePosixPath(value).is_absolute() or '..' in PurePosixPath(value).parts):
            raise ValueError('Use an absolute Linux server path')
        return value

    @model_validator(mode='before')
    @classmethod
    def peer_role_alias(cls, value):
        """Accept ``peer=true`` as shorthand for ``role=peer``."""
        if isinstance(value, dict):
            data = dict(value)
            peer = data.get('peer')
            if isinstance(peer, str):
                peer = peer.strip().lower() in {'1', 'true', 'yes', 'on'}
            if peer is True and not data.get('role'):
                data['role'] = 'peer'
            if data.get('role') == 'peer':
                data['peer'] = True
            return data
        return value

    @model_validator(mode='after')
    def required_existing_paths(self):
        if self.environment == 'existing' and (not self.app_dir or not self.workspace or not self.python):
            raise ValueError('Existing environments require Operon, Python and workspace paths')
        return self


def _has_dependency_status(info):
    """True when the handshake already carries a populated dependency snapshot."""
    dependencies = (info or {}).get('dependencies') or {}
    return bool(isinstance(dependencies, dict) and (dependencies.get('entries') or dependencies.get('deferred')))


class RemoteManager:
    def __init__(self, service, connection_factory=SSHConnection):
        self.service, self.factory = service, connection_factory
        self.directory = service.directory/'remote'; self.directory.mkdir(exist_ok=True)
        self.path = self.directory/'profiles.json'
        self.state = read_json(self.path, {'profiles': {}, 'jobs': {}, 'pending': {}})
        self.connections, self.credentials, self.pending_keys = {}, {}, {}
        self.connecting, self.progress = {}, {}
        self.library_operations = {}
        self.installing = {}
        self.pools = {}
        self.lock = threading.RLock()
        self.syncing, self._sync_lock = set(), threading.RLock()
        self._resumed = False
        self._build = None
        self._build_stamp = None

    def invalidate_build(self):
        """Forget the cached identity after the operator library changes."""
        self._build = None
        self._build_stamp = None

    def _identity_stamp(self, root):
        """Cheap fingerprint of the files that define the local build identity.

        An upgrade replaces the running code and the operator library in place
        while this service keeps running.  Caching the identity without a
        fingerprint shipped the identity of the previous release to the next
        remote install, which the server then rejected as "the local program
        changed while preparing".
        """
        stamps = []
        for name in ('operon/__init__.py', 'operon-install.json',
                     'library/registry.json', 'library/release.json'):
            try:
                status = (Path(root)/name).stat()
                stamps.append((name, status.st_mtime_ns, status.st_size))
            except OSError:
                stamps.append((name, 0, 0))
        return tuple(stamps)

    def local_build(self):
        """Identity of the application and operator library this desktop ships."""
        try:
            from operon.build_identity import build_identity
        except Exception:  # noqa: BLE001 - old checkouts and isolated tests
            return deepcopy(self._build or {})
        # The desktop runtime imports `operon` from
        # runtime/python/Lib/site-packages, so settings.code_root can name that
        # tree while the installer hashes the version directory.  Provisioning
        # always uses `application_root()`; hashing the same tree here keeps the
        # identity recorded at connect time equal to the one install verifies.
        settings = getattr(self.service, 'settings', None)
        root = (getattr(settings, 'code_root', None)
                or getattr(self.service, 'root', None)
                or getattr(self.service, 'directory', None))
        if not (Path(root)/'operon'/'__init__.py').is_file():
            # The desktop runtime imports `operon` from runtime/python/Lib/
            # site-packages while the installer hashes the version directory,
            # so fall back to the provisioning helper when the configured root
            # is not an application tree.  A source checkout keeps its own root.
            try:
                from operon.remote.provision import application_root
                candidate = application_root()
                if candidate and (Path(candidate)/'operon'/'__init__.py').is_file():
                    root = candidate
            except Exception:  # noqa: BLE001 - older deployments without the helper
                pass
        stamp = self._identity_stamp(root)
        if self._build is None or self._build_stamp != stamp:
            try:
                self._build = build_identity(root)
            except Exception:  # noqa: BLE001 - unreadable or partial installs
                self._build = {}
            self._build_stamp = stamp
        return deepcopy(self._build)

    def build(self, key):
        from operon.build_identity import matches
        connection = self.connections.get(key)
        if not connection or not connection.connected:
            raise RemoteError('请先连接服务器。', code='remote_disconnected')
        local = self.local_build()
        remote = connection.call('build_info', {})
        return {'local': local, 'remote': remote,
                'matches': bool(local and remote.get('build') and matches(local, remote['build']))}

    def persist(self):
        with self.lock:
            state = self._merged_state()
            atomic_json(self.path, state)
            self.path.chmod(0o600)
            self.state = state

    def _merged_state(self):
        """Union the file on disk with this process view instead of replacing it.

        Two adapters can share one workspace (the desktop window and an agent
        instance); whoever saves last used to erase the other one's jobs, which
        looked like a restart losing in-flight work.
        """
        disk = read_json(self.path, {})
        state = dict(disk) if isinstance(disk, dict) else {}
        for key in ('profiles', 'jobs', 'pending'):
            merged = dict(state.get(key) or {})
            merged.update(self.state.get(key) or {})
            state[key] = merged
        for key, value in self.state.items():
            if key not in ('profiles', 'jobs', 'pending'):
                state[key] = value
        return state

    def profile(self, key):
        if key not in self.state['profiles']: raise KeyError('找不到服务器连接配置。')
        return self.state['profiles'][key]

    def pool_info(self, key):
        """Live shared-pool view for a connected server, briefly cached."""
        connection = self.connections.get(key)
        if connection is None or not connection.connected:
            return None
        with self.lock:
            cached = self.pools.get(key)
            if cached and time.monotonic() - cached[0] < 5:
                return deepcopy(cached[1])
        try:
            value = connection.call('pool_info', {})
        except RemoteError as exc:
            message = str(exc)
            value = {'available': False, 'unsupported': 'Unknown remote operation' in message,
                     'error': message}
        if not isinstance(value, dict):
            value = {'available': False, 'error': 'malformed pool_info response'}
        with self.lock:
            self.pools[key] = (time.monotonic(), value)
        return deepcopy(value)

    def pool_stop(self, key, force=False):
        """Stop the remote shared pool; force cancels its active tasks."""
        with self.lock:
            self.pools.pop(key, None)
        return self.call(key, 'pool_stop', {'force': bool(force)})

    def status(self, *, brief=False):
        def summary(key):
            info = read_json(self.directory/(key+'.catalog.json'))
            if not info:
                return None
            if brief:
                # MCP status is often consumed by agents; the full catalog can
                # be many megabytes.  Keep only connection/build facts.
                return {k: info.get(k) for k in ('build', 'build_id', 'library_check')
                        if k in info}
            # Status is polled every few seconds by the desktop.  Keep the
            # catalog and resource numbers, but never resend job history.
            return {k: v for k, v in info.items() if k not in ('history', 'setup', 'connections')}
        return [{'profile': {k: v for k, v in profile.items() if k != 'host_key'},
                 'fingerprint': profile.get('host_key', {}).get('fingerprint'),
                 'connected': bool(self.connections.get(key) and self.connections[key].connected),
                 'info': summary(key),
                 'pool': self.pool_info(key)}
                for key, profile in self.state['profiles'].items()]

    def save(self, value):
        with self.lock:
            profile = ConnectionProfile.model_validate(value).model_dump()
            key = profile['id']
            if key is None:
                key = self._reuse_key(profile) or uuid.uuid4().hex
            profile['id'] = key
            if key in self.connecting:
                raise RemoteError('连接准备中，请先取消。')
            old = self.state['profiles'].get(key, {})
            if old.get('host') == profile['host'] and old.get('port') == profile['port'] and old.get('host_key'):
                profile['host_key'] = old['host_key']
            if old and profile != old:
                self.disconnect(key)
                (self.directory/(key+'.catalog.json')).unlink(missing_ok=True)
            self.state['profiles'][key] = profile; self.persist()
            return {k: v for k, v in profile.items() if k != 'host_key'}

    def _reuse_key(self, profile):
        """Return the id of a saved profile that describes the same server.

        Saving the same host twice used to append a new profile (one test run
        created seven records for one machine).  Reusing the identity keeps
        host keys, connect state and the remote checkout attached to one
        record instead of silently multiplying them.
        """
        signature = (profile['host'], profile['port'], profile['username'],
                     profile['auth'], profile.get('key_path') or '')
        for key, saved in self.state['profiles'].items():
            candidate = (saved.get('host'), saved.get('port'), saved.get('username'),
                         saved.get('auth'), saved.get('key_path') or '')
            if candidate != signature:
                continue
            if (saved.get('environment') or 'existing') != profile.get('environment'):
                continue
            if profile.get('environment') == 'managed':
                if (saved.get('managed_root') or '') != (profile.get('managed_root') or ''):
                    continue
            else:
                current = (saved.get('app_dir') or '', saved.get('workspace') or '')
                wanted = (profile.get('app_dir') or '', profile.get('workspace') or '')
                if current != wanted:
                    continue
            return key
        return None

    def trust(self, key, fingerprint):
        with self.lock:
            observed = self.pending_keys.get(key)
            if not observed or observed['fingerprint'] != fingerprint:
                raise ValueError('主机指纹已过期，请重新连接以核对。')
            self.profile(key)['host_key'] = observed
            del self.pending_keys[key]; self.persist()

    def connect(self, key, credentials, *, install=False, force=False):
        if force and not install:
            raise RemoteError('强制升级只适用于安装 / 升级服务端。')
        with self.lock:
            pending = self.connecting.get(key)
            if pending is not None and pending.is_set():
                # 上一次连接已被取消（用户点了取消、界面中止或超时），
                # 它的线程可能还在 SSH 里等待。残留的已取消事件不应把
                # 后续每一次“连接”都挡成 422，直接丢掉并重开一次。
                self.connecting.pop(key, None)
                pending = None
            started = float((self.progress.get(key) or {}).get('started') or 0.0)
            if pending is not None:
                if not install:
                    # A worker that died between SSH setup and the finally
                    # block would otherwise answer every later attempt with
                    # 422 forever.  Treat an attempt older than the install
                    # ceiling as stale and let this call take over.
                    if started and time.time() - started < CONNECT_CEILING:
                        raise RemoteError('此服务器正在连接或准备环境。')
                # An install is the repair action: it must be able to take over
                # from a connection that never finished, otherwise a stale
                # event blocks every later attempt.
                self.connecting.pop(key, None)
                pending.set()
            profile = deepcopy(self.profile(key))
            build = self.local_build()
            profile['build'] = build
            if install and profile.get('environment') != 'managed':
                raise RemoteError('已有环境请由服务端管理员维护；自动安装仅用于托管安装目录。')
            secret = credentials or self.credentials.get(key, {})
            if self.connections.get(key): self.connections.pop(key).close()
            stale = self.connecting.pop(key, None)
            if stale is not None:
                stale.set()
            cancel = self.connecting[key] = threading.Event()
            self.progress[key] = {'running': True, 'lines': [], 'error': '',
                                  'started': time.time()}
        def report(message):
            with self.lock:
                lines = self.progress[key]['lines']
                if not lines or lines[-1] != message:
                    lines.append(message); del lines[:-60]
        try:
            report('正在连接 SSH')
            cached = read_json(self.directory/(key+'.catalog.json'))
            if cached and build.get('build_id') != (cached.get('build_id') or
                                                    cached.get('handshake', {}).get('build_id')):
                # A catalog cached against another local build cannot be used
                # to migrate execution pins; force a fresh handshake catalog.
                cached = None
            connection = (self.factory(profile, secret, progress=report, cancel=cancel,
                                       install=install, cached_info=cached, force=force)
                          if self.factory is SSHConnection else self.factory(profile, secret))
            with self.lock:
                if cancel.is_set():
                    connection.close()
                    raise RemoteError('连接已取消。', code='remote_cancelled')
                self.connections[key] = connection; self.credentials[key] = secret
                info = connection.info
                if not self.profile(key)['workspace']:
                    self.profile(key)['workspace'] = info['workspace']
                if info.get('build'): info.setdefault('build_id', info['build'].get('build_id', ''))
                atomic_json(self.directory/(key+'.catalog.json'), info)
                for job in info.get('history', []): self.wrap_job(key, job)
                self.persist()
                report('已连接')
            # Dependency readiness is advisory and runtime-installed. Ordinary
            # connect and server installation never probe it; an explicit
            # maintenance refresh remains available.
            if hasattr(self.service, 'plugins'):
                try:
                    self.check_library(key)
                    info = connection.info
                except Exception as exc:
                    # A comparison failure must not turn a working SSH session
                    # into a failed connection. It is retryable in Settings.
                    info['library_check'] = {'error': str(exc)}
                    atomic_json(self.directory/(key+'.catalog.json'), info)
            self._prime_nodes()
            return info
        except HostKeyRequired as exc:
            with self.lock:
                self.pending_keys[key] = exc.key
            raise
        except Exception as exc:
            message = str(exc) if isinstance(exc, RemoteError) else f'SSH 连接失败：{type(exc).__name__}。请核对主机、认证方式及远端环境。'
            with self.lock:
                self.progress[key]['error'] = message
            if isinstance(exc, RemoteError): raise
            raise RemoteError(message) from exc
        finally:
            with self.lock:
                self.connecting.pop(key, None)
                self.progress[key]['running'] = False

    def refresh(self, key, *, verify_all=False):
        """Explicit maintenance only; ordinary connect never scans/installs."""
        connection = self.connections.get(key)
        if not connection or not connection.connected:
            raise RemoteError('请先连接服务器。', code='remote_disconnected')
        info = connection.call('refresh_registry', {'verify_all': bool(verify_all)})
        deadline = time.monotonic() + 600
        while True:
            if not isinstance(info, dict) or not isinstance(info.get('catalog'), dict):
                raise RemoteError('服务端没有返回有效的算子清单。')
            with self.lock:
                if self.connections.get(key) is not connection:
                    raise RemoteError('连接已改变；服务端维护仍可独立完成。', code='remote_disconnected')
                connection.info = info
                atomic_json(self.directory/(key+'.catalog.json'), info)
            maintenance = info.get('registry_refresh', {})
            if not maintenance.get('running'):
                if maintenance.get('error'):
                    raise RemoteError(maintenance['error'], code='registry_refresh_failed')
                if hasattr(self.service, 'plugins'):
                    self.check_library(key)
                return connection.info
            if time.monotonic() >= deadline:
                raise RemoteError('服务端维护仍在进行，可稍后刷新查看结果。', code='registry_refresh_pending')
            time.sleep(.5)
            info = connection.call('refresh_status')

    def start_install(self, key, credentials, *, force=False):
        """Start a managed install/upgrade and return before it finishes.

        Installing or upgrading the server takes minutes.  Holding an HTTP
        request open for it makes clients (the desktop window and MCP alike)
        abort the fetch and report a failure while the upgrade is still
        running, so the call only starts a worker and progress is polled from
        ``setup_status`` like the library operations.
        """
        with self.lock:
            self.profile(key)
            thread = self.installing.get(key)
            if thread is not None and thread.is_alive():
                return {'status': 'running', 'started': False}
            stale = self.connecting.pop(key, None)
            if stale is not None:
                stale.set()
            self.progress[key] = {'running': True,
                                  'lines': ['正在开始安装 / 升级服务端'],
                                  'error': '', 'code': ''}
            thread = threading.Thread(target=self._install_worker,
                                      args=(key, deepcopy(credentials or {}), bool(force)),
                                      name=f'remote-install-{key[:8]}', daemon=True)
            self.installing[key] = thread
            thread.start()
        return {'status': 'running', 'started': True}

    def _install_worker(self, key, credentials, force):
        try:
            # The installer detaches on the server (P0-1): a dropped channel no
            # longer loses the work, but the first attempt still cannot finish
            # its handshake.  Retry the same digest-bound install, which resumes
            # from the marker, instead of leaving a stale server.json behind.
            attempt = 0
            while True:
                try:
                    self.connect(key, credentials, install=True, force=force)
                    break
                except RemoteError as exc:
                    attempt += 1
                    if exc.code != 'remote_disconnected' or attempt > INSTALL_RETRIES:
                        raise
                    with self.lock:
                        state = self.progress.setdefault(key, {'lines': []})
                        state['lines'].append(
                            f'安装连接中断，服务端仍在继续；第 {attempt} 次自动重试（已完成的步骤会复用）')
                        del state['lines'][:-60]
                    time.sleep(min(10 * attempt, 30))
        except HostKeyRequired as exc:
            with self.lock:
                state = self.progress.setdefault(key, {'lines': []})
                state.update({'running': False, 'code': 'host_key_required',
                              'fingerprint': exc.key.get('fingerprint', ''),
                              'changed': bool(exc.changed),
                              'error': '需要先核对主机指纹再升级。'})
                self.pending_keys[key] = exc.key
        except Exception as exc:
            with self.lock:
                state = self.progress.setdefault(key, {'lines': []})
                state.update({'running': False, 'code': str(getattr(exc, 'code', '') or
                                                            'install_failed'),
                              'error': getattr(exc, 'message', None) or str(exc)})
        finally:
            with self.lock:
                self.installing.pop(key, None)

    def _prime_nodes(self):
        """Warm the node list right after connecting so scores are ready when asked."""
        def run():
            try:
                from operon import nodes
                nodes.inventory(self.service, refresh=True)
            except Exception:  # noqa: BLE001 - a warm-up must never fail the connect
                pass
        threading.Thread(target=run, name='node-prime', daemon=True).start()

    def setup_status(self, key):
        with self.lock:
            self.profile(key)
            return deepcopy(self.progress.get(key, {'running': False, 'lines': [], 'error': ''}))

    def check_library(self, key):
        from operon.remote.library import inventory, compare
        connection = self.connections.get(key)
        if not connection or not connection.connected:
            raise RemoteError('请先连接服务器。', code='remote_disconnected')
        supported = 'library_sync_v1' in connection.info.get('handshake', {}).get('library_capabilities', [])
        local = inventory(self.service.plugins.state())
        if supported:
            remote = connection.call('library_manifest', {})
        else:
            # Older servers can still report missing IDs through their catalog;
            # they require an explicit server upgrade before package transfer.
            catalog = connection.info.get('catalog', {})
            entries = [{'id': d['id'], 'kind': kind} for kind, field in
                       (('operator', 'operators'), ('reader', 'readers')) for d in catalog.get(field, [])]
            remote = {'revision': '', 'packages': [{'name': 'older-server', 'enabled': True, 'entries': entries}]}
        result = compare(local, remote, supported=supported)
        def _entries(document):
            table = {}
            for package in document.get('packages') or []:
                for entry in package.get('entries') or []:
                    table[f"{entry.get('kind')}:{entry.get('id')}"] = {
                        'code_sha': entry.get('code_sha'),
                        'declaration_sha': entry.get('declaration_sha'),
                    }
            return table
        result['inventory'] = {'local': _entries(local), 'remote': _entries(remote)}
        remote_build = remote.get('build') or connection.info.get('build') or {}
        local_build = self.local_build()
        local_library = local_build.get('library') or {}
        remote_library = remote_build.get('library') or {}
        local_catalog = local_build.get('catalog') or {}
        remote_catalog = remote_build.get('catalog') or {}
        same_library = bool(
            local_library.get('bundle_sha256')
            and local_library.get('bundle_sha256') == remote_library.get('bundle_sha256')
            and local_library.get('descriptor_count') == remote_library.get('descriptor_count')
            and local_catalog.get('digest') == remote_catalog.get('digest'))
        result['build'] = {'local': local_build.get('build_id', ''),
                           'remote': remote_build.get('build_id', ''),
                           'matches': same_library,
                           'library_matches': same_library}
        # The handshake build block can carry a stale library version when the remote
        # server was upgraded in place; an identical package revision inventory means the
        # two libraries hold the same code, so do not force a reinstall for that reason.
        revisions_match = bool(
            result.get('local_revision') and result.get('remote_revision')
            and result.get('local_revision') == result.get('remote_revision')
            and not result.get('missing_count') and not result.get('changed_count'))
        if revisions_match:
            same_library = True
            result['library_matches'] = True
            result['build'] = {'local': result.get('build', {}).get('local'),
                               'remote': result.get('build', {}).get('remote'),
                               'matches': True, 'library_matches': True}
        result['replacement_required'] = bool(result.get('changed_count')) or (bool(remote_build) and not same_library)
        with self.lock:
            if self.connections.get(key) is not connection:
                raise RemoteError('连接已改变，请重新检查。', code='remote_disconnected')
            connection.info['library_check'] = result
            atomic_json(self.directory/(key+'.catalog.json'), connection.info)
        return result

    def library_status(self, key):
        with self.lock:
            self.profile(key)
            return deepcopy(self.library_operations.get(key, {'status': 'idle'}))

    def start_library_install(self, key, payload):
        names = payload.get('packages')
        if not isinstance(names, list) or not names or any(not isinstance(n, str) for n in names) or len(set(names)) != len(names):
            raise RemoteError('请选择要补齐的算子包。')
        with self.lock:
            self.profile(key)
            if self.library_operations.get(key, {}).get('status') == 'running':
                raise RemoteError('算子库正在安装，请等待完成。', code='maintenance_busy')
            connection = self.connections.get(key)
            if not connection or not connection.connected:
                raise RemoteError('请先连接服务器。', code='remote_disconnected')
            self.library_operations[key] = {'status': 'running', 'phase': 'checking', 'error': None}
            worker = threading.Thread(target=self._install_library, args=(key, connection, deepcopy(payload)),
                                      name='operon-library-transfer', daemon=True)
            worker.start()
            return deepcopy(self.library_operations[key])

    def library_plan(self, key):
        """Return what a forced local-to-remote library sync would change."""
        from operon.remote.library import inventory, compare, provider_identity  # noqa: F401
        connection = self.connections.get(key)
        if not connection or not connection.connected:
            raise RemoteError('请先连接服务器。', code='remote_disconnected')
        capabilities = connection.info.get('handshake', {}).get('library_capabilities', [])
        if 'library_sync_v1' not in capabilities:
            raise RemoteError('请先升级服务端，再同步算子库。', code='capability_missing')
        checked = self.check_library(key)
        install = [p['name'] for p in checked['packages'] if p['selectable']]
        blocked = [{'name': p['name'], 'reason': p['reason']} for p in checked['packages']
                   if not p['selectable'] and p['reason']]
        remove = []
        if 'library_remove_v1' in capabilities:
            manifest = connection.call('library_manifest', {})
            local_names = {provider_identity(p['name']) for p in inventory(self.service.plugins.state())['packages']
                           if p['enabled']}
            remove = sorted(p['name'] for p in manifest['packages']
                            if provider_identity(p['name']) not in local_names)
        return {'install': install, 'remove': remove, 'blocked': blocked,
                'local_revision': checked['local_revision'], 'remote_revision': checked['remote_revision'],
                'supported': True, 'removal_supported': 'library_remove_v1' in capabilities}

    def start_library_sync(self, key):
        """Force the remote library to match this machine: add missing, drop extras."""
        with self.lock:
            self.profile(key)
            if self.library_operations.get(key, {}).get('status') == 'running':
                raise RemoteError('算子库正在安装，请等待完成。', code='maintenance_busy')
            connection = self.connections.get(key)
            if not connection or not connection.connected:
                raise RemoteError('请先连接服务器。', code='remote_disconnected')
            self.library_operations[key] = {'status': 'running', 'phase': 'checking', 'error': None}
            worker = threading.Thread(target=self._sync_library, args=(key, connection),
                                      name='operon-library-sync', daemon=True)
            self._guard_library_operation(key, worker)
            worker.start()
            return deepcopy(self.library_operations[key])


    def _guard_library_operation(self, key, worker, timeout=1800.0):
        """Clear a stuck maintenance lock when the sync worker dies or overruns."""
        def watch():
            started = time.monotonic()
            while worker.is_alive():
                if time.monotonic() - started > timeout:
                    with self.lock:
                        state = self.library_operations.get(key) or {}
                        if state.get('status') == 'running':
                            state.update({'status': 'error', 'phase': state.get('phase'),
                                          'error': '算子库同步超时，已在本地解除维护锁；请重试。'})
                    return
                time.sleep(1.0)
            with self.lock:
                state = self.library_operations.get(key) or {}
                if state.get('status') == 'running':
                    state.update({'status': 'error', 'phase': state.get('phase'),
                                  'error': state.get('error') or '算子库同步线程意外结束（未写入完成状态）；请重试。'})
        threading.Thread(target=watch, name='operon-library-guard', daemon=True).start()

    def _sync_library(self, key, connection):
        def progress(value):
            with self.lock:
                operation = self.library_operations.setdefault(key, {})
                operation.update(value)

        def cancelled():
            return self.connections.get(key) is not connection or not connection.connected

        try:
            plan = self.library_plan(key)
            if plan['install']:
                self._install_library(key, connection, {'packages': plan['install'],
                                                        'local_revision': plan['local_revision'],
                                                        'remote_revision': plan['remote_revision']})
                state = deepcopy(self.library_operations.get(key) or {})
                if state.get('status') != 'complete':
                    return
            if plan['remove'] and plan['removal_supported']:
                progress({'status': 'running', 'phase': 'removing', 'total': len(plan['remove']), 'index': 0})
                for index, name in enumerate(plan['remove']):
                    if cancelled():
                        raise RemoteError('连接已断开；重新连接后可再次同步。')
                    progress({'phase': 'removing', 'package': name, 'index': index + 1})
                    connection.call('library_remove', {'name': name})
                progress({'phase': 'refreshing'})
                connection.call('refresh_registry', {})
                deadline = time.monotonic() + 900
                info = connection.call('refresh_status', {})
                while info.get('registry_refresh', {}).get('running'):
                    if cancelled() or time.monotonic() > deadline:
                        raise RemoteError('服务端维护可能仍在继续；重新连接并检查算子库以确认结果。')
                    time.sleep(.5)
                    info = connection.call('refresh_status', {})
                if info.get('registry_refresh', {}).get('error'):
                    raise RemoteError(info['registry_refresh']['error'])
            result = self.check_library(key)
            progress({'status': 'complete', 'phase': 'complete', 'removed': plan['remove'],
                      'installed': plan['install'], 'blocked': plan['blocked'], 'result': result})
        except Exception as exc:
            progress({'status': 'failed', 'error': str(exc)})

    def _install_library(self, key, connection, payload):
        from tempfile import TemporaryDirectory
        from operon.remote.library import inventory, export_provider
        from operon.engine.transport import transport_admission
        from .transfers import TransferClient
        lease = 'transfer-' + uuid.uuid4().hex
        admission = None
        local_reserved = remote_reserved = False
        def progress(value):
            with self.lock:
                self.library_operations[key].update(value)
        def cancelled():
            return self.connections.get(key) is not connection or not connection.connected
        try:
            checked = self.check_library(key)
            if not checked['supported']:
                raise RemoteError('请先升级服务端，再补齐算子库。', code='capability_missing')
            if any(checked[k] != payload.get(k) for k in ('local_revision', 'remote_revision')):
                raise RemoteError('算子库已变化，请重新检查并选择。', code='library_changed')
            allowed = {p['name'] for p in checked['packages'] if p['selectable']}
            if not set(payload['packages']) <= allowed:
                raise RemoteError('选中的包无法安全补齐，请重新检查算子库。')
            state = self.service.plugins.state()
            if inventory(state)['revision'] != checked['local_revision']:
                raise RemoteError('本地算子库已变化，请重新检查。')
            admission = transport_admission(self.service)
            transfer = TransferClient(lambda method, params: connection.call(method, {**params, '_transport_lease': lease}),
                                      self.directory/'library-transfers')
            local_reserved = admission.reserve(lease, {'reserved_bytes': transfer.buffer_budget_bytes,
                                                      'cpu_threads': 0, 'kind': 'transport'})
            if not local_reserved:
                raise RemoteError('本地传输内存暂不可用，请稍后重试。')
            remote_reserved = connection.call('transport_reserve', {'id': lease})['reserved']
            if not remote_reserved:
                raise RemoteError('服务器传输内存暂不可用，请稍后重试。')
            with TemporaryDirectory(prefix='library-', dir=self.directory) as temporary:
                files = []
                for index, name in enumerate(payload['packages']):
                    if cancelled():
                        raise RemoteError('连接已断开；重连后可重试并复用已上传文件。')
                    progress({'phase': 'packaging', 'package': name, 'index': index + 1, 'total': len(payload['packages'])})
                    wheel = export_provider(self.service.plugins, state, name, Path(temporary)/str(index))
                    reference = transfer.upload(wheel, progress=progress, cancel=cancelled)
                    files.append({'filename': wheel.name, 'reference': reference})
                progress({'phase': 'installing'})
                info = connection.call('library_install', {'files': files, 'remote_revision': checked['remote_revision']})
                deadline = time.monotonic() + 900
                while info.get('registry_refresh', {}).get('running'):
                    if cancelled() or time.monotonic() > deadline:
                        raise RemoteError('服务端安装可能仍在继续；重新连接并检查算子库以确认结果。')
                    time.sleep(.5)
                    info = connection.call('refresh_status', {})
                if info.get('registry_refresh', {}).get('error'):
                    raise RemoteError(info['registry_refresh']['error'])
                with self.lock:
                    if cancelled():
                        raise RemoteError('连接已改变；请重新检查算子库。')
                    connection.info = info
                result = self.check_library(key)
                if any(p['missing'] for p in result['packages'] if p['name'] in payload['packages']):
                    raise RemoteError('服务端仍缺少选中的算子，请重新检查维护结果。')
                progress({'status': 'complete', 'phase': 'complete', 'result': result})
        except Exception as exc:
            progress({'status': 'failed', 'error': str(exc)})
        finally:
            if remote_reserved:
                try:
                    connection.call('transport_release', {'id': lease})
                except Exception:
                    pass  # The server expires inactive transport reservations.
            if local_reserved:
                admission.release(lease)

    def invalidate(self, key, error=None):
        """Drop a cached channel whose peer stopped answering.

        The desktop polls ``status`` every few seconds and only looks at the
        in-memory flag, so a dead channel used to keep reporting
        ``connected: true`` while every call timed out.  A failed call is the
        cheapest liveness probe we have, so it retires the channel.
        """
        with self.lock:
            connection = self.connections.pop(key, None)
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
            self.pools.pop(key, None)
            info = self.directory/(key+'.catalog.json')
            if error and info.exists():
                try:
                    import json
                    payload = json.loads(info.read_text(encoding='utf-8'))
                except Exception:
                    payload = None
                if isinstance(payload, dict):
                    payload['connection_error'] = str(error)[:400]
                    try:
                        info.write_text(json.dumps(payload), encoding='utf-8')
                    except Exception:
                        pass

    def disconnect(self, key):
        with self.lock:
            cancel = self.connecting.pop(key, None)
            if cancel is not None: cancel.set()
            self.pools.pop(key, None)
            connection = self.connections.pop(key, None)
            if connection: connection.close()
            self.credentials.pop(key, None)

    def close(self):
        for event in self.connecting.values(): event.set()
        for key in list(self.connections): self.disconnect(key)
        self.pending_keys.clear()

    def remove(self, key):
        with self.lock:
            if key in self.connecting:
                raise RemoteError('请先取消连接，等待环境准备结束后移除。')
            self.profile(key); self.disconnect(key)
            del self.state['profiles'][key]
            self.state['jobs'] = {k:v for k,v in self.state['jobs'].items() if v['profile_id'] != key}
            (self.directory/(key+'.catalog.json')).unlink(missing_ok=True)
            self.persist()

    def install_dependency(self, key: str, name: str, payload: dict) -> dict:
        return self.call(key, 'environments_dependency', {
            'name': name,
            'kind': str(payload.get('kind') or ''),
            'requirement': str(payload.get('name') or ''),
        })

    def cancel_environment(self, key: str, name: str) -> dict:
        """Cancel one environment preparation on the remote agent."""
        return self.call(key, 'environments_cancel', {'name': name})

    def environments(self, key: str) -> dict:
        return self.call(key, 'environments')

    def prepare_environments(self, key: str, names=None, dependencies: bool = False,
                             force: bool = False) -> dict:
        return self.call(key, 'environments_prepare',
                         {'names': names, 'dependencies': dependencies, 'force': force})

    def environment_retry(self, key: str, name: str) -> dict:
        return self.call(key, 'environments_retry', {'name': name})

    def environment_log(self, key: str, name: str, limit: int = 200) -> dict:
        return self.call(key, 'environments_log', {'name': name, 'limit': limit})

    def environment_repair(self, key: str, name: str) -> dict:
        return self.call(key, 'environments_repair', {'name': name})

    def call(self, key, method, params=None):
        profile = self.profile(key)
        for attempt in (0, 1):
            connection = self.connections.get(key)
            if not connection or not connection.connected:
                connection = self._reconnect_key_profile(key, profile)
                if not connection:
                    raise RemoteError(
                        '服务器未连接。请在服务器面板重新连接，服务器上的任务会继续运行。',
                        code='remote_disconnected',
                    )
            try:
                return connection.call(method, params)
            except RemoteError as exc:
                # A channel can look connected while the peer is gone.  Give the
                # key profile one silent reconnect before reporting the break.
                if attempt or exc.code != 'remote_disconnected':
                    raise
                self.disconnect(key)
        raise RemoteError('服务器未连接。请在服务器面板重新连接，服务器上的任务会继续运行。',
                          code='remote_disconnected')

    def catalog(self, graph):
        key = remote_profile(graph)
        self.profile(key)
        info = read_json(self.directory/(key+'.catalog.json'))
        if not info: raise RemoteError('先连接服务器，读取服务器算子注册表。')
        return info['catalog']


    def _reconnect_key_profile(self, key, profile):
        """Restore a key/agent profile in place; password profiles stay manual."""
        if profile.get('auth', 'password') == 'password':
            return None
        try:
            self.connect(key, {})
        except Exception:  # noqa: BLE001 - the caller reports the honest reason
            return None
        return self.connections.get(key)

    def prepare(self, graph, *, require_connection=False):
        from .parameters import freeze_graph
        from .routes import prepare_interface
        key = remote_profile(graph)
        if require_connection:
            profile = self.profile(key)
            if not profile.get('workspace'):
                raise RemoteError('服务器连接尚未准备完成，请重新连接服务器后再运行。', code='remote_disconnected')
            connection = self.connections.get(key)
            if not connection or not connection.connected:
                connection = self._reconnect_key_profile(key, profile)
            if not connection or not connection.connected:
                raise RemoteError('服务器连接已断开。请重新连接服务器后再运行；服务器上的任务会继续运行。', code='remote_disconnected')
        catalog = self.catalog(graph)
        state = read_json(self.directory/(remote_profile(graph)+'.catalog.json')) or {}
        check = state.get('library_check') or {}
        if check.get('replacement_required'):
            raise RemoteError('服务端算子库与本地版本不一致，请先安装 / 升级服务端后再运行。',
                              code='library_replacement_required')
        inventory = (check.get('inventory') or {}).get('remote') or {}
        if inventory:
            catalog_now = self.catalog(graph)
            wanted = {}
            for node in graph.nodes:
                if node.kind == 'operator' and node.operator:
                    wanted[('operator', node.operator)] = True
                elif node.kind == 'source' and node.source and node.source.reader:
                    wanted[('reader', node.source.reader)] = True
            local_ids = {}
            for kind, field in (('operator', 'operators'), ('reader', 'readers')):
                for descriptor in catalog_now.get(field, []):
                    impl = descriptor.get('implementation') or {}
                    local_ids[(kind, descriptor['id'])] = {
                        'code_sha': impl.get('code_sha'),
                        'declaration_sha': impl.get('declaration_sha'),
                    }
            problems = []
            for kind, name in sorted(wanted):
                remote_entry = inventory.get(f'{kind}:{name}')
                if remote_entry is None:
                    problems.append(f'{kind} {name}: 服务端未安装')
                    continue
                local_entry = local_ids.get((kind, name)) or {}
                for field in ('code_sha', 'declaration_sha'):
                    expected = local_entry.get(field)
                    actual = remote_entry.get(field)
                    if expected and actual and expected != actual:
                        problems.append(f"{kind} {name}: {field} {actual[:12]} != {expected[:12]}")
            if problems:
                detail = '；'.join(problems[:5])
                more = f'（共 {len(problems)} 项）' if len(problems) > 5 else ''
                raise RemoteError(f'服务端算子与本地身份不一致：{detail}{more}。请先同步算子库再运行。',
                                  code='operator_identity_mismatch')
        graph = graph.model_copy(deep=True)
        from operon.pins import graphs
        for part in graphs(graph):
            self._stage_exchange_inputs(part)
            used = {node.operator for node in part.nodes if node.kind == 'operator'}
            # Readers are keyed by file extension; the server resolves ambiguous
            # companion formats when validating the actual server files.
            from .source_paths import source_candidates
            for node in part.nodes:
                if node.source and node.source.path and node.id not in part.runtime.get('exchange_inputs', []):
                    used.update(r['id'] for r in source_candidates(graph, catalog, self.service.root,
                                node.source.path, node.source.location, node.source.reader,
                                input_roots=self.service.settings.input_roots, storage_ref=node.source.storage_ref))
            for descriptor in catalog['operators'] + catalog.get('readers', []):
                if descriptor['id'] in used and descriptor.get('implementation'):
                    current = deepcopy(descriptor['implementation'])
                    previous = part.plugin_lock.get(descriptor['id'])
                    if previous != current:
                        if previous is not None:
                            # Keep the old pin as a string: plugin_lock values are
                            # dict[str, str] and must survive JSON round-trips.
                            current['migrated_from'] = json.dumps(previous, sort_keys=True)
                        part.plugin_lock[descriptor['id']] = current
        # Saved canvas snapshots remain editable offline. Fresh server pins are
        # resolved on submission; existing pins are never silently discarded.
        return prepare_interface(freeze_graph(graph, catalog, self.service.root,
                                 input_roots=self.service.settings.input_roots), catalog, self.service.root,
                                 input_roots=self.service.settings.input_roots)

    def _stage_exchange_inputs(self, part):
        """Upload an exchange input that still lives on this machine.

        ``runtime.exchange_inputs`` marks a source whose file the server already
        owns.  A client that points one at a local file expects the platform to
        move it (P0-3), but the exchange area is only a name on the server, so
        submission used to fail with ``input file unavailable``.  Copy the file
        into the service directory and let the ordinary input transfer carry it:
        the declaration is then unnecessary and is dropped.
        """
        from operon.planning.models import Source
        import hashlib as _hashlib
        import shutil as _shutil

        declared = list(part.runtime.get('exchange_inputs') or [])
        if not declared:
            return
        keep = []
        for identifier in declared:
            node = next((item for item in part.nodes if item.id == identifier), None)
            if node is None or not node.source or not node.source.path:
                keep.append(identifier)
                continue
            raw = str(node.source.path)
            candidate = Path(raw)
            if not candidate.is_absolute():
                candidate = self.service.root / raw
            if not candidate.is_file():
                keep.append(identifier)
                continue
            digest = _hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]
            folder = self.service.directory / 'exchange' / 'inputs' / digest
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / candidate.name
            if not target.is_file() or target.stat().st_size != candidate.stat().st_size:
                _shutil.copyfile(candidate, target)
            relative = target.relative_to(self.service.root).as_posix()
            node.source.path = relative
            try:
                node.source.location = {'kind': 'local'}
            except Exception:  # noqa: BLE001
                pass
            contracts = part.runtime.get('exchange_contracts')
            if isinstance(contracts, dict):
                contracts.pop(identifier, None)
        part.runtime['exchange_inputs'] = keep

    def wrap_job(self, key, job):
        job = deepcopy(job)
        remote_id = job['id']; local_id = 'ssh-'+key+'-'+remote_id
        profile = self.profile(key)
        remote = {'profile_id': key, 'job_id': remote_id, 'name': profile['name'], 'workspace': profile['workspace']}
        parent = (job.get('execution_parent_id') or
                  (job.get('graph') or {}).get('runtime', {}).get('execution_parent_id') or
                  self.state['jobs'].get(local_id, {}).get('summary', {}).get('execution_parent_id'))
        if parent:
            # Reconnect bootstrap commonly contains only history summaries.
            # Preserve lineage learned from a previous detailed job response.
            job['execution_parent_id'] = parent
        job.update(id=local_id, remote=remote)
        entry = self.state['jobs'].get(local_id) or {}
        entry.update({'profile_id': key, 'job_id': remote_id,
            'summary': {k:job[k] for k in ('id','name','status','created_at','finished_at','error','remote',
                                          'execution_parent_id') if k in job}})
        entry['checked'] = time.monotonic()
        if entry.get('sync'):
            job['sync'] = dict(entry['sync'])
        self.state['jobs'][local_id] = entry
        return job

    def owns(self, key):
        return key.startswith('ssh-')

    def reference(self, key):
        if key not in self.state['jobs']: raise KeyError('找不到远程运行记录，请连接服务器刷新。')
        return self.state['jobs'][key]

    def launch(self, graph):
        key = remote_profile(graph)
        graph = self.prepare(graph, require_connection=True)
        payload = graph.model_dump(mode='json')
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        pending_key = key+':'+digest
        with self.lock:
            request_id = self.state['pending'].setdefault(pending_key, uuid.uuid4().hex)
            self.persist()
        job = self.call(key, 'run', {'graph': payload, 'request_id': request_id})
        with self.lock:
            result = self.wrap_job(key, job)
            self.state['pending'].pop(pending_key, None); self.persist()
        # A submitted remote job mirrors its whole run directory back to the
        # originating machine even when no client polls the job status: the
        # worker waits for a terminal state and then copies the tree.
        try:
            self.request_sync(result['id'], watch=True)
        except Exception:
            pass
        return result

    def job(self, key):
        ref = self.reference(key)
        result = self.wrap_job(ref['profile_id'], self.call(ref['profile_id'], 'job', {'job_id': ref['job_id']}))
        if str(result.get('status') or '') in self.TERMINAL_JOB_STATES:
            self.request_sync(key)
        self.persist(); return result

    def fetch_output(self, profile, job_id, kind, **fields):
        """Resolve an authorized job output, then reuse the resumable transfer cache."""
        from .transfers import TransferClient
        from operon.remote.transfers import basename
        self.profile(profile)
        result = self.call(profile, 'output_file', {'job_id': job_id, 'kind': kind, **fields})
        name = basename(result['name'])
        if kind == 'figure' and fields.get('format') and Path(name).suffix.lower() != '.' + fields['format']:
            raise ValueError('服务器尚不支持打开此图表格式，请更新服务端后重试。')
        client = TransferClient(lambda method, params=None: self.call(profile, method, params),
                                self.service.directory / 'exchange' / profile)
        identity = hashlib.sha256(json.dumps([job_id, kind, fields], sort_keys=True).encode()).hexdigest()[:24]
        downloaded = client.download(result['path'], client.cache_dir / 'results' / identity / name)
        return Path(downloaded['path'])

    def result_files(self, key):
        ref = self.reference(key)
        return self.call(ref['profile_id'], 'result_files', {'job_id': ref['job_id']})

    def result_file(self, key, path):
        return self._output(key, 'result', path=path)

    def result_files_for(self, profile_id, job_id):
        return self.call(profile_id, 'result_files', {'job_id': job_id})

    def preview(self, key, artifact_id, offset=0, limit=20):
        ref = self.reference(key)
        # Sampling happens on the server; opening a preview never downloads the array.
        return self.call(ref['profile_id'], 'preview', {'job_id': ref['job_id'], 'artifact_id': artifact_id,
                                                        'offset': offset, 'limit': limit})

    def ensure(self, key):
        """Idempotently restore an SSH connection; key/agent auth needs no secret."""
        profile = self.profile(key)
        state = next((item for item in self.status()
                      if (item.get('profile') or {}).get('id') == key), None)
        if state and state.get('connected'):
            return {'connected': True, 'profile_id': key, 'latency': None}
        if profile.get('auth', 'password') == 'password':
            raise ValueError('服务器需要密码认证，请调用 /api/remote/{key}/connect 提供本次会话密码')
        value = self.connect(key, {})
        return {'connected': True, 'profile_id': key, 'latency': value.get('latency') if isinstance(value, dict) else None}

    def artifact(self, key, artifact_id):
        match = next((a for a in (self.job(key).get('report') or {}).get('artifacts', [])
                      if a['artifact_id'] == artifact_id and a.get('disk_uri')), None)
        if not match:
            raise KeyError('产物尚未保存，或这次运行没有保留它。')
        return self._output(key, 'artifact', artifact_id=artifact_id), match

    def _output(self, key, kind, **fields):
        ref = self.reference(key)
        return self.fetch_output(ref['profile_id'], ref['job_id'], kind, **fields)

    def artifact_file(self, key, artifact_id, role):
        return self._output(key, 'artifact_file', artifact_id=artifact_id, role=role)

    def export_file(self, key, index):
        return self._output(key, 'export', index=index)

    def figure_file(self, key, index, format=None, figure_id=None):
        return self._output(key, 'figure', index=index, **({'format': format} if format else {}), **({'figure_id': figure_id} if figure_id is not None else {}))

    def cancel(self, key):
        ref = self.reference(key)
        result = self.wrap_job(ref['profile_id'], self.call(ref['profile_id'], 'cancel', {'job_id': ref['job_id']}))
        self.persist(); return result

    def poll(self, key, offsets):
        ref = self.reference(key)
        result = self.call(ref['profile_id'], 'poll', {'job_id': ref['job_id'], 'offsets': offsets})
        result['job'] = self.wrap_job(ref['profile_id'], result['job'])
        self.persist(); return result

    def history(self):
        self.resume_syncs()
        values = []
        for item in self.state['jobs'].values():
            summary = dict(item.get('summary') or {})
            if item.get('sync'):
                summary['sync'] = dict(item['sync'])
            values.append(summary)
        return values

    TERMINAL_JOB_STATES = frozenset({'complete', 'failed', 'cancelled', 'interrupted', 'recovery_required'})

    def results_dir(self, key):
        return self.service.directory / 'results' / key

    def run_files(self, key):
        """List every file of one remote run directory (whole tree)."""
        ref = self.reference(key)
        return self.call(ref['profile_id'], 'run_files', {'job_id': ref['job_id']})

    def run_file(self, key, relative):
        """Resolve one file inside a remote run directory for transfer."""
        return self._output(key, 'run', path=relative)

    def request_sync(self, key, force=False, watch=False):
        """Mirror a finished remote job's results into the local workspace."""
        with self._sync_lock:
            entry = self.state['jobs'].get(key)
            if entry is None or key in self.syncing:
                return
            if (entry.get('sync') or {}).get('status') == 'done' and not force:
                return
            self.syncing.add(key)
        threading.Thread(target=self._sync_worker, args=(key, force, watch), daemon=True,
                         name='operon-result-sync').start()

    def resume_syncs(self):
        with self._sync_lock:
            if self._resumed:
                return
            self._resumed = True
            entries = [(key, dict(value)) for key, value in self.state['jobs'].items()]
        for key, entry in entries:
            status = str((entry.get('summary') or {}).get('status') or '')
            if status and status not in self.TERMINAL_JOB_STATES:
                self.request_sync(key, watch=True)
            elif not entry.get('sync'):
                self.request_sync(key)

    def _sync_worker(self, key, force, watch):
        try:
            deadline = time.monotonic() + (6 * 3600 if watch else 0)
            while True:
                entry = self.state['jobs'].get(key)
                if not entry:
                    return
                job = self.wrap_job(entry['profile_id'],
                                    self.call(entry['profile_id'], 'job', {'job_id': entry['job_id']}))
                status = str(job.get('status') or '')
                if status in self.TERMINAL_JOB_STATES:
                    break
                if time.monotonic() > deadline:
                    return
                time.sleep(10)
            listing = self.result_files(key)
            files = listing.get('files') or []
            root = self.results_dir(key)
            remote_root = str((listing or {}).get('root') or '')
            remote_workspace = str((self.state['jobs'].get(key, {}).get('remote') or {}).get('workspace') or '')
            if remote_root and remote_workspace:
                try:
                    relative_root = PurePosixPath(remote_root).relative_to(PurePosixPath(remote_workspace))
                    root = self.service.root.joinpath(*relative_root.parts)
                except ValueError:
                    pass
            # One run directory is mirrored as a whole: stale local files are
            # removed first, every remote file is transferred, and sizes are
            # compared so the local tree can be trusted byte for byte.
            if root.is_dir():
                shutil.rmtree(root)
            root.mkdir(parents=True, exist_ok=True)
            downloaded = transferred = 0
            manifest = []
            for item in files:
                relative = str(item.get('path') or '')
                parts = PurePosixPath(relative).parts
                if not parts or PurePosixPath(relative).is_absolute() or '..' in parts:
                    continue
                target = root.joinpath(*parts)
                size = int(item.get('bytes') or 0)
                source = self.result_file(key, relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                if target.stat().st_size != size:
                    raise RemoteError('同步校验失败：%s 字节数不一致。' % relative, code='sync_mismatch')
                downloaded += 1
                transferred += size
                manifest.append({'path': relative, 'bytes': size})
            records = self.directory / 'sync'
            records.mkdir(parents=True, exist_ok=True)
            (records / (key + '.json')).write_text(json.dumps({
                'job': key, 'root': str(root), 'files': manifest, 'bytes': transferred,
                'at': datetime.now(timezone.utc).isoformat(timespec='seconds')},
                ensure_ascii=False, indent=2), encoding='utf-8')
            self.state['jobs'][key]['sync'] = {
                'status': 'done', 'files': len(manifest), 'downloaded': downloaded, 'bytes': transferred,
                'dir': str(root), 'verified': True,
                'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
        except Exception as error:  # noqa: BLE001 - a failed mirror must not hide the job
            if key in self.state['jobs']:
                self.state['jobs'][key]['sync'] = {
                    'status': 'failed', 'error': str(error)[:500],
                    'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
        finally:
            with self._sync_lock:
                self.syncing.discard(key)
            self.persist()
