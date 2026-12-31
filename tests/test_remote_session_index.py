"""Receiver-side remote session persistence, upgrade and recovery."""

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import multiprocessing
import os
import secrets
import subprocess
import sys

import pytest

from operonsi.accounts import Accounts, AccountsError, REMOTE_SESSION_PREFIX, REMOTE_SESSION_SCHEMA


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _accounts(root, now=NOW):
    return Accounts(root / "data", root / "secrets", now=now)


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _legacy_row(accounts, username="worker", **overrides):
    return {
        "sub": username,
        "peer_generation": accounts.peer_generation(username, initialize=True),
        "role": "agent",
        "created_at": (NOW - timedelta(days=1)).isoformat(),
        "expires_at": (NOW + timedelta(days=1)).isoformat(),
        "revoked_at": None,
        **overrides,
    }


def _legacy_token():
    return REMOTE_SESSION_PREFIX + secrets.token_hex(32)


def _write_index(accounts, rows):
    doc = {"schema": REMOTE_SESSION_SCHEMA, "sessions": rows}
    accounts.remote_sessions_path.write_text(json.dumps(doc), encoding="utf-8")


def _rows(accounts):
    raw = accounts.remote_sessions_path.read_text(encoding="utf-8")
    assert REMOTE_SESSION_PREFIX not in raw
    doc = json.loads(raw)
    assert doc["schema"] == REMOTE_SESSION_SCHEMA
    return doc["sessions"]


def _error(code, call, *args):
    with pytest.raises(AccountsError) as caught:
        call(*args)
    assert caught.value.code == code
    assert REMOTE_SESSION_PREFIX not in str(caught.value)


def test_login_and_issue_store_only_digests_across_restart(tmp_path):
    accounts = _accounts(tmp_path)
    password = accounts.create("worker")["password"]
    first = accounts.login_remote("worker", password)
    second = accounts.issue_remote_session("worker", days=1)
    tokens = [first["session_token"], second["session_token"]]
    assert all(t.startswith(REMOTE_SESSION_PREFIX) for t in tokens)
    assert len(set(tokens)) == 2
    assert set(_rows(accounts)) == {_digest(t) for t in tokens}
    if os.name == "posix":
        assert accounts.remote_sessions_path.stat().st_mode & 0o777 == 0o600
    accounts = _accounts(tmp_path)
    for token in tokens:
        _error("remote_session_invalid", accounts.verify_remote_session, _digest(token))
        _error("remote_session_invalid", accounts.revoke_remote_session, _digest(token))
        row = accounts.verify_remote_session(" " + token + " ")
        assert row["sub"] == "worker" and "peer_generation" not in row
    accounts = _accounts(tmp_path, NOW + timedelta(days=1))
    _error("remote_session_expired", accounts.verify_remote_session, tokens[1])
    assert accounts.verify_remote_session(tokens[0])["expires_at"] == first["expires_at"]
    assert not accounts.sessions_path.exists()
    assert REMOTE_SESSION_PREFIX not in accounts.audit_path.read_text(encoding="utf-8")


def test_real_peer_endpoint_migrates_on_first_access_and_rechecks_revocation(tmp_path, monkeypatch):
    for name in ("OPERONSI_ROOT", "OPERONSI_DATA", "OPERONSI_DATA_ROOT", "OPERONSI_SECRETS"):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "迁移 peer"
    accounts = _accounts(root, now=None)
    password = accounts.create("worker")["password"]

    from fastapi.testclient import TestClient
    from src.web.v0 import create_app

    pin = ""
    client = TestClient(create_app(root), base_url="https://localhost")

    def request(method, **params):
        response = client.post("/api/compute/access", json={"method": method, "params": params, "root_id": pin})
        assert response.status_code == 200 and password not in response.text
        assert response.headers["cache-control"] == "no-store"
        if method != "auth.login":
            assert REMOTE_SESSION_PREFIX not in response.text
        return response.json()

    pin = request("root.info")["result"]["root_id"]
    signed_in = request("auth.login", account="worker", password=password)["result"]
    assert set(signed_in) == {"session_token", "account", "expires_at", "analysis_submission", "root_id", "binding"}
    assert signed_in["analysis_submission"] is True and signed_in["root_id"] == pin
    token = signed_in["session_token"]
    current = _rows(accounts)
    _write_index(accounts, {token: current[_digest(token)]})
    access = request("compute.access", remote_session=token)["result"]
    assert access["account"] == "worker" and access["analysis_submission"]
    assert _rows(accounts) == current
    signout = {"remote_session": token, "expected_root_id": pin, "expected_account": "worker",
               "expected_expires_at": signed_in["expires_at"]}
    for changed in ({"expected_account": "other"}, {"expected_root_id": "other"},
                    {"expected_expires_at": "other"}, {"extra": True}, {"remote_session": 1}):
        refused = request("auth.logout", **{**signout, **changed})
        assert not refused["ok"] and refused["error"]["code"] in {"remote_target_changed", "invalid_request"}
        assert _rows(accounts) == current
    for _ in range(2):
        confirmed = request("auth.logout", **signout)
        assert confirmed == {"ok": True, "result": {"revoked": True, "root_id": pin, "account": "worker"}}
    assert _rows(accounts)[_digest(token)]["revoked_at"]
    denied = request("compute.access", remote_session=token)
    assert not denied["ok"] and denied["error"]["code"] == "remote_session_revoked"
    fresh = request("auth.login", account="worker", password=password)["result"]["session_token"]
    assert request("compute.access", remote_session=fresh)["result"]["account"] == "worker"
    assert set(_rows(accounts)) == {_digest(token), _digest(fresh)}
    assert accounts.verify_audit_chain()


@pytest.mark.parametrize("entry", ["verify", "issue", "login", "revoke", "already_revoked"])
def test_upgrades_all_legacy_rows_together_and_preserves_lifetimes(tmp_path, entry):
    accounts = _accounts(tmp_path)
    password = accounts.create("worker")["password"]
    accounts.create("other")
    live, expired, revoked, unbound, other = [_legacy_token() for _ in range(5)]
    rows = {
        live: _legacy_row(accounts),
        expired: _legacy_row(accounts, expires_at=NOW.isoformat()),
        revoked: _legacy_row(accounts, revoked_at=NOW.isoformat()),
        unbound: _legacy_row(accounts),
        _digest(other): _legacy_row(accounts, "other"),
    }
    del rows[unbound]["peer_generation"]
    _write_index(accounts, rows)
    if entry == "verify":
        accounts.verify_remote_session(live)
    elif entry == "issue":
        accounts.issue_remote_session("worker")
    elif entry == "login":
        accounts.login_remote("worker", password)
    elif entry == "revoke":
        accounts.revoke_remote_session(live)
    else:
        accounts.revoke_remote_session(revoked)
    migrated = _rows(accounts)
    assert len(migrated) == len(rows) + int(entry in ("issue", "login"))
    for key, row in rows.items():
        stored = migrated[_digest(key) if key.startswith(REMOTE_SESSION_PREFIX) else key]
        if key == live and entry == "revoke":
            assert stored["revoked_at"]
        else:
            assert stored == row
    before = accounts.remote_sessions_path.stat().st_mtime_ns
    accounts = _accounts(tmp_path)
    assert accounts.verify_remote_session(other)["sub"] == "other"
    _error("remote_session_expired", accounts.verify_remote_session, expired)
    _error("remote_session_revoked", accounts.verify_remote_session, revoked)
    _error("remote_session_invalid", accounts.verify_remote_session, unbound)
    if entry == "revoke":
        _error("remote_session_revoked", accounts.verify_remote_session, live)
    else:
        assert accounts.verify_remote_session(live)["sub"] == "worker"
    assert accounts.remote_sessions_path.stat().st_mtime_ns == before
    accounts.delete("worker")
    accounts.create("worker", password=password)
    if entry != "revoke":
        _error("remote_session_invalid", accounts.verify_remote_session, live)
    fresh = accounts.login_remote("worker", password)["session_token"]
    assert accounts.verify_remote_session(fresh)["sub"] == "worker"
    _error("remote_session_invalid", accounts.verify_remote_session, unbound)
    assert accounts.verify_remote_session(other)["sub"] == "other"
    assert accounts.verify_audit_chain()


@pytest.mark.parametrize("damage", [
    "truncated", "schema", "not_a_map", "unknown_key", "duplicate", "collision", "not_a_row",
    "username", "generation", "expiry", "revocation", "created", "role", "unexpected", "nested",
])
def test_corrupt_store_is_never_replaced_or_partially_migrated(tmp_path, damage):
    accounts = _accounts(tmp_path)
    accounts.create("worker")
    token, second = _legacy_token(), _legacy_token()
    row = _legacy_row(accounts)
    rows = {token: _legacy_row(accounts), second: row}
    doc = {"schema": REMOTE_SESSION_SCHEMA, "sessions": rows}
    if damage == "schema":
        doc["schema"] = "future"
    elif damage == "not_a_map":
        doc["sessions"] = []
    elif damage == "unknown_key":
        rows["unknown"] = row
    elif damage == "collision":
        rows[_digest(token)] = row
    elif damage == "not_a_row":
        rows[second] = None
    elif damage == "username":
        row["sub"] = ""
    elif damage == "generation":
        row["peer_generation"] = "changed"
    elif damage == "expiry":
        row["expires_at"] = "2026-01-02"
    elif damage == "revocation":
        row["revoked_at"] = False
    elif damage == "created":
        del row["created_at"]
    elif damage == "role":
        row["role"] = None
    elif damage == "unexpected":
        row["token"] = second
    raw = json.dumps(doc)
    if damage == "duplicate":
        raw = raw.replace(second, token)
    elif damage == "truncated":
        raw = raw[:-1]
    elif damage == "nested":
        raw = "[" * 10_000 + raw + "]" * 10_000
    before = raw.encode("utf-8")
    accounts.remote_sessions_path.write_bytes(before)
    for call, arg in [(accounts.verify_remote_session, token),
                      (accounts.revoke_remote_session, token),
                      (accounts.issue_remote_session, "worker")]:
        _error("state_corrupt", call, arg)
        assert accounts.remote_sessions_path.read_bytes() == before


def test_duplicate_issuance_cannot_overwrite_a_revoked_legacy_session(tmp_path, monkeypatch):
    accounts = _accounts(tmp_path)
    accounts.create("worker")
    token = _legacy_token()
    _write_index(accounts, {token: _legacy_row(accounts, revoked_at=NOW.isoformat())})
    before = accounts.remote_sessions_path.read_bytes()
    monkeypatch.setattr(secrets, "token_hex", lambda size: token.removeprefix(REMOTE_SESSION_PREFIX))
    _error("state_corrupt", accounts.issue_remote_session, "worker")
    assert accounts.remote_sessions_path.read_bytes() == before
    _error("remote_session_revoked", accounts.verify_remote_session, token)
    assert set(_rows(accounts)) == {_digest(token)}


def test_crash_before_migration_replace_keeps_original_and_releases_lock(tmp_path):
    accounts = _accounts(tmp_path)
    accounts.create("worker")
    token = _legacy_token()
    _write_index(accounts, {token: _legacy_row(accounts)})
    before = accounts.remote_sessions_path.read_bytes()
    code = """
from operonsi.accounts import Accounts
from pathlib import Path
import os, sys

root = Path(sys.argv[1])
accounts = Accounts(root / 'data', root / 'secrets', now=sys.argv[2])
replace = os.replace
def crash(source, dest):
    if Path(dest) == accounts.remote_sessions_path:
        os._exit(71)
    return replace(source, dest)
os.replace = crash
accounts.verify_remote_session(sys.stdin.read())
"""
    child = subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path), NOW.isoformat()],
                           text=True, input=token, timeout=30)
    assert child.returncode == 71
    assert accounts.remote_sessions_path.read_bytes() == before
    for temporary in accounts.data_root.glob(".remote_sessions.json.*.tmp"):
        assert token.encode() not in temporary.read_bytes()
    assert accounts.verify_remote_session(token)["sub"] == "worker"
    assert set(_rows(accounts)) == {_digest(token)}


@pytest.mark.parametrize("action", ["issue", "revoke"])
def test_replace_failure_preserves_original_and_allows_retry(tmp_path, monkeypatch, action):
    accounts = _accounts(tmp_path)
    accounts.create("worker")
    token = _legacy_token()
    _write_index(accounts, {token: _legacy_row(accounts)})
    before = accounts.remote_sessions_path.read_bytes()
    replace = os.replace

    def fail(source, dest):
        if dest == accounts.remote_sessions_path:
            raise OSError("replacement failed")
        return replace(source, dest)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail)
        with pytest.raises(OSError, match="replacement failed"):
            if action == "issue":
                accounts.issue_remote_session("worker")
            else:
                accounts.revoke_remote_session(token)
    assert accounts.remote_sessions_path.read_bytes() == before
    assert not list(accounts.data_root.glob(".remote_sessions.json.*.tmp"))
    assert accounts.verify_remote_session(token)["sub"] == "worker"
    assert accounts.verify_audit_chain()


def _rotate(args):
    root, old, password = args
    accounts = _accounts(root)
    if password:
        new = accounts.login_remote("worker", password)
    else:
        new = accounts.issue_remote_session("worker")
    assert accounts.revoke_remote_session(old) == {"revoked": True}
    return new["session_token"]


@pytest.mark.parametrize("processes", [False, True])
def test_concurrent_sign_ins_and_revocations_do_not_lose_updates(tmp_path, processes):
    accounts = _accounts(tmp_path)
    password = accounts.create("worker")["password"]
    legacy = {_legacy_token(): _legacy_row(accounts) for _ in range(6)}
    _write_index(accounts, legacy)
    jobs = [(tmp_path, old, pwd) for old in legacy for pwd in (None, password)]
    pool = (ProcessPoolExecutor(4, mp_context=multiprocessing.get_context("spawn"))
            if processes else ThreadPoolExecutor(4))
    with pool:
        fresh = list(pool.map(_rotate, jobs, timeout=90))
    assert len(set(fresh)) == len(jobs)
    assert set(_rows(accounts)) == {_digest(t) for t in [*legacy, *fresh]}
    for token in legacy:
        _error("remote_session_revoked", accounts.verify_remote_session, token)
    assert all(accounts.verify_remote_session(t)["sub"] == "worker" for t in fresh)
    assert accounts.verify_audit_chain()
    events = [json.loads(line)["event"] for line in accounts.audit_path.read_text().splitlines()]
    assert events.count("remote-session-revoke") == len(legacy)
    assert events.count("remote-session-issue") == len(jobs)
