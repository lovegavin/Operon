import json
import os

import pytest

from operon.tree_registry import (
    TREE_FP_PREFIX,
    TreeRegistry,
    TreeRegistryError,
    compute_tree_fp,
    machine_id,
    tree_name,
)


def test_tree_fp_formula_matches_installer(tmp_path):
    machine = machine_id(tmp_path)
    assert len(machine) == 64
    value = compute_tree_fp(machine, "install-uuid-1")
    assert value.startswith(TREE_FP_PREFIX)
    assert len(value) == len(TREE_FP_PREFIX) + 32
    assert value == compute_tree_fp(machine, "install-uuid-1")
    assert value != compute_tree_fp(machine, "install-uuid-2")


def test_tree_name_is_version_and_fingerprint(tmp_path):
    fp = compute_tree_fp(machine_id(tmp_path), "u")
    assert tree_name("6.0.0", fp) == f"6.0.0-{fp}"


def test_add_list_retire_and_forget(tmp_path):
    registry = TreeRegistry(tmp_path)
    fp = compute_tree_fp(machine_id(tmp_path), "u1")
    os.makedirs(tmp_path / "versions" / tree_name("6.0.0", fp))
    assert registry.add("6.0.0", "a" * 64, "u1") == fp
    assert registry.trees()[0]["state"] == "active"
    with pytest.raises(TreeRegistryError) as error:
        registry.add("6.0.0", "a" * 64, "u1")
    assert error.value.code == "tree_exists"
    registry.set_state(fp, "retired")
    assert registry.trees("retired")[0]["tree_fp"] == fp
    with pytest.raises(TreeRegistryError) as error:
        registry.set_state("tf-" + "0" * 32, "active")
    assert error.value.code == "tree_unknown"
    registry.forget(fp)
    assert registry.trees() == []


def test_add_without_tree_directory_is_refused(tmp_path):
    registry = TreeRegistry(tmp_path)
    with pytest.raises(TreeRegistryError) as error:
        registry.add("6.0.0", "a" * 64, "u1")
    assert error.value.code == "tree_missing"


def test_endpoint_publish_and_unpublish(tmp_path):
    registry = TreeRegistry(tmp_path)
    fp = compute_tree_fp(machine_id(tmp_path), "u1")
    os.makedirs(tmp_path / "versions" / tree_name("6.0.0", fp))
    assert registry.add("6.0.0", "a" * 64, "u1") == fp
    payload = registry.publish(fp, 50123, {"backend": "python", "ui": True},
                               [4, 8192, 8], pid=42)
    assert payload["port"] == 50123
    assert registry.endpoints()[0]["tree_fp"] == fp
    registry.unpublish(fp)
    assert registry.endpoints() == []


def test_machine_id_is_stable(tmp_path):
    first = machine_id(tmp_path)
    second = machine_id(tmp_path)
    assert first == second
    assert json.loads(json.dumps({"id": first}))["id"] == first
