"""Recheck MANOVA library bytes and Form results under docs/protocol/operator-library.md."""

from collections import Counter
import json
import os
from pathlib import Path
import subprocess

import pytest

from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_manova_library as manova
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory, operators
from test_manova import LIMIT, REFERENCE, P_LIMIT, compare, direct, examples, independent, negatives, originals
from test_manova_replay import _environment, _run


def test_manova_receipt_covers_both_references(tmp_path):
    wheel = manova.build(tmp_path)
    assert wheel.name == releases.MANOVA
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"]
    checks = receipt["verification"]
    assert checks["installation"] and checks["capsule_build"] and not checks["capsule_execution"]
    assert not checks["complete_SEED_equivalence"]
    assert checks["exhaustive_per_method"] == 1024 and checks["large_rows"] == 65537
    assert checks["rescaled_per_method"] == 96
    assert checks["connected_readbacks_per_method"] == 58 and checks["single_response"] == 17
    assert checks["legacy_label_order"] == 29 and checks["old_only_per_method"] == 83
    assert checks["legacy_compared_per_method"] + checks["new_only_per_method"] == 101
    assert set(inventory(tmp_path)) == {("operonsi-manova", "1.0.0", "manova." + n) for n in manova.METHODS}
    for meta, files in operators(wheel):
        name = meta["operator_id"].split(".")[-1]
        cases = json.loads(files["validation.json"])["cases"]
        assert len(cases) == checks["primary_per_method"] == 202
        assert len(list(negatives(name))) == checks["rejected_cases_per_method"] == 267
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
        assert len(maxima) == 3 and len(refs) == 202 and set(refs.values()) == {1}
        observed = Counter(ref for key, ref in refs)
        assert observed == {
            "R stats::summary.manova": 84,
            "R stats::anova on lm and sums of squares": 17,
            "SciPy scipy.linalg.eigvalsh and scipy.stats.f.sf with NumPy least squares": 101,
        }
        assert max(v for k, v in maxima.items() if k.startswith("R ")) == checks["max_abs_reference"]
        assert max(v for k, v in maxima.items() if not k.startswith("R ")) == checks["max_abs_independent"]
        probabilities = [c["input"]["comparison"]["probability"] for c in cases]
        for item in cases:
            req = item["input"]
            for platform, computation in req.get("platforms", {}).items():
                f = {k: req[k] for k in ("measurements", "groups")}
                result = compare(name, f, item["parameters"], req["observed_outputs"], computation["outputs"])
                assert platform in ("linux", "win32") and result == computation["comparison"]
                probabilities.append(result["probability"])
        assert len(probabilities) == 404 and max(probabilities) == checks["max_probability_error"]
        values = list(seen.values())
        summaries = [out["summary"] for _, _, out in values]
        assert sum(z["n_samples"] for z in summaries) == checks["observations_per_method"] == 3890
        assert sum(z["n_responses"] == 1 for z in summaries) == checks["single_response"]
        assert sum(p.get("group_source") == "annotation" for _, p, _ in values) == checks["annotated"]
        assert Counter(z["test"] for z in summaries) == dict(pillai=26, wilks=25, roy=25, hotelling_lawley=25)
        for f, params, out in values:
            ids = f["measurements"]["labels"][params.get("sample_dim", "sample")]
            summary = out["summary"]
            assert summary["n_samples"] == len(ids) == sum(map(len, summary["samples"].values()))
            assert list(sorted(summary["samples"])) == summary["groups"]
            assert summary["test"] == params.get("test", "pillai")
            assert out["form"]["info"] == {"missing_code": None} and not out["form"]["axis_info"]
        for k, f, opts in examples(name):
            assert seen[k][:2] == (f, opts)


@pytest.mark.skipif(not os.getenv("OPERONSI_MANOVA_R"), reason="Needs R stats for original multivariate datasets")
def test_original_tables_and_manova_group_alignment(tmp_path):
    pytest.importorskip("scipy")
    r = os.environ["OPERONSI_MANOVA_R"]
    raw = subprocess.check_output([r, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
    wheel = manova.build(tmp_path)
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
    value = os.getenv("OPERONSI_TEST_MANOVA_PUBLIC")
    if not value:
        pytest.skip("Needs the downloaded MANOVA snapshot")
    return Path(value)


def test_downloaded_manova_snapshot_is_a_valid_predecessor(snapshot, tmp_path):
    pin = "824762d4c182bd710d32a3ffe31569e5a6eb10faa484fa70650f3e080110c585"
    report = json.loads((snapshot / "inventory.json").read_bytes())
    library_delivery.check_ready(report, snapshot)
    assert report["independent_library"] == releases.RECEIPTS[releases.MANOVA]
    assert report["previous_manifest_sha256"] == "ab0ad742d76173f8c83efcc39de4d7a9bf6e4a6e7284c3cb74e59c4d822fd303"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.MANOVA}
    kept = {releases.TABULAR, releases.TABULAR_ROUNDTRIP, releases.LOCAL_LEVEL, releases.COMPETING_RISKS,
            releases.VECTOR_AUTOREGRESSION, releases.GRANGER, releases.GROUP_MEANS}
    assert kept <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(snapshot, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 152 and len(staged["wheels"]) == 46
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(snapshot, pin, [out])
    for name in set(report["wheels"]).intersection(releases.RECEIPTS):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)


def test_downloaded_manova_replays_every_distinct_input(snapshot, tmp_path):
    pytest.importorskip("scipy")
    wheel = snapshot / releases.MANOVA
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
