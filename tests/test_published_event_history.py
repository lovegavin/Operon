"""Verify the event history release under docs/protocol/operator-library.md."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from scripts import build_event_history_library as events
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_event_history_receipt_covers_both_operators(tmp_path):
    wheel = events.build(tmp_path)
    assert wheel.name == releases.EVENT_HISTORY
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    assert receipt["verification"]["capsule_execution"] is False
    checks = receipt["verification"]
    assert checks["primary_per_method"] == 64 and checks["grid_per_method"] == 256
    assert checks["rejected_cases"] == dict(nelson_aalen=44, logrank_test=68)
    assert checks["connected_readbacks_per_method"] == 56
    assert checks["max_relative_tail"] <= checks["relative_tail_limit"]
    assert checks["grid_undefined"] == dict(nelson_aalen=16, logrank_test=36)
    assert checks["old_only"] == dict(nelson_aalen=36, logrank_test=45)
    assert checks["new_only"] == dict(nelson_aalen=0, logrank_test=24)
    assert checks["time_label_differences"] == 12 and checks["legacy_binary32_differences_per_method"] == 64
    for key, difference in checks["max_abs_survival"].items():
        assert 0 < difference <= checks["tolerance"][key]
    assert not checks["complete_SEED_equivalence"]
    keys = {("operonsi-event-history", "1.0.0", "event_history." + k)
            for k in ("nelson_aalen", "logrank_test")}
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
    for other in (releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY):
        with pytest.raises(ValueError, match="receipts"):
            releases.check_batch(report, other)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_EVENT_HISTORY_PUBLIC"), reason="Needs downloaded channel assets")
def test_downloaded_event_history_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_EVENT_HISTORY_PUBLIC"])
    pin = "7ad8816f44c385ccfb2a24eea856435cef367918e0375a8a8f46716610a2837d"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == releases.RECEIPTS[releases.EVENT_HISTORY]
    assert report["previous_manifest_sha256"] == "746b692f7bfc2b64909b47070a77cce5cd0d6c197b8c75108f89f5338e804f2e"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.EVENT_HISTORY}
    assert {releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY} <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 132 and len(staged["wheels"]) == 29
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in (releases.RATINGS, releases.ITEMS, releases.TABULAR, releases.FACTORABILITY, releases.EVENT_HISTORY):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
