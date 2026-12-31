"""Trusted Host/Origin admission for the desktop and headless application hosts.

Covers U135 (loopback trust boundary too loose) and U147 (binding a non-loopback
address without any origin restriction).  The tests drive the real ``admit``
call through a Starlette middleware registered exactly like ``create_app`` does;
the full application cannot be built cheaply on a network checkout (operator
library scan), so the boundary is exercised in isolation and a source guard keeps
both hosts wired to it.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from operonsi.headless import binding_notices
from src.web import access
from src.web.access import AccessPolicy, admit
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]
TOKEN = 'test-session-token'


def harness(policy):
    """Minimal host with the same middleware call ``create_app`` installs."""
    app = FastAPI()

    @app.middleware('http')
    async def local_boundary(request, call_next):
        rejection = admit(request, policy, token=TOKEN, enforce_csrf=True)
        if rejection is not None:
            return rejection.response()
        return await call_next(request)

    @app.get('/api/bootstrap')
    def bootstrap():
        return {'ok': True}

    @app.post('/api/validate')
    def validate(payload: dict):
        return {'ok': True}

    return app


def client_for(policy, host='127.0.0.1:8123'):
    return TestClient(harness(policy), base_url=f'http://{host}')


def get(client, origin=None, path='/api/bootstrap'):
    headers = {'origin': origin} if origin is not None else None
    return client.get(path, headers=headers)


def test_loopback_origin_is_admitted():
    client = client_for(AccessPolicy())
    assert get(client).status_code == 200
    assert get(client, 'http://127.0.0.1:8123').status_code == 200


def test_localhost_host_and_origin_are_admitted():
    client = client_for(AccessPolicy(), host='localhost:8123')
    assert get(client, 'http://localhost:8123').status_code == 200


def test_foreign_origin_is_rejected_without_reflection():
    response = get(client_for(AccessPolicy()), 'http://evil.test')
    assert response.status_code == 403
    assert response.json()['code'] == 'origin_not_allowed'
    assert 'access-control-allow-origin' not in response.headers
    assert 'evil.test' not in response.text


def test_untrusted_host_is_rejected():
    client = client_for(AccessPolicy(), host='192.168.1.10:8123')
    response = get(client, 'http://192.168.1.10:8123')
    assert response.status_code == 403
    assert response.json()['code'] == 'host_not_allowed'


def test_configured_lan_origin_is_admitted():
    origins = access.parse_allowed_origins('http://192.168.1.10:8123')
    policy = AccessPolicy(origins=origins)
    client = client_for(policy, host='192.168.1.10:8123')
    assert get(client, 'http://192.168.1.10:8123').status_code == 200
    assert get(client, 'http://192.168.1.11:8123').status_code == 403


def test_host_origin_mismatch_is_rejected():
    response = get(client_for(AccessPolicy()), 'http://127.0.0.1:9999')
    assert response.status_code == 403
    assert response.json()['code'] == 'origin_host_mismatch'


def test_origin_must_name_the_bound_port():
    # ``http://127.0.0.1`` means port 80, not the port the server listens on.
    response = get(client_for(AccessPolicy()), 'http://127.0.0.1')
    assert response.status_code == 403
    assert response.json()['code'] == 'origin_host_mismatch'


def test_origin_null_is_rejected():
    response = get(client_for(AccessPolicy()), 'null')
    assert response.status_code == 403
    assert response.json()['code'] == 'origin_not_allowed'


def test_write_without_origin_needs_the_session_token():
    client = client_for(AccessPolicy())
    denied = client.post('/api/validate', json={'nodes': []})
    assert denied.status_code == 403
    assert denied.json()['code'] == 'session_token_required'
    allowed = client.post('/api/validate', json={'nodes': []}, headers={'x-studio-token': TOKEN})
    assert allowed.status_code == 200


def test_agent_and_v1_writes_are_exempt_from_csrf():
    client = client_for(AccessPolicy())
    # Reaches the route (404) instead of the CSRF gate, proving the exemption.
    assert client.post('/api/v1/anything', json={}).status_code == 404


def test_allow_remote_trusts_only_this_machines_addresses(monkeypatch):
    monkeypatch.setattr(access, 'local_addresses', lambda: frozenset({'192.168.1.10'}))
    policy = AccessPolicy.from_settings(SimpleNamespace(allow_remote=True, allowed_origins=(), testing=False))
    client = client_for(policy, host='192.168.1.10:8123')
    assert get(client, 'http://192.168.1.10:8123').status_code == 200
    assert get(client, 'http://evil.test').status_code == 403


def test_allow_remote_off_ignores_this_machines_addresses(monkeypatch):
    monkeypatch.setattr(access, 'local_addresses', lambda: frozenset({'192.168.1.10'}))
    policy = AccessPolicy.from_settings(SimpleNamespace(allow_remote=False, allowed_origins=(), testing=False))
    client = client_for(policy, host='192.168.1.10:8123')
    assert get(client, 'http://192.168.1.10:8123').status_code == 403


def test_settings_allowed_origins_reach_the_policy():
    settings = Settings(ROOT, ROOT / '.probe-tmp', ROOT / 'frontend/dist',
                        allowed_origins=access.parse_allowed_origins('https://operonsi.example.org'))
    policy = AccessPolicy.from_settings(settings)
    assert get(client_for(policy, host='operonsi.example.org'), 'https://operonsi.example.org').status_code == 200


def test_wildcard_bind_without_whitelist_warns():
    notices = binding_notices('0.0.0.0', policy=AccessPolicy(), port=8123, data_dir=ROOT / '.probe-tmp')
    text = '\n'.join(notices)
    assert '403' in text
    assert 'server.allowed_origins' in text
    assert binding_notices('127.0.0.1', policy=AccessPolicy(), port=8123) == []


def test_allow_remote_notice_names_the_trusted_addresses(monkeypatch):
    monkeypatch.setattr(access, 'local_addresses', lambda: frozenset({'192.168.1.10'}))
    policy = AccessPolicy.from_settings(SimpleNamespace(allow_remote=True, allowed_origins=(), testing=False))
    text = '\n'.join(binding_notices('0.0.0.0', policy=policy, port=8123))
    assert '192.168.1.10' in text
    assert 'server.allowed_origins' in text


def test_allowed_origins_merge_config_and_environment(tmp_path):
    (tmp_path / 'config.json').write_text(
        json.dumps({'server': {'allowed_origins': ['http://192.168.1.10:8123']}}), encoding='utf-8')
    rules = access.load_allowed_origins(
        tmp_path, environ={'OPERONSI_ALLOWED_ORIGINS': 'https://operonsi.example.org, http://192.168.1.10:8123'})
    assert [str(rule) for rule in rules] == ['http://192.168.1.10:8123', 'https://operonsi.example.org']


def test_malformed_config_keeps_remote_origins_disabled(tmp_path, caplog):
    (tmp_path / 'config.json').write_text('{not json', encoding='utf-8')
    assert access.load_allowed_origins(tmp_path, environ={}) == ()
    assert 'malformed' in caplog.text


def test_origin_entries_must_be_http_origins():
    for value in ('ftp://192.168.1.10', 'http://192.168.1.10/path', 'http://user:key@192.168.1.10'):
        with pytest.raises(ValueError):
            access.parse_origin(value)


def test_testing_skips_host_checks_but_keeps_csrf():
    client = client_for(AccessPolicy(testing=True), host='testserver')
    assert get(client, 'http://evil.test').status_code == 200
    denied = client.post('/api/validate', json={})
    assert denied.status_code == 403
    assert denied.json()['code'] == 'session_token_required'


def test_both_application_hosts_use_the_shared_boundary():
    desktop = (ROOT / 'src/web/api.py').read_text(encoding='utf-8')
    headless = (ROOT / 'operonsi/headless.py').read_text(encoding='utf-8')
    assert 'admit(request, policy, token=token' in desktop
    assert 'admit(request, policy' in headless
