"""Build Windows Setup with its own runtime and a separate table library wheel."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import portable_tables
from scripts.package_release import attribution_files, check_release

CSC = Path("C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe")
TABLE_WHEEL = "operon_table_library-1.3.0-py3-none-any.whl"


def _require_file(path: Path) -> None:
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"missing or empty build input: {path}")


def _check_table_wheel(wheel: Path) -> None:
    _require_file(wheel)
    content = portable_tables._verified(wheel)
    if set(content) != portable_tables.layout(portable_tables.ALL):
        raise ValueError("the release needs the complete table library")
    info = TABLE_WHEEL.removesuffix("-py3-none-any.whl") + ".dist-info"
    _check_archive(wheel, {f"{info}/{name}" for name in ("METADATA", "WHEEL", "RECORD")})


def build_table_wheel(out_dir: Path) -> Path:
    """Build offline in a clean copy so stale build files cannot enter the wheel."""
    packages = out_dir / "packages"
    if packages.exists():
        raise ValueError(f"expected a fresh output directory: {packages}")
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
        source = shutil.copytree(ROOT / "library/tables", Path(tmp) / "tables",
                                 ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info", "build"))
        dist = Path(tmp).resolve() / "dist"
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--wheel", "--outdir", dist],
                       cwd=source, check=True, timeout=120,
                       env={**os.environ, "OPERON_TABLE_BUILD_ROOT": str(Path(__file__).resolve().parents[1]),
                            "PIP_NO_INDEX": "1"})
        wheel = dist / TABLE_WHEEL
        _check_table_wheel(wheel)
        packages.mkdir()
        wheel.rename(packages / TABLE_WHEEL)
    return packages / TABLE_WHEEL


def check_runtime_tree(runtime: Path) -> None:
    # docs/protocol/README.md excludes installable interpreters.
    for item in runtime.rglob("*"):
        if item.name.lower().endswith(".opslot"):
            raise ValueError(f"unexpected package in runtime: {item}")


def _check_archive(path: Path, required: set[str]) -> None:
    _require_file(path)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if any(name.lower().endswith((".opslot", ".whl")) for name in names):
            raise ValueError(f"unexpected package in archive: {path}")
        if archive.testzip() is not None:
            raise ValueError(f"cannot read all archive members: {path}")
        for member in sorted(required):
            if names.count(member) != 1 or not archive.getinfo(member).file_size:
                raise ValueError(f"missing, empty or duplicate {member} in {path}")


def _compile(staging: Path, source: str, target: Path, *options: str) -> None:
    shutil.copyfile(ROOT / "scripts/windows_setup" / source, staging / source)
    icon = ["/win32icon:operon.ico"] if (staging / "operon.ico").is_file() else []
    command = [str(CSC), "/nologo", "/target:winexe", f"/out:{target.relative_to(staging)}",
               "/r:System.Windows.Forms.dll", "/r:System.Web.Extensions.dll", *icon, *options, source]
    result = subprocess.run(command, cwd=staging, capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"{source} compilation failed: {result.stdout}\n{result.stderr}")
    _require_file(target)


def build(release_zip: Path, out_dir: Path, build: int) -> Path:
    if release_zip.name != f"operon-1.0.0-{build}.zip":
        raise ValueError("expected the release archive for this build")
    studio = release_zip.with_name(release_zip.name.replace("operon-1.0.0-", "studio-1.0.0-"))
    runtime = ROOT / "build/python-runtime"
    desktop = ROOT / "build/desktop/Operon Studio.exe"
    wheel = release_zip.parent / "packages" / TABLE_WHEEL
    _check_archive(release_zip, {"scripts/install_server.py", "operon/capsules/interpreter.py"})
    if check_release(release_zip)["build"] != build:
        raise ValueError("release manifest build mismatch")
    with zipfile.ZipFile(release_zip) as archive:
        expected = attribution_files(ROOT)
        names = set(archive.namelist())
        if not expected.keys() <= names or any(archive.read(name) != data for name, data in expected.items()):
            raise ValueError("release attributions differ from the build source")
    _check_archive(studio, {"index.html", "app.js", "style.css"})
    _check_table_wheel(wheel)
    _require_file(runtime / "python.exe")
    _require_file(desktop)
    _require_file(CSC)
    target = out_dir / f"operon-1.0.0-{build}-windows-x64-setup.exe"
    packages = out_dir / "packages"
    same_dir = out_dir.resolve() == release_zip.parent.resolve()
    if out_dir.is_dir() and any(item.name.lower().endswith((".opslot", ".whl")) for item in out_dir.iterdir()):
        raise ValueError(f"unexpected package in output directory: {out_dir}")
    if target.exists() or (packages.exists() and
                           (not same_dir or {p.name for p in packages.iterdir()} != {TABLE_WHEEL})):
        raise ValueError(f"unexpected existing build output: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    # Keep csc inputs local to Windows even for a checkout on a WSL UNC path.
    with tempfile.TemporaryDirectory() as temp:
        staging = Path(temp)
        bundle = staging / "payload"
        bundle.mkdir()
        for archive in (release_zip, studio):
            shutil.copyfile(archive, bundle / archive.name)
        shutil.copytree(runtime, bundle / "python-runtime")
        check_runtime_tree(bundle / "python-runtime")
        (bundle / "desktop").mkdir()
        shutil.copyfile(desktop, bundle / "desktop" / desktop.name)
        icon = ROOT / "assets/branding/operon.ico"
        if icon.is_file():
            shutil.copyfile(icon, staging / "operon.ico")
        _compile(staging, "Uninstaller.cs", bundle / "Operon-uninstall.exe")
        with zipfile.ZipFile(staging / "payload.zip", "w", zipfile.ZIP_DEFLATED) as payload:
            for item in sorted(bundle.rglob("*")):
                if item.is_file():
                    payload.write(item, item.relative_to(bundle).as_posix())
        _compile(staging, "Setup.cs", staging / target.name, "/resource:payload.zip,payload.zip",
                 "/r:System.Drawing.dll", "/r:System.IO.Compression.FileSystem.dll")
        if not same_dir:
            packages.mkdir()
            shutil.copyfile(wheel, packages / TABLE_WHEEL)
        shutil.copyfile(staging / target.name, target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--build", type=int, required=True)
    parser.add_argument("--out", type=Path, default=Path(".release"))
    args = parser.parse_args()
    try:
        target = build(args.release, args.out, args.build)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        parser.error(str(error))
    print("external package:", args.out / "packages" / TABLE_WHEEL)
    print(target, target.stat().st_size)


if __name__ == "__main__":
    main()
