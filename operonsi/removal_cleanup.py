"""Check the managed trees before committing scheduled removal. See docs/protocol/identity.md."""
from __future__ import annotations

import errno
import os
from pathlib import Path
import re
import stat

from . import removal_payload as payload
from .bytecode import io_path
from .studio_bootstrap import UPDATES, RELEASE_NAME


def _mount_guard(folder):
    if os.name != "posix":
        return
    mountinfo = Path("/proc/self/mountinfo")
    if not mountinfo.exists():
        if os.uname().sysname == "Linux":
            raise OSError("Cannot check mounted workspaces")
        return
    for line in mountinfo.read_bytes().splitlines():
        raw = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), line.split()[4])
        if Path(os.fsdecode(raw)).is_relative_to(folder):
            raise ValueError("A mounted volume is inside this installation")


def _optional_files(folder):
    marker = folder / ".operonsi-studio-install"
    if os.name != "nt" or not os.path.lexists(marker):
        return []
    value = payload.read_small(marker).decode("utf-16-le").removeprefix("\ufeff")
    if not re.fullmatch(r"OperonSI Studio \d+\.\d+\.\d+\|" + re.escape(str(folder)) + r"\|1?", value):
        raise ValueError("Setup registration mismatch")
    from .removal_windows import setup_files
    return [*setup_files(folder), ".operonsi-studio-install"]


def _check_updates(folder):
    directory = folder / UPDATES
    payload.checked(directory, directory=True)
    for child in directory.iterdir():
        if child.name in ("result.json", "active.json", "update.lock"):
            payload.checked(child)
        elif RELEASE_NAME.fullmatch(child.name):
            payload.checked(child, directory=True)
            if set(os.listdir(child)) != set(payload.FILES + payload.TREES):
                raise ValueError("Unrecognized release contents")
            payload.verify(child)
        else:
            raise ValueError("Unrecognized update directory")


def _targets(folder):
    names = list(payload.FILES + payload.TREES) + _optional_files(folder)
    if os.path.lexists(folder / UPDATES):
        _check_updates(folder)
        names.append(UPDATES)
    if os.name != "nt" and os.path.lexists(folder / "workspace/bin"):
        payload.checked(folder / "workspace/bin", directory=True)
        if os.path.lexists(folder / "workspace/bin/operonsi"):
            remote = folder / "workspace/bin/operonsi"
            if payload.checked(remote).st_size == len(payload.REMOTE_LAUNCHER):
                if payload.read_small(remote) == payload.REMOTE_LAUNCHER:
                    names.append("workspace/bin/operonsi")
    names.extend(("workspace/secrets", "workspace/data"))
    return [folder / name for name in names]


def _snapshot(path, volume, relative):
    info = io_path(path).lstat()
    if (info.st_dev != volume or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Invalid or external removal target")
    if stat.S_ISDIR(info.st_mode):
        if os.name != "nt" and not os.access(path, os.W_OK | os.X_OK):
            raise PermissionError("Installation directory cannot be cleaned safely")
        children = os.listdir(io_path(path))
        if (".operonsi-removal.json" in children or
                ("python" in children and any(name in children for name in ("uninstall.sh", "uninstall.cmd")))
                or ("root_id" in children and "accounts" in children and relative != Path("workspace/data"))):
            raise ValueError("Another installation is nested in this root")
        return info, {name: _snapshot(path / name, volume, relative / name) for name in children}
    if stat.S_ISLNK(info.st_mode) and os.name != "nt":
        parts = relative.parts
        # Runtime links were already independently verified against the portable inventory.
        if parts[0] == "python" or (parts[0] == UPDATES and len(parts) > 3 and parts[2] == "python"):
            return info, None
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY and relative.parts[0] != "python":
        raise PermissionError("Read-only installation file")
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Unexpected link, device or shared file in the installation")
    return info, None


def preflight(folder, plan):
    _mount_guard(folder)
    paths = _targets(folder)
    volume = plan["identities"]["."][0]
    trees = {p: _snapshot(p, volume, p.relative_to(folder)) for p in paths}
    if not os.access(folder, os.W_OK) or not os.access(folder / "workspace", os.W_OK):
        raise PermissionError("Installation cannot be cleaned safely")
    if payload.verify(folder) != plan["payload"]:
        raise ValueError("Portable installation changed after scheduling")
    return trees


def _unlink(path, snapshot, parent):
    before, children = snapshot
    current = io_path(path).lstat() if parent is None else os.stat(path.name, dir_fd=parent, follow_symlinks=False)
    if (not os.path.samestat(current, before) or stat.S_IFMT(current.st_mode) != stat.S_IFMT(before.st_mode)
            or getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Removal target changed")
    if children is None:
        if (current.st_size, current.st_mtime_ns, current.st_nlink) != (before.st_size, before.st_mtime_ns, before.st_nlink):
            raise ValueError("Installation file changed")
        if parent is None:
            io_path(path).unlink()
        else:
            os.unlink(path.name, dir_fd=parent)
        return
    from .analysis_files import _pinned_directory
    with _pinned_directory(path, ()) as (_, fd, verify):
        if not os.path.samestat(os.fstat(fd), before):
            raise ValueError("Directory replaced")
        for name, child in children.items():
            _unlink(path / name, child, None if os.name == "nt" else fd)
        verify()
    if parent is None:
        io_path(path).rmdir()
    else:
        os.rmdir(path.name, dir_fd=parent)


def _empty(path):
    try:
        payload.checked(path, directory=True)
        path.rmdir()
    except FileNotFoundError:
        pass
    except OSError as exc:
        if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
            raise


def remove(folder, plan, trees):
    from .root_removal import PLAN, LOCK, _load, _now, _local, scheduler
    from .analysis_files import _pinned_directory
    if (plan["state"] != "removing" or _now() < plan["deadline"] or _load(folder) != plan
            or _local(folder, plan["principal"]) != plan["principal"]):
        raise ValueError("Missing local removal authorization")
    _mount_guard(folder)
    with _pinned_directory(folder, ()) as (_, root_fd, verify):
        if not os.path.samestat(os.fstat(root_fd), folder.lstat()):
            raise ValueError("Installation replaced")
        if os.name == "nt":
            from .removal_finish import check_runtime, finish_windows

            runtime_tree = trees[folder / "python"]
            check_runtime(folder / "python", plan["identities"]["."][0], runtime_tree)
        # Keep the root anchors, local launchers and timer for retries while
        # deleting mutable data, where open or locked files are most likely.
        for key in ("workspace/data", "workspace/secrets"):
            path = folder / key
            before, children = trees[path]
            with _pinned_directory(folder, Path(key).parts) as (_, parent, check):
                if not os.path.samestat(os.fstat(parent), before):
                    raise ValueError("Workspace identity changed")
                for name in list(children):
                    if key == "workspace/data" and name in ("root_id", "service.lock"):
                        continue
                    _unlink(path / name, children.pop(name), None if os.name == "nt" else parent)
                check()
        verify()
        if _load(folder) != plan:
            raise ValueError("Removal identity changed")
        scheduler.unregister(folder, plan)
        if os.name == "nt":
            scheduler.cleanup_registration(folder)
        for path in sorted(trees, key=lambda p: p.name in ("python", "uninstall.sh", "uninstall.cmd")):
            snapshot = trees[path]
            if path == folder / "python" and os.name == "nt":
                continue  # Released by the checked helper when this interpreter exits.
            verify()
            parts = path.relative_to(folder).parts
            if len(parts) == 1:
                _unlink(path, snapshot, None if os.name == "nt" else root_fd)
            else:
                with _pinned_directory(folder, parts[:-1]) as (_, parent, _):
                    _unlink(path, snapshot, None if os.name == "nt" else parent)
        _empty(folder / "workspace/bin")
        _empty(folder / "workspace")
        if os.name == "nt":
            finish_windows(folder, plan, runtime_tree)
            return
        os.unlink(PLAN, dir_fd=root_fd)
        os.unlink(LOCK, dir_fd=root_fd)
    _empty(folder)
