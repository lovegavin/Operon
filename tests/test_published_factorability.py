"""Verify the factorability release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_factorability_library as diagnostics
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_diagnostic_receipt_covers_both_operators(tmp_path):
    wheel = diagnostics.build(tmp_path)
    assert wheel.name == releases.FACTORABILITY
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 61 and checks["precision_checks_per_method"] == 16
    assert checks["rejected_cases"] == dict(kmo_test=41, bartlett_sphericity=39)
    assert checks["connected_readbacks_per_method"] == 36
    assert checks["max_relative_tail_psych"] <= checks["relative_tail_limit"]
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-factorability", "1.0.0", "factorability." + k)
            for k in ("kmo_test", "bartlett_sphericity")}
    assert set(inventory(tmp_path)) == keys
    rows = [dict(candidate=list(k), fresh_execution=True,
                 systems={s: dict(calls=61, comparisons=61) for s in ("linux", "win32")})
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
    for other in (releases.RATINGS, releases.ITEMS, releases.TABULAR):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_FACTORABILITY_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_diagnostics_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_FACTORABILITY_PUBLIC"])
    pin = "746b692f7bfc2b64909b47070a77cce5cd0d6c197b8c75108f89f5338e804f2e"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.FACTORABILITY]
    assert report["previous_manifest_sha256"] == "6d438660ad4ef0c086fa3ae670ac8f0a97d978d872176e30aedf12542595d968"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.FACTORABILITY}
    assert {releases.RATINGS, releases.ITEMS, releases.TABULAR} <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 130 and len(staged["wheels"]) == 28
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in (releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
