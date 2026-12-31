"""Force-stop every OperonSI process that belongs to one installation root.

The installer and the desktop app can leave a backend, a WebView host or a
detached MCP bridge behind, and they then keep the next install from replacing
its files.  This tool only touches processes whose executable or command line
points inside the supplied installation root, so other OperonSI checkouts on the
same machine are left alone.

    python scripts/stop_operonsi.py --root "D:\\OperonSI Studio\\OperonSI"
    python scripts/stop_operonsi.py --root "D:\\OperonSI Studio\\OperonSI" --force
    python scripts/stop_operonsi.py --root ... --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def windows_processes() -> list[dict]:
    script = (
        "[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); "
        "Get-CimInstance Win32_Process | "
        "Select-Object ProcessId,Name,ExecutablePath,CommandLine | "
        "ConvertTo-Json -Compress"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True, timeout=60,
    )
    output = completed.stdout.decode("utf-8", "replace").strip()
    if not output:
        return []
    data = json.loads(output)
    return data if isinstance(data, list) else [data]


def posix_processes() -> list[dict]:
    rows = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            exe = os.readlink(entry / "exe")
        except OSError:
            continue
        rows.append({"ProcessId": int(entry.name), "Name": Path(exe).name,
                     "ExecutablePath": exe, "CommandLine": cmdline})
    return rows


ALLOWED = {"operonsi studio.exe", "python.exe", "pythonw.exe", "operonsi_uninstall.exe", "operonsi.exe"}


def owned(process: dict, root: Path) -> bool:
    if (process.get("Name") or "").casefold() not in ALLOWED:
        return False
    needle = str(root).casefold()
    fields = (process.get("ExecutablePath") or "", process.get("CommandLine") or "")
    return any(needle in field.casefold() for field in fields)


def terminate(pid: int, force: bool) -> None:
    if sys.platform == "win32":
        command = ["taskkill", "/PID", str(pid)] + (["/F"] if force else [])
        subprocess.run(command, capture_output=True, text=True)
    else:
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Installation root, for example D:\\OperonSI Studio\\OperonSI")
    parser.add_argument("--force", action="store_true", help="Skip the graceful wait and kill immediately")
    parser.add_argument("--dry-run", action="store_true", help="Only list the matching processes")
    parser.add_argument("--wait", type=float, default=8.0, help="Seconds to wait after a graceful stop")
    args = parser.parse_args()
    root = Path(args.root).expanduser().resolve()
    if not root.exists():
        print(f"installation root not found: {root}", file=sys.stderr)
        return 2
    processes = windows_processes() if sys.platform == "win32" else posix_processes()
    targets = [p for p in processes if owned(p, root) and p.get("ProcessId") != os.getpid()]
    for process in targets:
        print(f"{process['ProcessId']:>8}  {process.get('Name') or '?':<28} {process.get('CommandLine') or ''}"[:220])
    if not targets:
        print("no OperonSI process is running under this installation root")
        return 0
    if args.dry_run:
        return 0
    for process in targets:
        terminate(process["ProcessId"], force=args.force)
    deadline = time.time() + args.wait
    while time.time() < deadline:
        alive = [p for p in windows_processes() if p["ProcessId"] in {t["ProcessId"] for t in targets}]
        if not alive:
            print(f"stopped {len(targets)} process(es)")
            return 0
        time.sleep(0.5)
    for process in targets:
        terminate(process["ProcessId"], force=True)
    print(f"force-stopped {len(targets)} process(es)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
