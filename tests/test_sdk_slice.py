"""SDK slice builder: deterministic tree hash and per-file manifest (SLOT-ABI-v1 §5)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("build_sdk_slice", ROOT / "scripts" / "build_sdk_slice.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _source(tmp_path, body="VERSION = '1'\n"):
    source = tmp_path / "sdk-src"
    (source / "operonsi_sdk").mkdir(parents=True, exist_ok=True)
    (source / "operonsi_sdk" / "__init__.py").write_text(body, encoding="utf-8")
    (source / "operonsi_sdk" / "steps.py").write_text("class Step:\n    pass\n", encoding="utf-8")
    return source


def test_build_is_deterministic_and_hashes_every_file(tmp_path):
    module = _load()
    source = _source(tmp_path)
    first = module.build(source, tmp_path / "out1", "6.0.0", "1")
    second = module.build(source, tmp_path / "out2", "6.0.0", "1")
    assert first["schema"] == "sdk-slice/1"
    assert first["sdk_tree_sha256"] == second["sdk_tree_sha256"]
    assert set(first["files"]) == {"operonsi_sdk/__init__.py", "operonsi_sdk/steps.py", "shims/README.md"}
    for rel, digest in first["files"].items():
        payload = (tmp_path / "out1" / rel).read_bytes()
        assert digest == hashlib.sha256(payload).hexdigest()


def test_tree_hash_changes_with_content(tmp_path):
    module = _load()
    original = module.build(_source(tmp_path), tmp_path / "a", "6.0.0", "1")
    changed = module.build(_source(tmp_path, "VERSION = '2'\n"), tmp_path / "b", "6.0.0", "1")
    assert original["sdk_tree_sha256"] != changed["sdk_tree_sha256"]


def test_manifest_is_written_and_readable(tmp_path):
    module = _load()
    manifest = module.build(_source(tmp_path), tmp_path / "out", "6.0.0", "1")
    stored = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert stored["sdk_tree_sha256"] == manifest["sdk_tree_sha256"]
    assert stored["slot_abi"] == "1" and stored["sdk_version"] == "6.0.0"


def test_missing_sdk_package_is_rejected(tmp_path):
    module = _load()
    with pytest.raises(SystemExit):
        module.build(tmp_path, tmp_path / "out", "6.0.0", "1")
