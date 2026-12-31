"""Ensure the installed OperonSI Studio matches the newest shipped installer.

Agent workflow (run this first in every session):
    python tools/ensure_latest.py --apply

Prints one JSON object: installed_before, latest, action, backend, version.
Exit code 0 when the install is current afterwards, 2 when an update is
available but --apply was not given.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\OperonSI Studio\OperonSI")
DOWNLOAD = Path(r"D:\download")
EXE_NAME = re.compile(r"^OperonSI_Setup-(\d+)\.(\d+)\.(\d+)\.exe$")
BACKEND_READY = re.compile(r"Backend ready; (http://127\.0\.0\.1:\d+)")
VERSION_LINE = re.compile(r'__version__\s*=\s*"([^"]+)"')


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def latest_installer() -> tuple[str, Path] | None:
    found = []
    for path in DOWNLOAD.glob("OperonSI_Setup-*.exe"):
        match = EXE_NAME.match(path.name)
        if match:
            found.append(((int(match[1]), int(match[2]), int(match[3])), path))
    if not found:
        return None
    version, path = max(found, key=lambda item: item[0])
    return ".".join(map(str, version)), path


def installed_versions() -> list[tuple[str, Path]]:
    versions = []
    for directory in (ROOT / "versions").glob("5.*"):
        init = directory / "operonsi" / "__init__.py"
        if not init.is_file():
            continue
        match = VERSION_LINE.search(init.read_text(encoding="utf-8", errors="replace"))
        if match:
            versions.append((match[1], directory))
    return versions


def current_version() -> str | None:
    versions = installed_versions()
    if not versions:
        return None
    current = (ROOT / "current")
    if current.exists():
        init = current / "operonsi" / "__init__.py"
        if init.is_file():
            match = VERSION_LINE.search(init.read_text(encoding="utf-8", errors="replace"))
            if match:
                return match[1]
    return max(versions, key=lambda item: _key(item[0]))[0]


def newest_log() -> Path | None:
    logs = list((Path.home() / ".operonsi" / "profiles").glob("*/logs/desktop-*.log"))
    return max(logs, key=lambda p: p.stat().st_mtime) if logs else None


def backend_url(log: Path | None) -> str | None:
    if log is None:
        return None
    text = log.read_text(encoding="utf-8", errors="replace")
    matches = BACKEND_READY.findall(text)
    return matches[-1] if matches else None


def restart(installer: Path) -> str | None:
    """Silently install, then launch the new build and wait for its backend."""
    subprocess.run(["taskkill", "/F", "/IM", "OperonSI Studio.exe"], capture_output=True)
    time.sleep(2)
    install = subprocess.Popen([str(installer), "--install", "--quiet", "--install-dir", str(ROOT),
                                "--result", str(DOWNLOAD / "ensure-latest-result.json")])
    try:
        install.wait(timeout=600)
    except subprocess.TimeoutExpired:
        install.kill()
    started = time.time()
    subprocess.Popen([str(ROOT / "current" / "OperonSI Studio.exe")])
    while time.time() - started < 240:
        time.sleep(3)
        log = newest_log()
        if log is not None and log.stat().st_mtime > started - 5:
            url = backend_url(log)
            if url:
                return url
    return backend_url(newest_log())


def main() -> int:
    global ROOT, DOWNLOAD
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="install and restart when an update exists")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--download", default=str(DOWNLOAD))
    args = parser.parse_args()
    ROOT = Path(args.root)
    DOWNLOAD = Path(args.download)

    latest = latest_installer()
    before = current_version()
    payload: dict[str, object] = {"installed_before": before, "latest": latest[0] if latest else None}
    if latest is None:
        payload["action"] = "no-installer"
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    latest_version, installer = latest
    if before is not None and _key(before) >= _key(latest_version):
        payload.update(action="current", backend=backend_url(newest_log()))
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    if not args.apply:
        payload["action"] = "update-available"
        print(json.dumps(payload, ensure_ascii=False))
        return 2
    url = restart(installer)
    after = current_version()
    payload.update(action="updated", installed_after=after, backend=url)
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if after == latest_version else 1


if __name__ == "__main__":
    sys.exit(main())
