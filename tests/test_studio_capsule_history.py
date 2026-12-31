"""Local metadata only in the historical Studio. See docs/protocol/capsule.md."""

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from operonsi.accounts import Accounts
from operonsi.remote.runtime import RemoteJobLedger, RemoteRuntime
from operonsi.capsule.identity import make_identity, write_identity
from src.web.api import create_app
from src.web.service import Settings


ROOT = Path(__file__).resolve().parents[1]
CAP = "cap1_" + "a" * 64
OTHER = "sbx1_" + "b" * 64
BASE = "/api/studio"
LIST = BASE + "/capsules"
DETAIL = LIST + "/" + CAP
PLAN = DETAIL + "/asset-plan"
JOBS = BASE + "/remote/jobs"
READS = (LIST, DETAIL, PLAN, JOBS)
RETIRED = (
    ("POST", DETAIL + "/accept"), ("POST", DETAIL + "/reject"), ("GET", DETAIL + "/export"),
    ("POST", DETAIL + "/run"), ("POST", LIST + "/compose"), ("POST", LIST + "/import"),
    ("POST", LIST + "/build"), ("GET", BASE + "/remote/peer/inventory"),
)
PASSWORD = "Test-Session-12345"


def _snapshot(folder):
    # Studio independently locks its live catalog on Windows. Track the full
    # historical store and ledger, including unexpected backups and sidecars.
    paths = [*folder.glob("remote-jobs*"), *folder.glob("capsules*"), *(folder / "capsules").rglob("*")]
    return {p.relative_to(folder): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in paths}


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("OPERONSI_ROOT", str(tmp_path))
    monkeypatch.delenv("OPERONSI_FIXED_ROOT", raising=False)
    monkeypatch.delenv("OPERONSI_TREE_FP", raising=False)
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    workspace = tmp_path / "workspace"
    settings = Settings(workspace, workspace / ".studio", ROOT / "frontend" / "dist",
                        testing=True, code_root=ROOT, desktop=True, admission_dir=tmp_path / "admission")
    def forbidden(*args, **kwargs):
        pytest.fail("History must never start a remote poller")

    monkeypatch.setattr(RemoteRuntime, "__init__", forbidden)
    app = create_app(settings, auth_required=True, accounts=accounts)
    with TestClient(app, base_url="http://127.0.0.1:8790") as client:
        yield client


def _login(client, role):
    client.app.state.accounts.create(role, role, password=PASSWORD)
    response = client.post("/api/login", json={"username": role, "password": PASSWORD})
    assert response.status_code == 200
    return {"authorization": "Bearer " + response.json()["token"]}


@pytest.fixture
def archive(studio):
    folder = studio.app.state.service.directory
    store = folder / "capsules"
    for capsule in (CAP, OTHER):
        write_identity(store, make_identity(capsule, capsule[-64:], created_at="2026-12-10", created_by="sensitive"))
    plan = store / CAP / "plan"
    plan.mkdir()
    (plan / "asset-plan.json").write_bytes(b'{"path":"sensitive","slot":"old"}')
    (plan / "manifest.json").write_bytes(b'{"bindings":["sensitive"]}')
    (store / "sample.zip").write_bytes(b"sensitive")
    assert studio.app.state.remote_job_history == folder / "remote-jobs.json"
    ledger = RemoteJobLedger(studio.app.state.remote_job_history)
    ledger.upsert(connection="peer", job_id="job-1", capsule_id=CAP, run_id="run-1",
                  status="pulled", payload="sensitive", last_error="sensitive", receipt_path="sensitive")
    ledger.upsert(connection="peer", job_id="job-2", status="failed", run_id="sensitive/path")
    return folder


@pytest.mark.parametrize("role", ["owner", "admin", "agent"])
def test_real_session_role_restricted_reads_and_retired_routes(studio, archive, role, monkeypatch):
    from operonsi.capsule.service import CapsuleService

    def forbidden(*args, **kwargs):
        pytest.fail("History must not start a service, query a peer or rewrite the job ledger")

    monkeypatch.setattr(CapsuleService, "__init__", forbidden)
    monkeypatch.setattr(RemoteJobLedger, "entries", forbidden)
    bearer = _login(studio, role)
    before = _snapshot(archive)
    allowed = role != "agent"
    identity = studio.get(BASE + "/identity", headers=bearer).json()
    assert identity["role"] == role and identity["capabilities"]["accept_capsule"] is False
    objects = studio.get(BASE + "/objects", headers=bearer).json()
    assert objects["counts"]["capsules"] == (2 if allowed else 0)
    assert bool(studio.get(BASE + "/diagnostics", headers=bearer).json()["capsules"]) == allowed
    for url in READS:
        response = studio.get(url, headers=bearer)
        assert response.status_code == (200 if allowed else 403)
        assert response.headers["cache-control"] == "no-store"
        assert all(key not in response.text for key in ("sensitive", "slot", "schema", "path", "manifest"))
    if allowed:
        rows = studio.get(LIST, headers=bearer).json()["capsules"]
        assert [row["capsule_id"] for row in rows] == [CAP, OTHER]
        assert objects["capsules"] == rows
        assert studio.get(DETAIL, headers=bearer).json() == {
            "identity": rows[0], "runnable": False, "capsule_id": CAP, "plan_sha256": CAP[-64:]}
        data = (archive / "capsules" / CAP / "plan/asset-plan.json").read_bytes()
        assert studio.get(PLAN, headers=bearer).json() == {
            "capsule_id": CAP, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        assert studio.get(JOBS, headers=bearer).json() == {"jobs": [
            {"job_id": "job-1", "connection": "peer", "run_id": "run-1", "capsule_id": CAP, "status": "pulled"},
            {"job_id": "job-2", "connection": "peer", "status": "failed"},
        ]}
    else:
        assert objects["capsules"] == []
    for method, url in RETIRED:
        for body in (b'{"graph":{"nodes":[{}]},"source":"sensitive","execute":true}', b"{invalid"):
            reply = studio.request(method, url, headers={**bearer, "content-type": "application/json"}, content=body)
            assert reply.status_code == (410 if allowed else 403)
            assert "sensitive" not in reply.text and "content-disposition" not in reply.headers
            if allowed:
                assert reply.json()["error"]["code"] == "capsule_read_only"
    assert _snapshot(archive) == before
    if role == "admin":
        studio.app.state.accounts.disable(role)
    else:
        assert studio.post("/api/logout", headers=bearer).status_code == 200
    for url in (*READS, BASE + "/objects"):
        assert studio.get(url, headers=bearer).status_code == 401


def test_ambiguous_or_missing_credentials_and_query_overrides(studio, archive):
    bearer = _login(studio, "owner")
    before = _snapshot(archive)
    cases = (({}, 401), ({"x-studio-token": studio.app.state.token}, 401), ({"x-pool-token": "test"}, 401),
             (list(bearer.items()) * 2, 403), ({**bearer, "x-pool-token": "test"}, 403))
    for headers, status in cases:
        for method, url in [*(("GET", url) for url in READS), *RETIRED]:
            response = studio.request(method, url, headers=headers, content=b"{invalid")
            assert response.status_code == status and CAP not in response.text
        assert CAP not in studio.get(BASE + "/objects", headers=headers).text
    for url in READS:
        for suffix in ("?store=/tmp", "?target=peer", "?execute=true", "?token=one&token=two"):
            assert studio.get(url + suffix, headers=bearer).status_code == 400
        assert studio.request("GET", url, headers=bearer, json={"target": "peer"}).status_code == 400
    assert studio.get(LIST + "/sample.zip", headers=bearer).status_code == 422
    assert _snapshot(archive) == before


def test_no_history_is_created_and_retired_routes_are_hidden(studio):
    bearer = _login(studio, "owner")
    folder = studio.app.state.service.directory
    before = _snapshot(folder)
    assert studio.get(LIST, headers=bearer).json() == {"capsules": []}
    assert studio.get(DETAIL, headers=bearer).status_code == 404
    assert studio.get(JOBS, headers=bearer).json() == {"jobs": []}
    assert studio.get(BASE + "/objects", headers=bearer).json()["counts"]["capsules"] == 0
    assert _snapshot(folder) == before
    paths = {route.path for route in studio.app.routes if getattr(route, "include_in_schema", False)}
    assert {path for path in paths if path.startswith(LIST)} == {
        LIST, LIST + "/{capsule_id}", LIST + "/{capsule_id}/asset-plan"}
    assert BASE + "/remote/{name}/inventory" not in paths


def test_linked_damaged_and_mismatched_history_is_left_untouched(studio, archive, tmp_path):
    bearer = _login(studio, "admin")
    ledger = studio.app.state.remote_job_history
    store = archive / "capsules"
    (tmp_path / "linked").hardlink_to(ledger)
    (tmp_path / "linked-plan").hardlink_to(store / CAP / "plan/asset-plan.json")
    (store / OTHER / "identity.json").write_bytes((store / CAP / "identity.json").read_bytes())
    before = _snapshot(archive)
    assert studio.get(JOBS, headers=bearer).status_code == 404
    assert studio.get(PLAN, headers=bearer).status_code == 404
    assert studio.get(LIST + "/" + OTHER, headers=bearer).status_code == 404
    assert [row["capsule_id"] for row in studio.get(LIST, headers=bearer).json()["capsules"]] == [CAP]
    assert _snapshot(archive) == before
    (tmp_path / "linked").unlink()
    (store / CAP / "identity.json").write_bytes(b"{invalid")
    for bad in (b"{invalid", b'{"jobs":[],"jobs":[]}', json.dumps({"jobs": "sensitive"}).encode()):
        ledger.write_bytes(bad)
        before = _snapshot(archive)
        assert studio.get(JOBS, headers=bearer).status_code == 404
        assert studio.get(DETAIL, headers=bearer).status_code == 404
        assert studio.get(LIST, headers=bearer).json() == {"capsules": []}
        assert _snapshot(archive) == before


def test_current_gateway_does_not_mount_historical_studio_routes(tmp_path):
    from operonsi.serve import create_gateway

    with TestClient(create_gateway(tmp_path)) as current:
        for url in READS:
            assert current.get(url).status_code in (404, 405)
        for method, url in RETIRED:
            assert current.request(method, url).status_code in (404, 405)
