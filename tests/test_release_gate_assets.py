"""Checks for the release gate's published-asset verification helpers."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_sums_reads_name_and_digest():
    module = load_module("verify_published_assets", "scripts/verify_published_assets.py")
    parsed = module.parse_sums("abc  OperonSI-Setup-5.12.57.exe\ndef  SHA256SUMS.txt\n")
    assert parsed == {"OperonSI-Setup-5.12.57.exe": "abc", "SHA256SUMS.txt": "def"}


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


def test_ci_runs_current_packaging_and_resolves_every_named_test():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    cases = set(re.findall(r"tests/[\w/]+\.py(?:::\w+)?", workflow))
    assert {"tests/test_packaging.py", "tests/test_release_gate_assets.py"} <= cases
    for case in sorted(cases):
        relative, _, selected = case.partition("::")
        file = ROOT / relative
        assert file.is_file(), relative
        if selected:
            definitions = ast.parse(file.read_text(encoding="utf-8-sig")).body
            assert selected in {item.name for item in definitions if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}


def test_delivery_uses_an_independent_server_digest_and_keeps_the_runtime_pin():
    raw = (ROOT / ".github/workflows/release-delivery.yml").read_text(encoding="utf-8")
    workflow = yaml.load(raw, Loader=yaml.BaseLoader)
    field = workflow["on"]["workflow_dispatch"]["inputs"]["server_sha256"]
    assert field["required"] == "true" and field["type"] == "string"
    job = workflow["jobs"]["linux-delivery"]
    assert job["env"]["SERVER_SHA256"] == "${{ inputs.server_sha256 }}"
    download, verify = [step["run"] for step in job["steps"] if "run" in step]
    assert download.index("^[0-9a-fA-F]{64}$") < download.index("curl ")
    assert "--output delivery-input/server.zip" in download
    assert '--archive delivery-input/server.zip --sha256 "$SERVER_SHA256"' in verify
    assert "--runtime-sha256 e84da4b01a4017222ed3d172f4ba261c930cca40b7db5d6ad97149a41b98a14c" in verify
    assert "release-transfer.json" not in raw


@pytest.mark.parametrize("bad", ["", "a" * 63, "a" * 65, "1" * 63 + "g", "2" * 64 + "\n", "５" * 64])
def test_delivery_requires_exact_sha256_text(bad):
    checker = load_module("verify_server_delivery", "scripts/acceptance/verify_server_delivery.py")
    with pytest.raises(argparse.ArgumentTypeError):
        checker._sha256(bad)


def test_delivery_measures_both_streams_and_rewinds_the_verified_archive():
    checker = load_module("verify_server_delivery", "scripts/acceptance/verify_server_delivery.py")
    archive, runtime = io.BytesIO(b"server bytes"), io.BytesIO(b"runtime bytes")
    expected = hashlib.sha256(archive.getvalue()).hexdigest()
    runtime_pin = hashlib.sha256(runtime.getvalue()).hexdigest()
    report = {}
    checker._verify_inputs(archive, runtime, checker._sha256(expected.upper()), runtime_pin, report)
    assert report == {"archive_sha256": expected, "runtime_sha256": runtime_pin}
    assert archive.read() == b"server bytes"


@pytest.mark.parametrize("changed", ["archive", "runtime"])
def test_delivery_mismatch_writes_evidence_before_extraction_or_installation(tmp_path, monkeypatch, changed):
    checker = load_module("verify_server_delivery", "scripts/acceptance/verify_server_delivery.py")
    monkeypatch.setattr(checker, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(checker, "subprocess", SimpleNamespace(run=lambda *a, **kw: pytest.fail("unexpected process")))
    archive, runtime = tmp_path / "server.zip", tmp_path / "runtime.tar.gz"
    archive.write_bytes(b"candidate ZIP placeholder")
    runtime.write_bytes(b"pinned runtime placeholder")
    expected = {"archive": hashlib.sha256(archive.read_bytes()).hexdigest(),
                "runtime": hashlib.sha256(runtime.read_bytes()).hexdigest()}
    expected[changed] = "0" * 64
    work = tmp_path / "work"
    result = checker.main(["--archive", str(archive), "--sha256", expected["archive"],
                           "--runtime", str(runtime), "--runtime-sha256", expected["runtime"], "--work", str(work)])
    assert result == 1
    report = json.loads((work / "report.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed" and report["commands"] == []
    assert "SHA-256 mismatch" in report["error"]
    assert report["expected_" + changed + "_sha256"] != report[changed + "_sha256"]
    assert report["archive_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert report["runtime_sha256"] == hashlib.sha256(runtime.read_bytes()).hexdigest()
    assert not (work / "delivery").exists() and not (work / "installation").exists()
