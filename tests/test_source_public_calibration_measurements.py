"""Paired public comparisons for source entries only. See docs/protocol/operator.md."""

from copy import deepcopy
from functools import lru_cache
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import subprocess

from jsonschema import Draft202012Validator
import numpy as np
import pandas as pd
import pytest
from sklearn.calibration import calibration_curve

from field_observations import ID, MASS, observations, predictions
from scripts.build_official_library import SEED
from src.core import StepError, ValidationError
from src.core.encoding import LabelEncoder
from test_seed_observation_statistics import _Context
from test_source_calibration_measurements import BLAND, CURVE, DEMING, HELPERS, HL, SLOPE, _reference
from test_source_file_measurements import _labels, _sha, _source
from test_source_observation_measurements import _compare, _pack, _snap
from test_source_partition_measurements import _matrix


PABA = "passing_bablok"
BINARY = (CURVE, SLOPE, HL)
ALL = (*BINARY, BLAND, DEMING, PABA)
RISK, TRUTH, ESTIMATE = "probability_male", "male", "estimated_g"
TOL = dict(cell_atol=2e-12, cell_rtol=7e-8, log_atol=2e-9, glm_rtol=2e-7, tail_rtol=2e-10)
POS = [(name, case) for name in ALL for case in ("ordered", "transposed", "missing_code")] + [
    (CURVE, "close_edges"), (CURVE, "ties"), (HL, "reversed_risk"),
    (PABA, "reverse_order"), (PABA, "rounded"), (PABA, "decreasing"),
    (DEMING, "small_units"), (DEMING, "large_ratio"), (BLAND, "high_confidence"),
    (BLAND, "tiny"), (PABA, "tiny"), (DEMING, "tiny"),
]
EXTRA = {
    CURVE: ("strategy", "one_bin", "many_bins", "fractional"),
    SLOPE: ("endpoint", "separation", "quasi_separation", "constant"),
    HL: ("fractional", "constant", "zero_expected", "two_groups"),
    BLAND: ("bad_confidence", "text_confidence"),
    DEMING: ("boolean_ratio", "text_ratio", "negative_ratio", "constant"),
    PABA: ("negative_value", "constant"),
}
NEG = [(name, case) for name in ALL for case in [
    "duplicate", "misaligned", "same_dim", "infinity", "no_marker", "bad_marker", "same_column",
    "absent_column", "short", "stale_encoder", "categorical", *EXTRA[name],
    *(("one_class", "nonbinary", "bad_probability") if name in BINARY else ()),
]]


@lru_cache
def _observations():
    _, table, _, _, details = observations("penguins")
    data, split = predictions(table)
    held = data.loc[data.phase == 1].set_index(ID)
    assert len(held) == 93 and held[TRUTH].count() == 84
    assert not set(split["training"] + split["calibration"]).intersection(held.index)
    return held, dict(source=details["source"], key=details["key"], split=split)


def _prepare(name, case):
    source, details = _observations()
    left, right = (RISK, TRUTH) if name in BINARY else (MASS, ESTIMATE)
    frame = source[[left, right]].copy()
    meta = dict(details, columns=[left, right], units="probability and binary 0/1" if name in BINARY else "g")
    transposed = case == "transposed"
    p = dict(output="checked")
    label = left if case == "same_column" else "absent" if case == "absent_column" else right
    if name == CURVE:
        p.update(true_label=label, prob_label=left, n_bins=8,
                 strategy="quantile" if case in ("transposed", "close_edges", "ties") else "uniform")
    elif name == SLOPE:
        p.update(outcome_label=label, risk_label=left)
    elif name == HL:
        p.update(outcome_label=label, probability_label=left, groups=6 if transposed else 10)
    else:
        p.update(method_a=left, method_b=label)
        if name == BLAND:
            p["confidence"] = .9 if transposed else .95
        if name == DEMING:
            p["error_ratio"] = 2.25 if transposed else 1.
    p.update({
        "one_bin": dict(n_bins=1), "many_bins": dict(n_bins=51), "strategy": dict(strategy="other"),
        "fractional": {"groups" if name == HL else "n_bins": 4.5}, "two_groups": dict(groups=2),
        "bad_confidence": dict(confidence=1.), "text_confidence": dict(confidence="0.95"),
        "boolean_ratio": dict(error_ratio=True), "text_ratio": dict(error_ratio="1"),
        "negative_ratio": dict(error_ratio=-1), "large_ratio": dict(error_ratio=1e18),
        "same_dim": dict(feature_dim="sample"), "high_confidence": dict(confidence=1. - 2**-53),
    }.get(case, {}))
    if case == "same_column" and name in BINARY:
        frame[left] = frame[right]
    if case == "short":
        frame = frame.iloc[:1].copy()
    elif case == "missing_code":
        frame.iloc[[0, 4], 0] = np.nan
        frame.iloc[[4, 8], 1] = np.nan
        meta.update(perturbation="Mask first column rows 1,5 and second column rows 5,9. Encode missing as -999.")
    elif case == "close_edges":
        frame[left] = .5 + 1e-8 * frame[left]
        meta.update(perturbation="0.5 + 1e-8 * predicted probability")
    elif case == "ties":
        frame[left] = frame[left].round(1)
        meta.update(perturbation="Round predicted probability to tenths")
    elif case == "reversed_risk":
        frame[left] = 1 - frame[left]
        meta.update(perturbation="1 - probability with original labels to exercise a small upper tail")
    elif case == "rounded":
        frame[right] = frame[right].div(100).round().mul(100)
        meta.update(perturbation="Round fitted mass to 100 g to exercise identical pairs and slopes of -1")
    elif case == "decreasing":
        frame[right] = 10000 - frame[right]
        meta.update(perturbation="10000 g minus fitted mass")
    elif case == "small_units":
        frame *= 1e-12
        meta.update(units="10^12 g", perturbation="Scale both original columns by 1e-12")
    elif case == "tiny":
        frame *= 1e-60
        meta.update(units="10^60 g", perturbation="Scale both original columns by 1e-60")
    elif case == "constant":
        frame[left] = .5
    elif case == "one_class":
        frame[right] = 0.
    elif case == "zero_expected":
        # Nine zeros and a strictly positive interpolated first decile for n=84.
        frame.loc[frame.dropna().nsmallest(9, left).index, left] = 0.
    elif case in ("separation", "quasi_separation"):
        frame[left] = .25 + .5 * frame[right]
        if case == "quasi_separation":
            frame.iloc[:20, 0] = .5
    elif case == "nonbinary":
        frame.iloc[0, 1] = 2.
    elif case in ("endpoint", "negative_value", "bad_probability", "infinity"):
        frame.iloc[0, 0] = dict(endpoint=0., negative_value=-1., bad_probability=1.1, infinity=np.inf)[case]
    if transposed or case == "reverse_order":
        frame = frame.iloc[::-1]
    data = frame.iloc[:, ::-1] if transposed else frame
    f = _matrix(data.to_numpy(), data.index.tolist(), "feature", list(data), transposed)
    if case == "missing_code":
        f.data[np.isnan(f.data)] = -999.
        f.info["missing_code"] = -999.
    if case == "no_marker":
        del f.info["missing_code"]
    if case == "bad_marker":
        f.info["missing_code"] = True
    if case == "categorical":
        encoder = LabelEncoder()
        f.data[:, 0] = encoder.fit_transform(["class A" if i % 2 else "class B" for i in range(len(frame))])
        f.info["encoders"] = {"feature": {left: encoder}}
    if case == "stale_encoder":
        f.info["encoders"] = {"feature": {"absent": {}}}
    if case == "duplicate":
        f.labels["sample"][data.index[0]] = 1
    if case == "misaligned":
        f.info["origin"].pop()
    return f, p, frame, meta


_R_SCRIPT = """
a <- commandArgs(trailingOnly=TRUE)
d <- read.csv(file("stdin"), colClasses="numeric")
x <- d$x
y <- d$y
if (a[1] == "calibration_slope") {
  pkg <- "stats"
  z <- qlogis(x)
  ctl <- glm.control(epsilon=1e-13, maxit=100)
  intercept <- glm(y ~ 1, family=binomial(), offset=z, control=ctl)
  fit <- glm(y ~ z, family=binomial(), control=ctl)
  stopifnot(intercept$converged, fit$converged, fit$rank == 2)
  v <- list(intercept=unname(coef(summary(intercept))[1,]),
            slope=unname(coef(summary(fit))[2,]))
} else if (a[1] == "bland_altman") {
  pkg <- "stats"
  conf <- as.numeric(a[2])
  d <- x-y
  h <- qt((1-conf)/2, length(d)-1, lower.tail=FALSE) * sd(d) / sqrt(length(d))
  v <- list(mean_a=mean(x), mean_b=mean(y), mean_diff=mean(d), sd_diff=sd(d),
            ci_low=mean(d)-h, ci_high=mean(d)+h, loa_low=mean(d)-1.96*sd(d),
            loa_high=mean(d)+1.96*sd(d), n=length(d))
} else if (a[1] == "hosmer_lemeshow") {
  pkg <- "ResourceSelection"
  fit <- ResourceSelection::hoslem.test(y, x, g=as.integer(a[2]))
  v <- list(statistic=unname(fit$statistic), df=unname(fit$parameter),
            p_package=fit$p.value, p=pchisq(fit$statistic, fit$parameter, lower.tail=FALSE),
            expected=matrix(as.numeric(fit$expected), ncol=2),
            observed=matrix(as.numeric(fit$observed), ncol=2))
} else {
  pkg <- "mcr"
  method <- if (a[1] == "passing_bablok") "PaBa" else "Deming"
  ratio <- 1 / as.numeric(a[2])
  fit <- mcr::mcreg(x, y, method.reg=method, method.ci="analytical",
                    error.ratio=ratio, slope.measure="tangent")
  v <- list(slope=unname(fit@para["Slope","EST"]), intercept=unname(fit@para["Intercept","EST"]),
            method=method, error_ratio=ratio, slope_measure="tangent")
}
cat(jsonlite::toJSON(list(R=R.version.string, package=pkg, version=as.character(packageVersion(pkg)),
                          values=v), digits=NA, auto_unbox=TRUE))
"""


@lru_cache
def _r(name, content, option):
    if not os.getenv("OPERONSI_CLASSICAL_R"):
        pytest.skip("Requires external R with jsonlite, ResourceSelection and mcr")
    proc = subprocess.run([os.environ["OPERONSI_CLASSICAL_R"], "--vanilla", "--slave", "-e", _R_SCRIPT,
                           "--args", name, str(option)], input=content, text=True, capture_output=True, timeout=40)
    assert proc.returncode == 0, proc.stderr
    return dict(json.loads(proc.stdout), warnings=proc.stderr, argument=option)


def _curve(used, p, proof):
    x, y = used[RISK], used[TRUTH]
    k, rule = p["n_bins"], p["strategy"]
    fraction, mean = calibration_curve(y, x, pos_label=1, n_bins=k, strategy=rule)
    edges = np.linspace(0., 1., k+1)
    if rule == "quantile":
        edges[1:-1] = x.quantile(edges[1:-1]).to_numpy()
    groups = np.digitize(x, edges[1:-1], right=True)
    occupied = np.unique(groups)
    ids = [used.index[groups == j].tolist() for j in occupied]
    proof["bin_ids"] = ids
    pairs = [(float(edges[j]), float(edges[j+1])) for j in occupied]
    rows, bins = [], []
    for (lo, hi), members, mu, freq in zip(pairs, ids, mean, fraction, strict=True):
        rows.append([lo, hi, mu, freq, len(members)])
        bins.append(dict(lower=lo, upper=hi, mean_predicted=mu, observed_fraction=freq, n=len(members)))
    names = [f"{a:.6g}-{b:.6g}" for a, b in pairs]
    if len(set(names)) != len(names):
        names = [f"{a!r}-{b!r}" for a, b in pairs]
    labels = dict(bin=_labels(names), metric=_labels(["bin_lower", "bin_upper", "mean_predicted",
                                                     "observed_fraction", "n"]))
    info = dict(missing_code=None, method=CURVE, strategy=rule, n_bins=len(rows), n_samples=len(x),
                requested_bins=k, bin_edges=pairs)
    log = dict(strategy=rule, n_bins=len(rows), n_samples=len(x), bins=bins)
    return rows, labels, log, info, "sklearn.calibration.calibration_curve, pandas quantiles and numpy.digitize"


def _target(name, p, used, proof):
    x, y = used.to_numpy().T
    n = len(used)
    if name == CURVE:
        return _curve(used, p, proof)
    if name == BLAND and proof["case"] != "high_confidence":
        return _reference(name, p, x, y)
    if name == DEMING:
        svd = _reference(name, p, x, y)
        proof["svd_check"] = svd[2]
        if proof["case"] == "large_ratio":
            return svd
    content = used.set_axis(["x", "y"], axis=1).to_csv(index=False)
    arg = p.get("groups", p.get("error_ratio", p.get("confidence", 1.)))
    proof["R_reference"] = _r(name, content, arg)
    fit = proof["R_reference"]["values"]
    info = dict(missing_code=None)
    if name == SLOPE:
        a, sa, za, pa = fit["intercept"]
        b, sb, zb, pb = fit["slope"]
        row = dict(calibration_intercept=a, intercept_se=sa, intercept_z=za, intercept_p=pa,
                   calibration_slope=b, slope_se=sb, slope_z=zb, slope_p=pb, n=n, events=int(y.sum()))
        log = dict(calibration_intercept=a, calibration_slope=b, slope_se=sb, n=n, events=int(y.sum()))
        method = "R stats::glm binomial with logit offset and separate two-parameter fit"
    elif name == BLAND:
        row = dict(fit)
        log = dict(row, confidence=p["confidence"])
        method = "R stats::qt lower.tail=FALSE at (1-confidence)/2 and stats::sd on paired differences"
    elif name == HL:
        assert abs(fit["p"] - fit["p_package"]) < 1e-14
        assert np.sum(fit["observed"]) == n
        proof["expected_below_five"] = np.flatnonzero(np.min(fit["expected"], axis=1) < 5).tolist()
        row = dict(statistic=fit["statistic"], df=fit["df"], p=fit["p"], n_bins=fit["df"]+2, n=n)
        log = dict(row, groups=p["groups"])
        method = "R ResourceSelection::hoslem.test, upper tail recomputed by stats::pchisq(lower.tail=FALSE)"
    else:
        row = dict(slope=fit["slope"], intercept=fit["intercept"], n=n)
        log = dict(row)
        info.update(method="Passing-Bablok" if name == PABA else "Deming", ci_method="none", n=n)
        if name == PABA:
            method = "R mcr::mcreg PaBa, tangent average of the two central slopes"
        else:
            info.update(error_ratio=p["error_ratio"])
            log.update(error_ratio=p["error_ratio"])
            method = "R mcr::mcreg Deming, error.ratio=1/error_ratio (X/Y vs Y/X variance), SciPy SVD"
            assert _compare(_pack(svd[2]), log) < TOL["log_atol"]
    labels = dict(statistic=_labels(list(row)), value={"value": 0})
    return [[v] for v in row.values()], labels, log, info, method


def _check(name, form, actual_log, proof):
    expected = proof["expected"]
    observed = proof["observed"]
    cells = np.asarray(observed["data"])
    target = np.asarray(expected["data"])
    assert cells.shape == target.shape and np.isfinite(cells).all() and np.isfinite(target).all()
    diff = np.abs(cells-target)
    proof["deviation"] = dict(cells=diff.tolist(), maximum=float(diff.max()))
    form.validate()
    assert observed["dtype"] == "float64"
    for field in ("labels", "dims", "axis_info", "info"):
        assert _compare(expected[field], observed[field]) <= TOL["cell_atol"]
    rtol = TOL["glm_rtol"] if name == SLOPE else TOL["cell_rtol"]
    np.testing.assert_allclose(cells, target, atol=TOL["cell_atol"], rtol=rtol)
    delta = _compare(proof["reference_log"], _pack(actual_log))
    proof["deviation"]["log"] = delta
    assert delta <= TOL["log_atol"]
    for key, i in expected["labels"].get("statistic", {}).items():
        if key in ("df", "n", "n_bins", "events"):
            assert diff[i, 0] == 0
        if key in ("p", "slope_p", "intercept_p", "slope", "intercept"):
            value = target[i, 0]
            assert math.isclose(cells[i, 0], value, rel_tol=rtol)
            if key in actual_log and value != 0:
                rel = abs(actual_log[key]/value-1.)
                proof["deviation"][key+"_relative"] = rel
                assert rel <= (TOL["tail_rtol"] if key == "p" else TOL["cell_rtol"])
    if proof["case"] == "tiny":
        np.testing.assert_allclose(cells, target, atol=0, rtol=rtol)
    if name == CURVE:
        assert (diff[:, -1] == 0).all()
        np.testing.assert_allclose(cells[:, :2], target[:, :2], rtol=0, atol=TOL["cell_atol"])


@pytest.mark.parametrize("name,case", POS + NEG)
def test_public_calibration_and_methods(name, case, record_property):
    step, proof = _source(name)
    f, p, frame, meta = _prepare(name, case)
    ctx = _Context(**deepcopy(p))
    folder = (SEED / proof["source"]).parent
    helpers = HELPERS[DEMING if name == PABA else name]
    proof.update(case=case, parameters=p, inputs=[_snap(f)], provenance=meta,
                 test_sha256=_sha(Path(__file__)), helper_sha256={k: _sha(folder/(k+".py")) for k in helpers},
                 support_sha256={k: _sha(Path(__file__).with_name(k)) for k in
                                 ("field_observations.py", "test_source_calibration_measurements.py")},
                 versions={k: version(k) for k in ("statsmodels", "scikit-learn", "pandas", "numpy", "scipy")},
                 metric="Absolute and relative cell error, exact counts, Form axes and labels, maximum log error",
                 tolerance=TOL, limitations="Historical entry only. Held-out predictions, no independent second "
                 "instrument or population inference. Sparse bins can invalidate asymptotic p-values. "
                 "Column transformations exercise computation only. Historical info fields, including method "
                 "outside rank, are compared for compatibility and do not establish wire-format compliance.")
    try:
        schema = json.loads((folder / step.parameters_file).read_bytes())
        Draft202012Validator.check_schema(schema)
        errors = list(Draft202012Validator(schema).iter_errors(p))
        proof["declaration_errors"] = [e.message for e in errors]
        assert bool(errors) == (case in {
            "strategy", "one_bin", "many_bins", "fractional", "bad_confidence", "text_confidence",
            "boolean_ratio", "text_ratio", "negative_ratio", "two_groups",
        })
        if (name, case) in NEG:
            with pytest.raises((StepError, ValidationError)) as err:
                step.run(ctx, [f])
            assert not ctx and not ctx.metadata
            proof.update(conclusion="rejected", rejected=dict(fault=case, reason=str(err.value)))
        else:
            f.validate()
            used = frame.dropna()
            proof.update(included_ids=used.index.tolist(), excluded_ids=frame.index[frame.isna().any(axis=1)].tolist())
            values, labels, log, info, method = _target(name, p, used, proof)
            proof.update(reference=method, reference_log=_pack(log),
                         expected=_pack(dict(data=values, labels=labels, dims=list(labels), axis_info={}, info=info)))
            step.run(ctx, [f])
            assert list(ctx) == ["checked"]
            out, actual_log = ctx["checked"], step.export(ctx)
            proof.update(observed=_snap(out), observed_log=_pack(actual_log))
            json.dumps(actual_log, allow_nan=False)
            _check(name, out, actual_log, proof)
            proof["conclusion"] = "matched"
        assert _snap(f) == proof["inputs"][0] and ctx.step_params == p
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:900])
        if "checked" in ctx:
            proof.update(observed=_snap(ctx["checked"]), observed_log=_pack(step.export(ctx)))
        raise
    finally:
        record_property("source_public_calibration", json.dumps(_pack(proof), sort_keys=True,
                                                                ensure_ascii=False, allow_nan=False))
