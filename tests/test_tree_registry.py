"""Tree registry: identity only. Trees are equal, stateless and independently deletable."""

import hashlib
import json
import os
import zipfile
from pathlib import Path

import pytest

from operonsi.tree_registry import (
    TREE_FP_PREFIX,
    TreeRegistry,
    TreeRegistryError,
    compute_tree_fp,
    compute_tree_fp_v2,
    compute_tree_fp_v3,
    installed_timestamp,
    machine_id,
    root_fingerprint,
    root_id,
    tree_name,
)


def install_tree(root, version="6.0.0", uuid_value="u1", payload_sha="a" * 64):
    installed_at = installed_timestamp()
    tree_fp = compute_tree_fp_v3(root_fingerprint(root), version, installed_at)
    (Path(root) / "versions" / tree_name(version, tree_fp)).mkdir(parents=True)
    TreeRegistry(root).add(version, payload_sha, uuid_value, installed_at=installed_at)
    return tree_fp


def test_tree_fp_formula_matches_installer(tmp_path):
    machine = machine_id(tmp_path)
    assert len(machine) == 64
    value = compute_tree_fp(machine, "install-uuid-1")
    assert value.startswith(TREE_FP_PREFIX)
    assert len(value) == len(TREE_FP_PREFIX) + 32
    assert value == compute_tree_fp(machine, "install-uuid-1")
    assert value != compute_tree_fp(machine, "install-uuid-2")


def test_content_addressed_tree_fp_is_deterministic():
    first = compute_tree_fp_v2("machine", "6.0.0", "a" * 64)
    assert first == compute_tree_fp_v2("machine", "6.0.0", "a" * 64)
    assert first != compute_tree_fp_v2("machine", "6.0.0", "b" * 64)
    assert first != compute_tree_fp_v2("machine", "6.0.1", "a" * 64)
    assert first != compute_tree_fp_v2("other-machine", "6.0.0", "a" * 64)


def test_tree_name_is_version_and_fingerprint(tmp_path):
    fp = compute_tree_fp(machine_id(tmp_path), "u")
    assert tree_name("6.0.0", fp) == f"6.0.0-{fp}"


def test_add_list_and_forget_carry_no_state(tmp_path):
    registry = TreeRegistry(tmp_path)
    fp = install_tree(tmp_path)
    record = registry.tree(fp)
    assert record["tree_fp"] == fp
    assert "state" not in record and "current" not in record
    assert record["machine_fp"] == root_fingerprint(tmp_path)
    assert record["installed_at"].endswith("+00:00")
    listed = registry.trees()
    assert [row["tree_fp"] for row in listed] == [fp]
    assert "state" not in listed[0]
    registry.forget(fp)
    assert registry.trees() == []


def test_same_payload_twice_is_two_trees(tmp_path):
    registry = TreeRegistry(tmp_path)
    first = install_tree(tmp_path, uuid_value="same-uuid")
    second = install_tree(tmp_path, uuid_value="same-uuid")
    assert first != second
    records = registry.trees()
    assert [row["tree_fp"] for row in records] == sorted([first, second])
    assert {row["payload_sha256"] for row in records} == {"a" * 64}
    assert all("state" not in row and "current" not in row for row in records)


def test_legacy_state_keys_are_ignored(tmp_path):
    fp = install_tree(tmp_path, uuid_value="legacy")
    document = json.loads((Path(tmp_path) / "trees.json").read_text(encoding="utf-8"))
    document["trees"][fp].update({"state": "active", "current": True})
    (Path(tmp_path) / "trees.json").write_text(json.dumps(document), encoding="utf-8")
    registry = TreeRegistry(tmp_path)
    record = registry.tree(fp)
    assert record["tree_fp"] == fp
    assert "state" not in record and "current" not in record
    assert "state" not in registry.trees()[0]
    # Not migrated: the legacy keys stay untouched on disk until something rewrites it.
    on_disk = json.loads((Path(tmp_path) / "trees.json").read_text())
    assert on_disk["trees"][fp]["state"] == "active"


def test_two_trees_of_one_version_are_equal_and_require_is_ambiguous(tmp_path):
    registry = TreeRegistry(tmp_path)
    first = install_tree(tmp_path, uuid_value="u-a")
    second = install_tree(tmp_path, uuid_value="u-b")
    records = registry.trees()
    assert {row["tree_fp"] for row in records} == {first, second}
    assert {row["version"] for row in records} == {"6.0.0"}
    assert registry.require(first)["tree_fp"] == first
    assert registry.require(second)["tree_fp"] == second
    with pytest.raises(TreeRegistryError) as error:
        registry.require()
    assert error.value.code == "tree_required"
    assert set(error.value.details["trees"]) == {first, second}
    with pytest.raises(TreeRegistryError) as unknown:
        registry.require("tf-missing")
    assert unknown.value.code == "tree_unknown"


def test_add_without_tree_directory_is_refused(tmp_path):
    registry = TreeRegistry(tmp_path)
    with pytest.raises(TreeRegistryError) as error:
        registry.add("6.0.0", "a" * 64, "u1")
    assert error.value.code == "tree_missing"


def test_endpoint_publish_and_unpublish(tmp_path):
    registry = TreeRegistry(tmp_path)
    fp = install_tree(tmp_path)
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


def test_payload_install_rewrites_stale_receipt(tmp_path):
    registry = TreeRegistry(tmp_path)
    archive = tmp_path / "payload.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("OperonSI Studio.exe", "stub")
        handle.writestr("package-manifest.json", json.dumps({"files": []}))
        handle.writestr("installation.json",
                        json.dumps({"payload_sha256": "b" * 64}))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    result = registry.install("6.0.0", "u-receipt", payload=archive)
    assert result["payload_sha256"] == digest
    tree_dir = tmp_path / "versions" / tree_name("6.0.0", result["tree_fp"])
    receipt = json.loads((tree_dir / "installation.json").read_text(encoding="utf-8"))
    assert receipt["payload_sha256"] == digest
    assert registry.verify(result["tree_fp"])["ok"] is True


def test_tree_fp_v3_is_deterministic_and_timestamp_scoped():
    stamp = "2026-12-11T10:00:00.000000+00:00"
    first = compute_tree_fp_v3("root:abc", "6.0.0", stamp)
    assert first == compute_tree_fp_v3("root:abc", "6.0.0", stamp)
    assert first.startswith("tf-") and len(first) == 35
    assert first != compute_tree_fp_v3("root:abc", "6.0.0",
                                       "2026-12-11T10:00:00.000001+00:00")
    assert first != compute_tree_fp_v3("root:xyz", "6.0.0", stamp)
    assert first != compute_tree_fp_v3("root:abc", "6.0.1", stamp)


def test_root_fingerprint_follows_the_root_path(tmp_path):
    first = tmp_path / "one"
    second = tmp_path / "two"
    first.mkdir()
    second.mkdir()
    assert root_fingerprint(first).startswith("root:")
    assert root_fingerprint(first) == root_fingerprint(first)
    assert root_fingerprint(first) != root_fingerprint(second)


def test_root_id_is_stable_and_migrates_machine_id(tmp_path):
    value = root_id(tmp_path)
    assert value and root_id(tmp_path) == value
    legacy = tmp_path / "legacy"
    (legacy / "data").mkdir(parents=True)
    (legacy / "data" / "machine_id").write_text("old-machine-id\n", encoding="utf-8")
    assert root_id(legacy) == "old-machine-id"
    assert (legacy / "data" / "root_id").read_text(encoding="utf-8").strip() == "old-machine-id"
    assert root_fingerprint(legacy) != root_fingerprint(tmp_path)


def test_legacy_v2_record_still_reads(tmp_path):
    stamp = 1700000000
    tree_fp = compute_tree_fp_v2(machine_id(tmp_path), "6.0.0", "b" * 64)
    (tmp_path / "versions" / tree_name("6.0.0", tree_fp)).mkdir(parents=True)
    registry = TreeRegistry(tmp_path)
    registry.add("6.0.0", "b" * 64, "legacy-uuid", tree_fp=tree_fp, installed_at=stamp)
    assert registry.tree(tree_fp)["installed_at"] == stamp


def test_simultaneous_first_root_identity_and_legacy_location(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from operonsi.root_state import read_data_root_id
    from operonsi.tree_registry import data_root_id

    data = tmp_path / "data"
    gate = Barrier(12)

    def initialize(index):
        gate.wait(timeout=15)
        return root_id(tmp_path) if index % 2 else data_root_id(data)

    assert read_data_root_id(data) is None and not data.exists()
    with ThreadPoolExecutor(max_workers=12) as pool:
        identities = set(pool.map(initialize, range(12)))
    assert identities == {read_data_root_id(data)} and len(identities.pop()) == 64
    old = tmp_path / "old"
    (old / "root").mkdir(parents=True)
    (old / "root" / "root_id").write_text("original", encoding="utf-8")
    assert read_data_root_id(old / "data") == root_id(old) == "original"
