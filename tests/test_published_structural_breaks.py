"""Verify the Chow regression release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_structural_breaks_library as structural_breaks
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_structural_breaks_receipt_covers_the_chow_test(tmp_path):
    wheel = structural_breaks.build(tmp_path)
    assert wheel.name == releases.STRUCTURAL_BREAKS
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 76 and checks["additional_examples_per_method"] == 7
    assert checks["connected_examples"] == checks["writer_readbacks_per_method"] == 70
    assert checks["binary_tables"] == 256 and checks["zero_residual_rejections"] == 4
    assert checks["rejected_cases"] == 84 and checks["old_only"] == 12 and checks["new_only"] == 0
    assert checks["old_only_interface"] == checks["old_only_numeric_conversion"] == 2
    assert checks["old_only_metadata"] == 8 and checks["legacy_platform_differences"] == 78
    assert checks["precision_boundaries"] == 52 and checks["upper_tail_underflow"] == 2
    assert checks["quantized_predictor_cases"] == 4 and checks["multiple_predictors"] == 43
    assert checks["incomplete_inputs"] == 20 and checks["omitted_rows"] == 41
    assert checks["rounding_ties"] == 18 and checks["transposed"] == 28
    assert checks["direct_r_p_zero"] == checks["missing_nested_f"] == 1
    assert checks["max_abs_reference"] <= checks["tolerance"] == 2e-8
    assert checks["max_relative_tail"] <= checks["relative_tail_limit"] == 1e-9
    assert checks["max_boundary_relative_tail"] <= 2e-10
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-structural-breaks", "1.0.0", "structural_breaks.chow_test")}
    assert set(inventory(tmp_path)) == keys
    rows = [dict(candidate=list(k), fresh_execution=True,
                 systems={s: dict(calls=76, comparisons=76) for s in ("linux", "win32")})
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
                  releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED, releases.ORDERED, releases.RANKED,
                  releases.LINEARITY):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_STRUCTURAL_BREAKS_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_structural_breaks_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_STRUCTURAL_BREAKS_PUBLIC"])
    pin = "39ed4e7ee586efbb664fbc24a94f3e084847259fa41c30f0e4c9b65ad558cd26"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.STRUCTURAL_BREAKS]
    assert report["previous_manifest_sha256"] == "80e2ab926e131b937824ad13b841d9c1838ee18886afb22783967705e3eaed31"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.STRUCTURAL_BREAKS}
    prior = {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
             releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED, releases.ORDERED, releases.RANKED,
                  releases.LINEARITY}
    assert prior <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 140 and len(staged["wheels"]) == 35
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in prior | {releases.STRUCTURAL_BREAKS}:
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
