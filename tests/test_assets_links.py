import hashlib
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operonsi.assets.errors import AssetError
from operonsi.assets.materialize import _materialize_link


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_link_copies_a_sha_pinned_store_file(tmp_path):
    root = tmp_path / "store"
    (root / "resources" / "demo").mkdir(parents=True)
    (root / "resources" / "demo" / "data.bin").write_bytes(b"payload")
    stage = tmp_path / "stage"
    stage.mkdir()
    _materialize_link(stage, {
        "path": "data/link.bin",
        "target": "resources/demo/data.bin",
        "target_sha256": _digest(b"payload"),
        "mode": "copy",
    }, store_root=root)
    assert (stage / "data" / "link.bin").read_bytes() == b"payload"


def test_link_escape_is_rejected(tmp_path):
    root = tmp_path / "store"
    root.mkdir()
    (tmp_path / "outside.bin").write_bytes(b"secret")
    stage = tmp_path / "stage"
    stage.mkdir()
    with pytest.raises(AssetError) as info:
        _materialize_link(stage, {
            "path": "link.bin",
            "target": "../outside.bin",
            "target_sha256": _digest(b"secret"),
            "mode": "copy",
        }, store_root=root)
    assert info.value.code == "asset_link_escape"


def test_link_digest_mismatch_is_rejected(tmp_path):
    root = tmp_path / "store"
    (root / "resources").mkdir(parents=True)
    (root / "resources" / "data.bin").write_bytes(b"payload")
    stage = tmp_path / "stage"
    stage.mkdir()
    with pytest.raises(AssetError) as info:
        _materialize_link(stage, {
            "path": "link.bin",
            "target": "resources/data.bin",
            "target_sha256": "0" * 64,
            "mode": "copy",
        }, store_root=root)
    assert info.value.code == "asset_link_invalid"


def test_symlink_mode_resolves_inside_the_store(tmp_path):
    root = tmp_path / "store"
    (root / "resources").mkdir(parents=True)
    target = root / "resources" / "data.bin"
    target.write_bytes(b"payload")
    stage = tmp_path / "stage"
    stage.mkdir()
    _materialize_link(stage, {
        "path": "link.bin",
        "target": "resources/data.bin",
        "target_sha256": _digest(b"payload"),
        "mode": "symlink",
    }, store_root=root)
    created = stage / "link.bin"
    assert created.is_symlink()
    assert created.resolve() == target.resolve()
