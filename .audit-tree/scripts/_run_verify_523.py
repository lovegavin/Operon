import os, subprocess, time
from pathlib import Path

# Operon-verify 5.12.23: start the packaged server without --frontend so the
# FIX-082 resolver is the only thing that finds the bundle.
root = Path(r"D:/Operon Studio/Operon-verify")
py = root / "current" / "runtime" / "python" / "python.exe"
server = root / "current" / "scripts" / "desktop_server.py"
env = dict(os.environ)
env["OPERON_MAMBA"] = r"D:/Operon Studio/Operon/workspace/tmp/bin/micromamba.exe"
env["OPERON_CONDA_CHANNELS"] = "https://conda.anaconda.org/conda-forge,https://conda.anaconda.org/bioconda"
env["PYTHONUTF8"] = "1"
log = open(r"D:/Operon Studio/Operon/workspace/tmp/verify-backend-523.log", "ab", buffering=0)
child = subprocess.Popen(
    [str(py), str(server), "--port", "49612"],
    cwd=str(root / "current"),
    stdin=subprocess.PIPE,
    stdout=log,
    stderr=subprocess.STDOUT,
    env=env,
)
print("child", child.pid, flush=True)
while True:
    time.sleep(30)
