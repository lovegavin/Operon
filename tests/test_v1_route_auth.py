"""v1 routes skip the desktop session middleware, so they authenticate themselves."""
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from operonsi import nodes, updates
from operonsi.headless import create_headless_app
from src.web.service import Settings
from src.web.nodes_api import mount_nodes
from src.web.update_api import mount_updates
from test_headless_application import auth, environment  # noqa: F401 (pytest fixture)


ROOT = Path(__file__).resolve().parents[1]


class FakeService:
    def __init__(self, root: Path):
        self.root = root


def test_v1_environment_mutations_require_an_authorized_agent(environment):
    app = create_headless_app(Settings(environment, environment / '.studio', environment / 'no-ui',
                                       testing=True, code_root=ROOT))
    with TestClient(app, base_url='http://127.0.0.1') as http:
        denied = http.post('/api/v1/environments/prepare', json={'names': []})
        assert denied.status_code == 403, denied.text
        allowed = http.post('/api/v1/environments/prepare', json={'names': []},
                            headers=auth(http, app, ['plugins']))
        assert allowed.status_code == 200, allowed.text


def test_v1_nodes_require_bridge_authorization(tmp_path, monkeypatch):
    app = FastAPI()
    monkeypatch.setattr(nodes, 'inventory', lambda service, refresh: [])
    def actor(request, capability):
        if not request.headers.get('authorization'):
            raise HTTPException(403, 'agent token required')
        return 'user'
    app.state.bridge = SimpleNamespace(actor=actor)
    mount_nodes(app, FakeService(tmp_path))
    with TestClient(app) as http:
        assert http.get('/api/v1/nodes').status_code == 403
        assert http.get('/api/v1/nodes', headers={'Authorization': 'Bearer x'}).status_code == 200
        assert http.get('/api/nodes').status_code == 200


def test_update_state_requires_the_desktop_session_token(tmp_path, monkeypatch):
    app = FastAPI()
    app.state.token = 'secret'
    monkeypatch.setattr(updates, 'status', lambda **kwargs: {'state': 'idle', 'message': 'none'})
    mount_updates(app, FakeService(tmp_path))
    with TestClient(app) as http:
        assert http.get('/api/updates/state').status_code == 403
        assert http.get('/api/updates/state',
                        headers={'x-studio-token': 'secret'}).status_code == 200
        assert http.get('/api/updates/state',
                        headers={'x-studio-token': 'wrong'}).status_code == 403
