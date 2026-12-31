"""Debug: start OperonSI-verify 5.12.25 backend with faulthandler dumps and confirm readiness.

The desktop server treats stdin EOF as a shutdown request, so the parent keeps a
pipe open for the lifetime of the child (the harness job is the host).
"""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(r"D:/OperonSI Studio/OperonSI-verify")
PORT = 49612
CHILD = ROOT / "current"
PY = ROOT / "current" / "runtime" / "python" / "python.exe"
SERVER = ROOT / "current" / "scripts" / "desktop_server.py"
LOG = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-backend-525.log")

env = dict(os.environ)
env["OPERONSI_MAMBA"] = r"D:/OperonSI Studio/OperonSI/workspace/tmp/bin/micromamba.exe"
env["OPERONSI_CONDA_CHANNELS"] = "https://conda.anaconda.org/conda-forge,https://conda.anaconda.org/bioconda"
env["PYTHONUTF8"] = "1"
SCRATCH = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-scratch")
SCRATCH.mkdir(parents=True, exist_ok=True)
env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(SCRATCH)
CACHE = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-cache")
CACHE.mkdir(parents=True, exist_ok=True)
env["PIP_CACHE_DIR"] = str(CACHE / "pip")
env["XDG_CACHE_HOME"] = str(CACHE)
env["MPLCONFIGDIR"] = str(CACHE / "matplotlib")
env["TORCH_HOME"] = str(CACHE / "torch")
MAMBA = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/mamba-cache")
(MAMBA / "pkgs").mkdir(parents=True, exist_ok=True)
env["OPERONSI_MAMBA_CACHE"] = str(MAMBA)


DUMP = Path(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-dbg-525.log")
CODE = (
    "import faulthandler, runpy, sys\n"
    "f = open(r'%s', 'a', buffering=1)\n"
    "faulthandler.dump_traceback_later(60, repeat=True, file=f)\n"
    "sys.argv = ['desktop_server.py', '--port', '49612']\n"
    "runpy.run_path(r'%s', run_name='__main__')\n"
) % (DUMP, SERVER)
stream = open(LOG, "wb", buffering=0)
proc = subprocess.Popen([str(PY), "-u", "-c", CODE], cwd=str(CHILD), stdin=subprocess.PIPE,
                        stdout=stream, stderr=subprocess.STDOUT, env=env)
print("child", proc.pid, flush=True)


def probe():
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=1):
            return True
    except OSError:
        return False


deadline = time.monotonic() + 240
while time.monotonic() < deadline:
    if proc.poll() is not None:
        print("child exited", proc.returncode, flush=True)
        break
    if probe():
        print("READY", PORT, flush=True)
        break
    time.sleep(2)
else:
    print("TIMEOUT waiting for", PORT, flush=True)

print(LOG.read_text(encoding="utf-8", errors="replace")[-4000:], flush=True)
while proc.poll() is None:
    time.sleep(30)
print("child exited", proc.returncode, flush=True)
