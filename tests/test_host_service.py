"""Tests for the headless host service installer and controller.

Every external service-manager command is intercepted by a fake runner, so the
suite never creates, starts or deletes a real OS service.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from operon import host_service


class FakeRunner:
    """Record argv lists and answer like ``subprocess.run``."""

    def __init__(self, query_returncode=0, fail=None):
        self.calls = []
        self.query_returncode = query_returncode
        self.fail = dict(fail or {})

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        joined = " ".join(argv)
        for marker, (returncode, stdout, stderr) in self.fail.items():
            if marker in joined:
                return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
        if "/Query" in argv:
            return SimpleNamespace(returncode=self.query_returncode, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "root"
    path.mkdir()
    return path


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(host_service, "current_platform", lambda: "windows")
    return host_service


def test_unit_name_is_stable_and_root_specific(root, tmp_path, windows):
    first = host_service.unit_name(root)
    assert first == host_service.unit_name(root)
    assert first.startswith(host_service.WINDOWS_TASK_PREFIX)
    assert len(first) == len(host_service.WINDOWS_TASK_PREFIX) + 8

    other = tmp_path / "other"
    other.mkdir()
    assert host_service.unit_name(other) != first


def test_windows_install_registers_an_onlogon_task(root, windows):
    runner = FakeRunner()
    result = host_service.install(root, runner=runner)

    name = host_service.unit_name(root)
    target = '"%s" -m operon.root_loop --root "%s"' % (
        host_service._host_executable(),
        root,
    )
    assert runner.calls == [
        [
            host_service._schtasks(),
            "/Create",
            "/TN",
            name,
            "/TR",
            target,
            "/SC",
            "ONLOGON",
            "/F",
        ]
    ]
    assert result == {
        "action": "install",
        "platform": "windows",
        "unit": name,
        "ok": True,
        "detail": "",
    }


def test_windows_install_failure_is_reported(root, windows):
    runner = FakeRunner(fail={"/Create": (1, "", "access denied")})
    with pytest.raises(host_service.HostServiceError) as caught:
        host_service.install(root, runner=runner)
    assert caught.value.code == "host_service_install_failed"
    assert "access denied" in str(caught.value)


def test_windows_uninstall_queries_then_deletes(root, windows):
    runner = FakeRunner()
    result = host_service.uninstall(root, runner=runner)

    name = host_service.unit_name(root)
    assert runner.calls == [
        [host_service._schtasks(), "/Query", "/TN", name],
        [host_service._schtasks(), "/Delete", "/TN", name, "/F"],
    ]
    assert result["action"] == "uninstall"
    assert result["unit"] == name


def test_uninstall_of_a_missing_service_is_reported(root, windows):
    runner = FakeRunner(query_returncode=1)
    with pytest.raises(host_service.HostServiceError) as caught:
        host_service.uninstall(root, runner=runner)
    assert caught.value.code == "host_service_not_installed"


def test_windows_start_and_stop_use_run_and_end(root, windows):
    start_runner = FakeRunner()
    started = host_service.start(root, runner=start_runner)
    assert started["action"] == "start"
    assert start_runner.calls == [
        [host_service._schtasks(), "/Query", "/TN", started["unit"]],
        [host_service._schtasks(), "/Run", "/TN", started["unit"]],
    ]

    stop_runner = FakeRunner()
    stopped = host_service.stop(root, runner=stop_runner)
    assert stopped["action"] == "stop"
    assert stop_runner.calls[-1] == [
        host_service._schtasks(),
        "/End",
        "/TN",
        stopped["unit"],
    ]


def test_control_failure_is_reported(root, windows):
    runner = FakeRunner(fail={"/Run": (1, "", "task is disabled")})
    with pytest.raises(host_service.HostServiceError) as caught:
        host_service.start(root, runner=runner)
    assert caught.value.code == "host_service_control_failed"
    assert "task is disabled" in str(caught.value)


def test_missing_root_is_rejected(tmp_path, windows):
    with pytest.raises(host_service.HostServiceError) as caught:
        host_service.install(tmp_path / "absent", runner=FakeRunner())
    assert caught.value.code == "host_service_install_failed"
    assert "does not exist" in str(caught.value)


def test_unsupported_platform_is_reported(root, monkeypatch):
    monkeypatch.setattr(host_service, "current_platform", lambda: "plan9")
    with pytest.raises(host_service.HostServiceError) as caught:
        host_service.install(root, runner=FakeRunner())
    assert caught.value.code == "host_service_unsupported"


def test_linux_install_writes_unit_and_enables_it(root, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(host_service, "current_platform", lambda: "linux")
    monkeypatch.setattr(host_service, "_home", lambda: home)
    runner = FakeRunner()

    result = host_service.install(root, runner=runner)

    unit = home / ".config" / "systemd" / "user" / result["unit"]
    assert unit.is_file()
    text = unit.read_text(encoding="utf-8")
    assert "ExecStart=" in text
    assert str(root) in text
    assert "--root" in text
    assert runner.calls == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", result["unit"]],
    ]

    started = host_service.start(root, runner=runner)
    assert started["unit"] == result["unit"]
    assert runner.calls[-1] == ["systemctl", "--user", "start", result["unit"]]

    stopped = host_service.stop(root, runner=runner)
    assert stopped["action"] == "stop"
    assert runner.calls[-1] == ["systemctl", "--user", "stop", result["unit"]]


def test_darwin_install_writes_plist_and_loads_it(root, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(host_service, "current_platform", lambda: "darwin")
    monkeypatch.setattr(host_service, "_home", lambda: home)
    runner = FakeRunner()

    result = host_service.install(root, runner=runner)

    plist = home / "Library" / "LaunchAgents" / (result["unit"] + ".plist")
    assert plist.is_file()
    text = plist.read_text(encoding="utf-8")
    assert result["unit"] in text
    assert "RunAtLoad" in text
    assert str(root) in text
    assert runner.calls == [["launchctl", "load", "-w", str(plist)]]

    host_service.stop(root, runner=runner)
    assert runner.calls[-1] == ["launchctl", "unload", "-w", str(plist)]
