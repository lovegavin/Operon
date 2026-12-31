"""Per-account configuration and credential boundaries in docs/protocol/identity.md."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import stat
from threading import Barrier

import pytest

from operonsi import account_settings as settings, mcp_service, root_maintenance as maintenance
from operonsi.accounts import Accounts
from operonsi.analysis import Workspace
from operonsi.root_remote import RemoteAdapter, RemoteError
from scripts import install_server


DEFAULTS = {"theme": "auto", "language": "zh", "start_page": "canvas"}


@pytest.fixture
def site(tmp_path, monkeypatch):
    for variable in ("OPERONSI_DATA", "OPERONSI_SECRETS"):
        monkeypatch.delenv(variable, raising=False)
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    chief = accounts.bootstrap("chief")["account"]
    staff = accounts.create("maintainer")["account"]
    assert staff["role"] == "user"
    accounts.set_role(chief, "maintainer", "admin")
    accounts.create("alice")
    return accounts, {row["username"]: row for row in accounts.list()}


@pytest.fixture
def legacy_connection(site, tmp_path, monkeypatch):
    # Generate a private, pre-migration profile entirely offline.
    accounts, _ = site
    adapter = RemoteAdapter(tmp_path, accounts.data_root, actor="alice")
    calls = []
    identity = "root:" + "a" * 32

    def exchange(self, profile, method, params, wait):
        calls.append(method)
        if method == "root.info":
            return {"root_id": identity, "version": "1.1.0"}
        assert method == "auth.login"
        return dict(root_id=identity, account="worker", binding="b" * 64, analysis_submission=True,
                    session_token="rses1_" + "c" * 64, expires_at="2099-01-01T00:00:00Z")

    monkeypatch.setattr(RemoteAdapter, "_exchange", exchange)
    adapter.add("lab", "https", target="https://127.0.0.1:8765")
    adapter.connect("lab")
    adapter.login("lab", "disposable", "worker")
    calls.clear()
    return adapter, calls


def _write(path, obj):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def test_personal_preferences_remotes_and_mcp_share_one_atomic_file(site, tmp_path):
    accounts, users = site
    data, alice = accounts.data_root, users["alice"]
    assert settings.read_preferences(data, alice) == DEFAULTS
    path = settings.settings_path(data, alice)
    assert path.stem == Workspace(data, alice).base.name
    selection = accounts.issue_mcp_key("alice")
    other = accounts.issue_mcp_key("chief")
    prefs = settings.update_preferences(data, alice, {"language": "en", "start_page": "workspace"})
    mcp_service.write_service(tmp_path, selection["key_id"], account=alice)
    with pytest.raises(ValueError):
        mcp_service.write_service(tmp_path, other["key_id"], account=alice)
    adapter = RemoteAdapter(tmp_path, data, "alice")
    for name in ("north", "south"):
        adapter.add(name, "https", target=f"https://{name}.example:8765")
        assert adapter.profile_path(name) == path
    assert path == mcp_service.service_path(tmp_path, account=alice)
    assert list(path.parent.glob("*.json")) == [path]
    assert not (data / "root" / "remotes").exists()
    assert not (data / "accounts" / "mcp-service").exists()
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    raw = path.read_text(encoding="utf-8")
    assert selection["key"] not in raw and other["key_id"] not in raw
    document = json.loads(raw)
    assert document["preferences"] == {**DEFAULTS, "language": "en", "start_page": "workspace"}
    assert document["mcp"]["key_id"] == selection["key_id"]
    assert set(document["connections"]) == {"north", "south"}
    for name in ("chief", "maintainer"):
        user = users[name]
        assert settings.read_preferences(data, user) == DEFAULTS
        assert not mcp_service.read_service(tmp_path, account=user)["enabled"]
        own = RemoteAdapter(tmp_path, data, name)
        assert not own.list()
        own.add("north", "https", target=f"https://{name}.example:8765")
        assert own.get("north")["target"] == f"https://{name}.example:8765/"
    assert adapter.get("north")["target"] == "https://north.example:8765/"
    mcp_service.clear_service(tmp_path, account=alice)
    adapter.remove("south")
    assert [row["name"] for row in adapter.list()] == ["north"]
    assert not mcp_service.read_service(tmp_path, account=alice)["enabled"]
    assert settings.read_preferences(data, alice) == prefs


def test_preferences_validate_patch_and_current_role_before_publication(site):
    accounts, users = site
    data, alice = accounts.data_root, users["alice"]
    prefs = settings.update_preferences(data, alice, {"theme": "dark"})
    assert prefs == {**DEFAULTS, "theme": "dark"}
    path = settings.settings_path(data, alice)
    before = path.read_bytes()
    for patch in (None, [], {"theme": ["light"]}, {"language": "de"}, {"theme": "system"},
                  {"theme": True}, {"start_page": "analysis"}, {"start_page": "../canvas"},
                  {"connections": {}}, {"mcp": None}, {"file_roots": ["/"]}, {"language": "en", "typo": "x"}):
        with pytest.raises(ValueError):
            settings.update_preferences(data, alice, patch)
    for page in ("accounts", "update"):
        patch = {"start_page": page}
        with pytest.raises(ValueError):
            settings.update_preferences(data, dict(alice, role="admin"), patch)
        for user in ("chief", "maintainer"):
            assert settings.update_preferences(data, users[user], patch)["start_page"] == page
    assert path.read_bytes() == before
    for page in ("canvas", "operators", "libraries", "assets", "capsules", "receipts", "workspace", "profile",
                 "preferences"):
        assert settings.update_preferences(data, alice, {"start_page": page}) == {**prefs, "start_page": page}


def test_recreated_account_does_not_recover_saved_addresses_or_selection(site, tmp_path):
    accounts, users = site
    data, old = accounts.data_root, users["alice"]
    settings.update_preferences(data, old, {"theme": "light"})
    adapter = RemoteAdapter(tmp_path, data, "alice")
    adapter.add("lab", "https", target="https://lab.example")
    selected = accounts.issue_mcp_key("alice")
    mcp_service.write_service(tmp_path, selected["key_id"], account=old)
    accounts.delete("alice")
    user = accounts.create("alice")["account"]
    assert settings.settings_path(data, old) != settings.settings_path(data, user)
    assert settings.read_preferences(data, user) == DEFAULTS
    assert not mcp_service.read_service(tmp_path, account=user)["enabled"]
    assert not RemoteAdapter(tmp_path, data, "alice").list()
    with pytest.raises(ValueError):
        settings.update_preferences(data, old, {"language": "en"})
    with pytest.raises(RemoteError) as expired:
        adapter.list()
    assert expired.value.code == "remote_login_required"
    assert settings.read_preferences(data, user) == DEFAULTS


def test_migration_preserves_personal_connection_and_private_session_refs_only(legacy_connection, tmp_path):
    adapter, calls = legacy_connection
    data = adapter.data_root
    accounts = Accounts(data, tmp_path / "secrets")
    user = accounts._peer_account("alice")
    selected = accounts.issue_mcp_key("alice")
    path = settings.settings_path(data, user)
    saved = json.loads(path.read_bytes())["connections"]["lab"]
    previous = data / "root" / "remotes" / path.stem / "lab.json"
    service = data / "accounts" / "mcp-service" / path.name
    _write(previous, saved)
    _write(service, {"schema": mcp_service.SCHEMA, "enabled": True, "key_id": selected["key_id"],
                     "updated_at": "2026-01-01T00:00:00Z"})
    path.unlink()
    assert adapter.saved_https_aliases()
    assert not path.exists() and previous.exists() and service.exists()
    assert settings.read_preferences(data, user) == DEFAULTS
    assert path.exists() and not previous.exists() and not service.exists()
    raw = path.read_text(encoding="utf-8")
    assert not any(item in raw for item in (selected["key"], "rses1_", "session_token", "disposable"))
    assert json.loads(raw)["connections"] == {"lab": saved}
    assert mcp_service.read_service(tmp_path, account=user)["key_id"] == selected["key_id"]
    assert adapter.get("lab")["session_saved"] and not calls
    adapter.remove("lab")
    mcp_service.clear_service(tmp_path, account=user)
    assert not RemoteAdapter(tmp_path, data, "alice").list()
    assert not mcp_service.read_service(tmp_path, account=user)["enabled"]


def test_legacy_global_files_are_never_adopted_and_private_migration_is_atomic(site, tmp_path, monkeypatch):
    accounts, users = site
    data, alice = accounts.data_root, users["alice"]
    legacy = {"name": "global", "channel": "https", "target": "https://global.example"}
    global_path = data / "root" / "remotes" / "global.json"
    _write(global_path, legacy)
    global_mcp = data / "mcp-service.json"
    _write(global_mcp, {"schema": mcp_service.SCHEMA, "enabled": True, "key_id": "a" * 16})
    path = settings.settings_path(data, alice)
    old = global_path.parent / path.stem / "own.json"
    _write(old, dict(legacy, name="own", target="https://own.example", session_token="discard-at-migration"))
    with monkeypatch.context() as patch:
        def unavailable(*args):
            raise OSError("simulated failure before publication")

        patch.setattr(settings, "atomic_json", unavailable)
        with pytest.raises(ValueError):
            settings.read_preferences(data, alice)
    assert not path.exists() and old.exists()
    assert settings.read_preferences(data, alice) == DEFAULTS
    assert "discard-at-migration" not in path.read_text(encoding="utf-8")
    assert not mcp_service.read_service(tmp_path, account=alice)["enabled"]
    assert not mcp_service.read_service(tmp_path)["enabled"]
    adapter = RemoteAdapter(tmp_path, data, "alice")
    assert [p["name"] for p in adapter.list()] == ["own"]
    assert not adapter.get("own")["session_saved"]
    assert global_mcp.exists() and global_path.exists() and not old.exists()


def test_concurrent_preference_connection_and_mcp_changes_survive(site, tmp_path):
    accounts, users = site
    data, user = accounts.data_root, users["alice"]
    selected = accounts.issue_mcp_key("alice")
    names = {f"place{i}" for i in range(10)}
    work = [lambda: settings.update_preferences(data, user, {"language": "en"}),
            lambda: settings.update_preferences(data, user, {"theme": "dark"}),
            lambda: settings.update_preferences(data, user, {"start_page": "capsules"}),
            lambda: mcp_service.write_service(tmp_path, selected["key_id"], account=user)]
    work.extend(lambda label=label: RemoteAdapter(tmp_path, data, "alice").add(
        label, "https", target=f"https://{label}.example") for label in names)
    gate = Barrier(len(work))

    def apply(change):
        gate.wait(timeout=20)
        change()

    with ThreadPoolExecutor(max_workers=len(work)) as pool:
        list(pool.map(apply, work))
    assert settings.read_preferences(data, user) == {"language": "en", "theme": "dark", "start_page": "capsules"}
    assert {row["name"] for row in RemoteAdapter(tmp_path, data, "alice").list()} == names
    assert mcp_service.read_service(tmp_path, account=user)["key_id"] == selected["key_id"]


def test_other_identity_and_linked_or_malformed_settings_are_not_overwritten(site, tmp_path):
    accounts, users = site
    data, user = accounts.data_root, users["alice"]
    settings.update_preferences(data, users["chief"], {"start_page": "update"})
    owner_path = settings.settings_path(data, users["chief"])
    path = settings.settings_path(data, user)
    for value in (owner_path.read_bytes(), b'{"mcp":null,"mcp":{}}', b"not json"):
        path.write_bytes(value)
        with pytest.raises(ValueError):
            settings.update_preferences(data, user, {"language": "en"})
        assert not mcp_service.read_service(tmp_path, account=user)["enabled"]
        assert path.read_bytes() == value
    path.unlink()
    path.hardlink_to(owner_path)
    with pytest.raises(ValueError):
        settings.read_preferences(data, user)
    with pytest.raises(RemoteError) as exc:
        RemoteAdapter(tmp_path, data, "alice").add("test", "https", target="https://example.org")
    assert exc.value.code == "state_corrupt"


@pytest.mark.parametrize("page", ["accounts", "update"])
def test_demotion_resets_only_the_restricted_start_page(site, page):
    accounts, users = site
    data, user = accounts.data_root, users["maintainer"]
    settings.update_preferences(data, user, {"theme": "light", "language": "en", "start_page": page})
    accounts.set_role(users["chief"], "maintainer", "user")
    expected = {"theme": "light", "language": "en", "start_page": "canvas"}
    assert settings.read_preferences(data, user) == expected
    assert json.loads(settings.settings_path(data, user).read_bytes())["preferences"] == expected
    with pytest.raises(ValueError):
        settings.update_preferences(data, user, {"start_page": page})


def test_backup_and_installer_keep_preferences_and_origins_only(legacy_connection, tmp_path):
    adapter, calls = legacy_connection
    data = adapter.data_root
    accounts = Accounts(data, tmp_path / "secrets")
    user = accounts._peer_account("alice")
    path = settings.settings_path(data, user)
    prefs = settings.update_preferences(data, user, {"theme": "light", "language": "en", "start_page": "workspace"})
    selected = accounts.issue_mcp_key("alice")
    mcp_service.write_service(tmp_path, selected["key_id"], account=user)
    original = json.loads(path.read_bytes())
    saved = original["connections"]["lab"]
    assert saved["actor_sessions"]["alice"]["accounts"]["worker"]["credential_ref"]
    _write(path.with_suffix(".tmp"), original)
    _write(data / "accounts" / "mcp-service" / path.name, original["mcp"])
    legacy = data / "root" / "remotes" / ("f" * 64) / "lab.json"
    _write(legacy, saved)
    _write(legacy.with_name("ssh.json"), {"name": "ssh", "channel": "ssh", "identity": "private"})
    out = tmp_path / "backup-out"
    assert maintenance.backup(data, out, verify=True)["verified"]
    origin = {"name": "lab", "channel": "https", "target": "https://127.0.0.1:8765/"}
    expected = {"owner": path.stem, "preferences": prefs, "connections": {"lab": origin}}
    for directory in (out, install_server._backup_data(data, 2)):
        copied = directory / path.relative_to(data)
        assert list(copied.parent.iterdir()) == [copied]
        assert json.loads(copied.read_bytes()) == expected
        assert not (directory / "accounts" / "mcp-service").exists()
        old = directory / legacy.relative_to(data)
        assert json.loads(old.read_bytes()) == origin
        assert not old.with_name("ssh.json").exists()
    dest = tmp_path / "restored"
    restored = dest / "data"
    maintenance.restore(dest, restored, out)
    identity = Accounts(restored, dest / "secrets")._peer_account("alice")
    assert settings.read_preferences(restored, identity) == prefs
    assert not mcp_service.read_service(dest, account=identity)["enabled"]
    remote = RemoteAdapter(dest, restored, "alice")
    view = remote.get("lab")
    assert view["profile_id"] and view["profile_id"] != saved["profile_id"]
    assert view["target"] == origin["target"] and not view["root_id"]
    assert not view["accounts"] and not view["session_saved"]
    with pytest.raises(RemoteError) as exc:
        remote.login("lab", "disposable", "worker")
    assert exc.value.code == "remote_unverified" and not calls
    assert adapter.get("lab")["session_saved"]
    assert mcp_service.read_service(tmp_path, account=user)["key_id"] == selected["key_id"]
    assert json.loads(path.read_bytes()) == original


def test_legacy_selection_cannot_designate_another_accounts_key(site, tmp_path):
    accounts, users = site
    data, alice = accounts.data_root, users["alice"]
    path = settings.settings_path(data, alice)
    key = accounts.issue_mcp_key("chief")
    old = data / "accounts" / "mcp-service" / path.name
    _write(old, {"schema": mcp_service.SCHEMA, "enabled": True, "key_id": key["key_id"], "updated_at": key["key"]})
    assert not mcp_service.read_service(tmp_path, account=alice)["enabled"]
    assert not old.exists()
    saved = path.read_text(encoding="utf-8")
    assert key["key_id"] not in saved and key["key"] not in saved


def test_legacy_inline_session_loses_trust_without_losing_the_origin(legacy_connection, tmp_path):
    adapter, calls = legacy_connection
    data = adapter.data_root
    user = Accounts(data, tmp_path / "secrets")._peer_account("alice")
    path = settings.settings_path(data, user)
    previous = data / "root" / "remotes" / path.stem / "lab.json"
    saved = json.loads(path.read_bytes())["connections"]["lab"]
    old = saved["actor_sessions"]["alice"]["accounts"]["worker"]
    old["session_token"] = "discard-at-migration"
    old.pop("credential_ref")
    _write(previous, saved)
    path.unlink()
    view = adapter.get("lab")
    assert view["target"] == saved["target"] and view["profile_id"] != saved["profile_id"]
    assert not view["session_saved"] and not view["root_id"] and not calls
    assert not previous.exists()
    raw = path.read_text(encoding="utf-8")
    assert "session_token" not in raw and "discard-at-migration" not in raw
