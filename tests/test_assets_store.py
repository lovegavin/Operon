"""Asset store layout, index, quota precheck and read-only hygiene."""

from __future__ import annotations

import os

import pytest

from operonsi.assets.errors import AssetError
from operonsi.assets.store import AssetStore


def _entry(kind="resource", asset_id="seqkit", version="1.0.0", size=10):
    return {"kind": kind, "id": asset_id, "version": version, "size": size, "sha256": "a" * 64, "platform": "any"}


def test_entry_path_layout(tmp_path):
    store = AssetStore(tmp_path)
    assert store.entry_path(_entry()).name == "seqkit-1.0.0"
    for entry in (_entry("interpreter"), {**_entry(), "interpreter": {"python": "3.11"}}):
        with pytest.raises(AssetError):
            store.entry_path(entry)
        with pytest.raises(AssetError):
            store.register(entry)
    assert not list(tmp_path.iterdir())
    assert store.entry_path(_entry("dependency-set")).parent.name == "dependencies"


def test_quota_precheck(tmp_path):
    store = AssetStore(tmp_path, quota_bytes=100)
    store.precheck([_entry(size=40), _entry(asset_id="b", size=40)])
    with pytest.raises(AssetError) as error:
        store.precheck([_entry(size=60), _entry(asset_id="b", size=60)])
    assert error.value.code == "asset_quota_exceeded"


def test_index_roundtrip(tmp_path):
    store = AssetStore(tmp_path)
    entry = _entry()
    store.register(entry, tree_sha256="b" * 64)
    record = store.lookup(entry["sha256"])
    assert record["id"] == "seqkit"
    assert store.load_index()["entries"]
    assert store.index_file.exists()


def test_ensure_clean_rejects_import_hooks(tmp_path):
    root = tmp_path / "asset"
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "sitecustomize.py").write_text("import os\n")
    (root / "lib" / "evil.pth").write_text("/tmp\n")
    with pytest.raises(AssetError) as error:
        AssetStore.ensure_clean(root)
    assert error.value.code == "asset_untrusted_content"
    AssetStore.ensure_clean(root, exec_bits=["lib/evil.pth", "lib/sitecustomize.py"])
    (root / "lib" / "sitecustomize.py").unlink()
    AssetStore.ensure_clean(root, exec_bits=["lib/evil.pth"])


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits are the enforcement on Linux")
def test_mark_and_assert_readonly(tmp_path):
    root = tmp_path / "asset"
    (root / "bin").mkdir(parents=True)
    payload = root / "bin" / "tool"
    payload.write_text("#!/bin/sh\n")
    with pytest.raises(AssetError) as error:
        AssetStore.assert_readonly(root)
    assert error.value.code == "asset_readonly"
    AssetStore.mark_readonly(root)
    AssetStore.assert_readonly(root)
