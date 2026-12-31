"""Startup cleanup only removes staging leftovers, never an installed tree."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi.installation_maintenance import installation_root, prune_versions  # noqa: E402


def _installation(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "installation.json").write_text(
        json.dumps({"version": "6.0.0", "current": "versions/6.0.0-tf-a"}), encoding="utf-8")
    for name in ("6.0.0-tf-a", "6.0.0-tf-b", ".install-dead", ".prune-old"):
        (tmp_path / "versions" / name).mkdir(parents=True)
        (tmp_path / "versions" / name / "marker.txt").write_text(name, encoding="utf-8")
    return tmp_path


def test_prune_removes_only_staging_leftovers(tmp_path):
    root = _installation(tmp_path)
    removed = prune_versions(root)
    assert sorted(removed) == [".install-dead", ".prune-old"]
    assert sorted(p.name for p in (root / "versions").iterdir()) == ["6.0.0-tf-a", "6.0.0-tf-b"]


def test_retired_tree_is_never_removed(tmp_path):
    root = _installation(tmp_path)
    (root / "trees.json").write_text(json.dumps({"trees": {}}), encoding="utf-8")
    assert prune_versions(root) == [".install-dead", ".prune-old"]
    assert (root / "versions" / "6.0.0-tf-b" / "marker.txt").is_file()


def test_data_receipt_locates_the_root(tmp_path):
    root = _installation(tmp_path)
    assert installation_root(root / "versions" / "6.0.0-tf-a") == root


def test_release_marker_does_not_masquerade_as_the_root(tmp_path):
    root = _installation(tmp_path)
    (root / "versions" / "6.0.0-tf-a" / "operonsi-install.json").write_text("{}", encoding="utf-8")
    assert installation_root(root / "versions" / "6.0.0-tf-a") == root
