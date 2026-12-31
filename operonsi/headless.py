"""Headless loopback application host and per-profile detached lifecycle."""
from contextlib import asynccontextmanager
from dataclasses import replace
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from operonsi import __version__
from .application import Application
from .bridge import Bridge
from .control_api import mount_control
from src.web.access import AccessPolicy, admit
from src.web.storage import FileLock


def create_headless_app(settings):
    settings = replace(settings, manifest_only_registry=True)
    application = Application(settings)
    service = application.service

    @asynccontextmanager
    async def lifespan(app):
        bridge.publish(getattr(app.state, 'instance_url', None) or settings.instance_url)
        try:
            yield
        finally:
            bridge.close()
            application.shutdown()

    app = FastAPI(title='OperonSI application service', version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.headless = True
    app.state.application, app.state.service = application, service
    app.state.executions = application.executions
    bridge = Bridge(app, service, secrets.token_urlsafe(32))
    app.state.bridge = bridge
    policy = AccessPolicy.from_settings(settings)
    mount_control(app, application, bridge)
    from src.web.capsule_api import mount_capsules
    mount_capsules(app, application, bridge)
    from src.web.remote_capsule_api import mount_remote_capsules
    mount_remote_capsules(app, application, bridge)
    try:
        from .run_history import ensure_identity, resolve_own_tree
        tree_fp = resolve_own_tree(str(Path(__file__).resolve().parents[1]))
        if tree_fp:
            ensure_identity(str(Path(__file__).resolve().parents[1]), tree_fp)
    except Exception:
        pass  # a development checkout has no trees.json and needs no key

    @app.middleware('http')
    async def boundary(request, call_next):
        rejection = admit(request, policy)
        if rejection is not None:
            return rejection.response()
        service.refresh_catalog()
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.exception_handler(KeyError)
    async def missing(request, error):
        return JSONResponse({'code': 'not_found', 'message': str(error).strip("'")}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse({'code': getattr(error, 'code', 'invalid_request'), 'message': str(error),
                             'details': getattr(error, 'details', None)}, status_code=422)

    from operonsi.remote.client import RemoteError, HostKeyRequired
    @app.exception_handler(RemoteError)
    async def remote_error(request, error):
        payload = {'code': error.code, 'message': str(error)}
        if isinstance(error, HostKeyRequired):
            payload.update(fingerprint=error.key['fingerprint'], changed=error.changed)
        return JSONResponse(payload, status_code=409 if error.code == 'host_key_required' else 422)

    @app.get('/health')
    def health(request: Request):
        bridge.actor(request, 'context')
        return {'status': 'ok', 'version': __version__, 'headless': True}

    return app


LOOPBACK_HOSTS = ('127.0.0.1', 'localhost', '::1')
WILDCARD_HOSTS = ('0.0.0.0',)


def binding_notices(host, *, policy, port=0, data_dir=None):
    """Explain who can reach a non-loopback bind; loopback binds stay quiet."""
    if host in LOOPBACK_HOSTS:
        return []
    location = f'{host}:{port}'
    if not policy.origins and not policy.allow_remote:
        settings_hint = f'{data_dir}/config.json' if data_dir else '<data dir>/config.json'
        return [f'warning: listening on {location} but remote browsers will still receive 403;',
                'warning: only loopback origins are trusted.',
                f'warning: set server.allowed_origins in {settings_hint} (or OPERONSI_ALLOWED_ORIGINS)',
                'warning: and restart, or pass --allow-remote explicitly.']
    if policy.allow_remote and not policy.origins:
        addresses = ', '.join(sorted(policy.addresses)) or 'none resolved'
        return [f'warning: --allow-remote trusts every address this machine resolves to ({addresses});',
                'warning: set server.allowed_origins to pin the exact origins instead.']
    return ['note: trusted browser origins: ' + ', '.join(str(rule) for rule in policy.origins)]


def serve(*, profile_dir=None, workspace=None, data_dir=None, port=0, host='127.0.0.1',
          allow_remote=False):
    import uvicorn
    from src.web.profile import make_settings
    root = Path(__file__).resolve().parents[1]
    os.environ['OPERONSI_REGISTRY_MAINTENANCE'] = '1'
    settings = make_settings(root, profile_dir=profile_dir, workspace=workspace, data_dir=data_dir,
                             allow_remote=allow_remote)
    if not 0 <= port <= 65535:
        raise ValueError('port must be between 0 and 65535')
    host = str(host or '127.0.0.1').strip()
    if host not in LOOPBACK_HOSTS + WILDCARD_HOSTS:
        raise ValueError(
            '--host must be 127.0.0.1, localhost, ::1 or 0.0.0.0; to accept another name bind '
            '0.0.0.0 and list it in server.allowed_origins (or pass --allow-remote)')
    # Lifetime OS lock, separate from the short client-side startup lock. A
    # crash releases it; concurrent clients cannot leave competing daemons.
    with FileLock(settings.data_dir / 'agent/.headless-owner.lock', timeout=1):
        family = socket.AF_INET6 if ':' in host else socket.AF_INET
        with socket.socket(family) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            bound = sock.getsockname()[1]
            settings.instance_url = f'http://127.0.0.1:{bound}'
            policy = AccessPolicy.from_settings(settings)
            for notice in binding_notices(host, policy=policy, port=bound, data_dir=settings.data_dir):
                print(notice, file=sys.stderr)
            app = create_headless_app(settings)
            server = uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False))
            app.state.request_shutdown = lambda: setattr(server, 'should_exit', True)
            server.run(sockets=[sock])


def ensure_service(directory, *, workspace=None, require_api=1):
    from .client import instances, ClientError
    directory = Path(directory).resolve()
    with FileLock(directory / 'agent/.start.lock', timeout=120):
        available = [v for v in instances(directory) if v.get('api_version', 0) >= require_api]
        if available:
            return available
        root = Path(__file__).resolve().parents[1]
        log = directory / 'service.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1', PYTHONUNBUFFERED='1', OPERONSI_REGISTRY_MAINTENANCE='1')
        env['PYTHONPATH'] = os.pathsep.join([str(root), env.get('PYTHONPATH', '')])
        # The selected data directory always lives below its workspace. Use its
        # parent as the default isolated workspace; normal profiles use .studio.
        command = [sys.executable, '-m', 'operonsi', '--workspace', str(Path(workspace).resolve() if workspace else directory.parent), '--data-dir', str(directory), 'serve']
        with log.open('ab') as output:
            process = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                       stdout=output, stderr=subprocess.STDOUT,
                                       creationflags=(subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if os.name == 'nt' else 0,
                                       start_new_session=os.name != 'nt')
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            available = [v for v in instances(directory) if v.get('api_version', 0) >= require_api]
            if available:
                return available
            if process.poll() is not None:
                raise ClientError(f'OperonSI service exited during startup. See {log}', 'service_start_failed')
            time.sleep(.2)
        raise ClientError(f'OperonSI service is still starting. See {log}; retry service status.', 'service_start_timeout')
