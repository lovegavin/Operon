"""Ordered public weather observations. Source evidence only under docs/protocol/operator.md."""

from copy import deepcopy
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from field_observations import ID, observations
from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


RANDOM = ("bartels_rank", "difference_sign", "rank_test", "turning_point", "turning_point_test")
R_METHODS = (*RANDOM, "hurst_exponent", "approx_entropy", "mann_kendall")
PAIR = ("engle_granger", "granger_causality", "cross_correlation", "johansen")
METHODS = (*R_METHODS, *PAIR, "periodogram", "seasonal_decompose", "bds_test", "zivot_andrews", "von_neumann")
UNSUPPORTED = {"wrong_axis", "same_axis", "bad_field", "short", "empty", "bad_option", "flat",
               "unsupported_ties", "zero_distance", "duplicate_variable", "nonpositive", "disjoint", "huge_radius"}
OPTIONS = {
    "approx_entropy": ("embedding_dim", 0), "cross_correlation": ("alpha", 1.0),
    "difference_sign": ("alternative", "both"), "von_neumann": ("alternative", "both"),
    "periodogram": ("demean", "no"), "seasonal_decompose": ("period", 4.5),
    "bds_test": ("max_dim", 2.5), "zivot_andrews": ("trim", 0.5), "johansen": ("det_order", 0.5),
    "engle_granger": ("lags", -1), "granger_causality": ("max_lag", 1.5),
}
TIME = ("granger_causality", "mann_kendall")
F64 = {*RANDOM, *PAIR, "bds_test", "mann_kendall", "von_neumann", "zivot_andrews"}
TOLERANCE = dict(form_rtol32=8e-8, form_rtol64=3e-10, form_atol=3e-12, log_rtol=3e-10, log_atol=3e-12, kendall_rtol=5e-6)
R_PIN = {"randtests": "1.0.2", "pracma": "2.4.6", "Kendall": "2.2.2"}


def _cases(name):
    yield from ("ordered", "transpose", "reverse", "odd", "missing", "wrong_axis", "same_axis", "short", "empty")
    if name not in ("johansen", "mann_kendall"):
        yield "bad_field"
    if name not in ("periodogram", "seasonal_decompose"):
        yield "flat"
    if name in OPTIONS:
        yield "bad_option"
    if name in ("engle_granger", "granger_causality", "johansen"):
        yield "duplicate_variable"
    if name in ("zivot_andrews", "engle_granger"):
        yield "zero_lag"
    if name == "bds_test":
        yield from ("zero_distance", "explicit_radius", "huge_radius")
    if name == "seasonal_decompose":
        yield from ("nonpositive", "multiplicative")
    if name == "turning_point_test":
        yield "unsupported_ties"
    if name in ("rank_test", "turning_point", "turning_point_test"):
        yield "extreme"
    if name == "cross_correlation":
        yield "disjoint"


def _sample(name, case):
    _, table, _, _, details = observations("huairou")
    fields = ["TEMP", "PRES"]
    data, ids = table[fields].to_numpy(copy=True), table[ID].to_numpy()
    assert np.isfinite(data).all() and data.shape == (168, 2)
    changes = []
    if name == "turning_point_test" and case != "unsupported_ties":
        keep = np.r_[np.diff(data[:, 0]) != 0, True]
        data, ids = data[keep], ids[keep]
        changes.append("remove earlier adjacent temperature ties for strict turning points")
    if case == "reverse":
        data, ids = data[::-1].copy(), ids[::-1]
    if case == "odd":
        data, ids = data[:-1], ids[:-1]
    if case == "missing":
        data[[2, 15, 91], 0] = np.nan
        data[[10, 35], 1] = np.nan
    if case == "short":
        data, ids = data[:1], ids[:1]
    if case == "empty":
        data[:, 0] = np.nan
    if case == "flat":
        data[:, 0] = 1
    if case == "duplicate_variable":
        data[:, 1] = data[:, 0]
    if case == "extreme":
        if name == "rank_test":
            data[:, 0] = np.arange(len(data))
        else:
            data[:, 0] = np.arange(len(data)) % 2
    if case != "ordered":
        changes.append(case)
    if case == "multiplicative":
        fields.reverse()
        data = data[:, ::-1].copy()
    main, other = fields
    transposed = case == "transpose"
    label = "absent" if case == "bad_field" else main
    p = dict(output="result")
    if name == "cross_correlation":
        p.update(first_label=label, second_label=other, lags=7 if transposed else 12, alpha=0.1 if transposed else 0.05)
        right = ["absent" + v for v in ids] if case == "disjoint" else ids.tolist()
        forms = [_matrix(data[:, :1], ids, "feature", [main], transposed),
                 _matrix(data[::-1, 1:], right[::-1], "feature", [other], not transposed)]
    else:
        forms = [_matrix(data, ids, "feature", fields, transposed)]
        if name == "engle_granger":
            p.update(y_label=label, x_label=other, trend="ct" if transposed else "c", lags=None if transposed else 2)
        elif name == "granger_causality":
            p.update(effect_label=label, cause_label=other, max_lag=3 if transposed else 2)
        elif name == "johansen":
            p.update(det_order=-1 if transposed else 0, k_ar_diff=2 if transposed else 1)
        elif name == "mann_kendall":
            p.update(time_dim="sample")
        else:
            p.update(value_label=label)
    if name == "periodogram":
        p.update(detrend=transposed, demean=case != "odd")
    if name == "seasonal_decompose":
        p.update(period=13 if transposed else 24, two_sided=not transposed,
                 model="multiplicative" if case in ("multiplicative", "nonpositive") else "additive")
    if name == "approx_entropy":
        p.update(embedding_dim=3 if transposed else 2)
        if transposed:
            p.update(radius=1.125)
    if name == "zivot_andrews":
        p.update(regression="ct" if transposed else "c", lags=None if transposed else 3, trim=0.15)
    if name in ("difference_sign", "von_neumann") and case in ("reverse", "transpose"):
        p["alternative"] = "greater" if transposed else "less"
        if name == "von_neumann":
            p["unbiased"] = not transposed
    if name == "bds_test":
        p.update(max_dim=3 if transposed else 2)
        if transposed or case == "zero_distance":
            p["distance"] = 0.0 if case == "zero_distance" else 0.75
        if case in ("explicit_radius", "huge_radius"):
            p["epsilon"] = 1e6 if case == "huge_radius" else 1.0
    if case == "zero_lag":
        p["lags"] = 0
    if case in ("wrong_axis", "same_axis"):
        p["time_dim" if name in TIME else "sample_dim"] = "absent" if case == "wrong_axis" else "feature"
    if case == "bad_option":
        key, value = OPTIONS[name]
        p[key] = value
    provenance = dict(source=details["source"], key=details["key"], fields=fields, changes=changes,
                      units={k: details["source"]["units"][k] for k in fields}, rows=len(ids))
    if case == "extreme":
        provenance = None
    return forms, p, data, provenance


def _r_values(package, expr, x):
    runtime = Path(os.environ["OPERONSI_CLASSICAL_R"])
    code = ('x <- scan(file="stdin", quiet=TRUE)\n' + expr +
            '\ncat(as.character(getRversion()),as.character(packageVersion("' + package +
            '")),sprintf("%.17g", as.numeric(ans)))')
    output = subprocess.run([str(runtime), "--vanilla", "--slave", "-e", code], check=True,
                            input=" ".join(map(str, x)) + "\n", capture_output=True, text=True, timeout=60)
    rv, pv, *raw = output.stdout.split()
    assert pv == R_PIN[package]
    values = list(map(float, raw))
    return dict(implementation=package, version=pv, R=rv, runtime_sha256=_sha(runtime), expression=code,
                raw_output=values, stderr=output.stderr), values


def _form(data, dims, labels, info, log, ref):
    result = np.asarray(data, dtype=float)
    assert result.ndim == 2 and not np.isinf(result).any()
    axes = {axis: {str(k): i for i, k in enumerate(names)} for axis, names in zip(dims, labels, strict=True)}
    assert tuple(len(v) for v in axes.values()) == result.shape
    return dict(data=np.where(np.isnan(result), None, result).tolist(), dims=dims, labels=axes,
                axis_info={}, info=dict(info, missing_code=None)), log, ref


def _column(name, rows, properties, log, ref):
    return _form([[v] for v in rows.values()], ["statistic", "value"], [list(rows), ["value"]],
                 {"method": name, **properties}, log, ref)


def _randomness(name, x, p):
    alternative = p.get("alternative", "two-sided")
    tail = {"two-sided": "two.sided", "less": "left.sided", "greater": "right.sided"}[alternative]
    expr = {"bartels_rank": 'q <- randtests::bartels.rank.test(x,pvalue="normal")\n'
                             'ans <- c(q$rvn,q$statistic,q$mu,q$var,q$p.value,q$n,q$nm)',
            "turning_point": 'q <- randtests::turning.point.test(x)\nans <- c(q$statistic,q$tp,q$p.value,q$n)',
            "rank_test": 'q <- randtests::rank.test(x)\nans <- c(q$statistic,q$P,q$mu,q$var,q$p.value,q$parameter)',
            "difference_sign": f'q <- randtests::difference.sign.test(x,alternative="{tail}")\n'
                               'ans <- c(q$statistic,q$p.value,q$parameter,q$ds,sum(diff(x)==0))'}
    key = "turning_point" if name == "turning_point_test" else name
    # Preserve randtests' raw tail as well as R's direct survival probability.
    if tail == "two.sided":
        expr[key] += "\nans <- c(ans, 2*pnorm(-abs(q$statistic)))"
    else:
        expr[key] += "\nans <- c(ans, pnorm(q$statistic,lower.tail=" + ("TRUE" if tail == "left.sided" else "FALSE") + "))"
    ref, raw = _r_values("randtests", expr[key], x)
    fields = dict(bartels_rank="RVN z mu var p n sum_d2", difference_sign="z p n positive zeros",
                  rank_test="statistic P expected variance p_value n", turning_point="statistic turning_points p_value n")
    values = dict(zip(fields[key].split(), raw[:-1], strict=True))
    probability = "p" if "p" in values else "p_value"
    ref["raw_tail"] = values[probability]
    ref["tail_discrepancy"] = abs(values[probability] - raw[-1])
    ref["raw_tail_positive_lost"] = values[probability] == 0 < raw[-1]
    values[probability] = raw[-1]
    if name == "bartels_rank":
        return _column(name, values, dict(alternative="nonrandomness", p_method="normal"), values, ref)
    if name == "turning_point_test":
        n = values["n"]
        row = dict(turns=values["turning_points"], z=values["statistic"], expected=2*(n-2)/3,
                   variance=(16*n-29)/90, p=values["p_value"], n=n)
        return _column(name, row, dict(alternative="two-sided non-randomness"), row, ref)
    if name == "difference_sign":
        info = dict(method=name, alternative=alternative, n=values["n"], zeros=values["zeros"])
        return _form([[v] for v in values.values()], ["metric", "value"], [list(values), ["value"]], info,
                     dict(values, alternative=alternative), ref)
    info = dict(method=name)
    if name == "rank_test":
        info["alternative"] = "two.sided"
    return _form([list(values.values())], ["test", "value"], [[name], list(values)], info, values, ref)


def _r_reference(name, x, data, p):
    if name in RANDOM:
        return _randomness(name, x, p)
    if name == "mann_kendall":
        rows, refs = [], []
        for values in data.T:
            finite = values[np.isfinite(values)]
            expr = ("q <- Kendall::MannKendall(x)\nz <- (q$S-sign(q$S))/sqrt(q$varS)\n"
                    "ans <- c(q$S,q$S/choose(length(x),2),z,2*pnorm(-abs(z)),q$tau,q$sl,q$varS)")
            reference, raw = _r_values("Kendall", expr, finite)
            rows.append(raw[:4])
            refs.append(reference)
        return _form(rows, ["feature", "statistic"], [["TEMP", "PRES"], ["S", "tau", "z", "P"]], {},
                     dict(n_features=2, n_timepoints=len(data)), refs)
    if name == "approx_entropy":
        m = p["embedding_dim"]
        expr = f"r <- {p.get('radius', '0.2*sd(x)')}\nans <- c(pracma::approx_entropy(x, edim={m}, r=r),r)"
        ref, (a, r) = _r_values("pracma", expr, x)
        row = dict(approx_entropy=a, embedding_dim=m, radius=r, n=len(x))
        info = dict(method="approximate entropy", matching="Chebyshev", self_matches=True)
        return _column(name, row, info, row, ref)
    assert name == "hurst_exponent"
    expr = """
    h <- pracma::hurstexp(x, display=FALSE)$Hs
    if (length(x) %% 2 != 0) x <- c(x, mean(tail(x, 2)))
    lengths <- floor(.99*length(x)):length(x)
    hs <- sapply(lengths, function(k) {
        v <- x[seq_len(k)]
        log(diff(range(cumsum(v-mean(v))))/sd(v))/log(k)
    })
    matching <- lengths[abs(hs-h) < 1e-12]
    stopifnot(length(matching) == 1)
    ans <- c(h, matching)
    """
    ref, (h, n_used) = _r_values("pracma", expr, x)
    odd = bool(len(x) % 2)
    row = dict(hurst=h, n_original=len(x), n_used=int(n_used), padded=odd)
    info = dict(method="simple rescaled range", padding="mean of last two" if odd else "none")
    return _column(name, row, info, row, ref)


def _reference(name, p, data):
    from scipy import signal, stats
    from statsmodels.stats.stattools import durbin_watson
    from statsmodels.tsa import stattools
    from statsmodels.tsa.seasonal import seasonal_decompose
    from statsmodels.tsa.vector_ar.vecm import coint_johansen

    if name in PAIR:
        x, y = data[np.isfinite(data).all(axis=1)].T
    else:
        x = data[np.isfinite(data[:, 0]), 0]
    n = len(x)
    if name in R_METHODS:
        return _r_reference(name, x, data, p)
    if name == "von_neumann":
        factor = n/(n-1) if p.get("unbiased", True) else 1.0
        vn = float(durbin_watson(x - x.mean()))*factor
        variance = factor**2 * 4 * (n-2)/(n**2-1)
        z = (vn-2*factor)/math.sqrt(variance)
        info = dict(unbiased=p.get("unbiased", True), alternative=p.get("alternative", "two.sided"))
        prob = {"two.sided": 2*stats.norm.cdf(-abs(z)), "less": stats.norm.cdf(z), "greater": stats.norm.cdf(-z)}
        row = dict(VN=vn, z=z, p=prob[info["alternative"]], n=n)
        return _column(name, row, info, dict(row, expected=2*factor, variance=variance, **info),
                       "statsmodels.stats.stattools.durbin_watson on centered observations, "
                       "n/(n-1) for unbiased, scipy.stats.norm.cdf on standardized ratio")
    if name == "cross_correlation":
        lags, alpha = p["lags"], p["alpha"]
        positive = stattools.ccf(x, y, adjusted=False, fft=False, nlags=lags+1)
        negative = stattools.ccf(y, x, adjusted=False, fft=False, nlags=lags+1)
        values = np.r_[negative[:0:-1], positive]
        bound = stats.norm.isf(alpha/2) / np.sqrt(n)
        offsets = range(-lags, lags+1)
        log = dict(n=n, lags=lags, alpha=alpha)
        return _form([[v, -bound, bound] for v in values], ["lag", "statistic"],
                     [offsets, ["ccf", "ci_lower", "ci_upper"]], dict(log, method="pearson_lag_correlation"),
                     dict(log, ccf=[dict(lag=i, ccf=v) for i, v in zip(offsets, values, strict=True)]),
                     "statsmodels.tsa.stattools.ccf(adjusted=False) both directions; scipy.stats.norm.isf")
    if name == "bds_test":
        distance = p.get("distance", 1.5)
        eps = p.get("epsilon", distance * np.std(x, ddof=1))
        dim = p["max_dim"]
        stat, prob = stattools.bds(x, max_dim=dim, epsilon=p.get("epsilon"), distance=distance)
        values = np.column_stack((np.atleast_1d(stat), np.atleast_1d(prob)))
        log = dict(n=n, max_dim=dim, epsilon=eps, distance=distance)
        return _form(values, ["dimension", "statistic"], [range(2, dim+1), ["statistic", "p"]],
                     dict(log, method="statsmodels_bds"),
                     dict(log, statistics=[dict(dimension=i, statistic=a, p=b) for i, (a, b) in enumerate(values, 2)]),
                     "statsmodels.tsa.stattools.bds, no implicit epsilon override")
    if name == "periodogram":
        detrend = "linear" if p["detrend"] else "constant" if p["demean"] else False
        f, power = signal.periodogram(x, fs=1.0, detrend=detrend, return_onesided=False)
        f, power = np.abs(f[1:n//2+1]), power[1:n//2+1]
        info = dict(n_used=n, detrend=p["detrend"], demean=p["demean"])
        return _form(np.column_stack((f, power)), ["frequency", "statistic"],
                     [[f"{v:.12g}" for v in f], ["frequency", "spec"]], dict(info, method=name, df=2.0),
                     dict(info, frequencies=f.tolist(), spec=power.tolist()),
                     "scipy.signal.periodogram, two-sided density, positive bins including absolute Nyquist")
    if name == "seasonal_decompose":
        params = {k: p[k] for k in ("period", "model", "two_sided")}
        result = seasonal_decompose(x.copy(), **params, extrapolate_trend=0)
        fields = ["observed", "trend", "seasonal", "resid"]
        info = dict(params, n=n)
        return _form(np.column_stack([getattr(result, field) for field in fields]), ["time", "statistic"],
                     [range(n), fields], info, info, "statsmodels.tsa.seasonal.seasonal_decompose")
    if name == "granger_causality":
        lags = p["max_lag"]
        tests = stattools.grangercausalitytests(np.column_stack((x, y)), maxlag=lags)
        rows = [tests[i][0]["ssr_ftest"] for i in range(1, lags+1)]
        fields = dict(cause="PRES", effect="TEMP", max_lag=lags, n=n)
        return _form(rows, ["lag", "statistic"], [range(1, lags+1), ["F", "p", "df_denom", "df_num"]],
                     dict(fields, method="Granger causality (SSR F-test)"),
                     dict(fields, F=[v[0] for v in rows], p=[v[1] for v in rows]),
                     "statsmodels.tsa.stattools.grangercausalitytests ssr_ftest, effect first")
    if name == "johansen":
        args = dict(det_order=p["det_order"], k_ar_diff=p["k_ar_diff"])
        result = coint_johansen(np.column_stack((x, y)), **args)
        rows = np.column_stack((result.lr1, result.cvt, result.lr2, result.cvm, result.eig))
        fields = ("trace_stat trace_crit_90 trace_crit_95 trace_crit_99 max_eig_stat max_eig_crit_90 "
                  "max_eig_crit_95 max_eig_crit_99 eigenvalue").split()
        args.update(variables=["TEMP", "PRES"], n=n)
        log = dict(args, trace=result.lr1.tolist(), trace_critical=result.cvt.tolist(), max_eig=result.lr2.tolist(),
                   max_eig_critical=result.cvm.tolist(), eigenvalues=result.eig.tolist())
        return _form(rows, ["rank", "statistic"], [["r0", "r1"], fields], dict(args, method="Johansen"), log,
                     "statsmodels.tsa.vector_ar.vecm.coint_johansen")
    lag = p["lags"]
    keys = ["1%", "5%", "10%"]
    if name == "engle_granger":
        auto = "aic" if lag is None else None
        t, prob, critical = stattools.coint(x, y, trend=p["trend"], maxlag=lag, autolag=auto)
        row = dict(statistic=t, p=prob, n=n)
        args = dict(variables=["TEMP", "PRES"], trend=p["trend"], lags=lag)
        log = dict(row, critical=dict(zip(keys, critical, strict=True)), **args)
        row.update({"critical_"+k[:-1]+"pct": v for k, v in log["critical"].items()})
        return _column("Engle-Granger", row, dict(args, autolag=auto, n=n), log, "statsmodels.tsa.stattools.coint")
    assert name == "zivot_andrews"
    args = dict(trim=p["trim"], regression=p["regression"])
    t, prob, critical, used, bp = stattools.zivot_andrews(
        x.copy(), maxlag=lag, autolag="AIC" if lag in (None, 0) else None, **args)
    assert lag is None or used == lag
    row = dict(statistic=t, p=prob, break_index=bp, lag=used, n=n)
    row.update({"critical_"+k[:-1]+"pct": critical[k] for k in keys})
    info = dict(args, break_index_basis="zero-based", critical_values="statsmodels table")
    return _column(name, row, info, dict(row, **args), "statsmodels.tsa.stattools.zivot_andrews")


def _delta(expected, actual, *, rtol, atol, path=()):
    if isinstance(expected, dict):
        assert isinstance(actual, dict) and expected.keys() == actual.keys(), path
        return max((_delta(v, actual[k], rtol=rtol, atol=atol, path=(*path, k)) for k, v in expected.items()), default=0.)
    if isinstance(expected, list):
        assert isinstance(actual, list) and len(expected) == len(actual), path
        return max((_delta(x, y, rtol=rtol, atol=atol, path=(*path, i))
                    for i, (x, y) in enumerate(zip(expected, actual, strict=True))), default=0.)
    if expected is None or isinstance(expected, (bool, str, int)):
        assert actual == expected and (type(expected) is not bool or type(actual) is bool), (path, expected, actual)
        return 0.
    assert actual is not None and math.isfinite(actual) and math.isfinite(expected), path
    delta = abs(actual-expected)
    assert delta <= atol + rtol*abs(expected), (path, expected, actual, delta)
    return float(delta)


def _raw_probabilities(proof, record_property):
    reference = proof["reference"]
    if proof["operator"] == "mann_kendall":
        expected = [ref["raw_output"][5] for ref in reference]
        observed = [row[3] for row in proof["observed"]["form"]["data"]]
        rtol = TOLERANCE["kendall_rtol"]
    else:
        expected = [reference["raw_tail"]]
        log = proof["observed"]["log"]
        observed = [log["p"] if "p" in log else log["p_value"]]
        rtol = 2e-9
    errors = [abs(a-b) for a, b in zip(expected, observed, strict=True)]
    passed = all(math.isclose(a, b, rel_tol=rtol, abs_tol=0) for a, b in zip(expected, observed, strict=True))
    raw = dict(proof, expected=expected, observed=observed, metric="R package p.value versus operator",
               conclusion="matched" if passed else "discrepancy", tolerance=dict(relative=rtol, absolute=0),
               deviation=max(errors), errors=errors,
               issue=None if passed else "Raw package probability differs from direct normal tail at reported statistic",
               reference_raw_only=True)
    record_property("source_weather_r_raw", json.dumps(_native(raw), allow_nan=False, sort_keys=True))


def _native(v):
    if isinstance(v, dict):
        return {k: _native(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_native(x) for x in v]
    if isinstance(v, np.generic):
        return _native(v.item())
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    return v


def _check(name, expected, observed):
    tol = TOLERANCE
    target, actual = expected["form"], observed["form"]
    precision = tol["form_rtol64"] if actual["dtype"] == "float64" else tol["form_rtol32"]
    if name == "mann_kendall":
        precision = tol["kendall_rtol"]
    assert actual["labels"] == target["labels"] and actual["axis_info"] == {}
    out = _delta(target, actual, rtol=precision, atol=tol["form_atol"])
    log = _delta(expected["log"], observed["log"], rtol=tol["log_rtol"], atol=tol["log_atol"])
    for key in ("p", "p_value"):
        if key in expected["log"] and np.isscalar(expected["log"][key]):
            v = expected["log"][key]
            assert (observed["log"][key] > 0) == (v > 0)
            assert math.isclose(v, observed["log"][key], rel_tol=2e-9, abs_tol=0.)
    for axis, labels in target["labels"].items():
        for key, index in labels.items():
            if key in ("p", "p_value", "P") and not (name == "rank_test" and key == "P"):
                a, b = [np.take(np.array(f["data"], float), index, axis=f["dims"].index(axis)) for f in (actual, target)]
                assert np.all((b > 0) == (a > 0))
                np.testing.assert_allclose(a, b, rtol=precision, atol=0)
    return dict(form=out, log=log)


@pytest.mark.parametrize("name,case", [(n, case) for n in METHODS for case in _cases(n)])
def test_weather_series(name, case, isolated_runtime, record_property):
    if name in R_METHODS and not os.environ.get("OPERONSI_CLASSICAL_R"):
        pytest.skip("Requires the R reference packages")
    step, proof = _source(name)
    step.name = name
    forms, params, data, provenance = _sample(name, case)
    before = [_snapshot(f) for f in forms]
    root = (SEED / proof["source"]).parent
    helpers = ["_stats21_common", "_stats20_common", "_ext_common", "_timeseries63_common",
               "_metric_common", "_entropy69_common", "_cointegration_common"]
    reject = case in UNSUPPORTED or case == "missing" and name in ("periodogram", "seasonal_decompose")
    proof.update(case=case, parameters=params, inputs=before, environment=isolated_runtime, provenance=provenance,
                 versions={k: version(k) for k in ("scipy", "statsmodels", "numpy", "pandas")},
                 helper_sha256={m: _sha(root / (m + ".py")) for m in helpers}, test_sha256=_sha(Path(__file__)),
                 metric="elementwise absolute plus relative, exact axes and missingness, positive tails must survive",
                 tolerance=TOLERANCE, limitations="One station, one week. Missing rows removed in positional order "
                 "for finite-series methods. No inference of regular spacing after omission or proof of causation. "
                 "Legacy method metadata and positional time IDs are not current protocol delivery. "
                 "Kendall R single-precision S and variance converted to tau-a and a continuity-corrected z. "
                 "randtests raw probabilities retained alongside direct lower or survival tails.")
    if reject:
        proof.update(reference="precondition", expected="StepError and no output")
    else:
        target, log, ref = _reference(name, params, data)
        target["dtype"] = "float64" if name in F64 else "float32"
        proof.update(reference=ref, expected=dict(form=target, log=log))
    ctx = _Context(**deepcopy(params))
    try:
        step.run(ctx, forms)
    except StepError as exc:
        proof.update(observed=dict(error=str(exc), type="StepError"), conclusion="rejected" if reject else "error")
        assert str(exc) and not ctx
    except Exception as exc:
        proof.update(observed=dict(error=str(exc), type=type(exc).__name__), conclusion="uncaught_exception")
    else:
        assert list(ctx) == ["result"]
        observed = dict(form=_snapshot(ctx["result"]), log=step.export(ctx))
        proof.update(observed=observed, conclusion="unexpected_acceptance" if reject else "difference")
        if not reject:
            try:
                dev = _check(name, proof["expected"], observed)
            except AssertionError as exc:
                proof["issue"] = str(exc)
            else:
                proof.update(conclusion="matched", deviation=dev)
    assert [_snapshot(f) for f in forms] == before and ctx.step_params == params and not ctx.metadata
    if proof["conclusion"] == "matched" and name in (*RANDOM, "mann_kendall"):
        _raw_probabilities(proof, record_property)
    record_property("source_weather", json.dumps(_native(proof), ensure_ascii=False, allow_nan=False, sort_keys=True))
    assert proof["conclusion"] == ("rejected" if reject else "matched"), proof.get("issue")
