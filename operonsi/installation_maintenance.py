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
    marker = Path(root) / 'operonsi-install.json'
    if not marker.is_file():
        return None
    record = json.loads(marker.read_text(encoding='utf-8'))
    value = record['profile_id']
    if not isinstance(value, str) or uuid.UUID(value).hex != value:
        raise ValueError('Invalid installation profile identity')
    return 'Local\\OperonSIMaintenance-' + value


@contextmanager
def start_guard(root):
    if os.name != 'nt':
        yield
        return
    name = mutex_name(root)
    if name is None:
        yield
        return
    from .windows_mutex import try_mutex

    with try_mutex(name) as acquired:
        if not acquired:
            raise InstallationBusy('OperonSI is being updated or uninstalled; automatic restart is paused')
        yield


def installation_root(base=None):
    """Return the directory that owns ``installation.json``.

    The application code lives in ``versions/<id>/`` while the installation
    record lives one or more levels above it. Each release also carries its own
    ``operonsi-install.json`` marker, so a single pass that accepts either file
    stops at the release directory and never finds ``versions/``. The
    installation record therefore wins over the per-release marker.
    """
    from .installation import _has_installation_record, installed_root

    start = Path(base).resolve() if base is not None else Path(__file__).resolve().parents[1]
    owner = installed_root(start)
    if owner is not None and _has_installation_record(owner):
        return owner
    return start


def require_idle(root=None):
    """Refuse agent work while Setup is replacing this installation."""
    target = Path(root) if root is not None else installation_root()
    if maintenance_active(target):
        raise SystemExit('OperonSI is being updated or uninstalled; start again after Setup finishes.')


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
    """Remove only half-installed staging directories.

    Design 2.5 keeps every installed tree: a replaced tree becomes `retired`
    but stays runnable and is never deleted by startup. Only `.install-*`
    staging directories from a crashed install and `.prune-*` leftovers of the
    old 5.x cleanup are removed here.
    """
    import shutil
    base = Path(root).resolve() if root is not None else installation_root()
    versions = base / 'versions'
    receipt = base / 'data/installation.json'
    if not receipt.exists():
        receipt = base / 'installation.json'
    try:
        if receipt.resolve(strict=True) != receipt or versions.resolve(strict=True) != versions:
            return []
        current = json.loads(receipt.read_text(encoding='utf-8'))['current']
        if not isinstance(current, str):
            return []
        active = base / current
        if (active.parent != versions or active.name.startswith(('.install-', '.prune-'))
                or not active.is_dir() or active.resolve(strict=True) != active):
            return []
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return []
    removed = []
    for entry in sorted(versions.iterdir()):
        if not entry.is_dir() or entry.resolve() != entry or entry == active:
            continue
        staged = entry.name.startswith('.install-')
        leftover = entry.name.startswith('.prune-')
        if not (staged or leftover):
            continue
        target = entry
        if staged:
            scratch = entry.with_name('.prune-' + entry.name)
            try:
                entry.rename(scratch)
                target = scratch
            except OSError:
                continue
        try:
            shutil.rmtree(target)
            removed.append(entry.name)
        except OSError:
            continue
    return removed

