"""Historical Studio views and retired plan writes under docs/protocol/asset-plan.md."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from operonsi.assets.plan import SCHEMA_ID, build_operator_plan, publish_plan, write_library_plan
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


HEADERS = {"x-studio-token": "secret"}
ROUTE = "/api/studio/plans"


def _old_draft(client):
    plan = build_operator_plan("studio-manual", [entry()])
    draft = {"schema": "operonsi.asset-plan-draft/1", "draft_id": "aa1234567890", "title": "旧草稿",
             "plan": plan, "updated_by": "user", "updated_at": "2026-01-01T00:00:00Z",
             "imported_from": {"schema": "operonsi.asset-plan/1"},
             "readiness": {"status": "plan_missing"}, "published": None}
    path = client.service.directory / "asset-plan-drafts" / (draft["draft_id"] + ".json")
    path.parent.mkdir()
    path.write_text(json.dumps(draft), encoding="utf-8")
    return draft, path


def _retired(client, method, path, body):
    assert client.request(method, path, json=body).status_code == 403
    response = client.request(method, path, json=body, headers=HEADERS)
    assert response.status_code == 410, response.text
    assert response.json()["error"]["code"] == "asset_plan_read_only"


@pytest.mark.parametrize("schema", sorted({SCHEMA_ID, "operonsi.asset-plan/1", "asset-plan/1", "other"}))
def test_cannot_make_an_editable_plan_from_a_payload_or_an_alias(client, schema):
    original = {"schema": schema, "source": {"type": "library"}, "entries": [entry()]}
    _retired(client, "POST", ROUTE, original)
    _retired(client, "POST", ROUTE + "/import", {"plan": original})
    _retired(client, "POST", ROUTE + "/import", {"path": "missing.json"})
    assert client.get(ROUTE).json()["count"] == 0
    assert not (client.service.directory / "asset-plan-drafts").exists()
    assert not (client.service.plugins.directory / "asset-plans").exists()


def test_cannot_import_an_editable_copy_from_a_generated_union_file(client, tmp_path):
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

    _retired(client, "POST", ROUTE + "/import", {"plan": json.loads(union_path.read_text(encoding="utf-8"))})
    _retired(client, "POST", ROUTE + "/import", {"path": str(union_path)})
    _retired(client, "POST", ROUTE + "/import", {"library_root": str(root)})
    assert {path: path.read_bytes() for path in root.rglob("*") if path.is_file()} == before
    assert not (client.service.directory / "asset-plan-drafts").exists()


@pytest.mark.parametrize("extra", [
    {"interpreter": {"python": "3.11"}}, {"required_slots": ["3.11"]},
    {"entries": [{"kind": "interpreter"}]}, {"source": {"type": "lock"}},
    {"environments": {"demo": {"python": "3.12"}}}, {"environment": {}},
])
def test_studio_rejects_runtime_selection_on_create_import_and_edit(client, extra):
    draft, original = _old_draft(client)
    before = original.read_bytes()
    bad = {"title": "测试资源", "entries": [entry()], **extra}
    _retired(client, "POST", ROUTE, bad)
    union = {"schema": SCHEMA_ID, "source": {"type": "library"}, **bad}
    _retired(client, "POST", ROUTE + "/import", {"plan": union})
    _retired(client, "PUT", ROUTE + "/" + draft["draft_id"], bad)
    assert original.read_bytes() == before


def test_old_draft_stays_readable_without_revalidation_or_publication(client):
    draft, original = _old_draft(client)
    before = original.read_bytes(), original.stat().st_mtime_ns
    target = ROUTE + "/" + draft["draft_id"]
    for method, suffix in (("PUT", ""), ("PATCH", ""), ("POST", "/validate"), ("POST", "/publish")):
        _retired(client, method, target + suffix, {"title": "new", "entries": [entry()]})
    for headers in ({}, HEADERS):
        detail = client.get(target, headers=headers).raise_for_status().json()
        assert detail["draft"] == draft and detail["plan"] == draft["plan"]
        assert detail["historical"] and not detail["capabilities"]["write"]
        recorded = client.get(target + "/readiness", headers=headers).raise_for_status().json()
        assert recorded["historical"] and recorded["readiness"] == draft["readiness"]
        catalog = client.get("/api/studio/catalog", headers=headers).raise_for_status().json()
        assert not catalog["capabilities"]["write"]
        assert not client.get("/api/studio/identity", headers=headers).json()["capabilities"]["publish"]
        inventory = client.get(ROUTE, headers=headers).raise_for_status().json()
        assert inventory["drafts"] == catalog["plans"]["drafts"] == [detail["summary"]]
        assert inventory["count"] == 1 and not inventory["capabilities"]["write"]
        assert client.get(ROUTE + "/bbbbbbbbbbbb", headers=headers).status_code == 404
    assert (original.read_bytes(), original.stat().st_mtime_ns) == before
    assert list(original.parent.iterdir()) == [original]
    assert not (client.service.plugins.directory / "asset-plans").exists()


def test_existing_published_selection_remains_readable(client):
    plan = build_operator_plan("studio-manual", [entry()])
    published = publish_plan(client.service.plugins.directory, plan)
    before = published.read_bytes()
    listing = client.get(ROUTE).raise_for_status().json()
    assert listing["published"][0]["plan_id"] == plan["plan_id"]
    for identifier in (plan["plan_id"], published.name):
        item = client.get("/api/studio/published/" + identifier).raise_for_status().json()
        assert item["plan"] == json.loads(before)
        assert item["summary"] == listing["published"][0]
    assert client.get("/api/studio/published/" + "e" * 64).status_code == 404
    assert published.read_bytes() == before


def test_current_gateway_does_not_mount_the_legacy_plan_apps(tmp_path):
    from operonsi.serve import create_gateway

    with TestClient(create_gateway(tmp_path)) as current:
        for path in (ROUTE, ROUTE + "/import", "/api/v1/assets/plans", "/api/v1/assets/plans/old/install"):
            assert current.post(path, json={}).status_code in (404, 405)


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
