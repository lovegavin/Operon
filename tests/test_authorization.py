"""Tests for centralized administrator-only authorization."""

from __future__ import annotations

import contextlib
import io
import json
import sys

import pytest

from operon import action_mcp, root_cli
from operon.accounts import Accounts
from operon.authorization import (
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
from operon.mailbox import Mailbox
from operon.root_loop import RootLoop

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


def make_root(tmp_path, users=()):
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
    for name in users:
        passwords[name] = one_time_password(
            invoke(
                root,
                [
                    "--ticket",
                    issue_ticket(root, admin_password, "account.create"),
                    "account",
                    "create",
                    name,
                    "--role",
                    "agent",
                ],
            )
        )
    return root, passwords


def login(root, user, password):
    return invoke(
        root,
        ["login", "--user", user, "--password-stdin"],
        stdin_text=password + "\n",
    )




def issue_ticket(root, password, purpose):
    result = invoke(
        root,
        ["elevated", "issue", "--purpose", purpose, "--password-stdin"],
        stdin_text=password + "\n",
    )
    assert result.code == 0, result.err
    for line in result.out.splitlines():
        if line.startswith("Elevated ticket issued"):
            return line.rsplit(":", 1)[1].strip()
    raise AssertionError("no elevated ticket: %r" % result.out)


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


def user_client(root, name="bob"):
    return FakeClient(
        root=root,
        account={"username": name, "role": "user", "status": "active"},
    )


def admin_client(root):
    return FakeClient(
        root=root,
        account={"username": "admin", "role": "admin", "status": "active"},
    )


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
    for value in (
        cli_capability("account", "create"),
        cli_capability("remote", "add"),
        plan_capability("root-upgrade"),
        plan_capability("asset-publish"),
        action_capability("assets.plan_publish"),
    ):
        assert value in ADMIN_ONLY


@pytest.mark.parametrize("username,role,maintenance,owner", [
    ("admin", "owner", True, True),
    ("curator", "admin", True, False),
    ("owner", "agent", False, False),
])
def test_account_access_uses_role_independently_of_username(username, role, maintenance, owner):
    record = {"username": username, "role": role, "status": "active"}
    assert is_admin(record) is maintenance
    assert is_owner(record) is owner
    for command, expected in [("account.create", owner), ("account.unlock", maintenance),
                              ("account.set-compute-limits", owner), ("analysis.save", True)]:
        roles = root_cli._command_roles(command)
        assert role_allows(record, roles) is expected
        assert not role_allows({**record, "status": "disabled"}, roles)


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


def test_admin_manages_accounts(tmp_path):
    root, passwords = make_root(tmp_path)
    password = passwords["admin"]
    created = invoke(
        root,
        [
            "--ticket",
            issue_ticket(root, password, "account.create"),
            "account",
            "create",
            "carol",
            "--role",
            "agent",
        ],
    )
    assert created.code == 0, created.err
    assert account_state(root)["carol"] == {"role": "agent", "status": "active"}
    disabled = invoke(
        root,
        [
            "--ticket",
            issue_ticket(root, password, "account.disable"),
            "account",
            "disable",
            "carol",
        ],
    )
    assert disabled.code == 0, disabled.err
    assert account_state(root)["carol"]["status"] == "disabled"
    enabled = invoke(
        root,
        [
            "--ticket",
            issue_ticket(root, password, "account.enable"),
            "account",
            "enable",
            "carol",
        ],
    )
    assert enabled.code == 0, enabled.err
    assert account_state(root)["carol"]["status"] == "active"


def test_user_is_denied_cli_admin_commands(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",))
    assert login(root, "bob", passwords["bob"]).code == 0
    before = account_state(root)

    for argv in (
        ["account", "create", "mallory", "--role", "user"],
        ["account", "disable", "admin"],
        ["account", "enable", "bob"],
        ["account", "delete", "admin"],
        ["account", "reset", "admin"],
    ):
        result = invoke(root, argv)
        assert result.code == root_cli.EXIT_AUTH, (argv, result.code, result.err)
        assert "forbidden" in result.err, (argv, result.err)

    assert account_state(root) == before
    assert "mallory" not in account_state(root)


def test_user_is_denied_remote_commands(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",))
    assert login(root, "bob", passwords["bob"]).code == 0

    remotes = root / "data" / "root" / "remotes"
    before = sorted(str(path) for path in remotes.rglob("*")) if remotes.exists() else []

    for argv in (
        ["remote", "add", "--name", "r1", "--target", "https://127.0.0.1:8443"],
        ["remote", "remove", "r1"],
    ):
        result = invoke(root, argv)
        assert result.code == root_cli.EXIT_AUTH, (argv, result.code, result.err)
        assert "forbidden" in result.err, (argv, result.err)

    after = sorted(str(path) for path in remotes.rglob("*")) if remotes.exists() else []
    assert after == before


def test_user_keeps_read_only_commands(tmp_path):
    root, passwords = make_root(tmp_path, users=("bob",))
    assert login(root, "bob", passwords["bob"]).code == 0
    for argv in (
        ["root", "status"],
        ["root", "mode"],
        ["module", "list"],
        ["remote", "list"],
        ["receipt", "ls"],
        ["mailbox", "ls", "--module", "graph", "--version", "1"],
        ["host", "status"],
    ):
        result = invoke(root, argv)
        assert result.code == 0, (argv, result.code, result.err)


def test_user_can_query_graph_history_but_cannot_submit_old_graph_writes(tmp_path):
    from operon.mailbox import MailboxError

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
    denied = invoke(root, ["root", "mode", "public", "--confirm-external"])
    assert denied.code == root_cli.EXIT_AUTH
    assert "forbidden" in denied.err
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


def test_admin_lifecycle_plan_reaches_normal_flow(tmp_path):
    root, passwords = make_root(tmp_path)
    mailbox = Mailbox(root / "data")
    submit(mailbox, "demo", "instruction", {"kind": "root-upgrade"},
           {"account": "admin", "role": "admin"}, "plan-admin-upgrade")
    RootLoop(root, interval=0.01).run_once()

    receipt = next(
        item for item in mailbox.receipts() if item.get("plan_id") == "plan-admin-upgrade"
    )
    assert receipt["detail"].get("code") != "forbidden"
    entries = [item for item in audit_entries(root)
               if item.get("event") == "authorization-denied"]
    assert entries == []


# -- MCP ----------------------------------------------------------------------


def test_mcp_denies_user_admin_actions_without_side_effects(tmp_path, monkeypatch):
    root, passwords = make_root(tmp_path, users=("bob",))
    client = user_client(root)

    calls = []

    def perform(action, values, used_client):
        calls.append((action.id, values))
        raise AssertionError("perform must not run for a denied action")

    monkeypatch.setattr(action_mcp, "perform", perform)
    for action_id in ("library.install", "library.remove",
                      "assets.delete_asset_plan", "remote.save"):
        envelope = action_mcp.handle_call(action_id, {"path": "bundle.zip"}, client)
        assert envelope["status"] == "error", (action_id, envelope)
        assert envelope["error"]["code"] == CODE_PERMISSION_DENIED
        assert "administrator required" in envelope["error"]["message"]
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
    assert entry["details"]["capability"] == "remote.add"
    assert entry["details"]["action"] == "remote.save"


def test_mcp_allows_admin_admin_actions(tmp_path, monkeypatch):
    root, passwords = make_root(tmp_path)
    client = admin_client(root)
    monkeypatch.setattr(
        action_mcp, "perform",
        lambda action, values, used_client: {"installed": action.id},
    )
    envelope = action_mcp.handle_call("library.install", {"path": "bundle.zip"}, client)
    assert envelope == {"action": "library.install",
                        "result": {"installed": "library.install"}}
    assert [item for item in audit_entries(root)
            if item.get("event") == "authorization-denied"] == []


def test_mcp_registration_hides_admin_tools_for_user(tmp_path, monkeypatch):
    root, passwords = make_root(tmp_path, users=("bob",))
    monkeypatch.delenv("OPERON_MCP_ACTIONS", raising=False)
    server = FakeServer()
    names = action_mcp.register_action_tools(server, user_client(root))
    assert "library_install" not in names
    assert "assets_plan_publish" not in names
    assert "library_list" in names
    assert "library_install" not in server.tools
    assert "library_list" in server.tools


def test_mcp_revoked_key_and_disabled_admin_are_denied(tmp_path, monkeypatch):
    root, passwords = make_root(tmp_path, users=("bob",))
    accounts = Accounts(root / "data", root / "secrets")
    issued = accounts.issue_mcp_key("bob")
    accounts.revoke_mcp_key(issued["key_id"])

    monkeypatch.setattr(
        action_mcp, "perform",
        lambda action, values, used_client: pytest.fail("revoked key reached perform"),
    )
    envelope = action_mcp.handle_call(
        "library.install", {}, FakeClient(root=root, key=issued["key"])
    )
    assert envelope["error"]["code"] == CODE_PERMISSION_DENIED

    disabled = FakeClient(
        root=root,
        account={"username": "admin", "role": "admin", "status": "disabled"},
    )
    envelope = action_mcp.handle_call("library.install", {}, disabled)
    assert envelope["error"]["code"] == CODE_PERMISSION_DENIED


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
    assert entry["details"]["required_roles"] == ["owner"]

    accounts = Accounts(root / "data", root / "secrets")
    assert accounts.verify_audit_chain() is True
    dumped = json.dumps(entries)
    assert passwords["admin"] not in dumped
    assert passwords["bob"] not in dumped

    assert login(root, "admin", passwords["admin"]).code == 0
    report = invoke(root, ["--json", "root", "audit"])
    assert report.code == 0, report.err
    listed = json.loads(report.out)["entries"]
    assert any(item.get("event") == "authorization-denied" for item in listed)



def test_account_list_is_scoped_to_the_signed_in_account(tmp_path):
    """A starter sees only themself; the owner still manages the directory."""
    root, passwords = make_root(tmp_path, users=("gavin", "bob"))
    assert login(root, "gavin", passwords["gavin"]).code == 0
    own = invoke(root, ["account", "list", "--json"])
    assert own.code == 0, own.err
    assert [row["username"] for row in json.loads(own.out)["accounts"]] == ["gavin"]
    assert login(root, "bob", passwords["bob"]).code == 0
    other = invoke(root, ["account", "list", "--json"])
    assert other.code == 0, other.err
    assert [row["username"] for row in json.loads(other.out)["accounts"]] == ["bob"]
    assert login(root, "admin", passwords["admin"]).code == 0
    directory = invoke(root, ["account", "list", "--json"])
    assert directory.code == 0, directory.err
    assert {row["username"] for row in json.loads(directory.out)["accounts"]} == {"admin", "gavin", "bob"}
