"""HTTP contract for the published asset-plan surface.

Reads (list/detail/preflight) are open to every authenticated connection;
publish/delete are profile-owner actions (studio token) and agent connections
get 403, matching the rest of the asset write boundary.
"""

from __future__ import annotations

import json
import stat
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from operon.assets.plan import build_operator_plan, plan_path, publish_plan
from src.web.asset_plan_api import mount_asset_plans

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


def test_publish_is_idempotent_and_read_only(tmp_path):
    plan = _plan()
    client = _client(tmp_path)

    first = client.post("/api/v1/assets/plans", json={"plan": plan}, headers=OWNER)
    assert first.status_code == 200, first.text
    created = first.json()
    assert created["created"] is True
    assert created["plan_id"] == plan["plan_id"]
    path = created["path"]
    assert path.startswith(str(tmp_path / "plugins" / "asset-plans"))
    assert path.endswith(f"-{plan['plan_id'][:16]}.json")
    if stat.S_ISREG(stat.S_IMODE(__import__("os").stat(path).st_mode)):  # pragma: no cover
        pass
    if __import__("os").name == "posix":
        assert stat.S_IMODE(__import__("os").stat(path).st_mode) == 0o444

    second = client.post("/api/v1/assets/plans", json={"plan": plan}, headers=OWNER)
    assert second.status_code == 200, second.text
    assert second.json()["created"] is False
    assert second.json()["path"] == path
    assert client.get("/api/v1/assets/plans").json()["count"] == 1

    assert plan_path(tmp_path / "plugins", plan["plan_id"]) == __import__("pathlib").Path(path)


def test_writes_require_owner(tmp_path):
    plan = _plan()
    publish_plan(tmp_path / "plugins", plan)
    client = _client(tmp_path)

    denied = client.post("/api/v1/assets/plans", json={"plan": plan})
    assert denied.status_code == 403
    assert "CLI" in denied.json()["detail"]
    assert client.delete(f"/api/v1/assets/plans/{plan['plan_id']}").status_code == 403
    assert client.get("/api/v1/assets/plans").json()["count"] == 1


def test_publish_rejects_invalid_plan_with_422(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/v1/assets/plans", json={"plan": {"schema": "asset-plan/1"}},
                           headers=OWNER)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "asset_schema_invalid"

    tampered = _plan()
    tampered["entries"][0]["sha256"] = "0" * 64
    response = client.post("/api/v1/assets/plans", json={"plan": tampered}, headers=OWNER)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "asset_plan_id_mismatch"


def test_preflight_validates_without_writing(tmp_path):
    client = _client(tmp_path)

    ready = client.post("/api/v1/assets/plans/preflight", json={"plan": _plan()})
    assert ready.status_code == 200
    assert ready.json()["valid"] is True and ready.json()["ready"] is True
    assert not (tmp_path / "plugins" / "asset-plans").exists()

    missing = client.post("/api/v1/assets/plans/preflight",
                          json={"plan": _plan(with_source=False)})
    assert missing.status_code == 200
    assert missing.json()["missing"] == ["weights-a"]
    assert missing.json()["ready"] is False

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

def test_patch_recomputes_plan_id_and_removes_old_file(tmp_path):
    client = _client(tmp_path)
    plan = _plan()
    first = client.post("/api/v1/assets/plans", json={"plan": plan}, headers=OWNER)
    assert first.status_code == 200, first.text
    old_id = first.json()["plan_id"]

    updated = json.loads(json.dumps(plan))
    updated["name"] = "demo-2"
    response = client.patch(f"/api/v1/assets/plans/{old_id}", json={"plan": updated}, headers=OWNER)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["plan_id"] != old_id
    assert body["changed"] is True
    assert Path(body["path"]).exists()
    root = tmp_path / "plugins"
    assert client.get("/api/v1/assets/plans").json()["plans"] == [
        {"plan_id": body["plan_id"], "path": str(Path(body["path"]))}
    ] or [item["plan_id"] for item in client.get("/api/v1/assets/plans").json()["plans"]] == [body["plan_id"]]
    assert not (root / "asset-plans" / f"manual-demo-{old_id[:16]}.json").exists()


def test_verify_reports_ready_and_rejects_missing(tmp_path):
    client = _client(tmp_path)
    plan = _plan()
    published = client.post("/api/v1/assets/plans", json={"plan": plan}, headers=OWNER).json()
    response = client.post(f"/api/v1/assets/plans/{published['plan_id']}/verify", headers=OWNER)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert body["entries"][0]["sha256"]

    missing = client.post("/api/v1/assets/plans/" + "e" * 64 + "/verify", headers=OWNER)
    assert missing.status_code == 404


def test_empty_plan_declaring_assets_is_incomplete(tmp_path):
    client = _client(tmp_path)
    plan = _plan()
    plan["entries"] = []
    plan["bytes_total"] = 0
    plan["requires"] = ["PLINK2"]

    response = client.post("/api/v1/assets/plans", json={"plan": plan}, headers=OWNER)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "asset_plan_incomplete"


def test_patch_missing_plan_is_404(tmp_path):
    client = _client(tmp_path)
    response = client.patch("/api/v1/assets/plans/" + "f" * 64, json={"plan": _plan()}, headers=OWNER)
    assert response.status_code == 404


def test_verify_missing_plan_is_404(tmp_path):
    client = _client(tmp_path)
    response = client.post("/api/v1/assets/plans/" + "f" * 64 + "/verify", headers=OWNER)
    assert response.status_code == 404
