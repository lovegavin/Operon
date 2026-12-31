"""Legacy trees stay untouched. See docs/protocol/README.md and capsule-run.md."""

import json

import pytest

from operonsi import root_modules


def _tree(root, version):
    entry = root / "trees" / version / "slots" / "1" / version / "entry.txt"
    entry.parent.mkdir(parents=True)
    entry.write_bytes(version.encode())
    return entry


def _snapshot(root):
    return {
        file.relative_to(root): (file.read_bytes(), file.stat().st_mtime_ns)
        for file in root.rglob("*") if file.is_file()
    }


@pytest.mark.parametrize("action", ["install", "upgrade", "uninstall"])
@pytest.mark.parametrize("target", ["existing", "absent"])
def test_no_change_or_selection_of_old_trees(tmp_path, action, target):
    trees = {}
    for version in ("6.0.0", "6.0.1"):
        entry = _tree(tmp_path, version)
        trees["old-" + version] = {"version": version, "path": str(entry.parents[3])}
    (tmp_path / "trees.json").write_text(json.dumps({"trees": trees}), encoding="utf-8")
    existing = tmp_path / "supplied"
    existing.mkdir()
    (existing / "entry").write_bytes(b"new")
    payload = existing if target == "existing" else tmp_path / "missing"
    before = _snapshot(tmp_path)
    ctx = {"root": tmp_path, "data": tmp_path / "data", "account": "owner", "role": "owner"}
    for selection in ({}, {"version": "6.0.0"}, {"tree_fp": "old-6.0.1"}, {"version": "6.0.2"}):
        result = root_modules.handle({
            "module": "slot-installer", "kind": action, "payload": str(payload), **selection,
        }, ctx)
        assert result["status"] == "failed" and result["code"] == "slot_retired"
        assert not {"path", "version", "tree_fp", "slots"}.intersection(result)
        assert _snapshot(tmp_path) == before
    assert not (tmp_path / "staging").exists()
