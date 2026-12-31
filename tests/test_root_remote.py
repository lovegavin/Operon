"""End-to-end tests for remote root profiles and the exec channel.

The suite builds two independent data roots inside ``tmp_path``:

* **A** - the client root that owns a ``loopback`` remote profile pointing at B.
* **B** - the server root that hosts plans and accepts submissions from an
  authenticated account.

The loopback transport is a real subprocess running ``operonsi __remote-exec``,
so the tests exercise the same JSON-over-stdio protocol as the SSH channel.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys

import pytest

from legacy_graph_fixture import seed_graph
from operonsi import root_cli
from operonsi.mailbox import Mailbox
from operonsi.root_loop import RootLoop
from operonsi.root_remote import RemoteAdapter, RemoteError, public_profile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Result:
    def __init__(self, code, out, err):
        self.code = code
        self.out = out
        self.err = err

    def json(self):
        return json.loads(self.out)


def invoke(root, argv, stdin_text=None):
    """Run one CLI command in-process and capture stdout/stderr."""
    import contextlib
    import io

    out = io.StringIO()
    err = io.StringIO()
    previous_stdin = sys.stdin
    if stdin_text is not None:
        sys.stdin = io.StringIO(stdin_text)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = root_cli.main(["--root", str(root)] + list(argv))
    finally:
        sys.stdin = previous_stdin
    return Result(code, out.getvalue(), err.getvalue())


def bootstrap(root, user="admin"):
    token_file = root / "bootstrap.token"
    assert (
        invoke(root, ["account", "bootstrap-token", "--token-file", str(token_file)]).code == 0
    )
    result = invoke(
        root,
        ["account", "bootstrap", "--user", user, "--token-file", str(token_file)],
    )
    assert result.code == 0, result.err
    for line in result.out.splitlines():
        if line.startswith("One-time password:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError("bootstrap did not print a one-time password: %r" % result.out)


def login(root, password, user="admin"):
    return invoke(
        root,
        ["login", "--user", user, "--password-stdin"],
        stdin_text=password + "\n",
    )


def loopback_exec(server_root):
    """A local command that serves one ``__remote-exec`` call for ``server_root``."""

    return shlex.join([sys.executable, "-B", "-m", "operonsi.root_cli", "--root", str(server_root),
                       "__remote-exec"])


def adapter_for(root):
    return RemoteAdapter(root, root / "data")


def make_client(tmp_path):
    """Root A: bootstrapped admin with an active CLI session."""

    root = tmp_path / "a"
    password = bootstrap(root)
    assert login(root, password).code == 0
    return root


def make_pair(tmp_path):
    """Roots A (client, logged in) and B (server, bootstrapped admin)."""

    client = make_client(tmp_path)
    server = tmp_path / "b"
    return client, server, bootstrap(server)


def remote_login(client, name, password):
    return invoke(
        client,
        ["remote", "login", name, "--password-stdin"],
        stdin_text=password + "\n",
    )


def write_plan(tmp_path, name="plan.json", **extra):
    payload = {"kind": "list"}
    payload.update(extra)
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def receipt_for(mailbox, plan_id):
    for receipt in mailbox.receipts():
        if receipt.get("plan_id") == plan_id:
            return receipt
    raise AssertionError("no receipt for plan %r" % plan_id)


# -- profiles -----------------------------------------------------------


def test_loopback_profile_probes_and_persists(tmp_path):
    _client, server, _server_password = make_pair(tmp_path)
    client = tmp_path / "a"

    server_id = adapter_for(server).local_root_id()
    adapter = adapter_for(client)
    profile = adapter.add(
        "b", "loopback", exec=loopback_exec(server), account="admin", created_by="test"
    )

    assert profile["name"] == "b"
    assert profile["channel"] == "loopback"
    assert profile["root_id"] == server_id
    assert profile["version"]
    assert profile["account"] == "admin"
    assert profile["created_by"] == "test"

    stored = client / "data" / "root" / "remotes" / "b.json"
    assert stored.is_file()
    document = json.loads(stored.read_text(encoding="utf-8"))
    assert document["root_id"] == server_id
    if os.name == "posix":
        assert os.stat(stored).st_mode & 0o777 == 0o600

    assert [item["name"] for item in adapter.list()] == ["b"]
    assert adapter.get("b")["exec"] == loopback_exec(server)

    again = adapter.connect("b")
    assert again["root_id"] == server_id
    assert again["last_connected"]


def test_failed_probe_does_not_persist_a_profile(tmp_path):
    client = make_client(tmp_path)
    adapter = adapter_for(client)

    with pytest.raises(RemoteError) as caught:
        adapter.add(
            "bad", "loopback", exec="%s -c 'print(1)'" % shlex.quote(sys.executable)
        )
    assert caught.value.code == "remote_unreachable"
    assert caught.value.exit_code == 5
    assert adapter.list() == []
    assert not (client / "data" / "root" / "remotes" / "bad.json").exists()


def test_https_registration_is_offline_and_vpn_has_no_rpc_transport(tmp_path, monkeypatch):
    client = make_client(tmp_path)
    adapter = adapter_for(client)

    monkeypatch.setattr(adapter, "_exchange", lambda *a, **kw: pytest.fail("unexpected RPC"))
    https = adapter.add("h", "https", target="https://[::1]:8443/", created_by="test")
    assert https["channel"] == "https"
    assert https["root_id"] == ""
    vpn = adapter.add("v", "vpn", account="admin", created_by="test")
    assert vpn["channel"] == "vpn"

    view = public_profile(https, can_connect=True)
    assert view["service_address"] == "https://[::1]:8443/" and view["transport_supported"]
    assert view["state"] == "unverified" and view["next_action"] == "remote.connect"
    assert public_profile(https, can_connect=False)["next_action"] is None
    for call in (lambda: adapter.require_transport("h"), lambda: adapter.login("h", None),
                 lambda: adapter.check("h"), lambda: adapter.execute_named("h", "run.start")):
        with pytest.raises(RemoteError) as caught:
            call()
        assert caught.value.code == "remote_unverified"
        assert caught.value.exit_code == 4

    denied = invoke(client, ["mailbox", "put", "--module", "graph", "--version", "1",
                             "--file", str(write_plan(tmp_path)), "--remote", "h"])
    assert denied.code == root_cli.EXIT_AUTH and "remote_method_forbidden" in denied.err

    got = invoke(client, ["remote", "connect", "--name", "v"])
    assert got.code == 5
    assert "remote_unsupported_channel" in got.err

    listed = invoke(client, ["--json", "remote", "list"])
    assert listed.code == 0, listed.err
    assert [item["name"] for item in listed.json()["profiles"]] == ["h", "v"]
    legacy = invoke(client, ["--json", "remote", "show", "v"]).json()
    assert legacy["state"] == "unsupported" and legacy["next_action"] is None
    assert not legacy["transport_supported"] and not legacy["selectable"] and not legacy["logged_in"]
    assert invoke(client, ["remote", "remove", "v"]).code == 0
    assert [item["name"] for item in adapter.list()] == ["h"]


def test_remote_cli_add_show_list_remove(tmp_path, monkeypatch):
    client, server, _server_password = make_pair(tmp_path)

    def probe(self, profile):
        assert profile["channel"] == "ssh" and profile["ssh_host"] == "127.0.0.1"
        assert profile["account"] == "admin" and not profile.get("exec")
        return {"root_id": adapter_for(server).local_root_id(), "version": "1"}

    monkeypatch.setattr(RemoteAdapter, "probe", probe)
    added = invoke(
        client,
        [
            "--json",
            "remote",
            "add",
            "--name",
            "b",
            "--channel",
            "ssh",
            "--ssh-host",
            "127.0.0.1",
        ],
    )
    assert added.code == 0, added.err
    profile = added.json()
    assert profile["root_id"] == adapter_for(server).local_root_id()

    def forbidden_rpc(*_args, **_kwargs):
        raise AssertionError("remote show must read the local profile only; no remote RPC")

    monkeypatch.setattr(RemoteAdapter, "execute_named", forbidden_rpc)
    shown = invoke(client, ["--json", "remote", "show", "b"])
    assert shown.code == 0, shown.err
    view = shown.json()
    assert view["channel"] == "ssh"
    assert not ({"inventory", "slots", "libraries", "assets", "asset_plans", "capsules", "graphs"} & view.keys())

    listed = invoke(client, ["--json", "remote", "list"])
    assert listed.code == 0, listed.err
    assert listed.json()["profiles"][0]["name"] == "b"

    removed = invoke(client, ["remote", "remove", "b"])
    assert removed.code == 0, removed.err
    assert invoke(client, ["--json", "remote", "list"]).json()["profiles"] == []
    assert invoke(client, ["remote", "show", "b"]).code == 4


def test_remote_add_validation_and_duplicates(tmp_path):
    client = make_client(tmp_path)

    no_host = invoke(
        client, ["remote", "add", "--name", "s", "--channel", "ssh", "--account", "admin"]
    )
    assert no_host.code == 2
    assert "invalid_host" in no_host.err

    no_target = invoke(client, ["remote", "add", "--name", "l"])
    assert no_target.code == 2
    assert "invalid_target" in no_target.err

    bad_name = invoke(
        client,
        [
            "remote",
            "add",
            "--name",
            "bad name",
            "--channel",
            "ssh",
            "--ssh-host",
            "example.test",
            "--account",
            "admin",
        ],
    )
    assert bad_name.code == 2
    assert "invalid_name" in bad_name.err

    adapter = adapter_for(client)
    adapter.add("loop", "loopback", exec=loopback_exec(client), account="admin")
    duplicate = invoke(
        client,
        [
            "remote",
            "add",
            "--name",
            "loop",
            "--target",
            "https://127.0.0.1:8443",
        ],
    )
    assert duplicate.code == 4
    assert "remote_exists" in duplicate.err


def test_probe_detects_root_identity_mismatch(tmp_path):
    client, server, _server_password = make_pair(tmp_path)
    adapter = adapter_for(client)
    profile = adapter.add("b", "loopback", exec=loopback_exec(server), account="admin")
    original = profile["root_id"]

    (server / "data" / "root_id").write_text("f" * 64 + "\n", encoding="utf-8")

    got = invoke(client, ["remote", "connect", "--name", "b"])
    assert got.code == 5
    assert "root_identity_mismatch" in got.err
    assert adapter.get("b")["root_id"] == original


# -- the hidden endpoint ------------------------------------------------


def __remote_exec__(server, request):
    environment = dict(os.environ)
    environment["PYTHONPATH"] = REPO
    completed = subprocess.run(
        [sys.executable, "-m", "operonsi.root_cli", "--root", str(server), "__remote-exec"],
        input=json.dumps(request).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
        timeout=120,
    )
    return completed


def test_remote_exec_protocol_root_info(tmp_path):
    server = tmp_path / "b"
    bootstrap(server)

    completed = __remote_exec__(server, {"method": "root.info", "params": {}})
    assert completed.returncode == 0, completed.stderr
    answer = json.loads(completed.stdout)
    assert answer["ok"] is True
    assert answer["result"]["root_id"] == adapter_for(server).local_root_id()
    assert answer["result"]["version"]

    garbage = __remote_exec__(server, "not-a-request")
    assert garbage.returncode == 0
    bad = json.loads(garbage.stdout)
    assert bad["ok"] is False
    assert bad["error"]["code"] == "invalid_request"

    unknown = __remote_exec__(server, {"method": "no.such.method", "params": {}})
    assert unknown.returncode == 0
    missing = json.loads(unknown.stdout)
    assert missing["ok"] is False
    assert missing["error"]["code"] == "remote_method_forbidden"


def test_remote_transport_rejects_unregistered_work(tmp_path):
    """The cross-root transport never exposes management or reads.

    Dispatch rejects these methods before authentication or any handler can
    run, so neither root admin nor root owner status on the receiving root can
    turn remote execution into remote administration.
    """
    server = tmp_path / "b"
    bootstrap(server)
    forbidden = [
        "root.inventory", "library.install", "library.uninstall",
        "slot.install", "slot.uninstall", "capsule.build", "capsule.remove",
        "capsule.list", "capsule.document", "graph.list", "graph.show",
        "asset.plan.list", "asset.plan.save", "asset.plan.delete",
        "asset.deploy_plan", "library.deploy_assets", "file.list",
        "mailbox.put", "receipt.get", "run.start", "analysis.run",
    ]
    for method in forbidden:
        completed = __remote_exec__(server, {"method": method, "params": {}})
        answer = json.loads(completed.stdout)
        assert answer["ok"] is False, method
        assert answer["error"]["code"] == "remote_method_forbidden", method
        assert "No work accepted" in answer["error"]["message"]


# -- mailbox put -------------------------------------------------------


def test_mailbox_put_remote_is_forbidden_without_inbox_side_effects(tmp_path):
    client, server, server_password = make_pair(tmp_path)
    adapter_for(client).add(
        "b", "loopback", exec=loopback_exec(server), account="admin"
    )
    signed_in = remote_login(client, "b", server_password)
    assert signed_in.code == 0, signed_in.err

    plan = write_plan(tmp_path)
    put = invoke(
        client,
        ["--json", "mailbox", "put", "--module", "graph", "--version", "1",
         "--file", str(plan), "--kind", "graph", "--remote", "b"],
    )
    assert put.code == root_cli.EXIT_AUTH, (put.out, put.err)
    error = json.loads(put.err)["error"]
    assert error["code"] == "remote_method_forbidden"
    assert error["details"] == {"method": "mailbox.put"}
    assert "disabled" in error["message"]
    assert Mailbox(server / "data").list("graph", "1", "inbox") == []
    assert not list((server / "data" / "graphs" / "g1").glob("*"))


def test_remote_receipt_and_module_queries_are_denied_at_the_transport(tmp_path):
    client, server, _server_password = make_pair(tmp_path)
    adapter = adapter_for(client)
    adapter.add("b", "loopback", exec=loopback_exec(server), account="admin")

    for method, params in (
        ("module.list", {}),
        ("receipt.get", {"plan_id": "plan-channel"}),
    ):
        with pytest.raises(RemoteError) as caught:
            adapter.execute_named("b", method, params)
        assert caught.value.code == "remote_method_forbidden", method
        assert caught.value.details == {"method": method}
        assert "No work sent" in caught.value.message


def test_remote_mailbox_put_is_denied_before_remote_session_validation(tmp_path):
    client, server, _server_password = make_pair(tmp_path)
    adapter_for(client).add(
        "b", "loopback", exec=loopback_exec(server), account="admin"
    )
    with pytest.raises(RemoteError) as caught:
        adapter_for(client).execute_named("b", "mailbox.put", {
            "module": "graph",
            "version": "1",
            "kind": "graph",
            "origin": {
                "account": "admin",
                "root_id": adapter_for(client).local_root_id(),
            },
            "payload": {"plan": {"nodes": [], "edges": []}},
        })
    assert caught.value.code == "remote_method_forbidden"
    assert caught.value.details == {"method": "mailbox.put"}
    assert caught.value.exit_code == 3, caught.value
    assert Mailbox(server / "data").list("graph", "1", "inbox") == []


def test_remote_mailbox_put_requires_local_login(tmp_path):
    client, server, server_password = make_pair(tmp_path)
    adapter_for(client).add(
        "b", "loopback", exec=loopback_exec(server), account="admin"
    )
    invoke(client, ["logout"])
    got = invoke(
        client,
        ["mailbox", "put", "--module", "graph", "--version", "1",
         "--file", str(write_plan(tmp_path)), "--remote", "b"],
    )
    assert got.code == 3
    assert "not_logged_in" in got.err
    assert Mailbox(server / "data").list("graph", "1", "inbox") == []




def test_ssh_transport_uses_the_remote_roots_own_launcher():
    from operonsi.root_remote import _ssh_remote_command

    command = _ssh_remote_command({"remote_root": "/public/home/lihj/OperonSI"})
    parts = shlex.split(command)
    assert parts[:2] == ["bash", "-lc"]
    assert parts[2] == (
        "exec /public/home/lihj/OperonSI/bin/operonsi "
        "--root /public/home/lihj/OperonSI __remote-exec"
    )

    spaced = _ssh_remote_command({"remote_root": "/opt/OperonSI Root/"})
    assert shlex.split(spaced)[2] == (
        "exec '/opt/OperonSI Root/bin/operonsi' "
        "--root '/opt/OperonSI Root' __remote-exec"
    )


# -- per-local-account remote sign-ins -----------------------------------


def test_remote_saved_signins_are_isolated_by_local_actor(tmp_path):
    from operonsi.accounts import Accounts

    client = make_client(tmp_path)
    server = tmp_path / "b"
    server_password = bootstrap(server)
    local_accounts = Accounts(client / "data", client / "secrets")
    local_accounts.create("analyst80", "agent", password="analyst-pass-1")
    server_accounts = Accounts(server / "data", server / "secrets")
    server_accounts.create("analyst80", "agent", password="analyst-pass-1")

    owner_adapter = RemoteAdapter(client, client / "data", actor="admin")
    owner_adapter.add(
        "b", "loopback", exec=loopback_exec(server), account="admin"
    )
    signed = owner_adapter.login("b", server_password)
    assert signed["account"] == "admin"
    assert signed["accounts"] == ["admin"]
    owner_view = owner_adapter.get("b")
    assert owner_view["session_saved"] and "session_token" not in owner_view
    assert owner_view["account"] == "admin"
    assert set(owner_view["accounts"]) == {"admin"}
    assert "credential_ref" not in str(owner_view)

    raw = json.loads(
        (client / "data" / "root" / "remotes" / "b.json").read_text(encoding="utf-8")
    )
    assert set(raw["actor_sessions"]) == {"admin"}
    owner_ref = raw["actor_sessions"]["admin"]["accounts"]["admin"]["credential_ref"]
    assert "session_token" not in raw and "rses1_" not in str(raw)
    assert owner_adapter.check("b")["account"] == "admin"

    analyst_adapter = RemoteAdapter(client, client / "data", actor="analyst80")
    analyst_view = analyst_adapter.get("b")
    assert analyst_view["account"] == ""
    assert analyst_view["accounts"] == {}
    assert not analyst_view["session_saved"] and "session_token" not in analyst_view
    assert analyst_view["session_expires_at"] == ""
    assert not analyst_adapter.list()[0]["session_saved"]
    with pytest.raises(RemoteError) as caught:
        analyst_adapter.execute_named("b", "root.inventory", {})
    assert caught.value.code == "remote_method_forbidden"
    assert caught.value.details == {"method": "root.inventory"}
    with pytest.raises(RemoteError) as caught:
        analyst_adapter.use_account("b", "admin")
    assert caught.value.code == "remote_account_not_signed_in"

    analyst_signed = analyst_adapter.login(
        "b", "analyst-pass-1", username="analyst80"
    )
    assert analyst_signed["account"] == "analyst80"
    assert analyst_signed["accounts"] == ["analyst80"]
    analyst_view = analyst_adapter.get("b")
    assert analyst_view["account"] == "analyst80"
    assert set(analyst_view["accounts"]) == {"analyst80"}
    assert analyst_view["session_saved"] and "credential_ref" not in str(analyst_view)
    assert analyst_adapter.check("b")["account"] == "analyst80"

    # Signing in as another local account did not change the owner's bucket.
    assert json.loads(owner_adapter.profile_path("b").read_bytes())["actor_sessions"]["admin"]["accounts"]["admin"]["credential_ref"] == owner_ref
    assert owner_adapter.get("b")["account"] == "admin"
    for signed_adapter in (owner_adapter, analyst_adapter):
        with pytest.raises(RemoteError) as caught:
            signed_adapter.execute_named("b", "root.inventory", {})
        assert caught.value.code == "remote_method_forbidden"
        assert caught.value.details == {"method": "root.inventory"}

    # Logging out locally drops the actor and the scoped view together.
    assert invoke(client, ["logout"]).code == 0
    assert analyst_adapter.get("b")["session_saved"]
    anonymous = RemoteAdapter(client, client / "data", actor="")
    assert anonymous.get("b")["account"] == ""
    assert not anonymous.get("b")["session_saved"]
    assert anonymous.get("b")["accounts"] == {}
    with pytest.raises(RemoteError) as caught:
        anonymous.use_account("b", "analyst80")
    assert caught.value.code == "remote_account_not_signed_in"



def test_agent_can_sign_in_and_use_remote_without_admin_privileges(tmp_path):
    """Ordinary local actors can sign in to their own remote session bucket.

    build89 regression: the catalog allowed agents to build/run remote capsules
    but omitted them from remote.login/remote.use.  This exercises the real CLI
    role gate with a loopback peer, then proves the actor bucket is isolated
    from the owner's and that admin-only profile operations stay forbidden.
    """

    from operonsi.accounts import Accounts

    client = make_client(tmp_path)
    server = tmp_path / "b"
    server_password = bootstrap(server)
    local_accounts = Accounts(client / "data", client / "secrets")
    local_accounts.create("poolanalyst81", "agent", password="analyst-pass-81")
    server_accounts = Accounts(server / "data", server / "secrets")
    server_accounts.create("poolanalyst81", "agent", password="analyst-pass-81")

    # The owner added the shared profile and has an owner peer session.
    owner_adapter = RemoteAdapter(client, client / "data", actor="admin")
    owner_adapter.add("b", "loopback", exec=loopback_exec(server), account="admin")
    assert owner_adapter.login("b", server_password)["account"] == "admin"
    owner_ref = json.loads(owner_adapter.profile_path("b").read_bytes())["actor_sessions"]["admin"]["accounts"]["admin"]["credential_ref"]

    assert invoke(client, ["logout"]).code == 0
    agent_login = login(client, "analyst-pass-81", user="poolanalyst81")
    assert agent_login.code == 0, agent_login.err

    profile_path = client / "data" / "root" / "remotes" / "b.json"
    before_ops = profile_path.read_bytes()

    # Before build89 this was rejected by _authorize_command with "forbidden".
    signed = invoke(
        client,
        ["remote", "login", "b", "--username", "poolanalyst81", "--password-stdin"],
        stdin_text="analyst-pass-81\n",
    )
    assert signed.code == 0, signed.err

    shown = invoke(client, ["--json", "remote", "show", "b"])
    assert shown.code == 0, shown.err
    view = json.loads(shown.out)
    assert view["account"] == "poolanalyst81"
    assert set(view["accounts"]) == {"poolanalyst81"}
    assert "session_token" not in shown.out and "rses1_" not in shown.out
    assert view["state"] == "saved" and not view["selectable"]
    assert set(view["accounts"]["poolanalyst81"]) == {"account", "expires_at"}

    raw = json.loads(profile_path.read_text(encoding="utf-8"))
    assert raw["actor_sessions"]["poolanalyst81"]["account"] == "poolanalyst81"
    ref = raw["actor_sessions"]["poolanalyst81"]["accounts"]["poolanalyst81"]["credential_ref"]
    assert len(ref) == 64 and ref != owner_ref
    # The owner's bucket and active peer account were not touched.
    assert raw["actor_sessions"]["admin"]["account"] == "admin"
    assert raw["actor_sessions"]["admin"]["accounts"]["admin"]["credential_ref"] == owner_ref
    assert "session_token" not in raw and "rses1_" not in str(raw)

    before_inventory = profile_path.read_bytes()
    inventory = invoke(client, ["--json", "remote", "inventory", "b"])
    assert inventory.code == root_cli.EXIT_USAGE, (inventory.out, inventory.err)
    inventory_error = json.loads(inventory.err)["error"]
    assert inventory_error["code"] == "remote_management_removed"
    assert inventory_error["details"]["command"] == "remote.inventory"
    assert inventory_error["details"]["allowed"] == sorted(root_cli._ALLOWED_REMOTE_COMMANDS)
    assert profile_path.read_bytes() == before_inventory

    # `remote.use` is also allowed for an agent, but only within its own bucket.
    second = invoke(
        client,
        ["remote", "login", "b", "--username", "admin", "--password-stdin"],
        stdin_text=server_password + "\n",
    )
    assert second.code == 0, second.err
    switched = invoke(client, ["remote", "use", "b", "--account", "poolanalyst81"])
    assert switched.code == 0, switched.err
    assert json.loads(invoke(client, ["--json", "remote", "show", "b"]).out)[
        "account"
    ] == "poolanalyst81"
    raw = json.loads(profile_path.read_text(encoding="utf-8"))
    assert raw["actor_sessions"]["poolanalyst81"]["account"] == "poolanalyst81"
    assert raw["actor_sessions"]["admin"]["account"] == "admin"
    assert raw["actor_sessions"]["admin"]["accounts"]["admin"]["credential_ref"] == owner_ref

    # Admin-only profile operations remain denied to the ordinary account.
    remotes_dir = profile_path.parent
    before_names = sorted(p.name for p in remotes_dir.glob("*.json"))
    for argv in (
        ["remote", "add", "--name", "evil", "--target", "https://127.0.0.1:8443"],
        ["remote", "connect", "b"],
        ["remote", "remove", "b"],
    ):
        denied = invoke(client, argv)
        assert denied.code == root_cli.EXIT_AUTH, (argv, denied.code, denied.err)
        assert "forbidden" in denied.err, (argv, denied.err)
    assert sorted(p.name for p in remotes_dir.glob("*.json")) == before_names
    assert raw == json.loads(profile_path.read_text(encoding="utf-8"))
    removed = invoke(
        client,
        ["--json", "remote", "install", "b", "--kind", "library", "--file", str(tmp_path / "missing.whl")],
    )
    assert removed.code == root_cli.EXIT_USAGE, (removed.out, removed.err)
    removed_error = json.loads(removed.err)["error"]
    assert removed_error["code"] == "remote_management_removed"
    assert removed_error["details"]["command"] == "remote.install"

    # Successful sign-ins and switches still seal normal receipts attributed
    # to the agent; refused calls stay failed receipts and authorization audits.
    from operonsi.receipts import ReceiptStore

    receipt_docs = ReceiptStore(client / "data").list()
    logins = [
        row for row in receipt_docs
        if row.get("command") == "remote.login" and row.get("state") == "succeeded"
    ]
    assert logins
    assert all((row.get("executor") or {}).get("account") == "poolanalyst81" for row in logins)
    assert any(
        row.get("command") == "remote.use" and row.get("state") == "succeeded"
        and (row.get("executor") or {}).get("account") == "poolanalyst81"
        for row in receipt_docs
    )
    denied_commands = {"remote.add", "remote.connect", "remote.remove"}
    denied_docs = [row for row in receipt_docs if row.get("command") in denied_commands]
    assert len(denied_docs) == len(denied_commands)
    assert all(row.get("state") == "failed" for row in denied_docs)

    audit_lines = [
        json.loads(line)
        for line in (client / "data" / "audit" / "audit.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    denials = [entry for entry in audit_lines if entry.get("event") == "authorization-denied"]
    assert len(denials) == len(denied_commands)
    assert {entry.get("details", {}).get("capability") for entry in denials} == denied_commands
    assert all(entry.get("account") == "poolanalyst81" for entry in denials)
    assert before_ops != b""

def _targets_graph():
    return {
        "graph_id": "demo",
        "name": "Demo graph",
        "nodes": [
            {
                "id": "only",
                "operator": {
                    "library": {"name": "demo", "version": "1.0.0"},
                    "operator": "demo.only",
                },
                "params": {},
            }
        ],
        "edges": [],
    }


def _target_declaration():
    return {
        "title": "stub operator",
        "entry": "demo.operators",
        "params_schema": {"type": "object", "properties": {}},
        "outputs": [{"name": "result", "media_type": "application/json"}],
        "artifacts": [],
        "runtime": {"slot": {"name": "python", "protocol": 1}},
    }


def _target_resolver(name, version, operator):
    if (name, version, operator) == ("demo", "1.0.0", "demo.only"):
        return _target_declaration()
    return None


def test_root_targets_and_remote_asset_plans_use_the_web_actor(tmp_path):
    from fastapi.testclient import TestClient

    from operonsi.accounts import Accounts
    from operonsi.capsules import build as capsule_build
    from src.web.v0 import create_app

    client = tmp_path / "a"
    admin_password = bootstrap(client)
    server = tmp_path / "b"
    server_password = bootstrap(server)
    local_accounts = Accounts(client / "data", client / "secrets")
    local_accounts.create("analyst80", "agent", password="analyst-pass-1")
    server_accounts = Accounts(server / "data", server / "secrets")
    server_accounts.create("analyst80", "agent", password="analyst-pass-1")

    seed_graph(server / "data", _targets_graph(), created_by="admin")
    built = capsule_build.build_capsule(
        server / "data",
        "demo",
        created_by="admin",
        resolver=_target_resolver,
        created_at="2026-01-01T00:00:00Z",
    )
    owner_capsule = built["capsule_id"]

    adapter = RemoteAdapter(client, client / "data", actor="admin")
    adapter.add("lima80", "loopback", exec=loopback_exec(server), account="admin")
    assert adapter.login("lima80", server_password)["account"] == "admin"
    # No CLI session is saved here: /api/execute must bind through its bearer token.

    with TestClient(create_app(client)) as web:
        def web_headers(account, password):
            response = web.post(
                "/api/auth/login",
                json={"account": account, "password": password},
            )
            assert response.status_code == 200, response.text
            return {"Authorization": "Bearer " + response.json()["token"]}

        owner = web_headers("admin", admin_password)
        analyst = web_headers("analyst80", "analyst-pass-1")

        owner_response = web.post(
            "/api/execute", headers=owner, json={"command": "root.targets", "args": {}}
        )
        assert owner_response.status_code == 200, owner_response.text
        owner_body = owner_response.json()
        assert owner_body["ok"] is True, owner_body
        owner_row = next(
            row for row in owner_body["result"]["targets"] if row.get("name") == "lima80"
        )
        assert owner_row["ok"] is owner_row["selectable"] is False, owner_row
        assert owner_row["admin"] is False
        assert owner_row["account"] == "admin"
        assert owner_row["logged_in"] is True
        assert "rses1_" not in owner_response.text and "session_token" not in owner_response.text
        assert "connected" not in owner_row and "exec" not in owner_row
        from operonsi import mcp_server
        key = local_accounts.issue_mcp_key("admin")["key"]
        discovered = mcp_server.dispatch_tool(client, key, "root.targets", {})
        assert next(row for row in discovered["targets"] if not row["local"]) == owner_row
        public = mcp_server.dispatch_tool(client, key, "remote.show", {"name": "lima80"})
        assert public["state"] == "saved"
        assert all(owner_row[k] == v for k, v in public.items())
        before = adapter.profile_path("lima80").read_bytes()
        for granted in (False, True, False):
            server_accounts.set_compute_grant("admin", owner_row["root_id"], granted=granted, actor="admin")
            args = {"name": "lima80"}
            checked = mcp_server.dispatch_tool(client, key, "remote.check", args)
            response = web.post("/api/execute", headers=owner, json={"command": "remote.check", "args": args})
            assert response.json()["result"] == checked == {
                "name": "lima80", "root_id": owner_row["root_id"], "account": "admin", "signed_in": True,
                "compute_granted": granted, "analysis_submission": False, "quota": None, "cost": None,
                "plan_sent": False, "next_action": None,
            }
        assert adapter.profile_path("lima80").read_bytes() == before
        assert not (server / "data" / "incoming").exists()
        server_accounts.revoke_remote_session(adapter._session_for(adapter.get("lima80")))
        revoked = mcp_server.dispatch_tool(client, key, "remote.check", args)
        assert revoked["error"]["code"] == "remote_session_revoked" and "rses1_" not in str(revoked)
        assert "capsules" not in owner_row
        assert "libraries" not in owner_row
        assert "slots" not in owner_row
        assert "compute_nodes" not in owner_row

        analyst_response = web.post(
            "/api/execute", headers=analyst, json={"command": "root.targets", "args": {}}
        )
        assert analyst_response.status_code == 200, analyst_response.text
        analyst_body = analyst_response.json()
        assert analyst_body["ok"] is True, analyst_body
        analyst_row = next(
            row
            for row in analyst_body["result"]["targets"]
            if row.get("name") == "lima80"
        )
        assert analyst_row["admin"] is False
        assert analyst_row["logged_in"] is False
        assert analyst_row["account"] == ""
        assert analyst_row["accounts"] == {} and analyst_row["next_action"] == "remote.login"
        key = local_accounts.issue_mcp_key("analyst80")["key"]
        discovered = mcp_server.dispatch_tool(client, key, "root.targets", {})
        assert next(row for row in discovered["targets"] if not row["local"]) == analyst_row
        assert "capsules" not in analyst_row
        assert "libraries" not in analyst_row
        assert "slots" not in analyst_row
        assert "compute_nodes" not in analyst_row

        # Remote asset-plan administration is gone from Studio.  The old
        # owner path now sees the same server-side denial as everyone else.
        for headers in (owner, analyst):
            denied = web.get(
                "/api/asset-plans", params={"target": "lima80"}, headers=headers
            )
            assert denied.status_code == 403, denied.text
            assert denied.json()["error"]["code"] == "permission_denied"
        with pytest.raises(RemoteError) as caught:
            adapter.execute_named("lima80", "asset.plan.list", {})
        assert caught.value.code == "remote_method_forbidden"
        assert caught.value.details == {"method": "asset.plan.list"}
        assert capsule_build.load_capsule(server / "data", owner_capsule)["capsule_id"] == owner_capsule



def test_remote_capsule_management_is_forbidden_without_side_effects(tmp_path):
    from operonsi.capsules import build as capsule_build

    client, server, server_password = make_pair(tmp_path)
    seed_graph(server / "data", _targets_graph(), created_by="admin")
    built = capsule_build.build_capsule(
        server / "data",
        "demo",
        created_by="admin",
        resolver=_target_resolver,
        created_at="2026-01-01T00:00:00Z",
    )
    capsule_id = built["capsule_id"]
    adapter = RemoteAdapter(client, client / "data", actor="admin")
    adapter.add("b", "loopback", exec=loopback_exec(server), account="admin")
    assert adapter.login("b", server_password)["account"] == "admin"

    before = sorted(p.name for p in capsule_build.capsules_root(server / "data").glob("*.json"))
    for method, params in (
        ("capsule.build", {"graph": _targets_graph()}),
        ("capsule.list", {}),
        ("capsule.document", {"capsule_id": capsule_id}),
        ("capsule.remove", {"capsule_id": capsule_id}),
    ):
        with pytest.raises(RemoteError) as caught:
            adapter.execute_named("b", method, params)
        assert caught.value.code == "remote_method_forbidden", method
        assert caught.value.details == {"method": method}

    # The transport denial happened before any capsule handler could write the
    # target pool or pull a copy into the initiator's local pool.
    assert sorted(p.name for p in capsule_build.capsules_root(server / "data").glob("*.json")) == before
    assert capsule_build.load_capsule(server / "data", capsule_id)["capsule_id"] == capsule_id
    assert capsule_build.list_capsules(client / "data") == []


def test_remote_cli_remove_capsule_is_removed_and_keeps_server_capsule(tmp_path):
    from operonsi.capsules import build as capsule_build

    client, server, server_password = make_pair(tmp_path)
    seed_graph(server / "data", _targets_graph(), created_by="admin")
    built = capsule_build.build_capsule(
        server / "data",
        "demo",
        created_by="admin",
        resolver=_target_resolver,
        created_at="2026-01-01T00:00:00Z",
    )
    capsule_id = built["capsule_id"]
    adapter = RemoteAdapter(client, client / "data", actor="admin")
    adapter.add("b", "loopback", exec=loopback_exec(server), account="admin")
    assert adapter.login("b", server_password)["account"] == "admin"
    capsule_file = capsule_build.capsules_root(server / "data") / (capsule_id + ".json")
    assert capsule_file.exists()

    result = invoke(
        client,
        ["--json", "remote", "remove-capsule", "b", "--capsule", capsule_id],
    )
    assert result.code == root_cli.EXIT_USAGE, (result.out, result.err)
    error = json.loads(result.err)["error"]
    assert error["code"] == "remote_management_removed"
    assert error["details"]["command"] == "remote.remove-capsule"

    # The removed CLI command leaves the peer capsule (and its index entry)
    # exactly where it was; repeating it is still rejected before dispatch.
    assert capsule_file.exists()
    assert capsule_build.load_capsule(server / "data", capsule_id)["capsule_id"] == capsule_id
    again = invoke(client, ["--json", "remote", "remove-capsule", "b", "--capsule", capsule_id])
    assert again.code == root_cli.EXIT_USAGE
    assert json.loads(again.err)["error"]["code"] == "remote_management_removed"
    assert capsule_file.exists()


def test_remote_catalog_excludes_retired_work():
    from operonsi.command_catalog import load_commands

    commands = load_commands()
    remote = {command.id for command in commands if command.id.startswith("remote.")}
    assert remote == {
        "remote.add",
        "remote.check",
        "remote.connect",
        "remote.list",
        "remote.login",
        "remote.logout",
        "remote.remove",
        "remote.show",
        "remote.use",
    }
    for retired in (
        "remote.build-capsule",
        "remote.deploy-assets",
        "remote.deploy-plan",
        "remote.install",
        "remote.inventory",
        "remote.remove-capsule",
        "remote.uninstall-library",
        "remote.uninstall-slot",
    ):
        assert retired not in remote
    assert "remote.run" not in remote
    for command in commands:
        if command.id in remote | {"root.targets"}:
            help_text = " ".join([command.description, *(arg.help for arg in command.args)]).lower()
            assert not any(term in help_text for term in ("browser", "workspace_url", "workspace_link", "open_in_browser"))


@pytest.mark.parametrize(
    "verb",
    [
        "run",
        "build-capsule",
        "deploy-assets",
        "deploy-plan",
        "install",
        "inventory",
        "remove-capsule",
        "uninstall-library",
        "uninstall-slot",
    ],
)
def test_retired_remote_cli_verb_fails_with_access_check_guidance(tmp_path, verb):
    result = invoke(tmp_path, ["--json", "remote", verb])
    assert result.code == root_cli.EXIT_USAGE, (result.out, result.err)
    error = json.loads(result.err)["error"]
    assert error["code"] == "remote_management_removed"
    assert error["details"] == {
        "command": "remote." + verb,
        "allowed": sorted(root_cli._ALLOWED_REMOTE_COMMANDS),
    }
    assert "removed" in error["message"]
    assert "remote.check" in error["message"] and "No work was sent" in error["message"]
    assert "remote." + verb not in root_cli._ALLOWED_REMOTE_COMMANDS


@pytest.mark.parametrize("expires", ["", "junk", "2024-01-01T00:00:00Z", "2099-01-01T00:00:00"])
def test_unknown_or_stale_sign_in_does_not_send_a_capsule(tmp_path, monkeypatch, expires):
    adapter = adapter_for(tmp_path)
    profile = dict(name="b", channel="ssh", root_id="pinned", last_connected="2026-01-01T00:00:00Z",
                   account="a", session_saved=True, session_expires_at=expires)
    monkeypatch.setattr(adapter, "get", lambda name: profile)
    monkeypatch.setattr(adapter, "execute", lambda *a, **kw: pytest.fail("contacted peer"))
    row = public_profile(profile, can_connect=False)
    assert not row["selectable"] and row["next_action"] == "remote.login"
    with pytest.raises(RemoteError) as exc:
        adapter.execute_named("b", "run.start", {"capsule_document": {"private": True}})
    assert exc.value.code == "remote_method_forbidden"
    profile["root_id"] = ""
    assert public_profile(profile, can_connect=False)["next_action"] is None
    assert public_profile(profile, can_connect=True)["next_action"] == "remote.connect"


def test_ssh_saved_sign_in_never_starts_a_job_or_transfers_work(tmp_path, monkeypatch):
    adapter = adapter_for(tmp_path)
    profile = dict(name="lab", channel="ssh", ssh_host="worker", root_id="pinned",
                   last_connected="2026-01-01T00:00:00Z", account="alice", session_saved=True,
                   session_expires_at="2099-01-01T00:00:00Z")
    monkeypatch.setattr(adapter, "get", lambda name: profile)
    monkeypatch.setattr(adapter, "_command", lambda *_: pytest.fail("attempted SSH contact"))
    monkeypatch.setenv("OPERONSI_COMMAND_TASK_ID", "local-only")
    row = public_profile(profile, can_connect=False)
    assert row["logged_in"] and row["identity_verified"] and row["state"] == "saved"
    assert not row["selectable"] and row["next_action"] == "remote.check"
    params = {"capsule_document": {"private": True}}
    with pytest.raises(RemoteError) as denied:
        adapter.execute_named("lab", "run.start", params, expected_root_id="pinned", expected_account="alice")
    assert denied.value.code == "remote_method_forbidden"
    for method in ("run.start", "capsule.build", "capsule.document", "mailbox.put", "task.progress",
                   "root.inventory", "asset.deploy_plan", "analysis.run", "unknown"):
        for call in (adapter.execute, adapter.execute_named):
            with pytest.raises(RemoteError) as denied:
                call("lab", method, params)
            assert denied.value.code == "remote_method_forbidden"
            assert denied.value.exit_code == root_cli.EXIT_AUTH and "private" not in str(denied.value)
    for method, params in (
        ("root.info", {"plan": "private"}),
        ("compute.access", {"remote_session": "private"}),
        ("compute.access", {"capsule_document": {"private": True}}),
        ("auth.login", {"account": "alice", "password": "local", "plan": "private"}),
        ("auth.login", {"account": "alice", "password": {"private": True}}),
    ):
        with pytest.raises(RemoteError) as denied:
            adapter.execute("lab", method, params)
        assert denied.value.code == "invalid_request" and "private" not in str(denied.value)


def test_changed_peer_gets_no_credentials_or_capsule(tmp_path, monkeypatch):
    client, server, password = make_pair(tmp_path)
    adapter = RemoteAdapter(client, client / "data", actor="admin")
    adapter.add("b", "loopback", exec=loopback_exec(server), account="admin")
    adapter.login("b", password)
    requests = []

    def changed(command, **kwargs):
        requests.append(json.loads(kwargs["input"]))
        return subprocess.CompletedProcess(command, 0, b'{"ok":true,"result":{"root_id":"changed"}}', b'')

    monkeypatch.setattr(subprocess, "run", changed)
    for attempt in (lambda: adapter.login("b", password), lambda: adapter.check("b")):
        with pytest.raises(RemoteError) as exc:
            attempt()
        assert exc.value.code == "root_identity_mismatch"
    with pytest.raises(RemoteError) as exc:
        adapter.execute_named("b", "run.start", {"capsule_document": {"raw": 1}})
    assert exc.value.code == "remote_method_forbidden"
    assert requests == [{"method": "root.info", "params": {}}] * 2


def test_https_registration_requires_a_valid_origin_and_no_credentials(tmp_path):
    adapter = adapter_for(tmp_path)
    for endpoint in (None, "", "127.0.0.1:0", "127.1", "example:65536", "http://localhost", "https://lab:0", "https://lab:99999",
                     "https://lab/dir", "https://lab//", "https://lab/?", "https://lab/#x", "https://lab\n",
                     "https://0x7f000001", "https://127.1", "https://lab:080", "https://user:private@lab",
                     "https://lab\\other", "https://lab%2eexample", "https://0.0.0.0", "https://[::]"):
        with pytest.raises(RemoteError) as caught:
            adapter.add("lab", "https", target=endpoint)
        assert caught.value.code == "invalid_target" and "private" not in str(caught.value)
        legacy = public_profile(dict(channel="https", target=endpoint), can_connect=True)
        assert legacy["state"] == "unsupported" and legacy["next_action"] is None
        assert "service_address" not in legacy and "workspace_url" not in legacy
    for field in ("account", "ssh_host", "ssh_user", "identity", "exec", "remote_root", "password"):
        with pytest.raises(RemoteError) as caught:
            adapter.add("lab", "https", target="https://lab", **{field: "private"})
        assert caught.value.code == "invalid_target" and "private" not in str(caught.value)
    assert not adapter.list()
    stale = dict(channel="https", target="https://lab", account="private", session_saved=True,
                 accounts={"private": {}}, root_id="private", last_connected="private")
    view = public_profile(stale, can_connect=True)
    assert "private" not in str(view) and not view["selectable"] and not view["identity_verified"]
    assert view["service_address"] == "https://lab/" and view["state"] == "unverified"
    assert view["next_action"] == "remote.connect" and view["analysis_submission"] is False
    stale["target"] = "https://private/path"
    view = public_profile(stale, can_connect=True)
    assert "private" not in str(view) and view["state"] == "unsupported"


def test_saved_https_profile_retains_address_without_adopting_old_sign_in(tmp_path):
    adapter = adapter_for(tmp_path)
    path = adapter.profile_path("existing")
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = {"name": "existing", "channel": "https", "target": "https://Lab.Example:8443",
             "account": "stale", "root_id": "stale", "last_connected": "stale"}
    path.write_text(json.dumps(saved), encoding="utf-8")
    result = invoke(tmp_path, ["--json", "remote", "show", "existing"])
    assert result.code == 0 and "stale" not in result.out
    row = result.json()
    assert row["service_address"] == "https://lab.example:8443/"
    assert row["state"] == "unverified" and row["next_action"] is None and row["transport_supported"]
    assert row["logged_in"] is row["identity_verified"] is row["analysis_submission"] is False
    assert "workspace_url" not in row and not row["accounts"]
    assert json.loads(path.read_text(encoding="utf-8"))["target"] == saved["target"]


def test_no_ambiguous_target_or_url_credentials(tmp_path):
    adapter = adapter_for(tmp_path)
    for name, endpoint in [("local", "example.test"), ("b", "https://user:pass@example.test"),
                           ("c", "https://example.test/?key=secret")]:
        with pytest.raises(RemoteError):
            adapter.add(name, "https", target=endpoint)
    assert adapter.list() == []
    assert "StrictHostKeyChecking=yes" in adapter._command({"channel": "ssh", "ssh_host": "worker"})


@pytest.mark.parametrize("change, code", [
    ({"root_id": "changed"}, "remote_target_changed"),
    ({"account": "other"}, "remote_target_changed"),
    ({"compute_granted": 1}, "remote_protocol_error"),
    ({"analysis_submission": True}, "remote_protocol_error"),
    ({"extra": "private"}, "remote_protocol_error"),
    (None, "remote_session_revoked"),
])
def test_access_check_sends_only_sign_in_and_rejects_invalid_replies(tmp_path, monkeypatch, change, code):
    adapter = adapter_for(tmp_path)
    profile = dict(name="lab", channel="ssh", ssh_host="worker", root_id="pinned",
                   last_connected="2026-01-01T00:00:00Z", account="alice", session_saved=True,
                   session_expires_at="2099-01-01T00:00:00Z")
    monkeypatch.setattr(adapter, "get", lambda name: profile)
    monkeypatch.setattr(adapter, "_session_for", lambda profile: "private")
    monkeypatch.setenv("OPERONSI_COMMAND_TASK_ID", "local-only")
    requests = []

    def peer(command, **kwargs):
        requests.append(json.loads(kwargs["input"]))
        if len(requests) == 1:
            reply = {"ok": True, "result": {"root_id": "pinned"}}
        elif change is None:
            reply = {"ok": False, "error": {"code": code, "message": "private", "details": {"token": "private"}}}
        else:
            reply = {"ok": True, "result": {"root_id": "pinned", "account": "alice", "compute_granted": True,
                                            "analysis_submission": False, **change}}
        return subprocess.CompletedProcess(command, 0, json.dumps(reply).encode(), b"")

    monkeypatch.setattr(subprocess, "run", peer)
    with pytest.raises(RemoteError) as exc:
        adapter.check("lab")
    assert requests == [{"method": "root.info", "params": {}},
                        {"method": "compute.access", "params": {"remote_session": "private"}}]
    assert exc.value.code == code and "private" not in str(exc.value) + str(exc.value.details)


@pytest.fixture
def https_service(tmp_path, monkeypatch):
    import ssl
    from types import SimpleNamespace

    client = make_client(tmp_path)
    adapter = RemoteAdapter(client, client / "data", actor="admin")
    peer = SimpleNamespace(address="https://compute.example:8443/", pin="root:" + "a" * 32,
                           calls=[], replies=[], status=200)

    class Connection:
        def __init__(self, host, port, *, timeout, context):
            assert (host, port) == ("compute.example", 8443)
            assert 0 < timeout <= 15
            assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED

        def request(self, method, path, *, body, headers):
            assert method == "POST" and path == "/api/compute/access"
            assert headers["Content-Type"] == "application/json"
            request = json.loads(body)
            assert request.keys() == {"method", "params", "root_id"}
            action = request["method"]
            assert request["root_id"] == ("" if action == "root.info" else peer.pin)
            assert set(request["params"]) == {
                "root.info": set(), "auth.login": {"account", "password"}, "compute.access": {"remote_session"},
                "auth.logout": {"remote_session", "expected_root_id", "expected_account", "expected_expires_at"},
            }[action]
            peer.calls.append(action)

        def getresponse(self):
            self.status = peer.status
            return self

        def read(self, limit):
            assert 0 < limit <= 65537
            response = peer.replies.pop(0)
            if isinstance(response, bytes):
                return response[:limit]
            return json.dumps({"ok": True, "result": response}).encode()[:limit]

        def close(self):
            pass

    monkeypatch.setattr("operonsi.root_remote.http.client.HTTPSConnection", Connection)
    peer.info = {"root_id": peer.pin, "version": "1.0.0"}
    peer.access = {"root_id": peer.pin, "account": "worker", "compute_granted": False,
                   "analysis_submission": False}
    peer.login = dict(peer.access, session_token="rses1_" + "f" * 64, expires_at="2099-01-01T00:00:00Z")
    adapter.add("lab", "https", target=peer.address)
    assert not peer.calls
    return adapter, peer


def test_https_login_and_check_keep_permission_separate_from_the_session(https_service):
    adapter, peer = https_service
    peer.replies.extend([peer.info, peer.info, peer.login])
    connected = public_profile(adapter.connect("lab"), can_connect=True)
    assert connected["root_id"] == peer.pin and connected["identity_verified"]
    assert connected["next_action"] == "remote.login" and not connected["selectable"]
    result = adapter.login("lab", "disposable", username="worker", expected_root_id=peer.pin,
                           expected_service_address=peer.address)
    assert result == dict(peer.access, name="lab", accounts=["worker"], expires_at=peer.login["expires_at"])
    assert peer.calls == ["root.info", "root.info", "auth.login"]
    saved = adapter.profile_path("lab").read_text(encoding="utf-8")
    assert not any(field in saved for field in ("disposable", "rses1_", "compute_granted", "analysis_submission"))
    other = RemoteAdapter(adapter.root, adapter.data_root, actor="other")
    assert not other.get("lab")["accounts"]
    for granted in (True, False):
        view = public_profile(adapter.get("lab"), can_connect=False)
        assert view["state"] == "saved" and view["next_action"] == "remote.check"
        assert "compute_granted" not in view and not view["selectable"]
        peer.replies.extend([peer.info, dict(peer.access, compute_granted=granted)])
        check = adapter.check("lab", expected_root_id=peer.pin, expected_account="worker")
        assert check["signed_in"] and check["compute_granted"] is granted
        assert check["analysis_submission"] is check["plan_sent"] is False
        assert peer.calls[-2:] == ["root.info", "compute.access"]
    peer.replies.extend([peer.info, b'{"ok":false,"error":{"code":"remote_session_revoked"}}'])
    with pytest.raises(RemoteError) as revoked:
        adapter.check("lab")
    assert revoked.value.code == "remote_session_revoked"
    peer.replies.extend([peer.info, {"root_id": peer.pin, "account": "worker", "revoked": True}])
    signed_out = adapter.logout("lab", expected_root_id=peer.pin, expected_account="worker",
                                expected_expires_at=result["expires_at"])
    assert signed_out["remote_revoked"] and not adapter.get("lab")["accounts"]
    assert peer.calls[-2:] == ["root.info", "auth.logout"]


def test_https_requires_the_confirmed_address_and_identity_before_sign_in(https_service):
    adapter, peer = https_service
    peer.replies.append(peer.info)
    adapter.connect("lab")
    for pin, address in [(peer.pin, None), (None, peer.address), ("root:" + "b" * 32, peer.address),
                         (peer.pin, "https://elsewhere.example/")]:
        with pytest.raises(RemoteError) as changed:
            adapter.login("lab", "disposable", username="worker", expected_root_id=pin,
                          expected_service_address=address)
        assert changed.value.code == "remote_target_changed"
    for operation in ("workspace.files", "task.progress", "analysis.submit", "auth.logout"):
        with pytest.raises(RemoteError) as forbidden:
            adapter.execute_named("lab", operation)
        assert forbidden.value.code == "remote_method_forbidden"
    assert peer.calls == ["root.info"]
    peer.replies.append(dict(peer.info, root_id="root:" + "c" * 32))
    with pytest.raises(RemoteError) as changed:
        adapter.login("lab", "disposable", username="worker")
    assert changed.value.code == "root_identity_mismatch" and peer.calls == ["root.info"] * 2
    assert not adapter.get("lab")["accounts"]


def test_https_requires_a_bounded_successful_service_reply_and_exact_grant(https_service):
    adapter, peer = https_service
    peer.status = 307
    with pytest.raises(RemoteError) as redirect:
        adapter.connect("lab")
    assert redirect.value.code == "remote_protocol_error" and peer.calls == ["root.info"]
    peer.status = 200
    for response in (b" " * 70000, b'{"ok":true,"ok":false}', b"invalid",
                     dict(peer.info, root_id="not-a-root"), dict(peer.info, extra=True)):
        peer.replies.append(response)
        with pytest.raises(RemoteError) as invalid:
            adapter.connect("lab")
        assert invalid.value.code == "remote_protocol_error" and not adapter.get("lab")["root_id"]
    peer.replies.append(peer.info)
    adapter.connect("lab")
    for change in ({"compute_granted": 1}, {"analysis_submission": True}, {"root_id": "root:" + "d" * 32},
                   {"account": "unconfirmed"}, {"expires_at": "2001-01-01T00:00:00Z"}, {"extra": True}):
        peer.replies.extend([peer.info, dict(peer.login, **change)])
        with pytest.raises(RemoteError) as invalid:
            adapter.login("lab", "disposable", username="worker")
        assert invalid.value.code == "remote_protocol_error" and not adapter.get("lab")["accounts"]
    peer.replies.extend([peer.info, b'{"ok":false,"error":{"code":"invalid_credentials"}}'])
    with pytest.raises(RemoteError) as denied:
        adapter.login("lab", "disposable", username="worker")
    assert denied.value.code == "invalid_credentials" and not adapter.get("lab")["accounts"]
