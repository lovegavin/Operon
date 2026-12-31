"""Old pool data is local, read-only and separate from docs/protocol/asset-plan.md."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient
import httpx
import pytest

from operonsi.accounts import Accounts
from operonsi.assets.store import AssetStore
from operonsi.gateway_app import create_gateway_app
from operonsi.instruction import InstructionService
from operonsi.plan_store import PlanStore
from pool_history import history, snapshot, token_at

ROOT = Path(__file__).resolve().parents[1]
PLANS = "/api/pool/plans"
ISSUE = "/api/pool/instructions"
DRAIN = "/api/gateway/drain"


def _body(record):
    return {"op": "asset.query", "plan_id": record["plan_id"], "plan_sha256": record["plan_sha256"]}


@pytest.fixture
def pool(tmp_path):
    directory = tmp_path / "managed-pool"
    headers = token_at(directory)
    item = history(tmp_path, "tree-a", "asset", {"id": "sample"})
    AssetStore(tmp_path / "assets").save_index({"entries": {
        "x": {"id": "sample", "sha256": "a" * 64, "path": "sensitive"}}})
    with TestClient(create_gateway_app(root=directory)) as client:
        yield client, headers, item


def test_verified_studio_owner_and_admin_only(tmp_path, monkeypatch):
    from src.web.api import create_app
    from src.web.service import Settings

    monkeypatch.setenv("OPERONSI_ROOT", str(tmp_path))
    monkeypatch.delenv("OPERONSI_FIXED_ROOT", raising=False)
    monkeypatch.delenv("OPERONSI_TREE_FP", raising=False)
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    admission = tmp_path / "admission"
    item = history(admission, "tree-a", "asset", {})
    headers = token_at(admission / "managed-pool")
    settings = Settings(tmp_path / "workspace", tmp_path / "workspace" / ".studio", ROOT / "frontend" / "dist",
                        testing=True, code_root=ROOT, desktop=True, admission_dir=admission)
    app = create_app(settings, auth_required=True, accounts=accounts)
    with TestClient(app, base_url="http://127.0.0.1:8790") as client:
        before = snapshot(admission / "pool")
        assert client.get(PLANS, headers=headers).status_code == 401
        assert client.get(PLANS, headers={"x-studio-token": app.state.token}).status_code == 401
        for role in ("owner", "admin", "agent"):
            accounts.create(role, role, password="Login-Test-12345")
            login = client.post("/api/login", json={"username": role, "password": "Login-Test-12345"})
            assert login.status_code == 200
            bearer = {"authorization": "Bearer " + login.json()["token"]}
            allowed = role != "agent"
            assert client.get(PLANS, headers=bearer).status_code == (200 if allowed else 403)
            assert client.post(ISSUE, headers=bearer, json=_body(item)).status_code == (200 if allowed else 403)
            assert client.post(PLANS, headers=bearer, json={}).status_code == (410 if allowed else 403)
            assert client.get(PLANS, headers={**headers, **bearer}).status_code == 403
            assert client.get(PLANS, headers=list(bearer.items()) * 2).status_code == 403
            assert client.post("/api/logout", headers=bearer).status_code == 200
            assert client.get(PLANS, headers=bearer).status_code == 401
        assert snapshot(admission / "pool") == before


def test_live_gateway_is_bound_to_explicit_pool_across_http_and_shutdown(tmp_path):
    root, other = tmp_path / "local", tmp_path / "other"
    directory = root / "managed-pool"
    headers = token_at(directory)
    wrong = token_at(other / "managed-pool", "temporary-other-token")
    item = history(root, "tree-a", "asset", {})
    history(other, "tree-b", "asset", {"id": "other"})
    AssetStore(root / "assets").save_index({"entries": {
        "x": {"id": "local", "sha256": "a" * 64, "path": "sensitive"}}})
    before = [snapshot(path) for path in (root / "pool", root / "assets", other)]
    env = dict(os.environ, OPERONSI_ROOT=str(root), OPERONSI_ADMISSION_DIR=str(other),
               OPERONSI_GATEWAY_ROOT=str(other / "managed-pool"))
    cmd = [sys.executable, "-B", "-c", "from operonsi.gateway_serve import main; raise SystemExit(main())",
           "--root", str(directory),
           "--host", "127.0.0.1", "--port", "0"]
    with (tmp_path / "gateway.log").open("wb") as log:
        child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=subprocess.STDOUT)
        try:
            state = directory / "gateway.json"
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and child.poll() is None and not state.exists():
                time.sleep(.05)
            registration = json.loads(state.read_bytes())
            assert registration["pid"] == child.pid and registration["bind_host"] == "127.0.0.1"
            with httpx.Client(base_url=f"http://127.0.0.1:{registration['port']}",
                              timeout=10, trust_env=False) as client:
                assert client.get(PLANS).status_code == 403
                assert client.get(PLANS, headers=wrong).status_code == 403
                assert client.post(DRAIN, headers=wrong).status_code == 403
                result = client.get(PLANS, headers=headers)
                assert [row["plan_id"] for row in result.json()["plans"]] == [item["plan_id"]]
                assert result.headers["cache-control"] == "no-store"
                assert "sensitive" not in result.text and "tree-b" not in result.text
                assert client.post(PLANS, headers=headers, json=item).status_code == 410
                query = client.post(ISSUE, headers=headers, json=_body(item))
                assert query.json()["result"] == {"assets": [{"id": "local", "sha256": "a" * 64}], "count": 1}
                assert "sensitive" not in query.text
                assert client.post(DRAIN, headers=headers).json()["draining"]
            assert child.wait(timeout=15) == 0
            assert not state.exists()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
    assert [snapshot(path) for path in (root / "pool", root / "assets", other)] == before


def test_custom_gateway_root_cannot_select_parent_or_configured_pool(tmp_path):
    directory = tmp_path / "private-gateway"
    headers = token_at(directory)
    wrong = token_at(tmp_path / "managed-pool", "other-pool-token")
    history(tmp_path, "tree-b", "asset", {})
    before = snapshot(tmp_path)
    with TestClient(create_gateway_app(root=directory, settings=SimpleNamespace(admission_dir=tmp_path))) as client:
        assert client.get(PLANS, headers=wrong).status_code == 403
        assert client.get(PLANS, headers=headers).json() == {"plans": [], "latest": None}
        assert client.post(DRAIN, headers=wrong).status_code == 403
    assert snapshot(tmp_path) == before


def test_authenticated_metadata_never_writes_or_includes_raw_history(tmp_path, pool):
    client, headers, item = pool
    private = history(tmp_path, "tree-a", "capsule-init", {"source": "sensitive", "execute": True})
    before = snapshot(tmp_path)
    for record in (item, private):
        path = PLANS + "/" + record["plan_id"]
        query = {"tree": record["tree_fp"], "scope": record["scope"]}
        read = client.get(PLANS, params=query, headers=headers)
        row, = read.json()["plans"]
        assert read.json()["latest"] == row
        assert client.get(path, headers=headers).json() == row
        full = path.rsplit("/", 1)[0] + "/" + record["plan_sha256"]
        assert client.get(full, headers=headers).json() == row
        assert all(word not in read.text for word in ("sensitive", "notes", "created_by", "payload", "schema"))
        for url in (PLANS, path + "/revoke"):
            denied = client.post(url, headers=headers, json=record)
            assert denied.status_code == 410 and denied.json()["error"]["code"] == "plan_read_only"
            assert "sensitive" not in denied.text
        for suffix in ("?tree=tree-a&tree=other", "?scope=asset&scope=asset", "?tree=", "?tree=../x",
                       "?include_stale=1", "?include_stale=true&include_stale=false", "?gateway=current",
                       "?token=secret", "?schema=latest"):
            assert client.get(PLANS + suffix, headers=headers).status_code == 400
        for suffix in ("?scope=asset", "?include_stale=false&include_stale=true", "?requested_by=me"):
            assert client.get(path + suffix, headers=headers).status_code == 400
    assert snapshot(tmp_path) == before


def test_missing_conflicting_and_duplicate_identity_denied_before_parsing(tmp_path, pool):
    client, headers, item = pool
    before = snapshot(tmp_path)
    detail = PLANS + "/" + item["plan_id"]
    for denied in ({}, {"x-pool-token": "wrong"}, {"x-studio-token": "temporary-pool-token"},
                   list(headers.items()) * 2, {**headers, "authorization": "Bearer wrong"},
                   {**headers, "x-studio-token": "wrong"}, {"x-pool-token": "temporary-pool-token,wrong"}):
        for method, path in [("GET", PLANS), ("GET", detail), ("POST", PLANS),
                             ("POST", detail + "/revoke"), ("POST", DRAIN), ("POST", ISSUE)]:
            reply = client.request(method, path, headers=denied, content=b"not valid sensitive")
            assert reply.status_code == 403 and "sensitive" not in reply.text
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("bad", [None, b"", b"\xff", b" temporary-pool-token", b"temporary-pool-token ",
                                 b"temporary-pool-token\n\n", b"temporary-pool-token\nother", b"a" * 513])
def test_invalid_stored_identity_never_falls_back_or_rewrites(tmp_path, pool, bad):
    client, headers, item = pool
    path = tmp_path / "managed-pool/token"
    if bad is None:
        path.unlink()
    else:
        path.write_bytes(bad)
    before = snapshot(tmp_path)
    assert client.get(PLANS, headers=headers).status_code == 403
    assert client.post(ISSUE, headers=headers, json=_body(item)).status_code == 403
    assert client.post(DRAIN, headers=headers).status_code == 403
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("extra", [
    {"gateway": "current", "target_gateway": "peer"}, {"gateway": "current", "target_gateway": "current"},
    {"gateway": None}, {"gateway": ""}, {"gateway": []}, {"gateway": " current"}, {"target_gateway": {}},
    {"target_gateway": False}, {"target_gateway": 0}, {"target_gateway": None}, {"target_gateway": ""},
    {"requested_by": None}, {"requested_by": "owner"}, {"idempotency_key": None}, {"plan_sha256": None},
    {"plan_sha256": "a" * 16}, {"plan_id": ["other"]}, {"schema": "instruction/1"}, {"protocol": "1"},
    {"interpreter": "sensitive"}, {"slot": "sensitive"}, {"payload": None}, {"payload": []},
    {"payload": ""}, {"payload": False}, {"payload": {"id": "sample", "asset": "sample"}},
    {"payload": {"asset": "other"}}, {"payload": {"execute": True}}, {"args": {}},
])
def test_ambiguous_or_unsupported_queries_fail_before_looking_up_assets(tmp_path, pool, extra):
    client, headers, item = pool
    before = snapshot(tmp_path)
    body = {**_body(item), **extra}
    answer = InstructionService(tmp_path).handle(body)
    assert answer["status"] == "error" and "result" not in answer
    reply = client.post(ISSUE, headers=headers, json=body)
    assert reply.status_code == 400 and "result" not in reply.json() and "sensitive" not in reply.text
    assert snapshot(tmp_path) == before


def test_duplicate_query_fields_are_rejected_including_nested_values_and_escapes(tmp_path, pool):
    client, headers, item = pool
    before = snapshot(tmp_path)
    headers = {**headers, "content-type": "application/json"}
    body = json.dumps(_body(item)).encode()
    for prefix in [b'"gateway":"peer","gateway":"current",', b'"op":"capsule.run",',
                   b'"plan_id":"sensitive",', b'"payload":{"id":"other","id":"sample"},',
                   b'"pay\\u006coad":{"id":"other"},"payload":{},']:
        reply = client.post(ISSUE, headers=headers, content=b'{' + prefix + body[1:])
        assert reply.status_code == 400 and "sensitive" not in reply.text
    for malformed in (b"", b"null", b"[]", b"{", b"\xff", b'[NaN]', b'[' * 2000 + b']' * 2000):
        assert client.post(ISSUE, headers=headers, content=malformed).status_code == 400
    assert client.post(ISSUE, headers=headers, content=body + b" " * 16384).status_code == 413
    assert client.post(ISSUE + "?gateway=peer", headers=headers, content=body).status_code == 400
    for target in ({}, {"gateway": "current"}, {"target_gateway": "current"}):
        response = client.post(ISSUE, headers=headers, json={**_body(item), **target})
        assert response.json()["result"] == {"assets": [{"id": "sample", "sha256": "a" * 64}], "count": 1}
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("target", ["token", "record", "pointer", "index"])
def test_linked_or_invalid_history_is_not_used(tmp_path, pool, target):
    client, headers, item = pool
    plans = PlanStore(tmp_path)
    path = {"token": tmp_path / "managed-pool/token", "index": tmp_path / "assets/index.json",
            "record": plans.record_path("tree-a", "asset", item["plan_sha256"]),
            "pointer": plans.latest_path("tree-a", "asset")}[target]
    private = tmp_path / "private"
    private.hardlink_to(path)
    for damaged in (False, True):
        if damaged:
            private.unlink()
            path.write_bytes(b'{"op":"sensitive","op":"asset.query"}')
        before = snapshot(tmp_path)
        if target != "index":
            for url in (PLANS, PLANS + "/" + item["plan_id"]):
                response = client.get(url, headers=headers)
                assert response.status_code == (403 if target == "token" else 400)
                assert "sensitive" not in response.text
        if target != "pointer":
            response = client.post(ISSUE, headers=headers, json=_body(item))
            assert response.status_code == (403 if target == "token" else 400)
            assert "sensitive" not in response.text and "result" not in response.json()
        assert snapshot(tmp_path) == before


@pytest.mark.parametrize("target", ["managed-pool", "pool", "pool/plans/tree-a", "assets"])
def test_directory_links_are_not_followed(tmp_path, pool, target):
    client, headers, item = pool
    original, other = tmp_path / target, tmp_path / "private"
    original.rename(other)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(other), str(original))
    else:
        original.symlink_to(other, target_is_directory=True)
    before = snapshot(other)
    reply = client.post(ISSUE, headers=headers, json=_body(item))
    assert reply.status_code == (403 if target == "managed-pool" else 400)
    assert "result" not in reply.json()
    if target != "assets":
        assert client.get(PLANS, headers=headers).status_code == reply.status_code
    assert snapshot(other) == before


def test_legacy_pool_cli_rejects_writes_ambiguous_and_unauthorized_requests(tmp_path, monkeypatch, pool):
    from operonsi import cli
    from operonsi.plan_store import PlanError

    client, headers, item = pool
    monkeypatch.setenv("OPERONSI_ADMISSION_DIR", str(tmp_path))
    monkeypatch.delenv("OPERONSI_POOL_TOKEN", raising=False)
    parser = cli.parser()

    def run(*argv):
        return cli.execute_pool(parser.parse_args(["pool", *argv]))

    selector = tmp_path / "selector.json"
    selector.write_text('{"id":"sample"}', encoding="utf-8")
    before = snapshot(tmp_path)
    command = ["instruction", "issue", "--op", "asset.query", "--plan-id", item["plan_id"]]
    for request in (["plans", "list"], command):
        with pytest.raises(PlanError, match="denied"):
            run(*request)
    monkeypatch.setenv("OPERONSI_POOL_TOKEN", headers["x-pool-token"])
    expected = client.post(ISSUE, headers=headers, json=_body(item)).json()
    assert run(*command, "--payload-file", str(selector)) == expected
    assert run(*command, "--payload", '{"id":"sample"}', "--gateway", "current") == expected
    pair = ["--tree", "tree-a", "--scope", "asset"]
    assert run("plans", "list", *pair) == client.get(PLANS + "?tree=tree-a&scope=asset", headers=headers).json()
    assert run("plans", "get", *pair, "--sha", item["plan_sha256"]) == client.get(
        PLANS + "/" + item["plan_id"], headers=headers).json()
    for bad in (["--token", ""], ["--token", "other"], ["--token", "wrong", "--token", "other"],
                ["--gateway", ""], ["--gateway", "peer"], ["--gateway", "current", "--gateway", "current"],
                ["--principal", "sensitive"], ["--port", "0"], ["--address", "elsewhere:123"], ["--tree", "tree-a"],
                ["--payload", "null"], ["--payload", '{"id":"other","id":"sample"}'],
                ["--payload", "{}", "--payload-file", str(selector)], ["--idempotency-key", "other"]):
        with pytest.raises((SystemExit, PlanError, ValueError)):
            run(*command, *bad)
    for bad in (["plans", "publish"], ["plans", "revoke"], ["plans", "list", "--op", "asset.query"],
                ["plans", "list", "--gateway", "current"], ["plans", "get", *pair], ["gateway", "list"]):
        with pytest.raises((SystemExit, PlanError, ValueError)):
            run(*bad)
    assert snapshot(tmp_path) == before


def test_refused_calls_do_not_touch_gateway_or_drain_it(tmp_path, monkeypatch, pool):
    from operonsi import gateway

    client, headers, item = pool
    activity = []
    monkeypatch.setattr(gateway, "touch", lambda *, root: activity.append(root))
    assert client.get(PLANS).status_code == 403
    assert client.post(PLANS, headers=headers, json={}).status_code == 410
    assert client.post(ISSUE, headers=headers, json={**_body(item), "gateway": ""}).status_code == 400
    assert client.post(DRAIN, headers=headers, json={"gateway": "peer"}).status_code == 400
    assert client.post(DRAIN + "?gateway=peer", headers=headers).status_code == 400
    assert activity == [] and client.app.state.draining is False
    assert client.get(PLANS, headers=headers).status_code == 200
    assert activity == [tmp_path / "managed-pool"]


def test_current_http_and_mcp_do_not_register_the_old_pool(tmp_path):
    from operonsi import mcp_server
    from src.web.v0 import create_app

    with TestClient(create_app(tmp_path)) as client:
        for command in ("pool.plan_publish", "pool.plan_revoke", "pool.plan_list", "pool.plan_get",
                        "pool.instruction_issue"):
            reply = mcp_server.dispatch_tool(tmp_path, None, command, {})
            assert reply["error"]["code"] == "tool_unknown"
        for method, path in (("GET", PLANS), ("POST", PLANS), ("POST", ISSUE), ("POST", DRAIN)):
            assert client.request(method, path).status_code in (404, 405)
