"""Check historical trend and count summaries separately from docs/protocol/operator.md release evidence."""

from copy import deepcopy
from importlib.metadata import version
from itertools import combinations, groupby
import json
import math
from pathlib import Path
from statistics import mean, median, pvariance
import sys

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


COX, SIGN, RUNS, PAGE, COUNT = "cox_stuart", "cox_stuart_test", "runs_test", "page_test", "poisson_test"
METHODS = (COX, SIGN, RUNS, PAGE, COUNT)
FORM_ATOL, LOG_ATOL = 5e-6, 5e-11
IDS = ["001", "1", "x,3", "甲", *[f"id_{i}" for i in range(4, 12)]]


def _fixture(name, case):
    params = dict(output="test", value_label="01")
    values = np.array([-3, 1, 2, 4, -4, 5, 1, 2, 0, 4, 3, -5], dtype=float)
    names = ["1", "01"]
    if case == "reversed":
        values = values[::-1]
    if case == "incomplete":
        values[2] = np.nan
    if name == SIGN:
        params["alternative"] = {"reversed": "decreasing", "transpose": "increasing"}.get(case, "two-sided")
    if name == RUNS:
        params.update(alternative={"reversed": "less", "transpose": "greater"}.get(case, "two-sided"))
        if case != "ordered":
            params["threshold"] = 1.
    if name == PAGE:
        params = dict(output="test", block_dim="sample", treatment_dim="feature")
        n = 9 if case == "approximate" else 4
        names = [str(i) for i in range(n)]
        matrix = np.array([np.roll(np.arange(n), i % 3) for i in range(len(IDS))], dtype=float)
        if case == "reversed":
            matrix = matrix[:, ::-1]
    elif name == COUNT:
        params = dict(output="test", counts_label="01", exposure_label="1", rate=1.25,
                      alternative={"reversed": "less", "transpose": "greater"}.get(case, "two-sided"),
                      confidence=.9 if case == "transpose" else .95)
        matrix = np.column_stack((np.arange(1., len(IDS) + 1) / 2, np.abs(values)))
    else:
        matrix = np.column_stack((np.arange(len(IDS)), values))
    data = _matrix(matrix, IDS, "feature", names, case == "transpose")
    return params, data, matrix


def _cox(name, p, x):
    from scipy.stats import binomtest

    half = len(x) // 2
    changes = [np.sign(b - a) for a, b in zip(x[:half], x[-half:], strict=True) if a != b]
    up, n = changes.count(1), len(changes)
    alt = p.get("alternative", "two-sided")
    direction = {"increasing": "greater", "decreasing": "less"}.get(alt, alt)
    prob = binomtest(up, n, alternative=direction).pvalue if n else 1.
    if name == COX:
        return (dict(pairs_increasing=up, n_pairs=n, p_value=prob),
                dict(statistic=up, n_pairs=n, p_value=prob), dict(method=COX, alternative="two.sided"))
    fields = dict(t=up, p=prob, n=n, n_pairs=half, ties=half - n)
    text = "non-randomness" if alt == "two-sided" else alt + " trend"
    return fields, dict(fields, alternative=alt), dict(method="Cox-Stuart sign test", alternative=text)


def _run_count(sequence):
    return sum(1 for _ in groupby(sequence))


def _runs(p, x):
    from scipy.stats import norm
    from statsmodels.sandbox.stats.runs import runstest_1samp

    threshold = p.get("threshold", median(x))
    signs = [v > threshold for v in x if v != threshold]
    n, high = len(signs), sum(map(int, signs))
    permutations = [_run_count(int(i in chosen) for i in range(n)) for chosen in combinations(range(n), high)]
    z, prob = runstest_1samp(np.asarray(signs, dtype=float), cutoff=.5, correction=False)
    assert abs(z - (_run_count(signs) - mean(permutations)) / math.sqrt(pvariance(permutations))) <= LOG_ATOL
    alt = p["alternative"]
    if alt != "two-sided":
        prob = norm.cdf(z) if alt == "less" else norm.sf(z)
    fields = dict(statistic=float(z), p=float(prob), runs=_run_count(signs), expected_runs=mean(permutations),
                  variance=pvariance(permutations), n1=high, n2=n - high, n=n, threshold=threshold)
    return fields, dict(fields, alternative=alt), dict(method="normal_approximation", alternative=alt, threshold=threshold)


def _page(matrix):
    from scipy.stats import norm, page_trend_test

    m, n = matrix.shape
    exact = n == 4
    ref = page_trend_test(matrix, method="exact" if exact else "asymptotic")
    z = None if exact else float(norm.isf(ref.pvalue))
    fields = dict(L=float(ref.statistic), p=float(ref.pvalue), z=z, n_blocks=m, n_treatments=n, exact=int(exact))
    return fields, dict(fields, exact=exact), dict(alternative="increasing treatment order",
                                                  method="exact" if exact else "normal approximation")


def _count(p, matrix):
    from scipy.stats import chi2, poisson

    alpha = 1. - p["confidence"]
    rows, labels = [], {}
    for label, (exposure, count) in zip(IDS, matrix.tolist(), strict=True):
        if not math.isfinite(count):
            continue
        labels[f"{len(rows)}:{label}"] = len(rows)
        mu = exposure * p["rate"]
        if p["alternative"] == "two-sided":
            # Enumerate the probability mass directly, including all equally likely counts.
            assert poisson.sf(120, mu) < 1e-35
            mass = poisson.pmf(np.arange(121), mu)
            prob = math.fsum(mass[mass <= mass[int(count)] * (1 + 1e-7)])
        elif p["alternative"] == "less":
            prob = poisson.cdf(count, mu)
        else:
            prob = poisson.sf(count - 1, mu)
        lo = chi2.ppf(alpha / 2, 2 * count) / (2 * exposure) if count else 0.
        hi = chi2.isf(alpha / 2, 2 * (count + 1)) / (2 * exposure)
        rows.append([count / exposure, lo, hi, prob, mu])
    log = dict(null_rate=p["rate"], alternative=p["alternative"])
    info = dict(log, confidence=p["confidence"], method="exact Poisson", n_observations=len(rows))
    fields = ["rate", "ci_low", "ci_high", "p_value", "expected"]
    log.update({k: [float(r[i]) for r in rows] for i, k in enumerate(fields[:-1])})
    return (np.asarray(rows), log, info, ["observation", "statistic"],
            dict(observation=labels, statistic={k: i for i, k in enumerate(fields)}))


def _reference(name, p, matrix):
    x = [v for v in matrix[:, 1].tolist() if math.isfinite(v)]
    if name == COUNT:
        return _count(p, matrix)
    if name in (COX, SIGN):
        fields, log, info = _cox(name, p, x)
    elif name == RUNS:
        fields, log, info = _runs(p, x)
    else:
        fields, log, info = _page(matrix)
    indexed = {k: i for i, k in enumerate(fields)}
    values = np.asarray(list(fields.values()), dtype=float)
    if name == COX:
        return values[None, :], log, info, ["test", "value"], dict(test={COX: 0}, value=indexed)
    return values[:, None], log, info, ["statistic", "value"], dict(statistic=indexed, value={"value": 0})


def _prepare(name, case):
    pytest.importorskip("scipy.stats")
    pytest.importorskip("statsmodels.sandbox.stats.runs")
    p, data, matrix = _fixture(name, case)
    step, evidence = _source(name)
    base = (SEED / evidence["source"]).parent
    helpers = ["_stats21_common.py"] if name != PAGE else []
    if name != COUNT:
        helpers.append("_ext_common.py")
    if name in (SIGN, PAGE):
        helpers.append("_stats20_common.py")
    evidence.update(test_sha256=_sha(Path(__file__)), helper_sha256={k: _sha(base / k) for k in helpers},
                    case=case, input_arity=1, python=sys.version.split()[0],
                    versions={k: version(k) for k in ("scipy", "statsmodels", "numpy", "pandas")},
                    limitations="Synthetic, source only. No release credit. Equal-tailed intervals for all Poisson tails.")
    return step, p, data, matrix, evidence


def _record(record_property, evidence):
    record_property("source_trend", json.dumps(evidence, sort_keys=True, allow_nan=False))


@pytest.mark.parametrize("name,case", [
    (name, case) for name in METHODS
    for case in ("ordered", "transpose", "reversed", "approximate" if name == PAGE else "incomplete")
])
def test_historical_trend_and_count_form(name, case, record_property):
    step, p, data, matrix, evidence = _prepare(name, case)
    expected, ref_log, info, dims, labels = _reference(name, p, matrix)
    evidence.update(parameters=deepcopy(p), inputs=[_snapshot(data)])
    ctx = _Context(**p)
    step.run(ctx, [data])
    assert ctx.step_params == evidence["parameters"] and list(ctx) == ["test"]
    assert [_snapshot(data)] == evidence["inputs"]
    result = _snapshot(ctx["test"])
    assert result["dims"] == dims and result["labels"] == labels and not result["axis_info"]
    assert result["dtype"] == "float32" and result["info"] == dict(info, missing_code=None)
    actual = np.asarray(result["data"], dtype=float)
    assert actual.shape == expected.shape and np.array_equal(np.isnan(actual), np.isnan(expected))
    errors = np.abs(actual - expected)
    log = deepcopy(step.export(ctx))
    assert log.keys() == ref_log.keys()
    log_error = {}
    for k, target in ref_log.items():
        if target is None:
            assert math.isnan(log[k])
            log[k] = None
        elif type(target) in (bool, str, int):
            assert log[k] == target
        else:
            assert np.shape(target) == np.shape(log[k])
            log_error[k] = float(np.max(np.abs(np.asarray(target) - log[k])))
    deviation = float(np.nanmax(errors))
    log_max = max(log_error.values())
    matched = deviation <= FORM_ATOL and log_max <= LOG_ATOL
    reference = {PAGE: "scipy.stats.page_trend_test", COUNT: "scipy.stats.poisson and chi2",
                 RUNS: "statsmodels.runstest_1samp and exhaustive conditional permutation moments"}
    evidence.update(reference=reference.get(name, "scipy.stats.binomtest on non-tied pairs"),
                    expected=np.where(np.isnan(expected), None, expected).tolist(), observed=result,
                    absolute_error=np.where(np.isnan(errors), None, errors).tolist(), deviation=deviation,
                    observed_log=log, reference_log=ref_log, log_absolute_error=log_error,
                    tolerance=FORM_ATOL, log_tolerance=LOG_ATOL, conclusion="pass" if matched else "difference")
    _record(record_property, evidence)
    assert matched


@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("fault", ["missing", "invalid"])
def test_trend_and_count_reject_unusable_input(name, fault, record_property):
    step, p, data, _, evidence = _prepare(name, fault)
    if fault == "missing":
        data.data[:] = np.nan
    elif name == COUNT:
        data.data[0, 0] = 0
    elif name == PAGE:
        data.data[0, 0] = data.data[0, 1]
    elif name == RUNS:
        data.data[:, 1] = 1
    else:
        p["value_label"] = "absent"
    evidence.update(parameters=deepcopy(p), inputs=[_snapshot(data)])
    ctx = _Context(**p)
    with pytest.raises(StepError) as error:
        step.run(ctx, [data])
    assert str(error.value) and not ctx
    assert ctx.step_params == evidence["parameters"] and [_snapshot(data)] == evidence["inputs"]
    evidence.update(expected="StepError", observed=str(error.value), conclusion="rejected")
    _record(record_property, evidence)
