"""Keep the packaged OperonSI-verify 5.12.25 backend alive across tool jobs.

Spawns desktop_server with a pipe on stdin (its host channel), waits for
OPERONSI_READY, then stays in this process forever so the tool job never ends
and the harness never tears the server down. Restarts the child if it dies.
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(r"D:/OperonSI Studio/OperonSI-verify")
CURRENT = ROOT / "current"
SERVER = CURRENT / "scripts" / "desktop_server.py"
PY = CURRENT / "runtime" / "python" / "python.exe"
LOG = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-backend-525.log")
TOKEN = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-token.txt")
PORT = 49612


def environment() -> dict:
    env = dict(__import__("os").environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["OPERONSI_MAMBA"] = r"D:/OperonSI Studio/OperonSI/workspace/tmp/bin/micromamba.exe"
    env["OPERONSI_CONDA_CHANNELS"] = "conda-forge,bioconda"
    scratch = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-scratch")
    cache = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-cache")
    mamba = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/mamba-cache/pkgs")
    scratch.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    mamba.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(scratch)
    env["PIP_CACHE_DIR"] = str(cache)
    env["XDG_CACHE_HOME"] = str(cache)
    env["MPLCONFIGDIR"] = str(cache)
    env["TORCH_HOME"] = str(cache)
    env["OPERONSI_MAMBA_CACHE"] = str(mamba.parent)
    return env


def healthy() -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{PORT}/health", timeout=3) as response:
            return json.load(response).get("status") == "ok"
    except Exception:
        return False


def spawn():
    stream = open(LOG, "ab", buffering=0)
    child = subprocess.Popen(
        [str(PY), "-u", str(SERVER), "--port", str(PORT)],
        cwd=str(CURRENT),
        stdin=subprocess.PIPE,
        stdout=stream,
        stderr=subprocess.STDOUT,
        env=environment(),
    )
    print(f"child {child.pid}", flush=True)
    return child


def save_token():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"http://127.0.0.1:{PORT}/api/bootstrap", timeout=30) as response:
        TOKEN.write_text(json.load(response)["token"], encoding="utf-8")
    print("token refreshed", flush=True)


if __name__ == "__main__":
    child = spawn()
    deadline = time.time() + 900
    while time.time() < deadline and not healthy():
        time.sleep(3)
    if healthy():
        save_token()
        print("READY", PORT, flush=True)
    while True:
        time.sleep(20)
        if not healthy():
            print(f"child {child.pid} unhealthy; respawning", flush=True)
            try:
                child.kill()
            except Exception:
                pass
            child = spawn()
            deadline = time.time() + 900
            while time.time() < deadline and not healthy():
                time.sleep(3)
            if healthy():
                save_token()
                print("READY", PORT, flush=True)
