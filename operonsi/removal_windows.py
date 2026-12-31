"""Local Windows installation and scheduler adapter for docs/protocol/identity.md."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import math
import os
from pathlib import Path
import re
import stat
import sys
from xml.etree import ElementTree


_ADMINS = "S-1-5-32-544"
_INTERACTIVE_TOKEN = 3
_CREATE = 2
_TIME, _EXEC, _IGNORE_NEW = 1, 0, 2
_PRODUCT = "OperonSI Studio"
_MARKER = ".operonsi-studio-install"
_INVENTORY = ".operonsi-studio-executables.sha256"
_PROGRAMS = ("OperonSI Studio.exe", "Uninstall.exe")
_REGKEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\OperonSI-Studio"


def _check_path(path: Path, *, file=False) -> None:
    if (not path.is_absolute() or ".." in path.parts or path == path.parent
            or (os.name == "nt" and not re.fullmatch(r"[A-Za-z]:", path.drive))):
        raise PermissionError("Expected a local installation path")
    for entry in (*reversed(path.parents), path):
        info = entry.lstat()
        check = stat.S_ISREG if file and entry == path else stat.S_ISDIR
        if (not check(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise PermissionError("Linked or invalid removal path")


def _identity(folder: Path) -> tuple[str, str, str, bool]:
    import win32api
    import win32con
    import win32security as security

    try:
        token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            user = security.GetTokenInformation(token, security.TokenUser)[0]
            default_owner = security.GetTokenInformation(token, security.TokenOwner)
            elevated = security.GetTokenInformation(token, security.TokenElevation)
            owner = security.GetFileSecurity(
                str(folder), security.OWNER_SECURITY_INFORMATION
            ).GetSecurityDescriptorOwner()
            sid = security.ConvertSidToStringSid
            return sid(user), sid(owner), sid(default_owner), bool(elevated)
        finally:
            token.Close()
    except security.error as exc:
        raise OSError("Cannot verify the local Windows installer") from exc


def principal(folder: Path, *, scheduled: str | None = None) -> str:
    _check_path(folder)
    user, owner, default_owner, elevated = _identity(folder)
    if scheduled is not None and user != scheduled:
        raise PermissionError("Removal is bound to the original Windows account")
    # With an elevated token Windows can assign the default group owner to
    # new directories. Always bind the plan to the individual TokenUser SID.
    # A scheduled callback can have the same SID with a filtered token. It
    # must never elevate to recover access lost after initial registration.
    group_owned = owner == _ADMINS and (scheduled == user or (default_owner == _ADMINS and elevated))
    if owner != user and not group_owned:
        raise PermissionError("Only the local installer may manage removal")
    return user


@contextmanager
def _com():
    import ctypes
    import pythoncom

    # pythoncom already owns the main thread's apartment. Use the native
    # reference count for a balanced nested call, including background threads.
    ole = ctypes.WinDLL("ole32")
    status = ole.CoInitializeEx(None, pythoncom.COINIT_APARTMENTTHREADED)
    if status not in (0, 1, -2147417850):  # already in a different apartment
        raise OSError("Cannot initialize the Windows local management interface")
    try:
        yield
    except pythoncom.com_error as exc:
        raise OSError("Windows could not manage the local installation") from exc
    finally:
        if status in (0, 1):
            ole.CoUninitialize()


def _scheduler():
    from win32com.client.dynamic import Dispatch

    service = Dispatch("Schedule.Service")
    service.Connect()
    return service, service.GetFolder("\\")


def _lookup(tasks, name):
    try:
        return tasks.GetTask(name)
    except Exception as exc:
        # A missing task is distinct from access denied or a stopped service.
        result = getattr(exc, "hresult", None)
        details = getattr(exc, "excepinfo", None)
        if result == -2147352567 and details:  # DISP_E_EXCEPTION
            result = details[-1]
        if result == -2147024894:  # HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND)
            return None
        raise


def _task(folder: Path, plan: dict):
    ident, deadline = plan.get("id"), plan.get("deadline")
    if (not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{32}", ident)
            or type(deadline) not in (float, int) or not 0 < deadline <= 253402300799
            or not plan.get("principal") or "%" in str(folder)):
        raise ValueError("Invalid Windows removal schedule")
    user = principal(folder, scheduled=plan["principal"])
    exe = folder / "python" / "python.exe"
    _check_path(exe, file=True)
    start = datetime.fromtimestamp(math.ceil(deadline), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    args = f"-I -B -X utf8 -m operonsi.root_removal check {ident}"
    return f"OperonSI-Removal-{ident}", user, str(exe), args, start


def _task_user(task):
    # The COM UserId property may be a bare username. The scheduler keeps
    # the actual SID in the serialized definition. Never match by username.
    try:
        root = ElementTree.fromstring(task.XmlText)
    except ElementTree.ParseError as exc:
        raise PermissionError("Invalid Windows task definition") from exc
    principals = root.findall("./{*}Principals/{*}Principal")
    if len(principals) != 1:
        raise PermissionError("Invalid Windows task principal")
    return principals[0].findtext("./{*}UserId")


def _verify_task(existing, user, exe, args, folder):
    task = existing.Definition
    if (_task_user(task) != user or task.Principal.LogonType != _INTERACTIVE_TOKEN
            or task.Principal.RunLevel != 0 or task.Actions.Count != 1):
        raise PermissionError("Unrecognized Windows removal task")
    action = task.Actions.Item(1)
    if (action.Type != _EXEC or action.Path != exe or action.Arguments != args
            or action.WorkingDirectory != str(folder)):
        raise PermissionError("Unrecognized Windows removal task")
    return task


def register(folder: Path, plan: dict) -> None:
    name, user, exe, args, start = _task(folder, plan)
    with _com():
        _register(folder, name, user, exe, args, start)


def _register(folder, name, user, exe, args, start):
    service, tasks = _scheduler()
    existing = _lookup(tasks, name)
    if existing is not None:
        task = _verify_task(existing, user, exe, args, folder)
        if (task.Settings.Enabled and task.Settings.StartWhenAvailable
                and task.Settings.MultipleInstances == _IGNORE_NEW and task.Triggers.Count == 1):
            trigger = task.Triggers.Item(1)
            if (trigger.Type == _TIME and trigger.Enabled and trigger.StartBoundary == start
                    and trigger.Repetition.Interval in ("PT1H", "PT60M")
                    and not trigger.Repetition.Duration and not trigger.EndBoundary):
                return
        raise FileExistsError("A different removal schedule already exists")

    task = service.NewTask(0)
    task.Principal.UserId = user
    task.Principal.LogonType = _INTERACTIVE_TOKEN
    task.Principal.RunLevel = 0
    task.Settings.Enabled = True
    task.Settings.StartWhenAvailable = True
    task.Settings.DisallowStartIfOnBatteries = False
    task.Settings.StopIfGoingOnBatteries = False
    task.Settings.MultipleInstances = _IGNORE_NEW
    task.Settings.ExecutionTimeLimit = "PT0S"
    trigger = task.Triggers.Create(_TIME)
    trigger.Enabled = True
    trigger.StartBoundary = start
    trigger.Repetition.Interval = "PT1H"
    action = task.Actions.Create(_EXEC)
    action.Path = exe
    action.WorkingDirectory = str(folder)
    action.Arguments = args
    # CREATE fails on a conflicting name. Never update an arbitrary task.
    tasks.RegisterTaskDefinition(name, task, _CREATE, user, None, _INTERACTIVE_TOKEN)


def unregister(folder: Path, plan: dict) -> None:
    name, user, exe, args, _ = _task(folder, plan)
    with _com():
        _unregister(folder, name, user, exe, args)


def _unregister(folder, name, user, exe, args):
    _, tasks = _scheduler()
    existing = _lookup(tasks, name)
    if existing is not None:
        _verify_task(existing, user, exe, args, folder)
        tasks.DeleteTask(name, 0)


def _program_links():
    from win32com.shell import shell, shellcon

    for location in (shellcon.CSIDL_PROGRAMS, shellcon.CSIDL_DESKTOPDIRECTORY):
        yield Path(shell.SHGetFolderPath(0, location, 0, 0)) / f"{_PRODUCT}.lnk"


def _shortcut_target(path: Path):
    import pythoncom
    from win32com.shell import shell

    shortcut = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    shortcut.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
    return shortcut.GetPath(shell.SLGP_RAWPATH)[0], shortcut.GetArguments()


def _remove_registration(folder: Path, version: str, registry) -> None:
    view = registry.KEY_WOW64_64KEY
    desired = {
        "DisplayName": _PRODUCT, "DisplayVersion": version,
        "InstallLocation": str(folder), "DisplayIcon": str(folder / f"{_PRODUCT}.exe"),
        "UninstallString": '"' + str(folder / "Uninstall.exe") + '"',
        "NoModify": 1, "NoRepair": 1,
    }
    try:
        key = registry.OpenKey(registry.HKEY_CURRENT_USER, _REGKEY, 0,
                               registry.KEY_READ | registry.KEY_SET_VALUE | view)
    except FileNotFoundError:
        return
    with key:
        for name, value in desired.items():
            kind = registry.REG_DWORD if isinstance(value, int) else registry.REG_SZ
            try:
                if registry.QueryValueEx(key, name) != (value, kind):
                    return
            except FileNotFoundError:
                return
        with _com():
            for path in _program_links():
                try:
                    _check_path(path, file=True)
                except (FileNotFoundError, PermissionError):
                    continue
                if _shortcut_target(path) == (desired["DisplayIcon"], ""):
                    path.unlink()
        for name in desired:
            registry.DeleteValue(key, name)
        if registry.QueryInfoKey(key)[:2] == (0, 0):
            registry.DeleteKeyEx(registry.HKEY_CURRENT_USER, _REGKEY, access=view)


def _setup_marker(folder: Path):
    from .removal_payload import read_small

    try:
        contents = read_small(folder / _MARKER).decode("utf-16-le").removeprefix("\ufeff")
    except (FileNotFoundError, UnicodeDecodeError):
        return None
    return re.fullmatch(r"OperonSI Studio (\d+\.\d+\.\d+)\|" + re.escape(str(folder)) + r"\|(1?)", contents)


def _full_file_id(path: Path, info) -> tuple[int, int]:
    import ctypes
    import win32file

    # Before 3.12 os.stat uses the 32-bit volume and 64-bit file index
    # from BY_HANDLE_FILE_INFORMATION. Match those fields on the same
    # open object before taking its full FILE_ID_INFO for the finalizer.
    try:
        handle = win32file.CreateFile(str(path), 0x80, 7, None, 3, 0x02200000, None)
        try:
            legacy = win32file.GetFileInformationByHandle(handle)
            index = (legacy[8] & 0xffffffff) << 32 | (legacy[9] & 0xffffffff)
            if (legacy[0] & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or ((legacy[4] & 0xffffffff), index) != (info.st_dev, info.st_ino)):
                raise ValueError("Windows file identity changed")
            result = (ctypes.c_uint64 * 3)()
            if not ctypes.windll.kernel32.GetFileInformationByHandleEx(
                ctypes.c_void_p(int(handle)), 18, ctypes.byref(result), ctypes.sizeof(result)
            ):
                raise ctypes.WinError()
            return result[0], result[1] | result[2] << 64
        finally:
            handle.Close()
    except win32file.error as exc:
        raise OSError("Cannot verify Windows file identity") from exc


def file_id(path: Path, info) -> tuple[int, int]:
    if os.name == "nt" and sys.version_info < (3, 12):
        from .bytecode import io_path

        return _full_file_id(io_path(path), info)
    return info.st_dev, info.st_ino


def _executable_record(path: Path) -> str:
    from .removal_payload import checked

    before = checked(path)
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ" or not os.path.samestat(before, os.fstat(stream.fileno())):
            raise ValueError("Invalid setup executable")
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    after = checked(path)
    if (not before.st_ino or not os.path.samestat(before, after)
            or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
        raise ValueError("Setup executable changed")
    volume, index = file_id(path, after)
    return f"{digest} {volume:x}:{index:x}  {path.name}\n"


def _record_setup(folder: Path) -> None:
    principal(folder)
    if not _setup_marker(folder):
        raise ValueError("Missing setup identity")
    records = "".join(_executable_record(folder / name) for name in _PROGRAMS)
    # Exclusive creation prevents an existing inventory from being refreshed
    # to match files subsequently copied into an installation.
    with (folder / _INVENTORY).open("xb") as stream:
        stream.write(records.encode("ascii"))


def setup_files(folder: Path) -> list[str]:
    """Recognize only the two NSIS additions recorded at initial installation."""
    from .removal_payload import read_small

    _check_path(folder)
    try:
        if not _setup_marker(folder):
            return []
        data = read_small(folder / _INVENTORY).decode("ascii")
    except (ValueError, OSError):
        return []
    records = data.splitlines(keepends=True)
    if len(records) != len(_PROGRAMS):
        return []
    verified = []
    for name, line in zip(_PROGRAMS, records):
        if not re.fullmatch(r"[0-9a-f]{64} [0-9a-f]+:[0-9a-f]+  " + re.escape(name) + r"\n", line):
            return []
        try:
            if _executable_record(folder / name) == line:
                verified.append(name)
        except (ValueError, OSError):
            continue
    if len(verified) == len(_PROGRAMS):
        verified.append(_INVENTORY)
    return verified


def cleanup_registration(folder: Path) -> None:
    """Only an exact registered per-user setup has any shell state to remove."""
    _check_path(folder)
    match = _setup_marker(folder)
    if match and not match[2]:
        import winreg

        _remove_registration(folder, match[1], winreg)


def _main(argv):
    from .studio_bootstrap import installation

    if os.name != "nt" or argv != ["record"]:
        return 2
    try:
        folder = installation()
        if folder is None or folder / "python" != Path(sys.prefix).resolve():
            raise ValueError("Run from the new installation")
        _record_setup(folder)
    except (ValueError, OSError, RuntimeError):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
