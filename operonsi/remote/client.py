"""Explicit host trust and framed SSH control, including bounded file chunks."""
import base64
from collections import deque
import hashlib
import json
import os
import re
import shlex
import threading
import time
import uuid

from . import RETIRED_SUBMISSIONS
from .protocol import ANSI, Decoder, transmit

# A remote call that keeps receiving frames is making progress; only the
# inactivity window should end it. Set OPERONSI_RPC_HARD_SECONDS to restore a
# wall-clock ceiling for a deployment that needs one.
RPC_HARD_SECONDS = float(os.environ.get('OPERONSI_RPC_HARD_SECONDS', '0') or 0)


class RemoteError(ValueError):
    def __init__(self, message, *, code='remote_error', node_id=None, details=None):
        super().__init__(message)
        self.code, self.node_id, self.details = code, node_id, details


def check_method(method):
    if method in RETIRED_SUBMISSIONS or method == 'run_capsule':
        from operonsi.documents import capsule_required
        error = capsule_required()
        raise RemoteError(str(error), code=error.code)


class HostKeyRequired(RemoteError):
    def __init__(self, key, changed=False):
        self.key = {'type': key.get_name(), 'base64': key.get_base64(),
                    'fingerprint': 'SHA256:'+base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')}
        self.changed = changed
        super().__init__('服务器主机密钥已变化，请核对指纹。' if changed else '首次连接，请核对服务器主机指纹。', code='host_key_required')


class SSHConnection:
    def __init__(self, profile, credentials, *, progress=None, cancel=None, install=False, cached_info=None, force=False):
        import paramiko
        self.profile, self.lock = profile, threading.RLock()
        self.build = profile.get('build')
        self.channel = None
        self.client = paramiko.SSHClient()
        self.buffer, self.lines, self.stderr = b'', deque(), ''
        trusted = profile.get('host_key')
        class Trust(paramiko.MissingHostKeyPolicy):
            def missing_host_key(policy, client, hostname, key):
                if not trusted or trusted['type'] != key.get_name() or trusted['base64'] != key.get_base64():
                    raise HostKeyRequired(key, changed=bool(trusted))
        self.client.set_missing_host_key_policy(Trust())
        try:
            self.client.connect(profile['host'], port=profile['port'], username=profile['username'],
                                password=credentials.get('password') or None,
                                passphrase=credentials.get('passphrase') or None,
                                key_filename=profile.get('key_path') or None,
                                allow_agent=profile['auth'] == 'agent', look_for_keys=profile['auth'] == 'agent',
                                timeout=20, auth_timeout=30, banner_timeout=30)
            managed = profile.get('environment') == 'managed'
            def bridge_command():
                # Tools installed alongside Python must be visible to workers.
                from pathlib import PurePosixPath
                path = str(PurePosixPath(profile['python']).parent)
                prefix = ('export PATH=' + shlex.quote(path) + ':"$PATH"; ') if managed else ''
                return (prefix + 'unset PYTHONHOME PYTHONPATH; export PYTHONNOUSERSITE=1; cd -- '
                        + shlex.quote(profile['app_dir']) + ' && exec ' + shlex.quote(profile['python'])
                        + ' -u -m operonsi.remote.server --workspace ' + shlex.quote(profile['workspace'])
                        + (' --upgrade' if install else '') + (' --force-upgrade' if force else ''))
            if profile.get('mode', 'exec') == 'shell':
                self.channel = self.client.invoke_shell(term='vt100', width=160, height=50)
                self._enter_shell(profile.get('menu_choice', ''))
                # Binary container envelopes must not undergo terminal newline
                # rewriting: it changes both their length header and payload.
                self.channel.sendall(('stty -echo -opost; ' + ('PS1=; PS2=;' if managed else bridge_command()) + '\n').encode())
                self.channel.sendall(b'\n')
            else:
                self.channel = self.client.get_transport().open_session(timeout=20)
                self.channel.settimeout(2)
                self.channel.exec_command('bash --noprofile --norc' if managed else bridge_command())
            self.client.get_transport().set_keepalive(20)
            self.channel.settimeout(2)
            if managed:
                from .provision import locate, provision
                profile = (provision(self, profile, progress or (lambda message: None),
                                     cancel or threading.Event(), expected=self.build or None, force=force)
                           if install else locate(self, profile, progress or (lambda message: None),
                                                  cancel or threading.Event(), expected=self.build or None))
                self.profile = profile
                self.channel.sendall((bridge_command() + '\n').encode())
            deadline = time.monotonic()+90
            while True:
                line = self._line(deadline)
                if line.strip() == 'OPERONSI_REMOTE_READY 1': break
                if line.startswith('OPERONSI_REMOTE_ERROR '):
                    try: failure = json.loads(line.split(' ', 1)[1])
                    except ValueError: failure = {}
                    raise RemoteError(failure.get('error', '服务端无法完成握手。'),
                                      code=failure.get('code', 'handshake_required'))
                self.stderr = (self.stderr + line + '\n')[-6000:]
            if progress: progress('确认服务端接口、算子清单与依赖状态')
            self.info = self.handshake(cached_info)
        except BaseException:
            self.close()
            raise

    def handshake(self, cached_info=None):
        from .protocol import VERSION
        from operonsi_sdk.protocol import PROTOCOL_VERSION
        from .handshake import CAPABILITIES, ENGINE_CAPABILITIES
        capabilities = list(CAPABILITIES)
        cached_info = cached_info or {}
        build = getattr(self, 'build', None)
        managed = (getattr(self, 'profile', None) or {}).get('environment') == 'managed'
        known = cached_info.get('handshake', {}).get('catalog_digest')
        params = {'version': 1, 'protocol_version': VERSION, 'operator_protocol': PROTOCOL_VERSION,
                  'required_capabilities': capabilities,
                  'optional_capabilities': list(ENGINE_CAPABILITIES)}
        if known and cached_info.get('catalog'):
            params['known_catalog_digest'] = known
        if build:
            params['build_id'] = build['build_id']
        try:
            info = self.call('handshake', params)
        except RemoteError as exc:
            if 'Unknown remote operation' in str(exc):
                raise RemoteError('此服务端尚不支持清单握手，请先升级一次服务端。日常连接不会自动覆盖服务端。',
                                  code='handshake_required') from exc
            raise
        handshake = info.get('handshake', {})
        if (info.get('protocol_version') != VERSION or handshake.get('version') != 1 or
                handshake.get('operator_protocol') != PROTOCOL_VERSION or
                not set(capabilities) <= set(handshake.get('capabilities', []))):
            raise RemoteError('服务端接口或能力不兼容，请安装兼容的服务端版本。', code='handshake_incompatible')
        # Optional engine capabilities are additive.  An older server simply
        # lacks them and the client uses the documented legacy paths.
        info['engine_capabilities'] = sorted(set(handshake.get('engine_capabilities', [])) &
                                             set(ENGINE_CAPABILITIES))
        remote_build = info.get('build') or handshake.get('build') or {}
        if managed and build and remote_build:
            from operonsi.build_identity import matches
            if not matches(build, remote_build):
                raise RemoteError('服务端代码或算子库与桌面端不一致；请安装 / 升级服务端后再连接。',
                                  code='stale_build')
        if info.get('catalog_unchanged'):
            if not known or handshake.get('catalog_digest') != known or not cached_info.get('catalog'):
                raise RemoteError('服务端清单缓存无法确认，请重新连接。', code='handshake_incompatible')
            if managed and build and not remote_build:
                raise RemoteError('服务端未报告构建身份，请安装 / 升级服务端。', code='stale_build')
            info['catalog'] = cached_info['catalog']
        if not isinstance(info.get('catalog'), dict):
            raise RemoteError('服务端未提供有效算子清单。', code='handshake_incompatible')
        return info

    def supports(self, capability):
        return capability in (getattr(self, 'info', {}) or {}).get('engine_capabilities', [])

    @property
    def connected(self):
        return bool(self.channel and not self.channel.closed and self.client.get_transport()
                    and self.client.get_transport().is_active())

    def _enter_shell(self, choice):
        deadline = time.monotonic()+90
        output, sent, last = '', 0, time.monotonic()
        last_output = time.monotonic()
        while time.monotonic() < deadline:
            if self.channel.recv_ready():
                data = self.channel.recv(65536)
                output = (output + data.decode('utf-8', errors='replace'))[-16000:]
                last_output = time.monotonic()
            clean = ANSI.sub('', output).replace('\r', '')
            self.stderr = clean[-6000:]
            if re.search(r'(?:^|\n)[^\n]*[\w/:~][#$] ?$', clean):
                return
            # Only a user-configured numeric menu choice is sent to a gateway.
            if choice and not sent and time.monotonic()-last_output >= 1 and re.search(r'(?m)^\s*'+re.escape(choice)+r'\s', clean):
                self.channel.sendall(choice+'\n'); sent = 1; last=time.monotonic()
            elif sent >= 1 and time.monotonic()-last > 5:
                # Some numbered gateways wait for a second line before attaching
                # the selected PTY. Never repeat the choice into a pending shell.
                self.channel.sendall('\n'); sent += 1; last = time.monotonic()
            if self.channel.closed:
                raise RemoteError('SSH 网关关闭了连接。')
            time.sleep(.1)
        raise RemoteError('未能进入服务器终端；请核对网关实例编号，或使用普通 SSH 模式。')

    def _line(self, deadline):
        while time.monotonic() < deadline:
            if self.lines:
                return ANSI.sub('', self.lines.popleft().decode('utf-8', errors='replace')).rstrip('\r')
            if self.channel.recv_stderr_ready():
                self.stderr = (self.stderr + self.channel.recv_stderr(65536).decode('utf-8', errors='replace'))[-6000:]
            if self.channel.recv_ready():
                data = self.channel.recv(65536)
                self.buffer += data
                parts = self.buffer.split(b'\n'); self.buffer = parts.pop(); self.lines.extend(parts)
                continue
            if self.channel.closed or self.channel.exit_status_ready():
                # P0-1: the channel dying mid-command says nothing about the
                # installed Python version.  A tunnel reset or an sshd idle
                # timeout looks exactly like this, and the remote installer
                # keeps running after the desktop gives up, so name the real
                # cause and keep the tail that explains it.
                raise RemoteError(
                    '服务器连接在等待期间被关闭（网络或隧道中断、会话超时）；'
                    '远端命令可能仍在继续，重连后重试即可续作。\n'
                    + self.stderr[-2000:], code='remote_disconnected')
            time.sleep(.02)
        raise TimeoutError('服务器响应超时；任务可能仍在服务器运行，重连后查看运行记录。')

    def call(self, method, params=None):
        check_method(method)
        with self.lock:
            if not self.connected:
                raise RemoteError('服务器未连接，请重新连接后查看任务。', code='remote_disconnected')
            identity = uuid.uuid4().hex
            try:
                transmit({'id': identity, 'method': method, 'params': params or {}}, 'Q',
                         lambda part: self.channel.sendall(part.encode()), self._line)
                decoder = Decoder('R')
                hard_deadline = (time.monotonic() + RPC_HARD_SECONDS) if RPC_HARD_SECONDS else float('inf')
                # Explicit dependency repair can download/build packages before
                # returning its first frame. Ordinary metadata RPC stays short.
                response_timeout = (1800 if method == 'validate_environment' and (params or {}).get('repair') is True
                            else 300 if method in ('environments', 'environments_prepare', 'environments_log')
                            else 100)
                deadline = min(hard_deadline, time.monotonic() + response_timeout)
                progress = 0
                while True:
                    try: response = decoder.feed(self._line(deadline))
                    except ValueError: continue  # No receipt; sender retries a damaged frame.
                    # A large catalog may take longer than 100 seconds over an
                    # acknowledged PTY gateway. Only new valid frames renew the
                    # inactivity deadline; duplicate/noisy traffic cannot do so.
                    if decoder.progress > progress:
                        progress = decoder.progress
                        deadline = min(hard_deadline, time.monotonic() + response_timeout)
                    if decoder.ack: self.channel.sendall(decoder.ack.encode())
                    if response is None or response.get('id') != identity: continue
                    if not response.get('ok'):
                        message = response.get('error', 'Remote operation failed')
                        details = response.get('details')
                        if isinstance(details, dict) and response.get('code') in (
                                'service_unavailable', 'remote_transport_error'):
                            hint = details.get('path') or details.get('socket')
                            trace_id = details.get('trace_id')
                            if hint or trace_id:
                                message += (' (server diagnostics: ' + (hint or 'server log')
                                            + (f', trace {trace_id}' if trace_id else '') + ')')
                        raise RemoteError(message, code=response.get('code', 'remote_error'),
                                          node_id=response.get('node_id'), details=details)
                    return response['value']
            except RemoteError as exc:
                if exc.code == 'remote_disconnected': self.close()
                raise
            except Exception as exc:
                self.close()
                raise RemoteError('SSH 连接中断；服务器任务不会因此停止。请重新连接。', code='remote_disconnected') from exc

    def close(self):
        if self.channel:
            # Gateway PTYs can survive the SSH channel's close. Explicitly end
            # this stdio bridge; the shared daemon and its jobs keep running.
            try:
                if self.channel.send_ready():
                    self.channel.send(b'OPERONSI_REMOTE_CLOSE 1\n')
                    self.channel.shutdown_write()
            except Exception:  # best effort on a broken transport
                pass
            self.channel.close()
        self.client.close()
