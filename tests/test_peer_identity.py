"""Remote credentials belong to one lifetime of an account on each root."""

import hashlib
import json
import shlex
import sys
from datetime import datetime, timezone

import pytest

from operonsi.accounts import Accounts, AccountsError, LOCKOUT_FAILURES
from operonsi.root_remote import RemoteAdapter, RemoteError, public_profile


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _accounts(root):
    return Accounts(root / "data", root / "secrets", now=NOW)


def _invalid(accounts, token, code="remote_session_invalid"):
    with pytest.raises(AccountsError) as exc:
        accounts.verify_remote_session(token)
    assert exc.value.code == code


@pytest.mark.parametrize("event", ["disable", "recreate", "reset", "change", "recover"])
def test_peer_session_does_not_survive_account_change(tmp_path, event):
    accounts = _accounts(tmp_path)
    password = accounts.create("worker", recovery_secret="recover-test")["password"]
    accounts.create("other")
    other = accounts.issue_remote_session("other")["session_token"]
    old = accounts.login_remote("worker", password)["session_token"]
    assert accounts.verify_remote_session(old)["sub"] == "worker"
    if event == "disable":
        accounts.disable("worker")
        _invalid(accounts, old)
        accounts.enable("worker")
    elif event == "recreate":
        accounts.delete("worker")
        _invalid(accounts, old)
        accounts.create("worker", password=password)
    elif event == "reset":
        password = accounts.reset("worker")
    elif event == "change":
        accounts.change_password("worker", password, "new-password")
        password = "new-password"
    else:
        accounts.recover("worker", "recover-test", "reset-password")
        password = "reset-password"
    accounts = _accounts(tmp_path)
    _invalid(accounts, old)
    new = accounts.login_remote("worker", password)["session_token"]
    assert accounts.verify_remote_session(new)["sub"] == "worker"
    assert accounts.verify_remote_session(other)["sub"] == "other"
    _invalid(accounts, old)
    accounts.revoke_remote_session(new)
    _invalid(accounts, new, "remote_session_revoked")
    assert not accounts.sessions_path.exists()
    assert accounts.verify_audit_chain()
    audit = accounts.audit_path.read_text()
    assert "rses1_" not in audit and password not in audit


def test_remote_login_uses_login_lockout_not_local_sessions(tmp_path):
    accounts = _accounts(tmp_path)
    password = accounts.create("worker")["password"]
    for i in range(LOCKOUT_FAILURES):
        with pytest.raises(AccountsError) as exc:
            accounts.login_remote("worker", "incorrect")
        assert exc.value.code == ("account_locked" if i + 1 == LOCKOUT_FAILURES else "invalid_credentials")
    with pytest.raises(AccountsError) as exc:
        accounts.login_remote("worker", password)
    assert exc.value.code == "account_locked"
    assert not accounts.sessions_path.exists() and not accounts.remote_sessions_path.exists()
    accounts.unlock("worker")
    accounts.login_remote("worker", password)
    events = [json.loads(line) for line in accounts.audit_path.read_text().splitlines()]
    assert any(row["event"] == "login-success" and row["details"]["channel"] == "remote" for row in events)
    assert not accounts.sessions_path.exists()


def test_pre_binding_session_requires_fresh_sign_in(tmp_path):
    accounts = _accounts(tmp_path)
    password = accounts.create("worker")["password"]
    token = accounts.issue_remote_session("worker")["session_token"]
    users = accounts._load_accounts()
    del users["accounts"]["worker"]["peer_generation"]
    accounts._save_accounts(users)
    sessions = accounts._load_remote_sessions()
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    del sessions["sessions"][digest]["peer_generation"]
    accounts._save_remote_sessions(sessions)
    _invalid(accounts, token)
    fresh = accounts.login_remote("worker", password)["session_token"]
    assert accounts.verify_remote_session(fresh)["sub"] == "worker"
    _invalid(accounts, token)


def test_saved_peer_accounts_do_not_pass_to_another_local_identity(tmp_path, monkeypatch):
    for name in ("OPERONSI_DATA", "OPERONSI_SECRETS"):
        monkeypatch.delenv(name, raising=False)
    a, b = tmp_path / "initiator", tmp_path / "peer"
    local, peer = _accounts(a), Accounts(b / "data", b / "secrets")
    local_password = local.create("alice")["password"]
    first = peer.create("first")["password"]
    second = peer.create("second")["password"]
    command = shlex.join([sys.executable, "-B", "-m", "operonsi.root_cli", "--root", str(b), "__remote-exec"])
    adapter = RemoteAdapter(a, a / "data", actor="alice")
    adapter.add("lab", "loopback", exec=command)
    adapter.login("lab", first, username="first")
    adapter.login("lab", second, username="second")
    assert set(adapter.get("lab")["accounts"]) == {"first", "second"}
    assert not peer.sessions_path.exists()

    def signed_out():
        view = adapter.get("lab")
        assert view["accounts"] == {} and not view["session_saved"] and "session_token" not in view
        assert adapter.list()[0]["account"] == ""
        assert public_profile(view, can_connect=False)["state"] == "sign_in_required"
        with pytest.raises(RemoteError) as exc:
            adapter.use_account("lab", "first")
        assert exc.value.code == "remote_account_not_signed_in"
        with pytest.raises(RemoteError) as exc:
            adapter.check("lab")
        assert exc.value.code == "remote_login_required"

    local.delete("alice")
    signed_out()
    local.create("alice", password=local_password)  # same name, password and exact time
    signed_out()
    assert adapter.login("lab", second, username="second")["accounts"] == ["second"]
    local.disable("alice")
    signed_out()
    local.enable("alice")
    signed_out()
    adapter.login("lab", first, username="first")
    path = adapter.profile_path("lab")
    raw = json.loads(path.read_text())
    del raw["actor_sessions"]["alice"]["peer_generation"]
    path.write_text(json.dumps(raw))
    signed_out()
    assert adapter.login("lab", second, username="second")["accounts"] == ["second"]
    assert "peer_generation" not in json.dumps(public_profile(adapter.get("lab"), can_connect=False))


def test_login_rechecks_local_identity_after_peer_reply(tmp_path, monkeypatch):
    local = _accounts(tmp_path)
    local.create("alice")
    adapter = RemoteAdapter(tmp_path, tmp_path / "data", actor="alice")
    monkeypatch.setattr(adapter, "execute", lambda *args, **kwargs: {"root_id": "peer"})
    adapter.add("lab", "loopback", exec="unused")
    before = adapter.profile_path("lab").read_bytes()

    def reply(profile, method, params, **kwargs):
        if method == "root.info":
            return {"root_id": "peer"}
        assert method == "auth.login"
        local.delete("alice")
        local.create("alice")
        return {"account": "worker", "session_token": "test-only", "expires_at": "2099-01-01T00:00:00Z"}

    monkeypatch.setattr(adapter, "execute", reply)
    with pytest.raises(RemoteError) as exc:
        adapter.login("lab", "test-password", username="worker")
    assert exc.value.code == "remote_login_required"
    assert adapter.profile_path("lab").read_bytes() == before
    assert not adapter.get("lab")["accounts"]
