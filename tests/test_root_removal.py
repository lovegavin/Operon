"""Lifecycle evidence in isolated installations. See docs/protocol/identity.md."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import Mock

import pytest

from operonsi import root_removal as removal, removal_payload as payload
from operonsi.host_service import service_lock
from operonsi.engine.fs import atomic_json


@pytest.fixture
def deployed(tmp_path, monkeypatch):
    for name in ("OPERONSI_ROOT", "OPERONSI_DATA", "OPERONSI_SECRETS"):
        monkeypatch.delenv(name, raising=False)
    folder = tmp_path / "local root [test] ' &"
    folder.mkdir()
    for name in payload.FILES:
        (folder / name).write_text(name)
    for name in payload.TREES:
        (folder / name).mkdir()
    (folder / "python/runtime").write_bytes(b"test")
    if os.name != "nt":
        (folder / "python/python3").symlink_to("runtime")
    payload.stamp(folder)
    monkeypatch.setattr(removal, "_confirm", Mock())
    monkeypatch.setattr(removal.scheduler, "register", Mock())
    monkeypatch.setattr(removal.scheduler, "unregister", Mock())
    clock = [1800000000.25]
    monkeypatch.setattr(removal, "_now", lambda: clock[0])
    return folder, clock


def test_schedule_once_public_status_cancellation_and_stale_callback(deployed):
    folder, clock = deployed
    root = folder / "workspace"
    assert removal.control(folder, "status") is None and not root.exists()
    plan = removal.control(folder, "schedule")
    assert removal._confirm.call_count == 1
    assert plan["deadline"] == 1800000001 + 60 * 86400
    clock[0] += 20000
    assert removal.control(folder, "schedule") == plan == removal.control(folder, "status")
    assert removal._confirm.call_count == 1
    assert removal.public_state(root) == {"deadline": plan["deadline"], "due": False}
    clock[0] = plan["deadline"] - 1
    removal.control(folder, "check", plan["id"])
    assert removal.control(folder, "status")["state"] == "pending"
    assert removal.control(folder, "cancel")["state"] == "cancelled"
    removal.scheduler.unregister.assert_called_once()
    assert removal.public_state(root) is None
    clock[0] += 5
    removal.control(folder, "check", plan["id"])
    second = removal.control(folder, "schedule")
    assert second["id"] != plan["id"]
    clock[0] = second["deadline"] + 1
    removal.control(folder, "check", plan["id"])
    assert removal.control(folder, "status") == second
    assert removal.public_state(root)["due"] is True


def test_schedule_requires_confirmation_and_working_scheduler(deployed, monkeypatch):
    folder, _ = deployed
    removal._confirm.side_effect = ValueError("No")
    with pytest.raises(ValueError):
        removal.control(folder, "schedule")
    removal.scheduler.register.assert_not_called()
    assert not (folder / removal.PLAN).exists()
    removal._confirm.side_effect = None
    removal.scheduler.register.side_effect = OSError("Timer failed")
    with pytest.raises(OSError):
        removal.control(folder, "schedule")
    assert not (folder / removal.PLAN).exists()
    monkeypatch.setenv("OPERONSI_DATA", str(folder.parent))
    with pytest.raises(ValueError):
        removal.control(folder, "schedule")


@pytest.mark.parametrize("change", ["path", "principal", "deadline", "root", "state", "id", "created", "identities"])
def test_refuse_changed_request(deployed, change):
    folder, clock = deployed
    plan = removal.control(folder, "schedule")
    clock[0] = plan["deadline"]
    replacement = dict(plan)
    replacement[change] = "S-1-0-0" if change == "principal" else "invalid"
    atomic_json(folder / removal.PLAN, replacement)
    with pytest.raises((ValueError, PermissionError)):
        removal.control(folder, "check", plan["id"])
    assert (folder / "python/runtime").read_bytes() == b"test"


@pytest.mark.parametrize("change", ["alias", "hardlink", "swap", "runtime", "nested", "mount", "root", "lock", "update"])
def test_unsafe_files_fail_before_any_deletion(deployed, change, monkeypatch):
    folder, clock = deployed
    plan = removal.control(folder, "schedule")
    outside = folder.parent / "keep"
    outside.write_bytes(b"keep")
    data = folder / "workspace/data"
    if change == "alias":
        try:
            (data / "external").symlink_to(outside)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                pytest.skip("Symbolic link privilege unavailable")
            raise
    elif change == "hardlink":
        os.link(outside, data / "external")
    elif change == "runtime":
        (folder / "python/unrelated").write_bytes(b"mine")
    elif change == "swap":
        data.rename(folder / "saved")
        shutil.copytree(folder / "saved", data)
    elif change == "nested":
        (data / "other/python").mkdir(parents=True)
        (data / "other/uninstall.cmd").touch()
    elif change == "mount":
        monkeypatch.setattr("operonsi.removal_cleanup._mount_guard", Mock(side_effect=ValueError()))
    elif change == "root":
        (data / "root_id").write_text("someone else")
    elif change == "lock":
        os.link(outside, data / "service.lock")
    else:
        (folder / ".operonsi-updates").mkdir()
        (folder / ".operonsi-updates/notes").touch()
    clock[0] = plan["deadline"]
    with pytest.raises((OSError, ValueError)):
        removal.control(folder, "check", plan["id"])
    assert outside.read_bytes() == b"keep"
    assert (folder / "LICENSE").is_file()
    removal.scheduler.unregister.assert_not_called()


@pytest.mark.skipif(os.name == "nt", reason="Linux local deletion path")
@pytest.mark.parametrize("extras", [True, False])
def test_due_waits_for_lease_and_removes_only_verified_installation(deployed, extras):
    folder, clock = deployed
    plan = removal.control(folder, "schedule")
    root = folder / "workspace"
    (root / "data/mail").write_bytes(b"user mail")
    outside = folder.parent / "not part of root"
    outside.write_text("untouched")
    if extras:
        (folder / "keep.txt").write_text("mine")
        (root / "bin").mkdir()
        (root / "bin/readme").write_text("unrelated")
    with service_lock(root) as free:
        assert free
        clock[0] = plan["deadline"] + 120
        removal.control(folder, "check", plan["id"])
        assert removal.control(folder, "status")["state"] == "pending"
        assert (root / "data/mail").is_file()
        removal.scheduler.unregister.assert_not_called()
    removal.control(folder, "check", plan["id"])
    removal.scheduler.unregister.assert_called_once()
    assert not (root / "data").exists() and not (folder / "python").exists()
    assert outside.read_text() == "untouched"
    if extras:
        assert (folder / "keep.txt").read_text() == "mine"
        assert (root / "bin/readme").read_text() == "unrelated"
    else:
        assert not folder.exists()


@pytest.mark.skipif(os.name != "posix", reason="Linux timer adapter")
def test_timer_edits_only_exact_registration(deployed, monkeypatch):
    import pwd
    from types import SimpleNamespace
    from operonsi import removal_linux as timer
    folder, _ = deployed
    plan = removal.control(folder, "schedule")
    original = b"# user tasks\n3 4 * * * /bin/true\n"
    contents = [original]
    def fake(*args, data=None):
        if args == ("-",):
            contents[0] = data
        return subprocess.CompletedProcess(args, 0, contents[0], b"")
    monkeypatch.setattr(timer, "_cron", fake)
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(folder.parent)))
    line = timer._line(folder, plan)
    assert b"check " + plan["id"].encode() in line
    assert line.startswith(b"*/5 * * * * ")
    timer._change(folder, plan, True)
    timer._change(folder, plan, True)
    assert contents[0] == original + line
    timer._change(folder, plan, False)
    assert contents[0] == original
    contents[0] += line.replace(b"check", b"changed")
    with pytest.raises(ValueError):
        timer._change(folder, plan, False)
    assert b"changed" in contents[0]


def test_earlier_unsafe_uninstall_functions_refuse_every_account(tmp_path):
    from operonsi import root_maintenance
    from scripts import install_server
    data = tmp_path / "data"
    data.mkdir()
    with pytest.raises(root_maintenance.MaintenanceError):
        root_maintenance.uninstall(tmp_path, data, tmp_path, purge_data=True, yes=True)
    with pytest.raises(install_server.InstallerError):
        install_server.uninstall(tmp_path, confirmed=True, purge_data=True)
    assert data.is_dir()


def test_timer_binds_both_dates_even_with_correct_interval(deployed):
    folder, _ = deployed
    plan = removal.control(folder, "schedule")
    plan["created"] -= removal.NOTICE + 300
    plan["deadline"] -= removal.NOTICE + 300
    atomic_json(folder / removal.PLAN, plan)
    with pytest.raises(ValueError):
        removal.control(folder, "check", plan["id"])
    assert (folder / "python/runtime").is_file()


@pytest.mark.skipif(os.name == "nt", reason="Linux local deletion path")
def test_retry_busy_workspace_and_preserve_replaced_launcher(deployed, monkeypatch):
    from operonsi import removal_cleanup
    folder, clock = deployed
    root = folder / "workspace"
    plan = removal.control(folder, "schedule")
    clock[0] = plan["deadline"]
    (root / "data/busy").touch()
    (root / "bin").mkdir()
    extra = root / "bin/operonsi"
    extra.write_bytes(b"personal file")
    actual = removal_cleanup._unlink

    def broken(path, *args):
        if path.name == "busy":
            raise PermissionError("busy")
        actual(path, *args)

    with monkeypatch.context() as patch:
        patch.setattr(removal_cleanup, "_unlink", broken)
        with pytest.raises(PermissionError):
            removal.control(folder, "check", plan["id"])
    removal.scheduler.unregister.assert_not_called()
    assert removal.control(folder, "status")["state"] == "removing"
    assert payload.verify(folder) == plan["payload"]
    removal.control(folder, "check", plan["id"])
    assert not (folder / "python").exists()
    assert extra.read_bytes() == b"personal file"


def test_timer_does_not_skip_busy_work_when_service_offline(deployed, monkeypatch):
    folder, clock = deployed
    plan = removal.control(folder, "schedule")
    clock[0] = plan["deadline"]
    (folder / "workspace/data/analysis").mkdir()
    drain = Mock(return_value=False)
    monkeypatch.setattr(removal, "_drain", drain)
    removal.control(folder, "check", plan["id"])
    drain.assert_called_once_with(folder)
    removal.scheduler.unregister.assert_not_called()
    assert removal.control(folder, "status")["state"] == "pending"


def test_runtime_replaced_during_drain_keeps_original_workspace(deployed, monkeypatch):
    folder, clock = deployed
    plan = removal.control(folder, "schedule")
    clock[0] = plan["deadline"]
    data = folder / "workspace/data/user-file"
    data.write_bytes(b"keep")
    runtime = folder / "python/runtime"

    def replace_same_bytes(_):
        other = folder / "new-runtime"
        shutil.copy2(runtime, other)
        os.replace(other, runtime)
        return True

    monkeypatch.setattr(removal, "_drain", replace_same_bytes)
    with pytest.raises(ValueError, match="changed while draining"):
        removal.control(folder, "check", plan["id"])
    assert data.read_bytes() == b"keep" and runtime.read_bytes() == b"test"
    assert removal.control(folder, "status")["state"] == "pending"
    removal.scheduler.unregister.assert_not_called()
