"""Retain the exact library published under docs/protocol/operator-library.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from scripts import build_item_analysis_library as items
from scripts import independent_library, library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_item_receipt_and_historical_ratings_are_distinct(tmp_path):
    wheel = items.build(tmp_path)
    assert wheel.name == independent_library.ITEMS
    receipt = independent_library.check_package(wheel)
    assert receipt["wheel_sha256"] == sha256(wheel.read_bytes()).hexdigest()
    assert receipt["verification"]["primary_per_method"] == 51
    assert receipt["verification"]["capsule_execution"] is False
    assert set(inventory(tmp_path)) == {items.KEY}
    systems = {platform: dict(calls=51, comparisons=51) for platform in ("linux", "win32")}
    row = dict(candidate=list(items.KEY), fresh_execution=True, systems=systems)
    report = dict(independent_library=receipt, runs=receipt["runs"], regrouped={wheel.name: [row]})
    independent_library.check_batch(report, wheel.name)
    altered = deepcopy(report)
    altered["regrouped"][wheel.name][0]["candidate"][1] = "1.0.0-rc.1"
    with pytest.raises(ValueError, match="Missing or repeated"):
        independent_library.check_batch(altered, wheel.name)
    altered = deepcopy(report)
    altered["regrouped"][wheel.name][0]["systems"]["linux"]["calls"] -= 1
    with pytest.raises(ValueError, match="counts"):
        independent_library.check_batch(altered, wheel.name)
    with pytest.raises(ValueError, match="receipts"):
        independent_library.check_batch(report, independent_library.RATINGS)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        independent_library.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_ITEMS_PUBLIC"), reason="Needs the downloaded publication")
def test_actual_item_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_ITEMS_PUBLIC"])
    pin = "b6be0c3f399344fec590fb0cb11a8407bce43e75b14234172f2831906e26e8e3"
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    assert report["independent_library"] == independent_library.RECEIPTS[independent_library.ITEMS]
    assert report["previous_manifest_sha256"] == "b80c6099534cf0bb5470453e0ea0f692e79eded2ae36e875614aaaa43f72570a"
    assert set(report["wheels"]) == set(report["retained"]) | {independent_library.ITEMS}
    assert independent_library.RATINGS in report["retained"]
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 127 and len(staged["wheels"]) == 26
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    for name in (independent_library.RATINGS, independent_library.ITEMS):
        assert checked[name] == independent_library.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
