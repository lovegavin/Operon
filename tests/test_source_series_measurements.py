"""Recheck order-sensitive original time-series methods under docs/protocol/operator.md."""

from copy import deepcopy
import json
import math
from pathlib import Path
from random import Random
import warnings

import numpy as np
import pytest

from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


CORRELATION = ("acf", "pacf")
PORTMANTEAU = ("ljung_box", "box_pierce")
ARCH = ("arch_lm", "arch_test")
UNIT = ("adf_test", "kpss_test")
NAMES = (*CORRELATION, *PORTMANTEAU, *ARCH, *UNIT)
CASES = ("ordered", "transposed", "missing", "reversed")
F32_ATOL = 2e-5
F64_ATOL = 2e-10


def _input(name, case):
    # Time is the row position. Neither label spelling nor dict iteration order encodes it.
    rng = Random(2409)
    values = []
    for i in range(96):
        lag = 0 if not i else round(values[-1] / 2, 4)
        values.append(lag + rng.randrange(-100, 101) / 32 + i / 128)
    ids = [f"t-{(i * 29) % 97:03d}" for i in range(len(values))]
    if case == "missing":
        for i in (0, 8, 15, 38, 95):
            values[i] = np.nan
    if case == "reversed":
        ids.reverse()
        values.reverse()
    p = dict(value_label="001", output="result", lags=(4, 4, 7, 3)[CASES.index(case)])
    if name in CORRELATION:
        p["alpha"] = 0.10 if case == "missing" else 0.05
    if name == "box_pierce":
        p["fitdf"] = 1 if case == "missing" else 0
    if name == "arch_test":
        p["demean"] = case in ("missing", "reversed")
    if name in UNIT:
        p["regression"] = "ct" if case in ("ordered", "transposed") else "c"
        if case == "reversed":
            del p["lags"]
    form = _matrix([[i, x] for i, x in enumerate(values)], ids, "feature", ["1", "001"], case == "transposed")
    series = np.array([v for v in values if math.isfinite(v)])
    return form, p, series


def _direct(name, p, x):
    from statsmodels.stats.diagnostic import acorr_ljungbox, het_arch
    from statsmodels.tools.sm_exceptions import InterpolationWarning
    from statsmodels.tsa.stattools import acf, adfuller, kpss, pacf

    n, lags = len(x), p.get("lags")
    if name in CORRELATION:
        alpha = p["alpha"]
        if name == "acf":
            v, ci = acf(x, nlags=lags, fft=False, alpha=alpha, bartlett_confint=True)
            info = dict(method="statsmodels_acf", n=n, alpha=alpha)
            start = 0
        else:
            v, ci = pacf(x, nlags=lags, method="ywm", alpha=alpha)
            info = dict(method="statsmodels_pacf_ywm", n=n, alpha=alpha)
            start = 1
        fields = [name, "ci_lower", "ci_upper"]
        rows = np.column_stack((v, ci))[start:]
        log = dict(n=n, lags=lags, alpha=alpha, **{name: v[start:].tolist()})
        return "statsmodels.tsa.stattools." + name, rows, fields, info, log
    if name in PORTMANTEAU:
        fitdf = p.get("fitdf", 0)
        table = acorr_ljungbox(x, lags=[lags], boxpierce=True, model_df=fitdf, return_df=True)
        prefix = "bp" if name == "box_pierce" else "lb"
        row = dict(Q=float(table[prefix + "_stat"].iloc[0]), df=lags - fitdf,
                   p=float(table[prefix + "_pvalue"].iloc[0]), n=n, lags=lags)
        if prefix == "bp":
            row.update(fitdf=fitdf)
        ref, info, log = "statsmodels.stats.diagnostic.acorr_ljungbox", dict(method=name), row
    elif name in ARCH:
        values = x - x.mean() if p.get("demean") else x
        lm, prob, f, pf = het_arch(values, nlags=lags)
        ref = "statsmodels.stats.diagnostic.het_arch"
        if name == "arch_lm":
            row = dict(statistic=lm, p=prob, df=lags, f_statistic=f, f_p=pf, lags=lags, n=n)
            info, log = dict(method="Engle ARCH LM", lags=lags, n=n, null="no ARCH effects"), row
        else:
            row = dict(lm_statistic=lm, lm_p=prob, f_statistic=f, f_p=pf, lags=lags, n=n)
            info, log = dict(method=name), dict(row, demean=p["demean"])
    elif name == "adf_test":
        ref = "statsmodels.tsa.stattools.adfuller"
        opt = None if lags is not None else "AIC"
        statistic, prob, used, nobs, critical, *ic = adfuller(x, maxlag=lags, regression=p["regression"], autolag=opt)
        row = dict(statistic=statistic, p=prob, used_lag=used, nobs=nobs, n=n)
        info = dict(method="ADF", n=n, regression=p["regression"], autolag=opt, critical=critical)
        log = dict(row, critical=critical, ic_best=ic[0] if ic else None)
        row.update({"critical_" + k.replace("%", "pct"): critical[k] for k in ("1%", "5%", "10%")})
        row["ic_best"] = log["ic_best"]
    else:
        assert name == "kpss_test"
        ref = "statsmodels.tsa.stattools.kpss"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", InterpolationWarning)
            statistic, prob, used, critical = kpss(x, regression=p["regression"], nlags=lags or "auto")
        row = dict(statistic=statistic, p=prob, lags=used, n=n)
        info = dict(method="KPSS", n=n, regression=p["regression"], critical=critical)
        log = dict(row, critical=critical)
        for k in ("10%", "5%", "2.5%", "1%"):
            row["critical_" + k.replace(".", "_").replace("%", "pct")] = critical[k]
    return ref, np.array(list(row.values()), dtype=float).reshape(-1, 1), list(row), info, log


def _native(x):
    if isinstance(x, dict):
        return {k: _native(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_native(v) for v in x]
    if isinstance(x, np.generic):
        return _native(x.item())
    return None if isinstance(x, float) and math.isnan(x) else x


def _error(a, b):
    if isinstance(a, dict):
        assert a.keys() == b.keys()
        return max(_error(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return max(_error(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float):
        assert math.isfinite(a) and math.isfinite(b)
        return abs(a - b)
    assert a == b
    return 0


def _record(record_property, proof, **data):
    import scipy
    import statsmodels

    evidence = dict(proof, test_sha256=_sha(Path(__file__)), versions={
        "numpy": np.__version__, "statsmodels": statsmodels.__version__, "scipy": scipy.__version__},
        limitations=("Complete hourly temperature for one site and week. No stationarity claim."
                     if data.get("provenance") else "One synthetic series. Finite rows in positional order."),
        **data)
    record_property("source_series", json.dumps(_native(evidence), sort_keys=True, allow_nan=False))


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("case", CASES)
def test_series_against_statsmodels(name, case, record_property):
    _check_series(name, case, _input(name, case), record_property)


@pytest.mark.parametrize("name", NAMES)
def test_huairou_hourly_against_statsmodels(name, record_property):
    from field_observations import ID, observations

    _, frame, _, _, details = observations("huairou")
    values = frame.TEMP.to_numpy()
    assert len(values) == 168 and np.isfinite(values).all()
    form = _matrix(values[:, None], frame[ID].tolist(), "feature", ["TEMP"], True)
    params = dict(_input(name, "ordered")[1], value_label="TEMP", lags=6)
    provenance = dict(details["source"], rows=168, key=details["key"], field="TEMP", spacing="1 hour")
    _check_series(name, "huairou", (form, params, values), record_property, provenance)


def _check_series(name, case, fixture, record_property, provenance=None):
    form, p, x = fixture
    before = _snapshot(form)
    step, proof = _source(name)
    reference, expected, fields, info, log = _direct(name, p, x)
    ctx = _Context(**p)
    step.run(ctx, [form])
    raw_log = step.export(ctx)
    if name == "adf_test" and "lags" in p:
        assert math.isnan(raw_log["ic_best"]) and log["ic_best"] is None
    assert list(ctx) == ["result"] and _snapshot(form) == before
    output = _snapshot(ctx["result"])
    labels = {k: i for i, k in enumerate(fields)}
    if name in CORRELATION:
        assert output["dims"] == ["lag", "statistic"]
        start = int(name == "pacf")
        assert output["labels"] == {"lag": {str(i + start): i for i in range(len(expected))}, "statistic": labels}
    else:
        assert output["dims"] == ["statistic", "value"]
        assert output["labels"] == {"statistic": labels, "value": {"value": 0}}
    assert output["axis_info"] == {} and output["info"] == dict(info, missing_code=None)
    assert output["dtype"] == ("float64" if name == "arch_lm" else "float32")
    observed = np.asarray(output["data"], dtype=float)
    assert observed.shape == expected.shape and np.array_equal(np.isnan(observed), np.isnan(expected))
    assert not np.isinf(observed).any() and not np.isinf(expected).any()
    difference = np.abs(observed - expected)
    tol = F64_ATOL if name == "arch_lm" else F32_ATOL
    log_error = _error(_native(log), _native(raw_log))
    assert log_error <= F64_ATOL
    band_check = None
    if name == "pacf":
        # Also compare the reported limits as a zero-centered significance band.
        width = expected[:, 2] - expected[:, 0]
        band = np.column_stack((expected[:, 0], -width, width))
        band_check = dict(coefficient_max_abs=float(difference[:, 0].max()),
                          zero_centered_max_abs=float(np.max(np.abs(observed - band))),
                          estimate_centered_max_abs=float(difference[:, 1:].max()))
        assert band_check["coefficient_max_abs"] <= tol and band_check["estimate_centered_max_abs"] <= tol
        assert band_check["zero_centered_max_abs"] > tol
    else:
        assert np.nanmax(difference) <= tol
    _record(record_property, proof, case=case, parameters=p, inputs=[before], finite_samples=len(x),
            provenance=provenance,
            reference=reference, output=output, expected=expected.tolist(), expected_log=log, log=raw_log,
            absolute_error=difference.tolist(), deviation=float(np.nanmax(difference)), tolerance=tol,
            log_error=log_error, log_tolerance=F64_ATOL, issue=None, conclusion="matched",
            band_comparison=band_check, unavailable_log_fields=[k for k, v in _native(raw_log).items() if v is None])


@pytest.mark.parametrize("name", NAMES)
def test_reject_missing_or_insufficient_series(name, record_property):
    form, p, _ = _input(name, "ordered")
    _, proof = _source(name)
    failures = {}
    for fault, reason in (("column", "not found"), ("axis", "expected dims"),
                          ("lags", "less than|not enough"), ("short", "less than|not enough|at least")):
        params = deepcopy(p)
        sample = deepcopy(form)
        if fault == "column":
            params["value_label"] = "missing"
        if fault == "axis":
            params["feature_dim"] = "other"
        if fault == "lags":
            params["lags"] = 100
        if fault == "short":
            sample.data[3:, 1] = np.nan
        step, _ = _source(name)
        before = _snapshot(sample)
        ctx = _Context(**params)
        with pytest.raises(StepError, match=reason) as failure:
            step.run(ctx, [sample])
        assert not ctx and _snapshot(sample) == before
        failures[fault] = dict(inputs=[before], parameters=params, reason=str(failure.value))
    _record(record_property, proof, case="invalid", rejected=failures, conclusion="rejected")
