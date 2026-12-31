"""Start the selected Studio distribution from a packaged installation."""

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


UPDATES = ".operonsi-updates"
RELEASE_NAME = re.compile(r"release-[a-f0-9]{16}")
ACTIVE = "active.json"


def plain(path):
    info = path.lstat()
    return (not stat.S_ISLNK(info.st_mode)
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def python_for(folder):
    return folder / ("python/python.exe" if os.name == "nt" else "python/bin/python3")


def installation():
    """Use the executable's own installation only. A workspace cannot select code."""
    prefix = Path(sys.prefix).resolve()
    if (not sys.flags.isolated or prefix.name != "python" or not Path(__file__).resolve().is_relative_to(prefix)
            or not Path(sys.executable).resolve().is_relative_to(prefix)):
        return None
    folder = prefix.parent
    if folder.parent.name == UPDATES and RELEASE_NAME.fullmatch(folder.name):
        folder = folder.parent.parent
    suffix = ".cmd" if os.name == "nt" else ""
    if not all((folder / (name + suffix)).is_file() for name in ("studio", "operonsi")):
        return None
    return folder


def active(folder):
    directory = folder / UPDATES
    if not os.path.lexists(directory):
        return folder
    if not plain(directory):
        raise ValueError("Invalid update directory")
    pointer = directory / ACTIVE
    if not os.path.lexists(pointer):
        return folder
    if not plain(pointer) or not pointer.is_file() or pointer.stat().st_size > 1024:
        raise ValueError("Invalid active installation")
    name = json.loads(pointer.read_bytes())["directory"]
    if not isinstance(name, str) or not RELEASE_NAME.fullmatch(name):
        raise ValueError("Invalid installation name")
    selected = directory / name
    python = python_for(selected)
    if not plain(selected) or not python.is_file() or not python.resolve().is_relative_to(selected):
        raise ValueError("Active installation is unavailable")
    return selected


def redirect():
    folder = installation()
    if folder is None or Path(sys.prefix).resolve().parent != folder:
        return None
    selected = active(folder)
    if selected == folder:
        return None
    command = [str(python_for(selected)), "-I", "-B", "-X", "utf8", "-m", "operonsi.entry", *sys.argv[1:]]
    if os.name == "nt":
        # Keep the Windows launcher's process lifetime and inherited console.
        return subprocess.call(command)
    os.execv(command[0], command)
