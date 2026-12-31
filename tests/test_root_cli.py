"""Tests for the OperonSI root command line.

Every test uses its own temporary root directory, so the suite never touches
the real ``~/.operonsi`` state.
"""

import contextlib
import io
import json
import os
import stat
import sys

import pytest

from operonsi import root_cli


class Result:
    def __init__(self, code, out, err):
        self.code = code
        self.out = out
        self.err = err


def invoke(root, argv, stdin_text=None):
    """Run one CLI command in-process and capture stdout/stderr."""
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


def mint_token(root):
    token_file = root / "bootstrap.token"
    result = invoke(root, ["account", "bootstrap-token", "--token-file", str(token_file)])
    assert result.code == 0, result.err
    assert token_file.is_file()
    return token_file


def bootstrap(root, user="admin"):
    token_file = mint_token(root)
    result = invoke(
        root,
        ["account", "bootstrap", "--user", user, "--token-file", str(token_file)],
    )
    assert result.code == 0, result.err
    for line in result.out.splitlines():
        if line.startswith("One-time password:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError("bootstrap did not print a one-time password: %r" % result.out)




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


def login(root, password, user="admin"):
    result = invoke(
        root,
        ["login", "--user", user, "--password-stdin"],
        stdin_text=password + "\n",
    )
    return result


def test_bootstrap_only_succeeds_once(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert password
    assert (root / "data" / "accounts" / "accounts.json").is_file()

    again = invoke(root, ["account", "bootstrap"])
    assert again.code == 4
    assert "already_initialized" in again.err
    assert password not in again.err


def test_login_wrong_password_then_success(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)

    wrong = login(root, "definitely-not-the-password")
    assert wrong.code == 3
    assert "invalid_credentials" in wrong.err
    assert not (root / "data" / "root" / "session.json").exists()

    good = login(root, password)
    assert good.code == 0, good.err
    assert password not in good.out
    session_path = root / "data" / "root" / "session.json"
    session = json.loads(session_path.read_text(encoding="utf-8"))
    assert session["username"] == "admin"
    assert session["role"] == "owner"
    assert session["token"]
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(session_path).st_mode) == 0o600


def test_mailbox_put_requires_login_and_ls_after_login(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"kind": "env-status"}), encoding="utf-8")

    denied = invoke(
        root,
        ["mailbox", "put", "--module", "env", "--version", "1", "--file", str(plan)],
    )
    assert denied.code == 3
    assert "not_logged_in" in denied.err
    assert not any((root / "data" / "mailbox").glob("**/*.json"))

    assert login(root, password).code == 0
    submitted = invoke(
        root,
        [
            "--json",
            "mailbox",
            "put",
            "--module",
            "env",
            "--version",
            "1",
            "--file",
            str(plan),
        ],
    )
    assert submitted.code == 0, submitted.err
    payload = json.loads(submitted.out)
    plan_id = payload["plan_id"]
    assert plan_id
    assert payload["kind"] == "env-status"
    assert payload["actor"]["account"] == "admin"
    inbox = root / "data" / "mailbox" / "env" / "1" / "inbox"
    envelopes = list(inbox.glob("*.json"))
    assert envelopes
    assert any(
        json.loads(item.read_text(encoding="utf-8"))["plan_id"] == plan_id
        for item in envelopes
    )

    listing = invoke(
        root,
        ["--json", "mailbox", "ls", "--module", "env", "--version", "1"],
    )
    assert listing.code == 0, listing.err
    listed = json.loads(listing.out)
    assert [item["plan_id"] for item in listed["plans"]] == [plan_id]
    assert listed["plans"][0]["actor"]["account"] == "admin"
    assert listed["state"] == "inbox"

    human = invoke(root, ["mailbox", "ls", "--module", "env", "--version", "1"])
    assert human.code == 0
    assert plan_id in human.out


def test_module_list_and_help(tmp_path):
    root = tmp_path / "root"
    anonymous = invoke(root, ["--json", "module", "list"])
    assert anonymous.code == 3 and "not_logged_in" in anonymous.err
    assert login(root, bootstrap(root)).code == 0
    listing = invoke(root, ["--json", "module", "list"])
    assert listing.code == 0, listing.err
    payload = json.loads(listing.out)
    assert payload["modules"]
    assert "operonsi module help <module>" in invoke(root, ["module", "help"]).out
    first = payload["modules"][0]
    assert first["module"]
    assert first["version"]

    help_result = invoke(
        root,
        ["module", "help", first["module"], "--version", first["version"]],
    )
    assert help_result.code == 0, help_result.err
    assert first["module"] in help_result.out

    described = invoke(root, ["--json", "module", "describe", first["module"]])
    assert described.code == 0, described.err
    assert json.loads(described.out)["module"] == first["module"]

    human = invoke(root, ["module", "list"])
    assert human.code == 0
    assert "MODULE" in human.out
    assert first["module"] in human.out

    missing = invoke(root, ["module", "help", "no-such-module-xyz"])
    assert missing.code == 4
    assert "module_unknown" in missing.err


def test_root_mode_cannot_be_changed_by_an_application_role(tmp_path):
    root = tmp_path / "root"
    default = invoke(root, ["--json", "root", "mode"])
    assert default.code == 3 and "not_logged_in" in default.err
    assert login(root, bootstrap(root)).code == 0
    for options in ([], ["public"], ["public", "--confirm-external"], ["loopback"]):
        result = invoke(root, ["root", "mode", *options])
        assert result.code == 3 and "forbidden" in result.err
        assert not (root / "data" / "root" / "mode.json").exists()
    status = invoke(root, ["--json", "root", "status"])
    assert json.loads(status.out)["mode"] == "loopback"


def test_remote_add_list_show_remove_and_connect(tmp_path, monkeypatch):
    root = tmp_path / "root"
    unauthenticated = invoke(root, ["remote", "list"])
    assert unauthenticated.code == 3 and "not_logged_in" in unauthenticated.err
    assert login(root, bootstrap(root)).code == 0
    added = invoke(
        root,
        [
            "--json",
            "remote",
            "add",
            "--name",
            "prod",
            "--target",
            "https://Lab.Example:8443",
        ],
    )
    assert added.code == 0, added.err
    profile = json.loads(added.out)
    assert profile["name"] == "prod"
    assert profile["channel"] == "https"
    assert profile["root_id"] == ""
    assert profile["service_address"] == "https://lab.example:8443/"
    assert profile["next_action"] == "remote.connect" and "workspace_url" not in profile
    assert profile["transport_supported"] and not profile["analysis_submission"]
    assert not profile["identity_verified"] and not profile["logged_in"]
    assert profile["account"] == ""
    assert profile["accounts"] == {}
    assert "session_token" not in profile
    assert profile["state"] == "unverified" and not profile["selectable"]

    assert not (root / "data" / "root" / "remotes").exists()
    profiles_path = root_cli.RemoteAdapter(root, root / "data", "admin").profile_path("prod")
    document = json.loads(profiles_path.read_text(encoding="utf-8"))["connections"]["prod"]
    assert document["account"] == "" and document["target"] == profile["service_address"]
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(profiles_path).st_mode) == 0o600

    listed = invoke(root, ["--json", "remote", "list"])
    assert listed.code == 0, listed.err
    assert json.loads(listed.out)["profiles"] == [profile]

    shown = invoke(root, ["--json", "remote", "show", "--name", "prod"])
    assert shown.code == 0, shown.err
    assert json.loads(shown.out) == profile
    for command in (["remote", "show", "prod"], ["remote", "list"]):
        text = invoke(root, command).out
        assert "lab.example:8443" in text and "unverified" in text
        assert "browser" not in text.lower() and "https://" not in text

    def unavailable(*args, **kwargs):
        raise root_cli.RemoteError("remote_unreachable", "offline")

    monkeypatch.setattr(root_cli.RemoteAdapter, "probe", unavailable)
    connect = invoke(root, ["remote", "connect", "--name", "prod"])
    assert connect.code == 5
    assert "remote_unreachable" in connect.err

    targets = invoke(root, ["root", "targets"]).out
    assert "lab.example:8443" in targets and "submission unavailable" in targets
    assert "browser" not in targets.lower() and "https://" not in targets
    monkeypatch.setattr(root_cli.RootApp, "_read_password_line", lambda *a, **kw: pytest.fail("password prompt"))
    for action in (["login", "prod"], ["check", "prod"], ["use", "prod", "--account", "alice"]):
        refused = invoke(root, ["remote", *action])
        assert refused.code == 4 and "remote_unverified" in refused.err, refused.err
        assert "remote.connect" in refused.err and "browser" not in refused.err.lower()

    removed = invoke(root, ["remote", "remove", "--name", "prod"])
    assert removed.code == 0, removed.err
    empty = invoke(root, ["--json", "remote", "list"])
    assert json.loads(empty.out)["profiles"] == []
    missing = invoke(root, ["remote", "show", "--name", "prod"])
    assert missing.code == 4
    assert "remote_unknown" in missing.err


def test_remote_add_validates_channel_fields(tmp_path):
    root = tmp_path / "root"

    assert login(root, bootstrap(root)).code == 0
    help_text = invoke(root, ["remote", "add", "--help"]).out
    assert "{https}" in help_text and "--target" in help_text
    assert not any(word in help_text.lower() for word in ("loopback", "vpn", "--exec", "ssh"))
    for options in (["--channel", "ssh"], ["--channel", "loopback"], ["--channel", "vpn"],
                    ["--exec", "unused"], ["--ssh-host", "example.test"]):
        refused = invoke(root, ["remote", "add", "--name", "b", "--target", "https://lab.example", *options])
        assert refused.code == 2 and refused.err
    bad_name = invoke(root, ["remote", "add", "--name", "bad name", "--target", "https://lab.example"])
    assert bad_name.code == 2 and "invalid_name" in bad_name.err
    assert json.loads(invoke(root, ["--json", "remote", "list"]).out)["profiles"] == []


def test_json_output_never_contains_password_or_token(tmp_path):
    root = tmp_path / "root"
    token_file = mint_token(root)
    created = invoke(
        root,
        ["--json", "account", "bootstrap", "--token-file", str(token_file)],
    )
    assert created.code == 0, created.err
    payload = json.loads(created.out)
    assert payload["account"]["username"] == "admin"
    assert "password" not in payload
    password_line = [
        line for line in created.err.splitlines() if "one-time password" in line.lower()
    ]
    assert password_line
    password = password_line[0].rsplit(": ", 1)[1].strip()
    assert password not in created.out

    logged_in = invoke(
        root,
        ["--json", "login", "--user", "admin", "--password-stdin"],
        stdin_text=password + "\n",
    )
    assert logged_in.code == 0, logged_in.err
    assert json.loads(logged_in.out)["logged_in"] is True
    assert "token" not in logged_in.out
    assert password not in logged_in.out

    profile = invoke(root, ["--json", "profile"])
    assert profile.code == 0, profile.err
    body = json.loads(profile.out)
    assert body["username"] == "admin"
    assert body["role"] == "owner"
    assert "token" not in profile.out


def test_profile_requires_login_and_logout_clears_session(tmp_path):
    root = tmp_path / "root"
    assert invoke(root, ["profile"]).code == 3

    password = bootstrap(root)
    assert login(root, password).code == 0
    assert invoke(root, ["profile"]).code == 0

    logged_out = invoke(root, ["logout"])
    assert logged_out.code == 0, logged_out.err
    assert not (root / "data" / "root" / "session.json").exists()
    assert invoke(root, ["profile"]).code == 3
    assert invoke(root, ["logout"]).code == 3


def test_account_lifecycle(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0

    from operonsi.accounts import Accounts

    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("bob", role="agent")
    accounts.create("other_admin", role="admin")
    for command in ("create", "disable", "enable"):
        ticket = invoke(root, ["elevated", "issue", "--purpose", "account." + command, "--password-stdin"],
                        stdin_text=password + "\n")
        assert ticket.code == 3 and "forbidden" in ticket.err
        target = "another" if command == "create" else "bob"
        denied = invoke(root, ["account", command, target])
        assert denied.code == 3 and "forbidden" in denied.err
    listed = invoke(root, ["--json", "account", "list"])
    rows = json.loads(listed.out)["accounts"]
    assert [item["username"] for item in rows] == ["admin", "bob"]
    assert set(rows[1]) == {"username", "role", "status", "created_at"}
    for command in ("reset", "delete"):
        denied = invoke(root, ["--ticket", issue_ticket(root, password, "account." + command),
                               "account", command, "other_admin"])
        assert denied.code != 0
        assert accounts.list(only="other_admin")[0]["role"] == "admin"
    reset = invoke(root, ["--ticket", issue_ticket(root, password, "account.reset"),
                          "--json", "account", "reset", "bob"])
    assert reset.code == 0 and json.loads(reset.out)["password_created"]
    assert json.loads(reset.out)["password_delivery"] == "stderr"
    deleted = invoke(
        root,
        [
            "--ticket",
            issue_ticket(root, password, "account.delete"),
            "account",
            "delete",
            "bob",
        ],
    )
    assert deleted.code == 0, deleted.err
    after = [item["username"] for item in json.loads(invoke(root, ["--json", "account", "list"]).out)["accounts"]]
    assert after == ["admin"]
    missing = invoke(
        root,
        [
            "--ticket",
            issue_ticket(root, password, "account.delete"),
            "account",
            "delete",
            "bob",
        ],
    )
    assert missing.code == 4


def test_account_password_change(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0

    changed = invoke(
        root,
        ["account", "password"],
        stdin_text="%s\nnew-password-123\nnew-password-123\n" % password,
    )
    assert changed.code == 0, changed.err
    assert not (root / "data" / "root" / "session.json").exists()

    assert login(root, password).code == 3
    assert login(root, "new-password-123").code == 0


def test_root_status_and_audit(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0
    status = invoke(root, ["--json", "root", "status"])
    assert status.code == 0, status.err
    payload = json.loads(status.out)
    assert payload["accounts"] == 1
    assert payload["modules"] >= 1
    assert payload["mode"] == "loopback"
    assert payload["mailbox_backlog"] == 0

    audit = invoke(root, ["--json", "root", "audit"])
    assert audit.code == 3 and "forbidden" in audit.err
    assert "entries" not in audit.out


def test_host_status_reports_a_stopped_host(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0
    result = invoke(root, ["host", "status", "--json"])
    assert result.code == 0, result.err
    payload = json.loads(result.out)
    assert payload["root"] == str(root)
    assert payload["running"] is False
    assert payload["state"] == "stopped"
    assert payload["pending"] == []


def test_host_run_cannot_drain_a_plan_as_an_application_owner(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0
    plan = {
        "schema": "envelope/1",
        "kind": "env-status",
        "payload": {},
    }
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    put = invoke(
        root,
        ["mailbox", "put", "--module", "env", "--version", "1", "--file", str(plan_file)],
    )
    assert put.code == 0, put.err
    result = invoke(root, ["host", "run", "--once"])
    assert result.code == 3 and "forbidden" in result.err
    status = invoke(root, ["host", "status", "--json"])
    assert status.code == 0, status.err
    state = json.loads(status.out)
    assert state["running"] is False and state["state"] == "stopped"
    pending = invoke(root, ["--json", "mailbox", "ls"])
    assert pending.code == 0 and "env-status" in pending.out


def test_host_service_install_cannot_reach_the_service_manager(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from operonsi import host_service

    monkeypatch.setattr(host_service, "current_platform", lambda: "windows")
    calls = []

    def fake_run(argv):
        calls.append(list(argv))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(host_service, "_run", fake_run)

    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0
    ticket = invoke(root, ["elevated", "issue", "--purpose", "host.service", "--password-stdin"],
                    stdin_text=password + "\n")
    assert ticket.code == 3 and "forbidden" in ticket.err
    result = invoke(root, ["host", "service", "install"])
    assert result.code == 3 and "forbidden" in result.err
    assert not calls


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_shows_how_to_find_a_compute_root_before_setup(tmp_path, flag):
    root = tmp_path / "unconfigured"
    for args in ([flag], ["--json", flag], ["help"]):
        result = invoke(root, args)
        assert result.code == 0 and not result.err
        text = json.loads(result.out)["tree"] if "--json" in args else result.out
        assert "root targets" in text and "analysis review --capsule" in text
        assert "remote login NAME --username" in text
        assert not root.exists()
    help_text = invoke(root, ["remote", "logout", "--help"])
    assert "running" in help_text.out and "HTTPS" in help_text.out


@pytest.mark.parametrize("family,verbs", [
    ("asset", ["add", "list", "remove", "resolve", "status"]),
    ("capsule", ["list"]),
    ("env", ["status"]),
    ("graph", ["list", "show"]),
    ("run", ["journal", "status"]),
])
def test_family_help_uses_builtin_commands_before_setup(tmp_path, family, verbs):
    root = tmp_path / "unconfigured"
    for flag in ("--help", "-h", "help"):
        result = invoke(root, [family, flag])
        assert result.code == 0 and not result.err
        assert all("usage: operonsi %s %s" % (family, verb) in result.out for verb in verbs)
        if family in ("graph", "capsule", "run"):
            assert "historical" in result.out
    detail = invoke(root, ["--json", family, "--help"])
    assert detail.code == 0 and not detail.err
    assert json.loads(detail.out) == {"module": family, "commands": verbs, "tree": result.out.rstrip()}
    for verb in verbs:
        result = invoke(root, [family, verb, "-h"])
        assert result.code == 0 and not result.err
        assert result.out.count("usage:") == 1 and "usage: operonsi %s %s" % (family, verb) in result.out
        detail = invoke(root, [family, verb, "--help", "--json"])
        assert json.loads(detail.out) == {"module": family, "commands": [verb], "tree": result.out.rstrip()}
    assert not root.exists()


def test_family_help_rejects_retired_verbs_and_keeps_execution_checks(tmp_path):
    root = tmp_path / "root"
    for family, verb in (("capsule", "build"), ("graph", "save"), ("run", "start"), ("env", "install")):
        result = invoke(root, [family, verb, "--help", "--json"])
        assert result.code == root_cli.EXIT_TARGET and not result.out
        assert json.loads(result.err)["error"]["code"] == "unknown_command"
    assert not root.exists()
    bootstrap(root)
    for args in (["graph", "list"], ["capsule", "list"], ["run", "status", "--run", "example"]):
        denied = invoke(root, args)
        assert denied.code == root_cli.EXIT_AUTH and "not_logged_in" in denied.err


@pytest.mark.parametrize("args", [
    ("analysis", "discover"), ("analysis", "build-files"),
    ("analysis", "result"), ("analysis", "export"),
    ("remote", "login"), ("root", "targets"),
])
def test_command_usage_uses_the_installed_launcher_before_setup(tmp_path, args):
    root = tmp_path / "unconfigured"
    result = invoke(root, [*args, "--help"])
    assert result.code == 0 and not result.err
    assert result.out.startswith("usage: operonsi " + " ".join(args) + " ")
    assert not root.exists()


def test_help_and_usage_errors(tmp_path):
    root = tmp_path / "root"
    help_result = invoke(root, ["help"])
    assert help_result.code == 0
    assert "account" in help_result.out
    assert "mailbox" in help_result.out
    assert "remote" in help_result.out

    unknown = invoke(root, ["not-a-command"])
    assert unknown.code == 4
    assert "unknown_command" in unknown.err

    no_args = invoke(root, [])
    assert no_args.code == 2
    assert "OperonSI root commands" in no_args.out


def test_mailbox_put_rejects_non_object_and_bad_json(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0

    array_plan = tmp_path / "array.json"
    array_plan.write_text("[1, 2, 3]", encoding="utf-8")
    rejected = invoke(
        root,
        ["mailbox", "put", "--module", "run", "--version", "1", "--file", str(array_plan)],
    )
    assert rejected.code == 2
    assert "invalid_payload" in rejected.err

    bad_plan = tmp_path / "bad.json"
    bad_plan.write_text("{not json", encoding="utf-8")
    malformed = invoke(
        root,
        ["mailbox", "put", "--module", "run", "--version", "1", "--file", str(bad_plan)],
    )
    assert malformed.code == 2
    assert "invalid_payload" in malformed.err

    missing = invoke(
        root,
        ["mailbox", "put", "--module", "run", "--version", "1", "--file", str(tmp_path / "nope.json")],
    )
    assert missing.code == 2
    assert "invalid_file" in missing.err


def test_global_options_may_appear_anywhere(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    result = invoke(
        root,
        ["login", "--user", "admin", "--password-stdin", "--json"],
        stdin_text=password + "\n",
    )
    assert result.code == 0, result.err
    assert json.loads(result.out)["logged_in"] is True



def test_auth_aliases_mirror_the_top_level_session_commands(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    signed_in = invoke(
        root,
        ["auth", "login", "--user", "admin", "--password-stdin"],
        stdin_text=password + "\n",
    )
    assert signed_in.code == 0, signed_in.err
    profile = invoke(root, ["auth", "profile"])
    assert profile.code == 0
    assert "admin" in profile.out
    assert password not in profile.out
    assert invoke(root, ["auth", "logout"]).code == 0
    assert invoke(root, ["auth", "profile"]).code == 3


def test_elevated_ticket_requires_the_password_and_can_be_revoked(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0

    wrong = invoke(
        root,
        ["elevated", "issue", "--purpose", "account.delete", "--password-stdin"],
        stdin_text="not-the-password\n",
    )
    assert wrong.code == 3
    assert "invalid_credentials" in wrong.err

    issued = invoke(
        root,
        ["elevated", "issue", "--purpose", "account.delete", "--password-stdin", "--json"],
        stdin_text=password + "\n",
    )
    assert issued.code == 0, issued.err
    payload = json.loads(issued.out)
    assert payload["token"]
    assert payload["token_id"]
    assert payload["purpose"] == "account.delete"

    from operonsi.accounts import Accounts, AccountsError

    for args in (["list"], ["revoke", payload["token_id"]]):
        denied = invoke(root, ["elevated", *args])
        assert denied.code == 3 and "forbidden" in denied.err
        assert payload["token_id"] not in denied.out
    accounts = Accounts(root / "data", root / "secrets")
    assert accounts.revoke_elevated(payload["token_id"])
    assert accounts.revoke_elevated(payload["token_id"])
    with pytest.raises(AccountsError) as revoked:
        accounts.consume_elevated(payload["token"], "account.delete")
    assert revoked.value.code == "invalid_elevated"
    with pytest.raises(AccountsError) as unknown:
        accounts.revoke_elevated("no-such-ticket")
    assert unknown.value.code == "token_unknown"


def test_mcp_token_issue_list_and_revoke(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0

    issued = invoke(root, ["mcp-token", "issue", "--account", "admin", "--days", "7", "--json"])
    assert issued.code == 0, issued.err
    payload = json.loads(issued.out)
    assert payload["key"].startswith("mcp.")
    assert payload["account"] == "admin"
    key_id = payload["key_id"]

    listed = invoke(root, ["mcp-token", "list", "--json"])
    assert listed.code == 0
    assert key_id in listed.out

    assert invoke(root, ["mcp-token", "revoke", key_id]).code == 0
    active = invoke(root, ["mcp-token", "list", "--json"])
    assert key_id not in active.out
    everything = invoke(root, ["mcp-token", "list", "--all", "--json"])
    assert key_id in everything.out


def test_mcp_token_issue_without_session_is_denied(tmp_path):
    root = tmp_path / "root"
    bootstrap(root)
    denied = invoke(root, ["mcp-token", "issue", "--account", "admin"])
    assert denied.code == 3
    assert "not_logged_in" in denied.err

if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


@pytest.mark.parametrize("command", ["--version", "-V", "version"])
def test_version_flag_prints_identity(tmp_path, command):
    from operonsi.version import build_int

    result = invoke(tmp_path, [command])
    assert result.code == 0, result.err
    assert result.out.strip() == "OperonSI 1.1.1 (data schema data/1)"
    if command.startswith("-"):
        assert not (tmp_path / "data").exists()


def test_version_reports_product_identity(tmp_path):
    from operonsi.version import build_int

    result = invoke(tmp_path, ["version", "--json"])
    assert result.code == 0, result.err
    payload = json.loads(result.out)
    assert payload == {"product": "1.1.1", "build": build_int(), "data_schema": "data/1"}
    assert type(payload["build"]) is int
    marker = json.loads((tmp_path / "data" / "root" / "root.json").read_text(encoding="utf-8"))
    assert marker["schema"] == payload["data_schema"]
    assert marker["build"] == payload["build"]


def test_unknown_data_schema_is_refused(tmp_path):
    marker = tmp_path / "data" / "root" / "root.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"schema": "data/99", "build": 1}), encoding="utf-8")
    result = invoke(tmp_path, ["root", "status"])
    assert result.code == 4
    assert "data_schema_unsupported" in result.err


def test_mailbox_put_infers_plan_kind_from_payload(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0
    plan = {"schema": "envelope/1", "kind": "env-status", "payload": {}}
    plan_file = tmp_path / "env-status.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    put = invoke(
        root,
        ["--json", "mailbox", "put", "--module", "env", "--version", "1", "--file", str(plan_file)],
    )
    assert put.code == 0, put.err
    out = json.loads(put.out)
    assert out["kind"] == "env-status"
    envelope = list((root / "data" / "mailbox" / "env" / "1" / "inbox").glob("*.json"))[0]
    assert json.loads(envelope.read_text(encoding="utf-8"))["plan_type"] == "env-status"


def test_graph_show_refuses_ambiguous_or_noncanonical_references(tmp_path):
    from legacy_graph_fixture import seed_graph
    from test_graphs_v0 import graph_document
    from operonsi.receipts import ReceiptStore

    root = tmp_path / "root"
    assert login(root, bootstrap(root)).code == 0
    seed_graph(root / "data", graph_document())
    before = ReceiptStore(root / "data").list()
    for extra in (["--graph-id=demo"], ["--revision=1", "--revision", "1"],
                  ["--revision", "01"], ["--revision=+1"], ["--revision=１"], ["--submit-only"]):
        denied = invoke(root, ["--json", "graph", "show", "--graph-id", "demo", *extra])
        assert denied.code != 0 and not denied.out
        assert json.loads(denied.err)["error"]["code"] == "usage_error"
    assert ReceiptStore(root / "data").list() == before
    assert not list((root / "data/mailbox").rglob("*.json"))


def test_mailbox_put_rejects_legacy_graph_write_even_with_a_read_override(tmp_path):
    root = tmp_path / "root"
    password = bootstrap(root)
    assert login(root, password).code == 0
    plan = {"schema": "envelope/1", "plan_type": "graph.save", "kind": "save", "payload": {}}
    plan_file = tmp_path / "graph-save.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    inferred = invoke(root, ["--json", "mailbox", "put", "--file", str(plan_file)])
    assert inferred.code != 0 and "history_read_only" in inferred.err
    override = invoke(
        root,
        ["--json", "mailbox", "put", "--module", "graph", "--version", "1", "--kind", "graph-show", "--file", str(plan_file)],
    )
    assert override.code != 0 and "history_read_only" in override.err
    assert not list((root / "data/mailbox/graph").rglob("*.json"))
    plan_file.write_text(json.dumps({"plan_type": "graph.show", "graph_id": "old"}), encoding="utf-8")
    valid = invoke(root, ["--json", "mailbox", "put", "--file", str(plan_file)])
    assert valid.code == 0 and json.loads(valid.out)["kind"] == "graph-show"
