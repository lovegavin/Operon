"""Build the standalone Windows certificate confirmation dialog."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


SOURCE = Path(__file__).resolve().parent
NAME = "OperonSI-Trust.exe"


def build(out: Path) -> Path:
    if os.name != "nt":
        raise OSError("Build on Windows with the .NET Framework compiler")
    destination = out.resolve() / NAME
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)
        for name in ("TrustGuide.cs", "TrustGuide.manifest"):
            shutil.copyfile(SOURCE / name, stage / name)
        subprocess.run([str(compiler), "/nologo", "/platform:x64", "/target:winexe", "/optimize+",
                        "/codepage:65001", "/win32manifest:TrustGuide.manifest", "/out:" + NAME,
                        "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "TrustGuide.cs"],
                       cwd=stage, env=dict(os.environ, TEMP=tmp, TMP=tmp), check=True, timeout=60)
        (stage / NAME).rename(destination)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    print(build(parser.parse_args().out))
