"""Materialisation: safe extraction, links, read-only store, ENOSPC."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import zipfile

import pytest

from operonsi.assets import materialize as materialize_module
from operonsi.assets.errors import AssetError
from operonsi.assets.materialize import materialize, tree_sha256
from operonsi.assets.store import AssetStore


@pytest.fixture()
def store(tmp_path):
    root = tmp_path / "assets"
    root.mkdir()
    yield AssetStore(root, quota_bytes=10**6)
    for item in [root, *root.rglob("*")]:
        try:
            item.chmod(item.stat().st_mode | stat.S_IWUSR | stat.S_IRUSR | stat.S_IXUSR)
        except FileNotFoundError:
            pass


def _entry(archive: bytes, unpack="zip", **overrides):
    entry = {
        "kind": "resource",
        "id": "tool",
        "version": "1.0.0",
        "platform": "any",
        "size": len(archive),
        "sha256": hashlib.sha256(archive).hexdigest(),
        "urls": [],
        "unpack": unpack,
    }
    entry.update(overrides)
    return entry


def _zip(tmp_path, name="tool.zip", members=None):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as bundle:
        for member, payload in (members or {"bin/tool": b"#!/bin/sh\necho hi\n"}).items():
            bundle.writestr(member, payload)
    return path.read_bytes()


def test_materialize_installs_readonly_and_indexes(store, tmp_path):
    archive = _zip(tmp_path)
    entry = _entry(archive)
    binary = tmp_path / "tool.zip"
    binary.write_bytes(archive)
    target = materialize(entry, binary, store, index=store.index)
    assert (target / "bin" / "tool").read_bytes().startswith(b"#!/bin/sh")
    record = store.lookup(entry["sha256"])
    assert record["tree_sha256"] == tree_sha256(target)
    if os.name != "nt":
        assert not (target / "bin" / "tool").stat().st_mode & stat.S_IWUSR
        AssetStore.assert_readonly(target)


def test_traversal_and_duplicate_members_are_rejected(store, tmp_path):
    archive = _zip(tmp_path, members={"../escape.txt": b"x"})
    binary = tmp_path / "tool.zip"
    binary.write_bytes(archive)
    with pytest.raises(AssetError) as error:
        materialize(_entry(archive), binary, store)
    assert error.value.code == "asset_archive_invalid"
    assert not (store.root / "resources" / "tool-1.0.0").exists()

    archive = _zip(tmp_path, name="dup.zip", members={"a.txt": b"1", "./a.txt": b"2"})
    binary = tmp_path / "dup.zip"
    binary.write_bytes(archive)
    with pytest.raises(AssetError) as error:
        materialize(_entry(archive), binary, store)
    assert error.value.code == "asset_archive_invalid"


def test_symlink_members_are_rejected(store, tmp_path):
    archive_path = tmp_path / "links.zip"
    with zipfile.ZipFile(archive_path, "w") as bundle:
        info = zipfile.ZipInfo("bin/link")
        info.external_attr = (0o120777 << 16)
        bundle.writestr(info, "../../etc/passwd")
    archive = archive_path.read_bytes()
    with pytest.raises(AssetError) as error:
        materialize(_entry(archive), archive_path, store)
    assert error.value.code == "asset_link_escape"


def test_untrusted_import_hooks_are_rejected_unless_declared(store, tmp_path):
    archive = _zip(tmp_path, name="hook.zip", members={"lib/sitecustomize.py": b"import os\n"})
    binary = tmp_path / "hook.zip"
    binary.write_bytes(archive)
    with pytest.raises(AssetError) as error:
        materialize(_entry(archive), binary, store)
    assert error.value.code == "asset_untrusted_content"
    target = materialize(_entry(archive, exec_bits=["lib/sitecustomize.py"]), binary, store)
    assert (target / "lib" / "sitecustomize.py").exists()


def test_links_must_stay_inside_the_asset(store, tmp_path):
    archive = _zip(tmp_path, name="link.zip")
    binary = tmp_path / "link.zip"
    binary.write_bytes(archive)
    with pytest.raises(AssetError) as error:
        materialize(
            _entry(archive, links=[{"path": "data/tool", "target": "../../usr/bin/tool", "mode": "copy"}]),
            binary,
            store,
        )
    assert error.value.code == "asset_link_escape"
    import hashlib

    tool = b"tool-binary"
    (store.root / "bin").mkdir(parents=True, exist_ok=True)
    (store.root / "bin" / "tool").write_bytes(tool)
    target = materialize(
        _entry(archive, links=[{
            "path": "data/tool", "target": "bin/tool", "mode": "copy",
            "target_sha256": hashlib.sha256(tool).hexdigest(),
        }]),
        binary,
        store,
    )
    assert (target / "data" / "tool").read_bytes() == tool


def test_disk_full_leaves_no_partial_tree(store, tmp_path, monkeypatch):
    archive = _zip(tmp_path, name="full.zip")
    binary = tmp_path / "full.zip"
    binary.write_bytes(archive)

    def boom(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(materialize_module, "extract", boom)
    with pytest.raises(AssetError) as error:
        materialize(_entry(archive), binary, store)
    assert error.value.code == "asset_quota_exceeded"
    leftovers = [item for item in store.root.iterdir() if item.name.startswith(".")]
    assert leftovers == []
    assert not (store.root / "resources" / "tool-1.0.0").exists()


@pytest.mark.parametrize("changes", [{"sha256": "0" * 64}, {"size": 1}])
def test_check_archive_before_unpacking_and_registering(store, tmp_path, changes, monkeypatch):
    raw = _zip(tmp_path)
    entry = _entry(raw, **changes)
    monkeypatch.setattr(materialize_module, "extract", lambda *a, **kw: pytest.fail("unexpected extraction"))
    with pytest.raises(AssetError) as rejected:
        materialize(entry, tmp_path / "tool.zip", store, index=store.index)
    assert rejected.value.code == "asset_signature_invalid"
    assert not store.entry_path(entry).exists() and not store.index.path.exists()


def test_failed_replacement_restores_readonly_tree_and_index(store, tmp_path, monkeypatch):
    raw = _zip(tmp_path, members={"data/rows": b"original"})
    entry = _entry(raw)
    target = materialize(entry, tmp_path / "tool.zip", store, index=store.index)
    mode, before = target.stat().st_mode, store.index.path.read_bytes()
    updated = _zip(tmp_path, members={"data/rows": b"updated"})
    replace = os.replace

    def interrupted(src, dst):
        if dst == target and src.name == "tree":
            raise OSError(errno.ENOSPC, "disk full")
        return replace(src, dst)

    monkeypatch.setattr(os, "replace", interrupted)
    with pytest.raises(AssetError) as rejected:
        materialize(_entry(updated), tmp_path / "tool.zip", store, index=store.index, force=True)
    assert rejected.value.code == "asset_quota_exceeded"
    assert (target / "data/rows").read_bytes() == b"original"
    assert target.stat().st_mode == mode and store.index.path.read_bytes() == before
    assert not list(store.root.glob(".tool-*"))
