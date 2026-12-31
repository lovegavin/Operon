"""Account permissions under docs/protocol/identity.md and remote-connection.md."""

from __future__ import annotations

import contextlib
import io
import json
import sys

import pytest

from operonsi import action_mcp, command_catalog, mcp_server, root_cli, url_operations
from operonsi.accounts import Accounts
from operonsi.authorization import (
    ADMIN_ONLY,
    AuthorizationError,
    CODE_FORBIDDEN,
    CODE_PERMISSION_DENIED,
    action_capability,
    cli_capability,
    is_admin,
    is_owner,
    role_allows,
    plan_capability,
    require_admin,
)
from operonsi.mailbox import Mailbox
from operonsi.root_loop import RootLoop
from test_workspace_contract_review import active_gateway

GRAPH = {
    "graph_id": "g1",
    "nodes": [],
    "edges": [],
    "asset_plan": {},
}


class Result:
    def __init__(self, code, out, err):
        self.code = code
        self.out = out
        self.err = err


def invoke(root, argv, stdin_text=None):
    out = io.StringIO()
    err = io.StringIO()
    previous = sys.stdin
    if stdin_text is not None:
        sys.stdin = io.StringIO(stdin_text)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = root_cli.main(["--root", str(root)] + list(argv))
    finally:
        sys.stdin = previous
    return Result(code, out.getvalue(), err.getvalue())


def one_time_password(result):
    assert result.code == 0, result.err
    for line in result.out.splitlines():
        if line.startswith("One-time password:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError("no one-time password in " + result.out)


def make_root(tmp_path, users=(), *, with_admin=False):
    root = tmp_path / "root"
    token_file = root / "bootstrap.token"
    minted = invoke(root, ["account", "bootstrap-token", "--token-file", str(token_file)])
    assert minted.code == 0, minted.err
    admin_password = one_time_password(
        invoke(
            root,
            ["account", "bootstrap", "--user", "admin", "--token-file", str(token_file)],
        )
    )
    assert login(root, "admin", admin_password).code == 0
    passwords = {"admin": admin_password}
    accounts = Accounts(root / "data", root / "secrets")
    owner, = accounts.list(only="admin")
    assert owner["role"] == "admin" and owner["is_owner"]
    names = (*users, "curator") if with_admin else users
    for name in names:
        created = accounts.create(name)
        assert created["account"]["role"] == "user" and not created["account"]["is_owner"]
        passwords[name] = created["password"]
    if with_admin:
        accounts.set_role(owner, "curator", "admin")
    return root, passwords


def login(root, user, password):
    return invoke(
        root,
        ["login", "--user", user, "--password-stdin"],
        stdin_text=password + "\n",
    )


class Management:
    def __init__(self, client, actor, password):
        self.client = client
        self.password = password
        login = self.login(actor, password).raise_for_status().json()
        self.headers = {"Authorization": "Bearer " + login["token"]}

    def login(self, name, password):
        return self.client.post("/api/auth/login", json={"account": name, "password": password})

    def ticket(self, verb):
        response = self.client.post("/api/elevated", headers=self.headers,
                                    json={"password": self.password, "purpose": "account." + verb})
        return response.raise_for_status().json()["ticket"]

    def request(self, verb, *, ticket=None, **args):
        body = {"command": "account." + verb, "args": args}
        if ticket is not None:
            body["ticket"] = ticket
        return self.client.post("/api/execute", headers=self.headers, json=body)

    def execute(self, verb, **args):
        response = self.request(verb, ticket=self.ticket(verb), **args)
        assert response.status_code == 200 and response.json()["ok"]
        return response.json()["result"]


def target_identity(root, username):
    row, = Accounts(root / "data", root / "secrets").list(only=username)
    return {"name": username, "created_at": row["created_at"]}


def expect_denied(response, code):
    assert not response.is_success and response.json()["error"]["code"] == code
    assert not response.json().get("result")


def account_state(root):
    path = root / "data" / "accounts" / "accounts.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    return {
        name: {"role": item["role"], "status": item["status"]}
        for name, item in document["accounts"].items()
    }


def audit_entries(root):
    path = root / "data" / "audit" / "audit.jsonl"
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def submit(mailbox, module, plan_type, payload, actor, plan_id):
    return mailbox.submit(
        module, "1", plan_type, payload, actor=actor, plan_id=plan_id
    )


class FakeClient:
    """Minimal stand-in for the MCP adapter client."""

    def __init__(self, root=None, account=None, role=None, key=None):
        self.directory = root
        self.scopes = ["context", "edit", "run", "plugins"]
        self.http = None
        if root is not None:
            self.accounts = Accounts(root / "data", root / "secrets")
        if account is not None:
            self.account = account
        if role is not None:
            self.role = role
        if key is not None:
            self.mcp_key = key


class FakeServer:
    def __init__(self):
        self.tools = {}

    def add_tool(self, function, name=None, description=None):
        self.tools[name] = function


def mcp_client(root, name, *, scope="@results"):
    accounts = Accounts(root / "data", root / "secrets")
    return FakeClient(root=root, key=accounts.issue_mcp_key(name, scope=scope)["key"])


# -- capability vocabulary ----------------------------------------------------


def test_admin_only_vocabulary_is_consistent():
    assert "account.create" in ADMIN_ONLY
    assert "root.upgrade" in ADMIN_ONLY
    assert "library.install" in ADMIN_ONLY
    assert "log.purge" in ADMIN_ONLY

    assert cli_capability("account", "create") == "account.create"
    assert cli_capability("account", "list") is None
    assert cli_capability("root", "audit") is None
    assert plan_capability("root-upgrade") == "root.upgrade"
    assert cli_capability("root", "update") == "root.upgrade"
    assert plan_capability(None, "library-installer", "install") == "library.install"
    assert not any(action.startswith("slot.") for action in ADMIN_ONLY)
    assert plan_capability(None, "slot-installer", "install") is None
    assert plan_capability("graph", "graph", "save") is None
    assert action_capability("library.install") == "library.install"
    assert action_capability("library.list") is None
    assert cli_capability("remote", "add") is None
    assert cli_capability("remote", "remove") is None
    assert action_capability("remote.save") is None
    for value in (
        cli_capability("account", "create"),
        cli_capability("account", "reset"),
        cli_capability("account", "delete"),
        plan_capability("root-upgrade"),
        plan_capability("asset-publish"),
        action_capability("assets.plan_publish"),
    ):
        assert value in ADMIN_ONLY


@pytest.mark.parametrize("username,role,grant", [
    ("admin", "admin", True), ("curator", "admin", False), ("owner", "user", False),
    ("owner", "user", True), ("curator", "owner", True), ("owner", "agent", False),
])
def test_account_access_uses_live_role_and_grant_independently_of_username(username, role, grant):
    record = {"username": username, "role": role, "status": "active", "is_owner": grant}
    maintenance = role == "admin"
    owner = maintenance and grant
    assert is_admin(record) is maintenance
    assert is_owner(record) is owner
    catalog = command_catalog.load_catalog()
    for command, expected in [
        ("account.create", maintenance), ("account.disable", maintenance), ("account.enable", maintenance),
        ("account.unlock", maintenance), ("account.reset", maintenance), ("account.delete", maintenance),
        ("account.set-storage", maintenance), ("account.set-role", owner), ("account.transfer-owner", owner),
        ("studio.package", maintenance), ("library.review", maintenance), ("library.apply", maintenance),
        ("workspace.list", role != "owner"), ("analysis.save", role != "owner"),
    ]:
        spec = catalog.by_id(command)
        assert spec and root_cli._command_roles(command) == spec.roles
        assert url_operations.allowed(record, spec) is expected
        assert not role_allows({**record, "status": "disabled"}, spec.roles)
        assert not url_operations.allowed({**record, "status": "disabled"}, spec)
    for retired in ("root.update", "root.uninstall", "remote.add", "remote.remove", "library.install"):
        assert root_cli._command_roles(retired) is None and catalog.by_id(retired) is None


def test_is_admin_and_require_admin():
    assert is_admin({"username": "admin", "role": "admin", "status": "active"})
    assert is_admin({"username": "admin", "role": "admin"})
    assert not is_admin({"username": "bob", "role": "user", "status": "active"})
    assert not is_admin({"username": "admin", "role": "admin", "status": "disabled"})
    assert not is_admin({"username": "admin", "role": "ADMIN", "status": "deleted"})
    assert not is_admin(None)
    assert not is_admin("admin")

    with pytest.raises(AuthorizationError) as error:
        require_admin({"username": "bob", "role": "user"}, "account.create")
    assert error.value.code == CODE_FORBIDDEN
    assert "account.create" in error.value.message

    with pytest.raises(AuthorizationError) as error:
        require_admin({"username": "bob", "role": "user"}, "account.create",
                      code=CODE_PERMISSION_DENIED)
    assert error.value.code == CODE_PERMISSION_DENIED


# -- CLI ----------------------------------------------------------------------


@pytest.mark.parametrize("actor", ["admin", "curator"], ids=["owner", "admin"])
def test_management_reset_and_removal_respect_target_role_and_identity(tmp_path, actor):
    root, passwords = make_root(tmp_path, users=("carol",), with_admin=True)
    before = account_state(root)
    ordinary = target_identity(root, "carol")
    with active_gateway(root) as client:
        manager = Management(client, actor, passwords[actor])
        for verb in ("reset", "delete"):
            expect_denied(manager.request(verb, **ordinary), "ticket_required")
            expect_denied(manager.request(verb, ticket=manager.ticket(verb), name="carol",
                                          created_at="previous-identity"), "account_changed")
            denied = ("admin",) if actor == "admin" else ("admin", "curator")
            for target in denied:
                response = manager.request(verb, ticket=manager.ticket(verb), **target_identity(root, target))
                expect_denied(response, "owner_immutable" if actor == "admin" else "permission_denied")
        assert account_state(root) == before
        for name, password in passwords.items():
            assert manager.login(name, password).is_success
        permitted = ("carol", "curator") if actor == "admin" else ("carol",)
        for name in permitted:
            identity = target_identity(root, name)
            ticket = manager.ticket("reset")
            reply = manager.request("reset", ticket=ticket, **identity)
            new_password = reply.raise_for_status().json()["result"]["password"]
            expect_denied(manager.request("reset", ticket=ticket, **identity), "elevated_used")
            assert not manager.login(name, passwords[name]).is_success
            assert manager.login(name, new_password).is_success
            manager.execute("delete", **identity)
            assert not manager.login(name, new_password).is_success
            del before[name]
            assert account_state(root) == before


@pytest.mark.parametrize("actor", ["admin", "curator"], ids=["owner", "admin"])
def test_management_requires_own_approval_and_only_creates_ordinary_users(tmp_path, actor):
    root, passwords = make_root(tmp_path, users=("carol",), with_admin=True)
    accounts = Accounts(root / "data", root / "secrets")
    ordinary = target_identity(root, "carol")
    with active_gateway(root) as client:
        manager = Management(client, actor, passwords[actor])
        before = account_state(root)
        for verb in ("create", "disable", "enable", "unlock"):
            target = {"name": "newuser"} if verb == "create" else ordinary
            expect_denied(manager.request(verb, **target), "ticket_required")
            expect_denied(manager.request(verb, ticket=manager.ticket("reset"), **target), "elevated_purpose_mismatch")
        for role in ("user", "admin", "owner"):
            expect_denied(manager.request("create", ticket=manager.ticket("create"), name="newuser", role=role),
                          "invalid_argument")
        assert account_state(root) == before
        created = manager.execute("create", name="newuser")
        assert created["account"]["role"] == "user" and not created["account"]["is_owner"]
        assert manager.login("newuser", created["password"]).is_success
        manager.execute("disable", **ordinary)
        assert account_state(root)["carol"]["status"] == "disabled"
        assert not manager.login("carol", passwords["carol"]).is_success
        manager.execute("enable", **ordinary)
        assert manager.login("carol", passwords["carol"]).is_success
        document = accounts._load_accounts()
        document["accounts"]["carol"]["locked_until"] = "2099-01-01T00:00:00Z"
        accounts._save_accounts(document)
        assert accounts.list(only="carol")[0]["locked"]
        manager.execute("unlock", **ordinary)
        assert not accounts.list(only="carol")[0]["locked"]
        assert manager.login("carol", passwords["carol"]).is_success


def test_user_is_denied_cli_admin_commands(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob", "carol"))
    assert login(root, "bob", passwords["bob"]).code == 0
    before = account_state(root)

    for argv in (
        ["account", "create", "mallory", "--role", "user"],
        ["account", "disable", "admin"],
        ["account", "enable", "bob"],
        ["account", "delete", "admin"],
        ["account", "reset", "admin"],
        ["account", "delete", "carol"],
        ["account", "reset", "carol"],
    ):
        result = invoke(root, argv)
        assert result.code == root_cli.EXIT_AUTH, (argv, result.code, result.err)
        assert "forbidden" in result.err, (argv, result.err)

    assert account_state(root) == before
    assert "mallory" not in account_state(root)


def test_retired_remote_interfaces_cannot_cross_personal_workspaces(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",), with_admin=True)
    accounts = Accounts(root / "data", root / "secrets")
    for actor in passwords:
        personal = accounts.workspace_directory(accounts.data_root, actor)
        (personal / "data").mkdir(parents=True, exist_ok=True)
        (personal / "data/only.txt").write_text(actor, encoding="utf-8")
    for actor, password in passwords.items():
        assert login(root, actor, password).code == 0
        key = accounts.issue_mcp_key(actor, scope="@all")["key"]
        for verb in ("list", "show", "add", "remove"):
            response = invoke(root, ["--json", "remote", verb])
            assert response.code == root_cli.EXIT_USAGE and json.loads(response.err)["error"]["code"] == "unknown_command"
            assert mcp_server.dispatch_tool(root, key, "remote." + verb, {})["error"]["code"] == "tool_unknown"
        read = {"path": "~/data/only.txt"}
        assert mcp_server.dispatch_tool(root, key, "workspace.text", read)["text"] == actor
        limited = accounts.issue_mcp_key(actor, scope="account.storage")["key"]
        assert mcp_server.dispatch_tool(root, limited, "workspace.text", read)["error"]["code"] == "scope_denied"
        usage = mcp_server.dispatch_tool(root, limited, "account.storage", {})
        assert [r["username"] for r in usage["accounts"]] == [actor]


def test_user_keeps_read_only_commands(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",))
    assert login(root, "bob", passwords["bob"]).code == 0
    for argv in (
        ["root", "status"],
        ["module", "list"],
        ["receipt", "ls"],
        ["mailbox", "ls", "--module", "graph", "--version", "1"],
    ):
        result = invoke(root, argv)
        assert result.code == 0, (argv, result.code, result.err)
    retired = invoke(root, ["--json", "host", "status"])
    assert retired.code == root_cli.EXIT_USAGE
    assert json.loads(retired.err)["error"]["code"] == "unknown_command"


def test_user_can_query_graph_history_but_cannot_submit_old_graph_writes(tmp_path):
    from operonsi.mailbox import MailboxError

    root, passwords = make_root(tmp_path, users=("bob",))
    mailbox = Mailbox(root / "data")
    actor = {"account": "bob", "role": "agent"}
    with pytest.raises(MailboxError) as rejected:
        submit(mailbox, "graph", "graph", {"kind": "save", "graph": GRAPH}, actor, "old-write")
    assert rejected.value.code == "history_read_only"
    submit(mailbox, "graph", "graph-list", {}, actor, "plan-bob-graph")
    RootLoop(root, interval=0.01).run_once()
    receipt = next(
        item for item in mailbox.receipts() if item.get("plan_id") == "plan-bob-graph"
    )
    assert receipt["status"] == "ok"
    stored = sorted((root / "data" / "graphs" / "g1").glob("*.json"))
    assert not stored and receipt["detail"]["graphs"] == []


def test_user_cannot_switch_root_mode(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",))
    assert login(root, "bob", passwords["bob"]).code == 0
    for options in ([], ["public", "--confirm-external"]):
        denied = invoke(root, ["root", "mode", *options])
        assert denied.code == root_cli.EXIT_AUTH
        assert "forbidden" in denied.err and "root.mode is unavailable for all account roles" in denied.err
    status = invoke(root, ["--json", "root", "status"])
    assert json.loads(status.out)["mode"] == "loopback"


def test_disabled_account_session_is_rejected(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",))
    assert login(root, "bob", passwords["bob"]).code == 0
    Accounts(root / "data", root / "secrets").disable("bob")
    before = account_state(root)

    result = invoke(root, ["account", "create", "mallory", "--role", "user"])
    assert result.code == root_cli.EXIT_AUTH
    assert account_state(root) == before


# -- root loop ----------------------------------------------------------------


def test_root_loop_denies_user_lifecycle_plan(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",))
    mailbox = Mailbox(root / "data")
    submit(mailbox, "demo", "instruction", {"kind": "root-upgrade"},
           {"account": "bob", "role": "agent"}, "plan-user-upgrade")
    RootLoop(root, interval=0.01).run_once()

    receipt = next(
        item for item in mailbox.receipts() if item.get("plan_id") == "plan-user-upgrade"
    )
    assert receipt["status"] == "failed"
    assert receipt["detail"]["code"] == "forbidden"
    assert "administrator required" in receipt["detail"]["message"]
    console = mailbox.console_path("bob", "demo", "1", "plan-user-upgrade")
    assert "administrator required for root.upgrade" in console.read_text(encoding="utf-8")
    assert not (root / "data" / "root" / "upgrade.json").exists()


@pytest.mark.parametrize("actor,grant", [("admin", True), ("curator", False)])
def test_maintenance_lifecycle_plan_reaches_normal_flow(tmp_path, actor, grant):
    root, _ = make_root(tmp_path, with_admin=True)
    mailbox = Mailbox(root / "data")
    submit(mailbox, "demo", "instruction", {"kind": "root-upgrade"},
           {"account": actor, "role": "admin", "is_owner": grant}, "plan-admin-upgrade")
    RootLoop(root, interval=0.01).run_once()

    receipt = next(
        item for item in mailbox.receipts() if item.get("plan_id") == "plan-admin-upgrade"
    )
    # The deliberately absent demo module is reached after authorization.
    assert receipt["status"] == "failed" and receipt["detail"]["code"] == "unknown_plan"
    assert receipt["detail"]["kind"] == "root-upgrade"
    entries = [item for item in audit_entries(root)
               if item.get("event") == "authorization-denied"]
    assert entries == []


# -- MCP ----------------------------------------------------------------------


def test_mcp_denies_user_admin_actions_without_side_effects(tmp_path, monkeypatch):
    root, passwords = make_root(tmp_path, users=("bob",))
    client = mcp_client(root, "bob")

    calls = []

    def perform(action, values, used_client):
        calls.append((action.id, values))
        raise AssertionError("perform must not run for a denied action")

    monkeypatch.setattr(action_mcp, "perform", perform)
    for action_id in ("library.install", "library.remove",
                      "assets.delete_asset_plan"):
        envelope = action_mcp.handle_call(action_id, {"path": "bundle.zip"}, client)
        assert envelope["status"] == "error", (action_id, envelope)
        assert envelope["error"]["code"] == CODE_PERMISSION_DENIED
        assert "administrator required" in envelope["error"]["message"]
    legacy = action_mcp.handle_call("remote.save", {}, client)
    assert legacy["status"] == "error" and legacy["error"]["code"] == CODE_PERMISSION_DENIED
    assert legacy["error"]["message"] == "Permission denied for remote.save"
    with pytest.raises(action_mcp.ActionError) as rejected:
        action_mcp.handle_call("assets.plan_publish", {}, client)
    assert rejected.value.code == "action_unknown"
    assert calls == []

    denied = [item for item in audit_entries(root)
              if item.get("event") == "authorization-denied"]
    assert denied
    entry = denied[-1]
    assert entry["account"] == "bob"
    assert entry["details"]["surface"] == "mcp"
    assert entry["details"]["capability"] == "remote.save"
    assert entry["details"]["action"] == "remote.save"


@pytest.mark.parametrize("actor", ["admin", "curator"], ids=["owner", "admin"])
def test_legacy_adapter_checks_install_scope_and_url_mcp_does_not_expose_it(tmp_path, monkeypatch, actor):
    root, _ = make_root(tmp_path, with_admin=True)
    client = mcp_client(root, actor, scope="library.install,remote.save")
    assert mcp_server.dispatch_tool(root, client.mcp_key, "library.install", {})["error"]["code"] == "tool_unknown"
    monkeypatch.setattr(
        action_mcp, "perform",
        lambda action, values, used_client: {"installed": action.id},
    )
    envelope = action_mcp.handle_call("library.install", {"path": "bundle.zip"}, client)
    assert envelope == {"action": "library.install",
                        "result": {"installed": "library.install"}}
    assert [item for item in audit_entries(root)
            if item.get("event") == "authorization-denied"] == []
    legacy = action_mcp.handle_call("remote.save", {}, client)
    assert legacy["status"] == "error" and legacy["error"]["code"] == CODE_PERMISSION_DENIED


def test_mcp_registration_hides_admin_tools_for_user(tmp_path, monkeypatch):
    root, passwords = make_root(tmp_path, users=("bob",))
    monkeypatch.delenv("OPERONSI_MCP_ACTIONS", raising=False)
    server = FakeServer()
    assert "library_list" not in action_mcp.register_action_tools(FakeServer(), mcp_client(root, "bob"))
    client = mcp_client(root, "bob", scope="library.install,library.list,assets.plan_publish")
    names = action_mcp.register_action_tools(server, client)
    assert "library_install" not in names
    assert "assets_plan_publish" not in names
    assert "library_list" in names
    assert "library_install" not in server.tools
    assert "library_list" in server.tools


def test_mcp_revoked_key_and_disabled_admin_are_denied(tmp_path, monkeypatch):
    root, _ = make_root(tmp_path, with_admin=True)
    accounts = Accounts(root / "data", root / "secrets")
    issued = accounts.issue_mcp_key("curator", scope="library.install")
    cached = accounts.verify_mcp_key(issued["key"])
    client = FakeClient(root=root, key=issued["key"], account=cached)
    calls = []
    monkeypatch.setattr(action_mcp, "perform", lambda action, values, used_client: calls.append(action.id))
    assert "result" in action_mcp.handle_call("library.install", {}, client)
    accounts.revoke_mcp_key(issued["key_id"])
    assert action_mcp.handle_call("library.install", {}, client)["error"]["code"] == CODE_PERMISSION_DENIED

    client = mcp_client(root, "curator", scope="library.install")
    assert "result" in action_mcp.handle_call("library.install", {}, client)
    owner, = accounts.list(only="admin")
    disabled = accounts.disable("curator", actor=owner, created_at=cached["created_at"])
    assert disabled["role"] == "admin" and disabled["status"] == "disabled"
    monkeypatch.delenv("OPERONSI_MCP_KEY", raising=False)
    for rejected in (client, FakeClient(root=root, account=disabled)):
        envelope = action_mcp.handle_call("library.install", {}, rejected)
        assert envelope["error"]["code"] == CODE_PERMISSION_DENIED
    assert calls == ["library.install", "library.install"]


# -- audit --------------------------------------------------------------------


def test_denials_are_audited_without_secrets(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",))
    assert login(root, "bob", passwords["bob"]).code == 0
    denied = invoke(root, ["account", "create", "mallory", "--role", "user"])
    assert denied.code == root_cli.EXIT_AUTH

    entries = audit_entries(root)
    matching = [item for item in entries if item.get("event") == "authorization-denied"]
    assert matching
    entry = matching[-1]
    assert entry["account"] == "bob"
    assert entry["details"]["surface"] == "cli"
    assert entry["details"]["capability"] == "account.create"
    assert entry["details"]["required_roles"] == ["admin"]
    reset = invoke(root, ["account", "reset", "admin"])
    assert reset.code == root_cli.EXIT_AUTH and CODE_FORBIDDEN in reset.err
    last = [item for item in audit_entries(root) if item["event"] == "authorization-denied"][-1]
    assert last["account"] == "bob" and last["details"]["capability"] == "account.reset"
    assert last["details"]["required_roles"] == ["admin"]

    accounts = Accounts(root / "data", root / "secrets")
    assert accounts.verify_audit_chain() is True
    dumped = json.dumps(audit_entries(root))
    assert passwords["admin"] not in dumped
    assert passwords["bob"] not in dumped

    assert login(root, "admin", passwords["admin"]).code == 0
    report = invoke(root, ["--json", "root", "audit"])
    assert report.code == root_cli.EXIT_AUTH and CODE_FORBIDDEN in report.err
    assert json.loads(report.err)["error"]["message"] == "root.audit is unavailable for all account roles"
    assert accounts.verify_audit_chain() is True


def test_account_list_is_scoped_to_the_signed_in_account(tmp_path):
    """Only the owner can view another administrator for management."""
    root, passwords = make_root(tmp_path, users=("gavin", "bob"), with_admin=True)
    assert login(root, "gavin", passwords["gavin"]).code == 0
    own = invoke(root, ["account", "list", "--json"])
    assert own.code == 0, own.err
    assert [row["username"] for row in json.loads(own.out)["accounts"]] == ["gavin"]
    assert login(root, "bob", passwords["bob"]).code == 0
    other = invoke(root, ["account", "list", "--json"])
    assert other.code == 0, other.err
    assert [row["username"] for row in json.loads(other.out)["accounts"]] == ["bob"]
    for actor in ("admin", "curator"):
        assert login(root, actor, passwords[actor]).code == 0
        directory = invoke(root, ["--json", "account", "list"])
        assert directory.code == 0, directory.err
        rows = {row["username"]: row for row in json.loads(directory.out)["accounts"]}
        expected = {actor, "gavin", "bob"}
        if actor == "admin":
            expected.add("curator")
            assert rows["admin"]["is_owner"] and rows["curator"]["role"] == "admin"
        assert set(rows) == expected
        for name in expected - {actor}:
            assert set(rows[name]) == {"username", "role", "status", "created_at", "is_owner", "locked"}
            assert not rows[name]["is_owner"] and not rows[name]["locked"]
        for name in ("gavin", "bob"):
            assert rows[name]["role"] == "user" and rows[name]["status"] == "active"
