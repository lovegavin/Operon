"""Compare historical source under docs/protocol/operator.md without assigning a release identity."""

from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


NAMES = ("ansari_bradley", "mood_scale", "yuen_test", "mood_median_test")
CASES = ("ordered", "transpose", "ties", "missing", "reversed")
ATOL = 5e-6
METHODS = {"ansari_bradley": "scipy.stats.ansari", "mood_scale": "scipy.stats.mood",
           "yuen_test": "scipy.stats.ttest_ind", "mood_median_test": "scipy.stats.median_test"}


def _fixture(name, case):
    n = 125 if case in ("ties", "missing") else 124
    ids = ["001", "1", "with,comma", *[f"s{i}" for i in range(3, n)]]
    groups = np.arange(n) % 2
    x = np.arange(n)
    values = ((37 * x + 19) % 127 - 63) / 8 + (x % 2) * .03125
    if case == "ties":
        values = np.round(values)
    if case == "missing":
        values[[0, 6, 13, 54]] = np.nan
    if case == "reversed":
        groups = 1 - groups
    samples = [values[(groups == g) & np.isfinite(values)] for g in (0, 1)]
    params = dict(output="test", group_label="arm")
    if name == "mood_median_test":
        params.update(value_label="measure", ties="above" if case == "ties" else "below",
                      correction=case != "transpose")
        form = _matrix(np.column_stack([values, groups]), ids, "feature", ["measure", "arm"], case == "transpose")
        return [form], params, samples
    order = np.roll(np.arange(n)[::-1], 7)
    forms = [_matrix(values[:, None], ids, "feature", ["measure"], case in ("transpose", "missing")),
             _matrix(groups[order, None], [ids[i] for i in order], "column", ["arm"], case != "ordered")]
    params.update(group_a="0", group_b="1")
    if name == "yuen_test":
        params.update(trim=0.0 if case == "ordered" else .2, confidence=.9 if case == "missing" else .95)
    else:
        params.update(alternative={"transpose": "less", "reversed": "greater"}.get(case, "two-sided"))
    return forms, params, samples


def _reference(name, p, samples):
    from scipy import stats

    a, b = samples
    sizes = [len(a), len(b)]
    tied = int(len(set(np.concatenate(samples))) < sum(sizes))
    if name == "mood_median_test":
        r = stats.median_test(a, b, ties=p["ties"], correction=p["correction"])
        groups = {str(float(i)): len(sample) for i, sample in enumerate(samples)}
        meta = dict(groups=groups, correction=p["correction"], ties=p["ties"])
        log = dict(meta, statistic=r.statistic, p=r.pvalue, median=r.median, n=sum(sizes), n_groups=2)
        fields = ["statistic", "p", "median", "n_groups", "n"]
        return fields, [log[k] for k in fields], dict(meta, method=name), log
    if name == "yuen_test":
        trim = p["trim"]
        r = stats.ttest_ind(a, b, equal_var=False, trim=trim)
        ci = r.confidence_interval(confidence_level=p["confidence"])
        means = [stats.trim_mean(x, trim) for x in samples]
        result = [means[0] - means[1], r.statistic, r.df, r.pvalue, ci.low, ci.high, *means, *sizes]
        labels = ["diff", "t", "df", "p", "ci_low", "ci_high", "mean_a", "mean_b", "n_a", "n_b"]
        meta = dict(group_a="0", group_b="1", trim=trim, confidence=p["confidence"])
        return labels, result, meta, dict(meta, n_features=1)
    alt = p["alternative"]
    if name == "mood_scale":
        r = stats.mood(a, b, alternative=alt)
        meta = dict(test="Mood scale", n_features=1, alternative=alt)
        return ["z", "p", "n_a", "n_b", "ties"], [r.statistic, r.pvalue, *sizes, tied], meta, meta
    assert min(sizes) > 55
    r = stats.ansari(a, b, alternative=alt)
    z = stats.norm.ppf(stats.ansari(a, b, alternative="greater").pvalue)
    log = dict(test="Ansari-Bradley", n_features=1, alternative=alt, method="normal approximation")
    return (["AB", "z", "p", "n_a", "n_b", "ties"], [r.statistic, z, r.pvalue, *sizes, tied],
            dict(log, group_a="0", group_b="1"), log)


def _proof(name, case):
    forms, p, samples = _fixture(name, case)
    step, proof = _source(name)
    folder = (SEED / proof["source"]).parent
    helpers = (["_stats20_common.py", "_stats21_common.py"] if name == "mood_median_test"
               else ["_ext_common.py", "_tests39_common.py"])
    proof.update(inputs=[_snapshot(x) for x in forms], parameters=deepcopy(p), case=case,
                 test_sha256=_sha(Path(__file__)), helper_sha256={k: _sha(folder / k) for k in helpers},
                 versions={k: version(k) for k in ("scipy", "numpy", "pandas")},
                 limitations="Two synthetic groups, one feature. Historical source only. No capsule or release credit.")
    return step, forms, p, samples, proof


def _record(record_property, proof):
    record_property("source_scale", json.dumps(proof, sort_keys=True, allow_nan=False))


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("case", CASES)
def test_independent_two_group_statistics(name, case, record_property):
    pytest.importorskip("scipy.stats")
    pytest.importorskip("pandas")
    step, forms, p, samples, proof = _proof(name, case)
    fields, expected, info, summary = _reference(name, p, samples)
    ctx = _Context(**p)
    step.run(ctx, forms)
    assert list(ctx) == ["test"] and ctx.step_params == proof["parameters"]
    actual = _snapshot(ctx["test"])
    assert [_snapshot(x) for x in forms] == proof["inputs"]
    assert actual["axis_info"] == {} and actual["dtype"] == "float32"
    assert actual["info"] == dict(info, missing_code=None)
    log = step.export(ctx)
    assert log.keys() == summary.keys()
    for k, v in summary.items():
        if k in ("statistic", "p", "median"):
            assert log[k] == pytest.approx(v, abs=1e-12, rel=0)
        else:
            assert log[k] == v
    labels = {"statistic": {v: i for i, v in enumerate(fields)}}
    if name == "mood_median_test":
        labels.update(value={"value": 0})
        assert actual["dims"] == ["statistic", "value"]
        expected = np.asarray(expected)[:, None]
    else:
        labels.update(feature={"measure": 0})
        assert actual["dims"] == ["feature", "statistic"]
        expected = np.asarray(expected)[None, :]
    assert actual["labels"] == labels and np.shape(actual["data"]) == expected.shape
    errors = np.abs(np.asarray(actual["data"]) - expected)
    assert np.isfinite(errors).all()
    proof.update(reference=METHODS[name], expected=expected.tolist(), observed=actual, observed_log=log,
                 reference_log=summary, reference_samples=[v.tolist() for v in samples], absolute_error=errors.tolist(),
                 tolerance=ATOL, deviation=float(errors.max()),
                 conclusion="matched" if errors.max() <= ATOL else "discrepancy")
    _record(record_property, proof)
    if name == "yuen_test" and p["trim"] > 0:
        # Historical interpolated clipping can change standard errors and degrees of freedom.
        assert errors[0, [0, 6, 7, 8, 9]].max() <= ATOL
        assert errors[0, 1:6].min() > ATOL
        assert proof["conclusion"] == "discrepancy"
    elif name == "mood_scale" and case == "ties":
        assert errors[0, 2:].max() == 0 and errors[0, :2].min() > ATOL
        assert proof["conclusion"] == "discrepancy"
    else:
        assert proof["conclusion"] == "matched" and errors.max() <= ATOL


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("fault", ["absent_column", "invalid_group"])
def test_invalid_input_stops_without_output(name, fault, record_property):
    pytest.importorskip("scipy.stats")
    pytest.importorskip("pandas")
    step, forms, params, _, proof = _proof(name, "ordered")
    if fault == "absent_column":
        params["group_label"] = "missing"
        message = "not found"
    elif name == "mood_median_test":
        forms[0].data[:, 1] = 0
        message = "at least two groups"
    else:
        params["group_b"] = params["group_a"]
        message = "must differ"
    proof.update(inputs=[_snapshot(x) for x in forms], parameters=deepcopy(params))
    ctx = _Context(**params)
    with pytest.raises(StepError, match=message) as error:
        step.run(ctx, forms)
    assert not ctx and ctx.step_params == proof["parameters"] and [_snapshot(x) for x in forms] == proof["inputs"]
    proof.update(case=fault, conclusion="rejection", expected_error=message, error=str(error.value), outputs=[])
    _record(record_property, proof)
