"""Tree lifecycle commands keep every tree unless forget --delete is explicit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from operon.tree_cli import activate, fixed_root, forget, list_trees, retire
from operon.tree_registry import TreeRegistry, TreeRegistryError, compute_tree_fp, machine_id


def _install(root: Path, version: str, payload: str, nonce: str) -> str:
    machine = machine_id(root)
    fp = compute_tree_fp(machine, nonce)
    tree = root / "versions" / f"{version}-{fp}"
    tree.mkdir(parents=True)
    (tree / "installation.json").write_text(json.dumps({"schema": "operon-install/2"}), encoding="utf-8")
    registry = TreeRegistry(root)
    registry.add(version, payload, nonce)
    assert registry.tree(fp)["tree_fp"] == fp
    return fp


def test_install_adds_a_tree_and_keeps_the_previous_one(tmp_path: Path) -> None:
    root = tmp_path
    first = _install(root, "6.0.0", "a" * 64, "n1")
    second = _install(root, "6.0.0", "b" * 64, "n2")
    trees = {item["tree_fp"]: item for item in list_trees(root)["trees"]}
    assert first in trees and second in trees
    assert trees[second]["state"] == "active"
    assert trees[first]["state"] == "active"


def test_retire_then_forget_delete_is_the_only_deletion_path(tmp_path: Path) -> None:
    root = tmp_path
    fp = _install(root, "6.0.0", "a" * 64, "n1")
    with pytest.raises(TreeRegistryError) as error:
        forget(root, fp, delete=True)
    assert error.value.code == "tree_active"
    retire(root, fp)
    result = forget(root, fp, delete=True)
    assert result["deleted"] is True
    assert not (root / "versions" / f"6.0.0-{fp}").exists()


def test_forget_without_delete_keeps_the_tree(tmp_path: Path) -> None:
    root = tmp_path
    fp = _install(root, "6.0.0", "a" * 64, "n1")
    result = forget(root, fp)
    assert result["deleted"] is False
    assert (root / "versions" / f"6.0.0-{fp}").exists()


def test_activate_moves_a_retired_tree_back(tmp_path: Path) -> None:
    root = tmp_path
    fp = _install(root, "6.0.0", "a" * 64, "n1")
    retire(root, fp)
    activate(root, fp)
    assert json.loads((root / "run" / (fp + ".json")).read_text(encoding="utf-8"))["tree_fp"] == fp


def test_fixed_root_rejects_a_non_version_directory(tmp_path: Path) -> None:
    with pytest.raises(TreeRegistryError) as error:
        fixed_root(tmp_path / "somewhere")
    assert error.value.code == "tree_root_invalid"
