import os, subprocess, time
from pathlib import Path

# OperonSI-verify 5.12.23: start the packaged server without --frontend so the
# FIX-082 resolver is the only thing that finds the bundle.
root = Path(r"D:/OperonSI Studio/OperonSI-verify")
py = root / "current" / "runtime" / "python" / "python.exe"
server = root / "current" / "scripts" / "desktop_server.py"
env = dict(os.environ)
env["OPERONSI_MAMBA"] = r"D:/OperonSI Studio/OperonSI/workspace/tmp/bin/micromamba.exe"
env["OPERONSI_CONDA_CHANNELS"] = "https://conda.anaconda.org/conda-forge,https://conda.anaconda.org/bioconda"
env["PYTHONUTF8"] = "1"
log = open(r"D:/OperonSI Studio/OperonSI/workspace/tmp/verify-backend-523.log", "ab", buffering=0)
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
