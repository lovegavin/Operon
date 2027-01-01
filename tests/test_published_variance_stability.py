"""Verify the Goldfeld-Quandt release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_variance_stability_library as variance_stability
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_variance_stability_receipt_covers_the_goldfeld_quandt(tmp_path):
    wheel = variance_stability.build(tmp_path)
    assert wheel.name == releases.VARIANCE_STABILITY
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 76 and checks["additional_examples_per_method"] == 7
    assert checks["connected_examples"] == checks["writer_readbacks_per_method"] == 70
    assert checks["binary_tables"] == 256 and checks["binary_directions"] == 768
    assert checks["rejected_cases"] == 80 and checks["old_only"] == 25 and checks["new_only"] == 0
    assert checks["zero_denominator_rejections"] == 96 and checks["zero_numerator"] == 84
    assert checks["legacy_platform_differences"] == 65 and checks["legacy_binary32_differences"] == 83
    assert checks["precision_boundaries"] == 144 and checks["tail_underflow"] == 14
    assert checks["subnormal_fixed"] == 4 and checks["remaining_subnormal_differences"] == 0
    assert checks["exact_f44"] == 48 and checks["exact_improved"] == 20 and checks["exact_rounded_zero"] == 11
    assert checks["unequal_lengths"] == 60 and checks["reversed_one_sided"] == 42
    assert checks["statsmodels_outside_absolute"] == 41 and checks["max_unmatched_statsmodels"] > 0.07
    assert checks["qr_zero_pivots"] == 253 and checks["qr_original_checks"] == 51
    assert checks["incomplete_inputs"] == 16 and checks["omitted_rows"] == 18 and checks["ties"] == 32
    assert checks["transposed"] == 23
    assert checks["max_abs_reference"] <= checks["tolerance"] == 2e-9
    assert checks["max_relative_tail"] <= checks["relative_tail_limit"] == 1e-9
    assert checks["max_boundary_relative_tail"] <= 2e-10
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-variance-stability", "1.0.0", "variance_stability.goldfeld_quandt")}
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
                  releases.LINEARITY, releases.STRUCTURAL_BREAKS):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_VARIANCE_STABILITY_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_variance_stability_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_VARIANCE_STABILITY_PUBLIC"])
    pin = "f1775b39fbfbdc812fa1245adf27d84e02cc0afd334b66352f76de1f03f6f418"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.VARIANCE_STABILITY]
    assert report["previous_manifest_sha256"] == "39ed4e7ee586efbb664fbc24a94f3e084847259fa41c30f0e4c9b65ad558cd26"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.VARIANCE_STABILITY}
    prior = {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
             releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED, releases.ORDERED, releases.RANKED,
             releases.LINEARITY, releases.STRUCTURAL_BREAKS}
    assert prior <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 141 and len(staged["wheels"]) == 36
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in prior | {releases.VARIANCE_STABILITY}:
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
