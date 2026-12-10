import json

import pytest

from operon.tree_registry import (
    TreeRegistry,
    TreeRegistryError,
    compute_tree_fp,
    machine_fingerprint,
    tree_name,
)

PAYLOAD = "a" * 64


def test_tree_fp_and_name_are_deterministic(tmp_path):
    machine = machine_fingerprint(tmp_path)
    first = compute_tree_fp("6.0.0", PAYLOAD, machine)
    assert first == compute_tree_fp("6.0.0", PAYLOAD, machine)
    assert first != compute_tree_fp("6.0.1", PAYLOAD, machine)
    assert tree_name("6.0.0", first) == "6.0.0-" + first


def test_register_retire_activate_and_endpoint(tmp_path):
    registry = TreeRegistry(tmp_path)
    tree = tmp_path / "versions" / "6.0.0-abc"
    tree.mkdir(parents=True)
    record = registry.register(
        "6.0.0", PAYLOAD, tree, exposed_port=8765,
        capabilities={"platforms": ["windows"]}, headroom=[32, 8])
    fp = record["tree_fp"]
    endpoint = json.loads((tmp_path / "run" / (fp + ".json")).read_text())
    assert endpoint["headroom"] == [32, 8]
    assert endpoint["compute_score"] == 8.0
    assert endpoint["capabilities"]["platforms"] == ["windows"]
    assert "env_score" not in endpoint

    registry.retire(fp)
    assert registry.get(fp)["state"] == "retired"
    assert json.loads((tmp_path / "run" / (fp + ".json")).read_text())["state"] == "retired"
    registry.activate(fp)
    assert registry.get(fp)["state"] == "active"
    assert registry.trees()[fp]["app_root"] == str(tree.resolve())


def test_two_trees_share_one_root_without_a_host_lock(tmp_path):
    registry = TreeRegistry(tmp_path)
    a = registry.register("6.0.0", "a" * 64, tmp_path / "a", exposed_port=1)
    b = registry.register("6.0.0", "b" * 64, tmp_path / "b", exposed_port=2)
    assert a["tree_fp"] != b["tree_fp"]
    assert {a["state"], b["state"]} == {"active"}
    assert len(list((tmp_path / "run").glob("*.json"))) == 2


def test_forget_keeps_files_and_refuses_active_lease(tmp_path):
    registry = TreeRegistry(tmp_path)
    tree = tmp_path / "tree"
    tree.mkdir()
    fp = registry.register("6.0.0", PAYLOAD, tree)["tree_fp"]

    with pytest.raises(TreeRegistryError) as busy:
        registry.forget(fp, active_leases=1)
    assert busy.value.code == "tree_busy"

    assert registry.forget(fp) == "unregistered"
    assert tree.exists()
    assert not (tmp_path / "run" / (fp + ".json")).exists()
