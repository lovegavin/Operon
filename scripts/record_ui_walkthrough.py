#!/usr/bin/env python3
"""Record a watchable Studio walkthrough video (real browser, smooth capture).

The Studio shell is driven through the Edge DevTools protocol (same client the
trial tests use) with real mouse movements and per-character typing, while a
background thread captures the page at ``--fps`` frames per second.  A cursor
overlay, click ripples and a caption bar are injected into the page so a viewer
can follow the walkthrough.  Frames (timestamped) are assembled into an mp4 with
OpenCV so playback keeps real time even when capture lags.

    python scripts/record_ui_walkthrough.py \
        --studio http://127.0.0.1:8766 \
        --downloads http://127.0.0.1:8765/downloads \
        --password-file C:/OperonSITrial/admin-password.txt \
        --evidence docs/audit/1.0.0/e2e-evidence/ui-round2/video
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from ui_e2e_cdp import Browser  # noqa: E402

OVERLAY = r"""
(() => {
  if (window.__oc_ready) return;
  window.__oc_ready = true;
  const style = document.createElement('style');
  style.textContent = `
    #__oc_cursor { position: fixed; left: 0; top: 0; width: 20px; height: 20px;
      margin: -10px 0 0 -10px; border: 2px solid #2563eb; border-radius: 50%;
      background: rgba(37,99,235,0.22); pointer-events: none; z-index: 2147483647; }
    #__oc_ripple { position: fixed; width: 20px; height: 20px; margin: -10px 0 0 -10px;
      border-radius: 50%; background: rgba(37,99,235,0.45); pointer-events: none;
      z-index: 2147483646; animation: __oc_rip 0.55s ease-out forwards; }
    @keyframes __oc_rip { to { width: 90px; height: 90px; margin: -45px 0 0 -45px;
      opacity: 0; } }
    #__oc_caption { position: fixed; left: 50%; top: 14px; transform: translateX(-50%);
      max-width: 86vw; padding: 9px 18px; border-radius: 999px;
      background: rgba(15,23,42,0.88); color: #f8fafc; font: 600 15px/1.3 system-ui;
      box-shadow: 0 6px 22px rgba(15,23,42,0.35); pointer-events: none;
      z-index: 2147483647; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  `;
  const boot = () => {
    if (!document.body) { setTimeout(boot, 10); return; }
    document.head.appendChild(style);
    const cursor = document.createElement('div');
    cursor.id = '__oc_cursor';
    const caption = document.createElement('div');
    caption.id = '__oc_caption';
    document.body.appendChild(cursor);
    document.body.appendChild(caption);
    document.addEventListener('mousemove', (e) => {
      cursor.style.left = e.clientX + 'px';
      cursor.style.top = e.clientY + 'px';
    }, true);
    document.addEventListener('mousedown', (e) => {
      const r = document.createElement('div');
      r.id = '__oc_ripple';
      r.style.left = e.clientX + 'px';
      r.style.top = e.clientY + 'px';
      document.body.appendChild(r);
      setTimeout(() => r.remove(), 600);
    }, true);
    window.__oc_caption = (text) => {
      const c = document.getElementById('__oc_caption');
      if (c) c.textContent = text;
    };
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
"""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Capture(threading.Thread):
    """Grab JPEG frames through CDP while the walkthrough drives the page."""

    def __init__(self, browser: Browser, out: Path, fps: float) -> None:
        super().__init__(daemon=True)
        self.browser = browser
        self.out = out
        self.fps = fps
        self.stop_flag = False
        self.frames = 0
        self.times: list[float] = []

    def run(self) -> None:
        interval = 1.0 / self.fps
        while not self.stop_flag:
            start = time.time()
            try:
                result = self.browser.ws.call(
                    "Page.captureScreenshot", {"format": "jpeg", "quality": 78}
                )
                (self.out / f"{self.frames:06d}.jpg").write_bytes(base64.b64decode(result["data"]))
                self.frames += 1
                self.times.append(time.time())
            except Exception:
                time.sleep(0.05)
            wait = interval - (time.time() - start)
            if wait > 0:
                time.sleep(wait)


class Walkthrough:
    def __init__(self, browser: Browser, width: int, height: int) -> None:
        self.browser = browser
        self.width = width
        self.height = height
        self.pos = (width / 2, height / 2)
        self.captions: list[str] = []

    def caption(self, text: str, hold: float = 0.8) -> None:
        self.captions.append(text)
        self.browser.evaluate(f"window.__oc_caption && window.__oc_caption({json.dumps(text)})")
        time.sleep(hold)

    def rect(self, selector: str) -> tuple[float, float]:
        data = self.browser.evaluate(
            "(() => { const el = document.querySelector(%s); if (!el) return null;"
            " el.scrollIntoView({block:'center'}); const r = el.getBoundingClientRect();"
            " return [r.left + r.width/2, r.top + r.height/2]; })()" % json.dumps(selector)
        )
        if not data:
            raise RuntimeError(f"selector not found: {selector}")
        return float(data[0]), float(data[1])

    def _mouse(self, kind: str, x: float, y: float, extra: dict | None = None) -> None:
        params = {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 0}
        if extra:
            params.update(extra)
        self.browser.ws.call("Input.dispatchMouseEvent", params)

    def glide(self, x: float, y: float, steps: int = 24, duration: float = 0.45) -> None:
        x0, y0 = self.pos
        for i in range(1, steps + 1):
            t = i / steps
            self._mouse("mouseMoved", x0 + (x - x0) * t, y0 + (y - y0) * t)
            time.sleep(duration / steps)
        self.pos = (x, y)

    def click(self, selector: str, hold: float = 1.0) -> None:
        x, y = self.rect(selector)
        self.glide(x, y)
        time.sleep(0.12)
        self._mouse("mousePressed", x, y, {"clickCount": 1})
        time.sleep(0.09)
        self._mouse("mouseReleased", x, y, {"clickCount": 1})
        time.sleep(hold)

    def type_into(self, selector: str, text: str, hold: float = 0.6) -> None:
        self.click(selector, hold=0.2)
        self.browser.evaluate(
            "(() => { const el = document.querySelector(%s); if (el) { el.value = ''; } })()"
            % json.dumps(selector)
        )
        for ch in text:
            self.browser.ws.call("Input.insertText", {"text": ch})
            time.sleep(0.08)
        time.sleep(hold)

    def scroll(self, delta: int, hold: float = 0.9) -> None:
        self._mouse("mouseWheel", self.pos[0], self.pos[1], {"deltaX": 0, "deltaY": delta})
        time.sleep(hold)


def convert(frames_dir: Path, times: list[float], dest: Path, fps: float) -> dict:
    import cv2  # noqa: PLC0415

    paths = sorted(frames_dir.glob("*.jpg"))
    if not paths:
        raise RuntimeError("no captured frames")
    first = cv2.imread(str(paths[0]))
    h, w = first.shape[:2]
    writer = cv2.VideoWriter(str(dest), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    if not writer.isOpened():
        raise RuntimeError("cannot open mp4 writer")
    used = 0
    total = len(paths)
    for index, path in enumerate(paths):
        frame = cv2.imread(str(path))
        if frame is None:
            continue
        if frame.shape[1] != w or frame.shape[0] != h:
            frame = cv2.resize(frame, (w, h))
        if index + 1 < total and index < len(times):
            span = max(times[index + 1] - times[index], 1.0 / fps)
        else:
            span = 1.0 / fps
        copies = max(1, min(int(round(span * fps)), int(fps) * 2))
        for _ in range(copies):
            writer.write(frame)
            used += 1
    writer.release()
    return {"fps": fps, "width": w, "height": h, "frames": used}


def main() -> int:
    ap = argparse.ArgumentParser(description="Record a watchable Studio walkthrough")
    ap.add_argument("--studio", default="http://127.0.0.1:8766")
    ap.add_argument("--downloads", default="http://127.0.0.1:8765/downloads")
    ap.add_argument("--password-file", default="C:/OperonSITrial/admin-password.txt")
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--fps", type=float, default=10.0)
    args = ap.parse_args()

    evidence = Path(args.evidence).resolve()
    if evidence.exists():
        shutil.rmtree(evidence)
    frames_dir = evidence / "frames"
    frames_dir.mkdir(parents=True)
    password = Path(args.password_file).read_text(encoding="utf-8").strip()
    if not password:
        raise SystemExit("empty administrator password file")

    browser = Browser(evidence / "screens")
    lock = threading.RLock()
    raw_call = browser.ws.call

    def serialized(method: str, params: dict | None = None) -> dict:
        with lock:
            return raw_call(method, params)

    browser.ws.call = serialized  # every CDP call is serialized across threads
    browser.ws.call("Page.enable")
    browser.ws.call("Runtime.enable")
    browser.ws.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False},
    )
    viewport = browser.evaluate("[window.innerWidth, window.innerHeight]")
    width, height = int(viewport[0]), int(viewport[1])
    started = time.time()
    steps: list[dict[str, object]] = []

    capture = Capture(browser, frames_dir, args.fps)
    ui = Walkthrough(browser, width, height)
    poster_path = evidence / "screens" / "poster.png"
    try:
        browser.goto(args.downloads)
        browser.evaluate(OVERLAY)
        time.sleep(0.8)
        capture.start()

        ui.caption("1/14 Downloads — Windows and Linux packages (build 41)", 1.2)
        ui.glide(width * 0.35, height * 0.25)
        ui.scroll(280, 1.0)
        ui.scroll(-120, 0.7)
        steps.append({"step": "downloads-page", "url": args.downloads})

        ui.caption("2/14 Studio sign-in with the bootstrap account", 0.6)
        browser.goto(args.studio + "/")
        browser.evaluate(OVERLAY)
        time.sleep(1.6)
        ui.type_into("#login-account", "admin", hold=0.4)
        ui.type_into("#login-password", password, hold=0.5)
        ui.caption("3/14 Sign in with the one-time password", 0.5)
        ui.click("#login-form button", hold=0.5)
        browser.wait_for(
            "document.querySelector('#app-view') && !document.querySelector('#app-view').hidden",
            20,
        )
        time.sleep(1.2)
        steps.append({"step": "ui-login", "account": "admin"})

        ui.caption("4/14 Overview — root health and product version", 0.5)
        browser.evaluate("location.hash = '#/overview'")
        time.sleep(1.6)
        ui.glide(width * 0.5, height * 0.5)
        ui.scroll(160, 1.0)
        steps.append({"step": "ui-page", "route": "#/overview"})

        pages = [
            ("#/modules", "5/14 Modules — module commands"),
            ("#/slots", "6/14 Slots — installed slot runtimes"),
            ("#/accounts", "7/14 Accounts — roles and recovery"),
            ("#/tokens", "8/14 Tokens — scoped MCP tokens"),
            ("#/root", "9/14 Root — audit and update"),
            ("#/graphs", "10/14 Graphs — graph/1 documents"),
            ("#/capsules", "11/14 Capsules — capsule/1 artifacts"),
            ("#/receipts", "12/14 Receipts — receipt/1 chain"),
        ]
        for route, label in pages:
            ui.caption(label, 0.4)
            browser.evaluate(f"location.hash = {json.dumps(route)}")
            time.sleep(1.7)
            ui.glide(width * 0.6, height * 0.45)
            ui.scroll(120, 1.0)
            steps.append({"step": "ui-page", "route": route})

        ui.caption("13/14 Commands — run version.version from the UI", 0.4)
        browser.evaluate("location.hash = '#/commands'")
        time.sleep(1.5)
        ui.type_into("#command-filter", "version.version", hold=1.0)
        ui.click("#command-list li", hold=1.3)
        browser.wait_for("!document.getElementById('command-form').hidden", 10)
        time.sleep(0.8)
        ui.click("#command-form button[type=submit]", hold=0.6)
        browser.wait_for(
            "(() => { const t = document.getElementById('command-result').innerText;"
            " return t.length > 2 && !t.includes('running'); })()",
            45,
        )
        time.sleep(1.0)
        result_text = browser.evaluate("document.getElementById('command-result').innerText")
        ui.caption("14/14 Result — envelope, exit code and receipt", 0.5)
        ui.scroll(220, 2.0)
        steps.append({"step": "ui-command", "command": "version.version",
                      "output": (result_text or "")[:400]})

        ui.caption("OperonSI 0.0.0 build 41 — installed Studio walkthrough", 2.0)
        browser.screenshot("poster")
        poster_path = browser.out / "poster.png"
    finally:
        capture.stop_flag = True
        capture.join(timeout=10)
        browser.close()

    poster = evidence / "poster.png"
    if poster_path.exists():
        shutil.copy2(poster_path, poster)
    video = evidence / "recording.mp4"
    info = convert(frames_dir, capture.times, video, args.fps)
    seconds = info["frames"] / args.fps if args.fps else 0
    manifest = {
        "schema": "recording/1",
        "tool": "edge-cdp+cursor-overlay",
        "studio": args.studio,
        "downloads": args.downloads,
        "started_at": started,
        "duration_seconds": round(seconds, 2),
        "captured_frames": len(capture.times),
        "output_frames": info["frames"],
        "fps": args.fps,
        "video": str(video),
        "video_bytes": video.stat().st_size,
        "video_sha256": sha256(video),
        "poster": str(poster),
        "poster_sha256": sha256(poster) if poster.exists() else "",
        "captions": ui.captions,
        "steps": steps,
    }
    (evidence / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps({"video": str(video), "bytes": manifest["video_bytes"],
                      "duration_seconds": manifest["duration_seconds"],
                      "frames": manifest["output_frames"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
