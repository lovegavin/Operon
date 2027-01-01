"""Verify the ordered proportions release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_ordered_proportions_library as ordered
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_ordered_proportions_receipt_covers_the_trend_test(tmp_path):
    wheel = ordered.build(tmp_path)
    assert wheel.name == releases.ORDERED
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 68 and checks["high_precision_per_method"] == 36
    assert checks["additional_examples_per_method"] == 7 and checks["writer_readbacks_per_method"] == 62
    assert checks["connected_readbacks_per_method"] == 44 and checks["small_tables"] == 729
    assert checks["small_tables_rejected"] == 54 and checks["rejected_cases"] == 74
    assert checks["old_only"] == 36 and checks["new_only"] == 0 and checks["converted_scores"] == 40
    assert checks["legacy_binary32_differences"] == 73 and checks["legacy_positive_tails_rounded_to_zero"] == 6
    assert checks["perfect_fit_warnings"] == 3 and checks["underflow_count_on_boundary"] == 1
    assert checks["max_relative_tail"] <= checks["relative_tail_limit"]
    assert checks["max_boundary_relative"] <= checks["boundary_relative_limit"]
    assert checks["max_abs_reference"] <= checks["tolerance"] and checks["max_abs_adjusted_z"] <= checks["tolerance"]
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-ordered-proportions", "1.0.0", "ordered_proportions.cochran_armitage")}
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
                  releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_ORDERED_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_ordered_proportions_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_ORDERED_PUBLIC"])
    pin = "ca30cbd1418b7b17d325fc7226e260fe6a06d690f85ed65f81e5f147971394f0"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.ORDERED]
    assert report["previous_manifest_sha256"] == "aad9ebbd02d4fa9173eaf75f1943b8356120c1d69bc1d97c6fca273a49a8d45a"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.ORDERED}
    prior = {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
             releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED}
    assert prior <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 137 and len(staged["wheels"]) == 32
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in prior | {releases.ORDERED}:
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
