"""Runtime panel contract: enriched environment facts, operations, cancellation."""
import copy
import time
from pathlib import Path

from fastapi.testclient import TestClient

from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


def studio(tmp_path):
    return create_app(Settings(tmp_path, tmp_path / 'studio', ROOT / 'frontend/dist',
                               testing=True, code_root=ROOT, desktop=True))


def client(tmp_path):
    app = studio(tmp_path)
    http = TestClient(app)
    http.headers['X-Studio-Token'] = http.get('/api/bootstrap').json()['token']
    return app, http


def test_environments_carry_panel_facts(tmp_path):
    _, http = client(tmp_path)
    body = http.get('/api/environments').json()
    assert isinstance(body['operations'], list)
    item = body['environments']['openmm81']
    assert item['status'] in {'missing', 'stale', 'ready', 'failed', 'installing'}
    assert item['title']
    assert isinstance(item['notes'], str) and item['notes']
    assert isinstance(item['size_bytes'], int) and item['size_bytes'] >= 0
    assert isinstance(item['python_version'], str)
    assert isinstance(item['updated_at'], str)
    assert isinstance(item['used_by'], list)
    assert item['used_by_count'] == len(item['used_by'])


def test_used_by_lists_every_operator_up_to_the_payload_cap(tmp_path):
    from src.web.environment_api import _USED_BY_LIMIT

    app, http = client(tmp_path)
    application = app.state.application
    names = [f'operator_{index}' for index in range(_USED_BY_LIMIT + 4)]
    original = application.isolated_environments

    def isolated():
        data = copy.deepcopy(original())
        data['environments']['capdemo'] = {
            'name': 'capdemo', 'python': '3.11', 'status': 'missing', 'error': '',
            'used_by': names, 'progress': None,
        }
        return data

    application.isolated_environments = isolated
    item = http.get('/api/environments').json()['environments']['capdemo']
    assert item['used_by_count'] == len(names)
    assert item['used_by'] == names[:_USED_BY_LIMIT]
    assert len(item['used_by']) >= 12


def test_cancel_without_a_running_job_reports_no_work(tmp_path):
    _, http = client(tmp_path)
    response = http.post('/api/environments/openmm81/cancel')
    assert response.status_code == 200
    body = response.json()
    assert body['cancelled'] is False
    assert body['completed'] is False
    assert '没有正在进行的准备任务' in body['reason']


def test_cancel_marks_a_running_operation(tmp_path):
    app, http = client(tmp_path)
    application = app.state.application
    original = application.isolated_environments
    job = {'id': 'job-1', 'name': 'openmm81', 'status': 'running', 'error': None,
           'started_at': '2026-01-01T00:00:00Z', 'finished_at': None, 'phase': 'installing'}
    application._environment_jobs = {'job-1': dict(job)}

    def isolated():
        data = copy.deepcopy(original())
        data['operations'] = [dict(job)]
        data['environments']['openmm81']['status'] = 'installing'
        return data

    application.isolated_environments = isolated
    response = http.post('/api/environments/openmm81/cancel')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['cancelled'] is True
    assert body['job'] == 'job-1'
    operation = next(value for value in body['operations'] if value['id'] == 'job-1')
    assert operation['status'] == 'cancelled'
    assert operation['cancelable'] is False


def test_prepare_runs_background_work_and_starts_a_job(tmp_path, monkeypatch):
    """POST /prepare must schedule the install without an event loop in the handler."""
    from operonsi import environment_install

    calls = []

    def fake_prepare(name, root=None, source=None, log=None, control=None):
        calls.append(name)
        if log:
            log(f'fake install {name}')
        return {'name': name, 'status': 'ready', 'error': ''}

    monkeypatch.setattr(environment_install, 'prepare', fake_prepare)
    _, http = client(tmp_path)
    response = http.post('/api/environments/prepare', json={'names': ['openmm81']})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item['name'] for item in body['prepared']] == ['openmm81']
    job_id = body['prepared'][0]['job']

    status = None
    for _ in range(100):
        operations = http.get('/api/environments').json()['operations']
        status = next((item['status'] for item in operations if item['id'] == job_id), None)
        if status == 'complete':
            break
        time.sleep(0.02)
    assert calls == ['openmm81']
    assert status == 'complete', status


def test_unknown_name_rejects_the_whole_prepare(tmp_path, monkeypatch):
    from operonsi import environment_install

    calls = []

    def fake_prepare(name, root=None, source=None, log=None, control=None):
        calls.append(name)

    monkeypatch.setattr(environment_install, 'prepare', fake_prepare)
    _, http = client(tmp_path)
    response = http.post('/api/environments/prepare', json={'names': ['openmm81', 'nope']})
    assert response.status_code == 404
    assert calls == []
    assert http.get('/api/environments').json()['operations'] == []


def test_prepare_accepts_the_environments_alias(tmp_path, monkeypatch):
    """The singular payload key must not silently queue every environment."""
    from operonsi import environment_install

    calls = []

    def fake_prepare(name, root=None, source=None, log=None, control=None):
        calls.append(name)
        return {'name': name, 'status': 'ready', 'error': ''}

    monkeypatch.setattr(environment_install, 'prepare', fake_prepare)
    _, http = client(tmp_path)
    response = http.post('/api/environments/prepare', json={'environments': ['openmm81']})
    assert response.status_code == 200, response.text
    assert [item['name'] for item in response.json()['prepared']] == ['openmm81']


def test_prepare_rejects_unknown_fields(tmp_path):
    """A typo in the payload must fail loudly instead of installing everything."""
    _, http = client(tmp_path)
    response = http.post('/api/environments/prepare', json={'names': ['openmm81'], 'enviroments': ['openmm81']})
    assert response.status_code == 422
    assert 'enviroments' in response.text
    assert http.get('/api/environments').json()['operations'] == []


def test_cancel_stops_a_running_installation(tmp_path, monkeypatch):
    """cancel() must reach the installer, not just relabel the operation."""
    from operonsi import environment_install

    started = {}

    def slow_prepare(name, root=None, source=None, log=None, control=None):
        started['control'] = control
        for _ in range(500):
            if control is not None and control.stopped:
                raise environment_install.Cancelled('cancelled while testing')
            time.sleep(0.01)
        return {'name': name, 'status': 'ready', 'error': ''}

    monkeypatch.setattr(environment_install, 'prepare', slow_prepare)
    _, http = client(tmp_path)
    body = http.post('/api/environments/prepare', json={'names': ['openmm81']}).json()
    job_id = body['prepared'][0]['job']
    for _ in range(200):
        if started.get('control') is not None:
            break
        time.sleep(0.01)
    cancelled = http.post('/api/environments/openmm81/cancel')
    assert cancelled.status_code == 200, cancelled.text
    operation = None
    for _ in range(300):
        operations = http.get('/api/environments').json()['operations']
        operation = next((item for item in operations if item['id'] == job_id), None)
        if operation and operation['status'] != 'running':
            break
        time.sleep(0.01)
    assert operation is not None
    assert operation['status'] == 'cancelled', operation
    assert not operation['error']
    assert operation['finished_at']
    assert started['control'].stopped is True

def _ready_plan(monkeypatch, name='openmm81'):
    """Make one environment look ready without touching the disk."""
    from operonsi import environment_install

    original = environment_install.plan

    def ready_plan(root=None, descriptors=None, source=None):
        plan = original(root, descriptors, source)
        plan.setdefault(name, {})
        plan[name]['status'] = 'ready'
        return plan

    monkeypatch.setattr(environment_install, 'plan', ready_plan)


def test_prepare_skips_a_ready_environment(tmp_path, monkeypatch):
    """Re-preparing a ready environment must not queue a rebuild."""
    from operonsi import environment_install

    calls = []

    def fake_prepare(*args, **kwargs):
        calls.append(kwargs.get('force', False))
        return {'name': 'openmm81', 'status': 'ready', 'error': ''}

    monkeypatch.setattr(environment_install, 'prepare', fake_prepare)
    _ready_plan(monkeypatch)
    _, http = client(tmp_path)
    body = http.post('/api/environments/prepare', json={'names': ['openmm81']}).json()
    item = body['prepared'][0]
    assert item['skipped'] is True
    assert item['job'] is None
    assert item['status'] == 'ready'
    assert calls == []
    assert http.get('/api/environments').json()['operations'] == []


def test_prepare_force_still_rebuilds_a_ready_environment(tmp_path, monkeypatch):
    from operonsi import environment_install

    calls = []

    def fake_prepare(name, root=None, source=None, log=None, control=None, **kwargs):
        calls.append(name)
        return {'name': name, 'status': 'ready', 'error': ''}

    monkeypatch.setattr(environment_install, 'prepare', fake_prepare)
    _ready_plan(monkeypatch)
    _, http = client(tmp_path)
    body = http.post('/api/environments/prepare',
                     json={'names': ['openmm81'], 'force': True}).json()
    item = body['prepared'][0]
    assert item['skipped'] is False
    assert item['job']
    for _ in range(100):
        operations = http.get('/api/environments').json()['operations']
        row = next((entry for entry in operations if entry['id'] == item['job']), None)
        if row and row['status'] == 'complete':
            break
        time.sleep(0.02)
    assert calls == ['openmm81']


def test_retry_forces_a_rebuild_of_a_ready_environment(tmp_path, monkeypatch):
    from operonsi import environment_install

    calls = []

    def fake_prepare(name, root=None, source=None, log=None, control=None, **kwargs):
        calls.append(name)
        return {'name': name, 'status': 'ready', 'error': ''}

    monkeypatch.setattr(environment_install, 'prepare', fake_prepare)
    _ready_plan(monkeypatch)
    _, http = client(tmp_path)
    response = http.post('/api/environments/openmm81/retry')
    assert response.status_code == 200, response.text
    job = response.json()['job']
    for _ in range(100):
        operations = http.get('/api/environments').json()['operations']
        row = next((entry for entry in operations if entry['id'] == job), None)
        if row and row['status'] == 'complete':
            break
        time.sleep(0.02)
    assert calls == ['openmm81']
