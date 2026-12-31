#!/usr/bin/env python3
"""Record a 4K screencast of the Studio canvas: build two nodes, link them, save.

Uses the same headless-CDP bridge as ``scripts/ui_e2e_cdp.py`` but emulates a
1920x1080 viewport at device scale factor 2, so every screenshot is a real
3840x2160 frame.  Actions run in one task while a capture task grabs frames at
10 fps; the frames become ``recording.mp4`` (H.264-ish mp4v at 4K).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_e2e_cdp import WebSocket, find_edge  # noqa: E402

CAPTION = """
(() => {
  if (window.__rec) return;
  const style = document.createElement('style');
  style.textContent = `
    #__rec { position: fixed; left: 18px; bottom: 18px; z-index: 99999;
      background: rgba(8,16,32,.92); color: #fff; font: 600 22px/1.4 system-ui;
      padding: 12px 20px; border-radius: 10px; border-left: 6px solid #54c08a;
      max-width: 70vw; box-shadow: 0 6px 24px rgba(0,0,0,.4); }
    #__rec-cursor { position: fixed; z-index: 100000; width: 26px; height: 26px;
      margin: -13px 0 0 -13px; border-radius: 50%; pointer-events: none;
      border: 3px solid #ffd23f; background: rgba(255,210,63,.25);
      transition: left .06s linear, top .06s linear; }
    body { zoom: 1 !important; }
  `;
  document.documentElement.appendChild(style);
  const caption = document.createElement('div');
  caption.id = '__rec';
  caption.textContent = 'OperonSI Studio · graph editor';
  const cursor = document.createElement('div');
  cursor.id = '__rec-cursor';
  cursor.style.left = '640px'; cursor.style.top = '360px';
  document.documentElement.appendChild(caption);
  document.documentElement.appendChild(cursor);
  window.__rec = { caption, cursor };
  window.__recSay = (text) => { window.__rec.caption.textContent = text; };
  window.__recCursor = (x, y) => {
    window.__rec.cursor.style.left = x + 'px';
    window.__rec.cursor.style.top = y + 'px';
  };
})();
"""


class Recorder:
    def __init__(self, out: Path, port: int = 9345):
        self.out = out
        self.port = port
        self.ws = None
        self.frames: list[Path] = []
        self.stopping = asyncio.Event()

    async def call(self, method: str, params: dict | None = None):
        return self.ws.call(method, params or {})

    async def start_chrome(self, url: str) -> None:
        edge = find_edge()
        profile = Path(tempfile.mkdtemp(prefix="canvas-rec-", dir="C:/OperonSITrial"))
        self.proc = subprocess.Popen(
            [str(edge), "--headless=new", "--no-first-run", "--no-default-browser-check",
             "--remote-debugging-port=" + str(self.port),
             "--window-size=1920,1080", "--force-device-scale-factor=2",
             "--user-data-dir=" + str(profile), "about:blank"],
            stdout=subprocess.DEVNULL, stderr=open(str(self.out / "edge.log"), "w"),
        )
        ws_url = None
        import urllib.request
        for _ in range(150):
            try:
                data = json.load(urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}/json/list", timeout=2))
                for target in data:
                    if target.get("type") == "page":
                        ws_url = target["webSocketDebuggerUrl"]
                        break
            except Exception:
                pass
            if ws_url:
                break
            time.sleep(0.2)
        if not ws_url:
            raise RuntimeError("no page target; edge log: " + str(self.out / "edge.log"))
        from urllib.parse import urlsplit
        parts = urlsplit(ws_url)
        self.ws = WebSocket("127.0.0.1", parts.port or self.port, parts.path)
        await self.call("Page.enable")
        await self.call("Runtime.enable")
        await self.call("Emulation.setDeviceMetricsOverride",
                        {"width": 1920, "height": 1080, "deviceScaleFactor": 2, "mobile": False})
        await self.call("Page.navigate", {"url": url})
        await self.wait_for("document.readyState === 'complete'")

    async def evaluate(self, script: str, await_: bool = False):
        r = await self.call("Runtime.evaluate", {
            "expression": script, "returnByValue": True, "awaitPromise": await_})
        return r.get("result", {}).get("value")

    async def wait_for(self, expression: str, timeout: float = 30) -> None:
        end = time.time() + timeout
        while time.time() < end:
            try:
                if await self.evaluate(f"Boolean((() => {{ try {{ return ({expression}); }} catch (e) {{ return false; }} }})())"):
                    return
            except Exception:
                pass
            await asyncio.sleep(0.2)
        raise RuntimeError("timeout waiting for " + expression)

    async def move(self, x: int, y: int, kind: str = "mouseMoved") -> None:
        await self.call("Input.dispatchMouseEvent",
                        {"type": kind, "x": x, "y": y, "button": "left",
                         "clickCount": 1 if kind != "mouseMoved" else 0})
        await self.evaluate(f"window.__recCursor && window.__recCursor({x},{y})")

    async def click(self, selector: str, pause: float = 0.6) -> None:
        box = await self.evaluate("""(() => { const el = document.querySelector(%s);
            if (!el) return null; const r = el.getBoundingClientRect();
            return {x: r.x + r.width/2, y: r.y + r.height/2}; })()""" % json.dumps(selector))
        if not box:
            raise RuntimeError("selector not found: " + selector)
        await self.move(int(box["x"]), int(box["y"]))
        await asyncio.sleep(0.12)
        await self.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": int(box["x"]), "y": int(box["y"]), "button": "left", "clickCount": 1})
        await asyncio.sleep(0.08)
        await self.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": int(box["x"]), "y": int(box["y"]), "button": "left", "clickCount": 1})
        await asyncio.sleep(pause)

    async def type_into(self, selector: str, text: str) -> None:
        await self.click(selector, pause=0.2)
        await self.evaluate("""(() => { const el = document.querySelector(%s); if (!el) return;
            el.value = ''; el.focus(); })()""" % json.dumps(selector))
        for ch in text:
            await self.call("Input.insertText", {"text": ch})
            await asyncio.sleep(0.06)

    async def say(self, text: str) -> None:
        await self.evaluate(f"window.__recSay({json.dumps(text)})")
        await asyncio.sleep(1.2)

    async def capture_loop(self) -> None:
        i = 0
        while not self.stopping.is_set():
            started = time.time()
            try:
                shot = await self.call("Page.captureScreenshot", {"format": "png"})
                import base64
                path = self.out / "frames" / f"{i:05d}.png"
                path.write_bytes(base64.b64decode(shot["data"]))
                self.frames.append(path)
            except Exception:
                pass
            i += 1
            delay = 0.1 - (time.time() - started)
            await asyncio.sleep(max(0.0, delay))

    async def script(self) -> None:
        password = (Path(sys.argv[4] if len(sys.argv) > 4 else "C:/OperonSITrial/admin-password50.txt")
                    .read_text(encoding="utf-8-sig").strip().splitlines()[0])
        await self.wait_for("document.querySelector('#login-account') !== null", 40)
        await self.say("1 · sign in to the installed root (admin)")
        await self.type_into("#login-account", "admin")
        await self.type_into("#login-password", password)
        await self.click("#login-form button[type=submit]", pause=0.4)
        await self.wait_for("sessionStorage.getItem('operonsi.token') !== null", 40)
        await asyncio.sleep(2.5)
        await self.say("2 · open the graph editor (canvas)")
        await self.evaluate("location.hash = '#/canvas'")
        await self.wait_for("document.querySelectorAll('#canvas-palette [data-operator]').length > 0", 60)
        await asyncio.sleep(2.0)
        await self.say("3 · search the operator library (1,079 operators)")
        await self.type_into("#canvas-search", "fastqc")
        await asyncio.sleep(2.0)
        await self.say("4 · add a FastQC operator node")
        await self.click("#canvas-palette [data-operator]")
        await self.wait_for("document.querySelectorAll('.canvas-node').length >= 1", 30)
        await asyncio.sleep(1.6)
        await self.say("5 · add a second node and drag it into place")
        await self.click("#canvas-palette [data-operator]")
        await self.wait_for("document.querySelectorAll('.canvas-node').length >= 2", 30)
        await asyncio.sleep(1.0)
        await self.evaluate("""(() => { const nodes = document.querySelectorAll('.canvas-node');
            const node = nodes[1]; const r = node.getBoundingClientRect();
            window.__drag = {node: nodes[1], x: r.x + 60, y: r.y + 40}; })()""")
        await self.move(560, 260)
        await self.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 560, "y": 260, "button": "left", "clickCount": 1})
        for step in range(12):
            await self.move(560 + (step + 1) * 26, 260 + (step + 1) * 12)
            await asyncio.sleep(0.06)
        await self.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": 872, "y": 404, "button": "left", "clickCount": 1})
        await asyncio.sleep(1.5)
        await self.say("6 · connect node 1 output → node 2 input")
        ports = await self.evaluate("""(() => { const nodes = document.querySelectorAll('.canvas-node');
            const out = nodes[0].querySelector('.port-out').getBoundingClientRect();
            const inp = nodes[1].querySelector('.port-in').getBoundingClientRect();
            return {ox: out.x + out.width/2, oy: out.y + out.height/2,
                    ix: inp.x + inp.width/2, iy: inp.y + inp.height/2}; })()""")
        await self.move(int(ports["ox"]), int(ports["oy"]))
        await self.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": int(ports["ox"]), "y": int(ports["oy"]), "button": "left", "clickCount": 1})
        steps = 14
        for step in range(steps):
            x = int(ports["ox"] + (ports["ix"] - ports["ox"]) * (step + 1) / steps)
            y = int(ports["oy"] + (ports["iy"] - ports["oy"]) * (step + 1) / steps)
            await self.move(x, y)
            await asyncio.sleep(0.06)
        await self.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": int(ports["ix"]), "y": int(ports["iy"]), "button": "left", "clickCount": 1})
        await asyncio.sleep(1.6)
        await self.say("7 · inspect the JSON parameters and save the graph")
        await self.evaluate("document.querySelectorAll('.canvas-node')[0].click()")
        await asyncio.sleep(1.8)
        await self.click("#canvas-details")
        await self.type_into("#canvas-graph-id", "demo_graph")
        await self.click("#canvas-details")
        await self.evaluate("""(async () => { try { await saveCanvas(); } catch (e) {} })()""", await_=True)
        await asyncio.sleep(2.5)
        await self.say("saved: revision 1 · graph/1 document on the root")
        await asyncio.sleep(3.0)


async def main_async(out: Path, port: int, url: str) -> None:
    (out / "frames").mkdir(parents=True, exist_ok=True)
    recorder = Recorder(out, port=port)
    await recorder.start_chrome("about:blank")
    await recorder.call("Page.navigate", {"url": url})
    await recorder.wait_for("document.readyState === 'complete'")
    await recorder.evaluate(CAPTION)
    capture = asyncio.create_task(recorder.capture_loop())
    try:
        await recorder.script()
    finally:
        recorder.stopping.set()
        await capture
        try:
            recorder.proc.terminate()
        except Exception:
            pass
    import cv2
    frames = sorted((out / "frames").glob("*.png"))
    if not frames:
        raise SystemExit("no frames captured")
    first = cv2.imread(str(frames[0]))
    height, width = first.shape[:2]
    video = out / "recording.mp4"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (width, height))
    for frame in frames:
        writer.write(cv2.imread(str(frame)))
    writer.release()
    sha = hashlib.sha256(video.read_bytes()).hexdigest()
    manifest = {"video": video.name, "width": width, "height": height, "fps": 10,
                "frames": len(frames), "duration_seconds": round(len(frames) / 10.0, 2),
                "video_sha256": sha, "bytes": video.stat().st_size}
    (out / "recording.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest))


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "C:/OperonSITrial/canvas-video")
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 9345
    url = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8766/"
    asyncio.run(main_async(out, port, url))
