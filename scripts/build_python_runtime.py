"""Assemble a self-contained CPython runtime for the Windows installer.

The runtime is a distributable product input. Its third-party contents are
defined by the reviewed, pinned manifest ``windows_analysis_runtime_manifest.json``
beside this script, not by whatever happens to be installed in the build
machine's Python. For every manifest distribution the builder requires an
installed distribution with the same normalized name and exact version, then
copies exactly the files listed in that distribution's ``RECORD`` (excluding
only bytecode). Wheel-native ``.libs`` directories and shared libraries are
therefore copied from their own RECORD entries rather than guessed by name.

The build fails before deleting the output if a pin is absent, ambiguous,
inconsistent, or if a selected RECORD entry is malformed or unexpectedly
missing. After copying, the runtime is verified in isolated mode: it must
use only the copied interpreter and site-packages, expose the exact manifest
versions, and import every declared top-level module (plus the bundled
HTTP/MCP entry points). A clean Windows machine needs nothing pre-installed.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
from email.parser import Parser
from pathlib import Path, PurePosixPath
from typing import Any

HERE = Path(__file__).resolve().parent
MANIFEST_PATH = HERE / "windows_analysis_runtime_manifest.json"
MANIFEST_FORMAT = "operonsi-windows-analysis-runtime/1"
_IMPORT_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

SKIP_LIB = {"site-packages", "test", "idlelib", "tkinter", "lib2to3",
            "ensurepip", "turtledemo", "pydoc_data"}


class RuntimeBuildError(RuntimeError):
    """The pinned runtime cannot be assembled without guessing."""


def copy_tree(source: Path, target: Path) -> None:
    shutil.copytree(source, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


SNIFFIO_SHIM = """# minimal sniffio-compatible shim bundled with the OperonSI runtime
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


def canonical_name(name: str) -> str:
    """Return the PEP 503 normalized project name used for pin matching."""
    return re.sub(r"[-_.]+", "-", name).lower()


def load_manifest(path: Path = MANIFEST_PATH) -> list[dict[str, Any]]:
    """Load and validate the pinned runtime manifest before doing any work."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeBuildError(f"cannot read runtime manifest {path}: {error}") from error
    if not isinstance(document, dict) or document.get("format") != MANIFEST_FORMAT:
        raise RuntimeBuildError(f"{path}: expected format {MANIFEST_FORMAT!r}")
    distributions = document.get("distributions")
    if not isinstance(distributions, list) or not distributions:
        raise RuntimeBuildError(f"{path}: distributions must be a non-empty list")
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(distributions):
        where = f"{path}: distributions[{index}]"
        if not isinstance(item, dict):
            raise RuntimeBuildError(f"{where}: expected an object")
        name = item.get("name")
        version = item.get("version")
        imports = item.get("imports")
        if not isinstance(name, str) or not name.strip():
            raise RuntimeBuildError(f"{where}: invalid distribution name")
        if not isinstance(version, str) or not version or version.strip() != version:
            raise RuntimeBuildError(f"{where}: invalid pinned version for {name}")
        if (not isinstance(imports, list) or not imports
                or any(not isinstance(module, str)
                       or not _IMPORT_NAME.fullmatch(module) for module in imports)):
            raise RuntimeBuildError(f"{where}: invalid imports for {name}")
        key = canonical_name(name)
        if key in seen:
            raise RuntimeBuildError(f"{where}: duplicate distribution pin {name}")
        seen.add(key)
        entries.append({"name": name, "version": version,
                        "imports": list(dict.fromkeys(imports))})
    return entries


def _dist_identity(info: Path) -> tuple[str | None, str | None]:
    metadata_file = info / "METADATA"
    if not metadata_file.is_file():
        return None, None
    try:
        metadata = Parser().parsestr(metadata_file.read_text(encoding="utf-8"),
                                     headersonly=True)
    except (OSError, UnicodeDecodeError):
        return None, None
    return metadata.get("Name"), metadata.get("Version")


def _installed_distributions(site: Path) -> dict[str, list[tuple[Path, str | None]]]:
    installed: dict[str, list[tuple[Path, str | None]]] = {}
    for info in sorted(site.glob("*.dist-info")):
        if not info.is_dir():
            continue
        name, version = _dist_identity(info)
        if name:
            installed.setdefault(canonical_name(name), []).append((info, version))
    return installed


def _select_distributions(
    site: Path, entries: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], Path]]:
    installed = _installed_distributions(site)
    errors: list[str] = []
    selected: list[tuple[dict[str, Any], Path]] = []
    for entry in entries:
        name = entry["name"]
        expected = entry["version"]
        matches = installed.get(canonical_name(name), [])
        if not matches:
            errors.append(f"missing distribution {name}=={expected}")
        elif len(matches) > 1:
            errors.append(f"ambiguous distribution {name}: "
                          + ", ".join(str(info) for info, _ in matches))
        else:
            info, actual = matches[0]
            if actual != expected:
                errors.append(f"version mismatch for {name}: "
                              f"manifest {expected}, installed {actual}")
            else:
                selected.append((entry, info))
    if errors:
        raise RuntimeBuildError(
            "Windows runtime manifest does not match the build source; "
            "refusing to guess or substitute packages:\n  "
            + "\n  ".join(errors)
        )
    return selected


def _record_parts(raw: str) -> tuple[str, ...] | None:
    """Return safe, relative POSIX path parts from a RECORD row."""
    if not raw:
        return None
    normalized = raw.replace("\\", "/")
    pure = PurePosixPath(normalized)
    parts = pure.parts
    if (pure.is_absolute() or not parts
            or any(part in ("", ".", "..") for part in parts)
            or re.match(r"^[A-Za-z]:", parts[0])):
        return None
    return parts


def _plan_record_files(
    site: Path, info: Path, name: str
) -> tuple[list[tuple[Path, tuple[str, ...]]], int, int]:
    """Read RECORD and resolve every source file without changing the output."""
    record = info / "RECORD"
    if not record.is_file():
        raise RuntimeBuildError(f"{name}: selected distribution has no RECORD: {record}")
    files: list[tuple[Path, tuple[str, ...]]] = []
    outside = bytecode = 0
    try:
        handle = record.open("r", encoding="utf-8", newline="")
    except OSError as error:
        raise RuntimeBuildError(f"{name}: cannot read {record}: {error}") from error
    with handle:
        try:
            rows = list(csv.reader(handle))
        except (OSError, UnicodeDecodeError, csv.Error) as error:
            raise RuntimeBuildError(f"{name}: cannot parse {record}: {error}") from error
    for line_number, row in enumerate(rows, start=1):
        if not row:
            continue
        parts = _record_parts(row[0])
        if parts is None:
            outside += 1
            continue
        if "__pycache__" in parts or parts[-1].endswith((".pyc", ".pyo")):
            bytecode += 1
            continue
        source = site.joinpath(*parts)
        if source.is_dir():
            continue
        if not source.is_file():
            raise RuntimeBuildError(
                f"{name}: RECORD line {line_number} names a missing file: {source}"
            )
        files.append((source, parts))
    if not files:
        raise RuntimeBuildError(f"{name}: RECORD contained no installable files")
    return files, outside, bytecode


def _copy_record_files(
    target_site: Path, files: list[tuple[Path, tuple[str, ...]]]
) -> int:
    for source, parts in files:
        target = target_site.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return len(files)


def build(python_home: Path, out: Path,
          manifest_path: Path | None = None) -> Path:
    """Build from an explicit pin set; never fall back to installed names."""
    manifest_path = Path(manifest_path) if manifest_path is not None else MANIFEST_PATH
    entries = load_manifest(manifest_path)
    site = python_home / "Lib" / "site-packages"
    if not site.is_dir():
        raise RuntimeBuildError(f"build source has no site-packages: {site}")
    # Validate every pin, RECORD row and source file before deleting a previous
    # runtime. Nothing below this preflight runs until the build is known viable.
    selected = _select_distributions(site, entries)
    lib = python_home / "Lib"
    if not lib.is_dir():
        raise RuntimeBuildError(f"build source has no stdlib directory: {lib}")
    if not (python_home / "DLLs").is_dir():
        raise RuntimeBuildError(f"build source has no DLLs directory: {python_home / 'DLLs'}")
    plans: list[tuple[dict[str, Any], list[tuple[Path, tuple[str, ...]]]]] = []
    outside = bytecode = 0
    seen_targets: dict[str, str] = {}
    collisions: list[str] = []
    for entry, info in selected:
        files, skipped_outside, skipped_bytecode = _plan_record_files(site, info, entry["name"])
        for _source, parts in files:
            key = "/".join(parts).casefold()
            if key in seen_targets:
                collisions.append(f"{'/'.join(parts)} ({entry['name']} and {seen_targets[key]})")
            seen_targets[key] = entry["name"]
        plans.append((entry, files))
        outside += skipped_outside
        bytecode += skipped_bytecode
    if collisions:
        raise RuntimeBuildError(
            "selected distributions write the same runtime path:\n  " + "\n  ".join(collisions)
        )

    if out.is_dir():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for name in ("python.exe", "pythonw.exe", "python312.dll", "python3.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        source = python_home / name
        if source.is_file():
            shutil.copyfile(source, out / name)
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
    target_site = target_lib / "site-packages"
    target_site.mkdir()

    copied = 0
    for _entry, files in plans:
        copied += _copy_record_files(target_site, files)

    if not (target_site / "sniffio.py").exists():
        # anyio only imports sniffio in a sync fallback; vendor the small shim
        # so the bundled runtime never needs the package at run time.
        (target_site / "sniffio.py").write_text(SNIFFIO_SHIM, encoding="utf-8")

    print(f"vendored {len(selected)} pinned distributions, {copied} RECORD files; "
          f"skipped {outside} paths outside site-packages and "
          f"{bytecode} bytecode entries")
    return out


VERIFY_CODE = r"""
import importlib
import importlib.metadata as metadata
import json
import pathlib
import re
import sys
import sysconfig

runtime = pathlib.Path(sys.prefix).resolve()
failures = []
if pathlib.Path(sys.executable).resolve().parent != runtime:
    failures.append("sys.executable is not the bundled interpreter")
if pathlib.Path(sys.base_prefix).resolve() != runtime:
    failures.append("sys.base_prefix is not the bundled runtime")
for raw in sys.path:
    if not raw:
        continue
    resolved = pathlib.Path(raw).resolve()
    if not resolved.is_relative_to(runtime):
        failures.append("non-bundled sys.path entry: " + raw)
site_packages = pathlib.Path(sysconfig.get_path("purelib")).resolve()
if not site_packages.is_relative_to(runtime) or not site_packages.is_dir():
    failures.append("site-packages is not inside the bundled runtime: " + str(site_packages))
if failures:
    sys.stderr.write("runtime verification failed:\n" + "\n".join(failures) + "\n")
    raise SystemExit(1)

entries = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))["distributions"]
def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()

installed = {}
for distribution in metadata.distributions():
    try:
        name = distribution.metadata.get("Name")
    except Exception:
        name = None
    if name:
        installed.setdefault(canonical(name), []).append(distribution.version)
for entry in entries:
    hits = installed.get(canonical(entry["name"]), [])
    if len(hits) != 1:
        failures.append(entry["name"] + ": expected one installed distribution, got " + repr(hits))
    elif hits[0] != entry["version"]:
        failures.append(entry["name"] + ": expected " + entry["version"] + ", got " + hits[0])

import_count = 0
for entry in entries:
    for name in entry["imports"]:
        import_count += 1
        try:
            importlib.import_module(name)
        except Exception as error:
            failures.append(name + " (" + entry["name"] + "): " + type(error).__name__ + ": " + str(error))
for module_name in (
    "fastapi", "uvicorn", "httpx", "pydantic", "starlette", "click", "h11",
    "anyio", "mcp.server.streamable_http_manager", "sniffio", "six", "win32api",
):
    try:
        importlib.import_module(module_name)
    except Exception as error:
        failures.append(module_name + ": " + type(error).__name__ + ": " + str(error))
if failures:
    sys.stderr.write("runtime verification failed:\n" + "\n".join(failures) + "\n")
    raise SystemExit(1)
import numpy, pandas, fastapi, uvicorn
print("runtime ok", len(entries), "pinned distributions,", import_count,
      "import roots;", "python", sys.version.split()[0],
      "numpy", numpy.__version__, "pandas", pandas.__version__,
      "fastapi", fastapi.__version__, "uvicorn", uvicorn.__version__)
"""


def verify(runtime: Path, manifest_path: Path | None = None) -> None:
    manifest_path = Path(manifest_path) if manifest_path is not None else MANIFEST_PATH
    load_manifest(manifest_path)  # never verify against a malformed pin document
    result = subprocess.run(
        [str(runtime / "python.exe"), "-I", "-B", "-c", VERIFY_CODE,
         str(manifest_path.resolve())],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise SystemExit(f"runtime verification failed:\n{result.stdout}\n{result.stderr}")
    print(result.stdout.strip())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-home", default=sys.base_prefix)
    parser.add_argument("--out", default="build/python-runtime")
    parser.add_argument("--manifest", default=str(MANIFEST_PATH))
    args = parser.parse_args()
    manifest_path = Path(args.manifest)
    runtime = build(Path(args.python_home), Path(args.out), manifest_path)
    verify(runtime, manifest_path)
    size = sum(p.stat().st_size for p in runtime.rglob("*") if p.is_file())
    print(f"{runtime} files={sum(1 for _ in runtime.rglob('*') if _.is_file())} bytes={size}")


if __name__ == "__main__":
    main()
