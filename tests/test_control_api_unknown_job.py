"""Unknown job identifiers are reported as a 404 on every job lookup endpoint."""
from pathlib import Path

from fastapi.testclient import TestClient

from operonsi.headless import create_headless_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


def test_unknown_job_is_a_404_on_lookup_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv('PYTHONUTF8', '1')
    monkeypatch.setenv('OPERONSI_REGISTRY_MAINTENANCE', '1')
    settings = Settings(tmp_path, tmp_path / '.studio', tmp_path / 'nonexistent-ui', testing=True, code_root=ROOT)
    app = create_headless_app(settings)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        def connect():
            return client.post('/api/agent/connect', headers={'X-OperonSI-Bridge': app.state.bridge.secret},
                               json={'name': 'unknown-job-test', 'scopes': ['context', 'run']})

        denied = connect()
        assert denied.status_code == 403 and denied.json()['code'] == 'auth_scope_forbidden'
        (settings.data_dir / 'config.json').write_text('{"agent_scopes":["run"]}', encoding='utf-8')
        reply = connect()
        assert reply.status_code == 200
        headers = {'Authorization': 'Bearer ' + reply.json()['token']}
        for path in ('/api/v1/jobs/missing-job', '/api/v1/jobs/missing-job/logs'):
            reply = client.get(path, headers=headers)
            assert reply.status_code == 404, (path, reply.text)
            assert reply.json()['code'] == 'unknown_job', (path, reply.text)
        reply = client.get('/api/v1/jobs/missing-job/results', headers=headers)
        assert reply.status_code == 404, reply.text
        reply = client.post('/api/v1/jobs/missing-job/cancel', headers=headers)
        assert reply.status_code == 404, reply.text
        stops = []
        monkeypatch.setattr(app.state.service.remotes, 'pool_stop',
                            lambda key, force=False: stops.append((key, force)) or {'stopped': True})
        for flag in ('false', 'true', 1, True, False):
            response = client.post('/api/v1/remotes/node/pool/stop', headers=headers, json={'force': flag})
            assert response.status_code == 200 and stops.pop() == ('node', flag is True)
