"""Slot routing: trees own their slots, the gateway only records the inventory."""

import json

import pytest

from operon.slot_select import (
    NO_CAPABLE_TREE,
    SlotSelectionError,
    available_by_abi,
    select_for_asset,
    select_for_capsule,
    select_for_pack,
    slot_inventory,
    tree_inventory,
    trees_with_slot,
    version_key,
)
from operon.tree_registry import TreeRegistry, compute_tree_fp, machine_id, tree_name


def install_tree(root, version, uuid_value, slots=(), *, ecosystem=True):
    """Register a tree and create the slot directories it ships."""
    tree_fp = compute_tree_fp(machine_id(root), uuid_value)
    path = root / "versions" / tree_name(version, tree_fp)
    path.mkdir(parents=True, exist_ok=True)
    declared = []
    for abi, slot_version in slots:
        (path / "slots" / str(abi) / slot_version).mkdir(parents=True, exist_ok=True)
        declared.append({"slot_abi": abi, "slot_version": slot_version})
    if ecosystem:
        document = {"schema": "tree/1", "version": version, "slots": declared}
        (path / "ecosystem.json").write_text(json.dumps(document), encoding="utf-8")
    TreeRegistry(root).add(version, "a" * 64, uuid_value, tree_fp=tree_fp)
    return tree_fp, path


def capsule(*requirements):
    return {"slots": [dict(row) for row in requirements]}


# -- trees_with_slot ---------------------------------------------------------

def test_trees_with_slot_lists_each_tree_with_its_newest_slot(tmp_path):
    older, _ = install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    newer, newer_path = install_tree(tmp_path, "7.0.0", "tree-two",
                                     [("cpu", "1.0.0"), ("cpu", "1.2.0")])
    rows = trees_with_slot(tmp_path, "cpu")
    assert [row[0] for row in rows] == [newer, older]
    assert rows[0][1] == "1.2.0"
    assert rows[0][2] == newer_path
    assert [row[0] for row in trees_with_slot(tmp_path, "cpu", "1.0.0")] == [newer, older]
    assert trees_with_slot(tmp_path, "gpu") == []


def test_numeric_abi_is_matched_textually(tmp_path):
    tree_fp, _ = install_tree(tmp_path, "7.0.0", "tree-one", [("1", "1.0.0")])
    assert [row[0] for row in trees_with_slot(tmp_path, 1)] == [tree_fp]
    assert [row[0] for row in trees_with_slot(tmp_path, "1")] == [tree_fp]


# -- select_for_capsule ------------------------------------------------------

def test_select_for_capsule_picks_the_newest_satisfying_tree(tmp_path):
    install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    newer, _ = install_tree(tmp_path, "7.0.0", "tree-two", [("cpu", "1.2.0")])
    tree = select_for_capsule(tmp_path, capsule({"slot_abi": "cpu", "min_slot_version": "1.1"}))
    assert tree["tree_fp"] == newer
    assert tree["tree_version"] == "7.0.0"
    assert [(row["slot_abi"], row["slot_version"]) for row in tree["slots"]] == [("cpu", "1.2.0")]
    assert tree["slots"][0]["slot_path"].endswith("slots/cpu/1.2.0")
    assert tree["candidates"] == 1


def test_select_for_capsule_requires_every_declared_slot(tmp_path):
    install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    newer, _ = install_tree(tmp_path, "7.0.0", "tree-two",
                            [("cpu", "1.0.0"), ("gpu", "2.0.0")])
    tree = select_for_capsule(tmp_path, capsule(
        {"slot_abi": "cpu", "min_slot_version": "1.0"},
        {"slot_abi": "gpu", "min_slot_version": "2.0"},
    ))
    assert tree["tree_fp"] == newer
    assert {row["slot_abi"] for row in tree["slots"]} == {"cpu", "gpu"}


def test_select_for_capsule_accepts_a_manifest_or_report(tmp_path):
    tree_fp, _ = install_tree(tmp_path, "7.0.0", "tree-one", [("cpu", "1.0.0")])
    requirement = {"manifest": {"slots": [{"slot_abi": "cpu"}]}}
    assert select_for_capsule(tmp_path, requirement)["tree_fp"] == tree_fp
    assert select_for_capsule(tmp_path, [{"slot_abi": "cpu"}])["tree_fp"] == tree_fp


def test_select_for_capsule_without_a_capable_tree_lists_available_versions(tmp_path):
    with pytest.raises(SlotSelectionError) as caught:
        select_for_capsule(tmp_path, capsule({"slot_abi": "cpu"}))
    assert caught.value.code == NO_CAPABLE_TREE
    assert caught.value.details["available"] == {}
    assert caught.value.details["gateway"] == "current"  # never local/remote wording

    install_tree(tmp_path, "7.0.0", "tree-one", [("cpu", "1.0.0")])
    with pytest.raises(SlotSelectionError) as caught:
        select_for_capsule(tmp_path, capsule({"slot_abi": "gpu"}))
    assert caught.value.details["available"] == {"cpu": ["1.0.0"]}
    assert "install more trees" in caught.value.message


def test_platform_requirement_must_match_this_host(tmp_path):
    install_tree(tmp_path, "7.0.0", "tree-one", [("cpu", "1.0.0")])
    with pytest.raises(SlotSelectionError) as caught:
        select_for_capsule(tmp_path, capsule({"slot_abi": "cpu", "platform": "plan9"}))
    assert caught.value.code == NO_CAPABLE_TREE
    assert caught.value.details["available"] == {"cpu": ["1.0.0"]}


def test_capsule_without_slots_is_rejected(tmp_path):
    install_tree(tmp_path, "7.0.0", "tree-one", [("cpu", "1.0.0")])
    with pytest.raises(SlotSelectionError) as caught:
        select_for_capsule(tmp_path, {"slots": []})
    assert caught.value.code == "slot_inventory_invalid"


def test_declared_slot_without_a_directory_is_not_selectable(tmp_path):
    tree_fp, path = install_tree(tmp_path, "7.0.0", "tree-one", [])
    (path / "ecosystem.json").write_text(json.dumps(
        {"slots": [{"slot_abi": "cpu", "slot_version": "2.0.0"}]}), encoding="utf-8")
    inventory = tree_inventory(tmp_path)
    assert inventory[0]["tree_fp"] == tree_fp
    assert inventory[0]["slots"][0]["present"] is False
    assert any("missing" in warning for warning in inventory[0]["warnings"])
    with pytest.raises(SlotSelectionError):
        select_for_pack(tmp_path)


def test_malformed_ecosystem_is_reported_but_directories_still_count(tmp_path):
    _, path = install_tree(tmp_path, "7.0.0", "tree-one", [("cpu", "1.0.0")])
    (path / "ecosystem.json").write_text("{not json", encoding="utf-8")
    inventory = tree_inventory(tmp_path)
    assert inventory[0]["warnings"]
    assert select_for_pack(tmp_path)["slot_version"] == "1.0.0"


# -- select_for_pack ---------------------------------------------------------

def test_select_for_pack_without_a_pin_uses_the_newest_slot(tmp_path):
    install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    newer, _ = install_tree(tmp_path, "7.0.0", "tree-two", [("cpu", "1.2.0")])
    tree = select_for_pack(tmp_path)
    assert tree["tree_fp"] == newer
    assert tree["slot_version"] == "1.2.0"
    assert [row["slot_version"] for row in tree["available"]] == ["1.2.0", "1.0.0"]


def test_select_for_pack_pins_a_slot_version_and_never_a_tree(tmp_path):
    older, _ = install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    install_tree(tmp_path, "7.0.0", "tree-two", [("cpu", "1.2.0")])
    tree = select_for_pack(tmp_path, "1.0.0")
    assert tree["tree_fp"] == older
    assert tree["slot_version"] == "1.0.0"


def test_select_for_pack_rejects_an_unknown_version_with_the_available_list(tmp_path):
    install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    install_tree(tmp_path, "7.0.0", "tree-two", [("cpu", "1.2.0")])
    with pytest.raises(SlotSelectionError) as caught:
        select_for_pack(tmp_path, "9.9.9")
    assert caught.value.code == NO_CAPABLE_TREE
    assert caught.value.details["requested"] == "9.9.9"
    assert caught.value.details["available"]["cpu"] == ["1.0.0", "1.2.0"]
    assert "install more trees" in caught.value.message


def test_select_for_pack_filters_by_abi(tmp_path):
    install_tree(tmp_path, "7.0.0", "tree-one", [("cpu", "1.0.0"), ("gpu", "2.0.0")])
    assert select_for_pack(tmp_path)["slot_abi"] == "gpu"
    assert select_for_pack(tmp_path, abi="cpu")["slot_version"] == "1.0.0"
    with pytest.raises(SlotSelectionError) as caught:
        select_for_pack(tmp_path, "2.0.0", abi="cpu")
    assert caught.value.details["slot_abi"] == "cpu"
    assert caught.value.details["available"]["gpu"] == ["2.0.0"]


def test_select_for_asset_uses_the_newest_tree(tmp_path):
    install_tree(tmp_path, "6.0.0", "tree-one", [("cpu", "1.0.0")])
    newer, _ = install_tree(tmp_path, "7.0.0", "tree-two", [("cpu", "1.0.0")])
    tree = select_for_asset(tmp_path)
    assert tree["tree_fp"] == newer
    assert tree["slots"] == []


# -- inventory helpers -------------------------------------------------------

def test_unregistered_tree_directory_is_discovered(tmp_path):
    path = tmp_path / "versions" / "4.0.0-tf-0123456789abcdef"
    (path / "slots" / "cpu" / "1.0.0").mkdir(parents=True)
    rows = slot_inventory(tmp_path)
    assert rows[0]["tree_fp"] == "tf-0123456789abcdef"
    assert rows[0]["source"] == "directory"
    assert available_by_abi(tmp_path) == {"cpu": ["1.0.0"]}


def test_version_key_orders_versions_numerically():
    assert version_key("1.10.0") > version_key("1.9.0")
    assert version_key("7.0.0") > version_key("6.9.9")
    assert version_key(None) < version_key("0.0.1")
