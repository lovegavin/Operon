"""Tree lifecycle commands for one fixed root (design 2.5, D19).

The fixed root holds `versions/<version>-<tree_fp>/`; `trees.json` is the
registry and `run/<tree_fp>.json` the endpoint of a live tree. Trees are
stateless and equal: installing or upgrading merely adds a tree, every tree may
be listed, verified, run and deleted, and several trees of one version may run
at the same time. Nothing is deleted unless removal is explicit.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .dispatch import DispatchError, select_local_tree
from .tree_registry import TreeRegistry, TreeRegistryError
from . import processes as process_registry


def fixed_root(tree_dir: Path) -> Path:
    tree_dir = Path(tree_dir).resolve()
    if tree_dir.parent.name == "versions":
        return tree_dir.parent.parent
    raise TreeRegistryError("tree_root_invalid", f"{tree_dir} is not a 2.5 tree directory")


def registry(root: Path) -> TreeRegistry:
    return TreeRegistry(Path(root))


def _record(root: Path, tree: str) -> dict:
    try:
        return registry(root).tree(tree)
    except TreeRegistryError as error:
        raise TreeRegistryError("tree_unknown", tree) from error


def list_trees(root: Path) -> dict:
    records = registry(root).trees()
    version_counts = {}
    for record in records:
        version_counts[record["version"]] = version_counts.get(record["version"], 0) + 1
    trees = []
    for record in records:
        payload = str(record.get("payload_sha256") or "")
        trees.append({
            "tree_fp": record["tree_fp"],
            "version": record["version"],
            "name": f"{record['version']}-{record['tree_fp'][:8]}",
            "machine_fp": record.get("machine_fp") or record.get("root_fp"),
            "root_fp": record.get("machine_fp") or record.get("root_fp"),
            "installed_at": record.get("installed_at"),
            "payload_tag": payload[:8],
            "payload_sha256": payload,
            "same_version": version_counts.get(record["version"], 0),
            "app_root": str(Path(root) / "versions" / record["path"]),
            "exposed_port": record.get("exposed_port"),
            "last_used_at": record.get("last_used_at"),
            "processes": process_registry.count_processes(record["tree_fp"], root=root),
        })
    return {"fixed_root": str(root), "trees": trees}


def forget(root: Path, tree: str, delete: bool = False, force: bool = False) -> dict:
    _record(root, tree)
    uses = registry(root).runtime_uses(tree) if delete else []
    registry(root).forget(tree, delete=delete, force=force)
    warnings = ["removed " + tree + " while still in use: " + ", ".join(uses)] if uses else []
    return {"tree_fp": tree, "deleted": bool(delete), "forced": bool(uses),
            "warnings": warnings}


def verify(root: Path, tree: str, deep: bool = False) -> dict:
    """Audit one tree without changing it; exit code 1 reports a failed check."""
    _record(root, tree)
    return registry(root).verify(tree, deep=deep)


def install(root, version, payload=None, source=None, install_uuid=None):
    import uuid
    result = TreeRegistry(root).install(version, install_uuid or str(uuid.uuid4()),
                                        payload=payload, source=source)
    result.setdefault("name", f"{result['version']}-{result['tree_fp'][:8]}")
    return result


def remove(root, tree, confirm, force=False):
    return TreeRegistry(root).remove(tree, confirm, force=force)


def _resolve_tree(root: Path, tree: str) -> dict:
    """Accept either a tree_fp or the version recorded for a tree."""
    try:
        return registry(root).tree(tree)
    except TreeRegistryError:
        for record in registry(root).trees():
            if record.get("version") == tree:
                return record
        raise TreeRegistryError("tree_unknown", tree)


def list_processes(root: Path, tree: str | None = None) -> dict:
    records = [_resolve_tree(root, tree)] if tree else registry(root).trees()
    listings = []
    for record in records:
        listing = process_registry.list_processes(record["tree_fp"], root=root)
        listings.append({
            "tree_fp": record["tree_fp"],
            "version": record.get("version"),
            "registry": listing["registry"],
            "alive": listing["alive"],
            "processes": listing["processes"],
        })
    return {"fixed_root": str(root), "trees": listings}


def close(root: Path, tree: str, timeout: float = 5.0) -> dict:
    """Terminate every process owned by one tree and invalidate its endpoint."""
    record = _resolve_tree(root, tree)
    tree_fp = record["tree_fp"]
    report = process_registry.terminate_tree(tree_fp, root=root, timeout=timeout,
                                             reason="tree_close")
    try:
        registry(root).unpublish(tree_fp)
    except TreeRegistryError:
        pass
    report.update({"tree_fp": tree_fp, "version": record.get("version"),
                   "ok": not report.get("remaining")})
    return report


def select_tree(root: Path, slot_abi: int, slot_version: str | None = None) -> dict:
    """Pick the local tree that serves one slot ABI (and version)."""
    return select_local_tree(root, required_slot_abi=slot_abi,
                             required_slot_version=slot_version)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="operon tree", description="Inspect and manage installed trees")
    parser.add_argument("--root", help="fixed root that contains versions/")
    sub = parser.add_subparsers(dest="action", required=True)
    list_parser = sub.add_parser("list")
    processes_parser = sub.add_parser("processes", help="List processes registered to trees")
    processes_parser.add_argument("--tree", help="tree_fp or version (all trees when absent)")
    close_parser = sub.add_parser("close", help="Terminate every process owned by a tree")
    close_parser.add_argument("tree", nargs="?")
    close_parser.add_argument("--tree", dest="tree_option", help="tree_fp or version")
    close_parser.add_argument("--timeout", type=float, default=5.0)
    install_parser = sub.add_parser("install", help="Materialize a tree under versions/")
    install_parser.add_argument("--version", required=True)
    install_parser.add_argument("--payload", help="Zip archive to extract")
    install_parser.add_argument("--source", help="Staged directory inside the fixed root")
    install_parser.add_argument("--install-uuid", help="Installation uuid (generated when absent)")
    remove_parser = sub.add_parser("remove", help="Delete one installed tree")
    remove_parser.add_argument("tree")
    remove_parser.add_argument("--confirm", required=True, help="Repeat the tree_fp")
    remove_parser.add_argument("--force", action="store_true",
                               help="Delete while the tree still has a live endpoint, lease or process")
    forget_parser = sub.add_parser("forget", help="Drop a tree record (and optionally its directory)")
    forget_parser.add_argument("tree")
    forget_parser.add_argument("--delete", action="store_true")
    forget_parser.add_argument("--force", action="store_true",
                               help="Also delete a tree that is still in use")
    verify_parser = sub.add_parser("verify", help="Check a tree record, directory, receipt and manifest")
    verify_parser.add_argument("tree")
    verify_parser.add_argument("--deep", action="store_true", help="Also hash every manifest file")
    select_parser = sub.add_parser("select", help="Select the best local tree for a slot requirement")
    select_parser.add_argument("--slot-abi", type=int, required=True, help="Slot ABI the capsule needs")
    select_parser.add_argument("--slot-version", help="Slot version (newest installed when absent)")
    select_parser.add_argument("--json", action="store_true", help="Print JSON (the default)")
    for _subparser in sub.choices.values():
        _subparser.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.action == "close" and not (args.tree or args.tree_option):
        parser.error("close requires a tree (positional or --tree)")
    root = Path(args.root).resolve() if args.root else Path.cwd()
    try:
        if args.action == "list":
            result = list_trees(root)
        elif args.action == "processes":
            result = list_processes(root, args.tree)
        elif args.action == "close":
            result = close(root, args.tree or args.tree_option, timeout=args.timeout)
        elif args.action == "verify":
            result = verify(root, args.tree, deep=args.deep)
        elif args.action == "install":
            result = install(root, args.version, payload=args.payload,
                             source=args.source, install_uuid=args.install_uuid)
        elif args.action == "remove":
            result = remove(root, args.tree, args.confirm, force=args.force)
        elif args.action == "select":
            result = select_tree(root, args.slot_abi, args.slot_version)
        else:
            result = forget(root, args.tree, delete=args.delete, force=args.force)
    except DispatchError as error:
        print(json.dumps({"error": {"code": error.code, "message": str(error),
                                 "details": error.details}}), file=sys.stderr)
        return 2
    except TreeRegistryError as error:
        print(json.dumps({"error": {"code": error.code, "message": str(error)}}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
