"""Verify the released restricted mean wheel under docs/protocol/operator-library.md."""

from collections import Counter
import json
import os
import subprocess
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_restricted_mean_library as restricted_mean
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory, operators
from test_rmst import cases, check, compare, direct, independent, original, partition
from test_rmst_replay import _environment, _run


def test_restricted_means_receipt_covers_both_references(tmp_path):
    wheel = restricted_mean.build(tmp_path)
    assert wheel.name == releases.RESTRICTED_MEAN
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    checks = receipt["verification"]
    assert checks["installation"] and checks["capsule_build"] and not checks["capsule_execution"]
    assert not checks["complete_SEED_equivalence"]
    assert checks["zero_followup"] + checks["exhaustive_defined"] == checks["exhaustive"] == 1296
    assert checks["boundary_rejected"] + checks["boundary_returned"] == checks["boundary"] == 63
    assert checks["boundary_limit"] == 5e-13 and checks["rescaled_success"] == 12
    assert checks["large_rows"] == 65537
    assert checks["connected_examples"] == checks["writer_readbacks_per_method"] == 68
    assert checks["lost_group"] == 4 and checks["lost_encoding"] == 2
    assert checks["rejected_cases"] == 144 and checks["additional_examples_per_method"] == 5
    key = ("operonsi-restricted-mean", "1.0.0", "restricted_mean.rmst")
    assert set(inventory(tmp_path)) == {key}
    (_, files), = operators(wheel)
    evidence = json.loads(files["validation.json"])["cases"]
    examples = {name: (f, opts) for name, f, opts in cases()}
    pairs, errors = {}, {}
    assert len(evidence) == checks["primary_per_method"] == 176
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
        assert row["conclusion"] == "pass" and row["tolerance"] == checks["tolerance"] == 2e-11
        errors[ref] = max(errors.get(ref, 0.0), row["deviation"])
        pairs[name][ref] = result
    assert len(pairs) == checks["distinct_primary_inputs"] == 88 and pairs.keys() == examples.keys()
    assert len(errors) == 2 and all(len(item) == 2 for item in pairs.values())
    direct_ref, = [k for k in errors if k.startswith("survival::survfit")]
    alternate, = [k for k in errors if k.startswith("lifelines.utils.restricted_mean_survival_time")]
    assert errors[direct_ref] <= checks["max_abs_reference"] <= checks["tolerance"]
    assert errors[alternate] <= checks["max_abs_independent"] <= checks["tolerance"]
    for name, item in pairs.items():
        assert item[direct_ref] == item[alternate]
        _, _, grouped, tau, level = partition(*examples[name])
        summary = item[direct_ref]["summary"]
        assert summary["groups"] == list(grouped) and summary["tau"] == tau and summary["confidence"] == level


@pytest.mark.skipif(not os.getenv("OPERONSI_RMST_R"), reason="Needs R survival for equipment examples")
def test_restricted_means_include_equipment_and_early_cutoffs(tmp_path):
    pytest.importorskip("lifelines")
    pytest.importorskip("scipy")
    program = os.environ["OPERONSI_RMST_R"]
    script = Path(__file__).with_name("rmst_reference.R")
    data = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(script), "--args", "data"])
    wheel = restricted_mean.build(tmp_path)
    checks = releases.check_package(wheel)["verification"]
    examples = list(original(data))
    assert len(examples) == checks["additional_examples_per_method"] == 5
    fixtures = {name: (f, p) for name, f, p in [*cases(), *examples]}
    _, results, modes = direct(program, fixtures)
    counts = Counter(x for values in modes.values() for x in values)
    assert counts["before_first"] == checks["before_first"] == 20
    assert counts["summary"] == checks["direct_summary"] == 153
    assert sum(counts.values()) == checks["groups"] == 173
    (_, files), = operators(wheel)
    scope = {}
    exec(compile(files["operator.py"], "rmst", "exec"), scope)
    omitted = 0
    for name, (f, opts) in fixtures.items():
        result = scope["run"](f, opts)
        omitted += len(result["summary"]["dropped_ids"])
        check(compare(f, opts, result, results[name]))
        check(compare(f, opts, result, independent(f, opts)))
    assert omitted == checks["omitted_records"] == 356


@pytest.fixture
def snapshot():
    value = os.getenv("OPERONSI_TEST_RMST_PUBLIC")
    if not value:
        pytest.skip("Needs the downloaded restricted mean snapshot")
    return Path(value)


def test_downloaded_restricted_mean_snapshot_is_a_valid_predecessor(snapshot, tmp_path):
    pin = "f2d5bda0afce6a30c63bb4a7cafc61480332961a5fa595fc0737150f8cfa52cc"
    report = json.loads((snapshot / "inventory.json").read_bytes())
    library_delivery.check_ready(report, snapshot)
    assert report["independent_library"] == releases.RECEIPTS[releases.RESTRICTED_MEAN]
    assert report["previous_manifest_sha256"] == "ebc0bb6f09ab36fcc4fb8fb472c8f95c5166f74b56569d95c2d0d75f9c7766ed"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.RESTRICTED_MEAN}
    assert {releases.TABULAR, releases.TABULAR_ROUNDTRIP, releases.CONCORDANCE} <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(snapshot, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 145 and len(staged["wheels"]) == 40
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(snapshot, pin, [out])
    for name in set(report["wheels"]).intersection(releases.RECEIPTS):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)


def test_downloaded_restricted_means_replay_every_distinct_input(snapshot, tmp_path):
    pytest.importorskip("lifelines")
    wheel = snapshot / releases.RESTRICTED_MEAN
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
    assert len(seen) == 88
