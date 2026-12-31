"""Drive the Studio v0 shell in a real Edge window and capture screenshots.

The trial host has no Selenium/WebDriver, so this script talks to the Edge
DevTools Protocol directly over a minimal WebSocket client. It launches a visible
browser (so the screen recording captures it), navigates the shell, types into
forms through page JavaScript and saves a PNG per milestone.

Usage::
    python scripts/ui_e2e_cdp.py --base http://127.0.0.1:8765 --out DIR --scenario downloads
"""
from __future__ import annotations

import argparse
import base64
import glob
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path


def find_edge() -> str:
    candidates = sorted(glob.glob(r"C:\Program Files (x86)\Microsoft\Edge\Application\*\msedge.exe"))
    candidates += sorted(glob.glob(r"C:\Program Files\Microsoft\Edge\Application\*\msedge.exe"))
    if not candidates:
        raise SystemExit("Microsoft Edge not found")
    return candidates[-1]


class WebSocket:
    def __init__(self, host: str, port: int, path: str):
        self.sock = socket.create_connection((host, port), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(request.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            response += self.sock.recv(4096)
        if b" 101 " not in response.split(b"\r\n", 1)[0]:
            raise RuntimeError(f"websocket handshake failed: {response[:80]!r}")
        self._buffer = b""
        self._id = 0

    def _recv_exact(self, count: int) -> bytes:
        while len(self._buffer) < count:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("websocket closed")
            self._buffer += chunk
        data, self._buffer = self._buffer[:count], self._buffer[count:]
        return data

    def _read_frame(self) -> str:
        head = self._recv_exact(2)
        opcode = head[0] & 0x0F
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._recv_exact(8))[0]
        payload = self._recv_exact(length)
        if opcode == 8:
            raise ConnectionError("websocket closed by peer")
        return payload.decode("utf-8", "replace")

    def send(self, text: str) -> None:
        data = text.encode()
        length = len(data)
        if length < 126:
            header = struct.pack("BB", 0x81, 0x80 | length)
        elif length < 65536:
            header = struct.pack(">BBH", 0x81, 0x80 | 126, length)
        else:
            header = struct.pack(">BBQ", 0x81, 0x80 | 127, length)
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        self.sock.sendall(header + mask + masked)

    def call(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        self.send(json.dumps({"id": self._id, "method": method, "params": params or {}}))
        while True:
            message = json.loads(self._read_frame())
            if message.get("id") == self._id:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})


class Browser:
    def __init__(self, out: Path, port: int = 9333):
        self.out = out
        self.out.mkdir(parents=True, exist_ok=True)
        self.profile = Path(tempfile.mkdtemp(prefix="operonsi-edge-"))
        self.proc = subprocess.Popen(
            [
                find_edge(),
                f"--remote-debugging-port={port}",
                f"--user-data-dir={self.profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--new-window",
                "about:blank",
            ]
        )
        self.port = port
        self.ws = None
        self._connect()

    def _connect(self) -> None:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=2) as handle:
                    targets = json.load(handle)
                pages = [target for target in targets if target.get("type") == "page"]
                if pages:
                    url = pages[0]["webSocketDebuggerUrl"]
                    host_port = url.split("/")[2]
                    host, port = host_port.rsplit(":", 1)
                    self.ws = WebSocket(host, int(port), "/" + "/".join(url.split("/")[3:]))
                    self.ws.call("Page.enable")
                    self.ws.call("Runtime.enable")
                    return
            except Exception:
                time.sleep(0.5)
        raise SystemExit("could not connect to Edge DevTools")

    def goto(self, url: str) -> None:
        self.ws.call("Page.navigate", {"url": url})
        time.sleep(0.8)

    def evaluate(self, expression: str):
        result = self.ws.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        return result.get("result", {}).get("value")

    def wait_for(self, expression: str, timeout: float = 15.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.evaluate(expression):
                    return
            except Exception:
                pass
            time.sleep(0.3)
        raise RuntimeError(f"timeout waiting for {expression}")

    def fill(self, selector: str, value: str) -> None:
        self.evaluate(
            "(() => { const el = document.querySelector(%s); if (!el) return false;"
            " el.focus(); el.value = %s; el.dispatchEvent(new Event('input', {bubbles:true})); return true; })()"
            % (json.dumps(selector), json.dumps(value))
        )

    def click(self, selector: str) -> None:
        ok = self.evaluate(
            "(() => { const el = document.querySelector(%s); if (!el) return false; el.click(); return true; })()" % json.dumps(selector)
        )
        if not ok:
            raise RuntimeError(f"click: selector not found {selector}")

    def screenshot(self, name: str) -> Path:
        result = self.ws.call("Page.captureScreenshot", {"format": "png"})
        path = self.out / f"{name}.png"
        path.write_bytes(base64.b64decode(result["data"]))
        return path

    def close(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        except Exception:
            pass
        shutil.rmtree(self.profile, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--scenario", default="downloads")
    args = parser.parse_args(argv)
    out = Path(args.out)
    browser = Browser(out)
    try:
        if args.scenario == "downloads":
            browser.goto(f"{args.base}/downloads")
            browser.wait_for("!!document.querySelector('nav a[href$=\"/releases/latest\"]')")
            browser.screenshot("01-downloads")
            browser.goto(f"{args.base}/")
            browser.screenshot("02-studio-home")
        else:
            raise SystemExit(f"unknown scenario {args.scenario}")
    finally:
        browser.close()
    print(json.dumps({"out": str(out), "screenshots": sorted(p.name for p in out.glob('*.png'))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
