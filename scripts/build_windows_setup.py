"""Build the Operon Windows setup executable.

The setup exe embeds one release ZIP as a resource and, when run, extracts it
to a temporary directory and delegates to ``scripts/install_server.py``.  The
GUI self-elevates; ``--silent --install-root PATH`` runs without a window (used
by the release smoke tests).
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import struct
import subprocess
import zipfile
from pathlib import Path

CSC = Path("C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe")


def build(release_zip: Path, out_dir: Path, build: int) -> Path:
    here = Path(__file__).resolve().parent / "windows_setup"
    staging = out_dir / f".setup-stage-{build}"
    if staging.is_dir():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    bundle = staging / "payload"
    bundle.mkdir()
    shutil.copyfile(release_zip, bundle / release_zip.name)
    studio = release_zip.with_name(release_zip.name.replace("operon-1.0.0-", "studio-1.0.0-"))
    if studio.is_file():
        shutil.copyfile(studio, bundle / studio.name)
    runtime = here.parent.parent / "build" / "python-runtime"
    if runtime.is_dir() and (runtime / "python.exe").is_file():
        shutil.copytree(runtime, bundle / "python-runtime")
    docs = here.parent.parent / "docs" / "user"
    for name in ("TRIAL-GUIDE-1.0.0.md", "QUICKSTART-ZH-1.0.0.md"):
        guide = docs / name
        if guide.is_file():
            (bundle / "docs" / "user").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(guide, bundle / "docs" / "user" / guide.name)
    desktop = here.parent.parent / "build" / "desktop" / "Operon Studio.exe"
    if desktop.is_file():
        (bundle / "desktop").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(desktop, bundle / "desktop" / "Operon Studio.exe")
    else:
        print("warning: build/desktop/Operon Studio.exe is missing; the setup "
              "will install without the desktop launcher", flush=True)
    icon = here.parent.parent / "assets" / "branding" / "operon.ico"
    staged_icon = staging / "operon.ico"
    if icon.is_file():
        shutil.copyfile(icon, staged_icon)
    source_cs = here / "Uninstaller.cs"
    uninstaller_out = bundle / "Operon-uninstall.exe"
    if sys.platform == "win32":
        compile_target = uninstaller_out
        compile_source = source_cs
    else:
        compile_source = Path("D:/opuninst-source-Uninstaller.cs")
        shutil.copyfile(source_cs, compile_source)
        compile_target = Path("D:/opuninst-target.exe")
    uninstaller_icon = ["/win32icon:" + str(staged_icon).replace("/", "\\")] if staged_icon.is_file() else []
    compiled = subprocess.run([
        str(CSC), "/nologo", "/target:winexe",
        "/out:" + str(compile_target).replace("/", "\\"),
        "/r:System.Windows.Forms.dll",
        *uninstaller_icon,
        str(compile_source).replace("/", "\\"),
    ], capture_output=True, text=True)
    if compiled.returncode != 0:
        raise SystemExit("uninstaller build failed: " + compiled.stdout + compiled.stderr)
    if sys.platform != "win32":
        shutil.copyfile(compile_target, uninstaller_out)
    payload = staging / "payload.zip"
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(bundle.rglob("*")):
            if item.is_file():
                archive.write(item, item.relative_to(bundle).as_posix())
    shutil.rmtree(bundle)
    shutil.copyfile(here / "Setup.cs", staging / "Setup.cs")
    target = out_dir / f"operon-1.0.0-{build}-windows-x64-setup.exe"
    # csc.exe is a Windows binary; WSL paths (\\wsl.localhost\...) are not
    # readable by it.  Stage on a Windows-visible drive when running on Linux.
    if sys.platform == "win32":
        stage_for_csc, out_for_csc = staging, target
    else:
        stage_for_csc = Path(f"D:/opsetup-stage-{build}")
        if stage_for_csc.exists():
            shutil.rmtree(stage_for_csc)
        shutil.copytree(staging, stage_for_csc)
        out_for_csc = Path(f"D:/opsetup-target-{build}.exe")
    def win_path(path):
        return str(path).replace("/", "\\")
    setup_icon = ["/win32icon:" + win_path(stage_for_csc / "operon.ico")] if (stage_for_csc / "operon.ico").is_file() else []
    command = [
        str(CSC), "/nologo", "/target:winexe",
        f"/out:{win_path(out_for_csc)}",
        *setup_icon,
        f"/resource:{win_path(stage_for_csc / 'payload.zip')},payload.zip",
        "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
        "/r:System.IO.Compression.FileSystem.dll",
        win_path(stage_for_csc / "Setup.cs"),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"csc failed: {result.stdout}\n{result.stderr}")
    if sys.platform != "win32":
        shutil.copyfile(out_for_csc, target)
        shutil.rmtree(stage_for_csc, ignore_errors=True)
    while staging.exists():
        try:
            shutil.rmtree(staging)
            break
        except OSError:
            import time
            time.sleep(0.2)
    return target


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", required=True)
    parser.add_argument("--build", type=int, required=True)
    parser.add_argument("--out", default=".release")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    target = build(Path(args.release), out, args.build)
    source_dir = Path(args.release).resolve().parent
    packages = out / "packages"
    if packages.is_dir():
        shutil.rmtree(packages)
    packages.mkdir(parents=True)
    packaged = []
    wheel = source_dir / "operon_library-operon-seed-1.0.0-py3-none-any.whl"
    if wheel.is_file():
        shutil.copyfile(wheel, packages / wheel.name)
        packaged.append(wheel.name)
    else:
        print("warning: no operator library wheel in release directory", flush=True)
    for slot_package in sorted(source_dir.glob("*.opslot")):
        shutil.copyfile(slot_package, packages / slot_package.name)
        packaged.append(slot_package.name)
    if not any(item.endswith(".opslot") for item in packaged):
        print("warning: no slot package (.opslot); run scripts/build_reference_slot.py", flush=True)
    print("external packages:", packages)
    for name in packaged:
        print(" ", packages / name)
    print(target, target.stat().st_size)


if __name__ == "__main__":
    main()
