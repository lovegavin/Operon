"""Historical plan reads and retained publication management under docs/protocol/asset-plan.md."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from operonsi.assets.plan import SCHEMA_ID, build_operator_plan, publish_plan
from src.web.asset_plan_api import mount_asset_plans
from test_asset_resolver_plan_v0 import _resolved_plan
from test_studio_capsule_history import _login, studio

OWNER = {"X-Studio-Token": "studio-token"}


def _plan(operator: str = "demo", *, with_source: bool = True) -> dict:
    entry = {
        "id": "weights-a", "version": "1.0.0", "kind": "resource",
        "platform": "any", "sha256": "a" * 64, "size": 4, "unpack": "none",
    }
    if with_source:
        entry["urls"] = [{"url": "https://example.invalid/weights-a.bin"}]
    return build_operator_plan(operator, [entry])


def _app(tmp_path) -> FastAPI:
    plugins = tmp_path / "plugins"
    app = FastAPI()
    app.state.token = "studio-token"
    app.state.bridge = None
    mount_asset_plans(app, SimpleNamespace(plugins=SimpleNamespace(directory=str(plugins))))
    return app


def _client(tmp_path) -> TestClient:
    return TestClient(_app(tmp_path))


def test_list_and_detail_read_without_owner_token(tmp_path):
    plan = _plan()
    path = publish_plan(tmp_path / "plugins", plan)
    client = _client(tmp_path)

    listing = client.get("/api/v1/assets/plans")
    assert listing.status_code == 200
    body = listing.json()
    assert body["count"] == 1
    summary = body["plans"][0]
    assert summary["plan_id"] == plan["plan_id"]
    assert summary["kind"] == "manual"
    assert summary["name"] == "demo"
    assert summary["entries"] == 1
    assert summary["path"] == str(path)

    shown = client.get(f"/api/v1/assets/plans/{plan['plan_id']}")
    assert shown.status_code == 200
    detail = shown.json()
    assert detail["plan"]["plan_id"] == plan["plan_id"]
    assert detail["path"] == str(path)
    assert detail["summary"]["plan_id"] == plan["plan_id"]

    assert client.get("/api/v1/assets/plans/" + "0" * 64).status_code == 404
    assert client.get("/api/v1/assets/plans/not-a-plan").status_code == 404


def test_published_bytes_cannot_be_replaced_or_executed_through_old_routes(tmp_path):
    plan = _plan()
    root = tmp_path / "plugins"
    path = publish_plan(root, plan)
    before = path.read_bytes(), path.stat().st_mtime_ns
    client = _client(tmp_path)
    base = "/api/v1/assets/plans"
    target = base + "/" + plan["plan_id"]
    for method, route, body in (
        ("POST", base, {"plan": plan}),
        ("PATCH", target, {"plan": {**plan, "name": "changed"}}),
        ("POST", target + "/install", {"mode": "link", "store": str(tmp_path / "unused")}),
    ):
        assert client.request(method, route, json=body).status_code == 403
        denied = client.request(method, route, json=body, headers=OWNER)
        assert denied.status_code == 410 and denied.json()["error"]["code"] == "asset_plan_read_only"
    assert not (tmp_path / "unused").exists()
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert list(path.parent.iterdir()) == [path]
    assert client.get(target).json()["plan"] == json.loads(before[0])


@pytest.mark.parametrize("role", ["owner", "admin", "agent"])
def test_ui_sessions_can_view_publications_but_do_not_grant_bridge_access(studio, role):
    bearer = _login(studio, role)
    root = Path(studio.app.state.service.plugins.directory)
    plan = _plan()
    path = publish_plan(root, plan)
    saved = path.read_bytes()
    collection = "/api/v1/assets/plans"
    target = collection + "/" + plan["plan_id"]
    shown = studio.get("/api/studio/published/" + plan["plan_id"], headers=bearer)
    assert shown.status_code == 200 and shown.json()["plan"] == json.loads(saved)
    for route in ("/api/studio/plans", "/api/studio/plans/import"):
        denied = studio.post(route, headers=bearer, json={"plan": plan})
        assert denied.status_code == 410 and denied.json()["error"]["code"] == "asset_plan_read_only"
    for method, route in (("GET", target), ("POST", collection), ("PATCH", target),
                          ("POST", target + "/install"), ("DELETE", target)):
        response = studio.request(method, route, headers=bearer)
        assert response.status_code == 403, (method, route, response.status_code)
    assert path.read_bytes() == saved
    assert not (root / "asset-plans" / "readiness").exists()


def test_only_historical_details_can_be_read_without_selecting_old_behavior(tmp_path):
    plan, _ = _resolved_plan(tmp_path)
    root = tmp_path / "data"
    path = root / "plans" / (plan["plan_id"] + ".json")
    saved = path.read_bytes()
    app = FastAPI()
    app.state.token = "studio-token"
    mount_asset_plans(app, SimpleNamespace(plugins=SimpleNamespace(directory=str(root))))
    target = "/api/v1/assets/plans/" + plan["plan_id"]
    with TestClient(app, headers=OWNER) as client:
        assert client.get(target).json()["plan"] == plan
        for method, suffix in (("GET", "/status"), ("POST", "/verify"), ("DELETE", "")):
            assert client.request(method, target + suffix).status_code == 409
        assert client.post(target + "/install").status_code == 410
    assert path.read_bytes() == saved


def test_context_reader_can_check_the_store_but_cannot_delete(tmp_path):
    class Reader:
        def actor(self, request, capability):
            if capability != "context":
                raise HTTPException(403)
            return "agent:reader"

    plan = _plan()
    path = publish_plan(tmp_path / "plugins", plan)
    app = _app(tmp_path)
    app.state.bridge = Reader()
    target = "/api/v1/assets/plans/" + plan["plan_id"]
    with TestClient(app) as client:
        assert client.get(target).json()["plan"]["plan_id"] == plan["plan_id"]
        assert client.post(target + "/verify").json()["status"] == "plan_missing"
        assert client.delete(target).status_code == 403
        assert client.post(target + "/install").status_code == 403
    assert path.is_file()


def test_writes_require_owner(tmp_path):
    plan = _plan()
    publish_plan(tmp_path / "plugins", plan)
    client = _client(tmp_path)

    denied = client.post("/api/v1/assets/plans", json={"plan": plan})
    assert denied.status_code == 403
    assert client.delete(f"/api/v1/assets/plans/{plan['plan_id']}").status_code == 403
    assert client.get("/api/v1/assets/plans").json()["count"] == 1


def test_preflight_rejects_invalid_plan_with_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/v1/assets/plans/preflight", json={"plan": {"schema": SCHEMA_ID}},
                           headers=OWNER)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "asset_schema_invalid"

    tampered = _plan()
    tampered["entries"][0]["sha256"] = "0" * 64
    response = client.post("/api/v1/assets/plans/preflight", json={"plan": tampered}, headers=OWNER)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "asset_plan_id_mismatch"


def test_preflight_validates_without_writing(tmp_path):
    client = _client(tmp_path)

    ready = client.post("/api/v1/assets/plans/preflight", json={"plan": _plan()})
    assert ready.status_code == 200
    assert ready.json()["valid"] is True and ready.json()["sources_declared"] is True
    assert "ready" not in ready.json()
    assert not (tmp_path / "plugins" / "asset-plans").exists()

    missing = client.post("/api/v1/assets/plans/preflight",
                          json={"plan": _plan(with_source=False)})
    assert missing.status_code == 200
    assert missing.json()["missing"] == ["weights-a"]
    assert missing.json()["sources_declared"] is False

    broken = client.post("/api/v1/assets/plans/preflight", json={"plan": {"schema": "nope"}})
    assert broken.status_code == 422
    assert broken.json()["error"]["code"] == "asset_schema_invalid"


def test_delete_removes_only_published_plan(tmp_path):
    plan = _plan()
    publish_plan(tmp_path / "plugins", plan)
    client = _client(tmp_path)

    removed = client.delete(f"/api/v1/assets/plans/{plan['plan_id']}", headers=OWNER)
    assert removed.status_code == 200
    assert removed.json()["removed"] is True
    assert client.get("/api/v1/assets/plans").json()["count"] == 0
    assert client.delete(f"/api/v1/assets/plans/{plan['plan_id']}", headers=OWNER).status_code == 404


def test_digest_alone_never_reports_absent_artifacts_as_verified(tmp_path):
    client = _client(tmp_path)
    plan = _plan()
    path = publish_plan(tmp_path / "plugins", plan)
    before = path.read_bytes()
    target = f"/api/v1/assets/plans/{plan['plan_id']}"
    response = client.post(f"{target}/verify", headers=OWNER)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body == client.get(f"{target}/status").json()
    assert body["status"] == "plan_missing"
    assert body["needs_assets"] == ["weights-a"]
    assert path.read_bytes() == before


def test_empty_plan_declaring_assets_is_incomplete(tmp_path):
    client = _client(tmp_path)
    plan = _plan()
    plan["entries"] = []
    plan["bytes_total"] = 0
    plan["requires"] = ["PLINK2"]

    response = client.post("/api/v1/assets/plans/preflight", json={"plan": plan}, headers=OWNER)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "asset_plan_incomplete"


def test_patch_never_opens_missing_plan(tmp_path):
    client = _client(tmp_path)
    response = client.patch("/api/v1/assets/plans/" + "f" * 64, json={"plan": _plan()}, headers=OWNER)
    assert response.status_code == 410


def test_verify_missing_plan_is_404(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/v1/assets/plans/" + "f" * 64 + "/verify", headers=OWNER)
    assert response.status_code == 404
