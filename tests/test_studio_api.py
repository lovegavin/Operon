"""Studio console API: draft lifecycle, stable permissions, editable plan fields."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from operon.assets.plan import build_operator_plan, write_library_plan
from src.web.studio_api import mount_studio


class FakePlugins:
    def __init__(self, directory: Path):
        self.directory = directory


class FakeBridge:
    def actor(self, request, capability):
        if request.headers.get('x-studio-token') == 'secret':
            return 'user'
        raise HTTPException(403, 'agent requires the edit capability')


class FakeService:
    def __init__(self, root: Path):
        self.root = root
        self.directory = root / 'data'
        self.directory.mkdir(parents=True, exist_ok=True)
        self.plugins = FakePlugins(root / 'plugins')
        self.plugins.directory.mkdir(parents=True, exist_ok=True)
        self.settings = SimpleNamespace()


@pytest.fixture()
def client(tmp_path):
    service = FakeService(tmp_path / 'workspace')
    app = FastAPI()
    app.state.bridge = FakeBridge()
    mount_studio(app, service)
    with TestClient(app) as api:
        api.service = service
        yield api


def entry():
    return {
        'id': 'weights', 'version': '1.0', 'kind': 'resource', 'platform': 'any',
        'sha256': 'a' * 64, 'size': 4, 'unpack': 'zip',
        'urls': [{'url': 'https://example.test/weights.zip'}],
    }



def union_entry_bare():
    return {
        'id': 'reference-genome',
        'sources': [
            {'kind': 'http', 'url': 'https://mirror.example.test/genome.tar.gz',
             'size': 11, 'sha256': 'c' * 64},
            {'type': 'local', 'path': '/srv/library/genome.tar.gz', 'mode': 'copy'},
            {'kind': 'rsync', 'url': 'rsync://mirror.example.test/genome.tar.gz'},
            {'kind': 'scp', 'url': 'scp://mirror.example.test/genome.tar.gz',
             'size': 3},
            {'kind': 'git', 'url': 'git+https://mirror.example.test/genome.git',
             'sha256': 'd' * 64},
        ],
    }


def union_entry_pinned():
    return {
        'id': 'weights', 'version': '2024.05', 'kind': 'resource',
        'platform': 'linux-x64', 'sha256': 'b' * 64, 'size': 7,
        'unpack': 'tar.gz',
        'sources': [{'kind': 'https', 'url': 'https://example.test/weights.tar.gz',
                     'size': 7}],
        'requires': [{'kind': 'http', 'url': 'https://example.test/requires.tar.gz'}],
    }


def union_plan():
    return {
        'schema': 'asset-plan/1',
        'source': {'type': 'library'},
        'platform': 'any',
        'manifest': None,
        'entries': [union_entry_bare(), union_entry_pinned()],
        'operators': {'demo': ['reference-genome@any@1.0.0',
                               'weights@linux-x64@2024.05']},
        'environments': {'demo': {'name': 'demo-env', 'python': '3.12'}},
        'bytes_total': 7,
        'plan_id': 'a' * 64,
        'created_at': '2026-01-01T00:00:00+00:00',
    }


def test_plan_import_from_union(client):
    headers = {'x-studio-token': 'secret'}
    library_plan = union_plan()
    original = json.loads(json.dumps(library_plan))
    imported = client.post('/api/studio/plans/import',
                           json={'plan': library_plan}, headers=headers)
    assert imported.status_code == 200, imported.text
    draft = imported.json()['draft']
    assert draft['title'].endswith('（并集副本）')
    assert draft['imported_from']['plan_id'] == 'a' * 64
    assert draft['imported_from']['schema'] == 'asset-plan/1'
    assert draft['imported_from']['source'] == 'library'
    assert draft['plan']['source']['type'] == 'operator'
    by_id = {item['id']: item for item in draft['plan']['entries']}

    bare = by_id['reference-genome']
    assert bare['version'] == '1.0.0'
    assert bare['kind'] == 'resource'
    assert bare['platform'] == 'any'
    assert bare['unpack'] == 'none'
    assert bare['size'] == 0
    assert 'sha256' not in bare
    assert bare['sources'] == library_plan['entries'][0]['sources']

    pinned = by_id['weights']
    assert (pinned['version'], pinned['kind'], pinned['platform'],
            pinned['unpack']) == ('2024.05', 'resource', 'linux-x64', 'tar.gz')
    assert pinned['sha256'] == 'b' * 64
    assert pinned['size'] == 7
    assert pinned['sources'] == library_plan['entries'][1]['sources']
    assert pinned['requires'] == library_plan['entries'][1]['requires']
    assert draft['plan']['bytes_total'] == 7
    assert library_plan == original  # importing never rewrites the source plan

    second = client.post('/api/studio/plans/import',
                         json={'plan': library_plan}, headers=headers).json()['draft']
    assert second['draft_id'] != draft['draft_id']

    legacy = client.post(
        '/api/studio/plans/import',
        json={'plan': {**library_plan, 'schema': 'operon.asset-plan/1'}},
        headers=headers)
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()['draft']['imported_from']['schema'] == 'operon.asset-plan/1'

    stored = client.get(f"/api/studio/plans/{draft['draft_id']}")
    assert stored.status_code == 200
    edited_entries = [dict(item) for item in stored.json()['plan']['entries']]
    for item in edited_entries:
        if item['id'] == 'weights':
            item['size'] = 9
    edited = client.put(f"/api/studio/plans/{draft['draft_id']}",
                        json={'entries': edited_entries}, headers=headers)
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body['plan']['bytes_total'] == 9
    kept = {item['id']: item for item in body['plan']['entries']}
    assert kept['reference-genome']['sources'] == bare['sources']
    reread = client.get(f"/api/studio/plans/{draft['draft_id']}").json()['plan']
    assert reread['bytes_total'] == 9
    assert library_plan == original


def test_plan_import_rejects_bad_source(client, tmp_path):
    headers = {'x-studio-token': 'secret'}
    assert client.post('/api/studio/plans/import', json={}, headers=headers).status_code == 422
    missing = client.post('/api/studio/plans/import', json={'path': '/nonexistent/plan.json'}, headers=headers)
    assert missing.status_code == 422
    assert client.post('/api/studio/plans/import', json={'plan': {'schema': 'x'}}, headers=headers).status_code == 422
    broken = tmp_path / 'broken.json'
    broken.write_text('{not json', encoding='utf-8')
    assert client.post('/api/studio/plans/import', json={'path': str(broken)},
                       headers=headers).status_code == 422
    no_entries = {'schema': 'asset-plan/1', 'source': {'type': 'library'},
                  'platform': 'any', 'entries': 'nope'}
    assert client.post('/api/studio/plans/import', json={'plan': no_entries},
                       headers=headers).status_code == 422
    assert client.post('/api/studio/plans/import',
                       json={'plan': {**union_plan(), 'entries': [{'sources': []}]}},
                       headers=headers).status_code == 422
    unknown_source = {**union_entry_bare(),
                      'sources': [{'kind': 'http', 'url': 'https://example.test/x',
                                   'mirror': 'cn'}]}
    rejected = client.post('/api/studio/plans/import',
                           json={'plan': {**union_plan(), 'entries': [unknown_source]}},
                           headers=headers)
    assert rejected.status_code == 422
    assert 'unknown fields' in rejected.json()['detail']


def test_plan_import_from_generated_union_file(client, tmp_path):
    root = tmp_path / 'library-root'
    plan_dir = root / 'operators' / 'demo'
    plan_dir.mkdir(parents=True)
    entries_by_operator = {
        'weights': [{
            'id': 'weights', 'version': '2.0', 'kind': 'resource', 'platform': 'any',
            'unpack': 'tar.gz', 'sha256': 'b' * 64, 'size': 7,
            'sources': [{'kind': 'http', 'url': 'https://example.test/weights.tar.gz',
                         'size': 7}],
        }],
        'genome': [{
            'id': 'genome', 'version': '1.0', 'kind': 'resource',
            'platform': 'linux-x64', 'unpack': 'none',
            'sources': [{'kind': 'rsync', 'url': 'rsync://example.test/genome'}],
        }],
    }
    for operator, entries in entries_by_operator.items():
        plan = build_operator_plan(operator, entries,
                                   created_at='2026-01-01T00:00:00+00:00')
        (plan_dir / f'{operator}.asset-plan.json').write_text(
            json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    union = write_library_plan(root)
    union_path = Path(union['path'])
    before = {path: path.read_bytes()
              for path in sorted(root.rglob('*')) if path.is_file()}

    headers = {'x-studio-token': 'secret'}
    imported = client.post('/api/studio/plans/import',
                           json={'path': str(union_path)}, headers=headers)
    assert imported.status_code == 200, imported.text
    draft = imported.json()['draft']
    assert draft['title'] == 'library（并集副本）'
    assert draft['imported_from']['path'] == str(union_path)
    assert draft['imported_from']['schema'] == 'asset-plan/1'
    assert draft['imported_from']['plan_id'] == union['plan_id']
    assert {item['id'] for item in draft['plan']['entries']} == {'genome', 'weights'}
    assert draft['plan']['bytes_total'] == 7

    from_root = client.post('/api/studio/plans/import',
                            json={'library_root': str(root)}, headers=headers)
    assert from_root.status_code == 200, from_root.text
    assert from_root.json()['draft']['imported_from']['library_root'] == str(root)

    edited = client.put(
        f"/api/studio/plans/{draft['draft_id']}",
        json={'entries': [{**item, 'size': 5} if item['id'] == 'weights' else item
                          for item in draft['plan']['entries']]},
        headers=headers)
    assert edited.status_code == 200, edited.text
    assert edited.json()['plan']['bytes_total'] == 5
    after = {path: path.read_bytes()
             for path in sorted(root.rglob('*')) if path.is_file()}
    assert after == before


@pytest.mark.parametrize("extra", [
    {"interpreter": {"python": "3.11"}}, {"required_slots": ["3.11"]},
    {"entries": [{"kind": "interpreter"}]}, {"source": {"type": "lock"}},
])
def test_studio_rejects_runtime_selection_on_create_import_and_edit(client, extra):
    headers = {"x-studio-token": "secret"}
    route = "/api/studio/plans"
    valid = {"title": "测试资源", "entries": [entry()]}
    bad = {**valid, **extra}
    assert client.post(route, json=bad, headers=headers).status_code == 422
    union = {"schema": "asset-plan/1", "source": {"type": "library"}, **bad}
    assert client.post(route + "/import", json={"plan": union}, headers=headers).status_code == 422
    assert client.get(route).json()["count"] == 0
    draft = client.post(route, json=valid, headers=headers).json()["draft"]
    path = route + "/" + draft["draft_id"]
    assert client.put(path, json=bad, headers=headers).status_code == 422
    assert client.get(path).json()["plan"] == draft["plan"]


def test_plan_draft_create_validate_publish(client):
    created = client.post('/api/studio/plans', json={'title': '本地资产'},
                          headers={'x-studio-token': 'secret'})
    assert created.status_code == 200, created.text
    draft = created.json()['draft']
    assert draft['plan']['entries'] == []
    assert draft['plan']['plan_id']

    saved = client.put(f"/api/studio/plans/{draft['draft_id']}",
                       json={'title': '本地资产', 'entries': [entry()]},
                       headers={'x-studio-token': 'secret'})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body['summary']['entries'] == 1
    assert body['readiness']['status'] == 'plan_missing'

    checked = client.post(f"/api/studio/plans/{draft['draft_id']}/validate",
                          headers={'x-studio-token': 'secret'})
    assert checked.status_code == 200
    assert checked.json()['readiness']['status'] == 'plan_missing'

    published = client.post(f"/api/studio/plans/{draft['draft_id']}/publish",
                            headers={'x-studio-token': 'secret'})
    assert published.status_code == 200, published.text
    record = published.json()['published']
    assert Path(record['path']).is_file()
    assert record['plan_id'] == published.json()['plan']['plan_id']

    listed = client.get('/api/studio/plans')
    assert listed.status_code == 200
    payload = listed.json()
    assert payload['count'] == 2
    assert {item['plan_id'] for item in payload['published']} == {record['plan_id']}


def test_write_requires_edit_permission(client):
    denied = client.post('/api/studio/plans', json={'title': 'x'})
    assert denied.status_code == 403
    assert client.get('/api/studio/plans').status_code == 200


def test_unknown_draft_is_404_and_bad_entry_is_422(client):
    missing = client.get('/api/studio/plans/aaaaaaaaaaaa')
    assert missing.status_code == 404

    created = client.post('/api/studio/plans', json={'title': '校验'},
                          headers={'x-studio-token': 'secret'}).json()
    draft_id = created['draft']['draft_id']
    bad = client.put(f'/api/studio/plans/{draft_id}',
                     json={'title': '校验', 'entries': [{'id': 'x'}]},
                     headers={'x-studio-token': 'secret'})
    assert bad.status_code == 422
    conflict = client.put(f'/api/studio/plans/{draft_id}',
                          json={'title': '校验', 'entries': [
                              {'id': 'x', 'version': '1', 'kind': 'resource',
                               'platform': 'linux-x64', 'unpack': 'zip',
                               'sha256': 'a' * 64, 'size': 1,
                               'urls': [{'url': 'file:///tmp/x'}]}]},
                          headers={'x-studio-token': 'secret'})
    assert conflict.status_code == 422
    assert 'http' in conflict.json()['detail'].lower()


def test_catalog_reports_actor_capabilities(client):
    body = client.get('/api/studio/catalog').json()
    assert body['actor'] is None
    assert body['capabilities']['write'] is False
    assert json.loads(json.dumps(body))['counts']['drafts'] == 0


def test_library_build_has_one_route_and_returns_job(client):
    paths = [route.path for route in client.app.routes if getattr(route, 'path', None) == '/api/studio/library/build']
    assert len(paths) == 1
    denied = client.post('/api/studio/library/build', json={'source': str(client.service.root), 'name': 'demo', 'version': '0.1.0'})
    assert denied.status_code == 403
    bad = client.post('/api/studio/library/build', json={'source': str(client.service.root / 'missing'), 'name': 'demo', 'version': '0.1.0'},
                      headers={'x-studio-token': 'secret'})
    assert bad.status_code == 422
    assert client.post('/api/studio/library/sync', json={}).status_code == 403


def test_objects_and_capsules_require_verified_account_for_history(client):
    objects = client.get('/api/studio/objects')
    assert objects.status_code == 200
    body = objects.json()
    assert {'plans', 'capsules', 'libraries', 'trees', 'counts'} <= set(body)
    assert body['capsules'] == [] and body['counts']['capsules'] == 0
    for headers in ({}, {'x-studio-token': 'secret'}, {'x-pool-token': 'secret'}):
        assert client.get('/api/studio/capsules/sbx1_' + 'a' * 64, headers=headers).status_code == 403
        assert client.get('/api/studio/remote/jobs', headers=headers).status_code == 403
        assert client.post('/api/studio/capsules/import', headers=headers).status_code == 403
    assert not (client.service.directory / 'capsules').exists()
