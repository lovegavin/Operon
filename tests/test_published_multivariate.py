"""Verify the multivariate release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_multivariate_library as multi
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_multivariate_receipt_covers_both_operators(tmp_path):
    wheel = multi.build(tmp_path)
    assert wheel.name == releases.MULTIVARIATE
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 64 and checks["high_precision_per_method"] == 24
    assert checks["additional_examples_per_method"] == 5 and checks["rejected_cases_per_method"] == 48
    assert checks["connected_readbacks_per_method"] == 50
    assert checks["max_relative_tail"] <= checks["relative_tail_limit"]
    assert checks["max_boundary_relative"] <= checks["boundary_relative_limit"]
    assert checks["old_only"] == dict(mauchly_test=28, mardia_test=12) and checks["new_only_per_method"] == 0
    assert checks["legacy_binary32_differences"] == 67 and checks["legacy_positive_tails_rounded_to_zero"] == 2
    for key, difference in checks["max_abs_reference"].items():
        assert 0 < difference <= checks["tolerance"][key]
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-multivariate", "1.0.0", "multivariate." + k)
            for k in ("mauchly_test", "mardia_test")}
    assert set(inventory(tmp_path)) == keys
    rows = [dict(candidate=list(k), fresh_execution=True,
                 systems={s: dict(calls=64, comparisons=64) for s in ("linux", "win32")})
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
    for other in (releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY, releases.EVENT_HISTORY):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_MULTIVARIATE_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_multivariate_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_MULTIVARIATE_PUBLIC"])
    pin = "593f92d7a7c9b2f05034b9181fa9f9ed0653189947d74057d253f4a60cc2a97f"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.MULTIVARIATE]
    assert report["previous_manifest_sha256"] == "7ad8816f44c385ccfb2a24eea856435cef367918e0375a8a8f46716610a2837d"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.MULTIVARIATE}
    assert {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY, releases.EVENT_HISTORY} <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 134 and len(staged["wheels"]) == 30
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in (releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
                 releases.EVENT_HISTORY, releases.MULTIVARIATE):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
