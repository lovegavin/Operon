"""The catalogue endpoints always answer, and never pretend a click did nothing."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from operonsi import library_catalog
from src.web.library_api import mount_library

INDEX = {
    'format': 'operonsi-library-index/1',
    'generated_at': '2026-12-04T00:00:00Z',
    'repository': 'lovegavin/OperonSI',
    'libraries': [
        {
            'name': 'main',
            'channel': 'stable',
            'release_tag': 'library-v2.6.15',
            'library_version': '2.6.15',
            'minimum_application': '5.11.4',
            'operator_count': 1079,
            'reader_count': 111,
            'environment_count': 20,
            'packages': [{'name': 'operonsi-core', 'version': '2.6.15'}],
            'annotations': {
                'display_name': 'OperonSI Builtin Library',
                'summary': 'The bundled operator library.',
                'tags': ['core', 'chemistry'],
                'categories': ['general'],
            },
            'description_path': 'library/README.md',
            'description_markdown': '# OperonSI Builtin Library',
            'assets': [
                {
                    'platform': 'any',
                    'name': 'OperonSI-Library-v2.6.15.operon-library.zip',
                    'url': 'https://github.com/lovegavin/OperonSI/releases/download/library-v2.6.15/a.zip',
                    'sha256': 'b' * 64,
                    'size_bytes': 10,
                },
            ],
        },
    ],
}


class FakePlugins:
    def __init__(self, directory: Path):
        self.directory = directory


class FakeService:
    def __init__(self, root: Path, library: Path):
        self.root = root
        self.plugins = FakePlugins(library)
        self.settings = SimpleNamespace(max_upload=1024 * 1024)
        self.refreshes = 0

    def refresh_catalog(self) -> None:
        self.refreshes += 1


@pytest.fixture()
def service(tmp_path):
    root = tmp_path / 'workspace'
    library = tmp_path / 'library'
    root.mkdir()
    library.mkdir()
    return FakeService(root, library)


@pytest.fixture()
def client(service, monkeypatch):
    monkeypatch.setattr(library_catalog, 'fetch_index', lambda **kwargs: dict(INDEX))
    monkeypatch.setattr('operonsi.library_install.libraries_view',
                        lambda plugins: {'libraries': [{'name': 'main', 'version': '2.6.15'}]})
    app = FastAPI()
    mount_library(app, service)
    return TestClient(app)


def test_list_ranks_the_bundled_library(client):
    body = client.get('/api/library/catalog?q=main').json()
    assert body['count'] == 1
    assert body['libraries'][0]['name'] == 'main'
    assert body['libraries'][0]['installed'] == '2.6.15'
    assert body['message']


def test_list_without_query_shows_everything(client):
    body = client.get('/api/library/catalog').json()
    assert body['total'] == 1
    assert body['count'] == 1


def test_list_filters_by_tag(client):
    assert client.get('/api/library/catalog?tag=chemistry').json()['count'] == 1
    assert client.get('/api/library/catalog?tag=alignment').json()['count'] == 0


def test_entry_carries_the_description(client):
    body = client.get('/api/library/catalog/main').json()
    assert body['name'] == 'main'
    assert body['description_markdown'].startswith('# OperonSI Builtin')


def test_unknown_entry_is_a_404(client):
    response = client.get('/api/library/catalog/nope')
    assert response.status_code == 404
    assert response.json()['error']['code'] == 'catalog_unknown'


def test_offline_without_cache_explains_itself(service, monkeypatch):
    def offline(**kwargs):
        raise library_catalog.CatalogOffline(
            'GitHub is unreachable and no catalogue is cached: blocked')
    monkeypatch.setattr(library_catalog, 'fetch_index', offline)
    app = FastAPI()
    mount_library(app, service)
    response = TestClient(app).get('/api/library/catalog')
    assert response.status_code == 503
    error = response.json()['error']
    assert error['code'] == 'catalog_offline'
    assert 'no catalogue is cached' in error['message']


def test_disabled_catalogue_is_a_explained_refusal(service, monkeypatch):
    def refuse(**kwargs):
        raise library_catalog.CatalogDisabled(
            'The operator catalogue is switched off by OPERONSI_CATALOG.')
    monkeypatch.setattr(library_catalog, 'fetch_index', refuse)
    app = FastAPI()
    mount_library(app, service)
    response = TestClient(app).get('/api/library/catalog')
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'catalog_disabled'


def test_install_passes_the_downloaded_archive_to_the_library_installer(client, service, monkeypatch):
    seen = {}

    def fake_install(index, name, *, installer, workspace, **kwargs):
        seen['name'] = name
        seen['workspace'] = workspace
        seen['installer'] = installer
        return {'state': 'installed', 'name': name, 'library_version': '2.6.15',
                'message': 'Installed main 2.6.15.'}

    monkeypatch.setattr(library_catalog, 'install', fake_install)
    body = client.post('/api/library/catalog/install', json={'name': 'main'}).json()
    assert body['state'] == 'installed'
    assert seen['name'] == 'main'
    assert seen['workspace'] == service.root
    assert callable(seen['installer'])
    assert service.refreshes == 1


def test_install_requires_a_name(client):
    response = client.post('/api/library/catalog/install', json={})
    assert response.status_code == 422
    assert '算子库名称' in response.json()['detail']


def test_install_unknown_entry_is_a_404(client, monkeypatch):
    def missing(index, name, **kwargs):
        raise library_catalog.CatalogNotFound(f'{name} is not in the catalogue.')

    monkeypatch.setattr(library_catalog, 'install', missing)
    response = client.post('/api/library/catalog/install', json={'name': 'nope'})
    assert response.status_code == 404
    assert response.json()['error']['code'] == 'catalog_unknown'
