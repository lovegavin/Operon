import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operonsi.capsule.errors import CapsuleError
from operonsi.capsule.inputs import collect_operator_slice, migrate_inputs


def test_inputs_are_copied_once(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("hello", encoding="utf-8")
    manifest = migrate_inputs({"node-1": {"a.txt": str(source / "a.txt")}},
                              dest=str(tmp_path / "capsule" / "inputs"))
    assert manifest["node-1"]["files"][0]["sha256"]
    assert (tmp_path / "capsule" / "inputs" / "node-1" / "a.txt").exists()


def test_conflicting_pre_existing_input_is_rejected(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("new", encoding="utf-8")
    dest = tmp_path / "inputs"
    (dest / "node-1").mkdir(parents=True)
    (dest / "node-1" / "a.txt").write_text("old", encoding="utf-8")
    with pytest.raises(CapsuleError) as info:
        migrate_inputs({"node-1": {"a.txt": str(source / "a.txt")}}, dest=str(dest))
    assert info.value.code == "capsule_path_rejected"


def test_symlinks_are_resolved_by_content(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    real = source / "real.bin"
    real.write_bytes(b"data")
    link = source / "link.bin"
    os.symlink(real, link)
    manifest = migrate_inputs({"node-1": {"link.bin": str(link)}},
                              dest=str(tmp_path / "c1"),
                              link_roots=[str(source)])
    record = manifest["node-1"]["files"][0]
    assert record["sha256"] == __import__("hashlib").sha256(b"data").hexdigest()
    copied = tmp_path / "c1" / "node-1" / "link.bin"
    assert copied.read_bytes() == b"data"
    assert not copied.is_symlink()


def test_link_outside_allowed_roots_is_rejected(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"secret")
    link = source / "link.bin"
    os.symlink(outside, link)
    with pytest.raises(CapsuleError) as info:
        migrate_inputs({"node-1": {"link.bin": str(link)}}, dest=str(tmp_path / "c1"),
                       link_roots=[str(source)])
    assert info.value.code == "capsule_path_rejected"


def test_symlink_outside_default_root_is_rejected(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"secret")
    (source / "link.bin").symlink_to(outside)
    with pytest.raises(CapsuleError) as info:
        migrate_inputs({"node-1": {"link.bin": str(source / "link.bin")}},
                       dest=str(tmp_path / "c1"))
    assert info.value.code == "capsule_path_rejected"


def test_hard_link_is_copied_not_materialised(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    first = source / "a.bin"
    first.write_bytes(b"hard")
    os.link(first, source / "b.bin")
    manifest = migrate_inputs(
        {"node-1": {"a.bin": str(first), "b.bin": str(source / "b.bin")}},
        dest=str(tmp_path / "capsule" / "inputs"),
    )
    assert len(manifest["node-1"]["files"]) == 2
    copy = tmp_path / "capsule" / "inputs" / "node-1" / "b.bin"
    assert copy.stat().st_nlink == 1


def test_operator_slice_excludes_caches(tmp_path):
    package = tmp_path / "library" / "demo"
    (package / "__pycache__").mkdir(parents=True)
    (package / "operator.py").write_text("CODE = 1", encoding="utf-8")
    (package / "operator.pyc").write_bytes(b"\x00")
    (package / "__pycache__" / "operator.pyc").write_bytes(b"\x00")
    (package / "operator.json").write_text("{}", encoding="utf-8")
    slice_ = collect_operator_slice(str(tmp_path / "library"), ["demo"])
    assert sorted(slice_["demo"]) == ["operator.json", "operator.py"]
