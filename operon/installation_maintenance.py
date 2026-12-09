"""Windows Setup maintenance exclusion, independent of profile/runtime selection.

The mutex uses the immutable installation profile UUID shared with Setup. It is
released by Windows on a crash; a stale file cannot permanently disable startup.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import uuid

from .engine.contracts import BusyError


class InstallationBusy(BusyError):
    code = 'installation_maintenance'


def mutex_name(root):
    marker = Path(root) / 'operon-install.json'
    if not marker.is_file():
        return None
    record = json.loads(marker.read_text(encoding='utf-8'))
    value = record['profile_id']
    if not isinstance(value, str) or uuid.UUID(value).hex != value:
        raise ValueError('Invalid installation profile identity')
    return 'Local\\OperonMaintenance-' + value


@contextmanager
def start_guard(root):
    if os.name != 'nt':
        yield
        return
    name = mutex_name(root)
    if name is None:
        yield
        return
    import ctypes
    from ctypes import wintypes
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    api.CreateMutexW.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    api.WaitForSingleObject.restype = wintypes.DWORD
    api.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    api.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = api.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    acquired = False
    try:
        status = api.WaitForSingleObject(handle, 0)
        acquired = status in (0, 0x80)  # acquired or abandoned
        if not acquired:
            if status == 0xFFFFFFFF:
                raise ctypes.WinError(ctypes.get_last_error())
            raise InstallationBusy('Operon is being updated or uninstalled; automatic restart is paused')
        yield
    finally:
        if acquired:
            api.ReleaseMutex(handle)
        api.CloseHandle(handle)


def installation_root(base=None):
    """Return the directory that owns ``installation.json``.

    The application code lives in ``versions/<id>/`` while the installation
    record lives one or more levels above it. Each release also carries its own
    ``operon-install.json`` marker, so a single pass that accepts either file
    stops at the release directory and never finds ``versions/``. The
    installation record therefore wins over the per-release marker.
    """
    start = Path(base) if base is not None else Path(__file__).resolve().parents[1]
    candidates = (start, start.parent, start.parent.parent)
    for candidate in candidates:
        if (candidate / 'installation.json').is_file():
            return candidate
    for candidate in candidates:
        if (candidate / 'data' / 'installation.json').is_file():
            return candidate
    for candidate in candidates:
        if (candidate / 'operon-install.json').is_file():
            return candidate
    return start


def require_idle(root=None):
    """Refuse agent work while Setup is replacing this installation."""
    target = Path(root) if root is not None else installation_root()
    if maintenance_active(target):
        raise SystemExit('Operon is being updated or uninstalled; start again after Setup finishes.')


def maintenance_active(root):
    if os.name != 'nt':
        return False
    name = mutex_name(root)
    if name is None:
        return False
    import ctypes
    from ctypes import wintypes
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    api.OpenEventW.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    api.WaitForSingleObject.restype = wintypes.DWORD
    api.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = api.OpenEventW(0x00100000, False, name + '-active')
    if not handle:
        error = ctypes.get_last_error()
        if error == 2:
            return False
        raise ctypes.WinError(error)
    try:
        result = api.WaitForSingleObject(handle, 0)
        if result == 0xFFFFFFFF:
            raise ctypes.WinError(ctypes.get_last_error())
        return result == 0
    finally:
        api.CloseHandle(handle)

def prune_versions(root=None):
    """Remove version trees superseded by the installed one.

    An in-place upgrade cannot delete the release whose backend is still
    serving the request, so Setup retries and finally keeps it. The next start
    has nothing running from that tree, which makes it the safe point to
    finish the cleanup the installer had to abandon.
    """
    import shutil
    base = Path(root) if root is not None else installation_root()
    versions = base / 'versions'
    marker = base / 'data' / 'installation.json'
    if not marker.is_file():
        marker = base / 'installation.json'
    if not versions.is_dir() or not marker.is_file():
        return []
    try:
        record = json.loads(marker.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    current = Path(str(record.get('current') or '')).name
    if not current:
        return []
    removed, kept = [], []
    for entry in sorted(versions.iterdir()):
        if not entry.is_dir() or entry.name == current:
            continue
        if entry.name.startswith('.prune-'):
            try:
                shutil.rmtree(entry)
                removed.append(entry.name)
            except OSError:
                kept.append(entry.name)
            continue
        scratch = entry.with_name('.prune-' + entry.name)
        try:
            entry.rename(scratch)
        except OSError:
            kept.append(entry.name)
            continue
        try:
            shutil.rmtree(scratch)
            removed.append(entry.name)
        except OSError:
            kept.append(entry.name)
    return removed
