"""Tree lifecycle commands for one fixed root (design 2.5, D19).

The fixed root holds `versions/<version>-<tree_fp>/`; `trees.json` is the
registry and `run/<tree_fp>.json` the endpoint of a live tree. Installing or
upgrading adds a tree; nothing is deleted unless `forget --delete` is explicit.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .tree_registry import TreeRegistry, TreeRegistryError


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
    return {
        "fixed_root": str(root),
        "trees": [
            {
                "tree_fp": record["tree_fp"],
                "version": record["version"],
                "state": record["state"],
                "app_root": str(Path(root) / "versions" / record["path"]),
                "exposed_port": record.get("exposed_port"),
                "last_used_at": record.get("last_used_at"),
            }
            for record in records
        ],
    }


def activate(root: Path, tree: str) -> dict:
    record = _record(root, tree)
    registry(root).set_state(tree, "active")
    endpoint = record.get("endpoint") or {}
    registry(root).publish(tree, endpoint.get("port") or 0,
                           endpoint.get("capabilities") or {}, endpoint.get("headroom") or [])
    return {"tree_fp": tree, "state": "active"}


def retire(root: Path, tree: str) -> dict:
    record = _record(root, tree)
    if record["state"] != "active":
        raise TreeRegistryError("tree_state", f"{tree} is {record['state']}")
    registry(root).set_state(tree, "retired")
    return {"tree_fp": tree, "state": "retired"}


def forget(root: Path, tree: str, delete: bool = False) -> dict:
    record = _record(root, tree)
    if delete:
        if record["state"] != "retired":
            raise TreeRegistryError("tree_active", "refusing to delete a non-retired tree")
        endpoint = Path(root) / "run" / (tree + ".json")
        if endpoint.exists():
            raise TreeRegistryError("tree_running", "stop the tree before --delete")
        target = Path(record.get("path") or "").resolve()
        versions = (Path(root) / "versions").resolve()
        if versions not in target.parents:
            raise TreeRegistryError("tree_path_rejected", str(target))
        if target.exists():
            shutil.rmtree(target)
        registry(root).forget(tree)
        return {"tree_fp": tree, "deleted": True}
    registry(root).forget(tree)
    return {"tree_fp": tree, "deleted": False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="operon tree", description="Inspect and manage installed trees")
    parser.add_argument("--root", help="fixed root that contains versions/")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    for name in ("activate", "retire"):
        item = sub.add_parser(name)
        item.add_argument("tree")
    forget_parser = sub.add_parser("forget")
    forget_parser.add_argument("tree")
    forget_parser.add_argument("--delete", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path.cwd()
    try:
        if args.action == "list":
            result = list_trees(root)
        elif args.action == "activate":
            result = activate(root, args.tree)
        elif args.action == "retire":
            result = retire(root, args.tree)
        else:
            result = forget(root, args.tree, delete=args.delete)
    except TreeRegistryError as error:
        print(json.dumps({"error": {"code": error.code, "message": str(error)}}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
