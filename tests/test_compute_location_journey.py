"""Personal HTTPS locations via fresh CLI processes. See docs/protocol/remote-connection.md."""

import json
import os
from pathlib import Path
import socket
import site
import subprocess
import sys

import pytest

from operonsi.accounts import Accounts
from operonsi.root_maintenance import tls_rotate
from operonsi.serve import create_gateway
from test_studio_analysis_live import _serve_studio


REPO = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-m", "operonsi.root_cli", "--root"]


def _cli(root, *args, password=None, error=None):
    result = subprocess.run(
        [*CLI, str(root), "--json", *args],
        cwd=root.parent,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(root.parent),
            "PYTHONUSERBASE": site.getuserbase(),
            "PYTHONPATH": str(REPO),
            "SSL_CERT_FILE": os.environ["SSL_CERT_FILE"],
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        text=True,
        input="" if password is None else password + "\n",
        capture_output=True,
        timeout=60,
    )
    for stream in (result.stdout, result.stderr):
        assert "rses1_" not in stream and "session_token" not in stream
        if password is not None:
            assert password not in stream
    if error:
        status, code = error
        assert result.returncode == status, (args, result.stderr)
        assert json.loads(result.stderr)["error"]["code"] == code
        assert not result.stdout
        return
    assert result.returncode == 0, (args, result.stderr)
    body = json.loads(result.stdout)
    if args[:2] == ("account", "bootstrap"):
        assert body["password_delivery"] == "stderr"
        prefix = "one-time password for '%s': " % body["account"]["username"]
        return next(line[len(prefix):] for line in result.stderr.splitlines() if line.startswith(prefix))
    return body


def _login(root, user, password):
    session = _cli(root, "login", "--user", user, "--password-stdin", password=password)
    assert session["logged_in"] and session["username"] == user


def _bootstrap(root, user):
    _cli(root, "account", "bootstrap-token")
    password = _cli(root, "account", "bootstrap", "--user", user)
    _login(root, user, password)
    return password


def _accounts(root):
    return Accounts(root / "data", root / "secrets")


def _register(client, actor, peer_id, origin):
    added = _cli(client, "remote", "add", "--name", "lab", "--channel", "https", "--target", origin)
    assert added["created_by"] == actor and added["service_address"] == origin + "/"
    assert not added["identity_verified"] and added["next_action"] == "remote.connect"
    connected = _cli(client, "remote", "connect", "lab")
    assert connected["identity_verified"] and connected["root_id"] == peer_id
    assert connected["last_connected"] and not connected["logged_in"]
    _location(client, actor, peer_id)


def _remote_login(client, user, password, *, error=None):
    return _cli(
        client, "remote", "login", "lab", "--username", user, "--password-stdin",
        password=password, error=error,
    )


def _targets(root):
    return _cli(root, "root", "targets")["targets"]


def _location(client, actor, peer_id, account="", *, accounts=None):
    local, remote = _targets(client)
    assert local["local"] and local["selectable"] and local["account"] == actor
    assert local["admin"] is (actor == "owner")
    assert local["root_id"] and local["root_id"] != peer_id
    assert remote["target"] == "lab" and remote["channel"] == "https" and remote["created_by"] == actor
    assert remote["identity_verified"] and remote["root_id"] == peer_id
    assert not remote["local"] and not remote["admin"]
    assert not {"exec", "actor_sessions", "capsules", "libraries", "connected"} & remote.keys()
    assert remote["account"] == account
    if accounts is None:
        accounts = {account} if account else set()
    assert set(remote["accounts"]) == accounts
    for name, saved in remote["accounts"].items():
        assert set(saved) == {"account", "expires_at"}
        assert saved["account"] == name and saved["expires_at"]
    assert remote["ok"] is remote["selectable"] is False
    assert remote["logged_in"] is bool(account)
    assert remote["state"] == ("saved" if account else "sign_in_required")
    assert remote["next_action"] == ("remote.check" if account else "remote.login")
    return remote


@pytest.fixture
def pair(tmp_path, monkeypatch):
    client, peer = tmp_path / "client", tmp_path / "peer root"
    tls_rotate(peer / "data")
    tls = peer / "data/tls"
    monkeypatch.setenv("SSL_CERT_FILE", str(tls / "ca.pem"))
    owner_password = _bootstrap(client, "owner")
    peer_password = _bootstrap(peer, "supervisor")
    (local,) = _targets(client)
    (other,) = _targets(peer)
    assert local["root_id"] != other["root_id"]
    app = create_gateway(peer)
    with socket.create_server(("127.0.0.1", 0)) as sock:
        origin = f"https://127.0.0.1:{sock.getsockname()[1]}"
        with _serve_studio(app, sock, ssl_certfile=str(tls / "server.pem"), ssl_keyfile=str(tls / "server.key")):
            _register(client, "owner", other["root_id"], origin)
            yield client, peer, other["root_id"], owner_password, peer_password, origin


def test_switching_local_users_keeps_remote_accounts_separate(pair):
    client, peer, peer_id, owner_password, peer_password, origin = pair
    analyst_password = _accounts(client).create("analyst", "agent")["password"]
    worker_password = _accounts(peer).create("worker", "agent")["password"]
    _remote_login(client, "supervisor", peer_password)
    owner_view = _location(client, "owner", peer_id, "supervisor")

    assert _cli(client, "logout")["logged_out"]
    _cli(client, "root", "targets", error=(3, "not_logged_in"))
    _login(client, "analyst", analyst_password)
    assert [row["target"] for row in _targets(client)] == ["local"]
    assert _cli(client, "remote", "list")["profiles"] == []
    _cli(client, "remote", "connect", "lab", error=(4, "remote_unknown"))
    _cli(client, "remote", "remove", "lab", error=(4, "remote_unknown"))
    _register(client, "analyst", peer_id, origin)
    _cli(client, "remote", "use", "lab", "--account", "supervisor",
         error=(4, "remote_account_not_signed_in"))
    _cli(client, "remote", "check", "lab", error=(3, "remote_login_required"))
    assert _remote_login(client, "worker", worker_password)["accounts"] == ["worker"]
    access = _cli(client, "remote", "check", "lab")
    assert access["root_id"] == peer_id and access["account"] == "worker"
    assert access["signed_in"] and access["analysis_submission"]
    analyst_view = _location(client, "analyst", peer_id, "worker")
    assert _cli(client, "remote", "show", "lab")["accounts"] == analyst_view["accounts"]

    _cli(client, "logout")
    _login(client, "owner", owner_password)
    assert _location(client, "owner", peer_id, "supervisor") == owner_view
    _cli(client, "remote", "remove", "lab")
    _cli(client, "logout")
    _login(client, "analyst", analyst_password)
    assert _location(client, "analyst", peer_id, "worker") == analyst_view
    assert _cli(client, "remote", "check", "lab")["signed_in"]
    _cli(client, "remote", "remove", "lab")
    (remaining,) = _targets(client)
    assert remaining["local"] and remaining["account"] == "analyst"
    assert _cli(client, "remote", "list")["profiles"] == []


def test_failed_peer_login_preserves_selection_until_successful_retry(pair):
    client, peer, peer_id, _, peer_password, _ = pair
    worker_password = _accounts(peer).create("worker", "agent")["password"]
    _remote_login(client, "supervisor", peer_password)
    before = _location(client, "owner", peer_id, "supervisor")

    _accounts(peer).disable("worker")
    _remote_login(client, "worker", worker_password, error=(3, "account_disabled"))
    assert _location(client, "owner", peer_id, "supervisor") == before
    _accounts(peer).enable("worker")
    _remote_login(client, "worker", worker_password)
    accounts = {"supervisor", "worker"}
    _location(client, "owner", peer_id, "worker", accounts=accounts)
    _cli(client, "remote", "use", "lab", "--account", "supervisor")
    switched = _location(client, "owner", peer_id, "supervisor", accounts=accounts)
    assert switched["accounts"]["supervisor"] == before["accounts"]["supervisor"]


def test_logout_uses_the_saved_remote_identity_and_preserves_the_local_account(pair):
    client, peer, peer_id, _, peer_password, _ = pair
    worker_password = _accounts(peer).create("worker", "agent")["password"]
    other = _remote_login(client, "supervisor", peer_password)
    signed = _remote_login(client, "worker", worker_password)
    command = ["remote", "logout", "lab", "--expected-root-id", peer_id, "--expected-account", "worker",
               "--expected-expires-at", signed["expires_at"]]
    _cli(client, *command[:-1], other["expires_at"], error=(4, "remote_target_changed"))
    _location(client, "owner", peer_id, "worker", accounts={"supervisor", "worker"})
    assert _cli(client, *command) == {"name": "lab", "root_id": peer_id, "account": "worker",
                                      "local_removed": True, "remote_revoked": True}
    _location(client, "owner", peer_id, accounts={"supervisor"})
    _cli(client, "remote", "check", "lab", error=(3, "remote_login_required"))
    _cli(client, "remote", "use", "lab", "--account", "supervisor")
    assert _cli(client, "remote", "check", "lab")["signed_in"] is True
    result = _cli(client, "remote", "logout", "lab", "--expected-root-id", peer_id,
                  "--expected-account", "supervisor", "--expected-expires-at", other["expires_at"], "--local-only")
    assert result["local_removed"] is True and result["remote_revoked"] is None
    _location(client, "owner", peer_id)
    rows = [r for r in _cli(client, "receipt", "ls")["receipts"] if r["command"] == "remote.logout"]
    assert sorted(row["state"] for row in rows) == ["failed", "succeeded", "succeeded"]
    assert all(row["executor"]["account"] == "owner" for row in rows)
    assert "credential_ref" not in json.dumps(rows)
