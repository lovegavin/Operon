"""Operon protocol registry: 7 families, retired protocols, release-time freeze."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROTO_DIR = ROOT / "docs" / "design" / "protocols"
REGISTRY = PROTO_DIR / "registry.json"
NON_PROTOCOL_DOCS = {"PROTOCOL-STATUS.md", "PROTOCOLS.md"}
NON_PROTOCOL_JSON = {"registry.json", "freeze.json"}


def load() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def all_documents(registry: dict) -> list[str]:
    names: list[str] = []
    for family in registry.get("families", []):
        names.extend(family.get("members", []))
    for retired in registry.get("retired", []):
        names.extend(retired.get("documents", []))
    return names


def cmd_list(args) -> int:
    registry = load()
    print(f"{'协议族':<34}{'版本':<8}{'状态':<24}{'文件'}")
    for family in registry.get("families", []):
        print(f"{family['name_zh'] + ' (' + family['id'] + ')':<34}"
              f"{'v' + family['version']:<8}{family['status']:<24}{len(family.get('members', []))}")
    print(f"\n{len(registry.get('families', []))} families, {len(registry.get('retired', []))} retired; policy: {registry['policy']}")
    if registry.get("release_freeze"):
        print("release freeze:", registry["release_freeze"]["frozen_at"])
    return 0


def cmd_check(args) -> int:
    registry = load()
    errors: list[str] = []
    if registry.get("schema") != "operon.protocol-registry/2":
        errors.append("registry schema must be operon.protocol-registry/2")
    seen: set[str] = set()
    referenced: set[str] = set()
    for family in registry.get("families", []):
        fid = family.get("id")
        if not fid or fid in seen:
            errors.append(f"duplicate or empty family id: {fid!r}")
        seen.add(fid)
        if not str(family.get("version", "")).strip():
            errors.append(f"{fid}: empty version")
        if not family.get("members"):
            errors.append(f"{fid}: no member files")
        for name in family.get("members", []):
            referenced.add(name)
            if not (PROTO_DIR / name).is_file():
                errors.append(f"{fid}: missing file {name}")
    retired_ids: set[str] = set()
    for item in registry.get("retired", []):
        rid = item.get("id")
        if not rid or rid in retired_ids or rid in seen:
            errors.append(f"duplicate or empty retired id: {rid!r}")
        retired_ids.add(rid)
        if not item.get("replaced_by"):
            errors.append(f"{rid}: missing replaced_by")
        for name in item.get("documents", []):
            referenced.add(name)
            if not (PROTO_DIR / name).is_file():
                errors.append(f"{rid}: missing file {name}")
    for path in sorted(PROTO_DIR.glob("*.md")):
        if path.name not in NON_PROTOCOL_DOCS and path.name not in referenced:
            errors.append(f"unregistered protocol document: {path.name}")
    for path in sorted(PROTO_DIR.glob("*.json")):
        if path.name not in NON_PROTOCOL_JSON and not path.name.startswith("APPROVAL-") and path.name not in referenced:
            errors.append(f"unregistered protocol json: {path.name}")
    if errors:
        for error in errors:
            print("ERROR:", error)
        print(f"FAIL protocol registry: {len(errors)} error(s)")
        return 1
    print(f"PASS protocol registry: {len(seen)} families, {len(retired_ids)} retired, {len(referenced)} files")
    return 0


def cmd_freeze(args) -> int:
    registry = load()
    if not args.confirm:
        print("refusing to freeze without --confirm (release-time action only)")
        return 2
    files = {}
    for name in all_documents(registry):
        path = PROTO_DIR / name
        files[name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size}
    registry["release_freeze"] = {
        "frozen_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": files,
    }
    REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"release freeze written: {len(files)} files")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Operon protocol registry (7 families)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    sub.add_parser("check")
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    return {"list": cmd_list, "check": cmd_check, "freeze": cmd_freeze}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
