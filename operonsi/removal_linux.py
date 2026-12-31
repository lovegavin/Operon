"""User crontab adapter for the local timer in docs/protocol/identity.md."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shlex
import subprocess

from .engine.fs import FileLock
from .removal_payload import checked


def principal(folder, *, scheduled=None):
    user = str(os.geteuid())
    if (scheduled is not None and user != scheduled
            or checked(folder, directory=True).st_uid != os.geteuid()
            or checked(folder / "uninstall.sh").st_uid != os.geteuid()):
        raise PermissionError("Only the local installation owner may manage removal")
    return user


def _line(folder, plan):
    principal(folder, scheduled=plan["principal"])
    ident = plan["id"]
    if (not isinstance(ident, str) or not re.fullmatch("[a-f0-9]{32}", ident)
            or not folder.is_absolute() or any(c in str(folder) for c in "\r\n%")
            or folder.resolve(strict=True) != folder):
        raise ValueError("Unsupported removal path or schedule")
    # Reject a stale installation before even invoking its Python.
    checks = []
    for key in (".", "python"):
        dev, ino = plan["identities"][key]
        if type(dev) is not int or type(ino) is not int:
            raise ValueError("Invalid installation identity")
        path = shlex.quote(str(folder / key))
        checks.append(f'''[ "$(/usr/bin/stat -c '\\%d:\\%i' -- {path})" = '{dev}:{ino}' ]''')
    exe = shlex.quote(str(folder / "python/bin/python3"))
    command = " && ".join(checks + [f"{exe} -I -B -X utf8 -m operonsi.root_removal check {ident}"])
    line = f"*/5 * * * * {command} # OperonSI-removal-{ident}\n".encode("utf-8")
    if len(line) > 990:
        raise ValueError("Installation path too long for crontab")
    return line


def _cron(*args, data=None):
    try:
        return subprocess.run(["/usr/bin/crontab", *args], input=data, capture_output=True,
                              timeout=15, env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OSError("Cannot use the local user's crontab") from exc


def _read():
    result = _cron("-l")
    if result.returncode == 1 and result.stderr.startswith(b"no crontab for ") and not result.stdout:
        return b""
    if result.returncode or result.stderr or result.stdout and not result.stdout.endswith(b"\n"):
        raise OSError("Cannot safely read this user's crontab")
    return result.stdout


def _change(folder, plan, add):
    line = _line(folder, plan)
    tag = b"# OperonSI-removal-" + plan["id"].encode("ascii")
    # Serialize edits across installations and re-read to catch manual edits.
    import pwd
    home = Path(pwd.getpwuid(os.geteuid()).pw_dir)
    lock = home / ".operonsi-crontab.lock"
    if os.path.lexists(lock):
        checked(lock)
    with FileLock(lock, timeout=15):
        previous = _read()
        matching = [item for item in previous.splitlines(keepends=True) if tag in item]
        if matching and matching != [line]:
            raise ValueError("Conflicting local timer. Crontab left intact.")
        if bool(matching) == add:
            return
        updated = previous + line if add else previous.replace(line, b"")
        if _read() != previous:
            raise OSError("Crontab changed. Retry the operation.")
        if _cron("-", data=updated).returncode or _read() != updated:
            raise OSError("Could not verify the local timer")


def register(folder, plan):
    _change(folder, plan, True)


def unregister(folder, plan):
    _change(folder, plan, False)
