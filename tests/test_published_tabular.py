"""Verify the separate writer release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_tabular_library as tabular
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_table_receipt_matches_independent_writer(tmp_path):
    wheel = tabular.build(tmp_path)
    assert wheel.name == releases.TABULAR
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    assert receipt["verification"]["primary_per_method"] == 76
    assert receipt["verification"]["connected_readbacks"] == 48
    assert receipt["verification"]["exact_file_and_log"]
    assert set(inventory(tmp_path)) == {tabular.KEY}
    systems = {platform: dict(calls=76, comparisons=76) for platform in ("linux", "win32")}
    row = dict(candidate=list(tabular.KEY), fresh_execution=True, systems=systems)
    report = dict(independent_library=receipt, runs=receipt["runs"], regrouped={wheel.name: [row]})
    releases.check_batch(report, wheel.name)
    altered = deepcopy(report)
    altered["regrouped"][wheel.name][0]["candidate"][1] = "1.0.0-rc.1"
    with pytest.raises(ValueError, match="Missing or repeated"):
        releases.check_batch(altered, wheel.name)
    altered = deepcopy(report)
    altered["regrouped"][wheel.name][0]["systems"]["win32"]["comparisons"] -= 1
    with pytest.raises(ValueError, match="counts"):
        releases.check_batch(altered, wheel.name)
    for other in (releases.RATINGS, releases.ITEMS):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_TABULAR_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_writer_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_TABULAR_PUBLIC"])
    pin = "6d438660ad4ef0c086fa3ae670ac8f0a97d978d872176e30aedf12542595d968"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.TABULAR]
    assert report["previous_manifest_sha256"] == "b6be0c3f399344fec590fb0cb11a8407bce43e75b14234172f2831906e26e8e3"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.TABULAR}
    assert {releases.RATINGS, releases.ITEMS} <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 128 and len(staged["wheels"]) == 27
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in (releases.RATINGS, releases.ITEMS, releases.TABULAR):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
