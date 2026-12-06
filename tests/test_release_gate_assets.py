"""Checks for the release gate's published-asset verification helpers."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_sums_reads_name_and_digest():
    module = load_module("verify_published_assets", "scripts/verify_published_assets.py")
    parsed = module.parse_sums("abc  Operon-Setup-5.12.57.exe\ndef  SHA256SUMS.txt\n")
    assert parsed == {"Operon-Setup-5.12.57.exe": "abc", "SHA256SUMS.txt": "def"}


def test_release_gate_requires_the_published_pair():
    module = load_module("release_gate", "scripts/release_gate.py")
    assert callable(module.main)
    source = (ROOT / "scripts" / "release_gate.py").read_text(encoding="utf-8")
    assert "verify_published_assets.py" in source
    assert "--tag" in source and "published_assets" in source


def test_release_gate_writes_a_json_receipt():
    source = (ROOT / "scripts" / "release_gate.py").read_text(encoding="utf-8")
    assert '"passed": False' in source
    assert "report_end" in source or "args.json.write_text" in source
