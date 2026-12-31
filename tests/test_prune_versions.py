"""Startup pruning keeps installed trees and removes only staging leftovers."""
import json
import os

from operonsi.installation_maintenance import prune_versions


def test_prune_keeps_retired_tree_and_drops_staging(tmp_path):
    versions = tmp_path / "versions"
    for name in ("6.0.0-tf-aaaa", "5.13.0-tf-bbbb", ".install-abc123"):
        (versions / name).mkdir(parents=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "installation.json").write_text(
        json.dumps({"current": "versions/6.0.0-tf-aaaa"}), encoding="utf-8")

    removed = prune_versions(tmp_path)

    assert removed == [".install-abc123"]
    assert (versions / "6.0.0-tf-aaaa").is_dir()
    assert (versions / "5.13.0-tf-bbbb").is_dir()
    assert not (versions / ".install-abc123").exists()
