"""Build an offline per-user installer from an already verified Windows portable ZIP."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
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

from operon.version import PRODUCT, release_stamp

SOURCE = ROOT / "scripts/windows_setup"
ICON = ROOT / "assets/branding/operon.ico"
CSC = "Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
LAUNCHER = "Operon Studio.exe"
STAMP = "python/Lib/site-packages/operon/__build__.py"
REQUIRED = {"LICENSE", "NOTICE", "operon.cmd", "studio.cmd",
            "python/python.exe", STAMP}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect(bundle, build):
    names = []
    seen = set()
    for item in bundle.infolist():
        if not item.filename.startswith("Operon/"):
            raise ValueError("expected an Operon portable ZIP")
        name = item.filename.removeprefix("Operon/")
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
    if not REQUIRED.issubset(names) or bundle.read("Operon/" + STAMP) != f"BUILD = {build}\n".encode():
        raise ValueError("portable executable or build identity missing")
    metadata = [n for n in names if re.fullmatch(r"python/Lib/site-packages/operon_studio-[^/]+\.dist-info/METADATA", n)]
    if (len(metadata) != 1 or f"Version: {PRODUCT}".encode() not in
            bundle.read("Operon/" + metadata[0]).split(b"\n\n", 1)[0].splitlines()):
        raise ValueError("portable product version mismatch")
    for attr in ("LICENSE", "NOTICE"):
        if bundle.read("Operon/" + attr) != (ROOT / attr).read_bytes():
            raise ValueError("unexpected attribution file: " + attr)
    return names


def instructions(names):
    # Every entry comes from the checked archive or the fixed launcher name.
    # Never enumerate the user's disk to decide what to delete.
    dirs = sorted({str(parent).replace("/", "\\") for name in names
                   for parent in PurePosixPath(name).parents if parent.parts})
    yield "!macro CheckFolders"
    for folder in dirs:
        yield f'  Push "$INSTDIR\\{folder}"'
        yield "  Call un.CheckFolder"
    yield "!macroend"
    yield "!macro RemoveFiles"
    for name in sorted(names):
        yield f'  Delete "$INSTDIR\\{PureWindowsPath(name)}"'
    yield "  IfErrors failed"
    # A folder containing a user's files must remain after uninstall.
    for folder in reversed(dirs):
        yield f'  RMDir "$INSTDIR\\{folder}"'
    yield "  ClearErrors"
    yield "!macroend"


def compile_launcher(folder):
    # The same build works on Windows and in WSL, with a Windows-local compiler cwd.
    compiler = Path("C:/" if os.name == "nt" else "/mnt/c") / CSC
    env = dict(os.environ, TEMP=str(folder), TMP=str(folder))
    if os.name != "nt":
        if not folder.as_posix().startswith("/mnt/"):
            raise ValueError("use a Windows-local output folder for csc")
        env["WSLENV"] = "TEMP/p:TMP/p"
    shutil.copyfile(SOURCE / "StudioLauncher.cs", folder / "StudioLauncher.cs")
    shutil.copyfile(ICON, folder / "operon.ico")
    subprocess.run([str(compiler), "/nologo", "/platform:x64", "/target:winexe", "/optimize+",
                    "/codepage:65001", "/win32icon:operon.ico", "/out:" + LAUNCHER,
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
            archive.extractall(staging, members=["Operon/" + name for name in names])
        compile_launcher(native)
        shutil.copyfile(native / LAUNCHER, staging / "Operon" / LAUNCHER)
        shutil.copyfile(ICON, staging / "operon.ico")
        shutil.copyfile(SOURCE / "StudioSetup.nsi", staging / "StudioSetup.nsi")
        (staging / "payload.nsh").write_text("\n".join(instructions(names + [LAUNCHER])) + "\n",
                                             encoding="utf-8-sig")
        flag = "/" if os.name == "nt" else "-"
        subprocess.run([makensis, flag + "V2", flag + "WX", flag + "DVERSION=" + PRODUCT, "StudioSetup.nsi"],
                       cwd=staging, check=True, timeout=300)
        with (staging / f"operon-{PRODUCT}-setup-windows-x86_64.exe").open("rb") as src, output.open("xb") as dest:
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
