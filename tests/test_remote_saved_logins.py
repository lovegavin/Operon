"""Actor-scoped saved sign-ins using two disposable roots and real loopback RPC."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from operonsi.accounts import Accounts
from operonsi.root_remote import RemoteAdapter, RemoteError, public_profile


def _no_session(value, refs=()):
    # Do not include even temporary test credentials in assertion output.
    encoded = json.dumps(value, ensure_ascii=False)
    if any(key in encoded for key in ("rses1_", "credential_ref", "session_token", *refs)):
        pytest.fail("A profile view disclosed a private sign-in")


class Pair:
    def __init__(self, tmp_path):
        self.client = tmp_path / "local workspace"
        self.peer = tmp_path / "peer workspace"
        self.local = Accounts(self.client / "data", self.client / "secrets")
        self.remote = Accounts(self.peer / "data", self.peer / "secrets")
        for store, names in ((self.local, ("owner", "alice", "bob")), (self.remote, ("owner", "red", "blue"))):
            for name in names:
                store.create(name, "owner" if name == "owner" else "agent", password=name + "-test-pass-1")
        self.directory = self.client / "secrets" / "remote-sessions"
        adapter = self.adapter("owner")
        launch = shlex.join([sys.executable, "-B", "-m", "operonsi.root_cli",
                             "--root", str(self.peer), "__remote-exec"])
        adapter.add("lab", "loopback", exec=launch, created_by="owner")
        self.profile = adapter.profile_path("lab")
        self.pin = adapter.connect("lab")["root_id"]
        assert self.pin == RemoteAdapter(self.peer, self.peer / "data").local_root_id()

    def adapter(self, actor):
        return RemoteAdapter(self.client, self.client / "data", actor=actor)

    def login(self, actor, remote):
        response = self.adapter(actor).login("lab", remote + "-test-pass-1", username=remote)
        _no_session(response)
        assert response["account"] == remote
        return self.ref(actor, remote)

    def raw(self):
        return json.loads(self.profile.read_text(encoding="utf-8"))

    def write(self, profile):
        self.profile.write_text(json.dumps(profile), encoding="utf-8")

    def ref(self, actor, remote):
        profile = self.raw()
        if b"rses1_" in self.profile.read_bytes():
            pytest.fail("A peer credential was persisted in the profile")
        entry = profile["actor_sessions"][actor]["accounts"][remote]
        ref = entry["credential_ref"]
        assert re.fullmatch("[a-f0-9]{64}", ref)
        assert self.path(ref).is_file()
        return ref

    def path(self, ref):
        return self.directory / (ref + ".json")

    def check(self, actor, remote):
        adapter = self.adapter(actor)
        checked = adapter.check("lab", expected_root_id=self.pin, expected_account=remote)
        _no_session(checked)
        assert checked["account"] == remote and checked["root_id"] == self.pin
        assert checked["signed_in"] is True and checked["plan_sent"] is False
        assert checked["analysis_submission"] is False

    def views(self, actor, active, accounts, refs):
        adapter = self.adapter(actor)
        view = adapter.get("lab")
        listed, = adapter.list()
        shown = public_profile(view, can_connect=actor == "owner")
        for value in (view, listed, shown):
            _no_session(value, refs)
            assert value["account"] == active
            assert set(value["accounts"]) == set(accounts)
        assert shown["logged_in"] is bool(active)
        assert shown["next_action"] == ("remote.check" if active else "remote.login")

    def legacy(self):
        profile = self.raw()
        profile.pop("profile_id", None)
        profile.update(session_token="", session_expires_at="", accounts={})
        profile["actor_sessions"] = {
            actor: {
                "peer_generation": self.local.peer_generation(actor, initialize=True),
                "account": remote,
                "accounts": {remote: self.remote.issue_remote_session(remote)},
            }
            for actor, remote in (("alice", "red"), ("bob", "blue"))
        }
        self.write(profile)
        assert b"rses1_" in self.profile.read_bytes()


@pytest.fixture
def pair(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("OPERONSI_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    return Pair(tmp_path)


def _observe(monkeypatch):
    # Record method names and field names, then pass through to the actual peer.
    calls = []
    run = subprocess.run

    def observe(command, **kwargs):
        if "__remote-exec" in command:
            request = json.loads(kwargs["input"])
            calls.append((request["method"], sorted(request["params"])))
        return run(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", observe)
    return calls


def test_expired_inactive_login_cannot_replace_the_selected_account(pair, monkeypatch):
    from datetime import datetime
    from operonsi import root_remote

    pair.login("alice", "red")
    session = pair.raw()["actor_sessions"]["alice"]["accounts"]["red"]
    expiry = datetime.fromisoformat(session["expires_at"].replace("Z", "+00:00"))
    pair.login("alice", "blue")
    adapter = pair.adapter("alice")
    previous = pair.profile.read_bytes()
    calls = _observe(monkeypatch)

    class AtExpiry(datetime):
        @classmethod
        def now(cls, tz=None):
            return expiry.astimezone(tz)

    monkeypatch.setattr(root_remote, "datetime", AtExpiry)
    with pytest.raises(RemoteError) as denied:
        adapter.use_account("lab", "red")
    assert denied.value.code == "remote_account_not_signed_in"
    assert not calls and pair.profile.read_bytes() == previous
    assert adapter.get("lab")["account"] == "blue"


def test_switch_restart_and_remove_clear_every_actors_private_files(pair):
    red = pair.login("alice", "red")
    blue = pair.login("alice", "blue")
    other = pair.login("bob", "red")
    refs = {red, blue, other}
    assert len(refs) == 3
    pair.views("alice", "blue", ["red", "blue"], refs)
    pair.views("bob", "red", ["red"], refs)
    for actor in ("", "owner"):
        pair.views(actor, "", [], refs)
    pair.check("alice", "blue")
    switched = pair.adapter("alice").use_account("lab", "red")
    _no_session(switched, refs)
    # Restart the client as well as the peer. The selected account must be durable.
    script = """
import json, sys
from pathlib import Path
from operonsi.root_remote import RemoteAdapter
root = Path(sys.argv[1])
adapter = RemoteAdapter(root, root / "data", actor="alice")
print(json.dumps(adapter.check("lab", expected_root_id=sys.argv[2], expected_account="red")))
"""
    restarted = subprocess.run([sys.executable, "-B", "-c", script, str(pair.client), pair.pin],
                               capture_output=True, timeout=30, check=True)
    resumed = json.loads(restarted.stdout)
    _no_session(resumed, refs)
    assert resumed["account"] == "red" and resumed["signed_in"] and not resumed["plan_sent"]
    with pytest.raises(RemoteError) as denied:
        pair.adapter("bob").use_account("lab", "blue")
    assert denied.value.code == "remote_account_not_signed_in"
    pair.check("bob", "red")
    new = pair.login("alice", "red")
    assert new not in refs and not pair.path(red).exists()
    pair.views("alice", "red", ["red", "blue"], refs | {new})
    pair.check("alice", "red")
    pair.check("bob", "red")
    removed = pair.adapter("owner").remove("lab")
    _no_session(removed, refs | {new})
    assert not pair.profile.exists() and not list(pair.directory.glob("*.json"))


@pytest.mark.parametrize("change", ["lost_file", "different_actor", "different_account", "local_generation", "source_root"])
def test_unusable_sign_in_never_sends_another_accounts_session(pair, monkeypatch, change):
    red = pair.login("alice", "red")
    if change == "lost_file":
        pair.path(red).unlink()
    elif change == "source_root":
        (pair.client / "data" / "root_id").write_text("c" * 64, encoding="utf-8")
    elif change == "local_generation":
        pair.local.disable("alice")
        pair.local.enable("alice")
    else:
        actor, remote = ("bob", "red") if change == "different_actor" else ("alice", "blue")
        pair.login(actor, remote)
        profile = pair.raw()
        source = profile["actor_sessions"][actor]["accounts"][remote]
        target = profile["actor_sessions"]["alice"]["accounts"]["red"]
        source["credential_ref"], target["credential_ref"] = target["credential_ref"], source["credential_ref"]
        profile["actor_sessions"]["alice"]["account"] = "red"
        pair.write(profile)
    with monkeypatch.context() as patch:
        calls = _observe(patch)
        agent = pair.adapter("alice")
        view = agent.get("lab")
        _no_session(view, [red])
        assert not public_profile(view, can_connect=False)["logged_in"]
        with pytest.raises(RemoteError) as error:
            agent.check("lab")
        assert error.value.code == "remote_login_required"
        _no_session(error.value.to_dict(), [red])
        assert all(request == ("root.info", []) for request in calls)
    pair.login("alice", "red")
    pair.check("alice", "red")


def test_replaced_peer_can_only_receive_an_identity_probe(pair, monkeypatch):
    ref = pair.login("alice", "red")
    before = pair.profile.read_bytes()
    (pair.peer / "data" / "root_id").write_text("a" * 64, encoding="utf-8")
    calls = _observe(monkeypatch)
    for operation in (
        lambda: pair.adapter("alice").check("lab"),
        lambda: pair.adapter("alice").login("lab", "red-test-pass-1", username="red"),
    ):
        with pytest.raises(RemoteError) as error:
            operation()
        assert error.value.code == "root_identity_mismatch"
        _no_session(error.value.to_dict(), [ref])
    assert calls == [("root.info", []), ("root.info", [])]
    assert pair.profile.read_bytes() == before and pair.path(ref).is_file()


def test_simultaneous_sign_ins_do_not_drop_either_bucket(pair):
    ready = Barrier(2)

    def login(actor, remote):
        ready.wait(timeout=20)
        return pair.login(actor, remote)

    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(login, "alice", "red")
        two = pool.submit(login, "bob", "blue")
        refs = {one.result(timeout=60), two.result(timeout=60)}
    assert len(refs) == 2
    for actor, remote in (("alice", "red"), ("bob", "blue")):
        pair.views(actor, remote, [remote], refs)
        pair.check(actor, remote)
    assert {p.stem for p in pair.directory.glob("*.json")} == refs


def test_first_read_migrates_both_actors_without_contacting_the_peer(pair, monkeypatch):
    pair.legacy()
    with monkeypatch.context() as patch:
        calls = _observe(patch)
        ready = Barrier(2)

        def first_read(actor):
            ready.wait(timeout=20)
            view = pair.adapter(actor).get("lab")
            _no_session(view)
            return view["account"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert list(pool.map(first_read, ("alice", "bob"))) == ["red", "blue"]
        refs = {pair.ref("alice", "red"), pair.ref("bob", "blue")}
        assert len(refs) == 2
        migrated = pair.profile.read_bytes()
        for actor, account in (("alice", "red"), ("bob", "blue")):
            pair.views(actor, account, [account], refs)
        assert pair.profile.read_bytes() == migrated and not calls
    assert {p.stem for p in pair.directory.glob("*.json")} == refs
    pair.check("alice", "red")
    pair.check("bob", "blue")


@pytest.mark.parametrize("failure", ["credential_directory", "profile_publish"])
def test_failed_migration_keeps_the_original_and_can_be_retried(pair, monkeypatch, failure):
    pair.legacy()
    before = pair.profile.read_bytes()
    with monkeypatch.context() as patch:
        calls = _observe(patch)
        if failure == "credential_directory":
            pair.directory.parent.mkdir(parents=True, exist_ok=True)
            pair.directory.write_bytes(b"file, not a directory")
        else:
            replace = os.replace

            def fail(source, destination, *args, **kwargs):
                if Path(destination).name == pair.profile.name:
                    raise OSError("simulated profile publication failure")
                return replace(source, destination, *args, **kwargs)

            patch.setattr(os, "replace", fail)
        with pytest.raises(RemoteError) as error:
            pair.adapter("alice").check("lab")
        assert error.value.code == "state_unwritable"
        _no_session(error.value.to_dict())
        assert not calls
        if pair.profile.read_bytes() != before:
            pytest.fail("Failed migration changed the preexisting profile")
        if failure == "credential_directory":
            pair.directory.unlink()
        else:
            assert not list(pair.directory.glob("*.json"))
    pair.check("alice", "red")
    pair.check("bob", "blue")
    assert pair.ref("alice", "red") != pair.ref("bob", "blue")


def test_failed_relogin_preserves_the_previously_selected_account(pair, monkeypatch):
    ref = pair.login("alice", "red")
    before = pair.profile.read_bytes()

    def fail(*args):
        raise OSError("simulated write failure")

    with monkeypatch.context() as patch:
        patch.setattr(RemoteAdapter, "_write", fail)
        with pytest.raises(RemoteError) as error:
            pair.adapter("alice").login("lab", "blue-test-pass-1", username="blue")
        assert error.value.code == "state_unwritable"
        _no_session(error.value.to_dict(), [ref])
    assert pair.profile.read_bytes() == before
    assert list(pair.directory.iterdir()) == [pair.path(ref)]
    pair.views("alice", "red", ["red"], [ref])
    pair.check("alice", "red")


def test_legacy_session_without_a_local_generation_is_not_assigned_to_a_new_actor(pair, monkeypatch):
    pair.legacy()
    profile = pair.raw()
    profile["actor_sessions"]["alice"].pop("peer_generation")
    pair.write(profile)
    with monkeypatch.context() as patch:
        calls = _observe(patch)
        pair.views("alice", "", [], [])
        with pytest.raises(RemoteError) as denied:
            pair.adapter("alice").check("lab")
        assert denied.value.code == "remote_login_required"
        assert not calls
    blue = pair.ref("bob", "blue")
    assert list(pair.directory.iterdir()) == [pair.path(blue)]
    pair.check("bob", "blue")


@pytest.mark.parametrize("change", ["extra", "profile_id", "bucket", "source", "generation"])
def test_invalid_saved_connection_is_not_rewritten_or_partially_migrated(pair, change):
    pair.legacy()
    profile = pair.raw()
    bucket = profile["actor_sessions"]["bob"]
    if change == "extra":
        profile["unknown"] = "private"
    elif change == "profile_id":
        profile["profile_id"] = "private"
    elif change == "bucket":
        bucket["unknown"] = "private"
    elif change == "source":
        bucket["local_root_id"] = "private"
    else:
        bucket["peer_generation"] = False
    pair.write(profile)
    original = pair.profile.read_bytes()
    with pytest.raises(RemoteError) as denied:
        pair.adapter("alice").get("lab")
    assert denied.value.code == "state_corrupt"
    _no_session(denied.value.to_dict())
    assert "private" not in str(denied.value)
    assert original == pair.profile.read_bytes()
    assert not list(pair.directory.glob("*.json"))


def test_two_client_processes_can_sign_the_same_actor_into_different_accounts(pair):
    script = """
import sys
from pathlib import Path
from operonsi.root_remote import RemoteAdapter
root = Path(sys.argv[1])
remote = sys.argv[2]
adapter = RemoteAdapter(root, root / "data", actor="alice")
reply = adapter.login("lab", remote + "-test-pass-1", username=remote)
assert reply["account"] == remote
"""
    ready = Barrier(2)

    def login(remote):
        ready.wait(timeout=20)
        subprocess.run([sys.executable, "-B", "-c", script, str(pair.client), remote],
                       capture_output=True, timeout=60, check=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(login, ("red", "blue")))
    refs = {pair.ref("alice", remote) for remote in ("red", "blue")}
    assert len(refs) == 2 and {p.stem for p in pair.directory.glob("*.json")} == refs
    for remote in ("red", "blue"):
        pair.adapter("alice").use_account("lab", remote)
        pair.views("alice", remote, ["red", "blue"], refs)
        pair.check("alice", remote)


def _logout_args(pair, actor, account):
    view = pair.adapter(actor).get("lab")
    return {"expected_root_id": pair.pin, "expected_account": account,
            "expected_expires_at": view["accounts"][account]["expires_at"]}


def _logout_result(pair, account, *, local=False):
    return {"name": "lab", "root_id": pair.pin, "account": account,
            "local_removed": True, "remote_revoked": None if local else True}


def _revoked(pair):
    rows = pair.remote._load_remote_sessions()["sessions"].values()
    return sorted((row["sub"], bool(row["revoked_at"])) for row in rows)


def test_sign_out_only_one_saved_identity_without_switching_the_others(pair, monkeypatch):
    red = pair.login("alice", "red")
    blue = pair.login("alice", "blue")
    other = pair.login("bob", "blue")
    args = _logout_args(pair, "alice", "blue")
    client = pair.adapter("alice")
    with monkeypatch.context() as patch:
        calls = _observe(patch)
        result = client.logout("lab", **args)
        _no_session(result, [red, blue, other])
        assert result == _logout_result(pair, "blue")
        assert calls == [("root.info", []), ("auth.logout", sorted([*args, "remote_session"]))]
    assert _revoked(pair) == [("blue", False), ("blue", True), ("red", False)]
    assert not pair.path(blue).exists()
    pair.views("alice", "", ["red"], [red, other])
    pair.views("bob", "blue", ["blue"], [red, other])
    pair.check("bob", "blue")
    client.use_account("lab", "red")
    pair.check("alice", "red")
    assert client.logout("lab", **_logout_args(pair, "alice", "red")) == _logout_result(pair, "red")
    pair.views("alice", "", [], [other])
    assert sorted(pair.raw()["actor_sessions"]) == ["bob"]
    assert _revoked(pair) == [("blue", False), ("blue", True), ("red", True)]
    assert list(pair.directory.iterdir()) == [pair.path(other)]


def test_revoke_nonselected_login_without_disrupting_the_active_choice(pair):
    red, blue = pair.login("alice", "red"), pair.login("alice", "blue")
    args = _logout_args(pair, "alice", "red")
    assert pair.adapter("alice").logout("lab", **args) == _logout_result(pair, "red")
    pair.views("alice", "blue", ["blue"], [red, blue])
    assert not pair.path(red).exists()
    pair.check("alice", "blue")
    assert _revoked(pair) == [("blue", False), ("red", True)]


@pytest.mark.parametrize("field", ["expected_account", "expected_root_id", "expected_expires_at",
                                   "replacement", "different_actor", "generation", "not_boolean"])
def test_sign_out_requires_matching_local_identity_before_contact(pair, monkeypatch, field):
    ref = pair.login("alice", "red")
    args = _logout_args(pair, "alice", "red")
    client = pair.adapter("alice")
    if field == "generation":
        pair.local.disable("alice")
        pair.local.enable("alice")
    elif field == "replacement":
        ref = pair.login("alice", "red")
    elif field == "different_actor":
        client = pair.adapter("bob")
    elif field == "not_boolean":
        args["local_only"] = "false"
    else:
        args[field] = "different"
    calls = _observe(monkeypatch)
    before = pair.profile.read_bytes()
    with pytest.raises(RemoteError) as error:
        client.logout("lab", **args)
    assert error.value.code in {"invalid_request", "remote_target_changed", "remote_account_not_signed_in"}
    _no_session(error.value.to_dict(), [ref])
    assert not calls and pair.profile.read_bytes() == before and pair.path(ref).is_file()
    assert not any(revoked for _, revoked in _revoked(pair))


def test_replaced_location_requires_explicit_local_forget_and_sends_no_sign_in(pair, monkeypatch):
    ref = pair.login("alice", "red")
    args = _logout_args(pair, "alice", "red")
    (pair.peer / "data/root_id").write_text("a" * 64, encoding="utf-8")
    calls = _observe(monkeypatch)
    client = pair.adapter("alice")
    with pytest.raises(RemoteError) as denied:
        client.logout("lab", **args)
    assert denied.value.code == "root_identity_mismatch"
    assert pair.ref("alice", "red") == ref
    result = client.logout("lab", **args, local_only=True)
    assert result == _logout_result(pair, "red", local=True)
    assert calls == [("root.info", [])]
    assert _revoked(pair) == [("red", False)]
    pair.views("alice", "", [], [ref])
    assert not pair.path(ref).exists()


@pytest.mark.parametrize("failure", ["response_lost", "local_write", "invalid_ack", "wrong_root", "wrong_account"])
def test_revoke_retry_after_interruption_never_claims_an_unconfirmed_logout(pair, monkeypatch, failure):
    ref = pair.login("alice", "red")
    args = _logout_args(pair, "alice", "red")
    client = pair.adapter("alice")
    send = client._exchange

    def interrupt(profile, method, params, wait):
        result = send(profile, method, params, wait)
        if method == "auth.logout":
            if failure == "response_lost":
                raise RemoteError("remote_unreachable", "Lost response")
            if failure == "invalid_ack":
                return {**result, "revoked": 1}
            if failure == "wrong_root":
                return {**result, "root_id": "different"}
            if failure == "wrong_account":
                return {**result, "account": "different"}
        return result

    def fail_write(profile):
        raise OSError("simulated write error")

    with monkeypatch.context() as patch:
        patch.setattr(client, "_exchange", interrupt)
        if failure == "local_write":
            patch.setattr(client, "_write", fail_write)
        with pytest.raises(RemoteError) as error:
            client.logout("lab", **args)
        assert error.value.code in {"remote_unreachable", "remote_protocol_error", "remote_target_changed",
                                    "state_unwritable"}
        _no_session(error.value.to_dict(), [ref])
    assert pair.ref("alice", "red") == ref
    assert _revoked(pair) == [("red", True)]
    with pytest.raises(RemoteError) as denied:
        client.check("lab")
    assert denied.value.code == "remote_session_revoked"
    assert pair.adapter("alice").logout("lab", **args) == _logout_result(pair, "red")
    assert not pair.path(ref).exists() and _revoked(pair) == [("red", True)]


@pytest.mark.parametrize("phase", ["root.info", "auth.logout"])
def test_late_logout_does_not_remove_a_new_login_for_the_same_name(pair, monkeypatch, phase):
    old = pair.login("alice", "red")
    args = _logout_args(pair, "alice", "red")
    client = pair.adapter("alice")
    send = client._exchange
    calls = []

    def delayed(profile, method, params, wait):
        calls.append(method)
        reply = send(profile, method, params, wait)
        if method == phase:
            pair.login("alice", "red")
        return reply

    monkeypatch.setattr(client, "_exchange", delayed)
    with pytest.raises(RemoteError) as error:
        client.logout("lab", **args)
    assert error.value.code == "remote_target_changed"
    assert calls == (["root.info"] if phase == "root.info" else ["root.info", "auth.logout"])
    assert not pair.path(old).exists() and pair.ref("alice", "red") != old
    pair.check("alice", "red")
    assert _revoked(pair) == [("red", False), ("red", phase == "auth.logout")]


def test_sign_out_can_retry_a_busy_private_file(pair, monkeypatch):
    from operonsi import remote_credentials

    ref = pair.login("alice", "red")
    args = _logout_args(pair, "alice", "red")
    client = pair.adapter("alice")

    def busy(*args):
        raise remote_credentials.CredentialError("locked")

    with monkeypatch.context() as patch:
        patch.setattr(remote_credentials, "discard", busy)
        with pytest.raises(RemoteError) as error:
            client.logout("lab", **args)
        assert error.value.code == "state_unwritable"
        _no_session(error.value.to_dict(), [ref])
    assert pair.ref("alice", "red") == ref
    assert _revoked(pair) == [("red", True)]
    assert client.logout("lab", **args) == _logout_result(pair, "red")
    assert not pair.path(ref).exists()


@pytest.mark.parametrize("change", ["disabled", "recreated"])
def test_sign_out_can_revoke_a_saved_login_when_the_peer_user_is_no_longer_active(pair, change):
    ref = pair.login("alice", "red")
    args = _logout_args(pair, "alice", "red")
    if change == "disabled":
        pair.remote.disable("red")
    else:
        pair.remote.delete("red")
        pair.remote.create("red", "agent", password="red-test-pass-1")
        pair.login("bob", "red")
    result = pair.adapter("alice").logout("lab", **args)
    _no_session(result, [ref])
    assert result == _logout_result(pair, "red")
    assert not pair.path(ref).exists()
    if change == "recreated":
        pair.check("bob", "red")
        assert _revoked(pair) == [("red", False), ("red", True)]
