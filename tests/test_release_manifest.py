"""Check the actual distribution against docs/protocol/operator-library.md."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from operonsi.capsules import validation
from operonsi.libraries import official
from runtime_assets import runtime_path
from scripts import build_studio_libraries as studio
from scripts.build_operator_runtime import FILENAME, SHA256
from scripts.build_studio_libraries import build
from scripts.build_windows_setup import TABLE_WHEEL
from test_delivered_operator_inventory import _delivered


def test_release_files_and_scientific_coverage(tmp_path, record_property):
    out = tmp_path / "libraries"
    manifest = build(runtime_path(), out)
    sums = (out / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    assert len(sums) == len(manifest) == 24
    assert {p.name for p in out.iterdir()} == set(manifest) | {"SHA256SUMS.txt"}
    for line, name in zip(sums, sorted(manifest), strict=True):
        data = (out / name).read_bytes()
        digest = sha256(data).hexdigest()
        assert line == digest + "  " + name
        assert manifest[name] == dict(sha256=digest, bytes=len(data))
    assert manifest[FILENAME]["sha256"] == SHA256
    assert TABLE_WHEEL not in manifest and "m49-regions.csv" not in manifest
    rows = _delivered(sorted(out.glob("*.whl")))
    versions = {key[:2] for key in rows}
    assert versions == {official.identity(name) for name in manifest if name != FILENAME}
    assert all(name.startswith("operonsi-") for name, _ in versions)
    assert rows.keys() == {key for key in validation._REVIEWED if key[:2] in versions}
    assert ("operonsi-association", "1.0.1") in versions
    assert ("operonsi-diagnostics", "1.0.0") in versions
    assert ("operonsi-agreement", "1.0.0") in versions
    assert ("operonsi-calibration", "1.0.0") in versions
    assert ("operonsi-grayscale", "1.0.0") in versions
    assert ("operonsi-similarity", "1.0.0") in versions
    assert ("operonsi-partial", "1.0.0") in versions
    assert ("operonsi-probability", "1.0.0") in versions
    assert ("operonsi-posthoc", "1.0.0") in versions
    assert ("operonsi-binomial", "1.0.0") in versions
    assert ("operonsi-alignment", "1.0.0") in versions
    assert ("operonsi-annotation", "1.0.0") in versions
    assert ("operonsi-glm", "1.0.0") in versions
    assert ("operonsi-forecast", "1.0.0") in versions
    assert ("operonsi-bivariate", "1.0.0") in versions
    assert len(versions) == 23 and len(rows) == 119
    assert Counter(r["role"] for r in rows.values()) == dict(reader=3, computation=114, writer=2)
    for op in ("matrix.read_mtx", "matrix.to_mtx"):
        assert len(rows[("operonsi-matrix", "1.3.2", op)]["comparisons"]) == 3
    assert sum(len(r["comparisons"]) for r in rows.values()) == 856
    record_property("distribution", json.dumps(manifest))


@pytest.mark.parametrize("name", ["tables", "operonsi-tables", "example"])
def test_unofficial_builder_is_rejected_before_packaging(tmp_path, monkeypatch, name):
    fake = SimpleNamespace(LIBRARY=dict(name=name, version="1.4.2"))
    monkeypatch.setattr(studio, "BUILDERS", (*studio.BUILDERS, fake))
    with pytest.raises(ValueError, match="official package"):
        build(tmp_path / "unneeded.zip", tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("fault", ["extra_asset", "swapped_identity"])
def test_unexpected_files_and_misnamed_wheels_leave_no_batch(tmp_path, monkeypatch, fault):
    seed, spatial = studio.BUILDERS[:2]

    def altered(folder):
        if fault == "extra_asset":
            (folder / "m49-regions.csv").write_bytes(b"unlisted data")
            return seed.build(folder)
        return spatial.build(folder).rename(folder / studio.builder_wheel(seed))

    monkeypatch.setattr(studio, "BUILDERS", (SimpleNamespace(LIBRARY=seed.LIBRARY, build=altered),))
    reason = "unexpected library files" if fault == "extra_asset" else "differs from library identity"
    with pytest.raises(ValueError, match=reason):
        build(runtime_path(), tmp_path / "out")
    assert not (tmp_path / "out").exists()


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
    latest = "https://github.com/lovegavin/OperonSI/releases/latest"
    assert readme.count("(" + latest + ")") >= 2
    assert readme.count("(https://github.com/lovegavin/OperonSI/releases/tag/operator-libraries)") == 2
    assert "/latest/download/" not in readme and "docs/protocol/README.md" in readme
