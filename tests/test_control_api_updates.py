"""The agent API must authenticate update mutations before they run."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from operonsi.headless import create_headless_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


def _app(tmp_path, monkeypatch, *, updates=False, granted=()):
    monkeypatch.setenv('PYTHONUTF8', '1')
    monkeypatch.setenv('OPERONSI_UPDATES', '1' if updates else '0')
    # The installed operator-docs cache can drift (acf) independently of this
    # suite; documentation caching is irrelevant to the authorization check.
    from operonsi import operator_docs
    monkeypatch.setattr(operator_docs, 'cache_state', lambda manager, state: None)
    settings = Settings(tmp_path, tmp_path / '.studio', tmp_path / 'nonexistent-ui',
                        testing=True, code_root=ROOT)
    if granted:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        (settings.data_dir / 'config.json').write_text(
            json.dumps({'agent_scopes': granted}), encoding='utf-8')
    return create_headless_app(settings)


def _connect(client, app, scopes):
    reply = client.post('/api/agent/connect',
                        headers={'X-OperonSI-Bridge': app.state.bridge.secret},
                        json={'name': 'updates-test', 'scopes': scopes})
    assert reply.status_code == 200, reply.text
    return {'Authorization': 'Bearer ' + reply.json()['token']}


def test_update_apply_needs_a_token(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        reply = client.post('/api/v1/updates/apply', json={})
        assert reply.status_code == 403, reply.text


def test_default_profile_denies_update_capability(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        reply = client.post('/api/agent/connect',
                            headers={'X-OperonSI-Bridge': app.state.bridge.secret},
                            json={'name': 'updates-test', 'scopes': ['plugins']})
        assert reply.status_code == 403, reply.text
        assert reply.json()['code'] == 'auth_scope_forbidden'


def test_update_apply_needs_the_plugins_scope(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, granted=('run',))
    with TestClient(app, base_url='http://127.0.0.1') as client:
        headers = _connect(client, app, ['context', 'run'])
        reply = client.post('/api/v1/updates/apply', headers=headers, json={})
        assert reply.status_code == 403, reply.text
        assert 'plugins' in reply.text


def test_update_apply_reaches_the_service_with_plugins_scope(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, granted=('plugins',))
    with TestClient(app, base_url='http://127.0.0.1') as client:
        headers = _connect(client, app, ['context', 'plugins'])
        reply = client.post('/api/v1/updates/apply', headers=headers, json={})
        assert reply.status_code == 409, reply.text
        assert reply.json()['code'] == 'updates_disabled', reply.text


def test_update_state_is_readable_with_the_context_scope(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        headers = _connect(client, app, ['context'])
        reply = client.get('/api/v1/updates/state', headers=headers)
        assert reply.status_code == 200, reply.text
        assert reply.json()['state'] == 'idle'


def test_update_apply_rejects_a_non_string_installer(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, updates=True, granted=('plugins',))
    with TestClient(app, base_url='http://127.0.0.1') as client:
        headers = _connect(client, app, ['plugins'])
        response = client.post('/api/v1/updates/apply', json={'installer': []},
                               headers=headers)
        assert response.status_code == 400, response.text
        assert 'installer_not_trusted' in response.text


def test_update_apply_refuses_an_installer_inside_the_workspace(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, updates=True, granted=('run', 'plugins'))
    evil = tmp_path / 'evil.exe'
    evil.write_bytes(b'MZ' + b'\0' * (1024 * 1024))
    with TestClient(app, base_url='http://127.0.0.1') as client:
        headers = _connect(client, app, ['context', 'run', 'plugins'])
        reply = client.post('/api/v1/updates/apply', headers=headers,
                            json={'installer': str(evil), 'version': '5.13.3'})
        assert reply.status_code == 403, reply.text
        assert reply.json()['code'] == 'installer_not_trusted', reply.text
