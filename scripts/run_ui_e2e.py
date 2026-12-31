"""Recorded UI trial walkthrough: downloads -> clean installs -> Studio UI.

Evidence layout (``--evidence``)::

    screen/frames/*.jpg        recorded desktop frames
    screen/recording.gif       review copy of the recording
    screen/recording.json      cadence / frame hashes
    captures/*.png             browser-page screenshots taken through CDP
    downloads/                 packages downloaded by the demo console
    README.md                  step log with hashes and timings
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WHEEL_NAME = "operonsi_library-operonsi-seed-1.0.0-py3-none-any.whl"
sys.path.insert(0, str(ROOT / "scripts"))
from ui_e2e_cdp import Browser  # reuse the CDP client


def http_json(url: str, payload: dict | None = None):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as handle:
        return json.load(handle)


def wait_http(url: str, timeout: float = 120.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except Exception:
            time.sleep(0.5)
    raise SystemExit(f"timed out waiting for {url}")


def bootstrap_token(root: Path) -> str:
    document = json.loads((root / "data" / "root" / "bootstrap-token").read_text(encoding="utf-8"))
    return document["token"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--downloads", default="http://127.0.0.1:8765")
    parser.add_argument("--studio", default="http://127.0.0.1:8766")
    parser.add_argument("--root", default=None, help="Windows install root (default: C:\\OperonSITrial\\root-<build>)")
    parser.add_argument("--evidence", default="docs/audit/1.0.0/e2e-evidence/ui-round1")
    parser.add_argument("--skip-demo", action="store_true")
    parser.add_argument("--build", required=True, type=int)
    parser.add_argument("--release-dir", default=None,
                        help="directory containing the current operator-library wheel; required unless --skip-demo")
    args = parser.parse_args(argv)
    if args.build < 1:
        parser.error("--build must be a positive integer")
    if not args.skip_demo and not args.release_dir:
        parser.error("--release-dir is required unless --skip-demo is set")
    release_dir = Path(args.release_dir).resolve() if args.release_dir else None
    if release_dir is not None and not (release_dir / WHEEL_NAME).is_file():
        parser.error(f"--release-dir does not contain {WHEEL_NAME}")

    evidence = Path(args.evidence)
    if evidence.exists():
        shutil.rmtree(evidence)
    (evidence / "captures").mkdir(parents=True)
    (evidence / "downloads").mkdir()
    root = Path(args.root) if args.root else Path(rf"C:\OperonSITrial\root-{args.build}")
    log: list[dict] = []
    started = datetime.now(timezone.utc)

    def note(step: str, **values) -> None:
        entry = {"at": datetime.now(timezone.utc).isoformat(), "step": step, **values}
        log.append(entry)
        print(json.dumps(entry))

    # 1. Start the recorder, then the visible demo console.
    recorder = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "record_screen.py"), "--out", str(evidence / "screen"), "--fps", "1", "--width", "960", "--stop-file", str(evidence / "screen" / "stop")],
    )
    time.sleep(2)
    demo = None
    if not args.skip_demo:
        demo_cmd = [
            "cmd", "/c", "start", "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-NoExit", "-File", str(ROOT / "scripts" / "demo_trial.ps1"),
            "-Build", str(args.build), "-ReleaseDir", str(release_dir),
        ]
        demo = subprocess.Popen(demo_cmd)
        note("demo-console-started")

    wait_http("http://127.0.0.1:8765/health", timeout=30)
    wait_http("http://127.0.0.1:8766/health", timeout=240)
    note("installed-studio-ready", studio=args.studio)

    # 2. Copy the downloaded packages into the evidence folder.
    source_dir = Path.home() / "AppData" / "Local" / "Temp" / f"operonsi-trial-{args.build}"
    if source_dir.is_dir():
        for path in source_dir.iterdir():
            if path.is_file():
                shutil.copy2(path, evidence / "downloads" / path.name)
                note("evidence-download", name=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    steps_file = Path(r"C:\OperonSITrial\demo-steps.txt")
    if steps_file.is_file():
        note("demo-console-steps", steps=steps_file.read_text(encoding="utf-8").splitlines())

    # 3. Capture the download page in the real browser.
    browser = Browser(evidence / "captures")
    try:
        browser.goto(args.downloads + "/downloads")
        browser.wait_for("!!document.querySelector('nav a[href$=\"/releases/latest\"]')")
        browser.screenshot("01-downloads-repo")
        listing = json.loads(browser.evaluate("JSON.stringify(Array.from(document.querySelectorAll('li a[download]')).map(a => a.textContent))"))
        note("downloads-page", files=listing)

        # 4. Clean-installed Windows Studio UI: bootstrap + sign in + pages.
        browser.goto(args.studio + "/")
        browser.wait_for("document.body.innerText.length > 0")
        browser.screenshot("02-studio-login")
        password_file = Path(r"C:\OperonSITrial\admin-password.txt")
        token = password_file.read_text(encoding="utf-8").strip() if password_file.is_file() else bootstrap_token(root)
        browser.fill("#login-account", "admin")
        browser.fill("#login-password", token)
        browser.screenshot("03-bootstrap-filled")
        browser.click("#login-form button")
        browser.wait_for("!document.getElementById('app-view').hidden", timeout=30)
        browser.screenshot("04-overview")
        note("ui-login", account="admin")

        for route, name, ready in (
            ("#/modules", "05-modules", "document.getElementById('page-modules').hidden === false"),
            ("#/slots", "06-slots", "document.getElementById('page-slots').hidden === false"),
            ("#/accounts", "07-accounts", "document.getElementById('page-accounts').hidden === false"),
            ("#/tokens", "08-tokens", "document.getElementById('refresh-tokens') !== null"),
            ("#/root", "09-root", "document.getElementById('root-status').innerText.length > 0"),
            ("#/graphs", "10-graphs", "document.getElementById('page-graphs').hidden === false"),
            ("#/capsules", "11-capsules", "document.getElementById('page-capsules').hidden === false"),
            ("#/receipts", "12-receipts", "document.getElementById('page-receipts').hidden === false"),
        ):
            browser.goto(args.studio + "/" + route)
            browser.wait_for(ready, timeout=20)
            browser.screenshot(name)
            note("ui-page", route=route)

        # 5. Run a command from the Commands page and confirm its receipt.
        browser.goto(args.studio + "/#/commands")
        browser.wait_for("document.querySelectorAll('#command-list li').length > 0", timeout=20)
        browser.fill("#command-filter", "version.version")
        time.sleep(0.5)
        browser.evaluate("document.querySelector('#command-filter').dispatchEvent(new Event('input', {bubbles:true}))")
        browser.wait_for("Array.from(document.querySelectorAll('#command-list li')).some(li => li.textContent.includes('version.version'))", timeout=15)
        browser.evaluate("Array.from(document.querySelectorAll('#command-list li')).find(li => li.textContent.includes('version.version')).click()")
        browser.wait_for("document.getElementById('command-form').hidden === false", timeout=10)
        browser.screenshot("13-command-form")
        browser.evaluate("document.querySelector('#command-form button[type=submit]').click()")
        browser.wait_for("(() => { const t = document.getElementById('command-result').innerText; return t.length > 2 && !t.includes('running'); })()", timeout=45)
        browser.screenshot("14-command-result")
        result_text = browser.evaluate("document.getElementById('command-result').innerText")
        note("ui-command", command="version.version", output=result_text[:400])
        browser.goto(args.studio + "/#/receipts")
        browser.wait_for("document.getElementById('page-receipts').hidden === false", timeout=20)
        browser.screenshot("15-receipts-after-command")
    finally:
        browser.close()

    # 6. Stop the recorder and write the evidence README.
    stop = evidence / "screen" / "stop"
    stop.parent.mkdir(parents=True, exist_ok=True)
    stop.write_text("stop\n", encoding="utf-8")
    recorder.wait(timeout=60)
    manifest = json.loads((evidence / "screen" / "recording.json").read_text(encoding="utf-8"))
    note("recording", frames=manifest["frames"], duration_seconds=manifest["duration_seconds"], gif_sha256=manifest["gif_sha256"])

    lines = [
        "# Recorded UI trial walkthrough (round 1)",
        "",
        f"- started_at: {started.isoformat()}",
        f"- finished_at: {datetime.now(timezone.utc).isoformat()}",
        f"- downloads origin: {args.downloads}/downloads",
        f"- installed Studio: {args.studio}",
        f"- Windows install root: {root}",
        f"- Linux install root (SSH): /home/gavin/operonsi-{args.build} (ssh -p 2222 gavin@localhost)",
        f"- recording: {manifest['frames']} frames, {manifest['duration_seconds']}s, "
        f"gif sha256 {manifest['gif_sha256']}",
        "",
        "## Steps",
        "",
    ]
    for entry in log:
        lines.append(f"- `{entry['step']}`: " + ", ".join(f"{key}={value}" for key, value in entry.items() if key not in {"step", "at"}))
    lines += ["", "## Captures", ""]
    for path in sorted((evidence / "captures").glob("*.png")):
        lines.append(f"- {path.name} sha256 {hashlib.sha256(path.read_bytes()).hexdigest()}")
    (evidence / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"evidence": str(evidence), "steps": len(log), "frames": manifest["frames"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
