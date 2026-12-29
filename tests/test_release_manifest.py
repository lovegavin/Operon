"""Check the actual distribution against docs/protocol/operator-library.md."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

import pytest

from operon.capsules import validation
from runtime_assets import runtime_path
from scripts.build_studio_libraries import build
from scripts.build_operator_runtime import FILENAME, SHA256
from scripts.build_windows_setup import TABLE_WHEEL
from test_delivered_operator_inventory import _delivered


def test_release_files_and_scientific_coverage(tmp_path, record_property):
    out = tmp_path / "libraries"
    manifest = build(runtime_path(), out)
    sums = (out / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    assert len(sums) == len(manifest) == 25
    assert {p.name for p in out.iterdir()} == set(manifest) | {"SHA256SUMS.txt"}
    for line, name in zip(sums, sorted(manifest), strict=True):
        data = (out / name).read_bytes()
        digest = sha256(data).hexdigest()
        assert line == digest + "  " + name
        assert manifest[name] == dict(sha256=digest, bytes=len(data))
    assert manifest[FILENAME]["sha256"] == SHA256
    assert TABLE_WHEEL in manifest and "m49-regions.csv" in manifest
    rows = _delivered(sorted(out.glob("*.whl")))
    versions = {key[:2] for key in rows}
    assert rows.keys() == {key for key in validation._REVIEWED if key[:2] in versions}
    assert ("operon-association", "1.0.0") in versions
    assert ("operon-diagnostics", "1.0.0") in versions
    assert ("operon-agreement", "1.0.0") in versions
    assert ("operon-calibration", "1.0.0") in versions
    assert ("operon-grayscale", "1.0.0") in versions
    assert ("operon-similarity", "1.0.0") in versions
    assert ("operon-partial", "1.0.0") in versions
    assert ("operon-probability", "1.0.0") in versions
    assert ("operon-posthoc", "1.0.0") in versions
    assert ("operon-binomial", "1.0.0") in versions
    assert ("operon-alignment", "1.0.0") in versions
    assert ("operon-annotation", "1.0.0") in versions
    assert ("operon-glm", "1.0.0") in versions
    assert ("operon-forecast", "1.0.0") in versions
    assert len(versions) == 23
    assert Counter(r["role"] for r in rows.values()) == dict(reader=5, computation=108, writer=4)
    assert sum(len(r["comparisons"]) for r in rows.values()) == 812
    record_property("distribution", json.dumps(manifest))


def test_failed_build_does_not_publish_partial_output_or_replace_files(tmp_path):
    runtime = tmp_path / "invalid.zip"
    runtime.write_bytes(b"invalid")
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="runtime"):
        build(runtime, out)
    assert not out.exists()
    out.mkdir()
    (out / "prior").write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        build(runtime, out)
    assert (out / "prior").read_bytes() == b"keep"


def test_repository_download_links_follow_publisher_selection():
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    latest = "https://github.com/lovegavin/Operon/releases/latest"
    assert readme.count("(" + latest + ")") >= 2
    for name in ("Operon-zh-CN.html", "Operon-en.html", "Operon-Quickstart.zip"):
        assert f"({latest}/download/{name})" in readme
    for name in (FILENAME, TABLE_WHEEL, "docs/protocol/README.md"):
        assert name in readme
