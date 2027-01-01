"""Verify the ranked score release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_ranked_library as ranked
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_ranked_receipt_covers_the_rnk_reader(tmp_path):
    wheel = ranked.build(tmp_path)
    assert wheel.name == releases.RANKED
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 76 and checks["exact_primary"]
    assert checks["additional_examples_per_method"] == 3 and checks["original_rows"] == 44636
    assert checks["original_ties"] == 1158 and checks["additional_parameter_examples"] == 10
    assert checks["connected_examples"] == 33 and checks["writer_readbacks_per_method"] == 66
    assert checks["transposes"] == 66 and checks["rejected_cases"] == 69
    assert checks["old_only"] == 25 and checks["new_only"] == 0 and checks["old_only_with_unmapped_options"] == 3
    assert checks["legacy_binary32_differences"] == 5 and checks["rounded_cells"] == 43557
    assert checks["nonfinite_cells"] == 1 and checks["invalid_original_missing"] == 328
    assert checks["invalid_original_nonfinite"] == 43 and checks["max_abs_reference"] <= checks["tolerance"]
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-ranked", "1.0.0", "ranked.read_rnk")}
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
                  releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED, releases.ORDERED):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_RANKED_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_ranked_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_RANKED_PUBLIC"])
    pin = "216d116ff050189f2f05b09aec34e3c68f751189c737b50272bc133ed4ee7f08"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.RANKED]
    assert report["previous_manifest_sha256"] == "ca30cbd1418b7b17d325fc7226e260fe6a06d690f85ed65f81e5f147971394f0"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.RANKED}
    prior = {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY,
             releases.EVENT_HISTORY, releases.MULTIVARIATE, releases.STRATIFIED, releases.ORDERED}
    assert prior <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 138 and len(staged["wheels"]) == 33
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in prior | {releases.RANKED}:
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
