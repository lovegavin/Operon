"""Build an offline per-user installer from an already verified Windows portable ZIP."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from operonsi.version import PRODUCT, release_stamp

SOURCE = ROOT / "scripts/windows_setup"
ICON = ROOT / "assets/branding/operonsi.ico"
CSC = "Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
LAUNCHER = "OperonSI Studio.exe"
STAMP = "python/Lib/site-packages/operonsi/__build__.py"
INVENTORY = "python/operonsi-payload.sha256"
REQUIRED = {"LICENSE", "NOTICE", "operonsi.cmd", "studio.cmd", "service.cmd",
            "uninstall.cmd", "python/python.exe", STAMP, INVENTORY,
            "python/Lib/site-packages/operonsi/root_removal.py",
            "python/Lib/site-packages/operonsi/removal_payload.py",
            "python/Lib/site-packages/operonsi/removal_cleanup.py",
            "python/Lib/site-packages/operonsi/removal_drain.py",
            "python/Lib/site-packages/operonsi/removal_notices.py",
            "python/Lib/site-packages/operonsi/removal_finish.py",
            "python/Lib/site-packages/operonsi/removal_windows.py"}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect(bundle, build):
    names = []
    seen = set()
    for item in bundle.infolist():
        if not item.filename.startswith("OperonSI/"):
            raise ValueError("expected an OperonSI portable ZIP")
        name = item.filename.removeprefix("OperonSI/")
        parts = name.split("/")
        if (not re.fullmatch(r"[a-zA-Z0-9./_+@ ()-]+", name)
                or any(not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                       for part in parts)
                or name.lower().endswith(".whl") or name.lower() in seen or len(name) > 180
                or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                or (name not in REQUIRED and parts[0] not in {"python", "THIRD_PARTY_NOTICES"})):
            raise ValueError("unexpected installer file: " + name)
        names.append(name)
        seen.add(name.lower())
    if not REQUIRED.issubset(names) or bundle.read("OperonSI/" + STAMP) != f"BUILD = {build}\n".encode():
        raise ValueError("portable executable or build identity missing")
    if (not re.fullmatch(rb"[0-9a-f]{64}\r?\n", bundle.read("OperonSI/" + INVENTORY))
            or bundle.read("OperonSI/uninstall.cmd") != (ROOT / "scripts/uninstall.cmd").read_bytes()):
        raise ValueError("portable removal inventory or launcher mismatch")
    metadata = [n for n in names if re.fullmatch(r"python/Lib/site-packages/operonsi_studio-[^/]+\.dist-info/METADATA", n)]
    if (len(metadata) != 1 or f"Version: {PRODUCT}".encode() not in
            bundle.read("OperonSI/" + metadata[0]).split(b"\n\n", 1)[0].splitlines()):
        raise ValueError("portable product version mismatch")
    for attr in ("LICENSE", "NOTICE"):
        if bundle.read("OperonSI/" + attr) != (ROOT / attr).read_bytes():
            raise ValueError("unexpected attribution file: " + attr)
    return names


def compile_launcher(folder):
    # The same build works on Windows and in WSL, with a Windows-local compiler cwd.
    compiler = Path("C:/" if os.name == "nt" else "/mnt/c") / CSC
    env = dict(os.environ, TEMP=str(folder), TMP=str(folder))
    if os.name != "nt":
        if not folder.as_posix().startswith("/mnt/"):
            raise ValueError("use a Windows-local output folder for csc")
        env["WSLENV"] = "TEMP/p:TMP/p"
    shutil.copyfile(SOURCE / "StudioLauncher.cs", folder / "StudioLauncher.cs")
    shutil.copyfile(ICON, folder / "operonsi.ico")
    subprocess.run([str(compiler), "/nologo", "/platform:x64", "/target:winexe", "/optimize+",
                    "/codepage:65001", "/win32icon:operonsi.ico", "/out:" + LAUNCHER,
                    "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                    "StudioLauncher.cs"],
                   env=env, cwd=folder, check=True, timeout=90)


def build(portable, digest, build_id, output, makensis):
    if build_id <= 0 or sha(portable) != digest:
        raise ValueError("unexpected build number or portable digest")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as native, tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        native = Path(native)
        with zipfile.ZipFile(portable) as archive:
            names = inspect(archive, build_id)
            archive.extractall(staging, members=["OperonSI/" + name for name in names])
        compile_launcher(native)
        shutil.copyfile(native / LAUNCHER, staging / "OperonSI" / LAUNCHER)
        shutil.copyfile(ICON, staging / "operonsi.ico")
        shutil.copyfile(SOURCE / "StudioSetup.nsi", staging / "StudioSetup.nsi")
        flag = "/" if os.name == "nt" else "-"
        subprocess.run([makensis, flag + "V2", flag + "WX", flag + "DVERSION=" + PRODUCT, "StudioSetup.nsi"],
                       cwd=staging, check=True, timeout=300)
        with (staging / f"operonsi-{PRODUCT}-setup-windows-x86_64.exe").open("rb") as src, output.open("xb") as dest:
            shutil.copyfileobj(src, dest)
        return {"name": output.name, "sha256": sha(output), "bytes": output.stat().st_size,
                "build": build_id, "portable_sha256": digest, "portable_files": len(names),
                "launcher_sha256": sha(native / LAUNCHER)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--build", default=release_stamp(), type=int)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--makensis", default="makensis")
    args = parser.parse_args()
    print(json.dumps(build(args.portable, args.sha256, args.build, args.out.resolve(), args.makensis)))


if __name__ == "__main__":
    main()
