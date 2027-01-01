"""Verify the variance ratio release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_variance_comparison_library as variance_comparison
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_variance_comparison_receipt_covers_the_variance_ratio(tmp_path):
    wheel = variance_comparison.build(tmp_path)
    assert wheel.name == releases.VARIANCE_COMPARISON
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 156 and checks["distinct_primary_inputs"] == 78
    assert checks["additional_examples_per_method"] == 7 and checks["unbounded_upper_exports"] == 12
    assert checks["connected_examples"] == checks["writer_readbacks_per_method"] == 68
    assert checks["rejected_cases"] == 119 and checks["old_only"] == 35 and checks["new_only"] == 0
    assert checks["legacy_platform_differences"] == 6 and checks["transposed"] == 29
    assert checks["precision_boundaries"] == 378 and checks["regular_endpoints"] == 124
    assert checks["boundary_endpoints"] == 504 and checks["exact_probabilities"] == 186
    assert checks["exact_endpoints"] == 148 and checks["midpoint_corrections"] == 2
    assert checks["underflow"] == checks["subnormal"] == 18
    assert checks["unequal_lengths"] == 71 and checks["incomplete_inputs"] == 23 and checks["omitted_rows"] == 39
    assert checks["r_stress_match"] == 249 and checks["r_stress_finite_differences"] == 78
    assert checks["r_stress_nonfinite"] == 51 and checks["r_adjusted_matches"] == 89
    assert checks["r_adjusted_new_differences"] == 6 and checks["r_adjusted_differences"] == 46
    assert max(checks["max_abs_reference"], checks["max_abs_scipy"]) <= checks["tolerance"] == 2e-8
    assert checks["max_relative"] <= checks["relative_limit"] == 1e-9
    assert checks["max_inverted_tail_relative"] <= checks["boundary_relative_limit"] == 2e-11
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-variance-comparison", "1.0.0", "variance_comparison.variance_ratio")}
    assert set(inventory(tmp_path)) == keys
    from scripts.verify_operator_assets import operators

    (meta, files), = operators(wheel)
    cases = json.loads(files["validation.json"])["cases"]
    paired = {}
    for case in cases:
        key, target = case["input"]["key"], case["reference"]["implementation"]
        assert target not in paired.setdefault(key, {})
        assert case["conclusion"] == "pass" and case["deviation"] <= case["tolerance"] == checks["tolerance"]
        paired[key][target] = [case["input"][p] for p in ("first", "second", "observed_outputs")] + [case["parameters"]]
    assert len(paired) == checks["distinct_primary_inputs"] and len(cases) == checks["primary_per_method"]
    for by_reference in paired.values():
        assert set(by_reference) == {"R stats::var.test", "NumPy sample variance and scipy.stats.f cdf, sf, ppf and isf"}
        first, second = by_reference.values()
        assert first == second
    rows = [dict(candidate=list(k), fresh_execution=True,
                 systems={s: dict(calls=156, comparisons=156) for s in ("linux", "win32")})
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
                  releases.LINEARITY, releases.STRUCTURAL_BREAKS, releases.VARIANCE_STABILITY):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_VARIANCE_COMPARISON_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_variance_comparison_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_VARIANCE_COMPARISON_PUBLIC"])
    pin = "e23bc380c2da435ca0bf5b7d0b43c9efdee1032c597e1b5106de7eee8c3ffb7f"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.VARIANCE_COMPARISON]
    assert report["previous_manifest_sha256"] == "f1775b39fbfbdc812fa1245adf27d84e02cc0afd334b66352f76de1f03f6f418"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.VARIANCE_COMPARISON}
    prior = {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
             releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED, releases.ORDERED, releases.RANKED,
             releases.LINEARITY, releases.STRUCTURAL_BREAKS, releases.VARIANCE_STABILITY}
    assert prior <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 142 and len(staged["wheels"]) == 37
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in prior | {releases.VARIANCE_COMPARISON}:
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
