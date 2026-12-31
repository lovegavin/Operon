"""Manual backups and installer snapshots preserve work without carrying live sign-ins."""

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from operonsi import backup_files, mcp_service, root_maintenance as maintenance
from operonsi.accounts import Accounts, AccountsError
from operonsi.analysis import Workspace
from operonsi.assets import blob_store
from operonsi.root_remote import RemoteAdapter, RemoteError
from scripts import install_server
from test_installer import archives


PASSWORD = "Example-Test-12345"
FAKE = b"only-in-live-source"
PRIVATE = (
    "root/session.json", "root/bootstrap-token", "accounts/sessions.json", "accounts/mcp_keys.json",
    "accounts/elevated.json", "remote_sessions.json", "mcp-service.json", "mcp-endpoint.json",
    "root/tls.json", "tls/ca.key", "tls/server.key", "root/session.json.tmp-1-2",
    "root/remotes/.lab.tmp-1-2", ".remote_sessions.json.random.tmp", "root/.bootstrap-token.random.tmp",
    "accounts/.sessions.json.random.tmp", "secrets/private.txt", "keys/private/anything.bin",
    "service.lock", "service.log", ".stop-" + "a" * 32, ".stop-partial",
    "backup/pre-1/root/session.json", "analysis/account/cache/run/data", "incoming/user/cache/tmp",
)
PROFILE = Path("root/remotes/lab.json")


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for key in tuple(os.environ):
        if key.startswith("OPERONSI_") and not key.startswith("OPERONSI_TEST_"):
            monkeypatch.delenv(key)


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)


def _profile(data):
    info = {"name": "lab", "channel": "ssh", "ssh_host": "example", "identity": "keyfile",
            "account": "alice", "root_id": "root:test", "remote_root": "work", "target": "local"}
    key = FAKE.decode()
    session = {"session_token": key, "expires_at": "2030-05-06T00:00:00Z"}
    profiles = {"alice": session}
    document = {**info, "session_token": key, "session_expires_at": session["expires_at"],
                "accounts": profiles, "actor_sessions": {"alice": {"accounts": profiles, "peer_generation": key}},
                "password": key}
    _write(data / PROFILE, json.dumps(document).encode())
    return info


def _seed(data, monkeypatch):
    monkeypatch.setenv("OPERONSI_SECRETS", str(data / "keys/private"))
    for name in PRIVATE:
        _write(data / name, FAKE)
    _write(data / "keys/public.txt", b"not private")
    _write(data / "root_id", b"existing-root\n")
    _write(data / "workspaces/alice/tmp/backup/results.csv", b"rows")
    _write(data / "workspaces/alice/backup.json", b"{}")
    return _profile(data)


def _clean(directory, *, profile=True):
    assert all(not (directory / path).exists() for path in PRIVATE)
    assert not any(FAKE in p.read_bytes() for p in directory.rglob("*") if p.is_file())
    assert (directory / "keys/public.txt").read_bytes() == b"not private"
    assert (directory / "workspaces/alice/tmp/backup/results.csv").read_bytes() == b"rows"
    assert (directory / "workspaces/alice/backup.json").read_bytes() == b"{}"
    if profile:
        profile = json.loads((directory / PROFILE).read_bytes())
        assert profile["name"] == "lab" and profile["ssh_host"] == "example"
        assert all(field not in profile for field in ("accounts", "session_token", "actor_sessions", "password"))


def _cli(root, *args, stdin="", ticket=None):
    env = dict(os.environ, PYTHONUTF8="1")
    if ticket:
        env["OPERONSI_TICKET"] = ticket
    result = subprocess.run([sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root), "--json", *args],
                            input=stdin, env=env, cwd=Path(__file__).resolve().parents[1], capture_output=True,
                            encoding="utf-8", timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_restores_real_analysis_and_assets_without_any_saved_sign_in(tmp_path, monkeypatch):
    src, out, dest = (tmp_path / name for name in ("来源", "独立备份", "目标"))
    data = src / "data"
    private = data / "key store/private"
    monkeypatch.setenv("OPERONSI_SECRETS", str(private))
    accounts = Accounts(data, private)
    owner = accounts.create("owner", "owner", password=PASSWORD)["account"]
    workspace = Workspace(data, owner)
    from operonsi.analysis import discover
    from runtime_assets import install
    install(data)
    example = discover()["example"]
    revision = workspace.save(json.dumps(example["graph"]))["revision"]
    capsule = workspace.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    value = workspace.run(capsule)
    assert value["status"] == "succeeded" and len(value["steps"]) == 3
    ids = value["capsule_id"], value["run_id"]
    bundle = workspace.export(*ids)
    asset = data / "workspaces/owner/测试.csv"
    _write(asset, b"rows")
    sha = hashlib.sha256(asset.read_bytes()).hexdigest()
    blob_store.link_asset(data, asset, "text/csv", sha, 4)
    mcp = accounts.issue_mcp_key("owner")
    remote = accounts.issue_remote_session("owner")["session_token"]
    ticket = accounts.issue_elevated("owner", "root.backup")["token"]
    _cli(src, "login", "--user", "owner", "--password-stdin", stdin=PASSWORD + "\n")
    local = json.loads((data / "root/session.json").read_bytes())["token"]
    _write(private / "extra/key", FAKE)
    _write(data / "mcp-service.json", json.dumps({"enabled": True, "key_id": mcp["key_id"]}).encode())
    profile = _profile(data)
    saved = maintenance.backup(data, out, verify=True)
    index = json.loads((out / "backup.json").read_bytes())
    assert saved["verified"] and saved["files"] == len(index["files"])
    assert not index["secrets_included"] and not (out / "key store/private").exists()
    assert not any((out / path).exists() for path in backup_files.SESSION_FILES)
    forbidden = [FAKE, local.encode(), remote.encode(), mcp["key"].encode(), ticket.encode(),
                 (private / "session.key").read_bytes()]
    for path in out.rglob("*"):
        if path.is_file() and any(value in path.read_bytes() for value in forbidden):
            pytest.fail("A sign-in escaped into the backup", pytrace=False)
    assert json.loads((out / PROFILE).read_bytes()) == profile
    assert accounts.verify(local)["username"] == "owner"
    assert accounts.verify_remote_session(remote)["sub"] == "owner"
    assert accounts.verify_mcp_key(mcp["key"])["username"] == "owner"

    monkeypatch.delenv("OPERONSI_SECRETS")
    restored = maintenance.restore(dest, dest / "data", out)
    restored_data = dest / "data"
    assert restored["root_id"] == (restored_data / "root_id").read_text().strip() != saved["root_id"]
    assert not restored["adopted_identity"] and restored["source"] == str(out)
    assert not restored["bootstrap_token"] and not mcp_service.read_service(dest)["enabled"]
    assert not (restored_data / "root/session.json").exists()
    restored_accounts = Accounts(restored_data, dest / "secrets")
    for check, key in ((restored_accounts.verify, local), (restored_accounts.verify_remote_session, remote),
                       (restored_accounts.verify_mcp_key, mcp["key"])):
        with pytest.raises(AccountsError):
            check(key)
    # Legacy shared profiles remain sanitized on disk and are not personal connections.
    assert json.loads((restored_data / PROFILE).read_bytes()) == profile
    assert not RemoteAdapter(dest, restored_data, actor="owner").list()
    assert _cli(dest, "login", "--user", "owner", "--password-stdin", stdin=PASSWORD + "\n")["logged_in"]
    assert _cli(dest, "analysis", "result", "--capsule", ids[0], "--run", ids[1]) == value
    assert _cli(dest, "analysis", "export", "--capsule", ids[0], "--run", ids[1]) == bundle
    again = _cli(dest, "analysis", "run", "--capsule", ids[0])
    assert again["run_id"] != ids[1] and again["result_sha256"] == value["result_sha256"]
    assert (restored_data / asset.relative_to(data)).read_bytes() == b"rows"
    blob_store.supply(restored_data, {"sha256": sha}, None)


@pytest.mark.parametrize("adopt", [True, False])
def test_backup_and_legacy_restore_both_filter_sign_ins_even_when_declared_clean(tmp_path, monkeypatch, adopt):
    data, out, root = tmp_path / "data", tmp_path / "export", tmp_path / "restored"
    expected = _seed(data, monkeypatch)
    report = maintenance.backup(data, out, verify=True)
    _clean(out)
    assert report["verified"] and report["root_id"] == "existing-root"
    assert json.loads((out / PROFILE).read_bytes()) == expected
    assert all((data / path).read_bytes() == FAKE for path in PRIVATE)

    # Simulate a previously produced backup whose manifest is valid but contains session state.
    _seed(out, monkeypatch)
    _write(out / "keys/private/session.key", FAKE)
    index = json.loads((out / "backup.json").read_bytes())
    index["files"] = [
        {"path": p.relative_to(out).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
         "size": p.stat().st_size}
        for p in out.rglob("*") if p.is_file() and p != out / "backup.json"
    ]
    (out / "backup.json").write_text(json.dumps(index), encoding="utf-8")
    monkeypatch.delenv("OPERONSI_SECRETS")
    target = root / "data"
    _write(target / "root_id", b"keep-existing\n")
    result = maintenance.restore(root, target, out, adopt_identity=adopt)
    identity = "existing-root" if adopt else "keep-existing"
    assert result["adopted_identity"] == adopt
    assert result["root_id"] == (target / "root_id").read_text().strip() == identity
    assert result["sessions_cleared"] == 5 and result["files"] < len(index["files"])
    bootstrap = target / "root/bootstrap-token"
    assert result["bootstrap_token"] == str(bootstrap) and FAKE not in bootstrap.read_bytes()
    assert not any(FAKE in p.read_bytes() for p in target.rglob("*") if p.is_file())
    assert json.loads((target / PROFILE).read_bytes()) == expected


def test_backup_refuses_unmarked_busy_root_and_skips_its_own_output(tmp_path):
    data = tmp_path / "data"
    _write(data / "mailbox/agent/1/running/active.json", b"{}")
    _write(data / "mailbox/agent/1/done/done.json", b"{}")
    with pytest.raises(maintenance.MaintenanceError, match="running plans"):
        maintenance.backup(data, data / "snapshot")
    result = maintenance.backup(data, data / "snapshot", verify=True, allow_running=True)
    assert result["verified"] and not (data / "snapshot/snapshot").exists()
    assert not (data / "snapshot/mailbox/agent/1/running").exists()
    assert (data / "snapshot/mailbox/agent/1/done/done.json").is_file()


@pytest.mark.parametrize("bad", ["../outside", "/outside", "C:/outside", "a\\b", "a//b", "a/./b",
                                "a/../b", "NUL", "a/file:stream", "a/dir. ", "backup.json", ""])
def test_invalid_manifest_path_never_writes_to_target(tmp_path, bad):
    source, root = tmp_path / "source", tmp_path / "root"
    _write(source / "backup.json", json.dumps({"schema": "backup/1", "files": [{"path": bad}]}).encode())
    with pytest.raises(maintenance.MaintenanceError) as error:
        maintenance.restore(root, root / "data", source)
    assert error.value.code == "backup_invalid"
    assert not root.exists()


@pytest.mark.parametrize("active", ["root/session.json", "accounts/accounts.json", "root/remotes/lab.json",
                                   "remote_sessions.json", "keys/private/session.key", "workspaces/alice/table.csv",
                                   "root_id/nested.txt"])
def test_restore_never_overwrites_a_populated_target(tmp_path, active):
    data, out, root = tmp_path / "data", tmp_path / "export", tmp_path / "dest"
    _write(data / "root_id", b"source\n")
    maintenance.backup(data, out)
    path = root / "data" / active
    _write(path, FAKE)
    with pytest.raises(maintenance.MaintenanceError) as caught:
        maintenance.restore(root, root / "data", out, adopt_identity=True)
    assert caught.value.code == "restore_target_not_empty" and path.read_bytes() == FAKE


def test_tampered_file_or_missing_record_cannot_publish_partial_restore(tmp_path):
    data, out, root = tmp_path / "data", tmp_path / "export", tmp_path / "root"
    _write(data / "workspaces/alice/file", b"input")
    maintenance.backup(data, out)
    path = out / "workspaces/alice/file"
    for raw in (b"other", None):
        if raw is None:
            path.unlink()
        else:
            path.write_bytes(raw)
        with pytest.raises(maintenance.MaintenanceError) as exc:
            maintenance.restore(root, root / "data", out)
        assert exc.value.code == "backup_invalid"
        assert not (root / "data").exists()


def _directory_link(link, source):
    if os.name == "nt":
        from _winapi import CreateJunction
        CreateJunction(str(source), str(link))
    else:
        link.symlink_to(source, target_is_directory=True)


def test_manual_and_installer_snapshots_do_not_follow_aliases(tmp_path, monkeypatch):
    data = tmp_path / "data"
    _seed(data, monkeypatch)
    source = data / "keys/private/anything.bin"
    (data / "alias").hardlink_to(source)
    linked = data / "dir-alias"
    _directory_link(linked, source.parent)
    if os.name != "nt":
        (data / "file-alias").symlink_to(source)
    out = tmp_path / "out"
    maintenance.backup(data, out, verify=True)
    for directory in (out, install_server._backup_data(data, 2)):
        _clean(directory)
        for alias in ("dir-alias", "file-alias", "alias"):
            assert not (directory / alias).exists()


def test_installed_updater_and_rollback_work_without_checkout_or_current_directory_imports(
        archives, tmp_path, monkeypatch):
    first, second = archives
    install = tmp_path / "application"
    data = tmp_path / "custom data"
    for archive in archives:
        with zipfile.ZipFile(archive) as release:
            assert "operonsi/backup_files.py" in release.namelist()
    install_server.install(first, install, data_root=data)
    helper = install / "bin/operonsi_backup_files.py"
    assert helper.read_bytes() == (install / "releases/1/operonsi/backup_files.py").read_bytes()
    _seed(data, monkeypatch)
    _write(data / "secrets/other", FAKE)
    _write(data / "accounts/accounts.json", b"before-account")
    _write(data / "workspaces/alice/restore-me.csv", b"before")
    # The installer must locate its own copy even when launched from an unrelated directory.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}

    def run(command, *args):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(install / "bin/install_server.py"), command,
             "--install-root", str(install), *args], cwd=tmp_path, env=env, capture_output=True,
            encoding="utf-8", timeout=60)
        assert result.returncode == 0, result.stderr

    run("update", "--source", str(second))
    assert install_server.current_build(install) == 2
    snapshot = data / "backup/pre-2"
    _clean(snapshot)
    assert not (snapshot / "secrets/other").exists()
    assert not (snapshot / "backup").exists()
    assert all((data / name).read_bytes() == FAKE for name in PRIVATE)
    assert (data / "workspaces/alice/restore-me.csv").read_bytes() == b"before"

    # An interrupted installation can have a pre-filter snapshot on disk.
    _write(snapshot / "root/session.json", b"old local session")
    _write(snapshot / "remote_sessions.json", b"old remote sessions")
    _write(snapshot / "keys/private/legacy", b"old private file")
    _profile(snapshot)
    _write(data / "accounts/accounts.json", b"current-account")
    _write(data / PROFILE, b"current profile")
    _write(data / "root/session.json", b"current local session")
    _write(data / "remote_sessions.json", b"current remote sessions")
    _write(data / "workspaces/alice/added.csv", b"new")
    _write(data / "workspaces/alice/tmp/backup/results.csv", b"edited")
    _write(data / "keys/private/active", b"current secret")
    (data / "workspaces/alice/restore-me.csv").unlink()
    marker = {"schema": install_server.UPDATE_STATE_SCHEMA, "stage": "switching",
              "target_build": 2, "previous_build": 1, "backup": str(snapshot)}
    _write(install / "update-state.json", json.dumps(marker).encode())
    run("rollback")
    assert install_server.current_build(install) == 1
    assert (data / "workspaces/alice/restore-me.csv").read_bytes() == b"before"
    assert (data / "workspaces/alice/added.csv").read_bytes() == b"new"
    assert (data / "workspaces/alice/tmp/backup/results.csv").read_bytes() == b"edited"
    assert (data / "keys/private/active").read_bytes() == b"current secret"
    assert (data / "accounts/accounts.json").read_bytes() == b"current-account"
    assert (data / PROFILE).read_bytes() == b"current profile"
    assert (data / "root/session.json").read_bytes() == b"current local session"
    assert (data / "remote_sessions.json").read_bytes() == b"current remote sessions"
    assert not (data / "keys/private/legacy").exists()
    assert not (install / "update-state.json").exists()


def test_retry_failed_backup_preserves_last_working_snapshot(tmp_path, monkeypatch):
    data = tmp_path / "data"
    _write(data / "workspaces/alice/rows.csv", b"previous")
    first = install_server._backup_data(data, 2)
    _write(data / "workspaces/alice/rows.csv", b"next")

    def fail(*args, **kwargs):
        raise OSError("simulated failed copy")

    with monkeypatch.context() as patch:
        patch.setattr(backup_files.shutil, "copyfileobj", fail)
        with pytest.raises(install_server.InstallerError, match="snapshot"):
            install_server._backup_data(data, 2)
    assert (first / "workspaces/alice/rows.csv").read_bytes() == b"previous"
    assert list(first.parent.iterdir()) == [first]
    second = install_server._backup_data(data, 2)
    assert (second / "workspaces/alice/rows.csv").read_bytes() == b"next"


def test_rollback_rejects_non_snapshot_path(tmp_path):
    data = tmp_path / "data"
    (data / "backup").mkdir(parents=True)
    outside = tmp_path / "outside/pre-2"
    _write(outside / "other", b"other")
    with pytest.raises(OSError):
        install_server._restore_data(data, outside)
    assert not (data / "other").exists()


@pytest.mark.parametrize("record", ["session.key", "remote-sessions/" + "b" * 64 + ".json",
                                    "remote-sessions/." + "d" * 32 + ".tmp"])
def test_retired_secrets_directory_filtered_after_configuration_change(tmp_path, record):
    data, out, dest = tmp_path / "data", tmp_path / "archive", tmp_path / "destination"
    secret = Path("retired/store")
    sibling = secret / "a-private-key"
    paths = (sibling, secret / record)
    for path in paths:
        _write(data / path, FAKE)
    public = Path("workspaces/alice/remote-sessions/notes.txt")
    _write(data / public, b"notes")
    maintenance.backup(data, out, verify=True)
    snapshot = install_server._backup_data(data, 2)
    for directory in (out, snapshot):
        assert (directory / public).read_bytes() == b"notes"
        assert not (directory / secret).exists()
        for path in paths:
            _write(directory / path, FAKE)
    # Both forms of legacy restore must also exclude siblings appearing before the marker.
    manifest = json.loads((out / "backup.json").read_bytes())
    for path in paths:
        manifest["files"].append({"path": path.as_posix(), "size": len(FAKE),
                                  "sha256": hashlib.sha256(FAKE).hexdigest()})
    (out / "backup.json").write_text(json.dumps(manifest))
    maintenance.restore(dest, dest / "data", out)
    for path in paths:
        (data / path).unlink()
    install_server._restore_data(data, snapshot)
    for directory in (dest / "data", data):
        assert (directory / public).read_bytes() == b"notes"
        assert not any((directory / path).exists() for path in paths)


def test_profile_alias_and_malformed_profiles_never_escape(tmp_path):
    data, out = tmp_path / "data", tmp_path / "out"
    _profile(data)
    (data / "alias").hardlink_to(data / PROFILE)
    _write(data / "root/remotes/damaged.json", b"{" + FAKE)
    maintenance.backup(data, out, verify=True)
    for directory in (out, install_server._backup_data(data, 2)):
        assert not (directory / "alias").exists()
        assert not (directory / PROFILE).exists()
        assert not (directory / "root/remotes/damaged.json").exists()
        assert not any(FAKE in p.read_bytes() for p in directory.rglob("*") if p.is_file())


def test_backup_rejects_overlapping_secret_and_export_destinations(tmp_path, monkeypatch):
    data, out = tmp_path / "data", tmp_path / "out"
    _write(data / "workspaces/alice/rows.csv", b"rows")
    monkeypatch.setenv("OPERONSI_SECRETS", str(data))
    with pytest.raises(maintenance.MaintenanceError):
        maintenance.backup(data, out)
    with pytest.raises(install_server.InstallerError):
        install_server._backup_data(data, 2)
    assert not out.exists() and not (data / "backup").exists()
    monkeypatch.setenv("OPERONSI_SECRETS", str(data / "private"))
    with pytest.raises(maintenance.MaintenanceError):
        maintenance.backup(data, data / "private/backup")
    assert not (data / "private").exists()


def test_missing_snapshot_preserves_interruption_marker_and_active_release(archives, tmp_path):
    first, second = archives
    install = tmp_path / "install"
    install_server.install(first, install)
    install_server.update(second, install)
    snapshot = install / "data/backup/pre-2"
    snapshot.rename(snapshot.parent / "misplaced")
    marker = {"schema": install_server.UPDATE_STATE_SCHEMA, "stage": "switching",
              "target_build": 2, "previous_build": 1, "backup": str(snapshot)}
    _write(install / "update-state.json", json.dumps(marker).encode())
    with pytest.raises(install_server.InstallerError) as exc:
        install_server.rollback(install)
    assert exc.value.code == "rollback_failed"
    assert install_server.current_build(install) == 2
    assert install_server.status(install)["interrupted"]
    (snapshot.parent / "misplaced").rename(snapshot)
    assert install_server.rollback(install)["current"] == 1


def test_changed_profile_after_verification_cannot_publish_restore(tmp_path, monkeypatch):
    data, out, dest = tmp_path / "data", tmp_path / "out", tmp_path / "dest"
    _profile(data)
    maintenance.backup(data, out)
    verify = maintenance._verify_backup

    def change(*args, **kwargs):
        result = verify(*args, **kwargs)
        _write(out / PROFILE, b'{"name": "other", "channel": "ssh"}')
        return result

    monkeypatch.setattr(maintenance, "_verify_backup", change)
    with pytest.raises(maintenance.MaintenanceError):
        maintenance.restore(dest, dest / "data", out)
    assert not (dest / "data").exists()


@pytest.fixture
def backup_peer(tmp_path):
    from test_compute_service_live import _port, _running
    root = tmp_path / "peer"
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("chief", "owner", password="Chief-Test-12345")
    accounts.create("worker", "user", password="Worker-Test-12345")
    with _running(root, _port()) as (service, _):
        yield service


def test_real_saved_remote_sign_in_requires_login_after_restore(tmp_path, monkeypatch, backup_peer):
    from operonsi.account_settings import settings_path
    client, dest = tmp_path / "client", tmp_path / "dest"
    data, out = client / "data", tmp_path / "backup"
    private = data / "key store"
    actor = Accounts(data, private).create("alice", "owner", password=PASSWORD)["account"]
    settings = settings_path(data, actor).relative_to(data)
    with monkeypatch.context() as context:
        context.setenv("OPERONSI_SECRETS", str(private))
        adapter = RemoteAdapter(client, data, actor="alice")
    origin = backup_peer["url"]
    adapter.add("lab", "https", target=origin, ca=backup_peer["ca"])
    pin = adapter.connect("lab")["root_id"]
    adapter.login("lab", "Worker-Test-12345", username="worker")
    assert adapter.check("lab")["signed_in"]
    credential, = (private / "remote-sessions").glob("*.json")
    with monkeypatch.context() as context:
        context.setenv("OPERONSI_SECRETS", str(private))
        maintenance.backup(data, out, verify=True)
        snapshot = install_server._backup_data(data, 2)
    for directory in (out, snapshot):
        assert not (directory / "key store").exists()
        profile = json.loads((directory / settings).read_bytes())["connections"]["lab"]
        assert profile == {"name": "lab", "channel": "https", "target": origin + "/"}
        for path in directory.rglob("*"):
            if path.is_file() and (b"rses1_" in path.read_bytes() or credential.stem.encode() in path.read_bytes()):
                pytest.fail("Private peer material was copied", pytrace=False)
    assert adapter.check("lab")["signed_in"]
    maintenance.restore(dest, dest / "data", out)
    restored = RemoteAdapter(dest, dest / "data", actor="alice")
    with pytest.raises(RemoteError) as denied:
        restored.check("lab")
    assert denied.value.code == "remote_unverified"
    assert not restored.get("lab")["session_saved"]
    restored.remove("lab")
    restored.add("lab", "https", target=origin, ca=backup_peer["ca"])
    assert restored.connect("lab")["root_id"] == pin
    with pytest.raises(RemoteError) as denied:
        restored.check("lab")
    assert denied.value.code == "remote_login_required"
    assert restored.login("lab", "Worker-Test-12345", username="worker")["root_id"] == pin
    assert restored.check("lab", expected_root_id=pin, expected_account="worker")["signed_in"]


def test_legacy_browser_profiles_never_copy_userinfo_or_queries(tmp_path):
    data, out = tmp_path / "data", tmp_path / "out"
    for i, target in enumerate(("https://example.org/", "https://user:%s@example.org/" % FAKE.decode(),
                                "https://example.org/?token=" + FAKE.decode(), "https://example.org/" + FAKE.decode())):
        profile = {"name": str(i), "channel": "https", "target": target, "account": FAKE.decode()}
        _write(data / f"root/remotes/{i}.json", json.dumps(profile).encode())
    maintenance.backup(data, out, verify=True)
    for directory in (out, install_server._backup_data(data, 2)):
        link, = (directory / "root/remotes").glob("*.json")
        assert json.loads(link.read_bytes()) == {"name": "0", "channel": "https", "target": "https://example.org/"}
        assert not any(FAKE in p.read_bytes() for p in directory.rglob("*") if p.is_file())


def test_adoption_rejects_mismatched_index_and_identity(tmp_path):
    data, out, dest = tmp_path / "data", tmp_path / "out", tmp_path / "dest"
    _write(data / "root_id", b"source\n")
    maintenance.backup(data, out)
    manifest = json.loads((out / "backup.json").read_bytes())
    manifest["root_id"] = "unrelated"
    (out / "backup.json").write_text(json.dumps(manifest))
    with pytest.raises(maintenance.MaintenanceError):
        maintenance.restore(dest, dest / "data", out, adopt_identity=True)
    assert not (dest / "data").exists()


def test_custom_bootstrap_records_do_not_travel_with_user_files(tmp_path):
    data, out, dest = tmp_path / "data", tmp_path / "export", tmp_path / "dest"
    custom = Path("workspaces/alice/onboarding")
    Accounts(data, tmp_path / "secrets").mint_bootstrap_token(data / custom)
    token = json.loads((data / custom).read_bytes())["token"].encode()
    ordinary = Path("workspaces/alice/other.json")
    _write(data / ordinary, b'{"token": "ordinary", "schema": "operonsi-study/1"}')
    maintenance.backup(data, out, verify=True)
    for directory in (out, install_server._backup_data(data, 2)):
        assert not (directory / custom).exists()
        assert (directory / ordinary).read_bytes() == (data / ordinary).read_bytes()
        if any(token in p.read_bytes() for p in directory.rglob("*") if p.is_file()):
            pytest.fail("A bootstrap token was copied", pytrace=False)
    _write(out / custom, (data / custom).read_bytes())
    manifest = json.loads((out / "backup.json").read_bytes())
    digest, size = backup_files.digest(out, custom)
    manifest["files"].append({"path": custom.as_posix(), "sha256": digest, "size": size})
    (out / "backup.json").write_text(json.dumps(manifest))
    maintenance.restore(dest, dest / "data", out)
    assert not (dest / "data" / custom).exists()
    if token in (dest / "data/root/bootstrap-token").read_bytes():
        pytest.fail("A bootstrap token was reused", pytrace=False)


def test_rollback_never_follows_a_linked_destination(tmp_path):
    data, external = tmp_path / "data", tmp_path / "external"
    snapshot = data / "backup/pre-2"
    _write(snapshot / "workspaces/alice/rows", b"rows")
    external.mkdir()
    _directory_link(data / "workspaces", external)
    with pytest.raises(OSError):
        install_server._restore_data(data, snapshot)
    assert not list(external.iterdir())


@pytest.mark.parametrize("relative", ["backup", "backup/pre-2", "backup/pre-2/vault"])
def test_rollback_location_must_never_replace_a_private_directory(tmp_path, relative):
    data = tmp_path / "data"
    snapshot = data / "backup/pre-2"
    private = data / relative
    _write(private / "private", FAKE)
    _write(snapshot / "other", b"snapshot data")
    with pytest.raises(install_server.InstallerError):
        install_server._backup_data(data, 2, secrets_root=private)
    with pytest.raises(OSError):
        install_server._restore_data(data, snapshot, secrets_root=private)
    assert (private / "private").read_bytes() == FAKE
    assert (snapshot / "other").read_bytes() == b"snapshot data"
    assert not (data / "other").exists()
