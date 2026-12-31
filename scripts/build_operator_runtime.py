"""Prepare the separate operator asset from two pinned standalone CPython distributions."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tarfile
import zipfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi.operator_runtime_asset import FILENAME, SHA256, SIZE


# Upstream install_only distributions. No files from Studio, PATH or site-packages.
INPUTS = {
    "linux": "bcf13b51a5db1de95ae4e72498c0d46f14dd79a7fee55b58cb7f4166687b9093",
    "windows": "f9dad5bbd14035202bf9598e2032ac15d3036b6ab3e1acaaa13d3f9986168b82",
}


def runtime_declaration():
    """The reviewed operators use the standard library of this asset only."""
    asset = "cpython_3_12_16_x86_64"
    return {"python_runtime": {"version": "3.12.16", "asset": asset},
            "environment": [asset],
            "assets": [{"id": asset, "kind": "file", "required": True, "mount": FILENAME,
                        "selector": {"sha256": SHA256, "min_bytes": SIZE, "max_bytes": SIZE}}]}


def publish(source, out):
    """Publish the pinned asset separately from the root and the operator wheels."""
    with source.open("rb") as stream:
        data = stream.read(SIZE + 1)
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Expected the independently built operator runtime asset")
    target = out / FILENAME
    with target.open("xb") as stream:
        stream.write(data)
    return {"filename": target.name, "sha256": SHA256, "size": len(data)}


def _destination(system, name):
    parts = name.split("/")
    if parts[0] != "python" or any(p in ("", ".", "..") for p in parts):
        raise ValueError("Unexpected path in standalone CPython archive")
    path = name.removeprefix("python/")
    if set(parts) & {"site-packages", "dist-packages", "__pycache__", "ensurepip", "idlelib", "tkinter",
                     "turtledemo", "test", "tests", "venv"} or path.endswith((".pyc", ".pdb", ".whl")):
        return None
    if system == "linux":
        if path == "bin/python3.12":
            return "bin/python3"
        if path.startswith("lib/python3.12/") and path.endswith((".py", ".so", "LICENSE.txt")):
            return path
        if path == "lib/libncursesw.so.6":
            return path
    else:
        if "/" not in path and (path.endswith(".dll") or path in ("python.exe", "LICENSE.txt")):
            return path
        if path.startswith("Lib/") and path.endswith(".py"):
            return path
        if path.startswith("DLLs/") and path.endswith((".dll", ".pyd")) and "tkinter" not in path:
            return path
    return None


def build(out, archives):
    """Stable order, member names, modes and timestamps per docs/protocol/asset-library.md."""
    members = {}
    for system, expected in INPUTS.items():
        with archives[system].open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected {system} distribution")
            stream.seek(0)
            with tarfile.open(fileobj=stream, mode="r|gz") as upstream:
                for item in upstream:
                    if item.isfile() and (name := _destination(system, item.name)):
                        key = system + "/" + name
                        if key in members:
                            raise ValueError(f"Duplicate runtime member {key}")
                        members[key] = upstream.extractfile(item).read()
    if not {"linux/bin/python3", "windows/python.exe", "windows/python312.dll",
            "linux/lib/python3.12/LICENSE.txt", "windows/LICENSE.txt"} <= members.keys():
        raise ValueError("Incomplete CPython runtime or license")
    target = out / FILENAME
    out.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(target, "x") as archive:
        for name, data in sorted(members.items()):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o100755 if name == "linux/bin/python3" else 0o100644) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with target.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != SHA256 or target.stat().st_size != SIZE:
        raise ValueError("Runtime archive differs from the pinned operator asset")
    return {"filename": target.name, "sha256": digest, "size": target.stat().st_size,
            "members": len(members), "inputs": INPUTS}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in [*INPUTS, "out"]:
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.out, vars(args)), sort_keys=True))
