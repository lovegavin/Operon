"""Finish the verified Windows uninstall after the embedded process exits. See docs/protocol/identity.md."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from .bytecode import io_path

_PLAN = ".operonsi-removal.json"
_LOCK = ".operonsi-removal.lock"


def _entry(path, *, directory=False):
    info = io_path(path).lstat()
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise ValueError("Unexpected removal entry")
    return info


def _identity(info):
    return [info.st_dev, info.st_ino]


def _item(path, info, directory, *, runtime=False):
    # Use hex strings so JSON numeric conversions cannot truncate a 128-bit file ID.
    from .removal_windows import file_id

    volume, index = file_id(path, info)
    key = f"{volume:016x}{index:032x}"
    if runtime or not directory:
        # Win32 FILETIME counts 100 ns ticks from 1601-01-01.
        key += f"{info.st_mtime_ns // 100 + 116444736000000000:016x}"
        if not directory:
            key += f"{info.st_size:016x}"
    return [str(path), key, directory]


def _verified_runtime(folder, volume, tree):
    # Preflight defines the entire allow-list. A directory listing can only
    # invalidate that decision, never authorize a file added afterwards.
    pending = [(folder, tree)]
    while pending:
        path, (before, children) = pending.pop()
        directory = children is not None
        current = _entry(path, directory=directory)
        if (before.st_dev != volume or not before.st_ino or not os.path.samestat(before, current)
                or (before.st_mode, before.st_size, before.st_mtime_ns, before.st_nlink)
                != (current.st_mode, current.st_size, current.st_mtime_ns, current.st_nlink)):
            raise ValueError("Runtime changed after preflight")
        if directory:
            if set(os.listdir(io_path(path))) != children.keys():
                raise ValueError("Runtime contents changed after preflight")
            for name, child in children.items():
                if (not name or name in (".", "..") or name.rstrip(". ") != name
                        or any(c in name for c in (":", "/", "\\", "\0"))):
                    raise ValueError("Unexpected runtime filename")
                pending.append((path / name, child))
        yield path, before, directory


def check_runtime(folder, volume, tree):
    for _ in _verified_runtime(folder, volume, tree):
        pass


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Ambiguous removal record")
    return result


def _snapshot(folder, plan, runtime_tree):
    if (not folder.is_absolute() or not folder.name or ".." in folder.parts or folder.resolve(strict=True) != folder
            or not isinstance(plan, dict) or plan.get("state") != "removing" or plan.get("path") != str(folder)
            or not isinstance(plan.get("id"), str) or not re.fullmatch("[0-9a-f]{32}", plan["id"])
            or not isinstance(plan.get("principal"), str) or not re.fullmatch(r"S-1-\d+(?:-\d+)+", plan["principal"])
            or type(plan.get("deadline")) is not int or not 0 < plan["deadline"] <= time.time()
            or not isinstance(plan.get("identities"), dict)):
        raise ValueError("Invalid or premature Windows removal")
    target = _entry(folder, directory=True)
    runtime = _entry(folder / "python", directory=True)
    for name, info in ((".", target), ("python", runtime)):
        expected = plan["identities"].get(name)
        if not info.st_ino or expected != _identity(info) or any(type(n) is not int for n in expected):
            raise ValueError("Removal directory identity changed")
    plan_path = folder / _PLAN
    record = _entry(plan_path)
    if record.st_size > 4 * 1024 * 1024:
        raise ValueError("Invalid removal record")
    with io_path(plan_path).open("rb") as stream:
        if not os.path.samestat(os.fstat(stream.fileno()), record):
            raise ValueError("Removal record changed")
        raw = stream.read(record.st_size + 1)
    if len(raw) != record.st_size or json.loads(raw.decode("utf-8"), object_pairs_hook=_unique) != plan:
        raise ValueError("Removal record changed")
    try:
        lock = _entry(folder / _LOCK)
    except FileNotFoundError:
        lock = None
    if lock and lock.st_size > 1:
        raise ValueError("Unexpected removal lock")
    return {
        "pid": os.getpid(), "principal": plan["principal"], "deadline": plan["deadline"],
        "digest": hashlib.sha256(raw).hexdigest(),
        "parents": [_item(p, _entry(p, directory=True), True) for p in reversed(folder.parents) if p.name],
        "folder": _item(folder, target, True), "plan": _item(plan_path, record, False),
        "lock": _item(folder / _LOCK, lock, False) if lock else None,
        "runtime": [_item(path, before, directory, runtime=True)
                    for path, before, directory in _verified_runtime(folder / "python", target.st_dev, runtime_tree)],
    }


# Fixed helper. No path, account name or plan text is interpolated into a command.
# Reopen the exact objects without following reparse points. Delete by the same
# handles, in reverse order, so a replacement name cannot redirect an operation.
_HELPER = r"""
$ErrorActionPreference = 'Stop'
$request = ConvertFrom-Json -InputObject ([Console]::In.ReadLine())
if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne $request.principal) { throw 'Wrong user' }
$process = [Diagnostics.Process]::GetProcessById($request.pid)
$null = $process.Handle
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using Microsoft.Win32.SafeHandles;

public sealed class Removal : IDisposable {
    [StructLayout(LayoutKind.Sequential)]
    struct Id { public ulong Volume, Low, High; }
    [StructLayout(LayoutKind.Sequential)]
    struct Info {
        public uint Attributes, CreatedLow, CreatedHigh, AccessLow, AccessHigh, WriteLow, WriteHigh;
        public uint Volume, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
    }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr sa,
        int creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandleEx(SafeFileHandle h, int kind, out Id id, int size);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle h, out Info data);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle h, int kind, ref int value, int size);

    readonly List<SafeFileHandle> held = new List<SafeFileHandle>();
    readonly List<SafeFileHandle> runtime = new List<SafeFileHandle>();
    readonly string folder;
    public Removal(string target) {
        if (target.Length < 4 || target.Substring(1, 2) != @":\" || target.Contains(@"\..\"))
            throw new InvalidDataException();
        folder = target;
    }

    SafeFileHandle Pin(string path, string expected, bool dir, bool ancestor, bool read) {
        // FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS. Deny renames.
        uint access = 0x80U | (ancestor ? 0U : 0x10000U) | (read ? 0x80000000U : 0U);
        var h = CreateFile(@"\\?\" + path, access, dir ? 3U : 1U, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero);
        if (h.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
        held.Add(h);
        Id id;
        Info info;
        if (!GetFileInformationByHandleEx(h, 18, out id, 24) || !GetFileInformationByHandle(h, out info))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        string actual = id.Volume.ToString("x16") + id.High.ToString("x16") + id.Low.ToString("x16");
        if (expected.Length > 48)
            actual += info.WriteHigh.ToString("x8") + info.WriteLow.ToString("x8");
        if (!dir)
            actual += info.SizeHigh.ToString("x8") + info.SizeLow.ToString("x8");
        if (actual != expected || (info.Attributes & 1024) != 0 ||
            ((info.Attributes & 16) != 0) != dir || (!dir && info.Links != 1))
            throw new InvalidDataException();
        return h;
    }
    public void Ancestor(string path, string expected) {
        if (!folder.StartsWith(path + @"\", StringComparison.Ordinal)) throw new InvalidDataException();
        Pin(path, expected, true, true, false);
    }
    public void Runtime(string path, string expected, bool directory) {
        string root = folder + @"\python";
        if ((path != root && !path.StartsWith(root + @"\", StringComparison.Ordinal)) ||
            path.Contains(@"\..\") || path.IndexOf(':', 2) >= 0 || path.Contains("/"))
            throw new InvalidDataException();
        runtime.Add(Pin(path, expected, directory, false, false));
    }
    static void Remove(SafeFileHandle h, bool keepNonempty) {
        int flags = 17; // FileDispositionInfoEx, delete even read-only packaged files.
        if (!SetFileInformationByHandle(h, 21, ref flags, 4)) {
            int simple = 1;
            if (!SetFileInformationByHandle(h, 4, ref simple, 4)) {
                int error = Marshal.GetLastWin32Error();
                if (!keepNonempty || error != 145) throw new Win32Exception(error);
            }
        }
        h.Dispose();
    }
    SafeFileHandle target, plan, gate;
    FileStream content;
    public void Begin(string rootId, string planId, string lockId, string digest) {
        target = Pin(folder, rootId, true, false, false);
        plan = Pin(folder + @"\.operonsi-removal.json", planId, false, false, true);
        if (!String.IsNullOrEmpty(lockId))
            gate = Pin(folder + @"\.operonsi-removal.lock", lockId, false, false, false);
        content = new FileStream(plan, FileAccess.Read);
        using (var sha = SHA256.Create()) {
            string actual = BitConverter.ToString(sha.ComputeHash(content)).Replace("-", "").ToLowerInvariant();
            if (actual != digest) throw new InvalidDataException();
        }
    }
    public void Finish() {
        for (int i = runtime.Count - 1; i >= 0; --i) Remove(runtime[i], false);
        if (gate != null) Remove(gate, false);
        Remove(plan, false);
        content.Dispose();
        Remove(target, true);
    }
    public void Dispose() {
        if (content != null) content.Dispose();
        foreach (var h in held) h.Dispose();
    }
}
'@
[Console]::WriteLine('ready')
if ([Console]::In.ReadLine() -cne 'commit' -or !$process.WaitForExit(120000)) { exit 1 }
if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -lt $request.deadline) { exit 1 }
$cleanup = [Removal]::new($request.folder[0])
try {
    foreach ($item in $request.parents) { $cleanup.Ancestor($item[0], $item[1]) }
    $lockId = if ($null -ne $request.lock) { $request.lock[1] } else { '' }
    $cleanup.Begin($request.folder[1], $request.plan[1], $lockId, $request.digest)
    foreach ($item in $request.runtime) { $cleanup.Runtime($item[0], $item[1], $item[2]) }
    $cleanup.Finish()
} finally {
    $cleanup.Dispose()
}
"""


def _powershell():
    import ctypes
    system = ctypes.create_unicode_buffer(32768)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system)):
        raise OSError("Windows system directory unavailable")
    return Path(system.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def _start(snapshot):
    executable = _powershell()
    child = subprocess.Popen([str(executable), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _HELPER],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             cwd=executable.parent, creationflags=subprocess.CREATE_NO_WINDOW)
    with child.stdin, child.stdout:
        child.stdin.write(json.dumps(snapshot, ensure_ascii=True).encode("ascii") + b"\n")
        child.stdin.flush()
        if child.stdout.readline().strip() != b"ready":
            raise OSError("Cannot prepare verified Windows removal")
        child.stdin.write(b"commit\n")
    return child


def finish_windows(folder: Path, plan: dict, runtime_tree) -> None:
    """Start the local finalizer only for the already draining, verified installation."""
    if os.name != "nt":
        raise OSError("Windows finalizer requires Windows")
    from .removal_windows import principal

    principal(folder, scheduled=plan.get("principal"))
    snapshot = _snapshot(folder, plan, runtime_tree)
    _start(snapshot)
