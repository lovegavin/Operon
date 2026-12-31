"""Every update endpoint must answer with a human readable receipt."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from operonsi import updates
from src.web.update_api import mount_updates


class FakeService:
    def __init__(self, root: Path):
        self.root = root
        self.refreshes = 0

    def refresh_catalog(self) -> None:
        self.refreshes += 1


@pytest.fixture()
def client(tmp_path):
    service = FakeService(tmp_path / 'workspace')
    service.root.mkdir()
    app = FastAPI()
    mount_updates(app, service)
    return TestClient(app)


UNAVAILABLE = {
    'state': 'update_available',
    'installed_version': '5.12.25',
    'current_version': '5.12.26',
    'channel': 'stable',
    'release_tag': 'v5.12.26',
    'message': 'OperonSI Studio 5.12.26 is available (installed 5.12.25).',
}


def test_check_returns_the_receipt(monkeypatch, client):
    monkeypatch.setattr(updates, 'check', lambda **kwargs: dict(UNAVAILABLE))
    body = client.get('/api/updates/check').json()
    assert body['state'] == 'update_available'
    assert body['current_version'] == '5.12.26'
    assert body['message']


def test_check_forwards_channel_and_refresh(monkeypatch, client):
    seen = {}

    def fake_check(**kwargs):
        seen.update(kwargs)
        return dict(UNAVAILABLE)

    monkeypatch.setattr(updates, 'check', fake_check)
    client.get('/api/updates/check?channel=beta&refresh=true')
    assert seen['channel'] == 'beta'
    assert seen['refresh'] is True


def test_check_explains_a_disabled_update_channel(monkeypatch, client):
    def refuse(**kwargs):
        raise updates.UpdatesDisabled('Updates are switched off by OPERONSI_UPDATES.')

    monkeypatch.setattr(updates, 'check', refuse)
    response = client.get('/api/updates/check')
    assert response.status_code == 409
    error = response.json()['error']
    assert error['code'] == 'updates_disabled'
    assert 'OPERONSI_UPDATES' in error['message']


def test_download_reports_the_prepared_installer(monkeypatch, client):
    monkeypatch.setattr(updates, 'prepare', lambda **kwargs: {
        'state': 'ready', 'path': 'C:/tmp/setup.exe', 'sha256': 'a' * 64,
        'size_bytes': 10, 'message': 'The installer is ready to run.',
    })
    body = client.post('/api/updates/download').json()
    assert body['state'] == 'ready'
    assert body['message']


def test_download_reports_a_refusal(monkeypatch, client):
    def refuse(**kwargs):
        raise updates.UpdateError('Nothing to download.', detail={'state': 'up_to_date'})

    monkeypatch.setattr(updates, 'prepare', refuse)
    response = client.post('/api/updates/download')
    assert response.status_code == 409
    assert response.json()['error']['detail'] == {'state': 'up_to_date'}


def test_state_is_never_empty(monkeypatch, client):
    monkeypatch.setattr(updates, 'status', lambda **kwargs: {
        'state': 'idle', 'message': 'No download has been prepared yet.',
    })
    body = client.get('/api/updates/state').json()
    assert body['state'] == 'idle'
    assert body['message']


def test_apply_rejects_an_explicit_installer_on_the_desktop_route(client):
    response = client.post('/api/updates/apply', json={
        'installer': 'C:/tmp/setup.exe', 'close_jobs': True,
    })
    assert response.status_code == 400
    assert response.json()['error']['code'] == 'installer_not_trusted'


def test_apply_explains_why_running_jobs_block_it(monkeypatch, client):
    def refuse(**kwargs):
        raise updates.JobsRunning('2 job(s) are still running: ab12, cd34')

    monkeypatch.setattr(updates, 'apply', refuse)
    response = client.post('/api/updates/apply', json={})
    assert response.status_code == 409
    error = response.json()['error']
    assert error['code'] == 'jobs_running'
    assert 'ab12' in error['message']


def test_apply_rejects_an_empty_installer_field(client):
    response = client.post('/api/updates/apply', json={'installer': ''})
    assert response.status_code == 400
    assert response.json()['error']['code'] == 'installer_not_trusted'


def test_apply_explains_a_missing_installer(monkeypatch, client):
    def refuse(**kwargs):
        raise updates.InstallerMissing('No installer was found; searched: a, b')

    monkeypatch.setattr(updates, 'apply', refuse)
    response = client.post('/api/updates/apply', json={})
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'installer_missing'


def test_apply_rejects_malformed_json(client):
    response = client.post('/api/updates/apply', content='{not json',
                           headers={'content-type': 'application/json'})
    assert response.status_code == 400
    assert response.json()['detail']
