"""Windows removal policy under docs/protocol/identity.md, without registering OS tasks."""

from contextlib import nullcontext
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

from operonsi import removal_windows as windows
from operonsi.version import PRODUCT


USER = "S-1-5-21-10-20-30-1001"
OTHER = "S-1-5-21-10-20-30-1002"
ADMINS = "S-1-5-32-544"


@pytest.fixture
def installation(tmp_path, monkeypatch):
    base = tmp_path / "本地 root"
    (base / "python").mkdir(parents=True)
    (base / "python/python.exe").write_bytes(b"placeholder")
    monkeypatch.setattr(windows, "_identity", lambda _: (USER, USER, USER, False))
    monkeypatch.setattr(windows, "_com", nullcontext)
    return base


def test_bound_account_and_default_group_owner(installation, monkeypatch):
    assert windows.principal(installation) == USER
    with pytest.raises(PermissionError):
        windows.principal(installation, scheduled=OTHER)
    for identity in [(USER, OTHER, USER, False), (USER, ADMINS, USER, True), (USER, ADMINS, ADMINS, False)]:
        monkeypatch.setattr(windows, "_identity", lambda _, record=identity: record)
        with pytest.raises(PermissionError):
            windows.principal(installation)
    monkeypatch.setattr(windows, "_identity", lambda _: (USER, ADMINS, ADMINS, True))
    assert windows.principal(installation) == USER
    monkeypatch.setattr(windows, "_identity", lambda _: (USER, ADMINS, USER, False))
    assert windows.principal(installation, scheduled=USER) == USER
    monkeypatch.setattr(windows, "_identity", lambda _: (OTHER, ADMINS, ADMINS, True))
    with pytest.raises(PermissionError):
        windows.principal(installation, scheduled=USER)


def test_rejects_aliases_and_nonlocal_paths(installation):
    for path in (Path("."), installation / ".." / installation.name, Path(installation.anchor)):
        with pytest.raises(PermissionError):
            windows.principal(path)
    alias = installation.parent / "redirect"
    try:
        alias.symlink_to(installation, target_is_directory=True)
    except OSError:
        pytest.skip("Creating test links requires OS support")
    with pytest.raises(PermissionError):
        windows.principal(alias)
    with pytest.raises(PermissionError):
        windows._check_path(alias / "python/python.exe", file=True)


class Collection(list):
    @property
    def Count(self):
        return len(self)

    def Create(self, kind):
        item = NS(Type=kind, Repetition=NS(Duration=""), EndBoundary="")
        self.append(item)
        return item

    def Item(self, number):
        return self[number - 1]


class NoTask(Exception):
    hresult = -2147352567
    excepinfo = (0, None, None, None, 0, -2147024894)


class Task(NS):
    @property
    def XmlText(self):
        return ("<Task><Principals><Principal><UserId>" + self.Principal.UserId
                + "</UserId></Principal></Principals></Task>")


class Scheduler(dict):
    def NewTask(self, flags):
        assert flags == 0
        return Task(Principal=NS(), Settings=NS(), Triggers=Collection(), Actions=Collection())

    def GetTask(self, name):
        if name not in self:
            raise NoTask()
        return self[name]

    def RegisterTaskDefinition(self, name, task, flags, user, password, logon):
        assert (flags, user, password, logon) == (2, USER, None, 3)
        assert name not in self
        self[name] = NS(Definition=task)

    def DeleteTask(self, name, flags):
        assert flags == 0
        del self[name]


@pytest.fixture
def schedule(monkeypatch):
    tasks = Scheduler()
    monkeypatch.setattr(windows, "_scheduler", lambda: (tasks, tasks))
    return tasks, {"id": "f0" * 16, "principal": USER, "deadline": 1900000000.25}


def test_fixed_check_action_and_missed_deadlines(installation, schedule):
    tasks, plan = schedule
    windows.register(installation, plan)
    windows.register(installation, plan)
    assert list(tasks) == ["OperonSI-Removal-" + plan["id"]]
    task = next(iter(tasks.values())).Definition
    assert vars(task.Principal) == {"UserId": USER, "LogonType": 3, "RunLevel": 0}
    trigger, = task.Triggers
    assert trigger.Type == 1 and trigger.Enabled
    assert datetime.fromisoformat(trigger.StartBoundary) == datetime.fromtimestamp(1900000001, timezone.utc)
    assert trigger.Repetition.Interval == "PT1H"
    assert task.Settings.Enabled and task.Settings.StartWhenAvailable
    assert task.Settings.MultipleInstances == 2 and task.Settings.ExecutionTimeLimit == "PT0S"
    assert not task.Settings.DisallowStartIfOnBatteries and not task.Settings.StopIfGoingOnBatteries
    action, = task.Actions
    assert action.Type == 0 and action.Path == str(installation / "python/python.exe")
    assert action.WorkingDirectory == str(installation)
    assert action.Arguments == "-I -B -X utf8 -m operonsi.root_removal check " + plan["id"]
    with pytest.raises(FileExistsError):
        windows.register(installation, dict(plan, deadline=plan["deadline"] + 86400))
    windows.unregister(installation, plan)
    windows.unregister(installation, plan)
    assert not tasks


@pytest.mark.parametrize("change", [
    lambda t: setattr(t.Principal, "UserId", OTHER),
    lambda t: setattr(t.Principal, "RunLevel", 1),
    lambda t: setattr(t.Principal, "LogonType", 5),
    lambda t: t.Actions.Create(0),
    lambda t: setattr(t.Actions[0], "Type", 5),
    lambda t: setattr(t.Actions[0], "Path", "other"),
    lambda t: setattr(t.Actions[0], "Arguments", "other"),
    lambda t: setattr(t.Actions[0], "WorkingDirectory", "other"),
])
def test_conflicting_tasks_are_never_overwritten_or_cancelled(installation, schedule, change):
    tasks, plan = schedule
    windows.register(installation, plan)
    existing = next(iter(tasks.values()))
    change(existing.Definition)
    for operation in windows.register, windows.unregister:
        with pytest.raises(PermissionError):
            operation(installation, plan)
        assert list(tasks.values()) == [existing]


def test_malformed_requests_and_scheduler_failures(installation, schedule, monkeypatch):
    tasks, plan = schedule
    for field, value in (("id", "x"), ("id", "0" * 32 + " "), ("id", "F" * 32),
                         ("deadline", True), ("deadline", float("inf")), ("deadline", float("nan")),
                         ("deadline", -1), ("deadline", 10**500), ("principal", OTHER)):
        with pytest.raises((ValueError, PermissionError)):
            windows.register(installation, {**plan, field: value})
    assert not tasks

    def denied(*args):
        raise PermissionError("OS denied")

    monkeypatch.setattr(tasks, "RegisterTaskDefinition", denied)
    with pytest.raises(PermissionError):
        windows.register(installation, plan)
    monkeypatch.setattr(tasks, "GetTask", denied)
    with pytest.raises(PermissionError):
        windows.unregister(installation, plan)


class Registry:
    HKEY_CURRENT_USER, KEY_WOW64_64KEY, KEY_READ, KEY_SET_VALUE, REG_DWORD, REG_SZ = range(1, 7)

    def __init__(self, folder):
        self.values = {
            "DisplayName": "OperonSI Studio", "DisplayVersion": PRODUCT,
            "DisplayIcon": str(folder / "OperonSI Studio.exe"), "InstallLocation": str(folder),
            "UninstallString": '"' + str(folder / "Uninstall.exe") + '"',
            "NoModify": 1, "NoRepair": 1,
        }
        self.deleted = False
        self.opens = 0

    def OpenKey(self, hive, name, index, flags):
        assert (hive, name, index) == (self.HKEY_CURRENT_USER, windows._REGKEY, 0)
        assert flags == self.KEY_READ | self.KEY_SET_VALUE | self.KEY_WOW64_64KEY
        self.opens += 1
        return nullcontext(self)

    def QueryValueEx(self, key, name):
        v = self.values[name]
        return v, self.REG_DWORD if isinstance(v, int) else self.REG_SZ

    def DeleteValue(self, key, name):
        del self.values[name]

    def QueryInfoKey(self, key):
        return 0, len(self.values), 0

    def DeleteKeyEx(self, hive, name, *, access):
        assert (hive, name, access) == (self.HKEY_CURRENT_USER, windows._REGKEY, self.KEY_WOW64_64KEY)
        assert not self.values
        self.deleted = True


@pytest.fixture
def registration(installation, monkeypatch):
    registry = Registry(installation)
    monkeypatch.setitem(sys.modules, "winreg", registry)
    links = {}
    for name, args in [("programs", ""), ("desktop", "--other"), ("different", "")]:
        link = installation.parent / (name + ".lnk")
        link.write_bytes(b"shortcut")
        exe = "elsewhere" if name == "different" else str(installation / "OperonSI Studio.exe")
        links[link] = (exe, args)
    monkeypatch.setattr(windows, "_program_links", lambda: iter(links))
    monkeypatch.setattr(windows, "_shortcut_target", links.__getitem__)
    marker = installation / ".operonsi-studio-install"
    return registry, marker, list(links)


def test_portable_and_unregistered_setup_do_not_touch_windows(installation, registration):
    registry, marker, links = registration
    windows.cleanup_registration(installation)
    for content in ["", "unknown", f"OperonSI Studio {PRODUCT}|{installation}|1", f"OperonSI Studio {PRODUCT}|other|"]:
        marker.write_text(content, encoding="utf-16-le")
        windows.cleanup_registration(installation)
    assert registry.opens == 0 and all(path.exists() for path in links)


@pytest.mark.parametrize("key", ["InstallLocation", "UninstallString", "DisplayName", "DisplayIcon", "DisplayVersion"])
def test_installation_mismatch_leaves_registration_intact(installation, registration, key):
    registry, marker, links = registration
    marker.write_text(f"OperonSI Studio {PRODUCT}|{installation}|", encoding="utf-16-le")
    registry.values[key] = "mismatch"
    before = dict(registry.values)
    windows.cleanup_registration(installation)
    assert registry.values == before and not registry.deleted
    assert all(link.exists() for link in links)


@pytest.mark.parametrize("has_extra", [False, True])
def test_only_matching_registration_and_shortcuts_are_removed(installation, registration, has_extra):
    registry, marker, links = registration
    marker.write_text(f"OperonSI Studio {PRODUCT}|{installation}|", encoding="utf-16")
    if has_extra:
        registry.values["Preserve"] = "other"
    windows.cleanup_registration(installation)
    assert registry.deleted != has_extra
    assert registry.values == ({"Preserve": "other"} if has_extra else {})
    assert [link.exists() for link in links] == [False, True, True]


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows account and local shell link API")
def test_native_sid_and_private_link_in_temp_directory(tmp_path):
    import pythoncom
    from win32com.shell import shell

    folder = tmp_path / "安装 目录"
    folder.mkdir()
    assert windows.principal(folder).startswith("S-1-")
    target = folder / "OperonSI Studio.exe"
    target.write_bytes(b"placeholder")
    link_path = folder / "test.lnk"
    with windows._com():
        link = pythoncom.CoCreateInstance(
            shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
        )
        link.SetPath(str(target))
        link.SetArguments("--other")
        link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(link_path), True)
        assert windows._shortcut_target(link_path) == (str(target), "--other")


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows Task Scheduler COM definitions")
def test_native_task_xml_and_cancellation_in_memory(tmp_path, monkeypatch):
    from win32com.client.dynamic import Dispatch

    folder = tmp_path / "安装 目录"
    (folder / "python").mkdir(parents=True)
    (folder / "python/python.exe").write_bytes(b"placeholder")
    plan = {"id": "f0" * 16, "principal": windows.principal(folder), "deadline": 1900000000.25}

    class MemoryOnly(Scheduler):
        def RegisterTaskDefinition(self, name, task, flags, user, password, logon):
            assert user == plan["principal"] and windows._task_user(task) == user
            assert (flags, password, logon) == (2, None, 3)
            self[name] = NS(Definition=task)

    # Only TaskDefinition is native. No task folder is opened.
    with windows._com():
        service = Dispatch("Schedule.Service")
        service.Connect()
        memory = MemoryOnly()
        monkeypatch.setattr(windows, "_scheduler", lambda: (service, memory))
        windows.register(folder, plan)
        windows.register(folder, plan)
        assert len(memory) == 1
        windows.unregister(folder, plan)
        assert not memory


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows service leases and finalizer handles")
@pytest.mark.parametrize("preserve", [False, True])
def test_elapsed_local_plan_hands_runtime_to_finalizer_after_process_exit(tmp_path, preserve):
    import subprocess
    import time

    from operonsi import removal_payload as payload

    # This test only creates and operates on new, private fixture files.
    folder = tmp_path / "test root [临时] &"
    folder.mkdir()
    assert folder.resolve(strict=True).parent == tmp_path.resolve(strict=True)
    for name in payload.FILES:
        (folder / name).write_bytes(name.encode())
    for name in payload.TREES:
        (folder / name).mkdir()
    (folder / "THIRD_PARTY_NOTICES/fixture").write_bytes(b"fixture attribution")
    runtime = folder / "python/python.exe"
    runtime.write_bytes(b"fixture runtime")
    payload.stamp(folder)
    sentinel = tmp_path / "outside"
    sentinel.write_bytes(b"outside")
    if preserve:
        (folder / "unrelated").write_bytes(b"keep this")

    entry = """
import os, sys, time
from pathlib import Path
from unittest.mock import Mock
from operonsi import root_removal as removal
from operonsi.host_service import service_lock

folder = Path(sys.argv[1])
assert folder.resolve(strict=True) == folder and folder.name == "test root [临时] &"
assert (folder / 'python/python.exe').read_bytes() == b'fixture runtime'
removal._confirm = Mock()
removal.scheduler.register = Mock()
removal.scheduler.unregister = Mock()
removal.scheduler._scheduler = Mock(side_effect=AssertionError('Real scheduler must not be accessed'))
removal._now = lambda: int(time.time()) - removal.NOTICE - 120
os.chdir(folder)
plan = removal.control(folder, "schedule")
assert plan["deadline"] == plan["created"] + 60 * 86400 < time.time()
removal.scheduler.register.assert_called_once()
removal._now = time.time
root = folder / "workspace"
data = root / "data/mail"
data.write_bytes(b'test mail')
with service_lock(root) as free:
    assert free
    removal.control(folder, "check", plan["id"])
    assert removal.control(folder, "status") == plan
    assert data.read_bytes() == b'test mail'
    removal.scheduler.unregister.assert_not_called()
with (folder / 'python/python.exe').open('rb'):
    removal.control(folder, "check", plan["id"])
    removal.scheduler.unregister.assert_called_once()
    assert not data.exists()
    print('waiting for interpreter exit', flush=True)
    sys.stdin.readline()
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "SMTP_"))}
    with subprocess.Popen(
        [sys.executable, "-B", "-X", "utf8", "-c", entry, str(folder)],
        cwd=Path(__file__).resolve().parents[1], env=env, creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as process:
        try:
            assert process.stdout.readline().strip() == b"waiting for interpreter exit"
            assert runtime.read_bytes() == b"fixture runtime"
            assert (folder / ".operonsi-removal.lock").is_file()
        finally:
            _, errors = process.communicate(b"finish\n", timeout=30)
            assert process.returncode == 0, errors.decode("utf-8", "replace")

    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not folder.exists() or (preserve and list(folder.iterdir()) == [folder / "unrelated"]):
            break
        time.sleep(0.05)
    assert sentinel.read_bytes() == b"outside"
    if preserve:
        assert list(folder.iterdir()) == [folder / "unrelated"]
        assert (folder / "unrelated").read_bytes() == b"keep this"
    else:
        assert not folder.exists()


@pytest.mark.parametrize("mode", ["", "1"])
def test_setup_inventory_is_bound_to_original_executables(installation, registration, mode):
    _, marker, _ = registration
    marker.write_text(f"OperonSI Studio {PRODUCT}|{installation}|{mode}", encoding="utf-16-le")
    programs = [installation / name for name in windows._PROGRAMS]
    for path in programs:
        path.write_bytes(b"MZ" + path.name.encode())
    assert windows.setup_files(installation) == []
    windows._record_setup(installation)
    record = installation / windows._INVENTORY
    assert record.is_file()
    assert windows.setup_files(installation) == [*windows._PROGRAMS, windows._INVENTORY]
    with pytest.raises(FileExistsError):
        windows._record_setup(installation)
    old = programs[0].rename(installation / "previous")
    programs[0].write_bytes(old.read_bytes())
    assert windows.setup_files(installation) == [programs[1].name]
    programs[1].write_bytes(b"MZmore")
    assert windows.setup_files(installation) == []


def test_setup_inventory_never_selects_unknown_items_or_links(installation, registration):
    _, marker, _ = registration
    marker.write_text(f"OperonSI Studio {PRODUCT}|{installation}|", encoding="utf-16-le")
    for name in windows._PROGRAMS:
        (installation / name).write_bytes(b"MZ" + name.encode())
    windows._record_setup(installation)
    record = installation / windows._INVENTORY
    original = record.read_bytes()
    for invalid in (b"", b"other", original + b"extra", original.replace(b"Uninstall.exe", b"other.exe")):
        record.write_bytes(invalid)
        assert windows.setup_files(installation) == []
    record.write_bytes(original)
    os.link(installation / "Uninstall.exe", installation.parent / "outside")
    assert windows.setup_files(installation) == ["OperonSI Studio.exe"]
    marker.unlink()
    assert windows.setup_files(installation) == []


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows FILE_ID_INFO")
@pytest.mark.parametrize("component", [".", "python/python.exe"])
def test_legacy_stat_is_bound_to_full_native_file_id(installation, component):
    path = installation / component
    info = path.lstat()
    legacy = NS(st_dev=info.st_dev & 0xffffffff, st_ino=info.st_ino & 0xffffffffffffffff)
    volume, index = windows._full_file_id(path, legacy)
    assert (volume, index) == windows.file_id(path, info)
    assert volume & 0xffffffff == legacy.st_dev
    assert index & 0xffffffffffffffff == legacy.st_ino
    for field in ("st_dev", "st_ino"):
        changed = NS(**vars(legacy))
        setattr(changed, field, getattr(changed, field) ^ 1)
        with pytest.raises(ValueError, match="identity"):
            windows._full_file_id(path, changed)
