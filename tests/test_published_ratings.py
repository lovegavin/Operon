"""Check a retained release from the library branch under docs/protocol/operator-library.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from scripts import build_ratings_library as ratings
from scripts import independent_library, library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory


def test_ratings_release_is_byte_exact(tmp_path):
    wheel = ratings.build(tmp_path)
    assert independent_library.check_package(wheel)["wheel_sha256"] == sha256(wheel.read_bytes()).hexdigest()
    rows = inventory(tmp_path)
    assert set(rows) == {("operonsi-ratings", "1.0.0", "ratings." + k) for k in ratings.METHODS}
    for row in rows.values():
        assert "requirements_sha256" in row and "asset_plan_sha256" not in row
        assert "asset-plan.json" not in row["files"]
        assert len(row["entries"]) == 1 and len(row["entries"][0]["sources"]) == 2
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        independent_library.check_package(wheel)


def test_ratings_receipt_requires_both_systems():
    name = independent_library.RATINGS
    reviewed = independent_library.RECEIPTS[name]
    rows = [dict(candidate=["operonsi-ratings", "1.0.0", "ratings." + method], fresh_execution=True,
                 systems={s: {"calls": 66, "comparisons": 66} for s in reviewed["runs"]})
            for method in ratings.METHODS]
    evidence = {"runs": dict(reviewed["runs"]), "independent_library": deepcopy(reviewed),
                "regrouped": {name: rows}}
    independent_library.check_batch(evidence, name)
    with pytest.raises(ValueError, match="Missing or repeated"):
        independent_library.check_batch(dict(evidence, regrouped={name: [rows[0], rows[0]]}), name)
    changed = deepcopy(evidence)
    changed["runs"]["linux"] = evidence["runs"]["win32"]
    with pytest.raises(ValueError, match="receipts"):
        independent_library.check_batch(changed, name)
    changed = deepcopy(evidence)
    del changed["regrouped"][name][0]["systems"]["win32"]
    with pytest.raises(ValueError, match="counts"):
        independent_library.check_batch(changed, name)


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_RATINGS_PUBLIC"), reason="Use the downloaded channel snapshot")
def test_actual_published_snapshot_is_a_valid_predecessor(tmp_path):
    directory = Path(os.environ["OPERONSI_TEST_RATINGS_PUBLIC"])
    pin = "b80c6099534cf0bb5470453e0ea0f692e79eded2ae36e875614aaaa43f72570a"
    assert sha256((directory / "SHA256SUMS.txt").read_bytes()).hexdigest() == pin
    report = json.loads((directory / "inventory.json").read_bytes())
    library_delivery.check_ready(report, directory)
    out = tmp_path / "retained"
    staged = stage_library_set.stage(directory, pin, out)
    assert staged["retained"] == report["wheels"] == staged["wheels"]
    assert staged["operator_plans"] == 126 and len(staged["wheels"]) == 25
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(directory, pin, [out])
    assert checked[independent_library.RATINGS] == report["wheels"][independent_library.RATINGS]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)
