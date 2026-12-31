"""Adapter parity for the environment repair and local dependency forwarding gaps."""
import threading
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from operonsi.application import Application
from operonsi import environment_install
from operonsi.headless import create_headless_app
from operonsi.user_config import UserConfig
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


def test_start_isolated_environments_repairs_dependencies(tmp_path, monkeypatch):
    checked = threading.Event()
    calls = []

    def check(**kwargs):
        calls.append(kwargs)
        checked.set()

    plan = {'demo': {'status': 'missing', 'used_by': ['alpha', 'beta']}}
    monkeypatch.setattr(environment_install, 'plan',
                        lambda root, descriptors, source=None: plan)
    monkeypatch.setattr(environment_install, 'prepare',
                        lambda name, root, source=None: {'status': 'ready'})
    application = Application.__new__(Application)
    application.service = SimpleNamespace(
        dependencies=SimpleNamespace(check=check),
        plugins=SimpleNamespace(state=lambda: {'descriptors': []}))
    application._library_source = lambda: tmp_path
    started = application.start_isolated_environments(['demo'], dependencies=True)
    assert [item['name'] for item in started] == ['demo']
    assert checked.wait(5)
    assert calls == [{'repair': True, 'repair_r': True, 'ids': ['alpha', 'beta']}]


def test_local_prepare_accepts_dependencies_and_repair_route(tmp_path, monkeypatch):
    monkeypatch.setenv('PYTHONUTF8', '1')
    monkeypatch.setenv('OPERONSI_REGISTRY_MAINTENANCE', '1')
    settings = Settings(tmp_path, tmp_path / '.studio', tmp_path / 'ui', testing=True,
                        code_root=ROOT)
    app = create_headless_app(settings)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        def connect():
            return client.post('/api/agent/connect',
                               headers={'X-OperonSI-Bridge': app.state.bridge.secret},
                               json={'name': 'environment-gap-test', 'scopes': ['context', 'plugins']})

        denied = connect()
        assert denied.status_code == 403 and denied.json()['code'] == 'auth_scope_forbidden'
        assert denied.json()['details'] == {'forbidden': ['plugins'], 'allowed': ['context', 'edit']}
        UserConfig(tmp_path / '.studio').update(lambda cfg: cfg.update(agent_scopes=['plugins']))
        reply = connect()
        assert reply.status_code == 200, reply.text
        assert reply.json()['scopes'] == ['context', 'plugins']
        headers = {'Authorization': 'Bearer ' + reply.json()['token']}
        prepared = client.post('/api/v1/environments/prepare', headers=headers,
                               json={'names': ['__not_declared__'], 'dependencies': True})
        assert prepared.status_code == 200, prepared.text
        assert prepared.json()['dependencies'] is True
        missing = client.post('/api/v1/environments/__not_declared__/repair',
                              headers=headers)
        assert missing.status_code == 422, missing.text
        assert missing.json()['code'] == 'unknown_environment'
