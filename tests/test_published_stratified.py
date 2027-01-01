"""Verify the stratified release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_stratified_library as strata
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_stratified_receipt_covers_both_operators(tmp_path):
    wheel = strata.build(tmp_path)
    assert wheel.name == releases.STRATIFIED
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 68 and checks["high_precision_per_method"] == 28
    assert checks["additional_examples_per_method"] == 5 and checks["writer_readbacks_per_method"] == 54
    assert checks["connected_readbacks_per_method"] == 28 and checks["binary_tables_per_method"] == 256
    assert checks["binary_rejected"] == dict(woolf_test=207, mantel_haenszel=225)
    assert checks["rejected_cases"] == dict(woolf_test=52, mantel_haenszel=60)
    assert checks["max_relative_tail"] <= checks["relative_tail_limit"]
    assert checks["max_boundary_relative"] <= checks["boundary_relative_limit"]
    assert checks["old_only"] == dict(woolf_test=23, mantel_haenszel=41)
    assert checks["new_only"] == dict(woolf_test=0, mantel_haenszel=1)
    assert checks["legacy_overflow_returned"] == checks["legacy_overflow_rejection"] == 1
    assert checks["vcd_zero_with_nonzero_upper"] == 5 and checks["raw_total_differences"] == 20
    assert checks["legacy_binary32_differences_per_method"] == 72 and checks["legacy_nonfinite"] == 2
    assert checks["legacy_positive_tails_rounded_to_zero"] == 1
    for key, difference in checks["max_abs_reference"].items():
        assert 0 < difference <= checks["tolerance"][key]
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-stratified", "1.0.0", "stratified." + k)
            for k in ("woolf_test", "mantel_haenszel")}
    assert set(inventory(tmp_path)) == keys
    rows = [dict(candidate=list(k), fresh_execution=True,
                 systems={s: dict(calls=68, comparisons=68) for s in ("linux", "win32")})
            for k in sorted(keys)]
    report = dict(independent_library=receipt, runs=receipt["runs"], regrouped={wheel.name: rows})
    releases.check_batch(report, wheel.name)
    for invalid in (rows[:1], rows[:1] * 2):
        with pytest.raises(ValueError, match="Missing or repeated"):
            releases.check_batch(dict(report, regrouped={wheel.name: invalid}), wheel.name)
    altered = deepcopy(report)
    altered["regrouped"][wheel.name][1]["systems"]["win32"]["comparisons"] -= 1
    with pytest.raises(ValueError, match="counts"):
        releases.check_batch(altered, wheel.name)
    for other in (releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
                  releases.EVENT_HISTORY, releases.MULTIVARIATE):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_STRATIFIED_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_stratified_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_STRATIFIED_PUBLIC"])
    pin = "aad9ebbd02d4fa9173eaf75f1943b8356120c1d69bc1d97c6fca273a49a8d45a"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.STRATIFIED]
    assert report["previous_manifest_sha256"] == "593f92d7a7c9b2f05034b9181fa9f9ed0653189947d74057d253f4a60cc2a97f"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.STRATIFIED}
    prior = {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
             releases.EVENT_HISTORY, releases.MULTIVARIATE}
    assert prior <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 136 and len(staged["wheels"]) == 31
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in prior | {releases.STRATIFIED}:
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
