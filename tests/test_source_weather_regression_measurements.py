"""Independent regression checks of historical entries. See docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from functools import lru_cache
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess

from jsonschema import Draft202012Validator
import numpy as np
import pytest

from field_observations import ID, observations
from scripts.build_official_library import SEED
from src.core import StepError, ValidationError
from src.core.encoding import LabelEncoder
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _labels, _sha, _source
from test_source_observation_measurements import _compare, _pack, _snap
from test_source_partition_measurements import _matrix


RLM, CHOW, HC = "robust_regression", "chow_test", "harvey_collier"
BS, ADD = "spline_regression", "additive_spline_regression"
METHODS = (RLM, CHOW, HC, BS, ADD)
SPLINES = (BS, ADD)
TOL = dict(atol=2e-8, rtol=2e-9, log_atol=2e-8, tail_rtol=5e-8, harvtest_atol=2e-8)
VALID = [(name, case) for name in METHODS for case in
         ("chronological", "transpose", "pollution", "finite_marker", "reverse")] + [
    (RLM, "categorical"), (HC, "three_predictors"), (HC, "negative"), (CHOW, "tail"),
    (BS, "alternate_axes"), (ADD, "alternate_axes"),
]
BAD = {
    RLM: ("fractional_limit", "negative_limit", "unconverged", "bad_category", "perfect"),
    CHOW: ("fraction", "text_fraction", "singular_segment", "perfect"),
    HC: ("singular_start", "bad_category", "perfect"),
    BS: ("fractional_df", "confidence", "text_confidence", "bad_df"),
    ADD: ("fractional_df", "confidence", "text_confidence", "bad_df", "one_predictor", "key", "fractional_map"),
}
INVALID = [(name, case) for name in METHODS for case in (
    "duplicate_position", "misaligned", "stale_encoder", "same_dim", "infinity", "no_marker", "bad_marker",
    "constant_y", "constant_x", "absent", "response_as_predictor", "short", *BAD[name],
    *(("duplicate_predictor", "empty") if name != BS else ()),
)]
DECLARATION_ERRORS = {"fractional_limit", "negative_limit", "fraction", "text_fraction", "fractional_df",
                      "confidence", "text_confidence", "bad_df", "one_predictor", "fractional_map", "empty"}
COVARIATES = ["DEWP", "WSPM"]


@lru_cache
def _weather():
    _, raw, _, _, details = observations("huairou")
    frame = raw.set_index(ID)
    assert len(frame) == 168 and frame["PM2.5"].isna().sum() == 22
    return frame, dict(source=details["source"], key=details["key"], order="original hourly station observations")


def _prepare(name, case):
    source, meta = _weather()
    meta = dict(meta)
    response = "PM2.5" if case in ("pollution", "finite_marker") else "PRES" if case == "negative" else "TEMP"
    covariates = COVARIATES[:1] if name == BS else list(COVARIATES)
    data = source[[response, *COVARIATES]].copy()
    if case == "three_predictors":
        covariates.append("hour")
        data["hour"] = source.hour.astype(float)
    if case == "categorical":
        covariates.append("calm")
        data["calm"] = data.WSPM.le(2).astype(float)
        meta["derived"] = "calm = 1 when WSPM is at most 2 m/s and 0 otherwise"
    transposed = case == "transpose"
    if transposed and name != BS:
        covariates.reverse()
    meta.update(response=response, predictors=covariates.copy())
    if case == "short":
        data = data.iloc[:3].copy()
    elif case == "reverse":
        data = data.iloc[::-1].copy()
        meta["order"] = "reversed observation order"
    elif case == "finite_marker":
        data.iloc[[10, 37], 1] = np.nan
        meta["perturbation"] = "Additional missing DEWP at positions 10 and 37 (zero-based), all missing coded -9999."
    elif case == "tail":
        data.iloc[len(data)//2:, 0] += 60
        meta["perturbation"] = "Add 60 to the second half of TEMP to exercise upper-tail precision"
    elif case == "infinity":
        data.iloc[5, 1] = np.inf
    elif case == "constant_x":
        data.iloc[:, 1] = 1.
    elif case == "constant_y":
        data.iloc[:, 0] = 1.
    elif case == "singular_segment":
        data.iloc[:len(data)//2, 1] = 1.
    elif case == "singular_start":
        data.iloc[:3, 1] = 1.
    elif case == "perfect":
        data[response] = 3 + 2*data.DEWP
    p = dict(response_label=response, output="checked")
    if case == "response_as_predictor":
        covariates[0] = response
    if case == "absent":
        covariates[0] = "unknown"
    if case == "one_predictor":
        covariates.pop()
    if case == "duplicate_predictor":
        covariates[0] = covariates[1]
    if case == "empty":
        covariates.clear()
    if name == BS:
        p.update(predictor_label=covariates[0])
    else:
        p.update(predictors=covariates)
    if name in SPLINES:
        p.update(df=({"DEWP": 6, "WSPM": 5} if name == ADD else 6) if transposed else 4,
                 confidence=.90 if transposed else .95)
    if name == CHOW:
        p.update(break_fraction=.375 if transposed else .5)
    p.update({
        "fraction": dict(break_fraction=.01), "text_fraction": dict(break_fraction="0.50"),
        "categorical": dict(categorical=["calm"]), "bad_category": dict(categorical=["unknown"]),
        "fractional_limit": dict(maxiter=30.5), "negative_limit": dict(maxiter=-1), "unconverged": dict(maxiter=1),
        "bad_df": dict(df=3), "fractional_df": dict(df=5.5), "fractional_map": dict(df={"DEWP": 4.5}),
        "key": dict(df={"missing": 6}), "confidence": dict(confidence=1), "text_confidence": dict(confidence="0.95"),
        "same_dim": dict(feature_dim="sample"),
    }.get(case, {}))
    given = data.iloc[:, ::-1] if transposed else data
    ids = given.index.tolist()
    form = _matrix(given.values, ids, "feature", list(given), transposed)
    form.axis_info["feature"] = ["unit"]
    form.axis_info["sample"].append("station_day")
    day = LabelEncoder()
    form.info.update(unit=[meta["source"]["units"].get(k, "dimensionless") for k in given],
                     station_day=day.fit_transform(source.loc[ids, "day"].tolist()).astype(int).tolist(),
                     encoders={"sample": {"station_day": day}}, representation="raw")
    if case == "alternate_axes":
        for axis, new in (("sample", "time"), ("feature", "measurement")):
            form.dims[form.dims.index(axis)] = new
            form.labels[new] = form.labels.pop(axis)
            form.axis_info[new] = form.axis_info.pop(axis)
            if axis in form.info["encoders"]:
                form.info["encoders"][new] = form.info["encoders"].pop(axis)
            p[axis + "_dim"] = new
    if case == "finite_marker":
        form.data[np.isnan(form.data)] = -9999.
        form.info["missing_code"] = -9999.
    if case == "no_marker":
        del form.info["missing_code"]
    if case == "bad_marker":
        form.info["missing_code"] = True
    if case == "duplicate_position":
        form.labels["sample"][ids[0]] = 1
    if case == "misaligned":
        form.info["station_day"].pop()
    if case == "stale_encoder":
        form.info["encoders"]["feature"] = {"absent": {}}
    return form, data, p, meta


_SCRIPT = """
a <- commandArgs(trailingOnly=TRUE)
name <- a[1]
d <- read.csv(file("stdin"), colClasses="numeric", check.names=FALSE)
y <- d[[1]]
z <- d[-1]
n <- length(y)
X <- model.matrix(~ ., data=z)
m <- ncol(X)
extra <- list()
if (name == "robust_regression") {
  pkg <- "MASS"
  # MASS uses MAD/0.6745. Match the exact normal quantile cutoff in Huber's weights.
  c0 <- qnorm(.75)
  k <- 1.345*.6745/c0
  fit <- MASS::rlm(X, y, psi=MASS::psi.huber, k=k, scale.est="MAD", maxit=500, acc=1e-12)
  raw <- MASS::rlm(X, y, psi=MASS::psi.huber, scale.est="MAD", maxit=500, acc=1e-12)
  stopifnot(fit$converged, raw$converged)
  b <- unname(coef(fit))
  s <- median(abs(residuals(fit))) / c0
  u <- residuals(fit) / s
  # H1 finite-sample covariance with Huber's clipped score and its derivative.
  inside <- mean(abs(u) <= 1.345)
  correction <- 1 + m/n * (1-inside)/inside
  sigma <- correction * s * sqrt(sum(pmin(u^2,1.345^2))/(n-m)) / inside
  se <- sigma * sqrt(diag(chol2inv(qr.R(qr(X)))))
  stat <- b / se
  p <- 2*pnorm(abs(stat),lower.tail=FALSE)
  v <- list(scale=s, coef=b, se=unname(se), p=unname(p), df_resid=n-m,
            table=unname(cbind(b,se,stat,p,b-qnorm(.975)*se,b+qnorm(.975)*se)))
  extra <- list(unadjusted_MASS_coef=unname(coef(raw)), unadjusted_MASS_scale=raw$s,
                normal_quartile=c0, MASS_huber_k=k, target_huber_k=1.345)
} else if (name == "chow_test") {
  pkg <- "stats"
  at <- round(n * as.numeric(a[2]))
  after <- seq_len(n) > at
  full <- cbind(X, after*X)
  pooled <- lm(y ~ 0 + X)
  separate <- lm(y ~ 0 + full)
  test <- anova(pooled, separate)
  rss <- function(i) sum(residuals(lm.fit(X[i,,drop=FALSE],y[i]))^2)
  v <- list(F=test$F[2], df1=test$Df[2], df2=df.residual(separate), p=test[["Pr(>F)"]][2],
            rss_pooled=deviance(pooled), rss1=rss(!after), rss2=rss(after), n=n, break_index=at)
} else if (name == "harvey_collier") {
  pkg <- "lmtest"
  oracle <- lmtest::harvtest(lm(y ~ 0 + X))
  # harvtest reports absolute t. Determine the sign independently by expanding QR fits.
  rec <- vapply(seq.int(m+1,n), function(i) {
     prior <- seq_len(i-1)
     fit <- lm.fit(X[prior,,drop=FALSE],y[prior])
     q <- forwardsolve(t(qr.R(fit$qr)), X[i,])
     (y[i] - sum(coef(fit)*X[i,]))/sqrt(1+sum(q^2))
  },numeric(1))
  t <- t.test(rec)
  v <- list(statistic=unname(t$statistic),p=t$p.value,df=unname(t$parameter))
  extra <- list(harvtest_absolute_t=unname(oracle$statistic), harvtest_p=oracle$p.value,
                harvtest_df=unname(oracle$parameter))
} else {
  pkg <- "splines"
  level <- as.numeric(a[2])
  dfs <- as.integer(a[-c(1,2)])
  b <- Map(function(x,df) splines::bs(x,df=df,degree=3,intercept=FALSE),z,dfs)
  basis <- do.call(cbind,b)
  fit <- lm(y ~ basis)
  stopifnot(fit$rank==1+sum(dfs))
  pred <- predict(fit,interval="confidence",level=level,se.fit=TRUE)
  metric <- summary(fit)
  # statsmodels counts regression parameters only, R AIC/BIC also count the noise scale.
  v <- list(fitted=unname(fitted(fit)), residual=unname(residuals(fit)), se_mean=unname(pred$se.fit),
            ci_low=unname(pred$fit[,"lwr"]), ci_high=unname(pred$fit[,"upr"]),
            coef=unname(coef(fit)), r2=metric$r.squared, adj_r2=metric$adj.r.squared,
            aic=AIC(fit)-2, bic=BIC(fit)-log(n), n_basis=ncol(basis))
  extra <- list(AIC_including_scale=AIC(fit),BIC_including_scale=BIC(fit),
                interior_knots=lapply(b,function(x) attr(x,"knots")))
}
cat(jsonlite::toJSON(list(R=R.version.string, package=pkg, version=as.character(packageVersion(pkg)),
    values=v, extra=extra),digits=NA,auto_unbox=TRUE))
"""


@lru_cache
def _r(name, data, args):
    binary = os.environ.get("OPERONSI_CLASSICAL_R")
    if not binary:
        pytest.skip("Needs R, MASS, lmtest, splines and jsonlite for independent regression comparisons")
    proc = subprocess.run([binary, "--vanilla", "--slave", "-e", _SCRIPT, "--args", name, *map(str, args)],
                          input=data, text=True, capture_output=True, timeout=40)
    assert proc.returncode == 0, proc.stderr
    return dict(json.loads(proc.stdout), stderr=proc.stderr, arguments=args)


def _reference(name, p, data, form, proof):
    predictors = [p["predictor_label"]] if name == BS else p["predictors"]
    selected = data[[p["response_label"], *predictors]]
    used = selected.dropna()
    ids, n = list(used.index), len(used)
    proof.update(retained_ids=ids, excluded_ids=selected.index[selected.isna().any(axis=1)].tolist())
    args = ()
    if name == CHOW:
        args = (p["break_fraction"],)
    if name in SPLINES:
        df = p["df"]
        dfs = [df.get(k, 4) if isinstance(df, dict) else df for k in predictors]
        args = (p["confidence"], *dfs)
    ref = proof["R_reference"] = _r(name, used.to_csv(index=False), args)
    values, extra = ref["values"], ref["extra"]
    info, axis = dict(missing_code=None), {}
    if name == RLM:
        terms = ["Intercept", *["calm_1.0" if k == "calm" else k for k in predictors]]
        labels = dict(term=_labels(terms), statistic=_labels(["coef", "se", "t", "P", "CI_low", "CI_high"]))
        cells = values["table"]
        info.update(method="Huber M-estimator", n=n, scale=values["scale"], df_resid=values["df_resid"])
        log = dict(terms=terms, n=n, **{k: values[k] for k in ("scale", "coef", "se", "p", "df_resid")})
        method = "MASS::rlm Huber MAD aligned to qnorm(.75), H1 covariance via R QR, normal tails and intervals"
    elif name in (CHOW, HC):
        if name == CHOW:
            info["method"] = name
            method = "R stats::anova between pooled and fully interacted linear fits, separate lm.fit RSS"
        else:
            assert extra["harvtest_df"] == values["df"]
            assert abs(extra["harvtest_absolute_t"] - abs(values["statistic"])) <= TOL["harvtest_atol"]
            assert abs(extra["harvtest_p"] - values["p"]) <= TOL["harvtest_atol"]
            method = "R lmtest::harvtest plus signed stats::t.test on expanding lm.fit QR residuals"
        labels = dict(statistic=_labels(values), value={"value": 0})
        cells = [[v] for v in values.values()]
        log = values
    else:
        cols = {"x": used[predictors[0]].tolist()} if name == BS else {}
        cols["y"] = used[p["response_label"]].tolist()
        cols.update({k: values[k] for k in ("fitted", "residual", "se_mean", "ci_low", "ci_high")})
        labels = dict(sample=_labels(ids), statistic=_labels(cols))
        cells = np.column_stack(list(cols.values()))
        common = dict(n=n, confidence=p["confidence"], **{k: values[k] for k in ("r2", "adj_r2", "aic", "bic")})
        if name == BS:
            common.update(degree=3, df=dfs[0], n_basis=values["n_basis"], boundary_knots=[min(cols["x"]), max(cols["x"])])
            info.update(method="cubic_bspline")
            coefficients = {}
        else:
            terms = [dict(predictor=k, df=d, n_basis=d) for k, d in zip(predictors, dfs, strict=True)]
            common.update(terms=terms, n_basis=1+values["n_basis"])
            names = ["Intercept", *[f"{k}[{j}]" for k, d in zip(predictors, dfs, strict=True) for j in range(d)]]
            coefficients = dict(coefficient_names=names, coefficients=values["coef"])
            info.update(method="additive_cubic_bspline", degree=3)
        log = dict(samples=ids, **cols, **common, **coefficients)
        dim = p.get("sample_dim", "sample")
        axis = dict(sample=["origin", "station_day"])
        info.update(**common, origin=ids, station_day=[form.info["station_day"][form.labels[dim][k]] for k in ids],
                    encoders={"sample": form.info["encoders"][dim]})
        method = "R splines::bs cubic bases with stats::lm/predict, AIC and BIC excluding the fitted noise scale"
    return dict(data=cells, labels=labels, dims=list(labels), info=info, axis_info=axis), log, method


def _check(name, out, log, proof):
    target = proof["expected"]
    actual = proof["observed"]
    cells, expected = np.asarray(actual["data"]), np.asarray(target["data"])
    assert cells.shape == expected.shape and np.isfinite(cells).all() and np.isfinite(expected).all()
    delta = np.abs(cells-expected)
    dev = proof["deviation"] = dict(max_cell=float(delta.max()), per_column=delta.max(axis=0).tolist())
    out.validate()
    assert actual["dtype"] in ("float32", "float64")
    for field in ("labels", "dims", "axis_info"):
        assert actual[field] == target[field]
    dev["log"] = _compare(proof["reference_log"], _pack(log))
    assert dev["log"] <= TOL["log_atol"]
    np.testing.assert_allclose(cells, expected, rtol=TOL["rtol"], atol=TOL["atol"])
    if name in (RLM, CHOW, HC):
        if name == RLM:
            samples, pvalues, p = cells[:, 3], expected[:, 3], log["p"]
        else:
            fields = target["labels"]["statistic"]
            for key in ("df", "df1", "df2", "n", "break_index"):
                if key in fields:
                    assert delta[fields[key], 0] == 0
            samples, pvalues, p = cells[fields["p"]], expected[fields["p"]], [log["p"]]
        assert np.all((pvalues > 0) & (pvalues <= 1))
        dev["relative_p"] = float(np.max(np.abs(np.stack([samples,p])/pvalues-1)))
        assert dev["relative_p"] <= TOL["tail_rtol"]
    assert _compare(target["info"], actual["info"]) <= TOL["log_atol"]


def _helpers(name, folder):
    files = ["_stats21_common", "_observed_values", *{
        RLM: ["_regression30_common"], CHOW: ["_stats20_common", "_ext_common"],
        HC: ["_diagnostics29_common", "_ext_common"],
    }.get(name, [])]
    helpers = {key: _sha(folder / (key+".py")) for key in files}
    if name in SPLINES and "project_metadata" in (folder / (name+".py")).read_text(encoding="utf-8"):
        helpers["metadata.py"] = _sha(Path("src/core/forms/metadata.py"))
    return helpers


@pytest.mark.parametrize("name,case", VALID + INVALID)
def test_weather_regressions(name, case, record_property):
    step, proof = _source(name)
    form, data, p, meta = _prepare(name, case)
    ctx = _Context(**deepcopy(p))
    folder = (SEED / proof["source"]).parent
    proof.update(case=case, parameters=p, inputs=[_snap(form)], provenance=meta, tolerance=TOL,
                 metric="Cell absolute + relative tolerance, relative p, exact axes and counts, maximum absolute log error",
                 helper_sha256=_helpers(name, folder), test_sha256=_sha(Path(__file__)),
                 support_sha256={"field_observations.py": _sha(Path(observations.__code__.co_filename))},
                 versions={k: version(k) for k in ("numpy", "scipy", "pandas", "statsmodels", "patsy")},
                 limitations="Source-only software check. No claim of independent hourly errors, causality or "
                 "an actual structural change. Legacy output fields, including method outside rank, do not "
                 "establish protocol compliance. One station, one week.")
    try:
        schema = json.loads((folder / step.parameters_file).read_bytes())
        Draft202012Validator.check_schema(schema)
        errors = list(Draft202012Validator(schema).iter_errors(p))
        proof["declaration_errors"] = [e.message for e in errors]
        assert bool(errors) == (case in DECLARATION_ERRORS or (case == "duplicate_predictor" and name == ADD))
        if (name, case) in INVALID:
            with pytest.raises((StepError, ValidationError)) as exc:
                step.run(ctx, [form])
            assert not ctx and not ctx.metadata
            proof.update(conclusion="rejected", rejected=dict(fault=case, reason=str(exc.value)))
        else:
            form.validate()
            target, expected_log, method = _reference(name, p, data, form, proof)
            proof.update(expected=_pack(target), reference=method, reference_log=_pack(expected_log))
            step.run(ctx, [form])
            assert list(ctx) == ["checked"]
            result, log = ctx["checked"], step.export(ctx)
            proof.update(observed=_snap(result), observed_log=_pack(log))
            json.dumps(log, allow_nan=False)
            _check(name, result, log, proof)
            proof["conclusion"] = "matched"
        assert _snap(form) == proof["inputs"][0] and ctx.step_params == p
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:1000])
        if "checked" in ctx:
            proof.update(observed=_snap(ctx["checked"]), observed_log=_pack(step.export(ctx)))
        raise
    finally:
        record_property("source_weather_regression", json.dumps(_pack(proof), sort_keys=True,
                                                                allow_nan=False, ensure_ascii=False))
