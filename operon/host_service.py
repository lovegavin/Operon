"""Install and control the headless host service for one Operon root.

The model (§2.2, AC22) requires the root API host to run without the desktop
application.  ``host.service install|uninstall|start|stop`` manages the OS
service for one root; the CLI executes these commands locally (a host cannot
install itself) and records receipts for them.

Every external command goes through an injectable ``runner``; tests pass a
fake runner and never touch the real service manager.  Unit names are derived
from the stable root identity: ``root_id(root)[:8]``.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from . import tree_registry

WINDOWS_TASK_PREFIX = "OperonHost-"
DARWIN_LABEL_PREFIX = "com.operon.host."
LINUX_UNIT_PREFIX = "operon-host-"
LINUX_UNIT_SUFFIX = ".service"

_ROOT_LOOP = ("-m", "operon.root_loop", "--root")


class HostServiceError(Exception):
    """A host service operation failed with a stable error code."""

    def __init__(self, code, message):
        self.code = str(code)
        self.message = str(message)
        super().__init__(self.message)


# -- platform ----------------------------------------------------------


def current_platform():
    """Return the service manager family for this host."""

    if os.name == "nt" or sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def _home():
    """User home directory (tests replace this to keep writes local)."""

    return Path.home()


def _host_executable():
    """Interpreter that runs the headless host, preferring pythonw on Windows."""

    executable = Path(sys.executable)
    if current_platform() == "windows":
        windowless = executable.with_name("pythonw.exe")
        if windowless.is_file():
            return str(windowless)
    return str(executable)


def _schtasks():
    found = shutil.which("schtasks") or shutil.which("schtasks.exe")
    return found or "schtasks"


def _hash(root):
    return tree_registry.root_id(Path(root))[:8]


def unit_name(root):
    """Stable service/task name for one root (same root -> same name)."""

    platform = current_platform()
    digest = _hash(root)
    if platform == "windows":
        return WINDOWS_TASK_PREFIX + digest
    if platform == "darwin":
        return DARWIN_LABEL_PREFIX + digest
    if platform == "linux":
        return LINUX_UNIT_PREFIX + digest + LINUX_UNIT_SUFFIX
    return LINUX_UNIT_PREFIX + digest


def _darwin_plist_path(name):
    return _home() / "Library" / "LaunchAgents" / (name + ".plist")


def _linux_unit_path(name):
    return _home() / ".config" / "systemd" / "user" / name


# -- runner ------------------------------------------------------------


def _run(argv):
    """Default external runner; tests inject a fake with the same contract."""

    import subprocess

    return subprocess.run(list(argv), capture_output=True, text=True)


def _run_all(commands, run, code):
    """Run each argv list; raise ``code`` on the first non-zero exit."""

    detail = ""
    for argv in commands:
        try:
            completed = run(list(argv))
        except OSError as error:
            raise HostServiceError(code, "cannot run %s: %s" % (argv[0], error))
        stdout = str(getattr(completed, "stdout", "") or "")
        stderr = str(getattr(completed, "stderr", "") or "")
        if getattr(completed, "returncode", 1) != 0:
            text = (stderr or stdout).strip() or "exit %s" % completed.returncode
            raise HostServiceError(
                code, "%s failed: %s" % (" ".join(argv[:3]), text)
            )
        detail = stdout.strip() or detail
    return detail


def _require_root(root, code):
    root = Path(root)
    if not root.is_dir():
        raise HostServiceError(code, "root does not exist: %s" % root)
    return root


def _result(action, platform, unit, detail=""):
    return {
        "action": action,
        "platform": platform,
        "unit": unit,
        "ok": True,
        "detail": detail,
    }


def _unsupported(root):
    raise HostServiceError(
        "host_service_unsupported",
        "host service is not supported on this platform (%s)" % current_platform(),
    )


def _is_installed(platform, name, path, run, code):
    if platform == "windows":
        try:
            completed = run([_schtasks(), "/Query", "/TN", name])
        except OSError:
            return False
        return getattr(completed, "returncode", 1) == 0
    return path.is_file()


# -- install -----------------------------------------------------------


def _windows_target(root):
    return '"%s" %s "%s"' % (_host_executable(), " ".join(_ROOT_LOOP), root)


def _darwin_plist(name, root):
    arguments = [
        _host_executable(),
        *_ROOT_LOOP,
        str(root),
    ]
    items = "".join("<string>%s</string>" % escape(item) for item in arguments)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n<dict>\n'
        "<key>Label</key><string>%s</string>\n"
        "<key>ProgramArguments</key><array>%s</array>\n"
        "<key>RunAtLoad</key><true/>\n"
        "<key>KeepAlive</key><false/>\n"
        "</dict>\n</plist>\n" % (escape(name), items)
    )


def _linux_unit(name, root):
    return (
        "[Unit]\n"
        "Description=Operon root host (%s)\n"
        "After=default.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        'ExecStart="%s" %s "%s"\n'
        "Restart=on-failure\n"
        "RestartSec=2\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
        % (name, _host_executable(), " ".join(_ROOT_LOOP), root)
    )


def install(root, runner=None):
    """Install (or refresh) the OS service that runs this root's host."""

    root = _require_root(root, "host_service_install_failed")
    platform = current_platform()
    name = unit_name(root)
    run = runner or _run
    if platform == "windows":
        commands = [
            [
                _schtasks(),
                "/Create",
                "/TN",
                name,
                "/TR",
                _windows_target(root),
                "/SC",
                "ONLOGON",
                "/F",
            ]
        ]
        detail = _run_all(commands, run, "host_service_install_failed")
        return _result("install", platform, name, detail)
    if platform == "darwin":
        path = _darwin_plist_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_darwin_plist(name, root), encoding="utf-8")
        detail = _run_all(
            [["launchctl", "load", "-w", str(path)]],
            run,
            "host_service_install_failed",
        )
        return _result("install", platform, name, detail)
    if platform == "linux":
        path = _linux_unit_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_linux_unit(name, root), encoding="utf-8")
        detail = _run_all(
            [
                ["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", name],
            ],
            run,
            "host_service_install_failed",
        )
        return _result("install", platform, name, detail)
    _unsupported(root)


# -- uninstall ---------------------------------------------------------


def uninstall(root, runner=None):
    """Remove the OS service for this root."""

    root = _require_root(root, "host_service_uninstall_failed")
    platform = current_platform()
    name = unit_name(root)
    run = runner or _run

    if platform == "windows":
        if not _is_installed(platform, name, None, runner, "host_service_uninstall_failed"):
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        detail = _run_all(
            [[_schtasks(), "/Delete", "/TN", name, "/F"]],
            runner,
            "host_service_uninstall_failed",
        )
        return _result("uninstall", platform, name, detail)
    if platform == "darwin":
        path = _darwin_plist_path(name)
        if not path.is_file():
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        _run_all(
            [["launchctl", "unload", "-w", str(path)]],
            runner,
            "host_service_uninstall_failed",
        )
        path.unlink()
        return _result("uninstall", platform, name, "")
    if platform == "linux":
        path = _linux_unit_path(name)
        if not path.is_file():
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        _run_all(
            [
                ["systemctl", "--user", "stop", name],
                ["systemctl", "--user", "disable", name],
            ],
            runner,
            "host_service_uninstall_failed",
        )
        path.unlink()
        _run_all(
            [["systemctl", "--user", "daemon-reload"]],
            runner,
            "host_service_uninstall_failed",
        )
        return _result("uninstall", platform, name, "")
    _unsupported(root)


# -- start / stop ------------------------------------------------------


def start(root, runner=None):
    """Start the installed host service."""

    root = _require_root(root, "host_service_control_failed")
    platform = current_platform()
    name = unit_name(root)
    run = runner or _run
    if platform == "windows":
        if not _is_installed(platform, name, None, run, "host_service_control_failed"):
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        detail = _run_all(
            [[_schtasks(), "/Run", "/TN", name]],
            run,
            "host_service_control_failed",
        )
        return _result("start", platform, name, detail)
    if platform == "darwin":
        path = _darwin_plist_path(name)
        if not path.is_file():
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        detail = _run_all(
            [["launchctl", "load", "-w", str(path)]],
            run,
            "host_service_control_failed",
        )
        return _result("start", platform, name, detail)
    if platform == "linux":
        path = _linux_unit_path(name)
        if not path.is_file():
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        detail = _run_all(
            [["systemctl", "--user", "start", name]],
            run,
            "host_service_control_failed",
        )
        return _result("start", platform, name, detail)
    _unsupported(root)


def stop(root, runner=None):
    """Stop the installed host service."""

    root = _require_root(root, "host_service_control_failed")
    platform = current_platform()
    name = unit_name(root)
    run = runner or _run
    if platform == "windows":
        if not _is_installed(platform, name, None, run, "host_service_control_failed"):
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        detail = _run_all(
            [[_schtasks(), "/End", "/TN", name]],
            run,
            "host_service_control_failed",
        )
        return _result("stop", platform, name, detail)
    if platform == "darwin":
        path = _darwin_plist_path(name)
        if not path.is_file():
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        detail = _run_all(
            [["launchctl", "unload", "-w", str(path)]],
            run,
            "host_service_control_failed",
        )
        return _result("stop", platform, name, detail)
    if platform == "linux":
        path = _linux_unit_path(name)
        if not path.is_file():
            raise HostServiceError(
                "host_service_not_installed", "host service %s is not installed" % name
            )
        detail = _run_all(
            [["systemctl", "--user", "stop", name]],
            run,
            "host_service_control_failed",
        )
        return _result("stop", platform, name, detail)
    _unsupported(root)
