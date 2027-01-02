"""Recheck group means library bytes and Form results under docs/protocol/operator-library.md."""

from collections import Counter
import json
import os
from pathlib import Path
import subprocess

import pytest

from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_group_means_library as group_means
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory, operators
from test_group_means import LIMIT, REFERENCE, P_LIMIT, compare, direct, examples, independent, negatives, originals
from test_group_means_replay import _environment, _run


def test_group_means_receipt_covers_both_references(tmp_path):
    wheel = group_means.build(tmp_path)
    assert wheel.name == releases.GROUP_MEANS
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    checks = receipt["verification"]
    assert checks["installation"] and checks["capsule_build"] and not checks["capsule_execution"]
    assert not checks["complete_SEED_equivalence"]
    assert checks["exhaustive_per_method"] == 625 and checks["large_rows"] == 65537
    assert checks["rescaled_per_method"] == 48 and checks["extreme_inputs_per_method"] == 23
    assert checks["connected_readbacks_per_method"] == 58 and checks["univariate"] == 17
    assert checks["legacy_merged_groups"] == 1 and checks["legacy_rejected_spelling"] == 15
    assert checks["legacy_compared_per_method"] + checks["new_only_per_method"] == 101
    assert set(inventory(tmp_path)) == {("operonsi-group-means", "1.0.0", "group_means." + n) for n in group_means.METHODS}
    for meta, files in operators(wheel):
        name = meta["operator_id"].split(".")[-1]
        cases = json.loads(files["validation.json"])["cases"]
        assert len(cases) == checks["primary_per_method"] == 202
        assert len(list(negatives(name))) == checks["rejected_cases_per_method"] == 273
        seen, refs, maxima = {}, Counter(), {}
        for item in cases:
            req = item["input"]
            key, ref = req["key"], item["reference"]["implementation"]
            refs[key, ref] += 1
            f, opts = {k: req[k] for k in ("measurements", "groups")}, item["parameters"]
            actual = req["observed_outputs"]
            assert seen.setdefault(key, (f, opts, actual)) == (f, opts, actual)
            result = compare(name, f, opts, actual, req["reference_outputs"])
            assert result == req["comparison"] and item["deviation"] == result["max_abs"]
            assert item["tolerance"] == LIMIT == checks["tolerance"]
            assert req["probability_limit"] == P_LIMIT == checks["probability_tolerance"]
            maxima[ref] = max(maxima.get(ref, 0), result["max_abs"])
        assert len(seen) == checks["distinct_inputs_per_method"] == 101
        assert len(maxima) == 4 and len(refs) == 202 and set(refs.values()) == {1}
        observed = Counter(ref for key, ref in refs)
        assert observed == {
            "R stats::manova with Hotelling-Lawley trace": 84,
            "statsmodels.stats.multivariate.test_mvmean_2indep": 84,
            "R stats::t.test var.equal=TRUE squared": 17,
            "scipy.stats.ttest_ind equal_var=True squared": 17,
        }
        assert max(v for k, v in maxima.items() if k.startswith("R ")) == checks["max_abs_reference"]
        assert max(v for k, v in maxima.items() if not k.startswith("R ")) == checks["max_abs_independent"]
        assert max(c["input"]["comparison"]["probability"] for c in cases) == checks["max_probability_error"]
        values = list(seen.values())
        assert sum(len(v["summary"]["excluded"]) for _, _, v in values) == checks["excluded"]
        assert sum(v["summary"]["n_a"] + v["summary"]["n_b"] for _, _, v in values) == checks["observations_per_method"]
        assert sum(v["summary"]["n_features"] == 1 for _, _, v in values) == checks["univariate"]
        assert sum(p.get("group_source") == "annotation" for _, p, _ in values) == checks["annotated_groups"]
        for k, f, opts in examples(name):
            assert seen[k][:2] == (f, opts)


@pytest.mark.skipif(not os.getenv("OPERONSI_HOTELLING_R"), reason="Needs R stats for original multivariate datasets")
def test_original_tables_and_hotelling_group_alignment(tmp_path):
    pytest.importorskip("statsmodels")
    r = os.environ["OPERONSI_HOTELLING_R"]
    raw = subprocess.check_output([r, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
    wheel = group_means.build(tmp_path)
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
    value = os.getenv("OPERONSI_TEST_GROUP_MEANS_PUBLIC")
    if not value:
        pytest.skip("Needs the downloaded group means snapshot")
    return Path(value)


def test_downloaded_group_means_snapshot_is_a_valid_predecessor(snapshot, tmp_path):
    pin = "c4058f9b7adb85cf9d0e96e3273d4d3b7ee80786fbb7662ef05d0cadaeb634a3"
    report = json.loads((snapshot / "inventory.json").read_bytes())
    library_delivery.check_ready(report, snapshot)
    assert report["independent_library"] == releases.RECEIPTS[releases.GROUP_MEANS]
    assert report["previous_manifest_sha256"] == "d7a4e5aefd8542379b4267d4c1e540f1fc477c943a81b54a8d05384163a3e256"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.GROUP_MEANS}
    kept = {releases.TABULAR, releases.TABULAR_ROUNDTRIP, releases.LOCAL_LEVEL, releases.COMPETING_RISKS}
    assert kept <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(snapshot, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 149 and len(staged["wheels"]) == 43
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(snapshot, pin, [out])
    for name in set(report["wheels"]).intersection(releases.RECEIPTS):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)


def test_downloaded_group_means_replays_every_distinct_input(snapshot, tmp_path):
    pytest.importorskip("statsmodels")
    wheel = snapshot / releases.GROUP_MEANS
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
            f, opts = {k: req[k] for k in ("measurements", "groups")}, row["parameters"]
            comparisons[key, row["reference"]["implementation"]] += 1
            if key not in seen:
                seen[key], _ = _run(env, pair, f, opts)
                compare(name, f, opts, seen[key], independent(name, f, opts))
            assert seen[key] == req["observed_outputs"]
            assert compare(name, f, opts, seen[key], req["reference_outputs"]) == req["comparison"]
        assert len(seen) == 101 and len(comparisons) == 202 and set(comparisons.values()) == {1}
