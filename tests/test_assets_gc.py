"""Quota and low-water GC (design D5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from operonsi.assets.errors import AssetError
from operonsi.assets.store import AssetStore


def _entry(asset_id: str, size: int = 10) -> dict:
    return {
        "kind": "resource",
        "id": asset_id,
        "version": "1.0.0",
        "platform": "any",
        "size": size,
        "sha256": asset_id * 8,
        "urls": [],
        "unpack": "none",
    }


def _materialise(store: AssetStore, entry: dict) -> Path:
    path = store.entry_path(entry)
    path.mkdir(parents=True)
    (path / "data.bin").write_bytes(b"x" * entry["size"])
    store.register(entry, tree_sha256=None)
    return path


def test_gc_keeps_referenced_and_newest_unreferenced(tmp_path):
    store = AssetStore(tmp_path / "OperonSI-assets")
    old = _entry("a1")
    middle = _entry("b2")
    newest = _entry("c3")
    for entry in (old, middle, newest):
        _materialise(store, entry)
    index = store.index
    index.touch(old["sha256"], "workspace-1", now="2026-01-01T00:00:00+00:00")
    index.touch(middle["sha256"], "workspace-2", now="2026-02-01T00:00:00+00:00")
    index.touch(newest["sha256"], "workspace-3", now="2026-03-01T00:00:00+00:00")
    index.release(middle["sha256"], "workspace-2")
    index.release(newest["sha256"], "workspace-3")

    result = store.gc(keep_recent=1)

    records = store.load_index()["entries"]
    kept_ids = {record["id"] for record in records.values()}
    assert "a1" in kept_ids  # referenced, so never collected
    assert "c3" in kept_ids  # newest under keep_recent
    assert "b2" not in kept_ids
    assert result["removed"] == ["resource:b2:1.0.0:any"]
    assert not (tmp_path / "OperonSI-assets/resources/b2-1.0.0").exists()


def test_gc_protects_pinned_entries(tmp_path):
    store = AssetStore(tmp_path / "OperonSI-assets")
    entry = _entry("d4")
    _materialise(store, entry)
    result = store.gc(keep_recent=0, protected_keys=["resource:d4:1.0.0:any"])
    assert result["removed"] == []
    assert store.load_index()["entries"]


def test_quota_inodes_are_enforced(tmp_path):
    store = AssetStore(tmp_path / "OperonSI-assets", quota_inodes=3)
    root = store.root
    (root / "a").mkdir(parents=True)
    (root / "a" / "file").write_text("x")
    with pytest.raises(AssetError) as error:
        store.precheck([], inodes=5)
    assert error.value.code == "asset_quota_exceeded"
    store.precheck([], inodes=1)


def _register_path(store: AssetStore, entry: dict, path: Path) -> str:
    key = f"{entry['kind']}:{entry['id']}:{entry['version']}:{entry['platform']}"
    document = store.load_index()
    document["entries"][key] = {
        **{field: entry[field] for field in ("kind", "id", "version", "platform", "sha256", "size")},
        "path": str(path),
        "tree_sha256": None,
        "references": [],
        "last_used_at": "2026-01-01T00:00:00+00:00",
    }
    store.save_index(document)
    return key


def test_gc_never_deletes_store_root_or_its_ancestors(tmp_path):
    store = AssetStore(tmp_path / "OperonSI-assets")
    outside = tmp_path / "outside"
    outside.mkdir()
    store.root.mkdir(parents=True)
    keys = {
        _register_path(store, _entry("r0"), store.root): "store_root",
        _register_path(store, _entry("a0"), tmp_path): "store_root_ancestor",
        _register_path(store, _entry("o0"), outside): "outside_store",
    }

    result = store.gc(keep_recent=0)

    assert result["removed"] == []
    assert store.root.is_dir()
    assert outside.is_dir()
    assert {row["key"]: row["skipped_reason"] for row in result["skipped"]} == keys
    assert set(store.load_index()["entries"]) == set(keys)


def test_gc_skips_relative_and_absolute_traversal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep").write_text("keep")
    store = AssetStore(tmp_path / "OperonSI-assets")
    keys = {
        _register_path(store, _entry("rel"), Path("../victim")),
        _register_path(store, _entry("abs"), store.root / "resources" / ".." / ".." / "victim"),
    }

    result = store.gc(keep_recent=0)

    assert result["removed"] == []
    assert (victim / "keep").read_text() == "keep"
    assert {row["key"]: row["skipped_reason"] for row in result["skipped"]} == {key: "outside_store" for key in keys}
    assert set(store.load_index()["entries"]) == set(keys)


def test_gc_skips_symlinks_instead_of_following_them(tmp_path):
    store = AssetStore(tmp_path / "OperonSI-assets")
    (store.root / "resources").mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep").write_text("keep")
    escaping = store.root / "resources" / "s1-1.0.0"
    escaping.symlink_to(victim, target_is_directory=True)
    target = store.root / "resources" / "t1-1.0.0"
    target.mkdir()
    (target / "data").write_text("data")
    inside = store.root / "resources" / "s2-1.0.0"
    inside.symlink_to(target, target_is_directory=True)
    keys = {
        _register_path(store, _entry("s1"), escaping): "outside_store",
        _register_path(store, _entry("s2"), inside): "symlink",
    }

    result = store.gc(keep_recent=0)

    assert result["removed"] == []
    assert (victim / "keep").read_text() == "keep"
    assert escaping.is_symlink()
    assert (target / "data").read_text() == "data"
    assert inside.is_symlink()
    assert {row["key"]: row["skipped_reason"] for row in result["skipped"]} == keys
    assert set(store.load_index()["entries"]) == set(keys)


def test_gc_skips_missing_or_malformed_paths(tmp_path):
    store = AssetStore(tmp_path / "OperonSI-assets")
    document = store.load_index()
    document["entries"]["resource:m0:1.0.0:any"] = {
        "kind": "resource", "id": "m0", "version": "1.0.0", "platform": "any",
        "sha256": "m" * 64, "size": 0, "path": "", "references": [],
        "last_used_at": "2026-01-01T00:00:00+00:00",
    }
    store.save_index(document)

    result = store.gc(keep_recent=0)

    assert result["removed"] == []
    assert result["skipped"][0]["skipped_reason"] == "path_missing"
    assert "resource:m0:1.0.0:any" in store.load_index()["entries"]


def test_default_root_is_sibling_of_app_root(tmp_path):
    parent = tmp_path.resolve() / "OperonSI Studio"
    assert AssetStore.default_root(parent / "OperonSI") == parent / "OperonSI-assets"
