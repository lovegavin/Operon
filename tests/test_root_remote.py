"""End-to-end tests for remote root profiles and the exec channel.

The suite builds two independent data roots inside ``tmp_path``:

* **A** - the client root that owns a ``loopback`` remote profile pointing at B.
* **B** - the server root that hosts plans and accepts submissions from an
  authenticated account.

The loopback transport is a real subprocess running ``operon __remote-exec``,
so the tests exercise the same JSON-over-stdio protocol as the SSH channel.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys

import pytest

from operon import root_cli
from operon.mailbox import Mailbox
from operon.root_loop import RootLoop
from operon.root_remote import RemoteAdapter, RemoteError

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GRAPH = {
    "graph_id": "g1",
    "nodes": [],
    "edges": [],
    "slot_version": "1.0",
    "asset_plan": {},
}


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

    return "env PYTHONPATH=%s %s -m operon.root_cli --root %s __remote-exec" % (
        shlex.quote(REPO),
        shlex.quote(sys.executable),
        shlex.quote(str(server_root)),
    )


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


def submit_with_origin(mailbox, root_id_value, plan_id, capsule_id=None):
    """Write an envelope into B's inbox exactly as a remote put would."""

    payload = {"kind": "save", "graph": GRAPH}
    if capsule_id is not None:
        payload["capsule_id"] = capsule_id
    return mailbox.submit(
        "graph",
        "1",
        "graph",
        payload,
        actor={"account": "admin", "role": "admin"},
        channel="remote",
        remote="a",
        plan_id=plan_id,
        origin_extra={"account": "admin", "root_id": root_id_value},
    )


def write_plan(tmp_path, name="plan.json", **extra):
    payload = {"kind": "save", "graph": GRAPH}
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


def test_offline_channels_are_stored_but_unsupported(tmp_path):
    client = make_client(tmp_path)
    adapter = adapter_for(client)

    https = adapter.add("h", "https", account="admin", created_by="test")
    assert https["channel"] == "https"
    assert https["root_id"] == ""
    vpn = adapter.add("v", "vpn", account="admin", created_by="test")
    assert vpn["channel"] == "vpn"

    with pytest.raises(RemoteError) as caught:
        adapter.probe("h")
    assert caught.value.code == "remote_unsupported_channel"
    assert caught.value.exit_code == 5

    got = invoke(client, ["remote", "connect", "--name", "v"])
    assert got.code == 5
    assert "remote_unsupported_channel" in got.err

    listed = invoke(client, ["--json", "remote", "list"])
    assert listed.code == 0, listed.err
    assert [item["name"] for item in listed.json()["profiles"]] == ["h", "v"]


def test_remote_cli_add_show_list_remove(tmp_path):
    client, server, _server_password = make_pair(tmp_path)
    command = loopback_exec(server)

    added = invoke(
        client,
        [
            "--json",
            "remote",
            "add",
            "--name",
            "b",
            "--channel",
            "loopback",
            "--exec",
            command,
            "--account",
            "admin",
        ],
    )
    assert added.code == 0, added.err
    profile = added.json()
    assert profile["root_id"] == adapter_for(server).local_root_id()

    shown = invoke(client, ["--json", "remote", "show", "b"])
    assert shown.code == 0, shown.err
    assert shown.json()["channel"] == "loopback"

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

    no_exec = invoke(
        client,
        ["remote", "add", "--name", "l", "--channel", "loopback", "--account", "admin"],
    )
    assert no_exec.code == 2
    assert "invalid_exec" in no_exec.err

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
            "--channel",
            "loopback",
            "--exec",
            loopback_exec(client),
            "--account",
            "admin",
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
        [sys.executable, "-m", "operon.root_cli", "--root", str(server), "__remote-exec"],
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
    assert missing["error"]["code"] == "remote_unknown_method"


# -- mailbox put -------------------------------------------------------


def test_mailbox_put_remote_is_recorded_and_executed(tmp_path):
    client, server, server_password = make_pair(tmp_path)
    adapter_for(client).add(
        "b", "loopback", exec=loopback_exec(server), account="admin"
    )
    signed_in = remote_login(client, "b", server_password)
    assert signed_in.code == 0, signed_in.err
    stored = json.loads(
        (client / "data" / "root" / "remotes" / "b.json").read_text(encoding="utf-8")
    )
    assert stored["session_token"].startswith("rses1_")
    assert stored["session_expires_at"]
    client_id = adapter_for(client).local_root_id()

    plan = write_plan(tmp_path)
    put = invoke(
        client,
        ["--json", "mailbox", "put", "--module", "graph", "--version", "1",
         "--file", str(plan), "--kind", "graph", "--remote", "b"],
    )
    assert put.code == 0, put.err
    summary = put.json()
    plan_id = summary["plan_id"]
    assert summary["remote"] == "b"
    assert summary["actor"]["account"] == "admin"

    inbox = Mailbox(server / "data").list("graph", "1", "inbox")
    assert [item["plan_id"] for item in inbox] == [plan_id]
    assert inbox[0]["origin"]["root_id"] == client_id
    assert inbox[0]["origin"]["account"] == "admin"
    assert inbox[0]["origin"]["remote"] == "b"
    assert inbox[0]["origin"]["channel"] == "remote"

    loop = RootLoop(server, interval=0.01)
    assert loop.run_once() == 1
    receipt = receipt_for(Mailbox(server / "data"), plan_id)
    assert receipt["status"] == "ok"
    assert receipt["detail"]["status"] == "succeeded"
    assert sorted((server / "data" / "graphs" / "g1").glob("*.json"))


def test_receipt_get_and_module_list_over_the_channel(tmp_path):
    client, server, _server_password = make_pair(tmp_path)
    adapter = adapter_for(client)
    adapter.add("b", "loopback", exec=loopback_exec(server), account="admin")
    client_id = adapter.local_root_id()

    modules = adapter.execute_named("b", "module.list", {})
    assert "graph" in json.dumps(modules)

    mailbox = Mailbox(server / "data")
    submit_with_origin(mailbox, client_id, "plan-channel")
    assert RootLoop(server, interval=0.01).run_once() == 1

    receipt = adapter.execute_named("b", "receipt.get", {"plan_id": "plan-channel"})
    assert receipt["plan_id"] == "plan-channel"
    assert receipt["status"] == "ok"

    with pytest.raises(RemoteError) as caught:
        adapter.execute_named("b", "receipt.get", {"plan_id": "no-such-plan"})
    assert caught.value.code == "receipt_unknown"
    assert caught.value.exit_code == 4


def test_remote_mailbox_put_without_a_remote_session_is_rejected(tmp_path):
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
    assert caught.value.code == "remote_session_invalid"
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


