"""Expose the application update flow to the desktop UI.

Every endpoint answers with a JSON receipt that carries a human readable
``message``: the UI never has to guess whether a click was accepted, and a
failure always names what happened, why, and what to do next.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from operonsi import updates


def _identity(service):
    """The update identity of the running server, anchored to its workspace."""
    identity = updates.identity()
    workspace = Path(service.root)
    if workspace != identity.workspace:
        identity = replace(identity, workspace=workspace)
    return identity


def _error(exc, status, code):
    detail = getattr(exc, 'detail', None)
    message = str(exc)
    content = {'error': {'code': code, 'message': message}}
    # `detail` mirrors FastAPI's own convention so a generic client renders the
    # sentence instead of a placeholder; the structured copy stays under `error`.
    content['detail'] = message
    if detail:
        content['error']['detail'] = detail
    return JSONResponse(status_code=status, content=content)


def mount_updates(app, service):
    """Register the update routes; ``service`` supplies the workspace root."""

    @app.get('/api/updates/check')
    async def check_route(channel: str = 'stable', refresh: bool = False):
        try:
            return await asyncio.to_thread(
                updates.check, identity=_identity(service), channel=channel, refresh=refresh,
            )
        except updates.UpdatesDisabled as exc:
            return _error(exc, 409, 'updates_disabled')
        except updates.UpdateError as exc:
            return _error(exc, 400, 'update_error')

    @app.post('/api/updates/download')
    async def download_route():
        try:
            return await asyncio.to_thread(updates.prepare, identity=_identity(service))
        except updates.UpdatesDisabled as exc:
            return _error(exc, 409, 'updates_disabled')
        except updates.UpdateError as exc:
            return _error(exc, 409, 'update_error')

    @app.get('/api/updates/state')
    async def state_route(request: Request):
        # The receipt names the install root; unauthenticated local callers must
        # not read it even though the rest of the state is harmless.
        import hmac
        token = getattr(app.state, 'token', '') or ''
        if token and not hmac.compare_digest(
                request.headers.get('x-studio-token', ''), token):
            return JSONResponse(status_code=403,
                                content={'detail': '本地会话已更新，请刷新页面。'})
        return await asyncio.to_thread(updates.status, identity=_identity(service))

    @app.post('/api/updates/apply')
    async def apply_route(request: Request):
        payload = {}
        if request.headers.get('content-length') not in (None, '', '0'):
            try:
                payload = await request.json()
            except ValueError as exc:
                raise HTTPException(400, '请求不是有效的 JSON。') from exc
        installer = payload.get('installer') if isinstance(payload, dict) else None
        if isinstance(payload, dict) and 'installer' in payload:
            return _error(updates.UpdateError(
                '安装器只能通过 MCP / Agent API 的受控路径传入。'), 400, 'installer_not_trusted')
        version = payload.get('version') if isinstance(payload, dict) else None
        close_jobs = bool(payload.get('close_jobs')) if isinstance(payload, dict) else False
        try:
            return await asyncio.to_thread(
                updates.apply, identity=_identity(service), installer=installer,
                version=version, close_jobs=close_jobs,
            )
        except updates.UpdatesDisabled as exc:
            return _error(exc, 409, 'updates_disabled')
        except updates.JobsRunning as exc:
            return _error(exc, 409, 'jobs_running')
        except updates.InstallerMissing as exc:
            return _error(exc, 409, 'installer_missing')
        except updates.UpdateError as exc:
            return _error(exc, 409, 'update_error')
