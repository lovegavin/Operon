"""Verify the released competing risks wheel under docs/protocol/operator-library.md."""

from collections import Counter
import json
import os
import subprocess
from pathlib import Path

import pytest

from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_competing_risks_library as competing_risks
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory, operators
from test_competing_risks import cases, check, compare, direct, independent, original, partition
from test_competing_risks_replay import _environment, _run


def test_competing_risks_receipt_covers_both_references(tmp_path):
    wheel = competing_risks.build(tmp_path)
    assert wheel.name == releases.COMPETING_RISKS
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    checks = receipt["verification"]
    assert checks["installation"] and checks["capsule_build"] and not checks["capsule_execution"]
    assert not checks["complete_SEED_equivalence"]
    assert checks["exhaustive"] == 1296 and checks["rescaled"] == 40 and checks["large_rows"] == 65537
    assert checks["connected_examples"] == checks["writer_readbacks_per_method"] == 72
    assert checks["lost_group"] == 4 and checks["lost_encoding"] == 2 and checks["transposed"] == 36
    assert checks["rejected_cases"] == 173 and checks["additional_examples_per_method"] == 5
    key = ("operonsi-competing-risks", "1.0.0", "competing_risks.cumulative_incidence")
    assert set(inventory(tmp_path)) == {key}
    (_, files), = operators(wheel)
    evidence = json.loads(files["validation.json"])["cases"]
    examples = {name: (f, opts) for name, f, opts in cases()}
    pairs, errors = {}, {}
    assert len(evidence) == checks["primary_per_method"] == 192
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
        assert row["conclusion"] == "pass" and row["tolerance"] == checks["tolerance"] == 5e-14
        errors[ref] = max(errors.get(ref, 0.0), row["deviation"])
        pairs[name][ref] = result
    assert len(pairs) == checks["distinct_primary_inputs"] == 96 and pairs.keys() == examples.keys()
    assert len(errors) == 2 and all(len(item) == 2 for item in pairs.values())
    direct_ref, = [k for k in errors if k.startswith("survival::survfit")]
    alternate, = [k for k in errors if k.startswith("statsmodels.duration.survfunc.CumIncidenceRight")]
    assert errors[direct_ref] <= checks["max_abs_reference"] <= checks["tolerance"]
    assert errors[alternate] <= checks["max_abs_independent"] <= checks["tolerance"]
    for name, item in pairs.items():
        assert item[direct_ref] == item[alternate]
        _, _, grouped, _ = partition(*examples[name])
        summary = item[direct_ref]["summary"]
        assert summary["groups"] == list(grouped) and summary["horizon"] == examples[name][1].get("horizon")
        assert summary["followup"] == {g: max(t for t, _ in rows) for g, rows in grouped.items()}


@pytest.mark.skipif(not os.getenv("OPERONSI_AJ_R"), reason="Needs R survival for equipment examples")
def test_competing_risks_include_equipment_and_groups_without_events(tmp_path):
    pytest.importorskip("statsmodels")
    program = os.environ["OPERONSI_AJ_R"]
    script = Path(__file__).with_name("competing_risks_reference.R")
    data = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(script), "--args", "data"])
    wheel = competing_risks.build(tmp_path)
    checks = releases.check_package(wheel)["verification"]
    examples = list(original(data))
    assert len(examples) == checks["additional_examples_per_method"] == 5
    fixtures = {name: (f, p) for name, f, p in [*cases(), *examples]}
    _, results, modes = direct(program, fixtures)
    counts = Counter(x for values in modes.values() for x in values)
    assert counts["no_events_KM"] == checks["no_events"] == 5
    assert counts["AJ"] == checks["direct_multistate"] == 175
    assert sum(counts.values()) == checks["groups"] == 180
    (_, files), = operators(wheel)
    scope = {}
    exec(compile(files["operator.py"], "cumulative_incidence", "exec"), scope)
    omitted = 0
    for name, (f, opts) in fixtures.items():
        result = scope["run"](f, opts)
        omitted += len(result["summary"]["dropped_ids"])
        check(compare(f, opts, result, results[name]))
        check(compare(f, opts, result, independent(f, opts)))
    assert omitted == checks["omitted_records"] == 356


@pytest.fixture
def snapshot():
    value = os.getenv("OPERONSI_TEST_AJ_PUBLIC")
    if not value:
        pytest.skip("Needs the downloaded competing risks snapshot")
    return Path(value)


def test_downloaded_competing_risks_snapshot_is_a_valid_predecessor(snapshot, tmp_path):
    pin = "6fd8ab4f05ed0dc957be325248a3cf062c21c22a5f51e19c743bcc3e11148a62"
    report = json.loads((snapshot / "inventory.json").read_bytes())
    library_delivery.check_ready(report, snapshot)
    assert report["independent_library"] == releases.RECEIPTS[releases.COMPETING_RISKS]
    assert report["previous_manifest_sha256"] == "f2d5bda0afce6a30c63bb4a7cafc61480332961a5fa595fc0737150f8cfa52cc"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.COMPETING_RISKS}
    kept = {releases.TABULAR, releases.TABULAR_ROUNDTRIP, releases.CONCORDANCE, releases.RESTRICTED_MEAN}
    assert kept <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(snapshot, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 146 and len(staged["wheels"]) == 41
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(snapshot, pin, [out])
    for name in set(report["wheels"]).intersection(releases.RECEIPTS):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)


def test_downloaded_competing_risks_replay_every_distinct_input(snapshot, tmp_path):
    pytest.importorskip("statsmodels")
    wheel = snapshot / releases.COMPETING_RISKS
    releases.check_package(wheel)
    (meta, files), = operators(wheel)
    pair = meta, files["operator.py"].decode()
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    env, _, _ = _environment(tmp_path, data, pair)
    seen, comparisons = {}, Counter()
    for row in json.loads(files["validation.json"])["cases"]:
        req = row["input"]
        name = req["key"]
        f, opts = {"form": req["form"]}, row["parameters"]
        comparisons[name, row["reference"]["implementation"]] += 1
        if name not in seen:
            seen[name], _ = _run(env, pair, f, opts)
            check(compare(f, opts, seen[name], independent(f, opts)))
        assert seen[name] == req["observed_outputs"]
        check(compare(f, opts, seen[name], req["reference_outputs"]))
    assert len(seen) == 96 and len(comparisons) == 192 and set(comparisons.values()) == {1}
