"""Verify the released concordance wheel under docs/protocol/operator-library.md."""

from collections import Counter
from copy import deepcopy
import json
import os
import subprocess
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_concordance_library as concordance
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory, operators
from test_concordance import FIELDS, cases, check, compare, independent, original
from test_concordance_replay import _environment, _run


def test_concordance_receipt_covers_both_pair_classifications(tmp_path):
    wheel = concordance.build(tmp_path)
    assert wheel.name == releases.CONCORDANCE
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    checks = receipt["verification"]
    assert checks["installation"] and checks["capsule_build"] and not checks["capsule_execution"]
    assert not checks["complete_SEED_equivalence"]
    assert checks["no_comparable_pairs"] + checks["exhaustive_defined"] == checks["exhaustive"] == 4096
    assert checks["large_rows"] * (checks["large_rows"] - 1) // 2 == checks["large_pairs"] == 2147516416
    assert checks["connected_examples"] == checks["writer_readbacks_per_method"] == 68
    assert checks["rejected_cases"] == 123 and checks["additional_examples_per_method"] == 5
    assert set(checks["formula_differences"]) == {"exact_integers", "fractional", "near_time"}
    key = ("operonsi-concordance", "1.0.0", "concordance.concordance_index")
    assert set(inventory(tmp_path)) == {key}
    (_, files), = operators(wheel)
    evidence = json.loads(files["validation.json"])["cases"]
    examples = {name: (f, opts) for name, f, opts in cases()}
    pairs, errors = {}, {}
    assert len(evidence) == checks["primary_per_method"] == 164
    for row in evidence:
        req = row["input"]
        name, ref = req["key"], row["reference"]["implementation"]
        assert ref not in pairs.setdefault(name, {})
        f, opts = examples[name]
        assert f == {"form": req["form"]} and opts == row["parameters"]
        result = req["observed_outputs"]
        diff = compare(f, opts, result, req["reference_outputs"])
        check(diff)
        assert diff == req["comparison"] and diff["max_abs"] == row["deviation"]
        assert row["conclusion"] == "pass" and row["tolerance"] == checks["tolerance"] == 2e-15
        errors[ref] = max(errors.get(ref, 0.0), row["deviation"])
        pairs[name][ref] = result
    assert len(pairs) == checks["distinct_primary_inputs"] == 82 and pairs.keys() == examples.keys()
    direct = "survival::concordancefit with Surv(time,event)"
    alternate = "lifelines.utils.concordance_index with negated risk, plus explicit pair enumeration"
    assert errors == {direct: checks["max_abs_reference"], alternate: checks["max_abs_lifelines"]}
    totals = Counter()
    for item in pairs.values():
        assert item[direct] == item[alternate]
        summary = item[direct]["summary"]
        assert summary["comparable"] == sum(summary[k] for k in FIELDS[:3])
        totals.update({k: summary[k] for k in FIELDS})
        totals.update(comparable_pairs=summary["comparable"], omitted_records=len(summary["dropped_ids"]))
    assert totals == dict(comparable_pairs=18891, concordant=8958, discordant=8754, tied_risk=1179,
                          tied_time=1224, tied_both=80, omitted_records=581)
    assert totals["omitted_records"] == checks["omitted_records"]
    assert checks["comparable_pairs"] == sum(checks[k] for k in FIELDS[:3])
    row = dict(candidate=list(key), fresh_execution=True,
               systems={s: dict(calls=164, comparisons=164) for s in ("linux", "win32")})
    report = dict(independent_library=receipt, runs=receipt["runs"], regrouped={wheel.name: [row]})
    releases.check_batch(report, wheel.name)
    altered = deepcopy(report)
    altered["regrouped"][wheel.name][0]["systems"]["win32"]["calls"] -= 1
    with pytest.raises(ValueError, match="counts"):
        releases.check_batch(altered, wheel.name)
    with pytest.raises(ValueError, match="receipts"):
        releases.check_batch(report, releases.TABULAR_ROUNDTRIP)
    wheel.write_bytes(wheel.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.mark.skipif(not os.getenv("OPERONSI_SURVIVAL_R"), reason="Requires R survival reliability data")
def test_concordance_totals_include_five_reliability_examples(tmp_path):
    pytest.importorskip("lifelines")
    script = Path(__file__).with_name("concordance_reference.R")
    data = subprocess.check_output([os.environ["OPERONSI_SURVIVAL_R"], "--vanilla", "--slave",
                                    "-f", str(script), "--args", "data"])
    wheel = concordance.build(tmp_path)
    checks = releases.check_package(wheel)["verification"]
    examples = list(original(data))
    assert len(examples) == checks["additional_examples_per_method"] == 5
    totals = Counter()
    for _, inputs, opts in [*cases(), *examples]:
        summary = independent(inputs, opts)["summary"]
        totals.update({key: summary[key] for key in FIELDS})
        totals.update(comparable_pairs=summary["comparable"], omitted_records=len(summary["dropped_ids"]))
    assert all(totals[k] == checks[k] for k in (*FIELDS, "comparable_pairs", "omitted_records"))
    assert totals["comparable_pairs"] == 18891 + 4215


@pytest.fixture
def snapshot():
    value = os.getenv("OPERONSI_TEST_CONCORDANCE_PUBLIC")
    if not value:
        pytest.skip("Needs the downloaded concordance snapshot")
    return Path(value)


def test_downloaded_concordance_snapshot_is_a_valid_predecessor(snapshot, tmp_path):
    pin = "ebc0bb6f09ab36fcc4fb8fb472c8f95c5166f74b56569d95c2d0d75f9c7766ed"
    report = json.loads((snapshot / "inventory.json").read_bytes())
    library_delivery.check_ready(report, snapshot)
    assert report["independent_library"] == releases.RECEIPTS[releases.CONCORDANCE]
    assert report["previous_manifest_sha256"] == "06563f4cea9a0273c5c7b2023b6021be1a4a6f2c0e4280841854ba7d7eb9c803"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.CONCORDANCE}
    assert {releases.TABULAR, releases.TABULAR_ROUNDTRIP, releases.EVENT_HISTORY} <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(snapshot, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 144 and len(staged["wheels"]) == 39
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(snapshot, pin, [out])
    for name in set(report["wheels"]).intersection(releases.RECEIPTS):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)


def test_public_wheel_replays_every_distinct_input(snapshot, tmp_path):
    pytest.importorskip("lifelines")
    wheel = snapshot / releases.CONCORDANCE
    releases.check_package(wheel)
    (meta, files), = operators(wheel)
    pair = meta, files["operator.py"].decode()
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    env, _, _ = _environment(tmp_path, data, pair)
    seen = {}
    for row in json.loads(files["validation.json"])["cases"]:
        req = row["input"]
        name = req["key"]
        f, opts = {"form": req["form"]}, row["parameters"]
        if name not in seen:
            seen[name], _ = _run(env, pair, f, opts)
            check(compare(f, opts, seen[name], independent(f, opts)))
        assert seen[name] == req["observed_outputs"]
        check(compare(f, opts, seen[name], req["reference_outputs"]))
    assert len(seen) == 82
