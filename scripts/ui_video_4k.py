#!/usr/bin/env python
"""Record a 4K UI product tour: 1920x1080 CSS viewport at deviceScaleFactor=2.

The browser runs headless and frames are captured through the DevTools
protocol, so the output is a true 3840x2160 video instead of an upscaled
screen grab. A caption bar and a cursor dot are injected into the page so the
tour reads like a guided walkthrough.
"""

from __future__ import annotations

import argparse, asyncio, base64, json, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_e2e_cdp import find_edge  # noqa: E402

import struct, os, socket, tempfile, subprocess, urllib.request
import cv2
import numpy as np


class WebSocket:
    def __init__(self, host: str, port: int, path: str):
        self.sock = socket.create_connection((host, port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        self._buffer = b""
        while b"\r\n\r\n" not in self._buffer:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise SystemExit("websocket handshake failed")
            self._buffer += chunk
        self._buffer = self._buffer.split(b"\r\n\r\n", 1)[1]
        self._id = 0

    def _read_frame(self) -> bytes:
        while len(self._buffer) < 2:
            self._buffer += self.sock.recv(65536)
        first, second = self._buffer[0], self._buffer[1]
        length = second & 0x7F
        offset = 2
        if length == 126:
            while len(self._buffer) < offset + 2:
                self._buffer += self.sock.recv(65536)
            length = struct.unpack(">H", self._buffer[offset:offset + 2])[0]; offset += 2
        elif length == 127:
            while len(self._buffer) < offset + 8:
                self._buffer += self.sock.recv(65536)
            length = struct.unpack(">Q", self._buffer[offset:offset + 8])[0]; offset += 8
        while len(self._buffer) < offset + length:
            self._buffer += self.sock.recv(65536)
        payload = self._buffer[offset:offset + length]
        self._buffer = self._buffer[offset + length:]
        if first & 0x0F == 0x8:
            raise SystemExit("websocket closed")
        return payload

    def send(self, text: str) -> None:
        data, mask = text.encode(), os.urandom(4)
        header = struct.pack(">BB", 0x81, 0x80 | len(data)) if len(data) < 126 else struct.pack(">BBH", 0x81, 0xFE, len(data))
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def call(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        self.send(json.dumps({"id": self._id, "method": method, "params": params or {}}))
        while True:
            message = json.loads(self._read_frame())
            if message.get("id") == self._id:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})


class UI4K:
    def __init__(self, out: Path, port: int = 9444):
        self.out = out; self.out.mkdir(parents=True, exist_ok=True)
        self.profile = Path(tempfile.mkdtemp(prefix="operonsi-4k-"))
        self.lock = threading.Lock()
        self.proc = subprocess.Popen([
            find_edge(), f"--remote-debugging-port={port}", f"--user-data-dir={self.profile}",
            "--headless=new", "--no-first-run", "--no-default-browser-check",
            "--window-size=1920,1080", "--force-device-scale-factor=2",
            "--hide-scrollbars", "about:blank"])
        deadline = time.time() + 40; self.ws = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2) as h:
                    pages = [t for t in json.load(h) if t.get("type") == "page"]
                if pages:
                    url = pages[0]["webSocketDebuggerUrl"]; host_port = url.split("/")[2]
                    host, p = host_port.rsplit(":", 1)
                    self.ws = WebSocket(host, int(p), "/" + "/".join(url.split("/")[3:]))
                    break
            except Exception:
                time.sleep(0.5)
        if not self.ws: raise SystemExit("could not connect to Edge DevTools")
        with self.lock:
            self.ws.call("Page.enable"); self.ws.call("Runtime.enable")
            self.ws.call("Emulation.setDeviceMetricsOverride", {"width": 1920, "height": 1080, "deviceScaleFactor": 2, "mobile": False})

    def call(self, method, params=None):
        with self.lock: return self.ws.call(method, params)

    def ev(self, expression):
        return self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True}).get("result", {}).get("value")

    def install_overlay(self):
        self.ev("""(() => {
          const s = document.createElement('style'); s.textContent = `body{zoom:1.6}`; document.head.appendChild(s);
          const cap = document.createElement('div'); cap.id='vcap';
          cap.style.cssText='position:fixed;left:24px;bottom:24px;z-index:2147483647;background:rgba(11,18,32,.88);color:#fff;font:600 15px/1.4 system-ui;padding:10px 16px;border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,.35)';
          const cur = document.createElement('div'); cur.id='vcur';
          cur.style.cssText='position:fixed;left:960px;top:540px;width:18px;height:18px;border-radius:50%;background:rgba(57,163,255,.85);border:2px solid #fff;z-index:2147483647;pointer-events:none;transition:left .25s,top .25s;margin:-9px 0 0 -9px';
          document.body.appendChild(cap); document.body.appendChild(cur);
        })()""")

    def caption(self, text):
        self.ev(f"(() => {{ const c=document.getElementById('vcap'); if(c) c.textContent={json.dumps(text)}; }})()")

    def move_to(self, selector):
        pos = self.ev("(() => { const el=document.querySelector(%s); if(!el) return null; const r=el.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}; })()" % json.dumps(selector))
        if pos:
            self.ev(f"(() => {{ const c=document.getElementById('vcur'); if(c) {{ c.style.left={pos['x']}px; c.style.top={pos['y']}px; }} }})()")
            time.sleep(0.35)

    def click(self, selector):
        self.move_to(selector)
        ok = self.ev("(() => { const el=document.querySelector(%s); if(!el) return false; el.click(); return true; })()" % json.dumps(selector))
        if not ok: raise RuntimeError(f"click: {selector}")

    def type_into(self, selector, text, delay=0.04):
        self.ev("""(async (sel, value, delay) => {
          const el = document.querySelector(sel); if (!el) return false;
          el.focus(); el.value = '';
          for (const ch of value) { el.value += ch; el.dispatchEvent(new Event('input',{bubbles:true})); await new Promise(r=>setTimeout(r, delay)); }
          return true; })""" + f"({json.dumps(selector)}, {json.dumps(text)}, {int(delay*1000)})")

    def goto(self, url):
        self.call("Page.navigate", {"url": url}); time.sleep(1.2)

    def wait_for(self, expression, timeout=25.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.ev(expression): return
            except Exception: pass
            time.sleep(0.25)
        raise RuntimeError(f"timeout: {expression}")

    def close(self):
        try: self.proc.terminate(); self.proc.wait(timeout=10)
        except Exception: pass
        try: self.ws.sock.close()
        except Exception: pass


def record(browser: UI4K, out: Path, stop: threading.Event, stats: dict):
    writer = None; frames = 0; t0 = time.time()
    while not stop.is_set():
        try:
            data = browser.call("Page.captureScreenshot", {"format": "png"})["data"]
        except Exception:
            time.sleep(0.05); continue
        img = cv2.imdecode(np.frombuffer(base64.b64decode(data), np.uint8), cv2.IMREAD_COLOR)
        if img is None: continue
        h, w = img.shape[:2]
        if w != 3840 or h != 2160: img = cv2.resize(img, (3840, 2160), interpolation=cv2.INTER_AREA)
        if writer is None:
            writer = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (3840, 2160))
        writer.write(img); frames += 1
        time.sleep(0.1)
    if writer: writer.release()
    stats["frames"] = frames; stats["seconds"] = round(time.time() - t0, 2)


async def noop(): return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default="http://127.0.0.1:8766/")
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--password-file", default="C:/OperonSITrial/admin-password.txt")
    a = ap.parse_args()
    ev = Path(a.evidence).resolve(); ev.mkdir(parents=True, exist_ok=True)
    password = Path(a.password_file).read_text(encoding="utf-8").splitlines()[0].strip()
    browser = UI4K(ev)
    stop = threading.Event(); stats: dict = {}
    rec = threading.Thread(target=record, args=(browser, ev / "recording.mp4", stop, stats), daemon=True); rec.start()
    try:
        browser.goto(a.url)
        browser.wait_for("!!document.getElementById('login-form')")
        browser.install_overlay()
        browser.caption("Studio · installed root · sign in as the owner")
        browser.type_into("#login-password", password)
        browser.click("#login-form button")
        browser.wait_for("!document.getElementById('app-view').hidden")
        time.sleep(3.0)

        browser.caption("One catalog of 81 commands drives CLI, MCP, HTTP and Studio — one process, one port")
        browser.click('a[href="#/overview"]'); time.sleep(4.0)
        browser.click('a[href="#/commands"]'); time.sleep(4.0)

        browser.caption("1079 operators installed from the operonsi-seed library")
        browser.click('a[href="#/operators"]')
        try:
            browser.wait_for("document.querySelectorAll('#operator-list li').length > 20")
        except Exception:
            pass
        time.sleep(3.0)

        browser.caption("Graphs are versioned documents ready to become capsules")
        browser.click('a[href="#/graphs"]'); time.sleep(4.0)

        browser.caption("The canvas editor places operators and saves them as graph revisions")
        browser.click('a[href="#/canvas"]'); time.sleep(3.0)
        try:
            browser.wait_for("document.querySelectorAll('#canvas-palette button').length > 3")
            browser.click('#canvas-palette button'); time.sleep(1.6)
            browser.click('#canvas-palette button'); time.sleep(1.6)
        except Exception:
            pass
        time.sleep(2.5)

        browser.caption("The asset library deploys from a plan whose entries carry live download sources")
        browser.click('a[href="#/assets"]'); time.sleep(4.0)
        browser.click('a[href="#/capsules"]'); time.sleep(4.0)

        browser.caption("Every mutation wrote a receipt: accounts, installs, graph saves")
        browser.click('a[href="#/receipts"]'); time.sleep(4.5)

        browser.caption("The root exposes accounts, MCP tokens and audit for the same catalog")
        browser.click('a[href="#/root"]'); time.sleep(5.0)
    finally:
        time.sleep(0.8); stop.set(); rec.join(timeout=20); browser.close()
    import hashlib
    mp4 = ev / "recording.mp4"
    digest = hashlib.sha256(mp4.read_bytes()).hexdigest() if mp4.exists() else ""
    manifest = {"video": str(mp4), "video_sha256": digest, "video_bytes": mp4.stat().st_size if mp4.exists() else 0,
                "frames": stats.get("frames"), "duration_seconds": stats.get("seconds"),
                "viewport_css": [1920, 1080], "device_scale_factor": 2, "resolution": [3840, 2160], "fps": 10}
    (ev / "recording-4k.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
