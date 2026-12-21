"""Assemble a self-contained CPython runtime for the Windows installer.

The setup exe used to require a system Python 3 on PATH.  This script copies
the interpreter, its standard library and the exact third-party packages the
root CLI and Studio need into ``build/python-runtime``; the installer embeds
that directory and the shims run it directly, so a clean Windows machine needs
nothing pre-installed.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

SKIP_LIB = {"site-packages", "test", "idlelib", "tkinter", "lib2to3",
            "ensurepip", "unittest", "turtledemo", "pydoc_data"}
PACKAGES = [
    "fastapi", "starlette", "pydantic", "pydantic_core", "uvicorn", "httpx",
    "httpcore", "h11", "anyio", "idna", "certifi", "click",
    "typing_extensions.py", "typing_inspection", "annotated_types",
    "python_multipart", "annotated_doc", "opentelemetry", "sniffio",
    "cryptography", "cffi", "pycparser", "jsonschema",
    "jsonschema_specifications", "referencing", "rpds", "attrs",
    "packaging", "attr", "yaml", "psutil", "numpy", "pandas", "dateutil", "pytz",
    "tzdata", "six.py", "paramiko", "bcrypt", "nacl", "mcp", "sse_starlette",
    "pydantic_settings", "dotenv", "httpx_sse", "win32", "pywin32_system32",
    "pywin32.pth",
]


def copy_tree(source: Path, target: Path) -> None:
    shutil.copytree(source, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


SNIFFIO_SHIM = """# minimal sniffio-compatible shim bundled with the Operon runtime
import asyncio
import contextvars

class AsyncLibraryNotFoundError(RuntimeError):
    pass

current_async_library_cvar = contextvars.ContextVar("current_async_library", default=None)

def current_async_library():
    value = current_async_library_cvar.get()
    if value:
        return value
    try:
        asyncio.get_running_loop()
        return "asyncio"
    except RuntimeError:
        raise AsyncLibraryNotFoundError("unknown async library, or not in async context")
"""


def build(python_home: Path, out: Path) -> Path:
    if out.is_dir():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for name in ("python.exe", "pythonw.exe", "python312.dll", "python3.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        source = python_home / name
        if source.is_file():
            shutil.copyfile(source, out / name)
    lib = python_home / "Lib"
    target_lib = out / "Lib"
    target_lib.mkdir()
    for item in lib.iterdir():
        if item.name in SKIP_LIB:
            continue
        if item.is_dir():
            copy_tree(item, target_lib / item.name)
        else:
            shutil.copyfile(item, target_lib / item.name)
    copy_tree(python_home / "DLLs", out / "DLLs")
    site = lib / "site-packages"
    target_site = target_lib / "site-packages"
    target_site.mkdir()
    missing = []
    for name in PACKAGES:
        source = site / name
        if not source.exists():
            missing.append(name)
            continue
        if source.is_dir():
            copy_tree(source, target_site / name)
        else:
            shutil.copyfile(source, target_site / name)
    if "sniffio" in missing:
        # anyio only imports sniffio in a sync fallback; vendor the small shim
        # so the bundled runtime never needs the package at run time.
        (target_site / "sniffio.py").write_text(SNIFFIO_SHIM, encoding="utf-8")
    # Native wheels can place bundled shared libraries in a sibling
    # ``<distribution>.libs`` directory (for example numpy.libs and pandas.libs).
    # These directories are part of the installed distribution: omitting them
    # makes the copied extension modules fail to import at first use.
    for libs in sorted(site.glob("*.libs")):
        owner = libs.name.split(".", 1)[0].lower()
        if libs.is_dir() and any(owner == package.split(".")[0].lower() for package in PACKAGES):
            copy_tree(libs, target_site / libs.name)
    for pattern in ("*.pyd", "*.dll"):
        for binary in site.glob(pattern):
            shutil.copyfile(binary, target_site / binary.name)
    print("vendored:", ",".join(sorted(missing)) or "none")
    for dist in site.glob("*.dist-info"):
        top = dist.name.split("-")[0].lower()
        if any(top == p.split(".")[0].lower() for p in PACKAGES):
            copy_tree(dist, target_site / dist.name)
    return out


def verify(runtime: Path) -> None:
    code = ("import fastapi, uvicorn, httpx, pydantic, starlette, click, h11, anyio;"
            "import numpy, pandas, win32api, mcp.server.streamable_http_manager;"
            "print('runtime ok', fastapi.__version__, uvicorn.__version__, numpy.__version__, pandas.__version__)")
    result = subprocess.run([str(runtime / "python.exe"), "-c", code],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"runtime verification failed:\n{result.stdout}\n{result.stderr}")
    print(result.stdout.strip())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-home", default=sys.base_prefix)
    parser.add_argument("--out", default="build/python-runtime")
    args = parser.parse_args()
    runtime = build(Path(args.python_home), Path(args.out))
    verify(runtime)
    size = sum(p.stat().st_size for p in runtime.rglob("*") if p.is_file())
    print(f"{runtime} files={sum(1 for _ in runtime.rglob('*') if _.is_file())} bytes={size}")


if __name__ == "__main__":
    main()
