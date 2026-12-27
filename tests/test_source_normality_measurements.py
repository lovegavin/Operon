"""Original normality tests compared directly under docs/protocol/operator.md."""

from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pytest

from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


SKEW = ("agostino_skewness", "agostino_test")
KURTOSIS = ("anscombe_glynn", "anscombe_test")
NAMES = (*SKEW, *KURTOSIS, "shapiro_wilk", "anderson_darling", "pearson_test")
CASES = ("ordered", "transposed", "missing", "permuted")
ROW = {"agostino_test": "agostino", "anscombe_test": "anscombe", "pearson_test": "pearson_test"}
LOG_ATOL = 5e-11
FORM_ATOL = 2e-6


def _fixture(name, case):
    values = [((i * 17 + 3) % 43 - 19) / 8 + (i % 5)**2 / 8 + (3 if i in (2, 29, 31) else 0)
              for i in range(48)]
    ids = [f"obs-{i:03d}" for i in range(len(values))]
    columns = ["1", "001"]
    rows = [[-i, x] for i, x in enumerate(values)]
    params = dict(value_label="001", sample_dim="sample", feature_dim="feature", output="analysis")
    if case == "permuted":
        ids.reverse()
        rows = [row[::-1] for row in rows[::-1]]
        columns.reverse()
    elif case == "missing":
        for i in (0, 8, 34):
            rows[i][1] = np.nan
        values = [x for i, x in enumerate(values) if i not in (0, 8, 34)]
    if name in SKEW + KURTOSIS:
        tails = ("negative", "positive") if name == "agostino_skewness" else ("less", "greater")
        params["alternative"] = ("two-sided", *tails, "two-sided")[CASES.index(case)]
    if name == "pearson_test":
        params.update(n_classes=6 if case != "missing" else 5, adjust=case != "transposed")
    return _matrix(rows, ids, "feature", columns, case in ("transposed", "missing")), params, values


def _reference(name, p, x):
    from scipy import stats
    from statsmodels.stats.diagnostic import normal_ad

    n = len(x)
    if name in SKEW + KURTOSIS:
        skew = name in SKEW
        value = stats.skew(x, bias=True) if skew else stats.kurtosis(x, fisher=False, bias=True)
        test = stats.skewtest if skew else stats.kurtosistest
        method = "scipy.stats.skew + skewtest" if skew else "scipy.stats.kurtosis + kurtosistest"
        alt = p["alternative"]
        result = test(x, alternative={"positive": "greater", "negative": "less"}.get(alt, alt))
        if name in ROW:
            field = "skewness" if skew else "kurtosis"
            data = {field: value, "z": result.statistic, "p_value": result.pvalue, "n": n}
            return method, data, dict(method=name)
        data = {"skew" if skew else "kurt": value, "z": result.statistic, "p": result.pvalue, "n": n}
        label = "D'Agostino skewness" if skew else "Anscombe-Glynn kurtosis"
        return method, data, dict(method=label, alternative=alt)
    if name == "shapiro_wilk":
        result = stats.shapiro(x)
        return "scipy.stats.shapiro", dict(W=result.statistic, p=result.pvalue, n=n), dict(
            method="shapiro-wilk", approximation="AS R94")
    if name == "anderson_darling":
        a, probability = normal_ad(np.asarray(x))
        values = dict(A=a, A_adjusted=a * (1 + 0.75 / n + 2.25 / n**2), p=probability, n=n)
        return "statsmodels.stats.diagnostic.normal_ad", values, dict(
            method="Anderson-Darling normality", parameters="estimated mean and sd")
    assert name == "pearson_test"
    k = p["n_classes"]
    cutoffs = stats.norm.ppf(np.arange(1, k) / k, loc=np.mean(x), scale=np.std(x, ddof=1))
    counts = np.histogram(x, bins=[-np.inf, *cutoffs, np.inf])[0]
    lost = 2 if p["adjust"] else 0
    result = stats.chisquare(counts, ddof=lost)
    data = dict(statistic=result.statistic, df=k - 1 - lost, p_value=result.pvalue, n_classes=k, n=n)
    return "scipy.stats.norm.ppf + numpy.histogram + scipy.stats.chisquare", data, dict(
        method=name, adjust=p["adjust"])


def _log(name, data, params):
    log = dict(data)
    if name in ("agostino_test", "anscombe_test"):
        log["statistic"] = log.pop("z")
    if name in ("agostino_skewness", "anscombe_glynn"):
        log["alternative"] = params["alternative"]
    return log


def _record(record_property, proof, **values):
    import scipy
    import statsmodels

    evidence = dict(proof, test_sha256=_sha(Path(__file__)), versions={
        "numpy": np.__version__, "scipy": scipy.__version__, "statsmodels": statsmodels.__version__},
        limitations="Finite synthetic samples with selective missing cells. No assessment of test power.", **values)
    record_property("source_normality", json.dumps(evidence, allow_nan=False, sort_keys=True))


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("case", CASES)
def test_source_normality_against_external_implementations(name, case, record_property):
    step, proof = _source(name)
    form, params, values = _fixture(name, case)
    before = _snapshot(form)
    ref, expected, meta = _reference(name, params, values)
    expected_log = _log(name, expected, params)
    ctx = _Context(**params)
    step.run(ctx, [form])
    assert list(ctx) == ["analysis"] and before == _snapshot(form)
    output = _snapshot(ctx["analysis"])
    names = {key: i for i, key in enumerate(expected)}
    if name in ROW:
        assert output["dims"] == ["test", "value"]
        assert output["labels"] == {"test": {ROW[name]: 0}, "value": names}
    else:
        assert output["dims"] == ["statistic", "value"]
        assert output["labels"] == {"statistic": names, "value": {"value": 0}}
    assert output["info"] == dict(meta, missing_code=None) and output["axis_info"] == {}
    assert output["dtype"] == "float32"
    actual = dict(zip(expected, np.ravel(output["data"]), strict=True))
    log = step.export(ctx)
    assert log.keys() == expected_log.keys()
    if "alternative" in expected_log:
        assert log["alternative"] == expected_log["alternative"]
    deviations = {k: abs(float(actual[k] - v)) for k, v in expected.items()}
    log_errors = {k: abs(float(log[k] - v)) for k, v in expected_log.items() if k != "alternative"}
    assert all(np.isfinite(d) for d in [*deviations.values(), *log_errors.values()])
    different = {k for k, d in deviations.items() if d > FORM_ATOL}
    different_log = {k for k, d in log_errors.items() if d > LOG_ATOL}
    opposite = None
    if name in ("agostino_test", "anscombe_test") and params["alternative"] in ("less", "greater"):
        opposite = "less" if params["alternative"] == "greater" else "greater"
        _, reversed_tail, _ = _reference(name, dict(params, alternative=opposite), values)
        assert different == different_log == {"p_value"}
        assert abs(actual["p_value"] - reversed_tail["p_value"]) <= FORM_ATOL
        assert abs(log["p_value"] - reversed_tail["p_value"]) <= LOG_ATOL
    else:
        assert not different and not different_log
    _record(record_property, proof, case=case, inputs=[before], parameters=params, reference=ref,
            expected=expected, expected_log=expected_log, output=output, log=log, absolute_error=deviations,
            log_error=log_errors, tolerance=dict(form=FORM_ATOL, log=LOG_ATOL), finite_samples=len(values),
            matches_opposite_tail=opposite, conclusion="differs" if opposite else "matched")


@pytest.mark.parametrize("name", NAMES)
def test_source_normality_rejections(name, record_property):
    _, proof = _source(name)
    form, params, _ = _fixture(name, "ordered")
    cases = dict(missing_column=({"value_label": "absent"}, "not found"),
                 missing_axis=({"sample_dim": "other"}, "expected dims"),
                 too_few=({}, "sample size"), constant=({}, "zero variance|constant"))
    if name == "pearson_test":
        cases.update(no_degrees=({"n_classes": 3}, "too small"))
    rejected = {}
    for fault, (changes, pattern) in cases.items():
        sample = deepcopy(form)
        if fault == "too_few":
            sample.data[2:, 1] = np.nan
        if fault == "constant":
            sample.data[:, 1] = 4
        before = _snapshot(sample)
        args = dict(params, **changes)
        ctx = _Context(**args)
        step, _ = _source(name)
        with pytest.raises(StepError, match=pattern) as exc:
            step.run(ctx, [sample])
        assert not ctx and before == _snapshot(sample)
        rejected[fault] = dict(parameters=args, reason=str(exc), inputs=[before])
    _record(record_property, proof, case="invalid", rejected=rejected, conclusion="rejected")
