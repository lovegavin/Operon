"""v0 HTTP API (``src/web/v0``) : one command bridge, no parallel logic."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from operonsi.accounts import Accounts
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
    assert body["product"]["version"] == "1.1.1"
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


def test_catalog_personal_and_management_permissions(env):
    from operonsi import command_catalog
    from operonsi.authorization import role_allows

    _, accounts, client = env
    accounts.create("admin", "admin", password="admin-pass-1")
    spec = command_catalog.load_catalog()
    roles = {}
    for role, name in (("owner", "owner"), ("admin", "admin"), ("agent", "viewer")):
        headers = _owner_headers(client, username=name, password=f"{name}-pass-1")
        reply = client.get("/api/catalog", headers=headers)
        assert reply.status_code == 200
        commands = reply.json()["commands"]
        ids = {c["id"] for c in commands}
        roles[role] = ids
        assert len(commands) == len(ids)
        assert ids == {c.id for c in spec.commands if role_allows({"role": role, "status": "active"}, c.roles)}
        for item in commands:
            assert {"id", "family", "verb", "kind", "summary", "args", "roles", "mutates",
                    "requires_receipt", "ticket", "to_ui"} <= item.keys()
        assert {"root.status", "mailbox.put", "analysis.run", "analysis.verify-assets",
                "analysis.draft", "analysis.check", "analysis.export-capsule", "analysis.inspect-capsule",
                "analysis.import-capsule", "analysis.compare", "analysis.delegate", "analysis.collect",
                "analysis.request-assets", "analysis.request-plan", "analysis.cancel-remote",
                "analysis.submit", "analysis.status", "analysis.jobs", "analysis.cancel",
                "analysis.assets", "analysis.preview", "analysis.review", "analysis.export", "analysis.save",
                "remote.login", "remote.logout", "remote.use", "remote.check", "remote.add", "remote.connect",
                "remote.remove", "mcp-token.issue", "mcp-token.list", "mcp-token.revoke"} <= ids
        assert not {"analysis.group", "account.create", "account.disable", "account.enable",
                    "account.grant-compute", "account.revoke-compute", "account.set-compute-limits",
                    "root.audit", "root.gc"} & ids
        by_id = {c["id"]: c for c in commands}
        for key in ("analysis.export-graph", "analysis.import-graph", "analysis.show", "analysis.trace",
                    "analysis.verify-assets"):
            item = by_id[key]
            assert item["kind"] == "query" and not item["mutates"] and not item["requires_receipt"]
        submit = by_id["analysis.request-plan"]
        assert submit["mutates"] and submit["requires_receipt"] and submit["ticket"] == "none"

    management = {"analysis.asset-requests", "analysis.save-asset-request", "analysis.link", "analysis.stage-file",
                  "account.delete", "account.reset", "root.update", "asset.add", "asset.remove",
                  "library-installer.deploy-assets", "library-installer.fetch-assets",
                  "library-installer.install", "library-installer.uninstall"}
    assert not roles["agent"] & (management | {"root.uninstall", "elevated.issue"})
    assert roles["admin"] == roles["agent"] | management | {"account.recover", "elevated.issue"}
    assert roles["owner"] == roles["admin"] | {"root.uninstall"}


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
        "/api/execute", headers=headers,
        json={"command": "graph.show", "args": {"graph_id": "demo", "revision": "soon"}}
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "invalid_argument"


def test_compute_approval_is_unavailable_locally_and_remotely(env):
    _, accounts, client = env
    headers = _owner_headers(client)
    before = accounts.list(only="viewer")
    for target in ("local", "other"):
        for command in ("account.compute-usage", "account.grant-compute", "account.revoke-compute", "account.set-compute-limits"):
            approval = client.post("/api/elevated", headers=headers, json={
                "purpose": command + ":viewer", "password": "owner-pass-1", "target": target,
            })
            assert approval.status_code == 403
            assert approval.json()["error"]["code"] == "permission_denied"
            assert "ticket" not in approval.json()
            response = client.post("/api/execute", headers=headers, json={
                "command": command, "args": {"name": "viewer"}, "target": target,
            })
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "unknown_command"
    assert accounts.list(only="viewer") == before
    assert not client.get("/api/receipts", headers=headers).json()["items"]


def test_account_commands_require_one_shot_ticket(env):
    _, accounts, client = env
    headers = _owner_headers(client)
    viewer = _owner_headers(client, username="viewer", password="viewer-pass-1")

    def execute(command, **options):
        return client.post("/api/execute", headers=headers, json={
            "command": command, "args": {"name": "viewer"}, **options,
        }).json()

    for command in ("account.reset", "account.delete"):
        denied = execute(command)
        assert denied["ok"] is False and denied["exit_code"] == 3
        assert denied["error"]["code"] == "ticket_required" and denied["receipt_id"] is None
        assert accounts.list(only="viewer")[0]["status"] == "active"
        ticket = accounts.issue_elevated("owner", command)["token"]
        done = execute(command, ticket=ticket)
        assert done["ok"] is True
        assert done["receipt_id"].startswith("rcp1_")
        assert execute(command, ticket=ticket)["error"]["code"] == "ticket_consumed"
        if command == "account.reset":
            assert done["result"]["password_created"] is True
            assert client.get("/api/catalog", headers=viewer).status_code == 401
        else:
            assert "viewer" not in {a["username"] for a in accounts.list()}


def test_receipts_list_detail_and_console(env):
    _, accounts, client = env
    headers = _owner_headers(client)
    ticket = accounts.issue_elevated("owner", "account.reset")["token"]
    done = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.reset", "args": {"name": "viewer"}, "ticket": ticket},
    ).json()
    receipt_id = done["receipt_id"]

    listing = client.get("/api/receipts", headers=headers)
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert items and items[0]["receipt_id"] == receipt_id
    assert items[0]["command"] == "account.reset"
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
    ticket = accounts.issue_elevated("owner", "account.reset")["token"]
    client.post(
        "/api/execute",
        headers=headers,
        json={"command": "account.reset", "args": {"name": "viewer"}, "ticket": ticket},
    )
    matching = client.get("/api/receipts?family=account", headers=headers)
    assert matching.status_code == 200
    assert matching.json()["items"]
    empty = client.get("/api/receipts?family=slot", headers=headers)
    assert empty.status_code == 200 and not empty.json()["items"]


def test_delegated_receipt_visible_only_to_logical_owner(env):
    root, accounts, client = env
    accounts.create("admin2", "admin", password="admin2-pass-1")
    accounts.create("alice", "agent", password="alice-pass-1")
    accounts.create("bob", "agent", password="bob-pass-1")
    from operonsi.receipts import ReceiptStore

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
    listing = client.get("/api/receipts", headers=alice)
    assert listing.status_code == 200, listing.text
    rows = {item["receipt_id"]: item for item in listing.json()["items"]}
    assert receipt_id in rows
    assert rows[receipt_id]["owner"] == "alice"
    assert rows[receipt_id]["account"] == "admin"
    detail = client.get(f"/api/receipts/{receipt_id}", headers=alice)
    assert detail.status_code == 200, detail.text
    assert detail.json()["owner"] == "alice"
    assert detail.json()["executor"]["account"] == "admin"
    console_response = client.get(f"/api/receipts/{receipt_id}/console", headers=alice)
    assert console_response.status_code == 200, console_response.text
    assert "native delegation console" in console_response.json()["text"]
    for headers in (owner, second_admin, bob):
        listing = client.get("/api/receipts", headers=headers)
        assert listing.status_code == 200
        assert receipt_id not in {row["receipt_id"] for row in listing.json()["items"]}
        assert client.get(f"/api/receipts/{receipt_id}", headers=headers).status_code == 404
        assert client.get(f"/api/receipts/{receipt_id}/console", headers=headers).status_code == 404


def test_receipt_list_orders_native_receipt_without_created_at(env):
    """New delegated/native receipts have started_at, not legacy created_at."""
    from operonsi.receipts import ReceiptStore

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
    from operonsi.libraries.installer import install_library
    from scripts.build_association_library import LIBRARY, build

    install_library(root / "data", build(tmp_path / "valid-library"))
    return LIBRARY["name"]


def test_status_counts_only_valid_installed_libraries(env, tmp_path):
    root, _, client = env
    name = _install_valid_library(root, tmp_path)
    libraries = root / "data" / "libraries"
    (libraries / "README.txt").write_text("not an installed library", encoding="utf-8")
    (libraries / "orphan" / "9.9.9").mkdir(parents=True)
    (libraries / name / "0.9.0").mkdir()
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
    assert body["product"]["version"] == "1.1.1"
    assert set(body["counts"]) == {"accounts", "libraries", "receipts", "runs"}
    assert body["counts"]["accounts"] >= 2


def test_shell_is_served_and_uses_the_v0_api(env):
    _, _, client = env
    page = client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "OperonSI" in page.text
    script = client.get("/app.js")
    assert script.status_code == 200
    assert "/api/execute" in script.text
    assert "/api/auth/login" in script.text
    assert "/api/plans" in script.text
    for marker in ("operators", "graphs", "operator.list", "analysis.show", "analysis.save", "analysis.build",
                   "loadAccounts", "loadTokens", "loadRootAudit", "token-show-revoked"):
        assert marker in script.text
    assert 'href="#/analysis"' not in page.text and 'href="#/canvas"' in page.text
    for name in ("remotes", "profile", "preferences", "accounts", "update"):
        assert f'id="menu-{name}" href="#/{name}" role="menuitem"' in page.text
    assert 'id="asset-plan-request"' in page.text and 'id="asset-requests-refresh"' in page.text
    assert "analysis.request-plan" in script.text and 'data-asset-plan-action="request"' in script.text
    assert 'href="#/slots"' not in page.text and "槽位" not in page.text
    assert "slot-installer.install" not in script.text and "slot-installer.uninstall" not in script.text
    for label in ("总览", "根", "命令", "模块", "算子", "算子库", "资产", "画布", "胶囊", "回执", "Execution locations"):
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
    assert product["product"] == "1.1.1"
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


def test_capsule_detail_is_retired_and_history_is_bound_to_stable_names(tmp_path):
    root = tmp_path
    accounts, client = _accounts(root), _client(root)
    accounts.mint_bootstrap_token()
    first = accounts.bootstrap("owner")
    accounts.change_password("owner", first["password"], "Owner-Test-12345")
    accounts.create("viewer", password="Viewer-Test-12345")
    accounts.create("other-agent", password="Other-Test-12345")
    from operonsi.capsules import build as capsule_build
    from legacy_graph_fixture import seed_graph
    from test_capsules_v0 import graph_document, resolver

    data = root / "data"
    saved = seed_graph(data, graph_document(), created_by="viewer")
    assert saved.get("graph_id") == "demo"

    from operonsi.root_remote import RemoteAdapter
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

    viewer = _owner_headers(client, username="viewer", password="Viewer-Test-12345")
    other = _owner_headers(client, username="other-agent", password="Other-Test-12345")
    owner = _owner_headers(client, password="Owner-Test-12345")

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
    assert foreign not in listed_ids(owner)
    assert client.get(f"/api/capsules/{foreign}", headers=owner).status_code == 404
    for capsule_id in (native, legacy):
        assert capsule_id in listed_ids(viewer)
        assert capsule_id not in listed_ids(other)
        assert capsule_id not in listed_ids(owner)

        assert client.get(f"/api/capsules/{capsule_id}", headers=viewer).status_code == 404
        assert client.get(f"/api/capsules/{capsule_id}", headers=owner).status_code == 404
        assert client.get(f"/api/capsules/{capsule_id}", headers=other).status_code == 404

    from operonsi.root_inventory import _capsule_rows

    def visible():
        return {row["capsule_id"] for row in _capsule_rows(data, account="viewer", role="user", root_id=root_id)}

    documents = {p: p.read_bytes() for p in (data / "capsules").glob("*.json")}
    assert documents and {native, legacy} == visible()
    accounts.delete("viewer")
    accounts.create("viewer", password="Another-Test-12345")
    successor = _owner_headers(client, username="viewer", password="Another-Test-12345")
    assert not listed_ids(successor) and not visible()
    assert client.get(f"/api/capsules/{native}", headers=successor).status_code == 404
    assert documents == {p: p.read_bytes() for p in (data / "capsules").glob("*.json")}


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
    _, store, client = env
    store.create("admin", "admin", password="admin-pass-1")
    headers = _owner_headers(client)

    accounts = client.post(
        "/api/execute", headers=headers, json={"command": "account.list", "args": {}}
    ).json()
    assert accounts["ok"] is True, accounts
    by_name = {a["username"]: a for a in accounts["result"]["accounts"]}
    assert set(by_name) == {"owner", "viewer"}
    assert set(by_name["viewer"]) == {"username", "role", "status", "created_at"}

    def issue(name):
        return client.post("/api/execute", headers=headers, json={
            "command": "mcp-token.issue", "args": {"account": name, "scope": "@all", "expires": "7d"},
        }).json()

    rejected = issue("viewer")
    assert rejected["ok"] is False and rejected["error"]["code"] == "forbidden"
    assert not store.list_mcp_keys("viewer")
    issued = issue("owner")
    assert issued["ok"] is True
    assert issued["result"]["account"] == "owner" and issued["result"]["scope"] == "@all"
    assert issued["result"]["key"]
    key_id = issued["result"]["key_id"]

    viewer = _owner_headers(client, username="viewer", password="viewer-pass-1")
    for actor, expected in ((headers, [key_id]), (viewer, [])):
        listing = client.post(
            "/api/execute", headers=actor, json={"command": "mcp-token.list", "args": {}}
        ).json()
        assert [row["key_id"] for row in listing["result"]["keys"]] == expected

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
    assert status["result"]["version"] == "1.1.1"

    audit = client.post(
        "/api/execute",
        headers=headers,
        json={"command": "root.audit", "args": {"limit": 5, "verify": True}},
    ).json()
    assert audit["error"]["code"] == "permission_denied"
    assert not audit.get("result") and not audit.get("receipt_id")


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


def test_elevated_tickets_and_account_reset_ticket(env):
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

    viewer = _owner_headers(client, username="viewer", password="viewer-pass-1")
    for name, args in (("account.create", {"name": "eve", "role": "agent"}),
                       ("account.disable", {"name": "viewer"})):
        blocked = client.post("/api/execute", headers=headers, json={
            "command": name, "args": args, "ticket": body["ticket"],
        })
        assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "permission_denied"
        assert {a["username"] for a in accounts.list()} == {"owner", "viewer"}

    reset = {"command": "account.reset", "args": {"name": "viewer"}}
    refused = client.post("/api/execute", headers=viewer, json=reset)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "permission_denied"
    wrong_purpose = client.post(
        "/api/execute", headers=headers, json={**reset, "ticket": body["ticket"]},
    ).json()
    assert wrong_purpose["ok"] is False
    assert wrong_purpose["error"]["code"] == "ticket_binding_mismatch"
    assert client.get("/api/catalog", headers=viewer).status_code == 200

    confirmed = client.post(
        "/api/elevated", headers=headers, json={"password": "owner-pass-1", "purpose": "account.reset"}
    )
    assert confirmed.status_code == 200
    done = client.post(
        "/api/execute", headers=headers, json={**reset, "ticket": confirmed.json()["ticket"]},
    ).json()
    assert done["ok"] is True
    assert "one-time password for 'viewer':" in done["console"]["stderr"]
    assert client.get("/api/catalog", headers=viewer).status_code == 401


def test_trial_downloads(env, tmp_path, monkeypatch):
    root, _, client = env
    releases = tmp_path / "releases"
    releases.mkdir()
    (releases / "operonsi-0.0.0-9-windows-x86_64.zip").write_bytes(b"windows-package")
    (releases / "operonsi-0.0.0-9-linux-x86_64.tar.gz").write_bytes(b"linux-package")
    (releases / "operonsi-0.0.0-9-windows-x64-setup.exe").write_bytes(b"windows-exe")
    monkeypatch.setenv("OPERONSI_RELEASES_DIR", str(releases))

    listing = client.get("/api/downloads").json()
    assert listing["schema"] == "downloads/1"
    names = {row["name"] for row in listing["files"]}
    assert names == {
        "operonsi-0.0.0-9-windows-x86_64.zip",
        "operonsi-0.0.0-9-linux-x86_64.tar.gz",
        "operonsi-0.0.0-9-windows-x64-setup.exe",
    }
    platforms = {row["platform"] for row in listing["files"]}
    assert platforms == {"windows", "linux"}

    page = client.get("/downloads")
    assert page.status_code == 200
    assert "operonsi-0.0.0-9-windows-x86_64.zip" in page.text

    exe = client.get("/downloads/operonsi-0.0.0-9-windows-x64-setup.exe")
    assert exe.status_code == 200
    assert exe.content == b"windows-exe"

    payload = client.get("/downloads/operonsi-0.0.0-9-windows-x86_64.zip")
    assert payload.status_code == 200
    assert payload.content == b"windows-package"
    assert client.get("/downloads/missing.zip").status_code >= 400
    assert client.get("/downloads/..%2Fsecret").status_code >= 400


def test_portable_downloads_list_each_available_cpu_and_stream_the_indexed_bytes(tmp_path, monkeypatch, inputs):
    import hashlib
    from operonsi.serve import create_gateway

    monkeypatch.delenv("OPERONSI_RELEASES_DIR", raising=False)
    releases = tmp_path / "解压版"
    releases.mkdir()
    names = {
        "operonsi-1.0.0-portable-windows-x86_64.zip": "windows",
        "operonsi-1.0.0-portable-linux-x86_64.tar.gz": "linux",
    }
    unpublished = {
        "operonsi-1.0.0-portable-macos-x86_64.tar.gz",
        "operonsi-1.0.0-portable-macos-arm64.tar.gz",
        "operonsi-1.0.0-34-MacOS-arm64.zip",
        "operonsi-1.0.0-macos-x86_64.tgz",
    }
    unpublished.add(WHEEL.name)
    names["operonsi_studio-1.1.1-py3-none-any.whl"] = "any"
    for name in names.keys() | unpublished:
        (releases / name).write_bytes((inputs / WHEEL).read_bytes() if name == WHEEL.name else name.encode("ascii"))
    (releases / "operonsi-0.0.0-99-windows-x86_64.zip").write_bytes(b"old")
    (releases / "unrelated.zip").write_bytes(b"other")
    with TestClient(create_gateway(tmp_path / "one", releases_dir=releases)) as first:
        rows = first.get("/api/downloads").raise_for_status().json()["files"]
        assert {row["name"]: row["platform"] for row in rows} == names
        for lang in ("zh", "en"):
            html = first.get("/downloads?lang=" + lang).raise_for_status().text
            assert "macos" not in html.lower()
            assert WHEEL.name not in html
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
    from operonsi.serve import create_gateway

    directory = tmp_path / "releases"
    directory.mkdir()
    expected = {
        "operonsi-1.0.0-34-windows-x64-setup.exe",
        "operonsi-1.0.0-33-windows-x86_64.zip",
        "operonsi-1.0.0-portable-windows-x86_64.zip",
        "operonsi-1.0.0-portable-linux-x86_64.tar.gz",
        "operonsi-1.0.1-portable-linux-arm64.tar.gz",
    }
    unpublished = {
        "operonsi-1.0.0-portable-macos-x86_64.tar.gz",
        "operonsi-1.0.1-portable-macos-arm64.tar.gz",
        "operonsi-1.0.0-portable-macos-arm64.tar.gz",
    }
    older = {
        "operonsi-1.0.0-9-windows-x64-setup.exe",
        "operonsi-1.0.0-9-windows-x86_64.zip",
        "operonsi-1.0.0-portable-linux-arm64.tar.gz",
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
                assert writable not in row
                assert not any(link in row for link in ("./tables", ".\\tables.cmd", "Quickstart", "使用示例"))
            assert "Python 3.12+" in html
        (directory / "operonsi-1.0.0-portable-windows-x86_64.zip").unlink()
        assert "studio.cmd" not in web.get("/downloads").raise_for_status().text


def test_downloads_reject_links_and_non_packages(tmp_path):
    from operonsi.serve import create_gateway

    directory = tmp_path / "releases"
    directory.mkdir()
    outside = tmp_path / "outside.zip"
    outside.write_bytes(b"outside")
    link = directory / "operonsi-1.0.0-portable-windows-x86_64.zip"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"Creating a file symlink requires OS support or permission ({exc.errno})")
    with TestClient(create_gateway(tmp_path / "root", releases_dir=directory)) as web:
        assert not web.get("/api/downloads").raise_for_status().json()["files"]
        assert web.get("/downloads/" + link.name).status_code == 404


def test_download_directories_belong_to_a_single_gateway(tmp_path, monkeypatch):
    from operonsi.serve import create_gateway

    monkeypatch.delenv("OPERONSI_RELEASES_DIR", raising=False)
    name = "operonsi-1.0.0-34-linux-x86_64.tar.gz"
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
    defined.update(re.findall(r'\.id\s*=\s*"([A-Za-z0-9_-]+)"', js))
    template = js.split("function retentionControl(prefix) {", 1)[1].split("\n}", 1)[0]
    for prefix in re.findall(r'retentionControl\("([A-Za-z0-9_-]+)"\)', js):
        defined.update(re.findall(r'id="([A-Za-z0-9_-]+)"', template.replace("${prefix}", prefix)))
    defined.update(re.findall(r'serverFileControl\("([A-Za-z0-9_-]+)"\)', js))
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
