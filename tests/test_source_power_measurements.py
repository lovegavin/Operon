"""Historical scalar power calculations and two-Form counts under docs/protocol/operator.md."""

from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path
import sys

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


ANOVA, PROP, TTEST, RATES = "power_anova", "power_prop_test", "power_t_test", "poisson_means_test"
POWER = [
    (ANOVA, dict(effect_size=.28, n_per_group=25, k_groups=4)),
    (ANOVA, dict(effect_size=.14, n_per_group=7, k_groups=3, alpha=.01)),
    (ANOVA, dict(effect_size=.65, n_per_group=12, k_groups=2, alpha=.1)),
    (PROP, dict(p1=.25, p2=.56, nobs1=32, nobs2=71)),
    (PROP, dict(p1=.56, p2=.25, nobs1=71, nobs2=32)),
    (PROP, dict(p1=0., p2=.15, nobs1=9, nobs2=14, alpha=.01)),
    (PROP, dict(p1=1., p2=.8, nobs1=48, nobs2=16)),
    (TTEST, dict(effect_size=.36, nobs1=39)),
    (TTEST, dict(effect_size=.5, nobs1=16, nobs2=35, alternative="greater", alpha=.01)),
    (TTEST, dict(effect_size=.24, nobs1=12, ratio=1.5, alternative="less")),
    (TTEST, dict(effect_size=.37, test="paired", nobs1=28)),
    (TTEST, dict(effect_size=.42, test="one-sample", nobs1=41, alternative="greater")),
]
SCALAR_LIMIT, FORM_LIMIT = 5e-12, 5e-6


def _prepare(name, parameters, forms=()):
    pytest.importorskip("scipy.stats")
    pytest.importorskip("statsmodels.stats.power")
    step, evidence = _source(name)
    params = dict(parameters, output="test")
    base = (SEED / evidence["source"]).parent
    helpers = ["_ext_common.py", "_tests39_common.py"] if name == RATES else ["_power77_common.py"]
    assert step.definition["inputs_arity"] == len(forms)
    evidence.update(parameters=deepcopy(params), inputs=[_snapshot(f) for f in forms],
                    test_sha256=_sha(Path(__file__)), helper_sha256={k: _sha(base / k) for k in helpers},
                    input_arity=len(forms), python=sys.version.split()[0],
                    versions={k: version(k) for k in ("scipy", "statsmodels", "numpy", "pandas")},
                    limitations="Synthetic cases only. No release or capsule validation. "
                                + ("Two groups, equal observation time per sample." if name == RATES else
                                   "Parameter-only entry with neither a Form nor a raw file input."))
    return step, _Context(**params), evidence


def _power_reference(name, p):
    from statsmodels.stats import power
    from statsmodels.stats.proportion import proportion_effectsize

    alpha = p.get("alpha", .05)
    if name == ANOVA:
        k, n = p["k_groups"], p["n_per_group"]
        r = power.FTestAnovaPower().power(p["effect_size"], k * n, alpha, k_groups=k)
        values = dict(power=r, effect_size=p["effect_size"], n_per_group=n, n_total=k * n, k_groups=k,
                      alpha=alpha, df1=k - 1, df2=k * (n - 1))
        return "FTestAnovaPower.power", values, dict(method="statsmodels F-test ANOVA power", alternative="greater"), {}
    n = p["nobs1"]
    if name == PROP:
        m = p["nobs2"]
        h = proportion_effectsize(p["p1"], p["p2"])
        r = power.NormalIndPower().power(abs(h), n, alpha, ratio=m / n)
        values = dict(power=r, effect_size=h, p1=p["p1"], p2=p["p2"], nobs1=n, nobs2=m, alpha=alpha)
        info = dict(method="Cohen h with normal approximation", alternative="two-sided")
        return "proportion_effectsize + NormalIndPower.power", values, info, {}
    test = p.get("test", "two-sample")
    alt = p.get("alternative", "two-sided")
    direction = {"two-sided": "two-sided", "less": "smaller", "greater": "larger"}[alt]
    if test == "two-sample":
        m = p.get("nobs2", p.get("ratio", 1) * n)
        df = m + n - 2
        r = power.TTestIndPower().power(p["effect_size"], n, alpha, ratio=m / n, alternative=direction)
        method = "TTestIndPower.power"
    else:
        m, df = n, n - 1
        r = power.TTestPower().power(p["effect_size"], n, alpha, alternative=direction)
        method = "TTestPower.power"
    values = dict(power=r, effect_size=p["effect_size"], nobs1=n, nobs2=m, alpha=alpha, df=df)
    extra = dict(test=test, alternative=alt)
    return method, values, dict(method="statsmodels t-test power", ratio=m / n, **extra), extra


def _record(record_property, evidence):
    record_property("source_power", json.dumps(evidence, sort_keys=True, allow_nan=False))


@pytest.mark.parametrize("name,parameters", POWER)
def test_scalar_power_against_wrapped_method(name, parameters, record_property):
    step, ctx, evidence = _prepare(name, parameters)
    method, expected, info, extra = _power_reference(name, parameters)
    step.run(ctx, [])
    assert list(ctx) == ["test"] and ctx.step_params == evidence["parameters"]
    actual = _snapshot(ctx["test"])
    assert actual["dims"] == ["statistic", "value"] and actual["axis_info"] == {}
    assert actual["labels"] == {"statistic": {k: i for i, k in enumerate(expected)}, "value": {"value": 0}}
    assert actual["info"] == dict(missing_code=None, **info) and actual["dtype"] == "float64"
    result = np.array(list(expected.values()))[:, None]
    assert np.shape(actual["data"]) == result.shape
    errors = np.abs(result - np.asarray(actual["data"]))
    log = step.export(ctx)
    assert log.keys() == (expected | extra).keys() and extra.items() <= log.items()
    log_errors = {k: abs(float(log[k]) - float(v)) for k, v in expected.items()}
    deviation = max(float(errors.max()), max(log_errors.values()))
    evidence.update(reference="statsmodels.stats." + method, expected=result.tolist(), observed=actual,
                    observed_log=log, reference_log=expected | extra, absolute_error=errors.tolist(),
                    log_absolute_error=log_errors, tolerance=SCALAR_LIMIT, deviation=deviation,
                    conclusion="pass" if deviation <= SCALAR_LIMIT else "difference")
    _record(record_property, evidence)
    assert deviation <= SCALAR_LIMIT


def _rates(case):
    ids = ["001", "1", "sample,3", "四", "05", "06", "07", "08", "09"]
    counts = np.array([[1, 2, 0], [5, 0, 0], [2, 1, 0], [0, 4, 0], [2, 2, 0],
                       [3, 1, 0], [4, 2, 0], [0, 1, 0], [1, 1, 0]], dtype=float)
    arms = np.array([0, 1, 0, 1, 1, 0, 1, 1, 1])
    if case == "reversed":
        arms = 1 - arms
    if case == "absent_a":
        counts[arms == 0, 0] = 0
    params = dict(group_label="arm", group_a="0", group_b="1", confidence=.9 if case == "less" else .95,
                  alternative=case if case in ("greater", "less") else "two-sided")
    order = np.roll(np.arange(len(ids))[::-1], 2)
    forms = [_matrix(counts, ids, "feature", ["f1", "f2", "empty"], case in ("transpose", "less")),
             _matrix(arms[order, None], [ids[i] for i in order], "column", ["arm"], case != "transpose")]
    return params, forms, counts[arms == 0], counts[arms == 1]


def _rate_reference(a, b, p):
    from scipy.stats import beta, binomtest

    n, m = len(a), len(b)
    alt = p["alternative"]
    alpha = (1 - p["confidence"]) / (2 if alt == "two-sided" else 1)
    result = []
    for x, y in zip(a.sum(axis=0).astype(int).tolist(), b.sum(axis=0).astype(int).tolist(), strict=True):
        if x + y == 0:
            result.append([0, 0, n, m, 0, 0, np.nan, 1, np.nan, np.nan])
            continue
        probability = binomtest(x, x + y, n / (n + m), alternative=alt).pvalue
        lo = 0 if not x or alt == "less" else beta.ppf(alpha, x, y + 1)
        hi = 1 if alt == "greater" else beta.isf(alpha, x + 1, y)
        low_ratio = (m * lo) / (n * (1 - lo))
        high_ratio = np.inf if hi == 1 else (m * hi) / (n * (1 - hi))
        result.append([x, y, n, m, x / n, y / m, x * m / (n * y), probability, low_ratio, high_ratio])
    return np.asarray(result)


def _portable(values):
    return [[None if np.isnan(x) else "+inf" if np.isposinf(x) else float(x) for x in row] for row in values]


@pytest.mark.parametrize("case", ["ordered", "transpose", "reversed", "less", "greater", "absent_a"])
def test_conditional_counts_alignment_and_intervals(case, record_property):
    params, forms, a, b = _rates(case)
    step, ctx, evidence = _prepare(RATES, params, forms)
    expected = _rate_reference(a, b, params)
    step.run(ctx, forms)
    assert list(ctx) == ["test"] and ctx.step_params == evidence["parameters"]
    assert [_snapshot(f) for f in forms] == evidence["inputs"]
    actual = _snapshot(ctx["test"])
    fields = ("count_a", "count_b", "n_a", "n_b", "rate_a", "rate_b", "rate_ratio", "p", "ci_low", "ci_high")
    assert actual["labels"] == {"statistic": {k: i for i, k in enumerate(fields)},
                                "feature": {"f1": 0, "f2": 1, "empty": 2}}
    assert actual["dims"] == ["feature", "statistic"] and actual["dtype"] == "float32" and not actual["axis_info"]
    info = {k: v for k, v in params.items() if k != "group_label"}
    assert actual["info"] == dict(info, missing_code=None, test="conditional binomial exact", rate_ratio="rate_a / rate_b")
    assert step.export(ctx) == dict(info, n_features=3)
    values = np.asarray(actual["data"], dtype=float)
    assert values.shape == expected.shape
    assert np.array_equal(np.isnan(values), np.isnan(expected))
    assert np.array_equal(np.isposinf(values), np.isposinf(expected)) and not np.isneginf(values).any()
    finite = np.isfinite(expected)
    errors = np.zeros(expected.shape)
    errors[finite] = np.abs(values[finite] - expected[finite])
    deviation = float(errors.max())
    actual["data"] = _portable(values)
    evidence.update(case=case, reference="scipy.stats.binomtest and scipy.stats.beta quantiles",
                    reference_samples=[a.tolist(), b.tolist()], expected=_portable(expected), observed=actual,
                    observed_log=step.export(ctx), reference_log=dict(info, n_features=3), finite_mask=finite.tolist(),
                    absolute_error=errors.tolist(), tolerance=FORM_LIMIT, deviation=deviation,
                    conclusion="pass" if deviation <= FORM_LIMIT else "difference")
    _record(record_property, evidence)
    assert deviation <= FORM_LIMIT


@pytest.mark.parametrize("name,change,reason", [
    (ANOVA, dict(k_groups=1), "at least"),
    (ANOVA, dict(n_per_group=2.5), "integer"),
    (ANOVA, dict(effect_size=None), "required"),
    (PROP, dict(p1=.56), "must differ"),
    (PROP, dict(p2=-.1), "must be in"),
    (PROP, dict(alpha=1), "less than"),
    (TTEST, dict(nobs1=None), "required"),
    (TTEST, dict(test="independent"), "test must"),
    (TTEST, dict(alternative="both"), "alternative must"),
    (RATES, dict(observation=-1), "non-negative"),
    (RATES, dict(observation=.5), "integer-valued"),
    (RATES, dict(observation=None), "finite"),
    (RATES, dict(group_b="0"), "must differ"),
])
def test_unusable_values_rejected_before_publication(name, change, reason, record_property):
    if name == RATES:
        params, forms, _, _ = _rates("ordered")
        if "observation" in change:
            forms[0].data[0, 0] = change["observation"]
        else:
            params.update(change)
    else:
        params = next(p for key, p in POWER if key == name) | change
        forms = []
    step, ctx, evidence = _prepare(name, params, forms)
    with pytest.raises(StepError, match=reason) as error:
        step.run(ctx, forms)
    assert not ctx and ctx.step_params == evidence["parameters"]
    assert [_snapshot(f) for f in forms] == evidence["inputs"]
    evidence.update(case="invalid", fault=change, expected=reason, observed=str(error.value), conclusion="rejected")
    _record(record_property, evidence)
