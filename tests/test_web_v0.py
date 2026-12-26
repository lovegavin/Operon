"""v0 HTTP API (``src/web/v0``) : one command bridge, no parallel logic."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from operon.accounts import Accounts
from src.web.v0 import create_app
from test_release_setup import WHEEL, inputs


def _accounts(root):
    return Accounts(root / "data", root / "secrets")


def _client(root):
    return TestClient(create_app(root))


def _owner_headers(client, accounts=None, username="owner", password="owner-pass-1"):
    response = client.post(
        "/api/auth/login", json={"account": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture()
def env(tmp_path):
    accounts = _accounts(tmp_path)
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("viewer", "agent", password="viewer-pass-1")
    return tmp_path, accounts, _client(tmp_path)


def test_health_and_ready(env):
    root, _, client = env
    assert client.get("/health").json() == {"ok": True}
    ready = client.get("/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["ok"] is True
    assert body["root"].endswith(str(root)) or body["root"] == str(root)
    assert isinstance(body["build"], int)


def test_bootstrap_is_anonymous_and_does_not_leak(tmp_path):
    client = _client(tmp_path)
    response = client.get("/api/bootstrap")
    assert response.status_code == 200
    body = response.json()
    assert body["schema"] == "bootstrap/1"
    assert body["product"]["version"] == "1.0.0"
    assert body["bootstrap_required"] is True
    assert body["authenticated"] is False
    text = response.text
    for secret in ("owner-pass-1", "admin-pass-1", str(tmp_path), "password", "viewer-pass-1"):
        assert secret not in text


def test_bootstrap_after_accounts(env):
    _, _, client = env
    body = client.get("/api/bootstrap").json()
    assert body["bootstrap_required"] is False


def test_login_success_and_failure(env):
    _, _, client = env
    good = client.post(
        "/api/auth/login", json={"account": "owner", "password": "owner-pass-1"}
    )
    assert good.status_code == 200
    body = good.json()
    assert body["schema"] == "session/1"
    assert body["token"]
    assert body["account"]["username"] == "owner"
    assert body["account"]["role"] == "owner"
    bad = client.post(
        "/api/auth/login", json={"account": "owner", "password": "wrong-password"}
    )
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "invalid_credentials"


def test_login_lockout_maps_to_423(env):
    _, _, client = env
    for _ in range(5):
        client.post("/api/auth/login", json={"account": "viewer", "password": "bad"})
    locked = client.post(
        "/api/auth/login", json={"account": "viewer", "password": "viewer-pass-1"}
    )
    assert locked.status_code == 423
    assert locked.json()["error"]["code"] == "account_locked"


def test_logout_revokes_token(env):
    _, _, client = env
    headers = _owner_headers(client)
    token = headers["Authorization"].split(" ", 1)[1]
    assert client.post("/api/auth/logout", headers=headers).json() == {"ok": True}
    denied = client.get("/api/catalog", headers=headers)
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] in ("unauthorized", "invalid_token")


def test_catalog_admin_full_and_agent_role_visibility(env):
    _, _, client = env
    admin = client.get("/api/catalog", headers=_owner_headers(client))
    assert admin.status_code == 200
    commands = admin.json()["commands"]
    assert len(commands) >= 70
    ids = {command["id"] for command in commands}
    for required in ("root.status", "account.create", "mailbox.put", "analysis.run"):
        assert required in ids
    first = commands[0]
    for field in ("id", "family", "verb", "kind", "summary", "args", "roles", "mutates", "requires_receipt", "ticket", "to_ui"):
        assert field in first

    viewer = client.post(
        "/api/auth/login", json={"account": "viewer", "password": "viewer-pass-1"}
    ).json()["token"]
    limited = client.get("/api/catalog", headers={"Authorization": f"Bearer {viewer}"})
    assert limited.status_code == 200
    from operon import command_catalog
    from operon.authorization import role_allows
    spec = command_catalog.load_catalog()
    expected = {c.id for c in spec.commands if role_allows({"role": "agent", "status": "active"}, c.roles)}
    assert {command["id"] for command in limited.json()["commands"]} == expected
    assert len(expected) == 83
    for name in ("analysis.export-graph", "analysis.import-graph", "analysis.show", "analysis.trace"):
        item, = [cmd for cmd in limited.json()["commands"] if cmd["id"] == name]
        assert item["kind"] == "query" and not item["mutates"] and not item["requires_receipt"]
    assert {"analysis.draft", "analysis.check", "analysis.export-capsule", "analysis.inspect-capsule",
            "analysis.import-capsule", "analysis.compare"} <= expected
    assert {"analysis.delegate", "analysis.collect", "analysis.request-assets", "analysis.cancel-remote"} <= expected
    assert "analysis.verify-assets" in expected
    assert not {"analysis.stage-file", "analysis.asset-requests", "analysis.save-asset-request",
                "library-installer.deploy-assets"} & expected
    verify, = [item for item in commands if item["id"] == "analysis.verify-assets"]
    assert verify["kind"] == "query" and not verify["mutates"] and not verify["requires_receipt"]
    assert {"remote.login", "remote.logout", "remote.use"} <= expected
    assert not {"remote.add", "remote.connect", "remote.remove"} & expected
    assert {"analysis.submit", "analysis.status", "analysis.jobs", "analysis.cancel"} <= expected
    assert "analysis.assets" in expected and "analysis.link" in ids and "analysis.link" not in expected
    grants = {"account.grant-compute", "account.revoke-compute", "account.set-compute-limits"}
    assert grants <= ids and not grants & expected
    assert {"analysis.group", "analysis.preview", "analysis.review", "analysis.export", "remote.check"} <= expected
    assert "analysis.save" in expected and "account.create" not in expected


def test_catalog_requires_token(env):
    _, _, client = env
    response = client.get("/api/catalog")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_execute_query_has_no_receipt(env):
    _, _, client = env
    headers = _owner_headers(client)
    response = client.post(
        "/api/execute", headers=headers, json={"command": "root.status", "args": {}}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["receipt_id"] is None
    assert isinstance(body["result"], dict)
    assert body["exit_code"] == 0


def test_execute_unknown_command_and_bad_argument(env):
    _, _, client = env
    headers = _owner_headers(client)
    unknown = client.post(
        "/api/execute", headers=headers, json={"command": "nope.nope", "args": {}}
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "unknown_command"
    bad = client.post(
        "/api/execute", headers=headers, json={"command": "root.gc", "args": {"retention": "soon"}}
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "invalid_argument"


def test_compute_approval_uses_local_owner_and_exact_target(env):
    _, accounts, client = env
    headers = _owner_headers(client)
    command = "account.grant-compute"
    body = {"purpose": command + ":viewer", "password": "owner-pass-1"}
    remote = client.post("/api/elevated", headers=headers, json=dict(body, target="other"))
    assert remote.json()["error"]["code"] == "permission_denied"
    ticket = client.post("/api/elevated", headers=headers, json=body).json()["ticket"]

    def grant(name):
        response = client.post("/api/execute", headers=headers, json={
            "command": command, "args": {"name": name}, "ticket": ticket,
        })
        assert ticket not in response.text
        assert accounts.peer_generation("viewer") not in response.text
        return response.json()

    assert grant("owner")["error"]["code"] == "ticket_binding_mismatch"
    assert grant("viewer")["receipt_id"].startswith("rcp1_")
    assert grant("viewer")["error"]["code"] == "ticket_consumed"


def test_account_commands_require_one_shot_ticket(env):
    _, accounts, client = env
    headers = _owner_headers(client)

    def listed():
        raw = accounts.list()
        items = raw["accounts"] if isinstance(raw, dict) else raw
        return {item["username"]: item for item in items}

    denied = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.create", "args": {"name": "ticketless", "role": "agent"}},
    ).json()
    assert denied["ok"] is False
    assert denied["exit_code"] == 3
    assert denied["error"]["code"] == "ticket_required"
    assert denied["receipt_id"] is None
    assert "ticketless" not in listed()

    create_ticket = accounts.issue_elevated("owner", "account.create")["token"]
    created = client.post(
        "/api/execute",
        headers=headers,
        json={
            "command": "account.create",
            "args": {"name": "ticketless", "role": "agent"},
            "ticket": create_ticket,
        },
    ).json()
    assert created["ok"] is True, (created.get("error"), created.get("console"))
    assert created["receipt_id"].startswith("rcp1_")
    assert "ticketless" in listed()

    denied = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.disable", "args": {"name": "viewer"}},
    ).json()
    assert denied["ok"] is False
    assert denied["exit_code"] == 3
    assert denied["error"]["code"] == "ticket_required"
    assert denied["receipt_id"] is None
    assert listed()["viewer"]["status"] == "active"

    disable_ticket = accounts.issue_elevated("owner", "account.disable")["token"]
    done = client.post(
        "/api/execute",
        headers=headers,
        json={
            "command": "account.disable",
            "args": {"name": "viewer"},
            "ticket": disable_ticket,
        },
    ).json()
    assert done["ok"] is True, (done.get("error"), done.get("console"))
    assert done["receipt_id"].startswith("rcp1_")
    assert listed()["viewer"]["status"] == "disabled"

def test_receipts_list_detail_and_console(env):
    _, accounts, client = env
    headers = _owner_headers(client)
    ticket = accounts.issue_elevated("owner", "account.disable")["token"]
    done = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.disable", "args": {"name": "viewer"}, "ticket": ticket},
    ).json()
    receipt_id = done["receipt_id"]

    listing = client.get("/api/receipts", headers=headers)
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert items and items[0]["receipt_id"] == receipt_id
    assert items[0]["command"] == "account.disable"
    assert items[0]["state"] == "succeeded"

    detail = client.get(f"/api/receipts/{receipt_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["receipt_id"] == receipt_id

    console = client.get(f"/api/receipts/{receipt_id}/console", headers=headers)
    assert console.status_code == 404
    assert console.json()["error"]["code"] == "receipt_unknown"

    unknown = client.get("/api/receipts/rcp1_deadbeef", headers=headers)
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "invalid_receipt_id"


def test_receipts_family_filter(env):
    _, accounts, client = env
    headers = _owner_headers(client)
    ticket = accounts.issue_elevated("owner", "account.disable")["token"]
    client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.disable", "args": {"name": "viewer"}, "ticket": ticket},
    )
    matching = client.get("/api/receipts?family=account", headers=headers)
    assert matching.status_code == 200
    assert matching.json()["items"]
    empty = client.get("/api/receipts?family=slot", headers=headers)
    assert empty.status_code == 200


def test_delegated_receipt_visible_to_logical_owner_and_all_admins(env):
    root, accounts, client = env
    accounts.create("admin2", "admin", password="admin2-pass-1")
    accounts.create("alice", "agent", password="alice-pass-1")
    accounts.create("bob", "agent", password="bob-pass-1")
    from operon.receipts import ReceiptStore

    console = root / "data" / "delegated-console.log"
    console.write_text("native delegation console\n", encoding="utf-8")
    written = ReceiptStore(root / "data").write(
        command="run.run", target="local", state="succeeded", plan_id="plan_demo",
        plan_sha256="", run_id="run_delegated", steps=[], artifacts=[],
        console={"path": str(console)}, error=None,
        executor={"root_id": "root:executor", "account": "admin"},
        extra={"owner": "alice", "requester": {"root_id": "root:initiator", "account": "alice"},
               "initiator": {"root_id": "root:initiator", "account": "alice"},
               "delegation_id": "deleg_receipt_view", "correlation_id": "deleg_receipt_view"},
    )
    receipt_id = written["receipt_id"]
    owner = _owner_headers(client)
    second_admin = _owner_headers(client, username="admin2", password="admin2-pass-1")
    alice = _owner_headers(client, username="alice", password="alice-pass-1")
    bob = _owner_headers(client, username="bob", password="bob-pass-1")
    for headers in (owner, second_admin, alice):
        listing = client.get("/api/receipts", headers=headers)
        assert listing.status_code == 200, listing.text
        rows = {item["receipt_id"]: item for item in listing.json()["items"]}
        assert receipt_id in rows
        assert rows[receipt_id]["owner"] == "alice"
        assert rows[receipt_id]["account"] == "admin"
        detail = client.get(f"/api/receipts/{receipt_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        assert detail.json()["owner"] == "alice"
        assert detail.json()["executor"]["account"] == "admin"
        console_response = client.get(f"/api/receipts/{receipt_id}/console", headers=headers)
        assert console_response.status_code == 200, console_response.text
        assert "native delegation console" in console_response.json()["text"]
    bob_listing = client.get("/api/receipts", headers=bob)
    assert receipt_id not in {item["receipt_id"] for item in bob_listing.json()["items"]}
    assert client.get(f"/api/receipts/{receipt_id}", headers=bob).status_code == 404
    assert client.get(f"/api/receipts/{receipt_id}/console", headers=bob).status_code == 404


def test_receipt_list_orders_native_receipt_without_created_at(env):
    """New delegated/native receipts have started_at, not legacy created_at."""
    from operon.receipts import ReceiptStore

    root, accounts, client = env
    written = ReceiptStore(root / "data").write(
        command="run.run",
        target="local",
        state="succeeded",
        plan_id="plan_native_run",
        plan_sha256="",
        run_id="run_native_order",
        steps=[],
        artifacts=[],
        console=None,
        error=None,
        executor={"root_id": "root:executor", "account": "owner"},
        started_at="2099-01-01T00:00:00Z",
        extra={"owner": "owner", "delegation_id": "deleg_native_order"},
    )
    assert written.get("created_at") is None
    assert written.get("started_at") == "2099-01-01T00:00:00Z"
    listing = client.get("/api/receipts?limit=1", headers=_owner_headers(client))
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert items and items[0]["receipt_id"] == written["receipt_id"]
    assert items[0]["started_at"] == "2099-01-01T00:00:00Z"


def test_user_role_cannot_execute_mutation(env):
    _, _, client = env
    viewer = client.post(
        "/api/auth/login", json={"account": "viewer", "password": "viewer-pass-1"}
    ).json()["token"]
    response = client.post(
        "/api/execute",
        headers={"Authorization": f"Bearer {viewer}"},
        json={"command": "account.disable", "args": {"name": "owner"}},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


def _install_valid_library(root, tmp_path):
    from operon.libraries.installer import install_library
    from library_fixtures import legacy_wheel
    from test_libraries_v0 import _make_source

    source = _make_source(tmp_path / "valid-library-source", name="counts-fixture")
    install_library(root / "data", legacy_wheel(source))


def test_status_counts_only_valid_installed_libraries(env, tmp_path):
    root, _, client = env
    _install_valid_library(root, tmp_path)
    libraries = root / "data" / "libraries"
    (libraries / "README.txt").write_text("not an installed library", encoding="utf-8")
    (libraries / "orphan" / "9.9.9").mkdir(parents=True)
    (libraries / "counts-fixture" / "0.9.0").mkdir()
    response = client.get("/api/status", headers=_owner_headers(client))
    assert response.status_code == 200
    assert response.json()["counts"]["libraries"] == 1
    assert "slots" not in response.json()["counts"]


def test_status_ignores_stale_library_index(tmp_path):
    accounts = _accounts(tmp_path)
    accounts.create("owner", "owner", password="owner-pass-1")
    libraries = tmp_path / "data" / "libraries"
    libraries.mkdir(parents=True)
    (libraries / "index.json").write_text(json.dumps({
        "schema": "library-index/1",
        "libraries": [{"name": "ghost", "version": "1.0.0"}],
    }), encoding="utf-8")
    client = _client(tmp_path)
    response = client.get("/api/status", headers=_owner_headers(client))
    assert response.status_code == 200
    assert response.json()["counts"]["libraries"] == 0


def test_status_projection(env):
    _, _, client = env
    body = client.get("/api/status", headers=_owner_headers(client)).json()
    assert body["schema"] == "status/1"
    assert body["product"]["version"] == "1.0.0"
    assert set(body["counts"]) == {"accounts", "libraries", "receipts", "runs"}
    assert body["counts"]["accounts"] >= 2


def test_shell_is_served_and_uses_the_v0_api(env):
    _, _, client = env
    page = client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "Operon" in page.text
    script = client.get("/app.js")
    assert script.status_code == 200
    assert "/api/execute" in script.text
    assert "/api/auth/login" in script.text
    assert "/api/plans" in script.text
    for marker in ("operators", "graphs", "operator.list", "analysis.show", "analysis.save", "analysis.build",
                   "loadAccounts", "loadTokens", "loadRootAudit", "token-show-revoked"):
        assert marker in script.text
    assert 'href="#/analysis"' in page.text and 'href="#/remotes"' in page.text
    assert 'href="#/slots"' not in page.text and "槽位" not in page.text
    assert "slot-installer.install" not in script.text and "slot-installer.uninstall" not in script.text
    for label in ("总览", "根", "命令", "模块", "算子", "算子库", "资产", "画布", "胶囊", "回执", "计算位置"):
        assert label in page.text


def test_execute_version_command(env):
    _, _, client = env
    response = client.post(
        "/api/execute",
        headers=_owner_headers(client),
        json={"command": "version.version", "args": {}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["exit_code"] == 0
    product = body["result"]
    assert product["product"] == "1.0.0"
    assert product["data_schema"] == "data/1" and isinstance(product["build"], int)
    assert "protocols" not in product


def test_status_is_anonymous_but_restricted(env):
    root, _, client = env
    body = client.get("/api/status")
    assert body.status_code == 200
    document = body.json()
    assert document["schema"] == "status/1"
    assert document["authenticated"] is False
    assert document["root_id"] is None  # identity is owner-only

def test_plan_upload_stores_inside_the_account_workspace(env):
    root, _, client = env
    body = {"document": {"schema": "graph/1", "graph_id": "demo"}}
    anonymous = client.post("/api/plans", json=body)
    assert anonymous.status_code == 401

    headers = _owner_headers(client)
    document = {"schema": "graph/1", "graph_id": "demo", "nodes": [], "edges": []}
    response = client.post(
        "/api/plans", headers=headers, json={"document": document, "name": "demo.json"}
    )
    assert response.status_code == 201, response.text
    stored = response.json()
    assert stored["schema"] == "plan/1"
    assert stored["name"] == "demo.json"
    workspace = str(root / "data" / "workspaces" / "owner" / "plans").replace("\\", "/")
    assert stored["path"].replace("\\", "/").startswith(workspace + "/")
    path = Path(stored["path"])
    assert path.is_file()
    assert json.loads(path.read_text(encoding="utf-8"))["graph_id"] == "demo"

    duplicate = client.post(
        "/api/plans", headers=headers, json={"document": document, "name": "demo.json"}
    )
    assert duplicate.status_code == 409


def test_plan_upload_rejects_traversal_names(env):
    _, _, client = env
    headers = _owner_headers(client)
    for name in ("../escape.json", "a/b.json", "with space.json", ""):
        response = client.post(
            "/api/plans",
            headers=headers,
            json={"document": {"schema": "graph/1"}, "name": name},
        )
        assert response.status_code == 400, (name, response.text)


def test_graph_show_reports_unknown_graphs_without_writing(env):
    root, _, client = env
    headers = _owner_headers(client)
    response = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "graph.show", "args": {"graph_id": "missing"}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "graph_not_found"
    assert not (root / "data" / "graphs").exists() or not any(
        (root / "data" / "graphs").iterdir()
    )

@pytest.mark.parametrize("command", [
    "capsule.build", "capsule.remove", "capsule.verify", "capsule.import", "capsule.export",
    "run.run", "run.resume", "run.cancel", "remote.run", "graph.save", "graph.delete", "env.resolve",
])
def test_retired_writes_leave_no_task_or_capsule(env, command):
    root, _, client = env
    headers = _owner_headers(client)
    for endpoint, status, code in (("execute", 404, "unknown_command"), ("tasks", 400, "invalid_argument")):
        reply = client.post("/api/" + endpoint, headers=headers, json={"command": command, "args": {}})
        assert reply.status_code == status and reply.json()["error"]["code"] == code
    assert not client.get("/api/tasks", headers=headers).json()["tasks"]
    empty = client.post("/api/execute", headers=headers, json={"command": "capsule.list", "args": {}}).json()
    assert empty["ok"] and empty["result"]["count"] == 0
    assert not list((root / "data").glob("runs/*/run.json"))


def test_capsule_detail_accepts_native_creator_identity(env):
    root, accounts, client = env
    accounts.create("other-agent", "agent", password="other-pass-1")
    from operon.capsules import build as capsule_build
    from legacy_graph_fixture import seed_graph
    from test_capsules_v0 import graph_document, resolver

    data = root / "data"
    saved = seed_graph(data, graph_document(), created_by="viewer")
    assert saved.get("graph_id") == "demo"

    from operon.root_remote import RemoteAdapter
    root_id = RemoteAdapter(root, data).local_root_id()
    foreign = capsule_build.build_capsule(
        data, "demo", created_by={"account": "viewer", "root_id": "root:elsewhere"}, resolver=resolver,
    )["capsule_id"]
    native = capsule_build.build_capsule(
        data,
        "demo",
        created_by={"account": "viewer", "root_id": root_id},
        resolver=resolver,
    )["capsule_id"]
    legacy = capsule_build.build_capsule(
        data, "demo", created_by="viewer", resolver=resolver
    )["capsule_id"]
    assert native != legacy

    viewer = _owner_headers(client, username="viewer", password="viewer-pass-1")
    other = _owner_headers(
        client, username="other-agent", password="other-pass-1"
    )
    owner = _owner_headers(client)

    def listed_ids(headers):
        listed = client.post(
            "/api/execute",
            headers=headers,
            json={"command": "capsule.list", "args": {}},
        ).json()
        assert listed["ok"] is True, listed
        return {row.get("capsule_id") for row in listed["result"]["capsules"]}

    assert foreign not in listed_ids(viewer)
    assert client.get(f"/api/capsules/{foreign}", headers=viewer).status_code == 404
    assert client.get(f"/api/capsules/{foreign}", headers=owner).status_code == 200
    for capsule_id in (native, legacy):
        assert capsule_id in listed_ids(viewer)
        assert capsule_id not in listed_ids(other)
        assert capsule_id in listed_ids(owner)

        detail = client.get(f"/api/capsules/{capsule_id}", headers=viewer)
        assert detail.status_code == 200, detail.text
        assert detail.json()["capsule"]["capsule_id"] == capsule_id
        assert client.get(f"/api/capsules/{capsule_id}", headers=owner).status_code == 200
        assert client.get(f"/api/capsules/{capsule_id}", headers=other).status_code == 404

    native_document = client.get(f"/api/capsules/{native}", headers=viewer).json()
    assert native_document["capsule"]["created_by"] == {
        "account": "viewer",
        "root_id": root_id,
    }


def test_plan_upload_list_show_delete(env):
    root, _, client = env
    headers = _owner_headers(client)
    document = {"schema": "graph/1", "graph_id": "demo", "nodes": [], "edges": []}

    assert client.get("/api/plans").status_code == 401
    created = client.post(
        "/api/plans", headers=headers, json={"document": document, "name": "demo.json"}
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["schema"] == "plan/1"
    assert body["name"] == "demo.json"
    assert len(body["sha256"]) == 64
    assert body["account"] == "owner"

    listing = client.get("/api/plans", headers=headers).json()
    assert listing["schema"] == "plan/1"
    names = [row["name"] for row in listing["plans"]]
    assert names == ["demo.json"]

    shown = client.get("/api/plans/demo.json", headers=headers).json()
    assert shown["document"] == document
    assert shown["sha256"] == body["sha256"]

    missing = client.get("/api/plans/nope.json", headers=headers)
    assert missing.status_code == 404
    invalid = client.get("/api/plans/bad name", headers=headers)
    assert invalid.status_code in (400, 404, 422)

    assert client.delete("/api/plans/demo.json", headers=headers).status_code == 204
    assert client.get("/api/plans/demo.json", headers=headers).status_code == 404
    assert client.get("/api/plans", headers=headers).json()["plans"] == []


def test_operator_interpreter_cannot_be_installed_replaced_or_selected(env):
    root, _, client = env
    headers = _owner_headers(client)
    ids = {item["id"] for item in client.get("/api/catalog", headers=headers).json()["commands"]}
    assert not any(item.startswith("slot") for item in ids)
    for command in ("slot-build.build", "slot-installer.install", "slot-installer.uninstall", "slot-installer.list"):
        for url, status, code in (("/api/execute", 404, "unknown_command"), ("/api/tasks", 400, "invalid_argument")):
            response = client.post(url, headers=headers, json={"command": command, "args": {}})
            assert response.status_code == status and response.json()["error"]["code"] == code
    for suffix in ("opslot", "OPSLOT"):
        response = client.post("/api/packages/stage?name=test." + suffix, headers=headers, content=b"test")
        assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_argument"
    assert not (root / "data/package-uploads").exists()


def test_account_list_and_mcp_token_lifecycle(env):
    root, _, client = env
    headers = _owner_headers(client)

    accounts = client.post(
        "/api/execute", headers=headers, json={"command": "account.list", "args": {}}
    ).json()
    assert accounts["ok"] is True, accounts
    names = [row["username"] for row in accounts["result"]["accounts"]]
    assert "owner" in names and "viewer" in names

    issued = client.post(
        "/api/execute",
        headers=headers,
        json={
            "command": "mcp-token.issue",
            "args": {"account": "viewer", "scope": "*", "expires": "7d"},
        },
    ).json()
    assert issued["ok"] is True, issued
    assert issued["result"]["account"] == "viewer"
    assert issued["result"]["key"]
    key_id = issued["result"]["key_id"]

    listing = client.post(
        "/api/execute", headers=headers, json={"command": "mcp-token.list", "args": {}}
    ).json()
    assert [row["key_id"] for row in listing["result"]["keys"]] == [key_id]

    revoked = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "mcp-token.revoke", "args": {"key_id": key_id}},
    ).json()
    assert revoked["ok"] is True, revoked
    after = client.post(
        "/api/execute", headers=headers, json={"command": "mcp-token.list", "args": {}}
    ).json()
    assert after["result"]["keys"] == []  # revoked keys are hidden unless --all
    with_revoked = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "mcp-token.list", "args": {"all": True}},
    ).json()
    assert with_revoked["result"]["keys"][0]["revoked"] is True


def test_root_status_and_audit_through_execute(env):
    root, _, client = env
    headers = _owner_headers(client)

    status = client.post(
        "/api/execute", headers=headers, json={"command": "root.status", "args": {}}
    ).json()
    assert status["ok"] is True, status
    assert status["result"]["version"] == "1.0.0"

    audit = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "root.audit", "args": {"limit": 5, "verify": True}},
    ).json()
    assert audit["ok"] is True, audit
    document = audit["result"]
    assert isinstance(document["entries"], list)
    assert document["total"] >= 0
    verified = document.get("verified")
    assert isinstance(verified, dict) and verified["ok"] is True


def test_module_pages_endpoint(env):
    root, _, client = env
    headers = _owner_headers(client)
    assert client.post("/api/execute", json={"command": "module.pages"}).status_code == 401

    response = client.post(
        "/api/execute", headers=headers, json={"command": "module.pages"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True, body.get("error")
    result = body["result"]
    assert result["schema"] == "ui-pages/1"
    pages = result["pages"]
    titles = {
        item["page"]["page"]["title"]
        for item in pages
        if item.get("page")
    }
    assert {"Historical graphs", "Capsules", "Libraries"} <= titles
    assert "Slots" not in titles
    graph = next(item for item in pages if item["module"] == "graph")
    assert graph["page"]["schema"] == "ui/1"
    assert "graph.list" in graph["commands"]
    assert "graph.show" in graph["commands"]
    assert not {"graph.save", "graph.delete"}.intersection(graph["commands"])

    shell = client.get("/")
    assert "Modules" in shell.text


def test_elevated_tickets_and_account_create_ticket(env):
    root, accounts, client = env
    headers = _owner_headers(client)

    assert client.post("/api/elevated", json={"password": "x", "purpose": "library-installer.install"}).status_code == 401
    denied = client.post(
        "/api/elevated", headers=headers, json={"password": "wrong", "purpose": "library-installer.install"}
    )
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] == "invalid_credentials"

    issued = client.post(
        "/api/elevated", headers=headers, json={"password": "owner-pass-1", "purpose": "library-installer.install"}
    )
    assert issued.status_code == 200, issued.text
    body = issued.json()
    assert body["schema"] == "ticket/1"
    assert body["ticket"].startswith("elv.")
    assert body["purpose"] == "library-installer.install"
    assert body["expires_at"]

    denied = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.create", "args": {"name": "eve", "role": "agent"}},
    ).json()
    assert denied["ok"] is False
    assert denied["exit_code"] == 3
    assert denied["error"]["code"] == "ticket_required"
    assert not any(row.get("username") == "eve" for row in accounts.list())

    wrong_purpose = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.create", "args": {"name": "eve", "role": "agent"}, "ticket": body["ticket"]},
    ).json()
    assert wrong_purpose["ok"] is False
    assert not any(row.get("username") == "eve" for row in accounts.list())

    create_ticket = accounts.issue_elevated("owner", "account.create")["token"]
    created = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.create", "args": {"name": "eve", "role": "agent"}, "ticket": create_ticket},
    ).json()
    assert created["ok"] is True, created
    assert any(row.get("username") == "eve" for row in accounts.list())
    assert "one-time password for 'eve':" in created["console"]["stderr"]

    viewer = _owner_headers(client, username="viewer", password="viewer-pass-1")
    refused = client.post(
        "/api/execute",
        headers=viewer,
        json={"command": "account.create", "args": {"name": "mallory", "role": "agent"}},
    )
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "permission_denied"


def test_trial_downloads(env, tmp_path, monkeypatch):
    root, _, client = env
    releases = tmp_path / "releases"
    releases.mkdir()
    (releases / "operon-0.0.0-9-windows-x86_64.zip").write_bytes(b"windows-package")
    (releases / "operon-0.0.0-9-linux-x86_64.tar.gz").write_bytes(b"linux-package")
    (releases / "operon-0.0.0-9-windows-x64-setup.exe").write_bytes(b"windows-exe")
    monkeypatch.setenv("OPERON_RELEASES_DIR", str(releases))

    listing = client.get("/api/downloads").json()
    assert listing["schema"] == "downloads/1"
    names = {row["name"] for row in listing["files"]}
    assert names == {
        "operon-0.0.0-9-windows-x86_64.zip",
        "operon-0.0.0-9-linux-x86_64.tar.gz",
        "operon-0.0.0-9-windows-x64-setup.exe",
    }
    platforms = {row["platform"] for row in listing["files"]}
    assert platforms == {"windows", "linux"}

    page = client.get("/downloads")
    assert page.status_code == 200
    assert "operon-0.0.0-9-windows-x86_64.zip" in page.text

    exe = client.get("/downloads/operon-0.0.0-9-windows-x64-setup.exe")
    assert exe.status_code == 200
    assert exe.content == b"windows-exe"

    payload = client.get("/downloads/operon-0.0.0-9-windows-x86_64.zip")
    assert payload.status_code == 200
    assert payload.content == b"windows-package"
    assert client.get("/downloads/missing.zip").status_code >= 400
    assert client.get("/downloads/..%2Fsecret").status_code >= 400


def test_portable_downloads_list_each_available_cpu_and_stream_the_indexed_bytes(tmp_path, monkeypatch, inputs):
    import hashlib
    from operon.serve import create_gateway

    monkeypatch.delenv("OPERON_RELEASES_DIR", raising=False)
    releases = tmp_path / "解压版"
    releases.mkdir()
    names = {
        "operon-1.0.0-portable-windows-x86_64.zip": "windows",
        "operon-1.0.0-portable-linux-x86_64.tar.gz": "linux",
    }
    unpublished = {
        "operon-1.0.0-portable-macos-x86_64.tar.gz",
        "operon-1.0.0-portable-macos-arm64.tar.gz",
        "operon-1.0.0-34-MacOS-arm64.zip",
        "operon-1.0.0-macos-x86_64.tgz",
    }
    names[WHEEL.name] = "any"
    names["operon_studio-1.1.0-py3-none-any.whl"] = "any"
    for name in names.keys() | unpublished:
        (releases / name).write_bytes((inputs / WHEEL).read_bytes() if name == WHEEL.name else name.encode("ascii"))
    (releases / "operon-0.0.0-99-windows-x86_64.zip").write_bytes(b"old")
    (releases / "unrelated.zip").write_bytes(b"other")
    with TestClient(create_gateway(tmp_path / "one", releases_dir=releases)) as first:
        rows = first.get("/api/downloads").raise_for_status().json()["files"]
        assert {row["name"]: row["platform"] for row in rows} == names
        for lang in ("zh", "en"):
            html = first.get("/downloads?lang=" + lang).raise_for_status().text
            assert "macos" not in html.lower()
            for name in names:
                assert f'href="/downloads/{name}"' in html
        for name in unpublished:
            assert first.get("/downloads/" + name).status_code == 404
        for row in rows:
            name = row["name"]
            response = first.get("/downloads/" + name).raise_for_status()
            assert response.content == (releases / name).read_bytes()
            assert row["bytes"] == len(response.content)
            assert row["sha256"] == hashlib.sha256(response.content).hexdigest()
        assert first.get("/downloads/unrelated.zip").status_code == 404


def test_numbered_setup_and_independent_cpu_builds_do_not_hide_portable_archives(tmp_path):
    from operon.serve import create_gateway

    directory = tmp_path / "releases"
    directory.mkdir()
    expected = {
        "operon-1.0.0-34-windows-x64-setup.exe",
        "operon-1.0.0-33-windows-x86_64.zip",
        "operon-1.0.0-portable-windows-x86_64.zip",
        "operon-1.0.0-portable-linux-x86_64.tar.gz",
        "operon-1.0.1-portable-linux-arm64.tar.gz",
    }
    unpublished = {
        "operon-1.0.0-portable-macos-x86_64.tar.gz",
        "operon-1.0.1-portable-macos-arm64.tar.gz",
        "operon-1.0.0-portable-macos-arm64.tar.gz",
    }
    older = {
        "operon-1.0.0-9-windows-x64-setup.exe",
        "operon-1.0.0-9-windows-x86_64.zip",
        "operon-1.0.0-portable-linux-arm64.tar.gz",
    }
    for name in expected | older | unpublished:
        (directory / name).write_bytes(b"package")
    with TestClient(create_gateway(tmp_path / "root", releases_dir=directory)) as web:
        rows = web.get("/api/downloads").raise_for_status().json()["files"]
        assert {row["name"] for row in rows} == expected
        for name in unpublished:
            assert web.get("/downloads/" + name).status_code == 404
        for language, writable in (("zh", "可写"), ("en", "writable")):
            html = web.get("/downloads?lang=" + language).raise_for_status().text
            for name in expected:
                row, = [item for item in html.split("<li>")[1:] if f'href="/downloads/{name}"' in item]
                row = row.split("</li>")[0]
                windows = name.endswith("-portable-windows-x86_64.zip")
                linux = name.endswith("-portable-linux-x86_64.tar.gz")
                assert (writable in row) == (windows or linux)
                for tool in ("studio", "operon", "tables"):
                    assert (f".\\{tool}.cmd" in row) == windows
                    assert (f"./{tool}" in row) == linux
            assert "Python 3.12+" in html
        (directory / "operon-1.0.0-portable-windows-x86_64.zip").unlink()
        assert "studio.cmd" not in web.get("/downloads").raise_for_status().text


def test_downloads_reject_links_and_non_packages(tmp_path):
    from operon.serve import create_gateway

    directory = tmp_path / "releases"
    directory.mkdir()
    outside = tmp_path / "outside.zip"
    outside.write_bytes(b"outside")
    link = directory / "operon-1.0.0-portable-windows-x86_64.zip"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"Creating a file symlink requires OS support or permission ({exc.errno})")
    with TestClient(create_gateway(tmp_path / "root", releases_dir=directory)) as web:
        assert not web.get("/api/downloads").raise_for_status().json()["files"]
        assert web.get("/downloads/" + link.name).status_code == 404


def test_download_directories_belong_to_a_single_gateway(tmp_path, monkeypatch):
    from operon.serve import create_gateway

    monkeypatch.delenv("OPERON_RELEASES_DIR", raising=False)
    name = "operon-1.0.0-34-linux-x86_64.tar.gz"
    apps = []
    for index in ("first", "second"):
        directory = tmp_path / index
        directory.mkdir()
        (directory / name).write_bytes(index.encode())
        (directory / name.replace("-34-", "-9-")).write_bytes(b"old")
        apps.append(create_gateway(tmp_path / ("root-" + index), releases_dir=directory))
    for app, index in zip(apps, ("first", "second")):
        with TestClient(app) as client:
            rows = client.get("/api/downloads").raise_for_status().json()["files"]
            assert [(row["name"], row["build"]) for row in rows] == [(name, 34)]
            assert client.get("/downloads/" + name).content == index.encode()
    with TestClient(create_gateway(tmp_path / "third")) as other:
        assert not other.get("/api/downloads").raise_for_status().json()["files"]
        assert other.get("/downloads/" + name).status_code == 404


def test_studio_shell_ids_are_defined() -> None:
    import re

    studio = Path(__file__).resolve().parent.parent / "src" / "web" / "v0" / "studio"
    html = (studio / "index.html").read_text(encoding="utf-8")
    js = (studio / "app.js").read_text(encoding="utf-8")
    ids = set(re.findall(r'\$\("#([A-Za-z0-9_-]+)"\)', js))
    defined = set(re.findall(r'id="([A-Za-z0-9_-]+)"', html + js))
    template = js.split("function retentionControl(prefix) {", 1)[1].split("\n}", 1)[0]
    for prefix in re.findall(r'retentionControl\("([A-Za-z0-9_-]+)"\)', js):
        defined.update(re.findall(r'id="([A-Za-z0-9_-]+)"', template.replace("${prefix}", prefix)))
    missing = sorted(ids - defined)
    assert not missing, f"app.js references undefined element ids: {missing}"


def test_remote_page_has_tree_with_account_level_controls() -> None:
    studio = Path(__file__).resolve().parent.parent / "src" / "web" / "v0" / "studio"
    html = (studio / "index.html").read_text(encoding="utf-8")
    js = (studio / "app.js").read_text(encoding="utf-8")
    assert '<div id="remote-rows" class="remote-tree"' in html
    assert '<tbody id="remote-rows"' not in html
    for token in (
        "remote-account",
        "data-remote-account",
        "data-remote-use",
        "data-remote-login",
        ".remote-tree",
    ):
        assert token in js or token in (studio / "style.css").read_text(encoding="utf-8")
