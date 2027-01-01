"""Verify the Rainbow regression release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_linearity_library as linearity
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_linearity_receipt_covers_the_rainbow_test(tmp_path):
    wheel = linearity.build(tmp_path)
    assert wheel.name == releases.LINEARITY
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 68 and checks["additional_examples_per_method"] == 7
    assert checks["connected_examples"] == 52 and checks["writer_readbacks_per_method"] == 62
    assert checks["binary_tables"] == 256 and checks["zero_residual_rejections"] == 32
    assert checks["rejected_cases"] == 76 and checks["old_only"] == 27 and checks["new_only"] == 0
    assert checks["legacy_binary32_differences"] == 74 and checks["old_nonfinite_returned"] == 1
    assert checks["precision_boundaries"] == 36 and checks["upper_tail_underflow"] == 2
    assert checks["statsmodels_default_center"] == 39 and checks["differing_intervals"] == 7
    assert checks["reference_zero_pivot"] == 1 and checks["max_abs_reference"] <= checks["tolerance"]
    assert checks["max_relative_tail"] <= checks["relative_tail_limit"]
    assert checks["max_boundary_relative_tail"] <= 2e-10
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-linearity", "1.0.0", "linearity.rainbow_test")}
    assert set(inventory(tmp_path)) == keys
    rows = [dict(candidate=list(k), fresh_execution=True,
                 systems={s: dict(calls=68, comparisons=68) for s in ("linux", "win32")})
            for k in sorted(keys)]
    report = dict(independent_library=receipt, runs=receipt["runs"], regrouped={wheel.name: rows})
    releases.check_batch(report, wheel.name)
    for invalid in ([], rows * 2):
        with pytest.raises(ValueError, match="Missing or repeated"):
            releases.check_batch(dict(report, regrouped={wheel.name: invalid}), wheel.name)
    altered = deepcopy(report)
    altered["regrouped"][wheel.name][0]["systems"]["win32"]["comparisons"] -= 1
    with pytest.raises(ValueError, match="counts"):
        releases.check_batch(altered, wheel.name)
    for other in (releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
                  releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED, releases.ORDERED, releases.RANKED):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_LINEARITY_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_linearity_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_LINEARITY_PUBLIC"])
    pin = "80e2ab926e131b937824ad13b841d9c1838ee18886afb22783967705e3eaed31"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.LINEARITY]
    assert report["previous_manifest_sha256"] == "216d116ff050189f2f05b09aec34e3c68f751189c737b50272bc133ed4ee7f08"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.LINEARITY}
    prior = {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
             releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED, releases.ORDERED, releases.RANKED}
    assert prior <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 139 and len(staged["wheels"]) == 34
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in prior | {releases.LINEARITY}:
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
