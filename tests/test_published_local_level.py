"""Recheck local level library bytes and Form results under docs/protocol/operator-library.md."""

from collections import Counter
import json
import os
from pathlib import Path
import subprocess

import pytest

from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_local_level_library as local_level
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory, operators
from test_local_level import LIMIT, REFERENCE, STATE_LIMIT, compare, direct, examples, independent, negatives, originals
from test_local_level_replay import _environment, _run


def test_local_level_receipt_covers_both_methods(tmp_path):
    wheel = local_level.build(tmp_path)
    assert wheel.name == releases.LOCAL_LEVEL
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    checks = receipt["verification"]
    assert checks["installation"] and checks["capsule_build"] and not checks["capsule_execution"]
    assert not checks["complete_SEED_equivalence"]
    assert checks["exhaustive_per_method"] == 648 and checks["large_rows"] == 65537
    assert checks["rescaled_per_method"] == 26 and checks["extreme_inputs_per_method"] == 40
    assert checks["connected_readbacks_per_method"] == 58 and checks["lost_annotations_per_method"] == 20
    assert checks["smoother_cases_with_recovered_cells"] == 33 and checks["recovered_smoother_cells"] == 993
    assert checks["legacy_compared_per_method"] + checks["new_only_per_method"] == 101
    assert set(inventory(tmp_path)) == {("operonsi-local-level", "1.0.0", "local_level." + n) for n in local_level.METHODS}
    for meta, files in operators(wheel):
        name = meta["operator_id"].split(".")[-1]
        cases = json.loads(files["validation.json"])["cases"]
        assert len(cases) == checks["primary_per_method"] == 202
        assert len(list(negatives(name))) == checks["rejected_cases_per_method"] == 113
        seen, refs, maxima = {}, Counter(), {}
        for item in cases:
            req = item["input"]
            key, ref = req["key"], item["reference"]["implementation"]
            refs[key, ref] += 1
            f, opts = {"form": req["form"]}, item["parameters"]
            actual = req["observed_outputs"]
            assert seen.setdefault(key, (f, opts, actual)) == (f, opts, actual)
            result = compare(name, f, opts, actual, req["reference_outputs"])
            assert result == req["comparison"] and item["deviation"] == result["max_abs"]
            assert item["tolerance"] == LIMIT == checks["tolerance"]
            assert req["state_limit"] == STATE_LIMIT == checks["state_tolerance"]
            maxima[ref] = max(maxima.get(ref, 0), result["max_abs"])
        assert len(seen) == checks["distinct_inputs_per_method"] == 101
        assert len(maxima) == 2 and len(refs) == 202 and set(refs.values()) == {1}
        for ref, mx in maxima.items():
            assert ref.startswith(("R stats::KalmanRun", "statsmodels.tsa.statespace"))
            assert mx == checks["max_abs_reference" if ref.startswith("R ") else "max_abs_independent"]
        values = list(seen.values())
        assert sum(len(v["form"]["data"]) for _, _, v in values) == checks["observations_per_method"]
        assert sum(v["summary"]["missing"] for _, _, v in values) == checks["missing_per_method"]
        assert sum(v["summary"]["explicit_prior"] for _, _, v in values) == checks["explicit_prior_per_method"]
        assert sum(x["form"]["dims"][0] != v["form"]["dims"][0] for x, _, v in values) == checks["transposed_per_method"]
        for k, f, opts in examples(name):
            assert seen[k][:2] == (f, opts)


@pytest.mark.skipif(not os.getenv("OPERONSI_LOCAL_LEVEL_R"), reason="Needs R stats for original time series")
def test_original_series_and_local_level_initialization(tmp_path):
    pytest.importorskip("statsmodels")
    r = os.environ["OPERONSI_LOCAL_LEVEL_R"]
    raw = subprocess.check_output([r, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
    wheel = local_level.build(tmp_path)
    checks = releases.check_package(wheel)["verification"]
    for meta, files in operators(wheel):
        name = meta["operator_id"].split(".")[-1]
        inputs = list(originals(name, raw))
        assert len(inputs) == checks["original_examples_included_per_method"] == 5
        fixtures = {k: (x, p) for k, x, p in [*examples(name), *inputs]}
        _, references, traces = direct(r, name, fixtures)
        assert len(fixtures) == len(traces) == checks["distinct_inputs_per_method"]
        scope = {}
        exec(compile(files["operator.py"], name, "exec"), scope)
        for k, (x, p) in fixtures.items():
            out = scope["run"](x, p)
            compare(name, x, p, out, references[k])
            compare(name, x, p, out, independent(name, x, p))


@pytest.fixture
def snapshot():
    value = os.getenv("OPERONSI_TEST_LOCAL_LEVEL_PUBLIC")
    if not value:
        pytest.skip("Needs the downloaded local level snapshot")
    return Path(value)


def test_downloaded_local_level_snapshot_is_a_valid_predecessor(snapshot, tmp_path):
    pin = "d7a4e5aefd8542379b4267d4c1e540f1fc477c943a81b54a8d05384163a3e256"
    report = json.loads((snapshot / "inventory.json").read_bytes())
    library_delivery.check_ready(report, snapshot)
    assert report["independent_library"] == releases.RECEIPTS[releases.LOCAL_LEVEL]
    assert report["previous_manifest_sha256"] == "6fd8ab4f05ed0dc957be325248a3cf062c21c22a5f51e19c743bcc3e11148a62"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.LOCAL_LEVEL}
    kept = {releases.TABULAR, releases.TABULAR_ROUNDTRIP, releases.COMPETING_RISKS, releases.RESTRICTED_MEAN}
    assert kept <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(snapshot, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 148 and len(staged["wheels"]) == 42
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(snapshot, pin, [out])
    for name in set(report["wheels"]).intersection(releases.RECEIPTS):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)


def test_downloaded_local_level_replays_every_distinct_input(snapshot, tmp_path):
    pytest.importorskip("statsmodels")
    wheel = snapshot / releases.LOCAL_LEVEL
    releases.check_package(wheel)
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    for meta, files in operators(wheel):
        name = meta["operator_id"].split(".")[-1]
        pair = meta, files["operator.py"].decode()
        env, _, _ = _environment(tmp_path, data, pair)
        seen, comparisons = {}, Counter()
        for row in json.loads(files["validation.json"])["cases"]:
            req = row["input"]
            key = req["key"]
            f, opts = {"form": req["form"]}, row["parameters"]
            comparisons[key, row["reference"]["implementation"]] += 1
            if key not in seen:
                seen[key], _ = _run(env, pair, f, opts)
                compare(name, f, opts, seen[key], independent(name, f, opts))
            assert seen[key] == req["observed_outputs"]
            assert compare(name, f, opts, seen[key], req["reference_outputs"]) == req["comparison"]
        assert len(seen) == 101 and len(comparisons) == 202 and set(comparisons.values()) == {1}
