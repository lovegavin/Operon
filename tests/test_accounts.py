"""Accounts, one-time bootstrap tokens, recovery digests and the audit chain.

0.0.0 has no built-in password: the first account is created with a one-time
install token, and a caller-issued recovery secret exists only as a SHA-256
digest. This suite pins those properties plus the pre-existing session, lockout,
scoped-key, elevated-token and audit-chain behaviour.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi.accounts import (
    ABSOLUTE_SECONDS,
    BOOTSTRAP_TTL_SECONDS,
    ELEVATED_SECONDS,
    LOCKOUT_SECONDS,
    PASSWORD_LENGTH,
    RECOVERY_MIN_LENGTH,
    SCRYPT_N,
    SCRYPT_R,
    Accounts,
    AccountsError,
)


class Clock:
    def __init__(self):
        self.now = 1_700_000_000.0

    def __call__(self):
        return self.now

    def advance(self, seconds=0, days=0, hours=0, minutes=0):
        self.now += seconds + days * 86400 + hours * 3600 + minutes * 60


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def accounts(tmp_path, clock):
    return Accounts(tmp_path / "data", tmp_path / "secrets", now=clock)


def bootstrap(accounts, **kwargs):
    accounts.mint_bootstrap_token()
    return accounts.bootstrap(**kwargs)


def assert_code(call, expected):
    with pytest.raises(AccountsError) as captured:
        call()
    assert captured.value.code == expected, captured.value
    return captured.value


def audit_entries(tmp_path):
    path = tmp_path / "data" / "audit" / "audit.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_bootstrap_token_is_one_time_and_records_no_plaintext(accounts, tmp_path):
    minted = accounts.mint_bootstrap_token()
    assert Path(minted["path"]) == tmp_path / "data" / "root" / "bootstrap-token"
    assert Path(minted["path"]).exists()

    result = bootstrap(accounts)
    password = result["password"]
    secret = result["recovery_secret"]
    account = result["account"]
    assert account["username"] == "admin" and account["role"] == "admin"
    assert account["is_owner"] and account["status"] == "active" and account["recovery"] is True
    assert len(password) == PASSWORD_LENGTH
    assert not accounts.bootstrap_path.exists()
    assert_code(accounts.bootstrap, "already_initialized")
    assert_code(accounts.mint_bootstrap_token, "already_initialized")

    store = (tmp_path / "data" / "accounts" / "accounts.json").read_text(encoding="utf-8")
    assert password not in store
    assert secret not in store
    assert ("gavin" "118") not in store
    digest = hashlib.sha256(secret.strip().encode("utf-8")).hexdigest()
    assert digest in store
    listing = json.dumps(accounts.list())
    assert "recovery_sha256" not in listing
    assert not hasattr(accounts, "fallback_present")


def test_bootstrap_token_expires(accounts, clock):
    accounts.mint_bootstrap_token()
    clock.advance(seconds=BOOTSTRAP_TTL_SECONDS + 1)
    assert_code(accounts.bootstrap, "bootstrap_token_invalid")


def test_bootstrap_requires_a_valid_token(accounts, tmp_path):
    assert_code(accounts.bootstrap, "bootstrap_token_invalid")
    bogus = tmp_path / "bogus.json"
    bogus.write_text("{}", encoding="utf-8")
    assert_code(lambda: accounts.bootstrap(token_file=bogus), "bootstrap_token_invalid")


def test_login_token_verify_and_logout(accounts):
    password = bootstrap(accounts)["password"]
    result = accounts.login("admin", password, "127.0.0.1", "cli")
    assert result["role"] == "admin" and result["account"]["is_owner"]
    token = result["token"]
    assert accounts.verify(token)["username"] == "admin"
    prefix, payload, signature = token.split(".", 2)
    forged = prefix + "." + payload[:-2] + "AA." + signature
    assert_code(lambda: accounts.verify(forged), "invalid_token")
    other = prefix + "." + payload + "." + signature[:-2] + "AA"
    assert_code(lambda: accounts.verify(other), "invalid_token")
    accounts.logout(token)
    assert_code(lambda: accounts.verify(token), "invalid_token")
    accounts.logout(token)


def test_five_failures_lock_and_clock_unlock_and_manual_unlock(accounts, clock, tmp_path):
    password = bootstrap(accounts)["password"]
    retry_hints = []
    for _ in range(5):
        error = assert_code(
            lambda: accounts.login("admin", "wrong", "10.0.0.9", "https"),
            "account_locked" if len(retry_hints) == 4 else "invalid_credentials",
        )
        if "retry_after" in error.details and error.details["retry_after"] != LOCKOUT_SECONDS:
            retry_hints.append(error.details["retry_after"])
    assert retry_hints == [1, 2, 4, 8]

    locked = accounts.list()[0]
    assert locked["locked"] is True
    error = assert_code(
        lambda: accounts.login("admin", password, "10.0.0.10", "https"),
        "account_locked",
    )
    assert error.details["retry_after"] > 0

    clock.advance(seconds=LOCKOUT_SECONDS - 1)
    assert_code(
        lambda: accounts.login("admin", password, "10.0.0.10", "https"),
        "account_locked",
    )
    clock.advance(seconds=2)
    assert accounts.login("admin", password, "10.0.0.10", "https")["token"]
    assert accounts.list()[0]["locked"] is False

    for _ in range(5):
        with pytest.raises(AccountsError):
            accounts.login("admin", "wrong", "10.0.0.11", "https")
    assert accounts.list()[0]["locked"] is True
    accounts.unlock("admin", by="cli")
    assert accounts.list()[0]["locked"] is False
    assert accounts.login("admin", password, "10.0.0.11", "https")["token"]
    assert any(entry["event"] == "unlock" for entry in audit_entries(tmp_path))


def test_reset_rotates_password_and_revokes_sessions(accounts):
    owner = bootstrap(accounts)["account"]
    assert_code(lambda: accounts.reset("admin"), "owner_immutable")
    secret = "ordinary-recovery-secret-001"
    first = accounts.create("analyst", recovery_secret=secret)
    token = accounts.login("analyst", first["password"], "127.0.0.1", "cli")["token"]
    api = accounts.issue_api_key("analyst")["key"]
    mcp = accounts.issue_mcp_key("analyst")["key"]

    new_password = accounts.reset("analyst", actor=owner, created_at=first["account"]["created_at"])
    assert len(new_password) == PASSWORD_LENGTH and new_password != first["password"]
    assert_code(lambda: accounts.verify(token), "invalid_token")
    assert_code(lambda: accounts.verify_http(api), "invalid_mcp_key")
    assert_code(lambda: accounts.verify_mcp_key(mcp), "invalid_mcp_key")
    assert_code(lambda: accounts.login("analyst", first["password"], "127.0.0.1", "cli"), "invalid_credentials")
    assert accounts.login("analyst", new_password, "127.0.0.1", "cli")["role"] == "user"
    accounts.recover("analyst", secret, "recovered-pass-1")
    assert accounts.login("analyst", "recovered-pass-1", "127.0.0.1", "cli")["role"] == "user"


def test_change_password_revokes_sessions(accounts):
    first = bootstrap(accounts)
    token = accounts.login("admin", first["password"], "127.0.0.1", "cli")["token"]

    assert_code(
        lambda: accounts.change_password("admin", "wrong", "newpass1"),
        "invalid_password",
    )
    accounts.change_password("admin", first["password"], "newpass1")
    assert_code(lambda: accounts.verify(token), "invalid_token")
    assert_code(
        lambda: accounts.login("admin", first["password"], "127.0.0.1", "cli"),
        "invalid_credentials",
    )
    assert accounts.login("admin", "newpass1", "127.0.0.1", "cli")["role"] == "admin"


def test_recovery_secret_flow_resets_and_is_audited(accounts, tmp_path):
    first = bootstrap(accounts)
    secret = first["recovery_secret"]
    normal = accounts.login("admin", first["password"], "127.0.0.1", "cli")
    assert accounts.list()[0]["recovery"] is True
    assert_code(lambda: accounts.set_recovery("admin", "short"), "recovery_invalid")

    accounts.set_recovery("admin", "long-enough-secret")
    token = normal["token"]
    recovered = accounts.recover(
        "admin", "long-enough-secret", "recovered-pass-2", "192.0.2.1", "https"
    )
    assert recovered["role"] == "admin"
    assert_code(lambda: accounts.verify(token), "invalid_token")
    assert accounts.login("admin", "recovered-pass-2", "192.0.2.1", "https")["role"] == "admin"

    events = [entry["event"] for entry in audit_entries(tmp_path)]
    assert events.count("recovery-set") == 1
    assert events.count("recovery") == 1
    log = (tmp_path / "data" / "audit" / "audit.jsonl").read_text(encoding="utf-8")
    assert "long-enough-secret" not in log
    assert secret not in log


def test_recovery_secret_failures_lock_the_account(accounts, clock):
    first = bootstrap(accounts)
    for _ in range(5):
        with pytest.raises(AccountsError):
            accounts.recover("admin", "wrong-secret-1", "whatever-pass-1")
    assert accounts.list()[0]["locked"] is True
    assert_code(
        lambda: accounts.recover("admin", first["recovery_secret"], "whatever-pass-2"),
        "account_locked",
    )
    clock.advance(seconds=LOCKOUT_SECONDS + 1)
    accounts.recover("admin", first["recovery_secret"], "whatever-pass-3")
    assert accounts.login("admin", "whatever-pass-3", "127.0.0.1", "cli")["role"] == "admin"


def test_recover_requires_a_configured_secret(accounts):
    bootstrap(accounts)
    accounts.create("plain", role="user", password="plain-password-1")
    assert_code(
        lambda: accounts.recover("plain", RECOVERY_MIN_LENGTH * "x", "new-password-1"),
        "invalid_credentials",
    )


def test_mcp_keys_are_hashed_and_expire_on_the_injected_clock(accounts, clock, tmp_path):
    bootstrap(accounts)
    issued = accounts.issue_mcp_key("admin")
    key = issued["key"]
    assert accounts.verify_mcp_key(key)["username"] == "admin"
    assert issued["expires_at"]

    store = (tmp_path / "data" / "accounts" / "mcp_keys.json").read_text(encoding="utf-8")
    assert key not in store
    assert hashlib.sha256(key.encode("utf-8")).hexdigest() in store

    clock.advance(days=6, hours=23, minutes=59)
    assert accounts.verify_mcp_key(key)["username"] == "admin"
    clock.advance(minutes=2)
    assert_code(lambda: accounts.verify_mcp_key(key), "invalid_mcp_key")

    second = accounts.issue_mcp_key("admin", ttl_days=1)
    assert second["key_id"]
    accounts.revoke_mcp_key(second["key_id"])
    assert_code(lambda: accounts.verify_mcp_key(second["key"]), "invalid_mcp_key")
    assert_code(lambda: accounts.revoke_mcp_key("missing"), "key_unknown")


def test_elevated_tokens_are_single_use_purpose_bound_and_short_lived(accounts, clock, tmp_path):
    bootstrap(accounts)
    issued = accounts.issue_elevated("admin", purpose="slot-install")
    token = issued["token"]

    assert_code(
        lambda: accounts.consume_elevated(token, "root-update"),
        "elevated_purpose_mismatch",
    )
    assert accounts.consume_elevated(token, "slot-install")["username"] == "admin"
    assert_code(
        lambda: accounts.consume_elevated(token, "slot-install"),
        "elevated_used",
    )

    expired = accounts.issue_elevated("admin", purpose="root-update")
    clock.advance(seconds=ELEVATED_SECONDS + 1)
    assert_code(
        lambda: accounts.consume_elevated(expired["token"], "root-update"),
        "elevated_expired",
    )

    bound_late = accounts.issue_elevated("admin")
    assert accounts.consume_elevated(bound_late["token"], "library-install")["username"] == "admin"
    store = (tmp_path / "data" / "accounts" / "elevated.json").read_text(encoding="utf-8")
    assert issued["token"] not in store
    assert expired["token"] not in store


def test_audit_chain_verifies_and_detects_tampering(accounts, tmp_path):
    assert accounts.verify_audit_chain() is True
    first = bootstrap(accounts)
    with pytest.raises(AccountsError):
        accounts.login("admin", "wrong", "127.0.0.1", "cli")
    token = accounts.login("admin", first["password"], "127.0.0.1", "cli")["token"]
    accounts.recover("admin", first["recovery_secret"], "newpass1")
    accounts.create("alice", role="agent", password="alice-pass")
    mcp = accounts.issue_mcp_key("admin")
    elevated = accounts.issue_elevated("admin", purpose="root-update")
    accounts.disable("alice")
    accounts.enable("alice")
    accounts.unlock("alice")
    accounts.change_password("admin", "newpass1", "newpass2")
    accounts.reset("alice")
    accounts.delete("alice")
    assert accounts.verify_audit_chain() is True

    entries = audit_entries(tmp_path)
    events = {entry["event"] for entry in entries}
    assert {
        "bootstrap",
        "login-failure",
        "login-success",
        "recovery",
        "account-create",
        "mcp-key-issue",
        "elevated-issue",
        "disable",
        "enable",
        "unlock",
        "password-change",
        "reset",
        "delete",
    } <= events
    assert [entry["seq"] for entry in entries] == list(range(1, len(entries) + 1))
    assert entries[0]["prev"] == "0" * 64
    for previous, current in zip(entries, entries[1:]):
        assert current["prev"] == previous["hash"]

    text = (tmp_path / "data" / "audit" / "audit.jsonl").read_text(encoding="utf-8")
    assert first["password"] not in text
    assert first["recovery_secret"] not in text
    assert "newpass1" not in text and "newpass2" not in text
    assert token not in text
    assert mcp["key"] not in text
    assert elevated["token"] not in text

    path = tmp_path / "data" / "audit" / "audit.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["event"] = "tampered"
    lines[0] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert accounts.verify_audit_chain() is False


def test_disable_enable_delete_effects_on_verify(accounts):
    bootstrap(accounts)
    accounts.create("alice", role="agent", password="alice-pass")
    token = accounts.login("alice", "alice-pass", "127.0.0.1", "cli")["token"]
    assert accounts.verify(token)["role"] == "user"

    accounts.disable("alice")
    assert_code(lambda: accounts.verify(token), "invalid_token")
    assert_code(
        lambda: accounts.login("alice", "alice-pass", "127.0.0.1", "cli"),
        "account_disabled",
    )

    accounts.enable("alice")
    assert_code(lambda: accounts.verify(token), "invalid_token")
    token = accounts.login("alice", "alice-pass", "127.0.0.1", "cli")["token"]
    assert accounts.verify(token)["username"] == "alice"

    accounts.delete("alice")
    assert_code(lambda: accounts.verify(token), "invalid_token")
    assert_code(
        lambda: accounts.login("alice", "alice-pass", "127.0.0.1", "cli"),
        "invalid_credentials",
    )
    assert [row["username"] for row in accounts.list()] == ["admin"]


def test_sessions_slide_on_idle_but_expire_at_the_absolute_limit(accounts, clock):
    password = bootstrap(accounts)["password"]
    token = accounts.login("admin", password, "127.0.0.1", "cli")["token"]

    clock.advance(hours=23)
    assert accounts.verify(token)["username"] == "admin"
    clock.advance(hours=23)
    assert accounts.verify(token)["username"] == "admin"
    clock.advance(hours=25)
    assert_code(lambda: accounts.verify(token), "invalid_token")

    token = accounts.login("admin", password, "127.0.0.1", "cli")["token"]
    for _ in range(7):
        clock.advance(hours=23)
        assert accounts.verify(token)["username"] == "admin"
    clock.advance(hours=8)
    assert_code(lambda: accounts.verify(token), "invalid_token")


def test_owner_protection_depends_on_grant(accounts):
    owner = bootstrap(accounts)["account"]
    assert owner["username"] == "admin" and owner["role"] == "admin" and owner["is_owner"]
    accounts.create("owner", "agent")
    for action in (accounts.disable, accounts.delete):
        assert_code(lambda: action("admin"), "owner_immutable")
        action("owner")
        assert accounts.list(only="admin") == [owner]
    assert accounts.list(only="owner") == []


def test_ordinary_role_is_user_even_for_previously_saved_agent_accounts(tmp_path):
    from operonsi.accounts import Accounts, ROLES
    from operonsi.authorization import role_allows

    assert ROLES == ("admin", "user")
    store = Accounts(tmp_path / "data", tmp_path / "secrets")
    created = store.create("old", "agent")
    assert created["account"]["role"] == "user"
    assert store.create("new")["account"]["role"] == "user"
    document = store._load_accounts()
    assert document["accounts"]["old"]["role"] == "user"
    old = document["accounts"]["old"]
    old["role"] = "agent"
    store._save_accounts(document)
    signed = store.login("old", created["password"], "local", "ui")
    assert signed["role"] == signed["account"]["role"] == "user"
    actor = store.verify(signed["token"])
    assert actor["created_at"] == old["created_at"] and actor["role"] == "user"
    assert role_allows(actor, ("agent",)) and role_allows(old, ("user",))
    for account in (actor, old):
        assert not role_allows(account, ("owner", "admin"))
