"""Builds the deterministic SDK slice a slot ships (SLOT-ABI-v1 §5)."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

SHIM_FILES = {
    "shims/README.md": (
        "# sdk/shims\n\n"
        "Compatibility shims for library code written against the pre-slice\n"
        "layout. Each module here is a thin re-export of the matching frozen\n"
        "`operonsi_sdk` module; new operators must import `operonsi_sdk` directly.\n"
    ),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    files = sorted(item for item in root.rglob("*") if item.is_file())
    for item in files:
        rel = item.relative_to(root).as_posix()
        digest.update(rel.encode("utf-8") + b"\0" + bytes.fromhex(_sha256(item)))
    return digest.hexdigest()


def build(sdk_source: Path, out: Path, sdk_version: str, slot_abi: str) -> dict:
    if not (sdk_source / "operonsi_sdk").is_dir():
        raise SystemExit(f"{sdk_source} does not contain an operonsi_sdk package")
    target = out
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    shutil.copytree(sdk_source / "operonsi_sdk", target / "operonsi_sdk")
    for rel, content in SHIM_FILES.items():
        shim = target / rel
        shim.parent.mkdir(parents=True, exist_ok=True)
        shim.write_text(content, encoding="utf-8")
    files = {
        item.relative_to(target).as_posix(): _sha256(item)
        for item in sorted(target.rglob("*"))
        if item.is_file()
    }
    manifest = {
        "schema": "sdk-slice/1",
        "sdk_version": sdk_version,
        "slot_abi": slot_abi,
        "sdk_tree_sha256": tree_sha256(target),
        "files": files,
    }
    (target / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--out", required=True)
    parser.add_argument("--sdk-version", default="6.0.0")
    parser.add_argument("--slot-abi", default="1")
    args = parser.parse_args(argv)
    root = Path(args.root)
    manifest = build(root, Path(args.out), args.sdk_version, args.slot_abi)
    print(json.dumps({"sdk_tree_sha256": manifest["sdk_tree_sha256"], "files": len(manifest["files"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
