"""Cumulative wheel staging checks for docs/protocol/operator-library.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

import pytest

from operon.capsules import interpreter, validation
from operon.libraries.manifest import operator_entries
from operon.libraries.package import file_sha256, read_library_wheel
from scripts import stage_library_set as release
from scripts.build_windows_setup import build_table_wheel


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    if supplied := os.getenv("OPERON_RELEASED_WHEELS"):
        return Path(supplied), os.environ["OPERON_RELEASED_MANIFEST_SHA256"]
    root = tmp_path_factory.mktemp("baseline")
    folder = build_table_wheel(root).parent
    grouped = {"operon-" + k for members in release.GROUPS.values() for k in members}
    for builder in release.BUILDERS:
        if builder.LIBRARY["name"] not in grouped:
            builder.build(folder)
    checks = folder / "SHA256SUMS.txt"
    checks.write_bytes("".join(f"{file_sha256(f)}  {f.name}\n" for f in sorted(folder.glob("*.whl"))).encode())
    return folder, file_sha256(checks)


def test_cumulative_preview(baseline, tmp_path, record_property):
    released, pin = baseline
    out = tmp_path / "candidates"
    report = release.stage(released, pin, out)
    assert not report["make_latest"] and not report["published"] and not report["release_ready"]
    assert not report["acceptance"] and json.loads((out / "inventory.json").read_bytes()) == report
    assert len(report["retained"]) == 10 and len(report["wheels"]) == 13
    assert set(report["wheels"]) == {p.name for p in out.glob("*.whl")}
    assert set(p.name for p in out.iterdir()) == set(report["wheels"]) | {"inventory.json", "SHA256SUMS.txt"}
    for line in (out / "SHA256SUMS.txt").read_text().splitlines():
        digest, name = line.split("  ")
        assert file_sha256(out / name) == digest
    for name, digest in report["retained"].items():
        assert digest == file_sha256(released / name) == report["wheels"][name]
        assert (released / name).read_bytes() == (out / name).read_bytes()
    components = {m.LIBRARY["name"]: m for m in release.BUILDERS}
    originals = {}
    for group in release._plan(report["retained"]).values():
        for module in group:
            package = read_library_wheel(module.build(tmp_path / "originals"))
            for meta, entry, _ in operator_entries(package["manifest"], package["files"]):
                key = meta["library_id"], meta["library_version"], meta["operator_id"]
                originals[key] = (meta, package["files"][entry], validation.companions(package["files"], entry),
                                  package["digest"])
    assert len(components) == 22 and len(originals) == 32
    counts = {}
    for filename, mapping in report["regrouped"].items():
        package = read_library_wheel(out / filename)
        assert package["digest"] == report["wheels"][filename]
        assert package["version"] == release.CANDIDATE
        counts[package["name"]] = len(mapping)
        files = package["files"]
        for row, (meta, entry, _) in zip(mapping, operator_entries(package["manifest"], files), strict=True):
            old, body, previous, digest = originals.pop(tuple(row["component"]))
            assert not row["fresh_execution"] and digest == row["component_sha256"]
            key = meta["library_id"], meta["library_version"], meta["operator_id"]
            assert tuple(row["candidate"]) == key and not interpreter.has_approved_identity(key)
            assert meta == dict(old, library_id=key[0], library_version=key[1])
            assert files[entry] == body and sha256(body).hexdigest() == row["source_sha256"]
            parts = validation.companions(files, entry)
            assert parts["asset-plan.json"] == previous["asset-plan.json"]
            assert parts["operator.md"].split(b"\n", 1)[1] == previous["operator.md"].split(b"\n", 1)[1]
            assert json.loads(parts["validation.json"])["cases"] == json.loads(previous["validation.json"])["cases"]
            validation.check_files(key, (meta, body.decode()), parts)
    assert not originals
    assert counts == {"operon-preparation": 4, "operon-inference": 12, "operon-modeling": 16}
    with pytest.raises(FileExistsError):
        release.stage(released, pin, out)
    record_property("inventory", json.dumps(report, sort_keys=True))


def test_previous_wheels_cannot_be_lost_or_rebound(baseline):
    previous = release._prior(*baseline)
    with pytest.raises(ValueError, match="complete build"):
        release._plan(set(previous) - {release.TABLE_WHEEL})
    with pytest.raises(ValueError, match="already published"):
        release._plan(set(previous) | {release._wheel(release.BUILDERS[-1])})


def test_pinned_release_is_verified_before_staging(baseline, tmp_path):
    folder, pin = baseline
    source = tmp_path / "previous"
    source.mkdir()
    for p in [folder / "SHA256SUMS.txt", *folder.glob("*.whl")]:
        shutil.copyfile(p, source / p.name)
    output = tmp_path / "partial"
    with pytest.raises(ValueError, match="supplied digest"):
        release.stage(source, "0" * 64, output)
    (source / release.TABLE_WHEEL).write_bytes(b"bad")
    with pytest.raises(ValueError, match="changed previous wheel"):
        release.stage(source, pin, output)
    assert not output.exists()
