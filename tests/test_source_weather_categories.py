"""Categorical response fits at the old Python entry points. See docs/protocol/{operator,form-info}.md."""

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


PROBIT, MULTI, ORD, ADD = "probit_regression", "multinomial_logit", "ordinal_logistic", "additive_glm"
METHODS = (PROBIT, MULTI, ORD, ADD)
EXTENSIONS = {
    PROBIT: ("categorical",), MULTI: ("categorical", "sector_names", "two_levels"),
    ORD: ("categorical", "probit"), ADD: ("block_count", "alternate_axes"),
}
VALID = [(op, case) for op in METHODS for case in
         ("base", "transpose", "recode", "missing", "finite_marker", *EXTENSIONS[op])]
FAULTS = {
    PROBIT: ("third_level",), MULTI: ("rare_level",), ORD: ("wrong_link", "duplicate_threshold"),
    ADD: ("third_level", "invalid_family", "one_predictor", "bad_df", "fractional_df", "fractional_map",
          "unknown_key", "text_confidence", "bad_confidence", "negative_count", "noninteger_count", "constant_count"),
}
INVALID = [(op, case) for op in METHODS for case in (
    "positions", "misaligned", "stale_encoder", "same_axis", "no_marker", "bad_marker", "infinity",
    "short", "constant", "constant_predictor", "duplicate", "absent", "empty", "leak", "separation", *FAULTS[op],
    *(("wrong_category", "fractional_iterations", "too_few_iterations") if op != ADD else ()),
)]
BAD_SCHEMA = {"fractional_iterations", "too_few_iterations", "wrong_link", "invalid_family", "one_predictor",
              "bad_df", "fractional_df", "fractional_map", "bad_confidence", "text_confidence", "empty"}
TOLERANCES = {
    PROBIT: dict(atol=2e-6, rtol=2e-6, relative_p=2e-5),
    MULTI: dict(atol=3e-6, rtol=4e-6, relative_p=5e-5),
    ORD: dict(atol=3e-5, rtol=5e-6, relative_p=2e-4),
    ADD: dict(atol=3e-6, rtol=3e-6),
}
COMPASS = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()
SECTORS = ["NE", "SE", "SW", "NW"]
COEFFICIENTS = ["coef", "se", "z", "P", "CI_low", "CI_high"]


@lru_cache
def _station():
    _, table, _, _, details = observations("huairou")
    assert len(table) == 168 and table["PM2.5"].isna().sum() == 22 and set(table.wd) == set(COMPASS)
    assert not table[["TEMP", "DEWP", "WSPM"]].isna().any().any()
    return table.set_index(ID), dict(source=details["source"], key=details["key"])


def _prepare(op, case):
    station, source = _station()
    meta = dict(source, scales={"temperature": "TEMP/10", "dewpoint": "(DEWP+10)/10"})
    data = station[[]].copy()
    if op == MULTI and case != "two_levels":
        data["response"] = station.wd.map({label: i // 4 for i, label in enumerate(COMPASS)}).astype(float)
        meta["response"] = dict(direction={label: i // 4 for i, label in enumerate(COMPASS)})
    elif op == ORD:
        data["response"] = np.digitize(station.WSPM, [1.2, 2.0]).astype(float)
        meta["response"] = "Wind speed in [0,1.2), [1.2,2), [2,infinity) m/s, codes 0,1,2"
    else:
        data["response"] = (station.WSPM >= 2).astype(float)
        meta["response"] = "1 for WSPM >= 2 m/s, else 0"
    data["temperature"] = station.TEMP / 10
    data["dewpoint"] = (station.DEWP + 10) / 10
    predictors = ["temperature", "dewpoint"]
    encoded = {}
    if case == "sector_names":
        encoder = LabelEncoder()
        names = [SECTORS[int(i)] for i in data.response]
        data["response"] = encoder.fit_transform(names).astype(float)
        encoded["response"] = encoder
        meta["sector_names"] = SECTORS
    if case == "recode":
        codes = [2., 10., 15., 20.]
        data["response"] = [codes[int(x)] for x in data.response]
        meta["new_codes"] = codes[:data.response.nunique()]
    if case in ("missing", "finite_marker"):
        data["pm25"] = station["PM2.5"] / 100
        predictors[1] = "pm25"
        meta["scales"]["pm25"] = "PM2.5/100"
    if case == "finite_marker":
        data.iloc[[6, 42], 0] = np.nan
        meta["perturbation"] = "Additional missing response at zero-based positions 6,42. Encode all NA as -9999."
    if case == "categorical":
        encoder = LabelEncoder()
        data["phase"] = encoder.fit_transform(["AM" if int(h) < 12 else "PM" for h in station.hour]).astype(float)
        predictors.append("phase")
        encoded["phase"] = encoder
        meta["phase"] = "AM through 11:00 local, PM from 12:00 local"
    if case == "block_count":
        blocks = np.arange(len(data)) // 3
        meta["blocks"] = dict(zip(data.index[::3], np.array(data.index).reshape(-1, 3).tolist(), strict=True))
        data = data.groupby(blocks).agg(dict(response="sum", temperature="mean", dewpoint="mean"))
        data.index = list(meta["blocks"])
        meta["response"] = "Number of hours with WSPM >= 2 m/s in each consecutive 3-hour block, covariates averaged"
    if case == "short":
        data = data.iloc[:4].copy()
    if case in ("constant", "constant_count"):
        data["response"] = 1.
    if case == "separation":
        data["response"] = (data.temperature > 0.3).astype(float)
        if op == ORD:
            data["response"] = np.digitize(data.temperature, [-.2, .7]).astype(float)
        meta["perturbation"] = "Replace response by classes separated by one or two temperature thresholds"
    if case == "constant_predictor":
        data["temperature"] = 1.
    if case == "infinity":
        data.iloc[3, 1] = np.inf
    if case in ("third_level", "rare_level", "negative_count", "noninteger_count"):
        data.iloc[1, 0] = {"third_level": 2., "rare_level": 6., "negative_count": -1., "noninteger_count": .5}[case]
    if case == "duplicate_threshold":
        data.rename(columns={"temperature": "threshold_1"}, inplace=True)
        predictors[0] = "threshold_1"
    transpose = case == "transpose"
    if transpose:
        data = data.iloc[::-1, ::-1]
        predictors.reverse()
        meta["order"] = "Reverse sample, feature and predictor order. Transpose storage."
    p = dict(response_label="response", predictors=predictors, output="checked")
    if case in ("duplicate", "absent", "leak"):
        predictors[0] = {"duplicate": predictors[1], "absent": "missing", "leak": "response"}[case]
    if case == "empty":
        predictors.clear()
    if case == "one_predictor":
        predictors.pop()
    if op == ADD:
        family = "poisson" if case in ("block_count", "negative_count", "noninteger_count", "constant_count") else "binomial"
        p.update(family=family, df={"temperature": 5, "dewpoint": 4} if transpose else 4,
                 confidence=.90 if transpose else .95)
    p.update({
        "categorical": dict(categorical=["phase"]), "wrong_category": dict(categorical=["unknown"]),
        "fractional_iterations": dict(maxiter=100.5), "too_few_iterations": dict(maxiter=19),
        "wrong_link": dict(distr="invalid"), "probit": dict(distr="probit"),
        "invalid_family": dict(family="gamma"), "bad_df": dict(df=11), "fractional_df": dict(df=4.5),
        "fractional_map": dict(df={"temperature": 4.5}), "unknown_key": dict(df={"unknown": 5}),
        "text_confidence": dict(confidence="0.9"), "bad_confidence": dict(confidence=1.),
        "same_axis": dict(feature_dim="sample"),
    }.get(case, {}))
    ids = data.index.tolist()
    form = _matrix(data.values.copy(), ids, "feature", list(data), transpose)
    day = LabelEncoder()
    form.axis_info["sample"].append("station_day")
    form.axis_info["feature"] = ["measurement"]
    form.info.update(station_day=day.fit_transform(station.loc[ids, "day"].tolist()).astype(int).tolist(),
                     encoders={"sample": {"station_day": day}}, measurement=list(data), representation="observed")
    if encoded:
        form.info["encoders"]["feature"] = encoded
        for name, enc in encoded.items():
            data[name] = enc.inverse_transform(data[name])
    if case == "alternate_axes":
        for old, new in (("sample", "hour"), ("feature", "field")):
            form.dims[form.dims.index(old)] = new
            form.labels[new] = form.labels.pop(old)
            form.axis_info[new] = form.axis_info.pop(old)
            if old in form.info["encoders"]:
                form.info["encoders"][new] = form.info["encoders"].pop(old)
            p[old + "_dim"] = new
    if case == "finite_marker":
        form.data[np.isnan(form.data)] = -9999.
        form.info["missing_code"] = -9999.
    if case == "no_marker":
        del form.info["missing_code"]
    if case == "bad_marker":
        form.info["missing_code"] = False
    if case == "positions":
        form.labels["sample"][ids[0]] = 1
    if case == "misaligned":
        form.info["station_day"].pop()
    if case == "stale_encoder":
        form.info["encoders"]["feature"] = {"missing": {}}
    return form, data, p, meta


_SCRIPT = """
a <- commandArgs(trailingOnly=TRUE)
op <- a[1]
d <- read.csv(file("stdin"), check.names=FALSE, stringsAsFactors=FALSE)
n <- nrow(d)
lev <- sort(unique(d$response))
if ("phase" %in% names(d)) d$phase <- factor(d$phase, levels=c("AM","PM"))
ctl <- glm.control(epsilon=1e-13, maxit=100)
if (op == "additive_glm") {
  fam <- if (a[2]=="binomial") binomial() else poisson()
  if (a[2]=="binomial") d$response <- as.numeric(d$response==lev[2])
  dfs <- as.integer(a[-(1:3)])
  xs <- Map(function(x,df) splines::bs(x,df=df,degree=3,intercept=FALSE), d[-1], dfs)
  X <- do.call(cbind, xs)
  fit <- glm(d$response ~ X, family=fam, control=ctl)
  stopifnot(fit$converged, fit$rank==ncol(X)+1)
  pred <- predict(fit, type="link", se.fit=TRUE)
  means <- predict(fit, type="response", se.fit=TRUE)
  mult <- qnorm((1+as.numeric(a[3]))/2)
  v <- list(y=d$response, linear_predictor=unname(pred$fit), fitted=unname(means$fit),
            residual=unname(residuals(fit,type="response")), se_mean=unname(means$se.fit),
            ci_low=unname(fam$linkinv(pred$fit-mult*pred$se.fit)),
            ci_high=unname(fam$linkinv(pred$fit+mult*pred$se.fit)),
            link=fam$link, coefficients=unname(coef(fit)), deviance=deviance(fit),
            null_deviance=fit$null.deviance, pseudo_r2=1-deviance(fit)/fit$null.deviance,
            knots=lapply(xs,function(x) attr(x,"knots")), converged=fit$converged)
  pkg <- "splines"
} else {
  if (op == "probit_regression") {
    pkg <- "stats"
    d$response <- as.numeric(d$response==lev[2])
    fit <- glm(response ~ ., data=d, family=binomial(link="probit"), control=ctl)
    stopifnot(fit$converged)
    b <- coef(fit)
    se <- sqrt(diag(vcov(fit)))
    extra <- list(n_events=sum(d$response), pseudo_r2=1-as.numeric(logLik(fit)/logLik(update(fit, .~1))))
  } else if (op == "multinomial_logit") {
    pkg <- "nnet"
    d$response <- factor(d$response, levels=lev)
    fit <- nnet::multinom(response ~ ., data=d, trace=FALSE, Hess=TRUE, maxit=200,
                          reltol=1e-14, abstol=1e-13)
    stopifnot(fit$convergence==0)
    report <- summary(fit)
    b <- as.numeric(t(report$coefficients))
    se <- as.numeric(t(report$standard.errors))
    extra <- list(classes=fit$lev, model_terms=fit$coefnames)
  } else {
    pkg <- "MASS"
    d$response <- ordered(d$response, levels=lev)
    fit <- MASS::polr(response ~ .,data=d,method=a[2],Hess=TRUE,control=list(maxit=200,reltol=1e-14))
    stopifnot(fit$convergence==0)
    b <- c(coef(fit),fit$zeta)
    se <- sqrt(diag(vcov(fit)))
    extra <- list(cuts=unname(fit$zeta), model_terms=names(b))
  }
  stat <- b/se
  q <- qnorm(.975)
  tab <- cbind(b,se,stat,2*pnorm(abs(stat),lower.tail=FALSE),b-q*se,b+q*se)
  if (op == "multinomial_logit") tab <- cbind(tab,exp(tab[,c(1,5,6)]))
  v <- c(extra,list(table=unname(tab),loglikelihood=as.numeric(logLik(fit))))
}
v$aic <- AIC(fit)
cat(jsonlite::toJSON(list(R=R.version.string, package=pkg, version=as.character(packageVersion(pkg)),
    stats_version=as.character(packageVersion("stats")), levels=lev, n=n, values=v),digits=NA,auto_unbox=TRUE))
"""


@lru_cache
def _r(op, data, args):
    binary = os.environ.get("OPERONSI_CLASSICAL_R")
    if not binary:
        pytest.skip("Set OPERONSI_CLASSICAL_R for R stats, splines, MASS, nnet and jsonlite")
    proc = subprocess.run([binary, "--vanilla", "--slave", "-e", _SCRIPT, "--args", op, *map(str, args)],
                          input=data, text=True, capture_output=True, timeout=40)
    assert proc.returncode == 0, proc.stderr
    return dict(json.loads(proc.stdout), stderr=proc.stderr, arguments=args)


def _reference(op, p, data, form, proof):
    predictors = p["predictors"]
    selected = data[["response", *predictors]]
    used = selected.dropna()
    ids, n = list(used.index), len(used)
    proof.update(retained_ids=ids, excluded_ids=selected.index[selected.isna().any(axis=1)].tolist())
    args = ()
    if op == ADD:
        df = p["df"]
        dfs = [df.get(k, 4) if isinstance(df, dict) else df for k in predictors]
        args = (p["family"], p["confidence"], *dfs)
    elif op == ORD:
        args = ("probit" if p.get("distr") == "probit" else "logistic",)
    ref = proof["R_reference"] = _r(op, used.to_csv(index=False), args)
    assert ref["n"] == n and ref["levels"] == sorted(used.response.unique().tolist())
    levels = [x if isinstance(x, str) else str(float(x)) for x in ref["levels"]]
    values = ref["values"]
    info, axis = dict(missing_code=None, n=n, aic=float(values["aic"])), {}
    if op == ADD:
        columns = ["y", "linear_predictor", "fitted", "residual", "se_mean", "ci_low", "ci_high"]
        labels = dict(sample=_labels(ids), statistic=_labels(columns))
        cells = np.column_stack([values[k] for k in columns])
        terms = [dict(predictor=col, df=d, n_basis=d) for col, d in zip(predictors, dfs, strict=True)]
        common = dict(n=n, family=p["family"], confidence=p["confidence"], terms=terms, n_basis=1+sum(dfs),
                      **{k: values[k] for k in ("converged", "deviance", "null_deviance", "pseudo_r2", "aic")})
        coef_names = ["Intercept", *[f"{col}[{i}]" for col, d in zip(predictors, dfs, strict=True) for i in range(d)]]
        log = dict(samples=ids, levels=list(map(float, ref["levels"])) if p["family"] == "binomial" else None,
                   coefficient_names=coef_names, coefficients=values["coefficients"],
                   **{k: list(map(float, values[k])) for k in columns}, **common)
        sample = p.get("sample_dim", "sample")
        axis = dict(sample=["origin", "station_day"])
        info.update(**common, link=values["link"], degree=3, origin=ids,
                    station_day=[form.info["station_day"][form.labels[sample][k]] for k in ids],
                    encoders={"sample": form.info["encoders"][sample]})
        method = "R splines::bs, stats::glm and predict.glm with link-scale confidence intervals and response SE"
    else:
        predictors = ["phase_PM" if col == "phase" else col for col in predictors]
        terms = predictors.copy() if op == ORD else ["Intercept", *predictors]
        cells = np.asarray(values["table"], dtype=float)
        ll = float(values["loglikelihood"])
        if op == PROBIT:
            levels = ["0", "1"] if levels == ["0.0", "1.0"] else levels
            metrics = dict(levels=levels, n=n, aic=float(values["aic"]), loglikelihood=ll,
                           n_events=int(values["n_events"]), pseudo_r2=float(values["pseudo_r2"]))
            info.update(**metrics, link="probit")
            log = dict(terms=terms, **metrics, **dict(zip(
                ["coef", "se", "z", "p", "ci_low", "ci_high"], cells.T.tolist(), strict=True)))
            method = "R stats::glm with binomial probit, vcov, normal Wald intervals and null fit"
        elif op == MULTI:
            metrics = dict(n=n, levels=levels, reference=levels[0], llf=ll, aic=float(values["aic"]))
            info.update(**metrics)
            result = cells.reshape(len(levels)-1, len(terms), 9)
            log = dict(terms=terms, **metrics, coef=result[:, :, 0].T.tolist(),
                       se=result[:, :, 1].T.tolist(), p=result[:, :, 3].T.tolist())
            names = [f"{term}|{level}" for level in levels[1:] for term in terms]
            labels = dict(row=_labels(names), statistic=_labels([*COEFFICIENTS, "exp_coef", "exp_CI_low", "exp_CI_high"]))
            method = "R nnet::multinom with first factor level as reference, Hessian and Wald inference"
        else:
            terms += [f"threshold_{i+1}" for i in range(len(levels)-1)]
            metrics = dict(n=n, levels=levels, distr=p.get("distr", "logit"), loglike=ll,
                           aic=float(values["aic"]), thresholds=values["cuts"])
            info.update(**metrics)
            log = dict(terms=terms, n_levels=len(levels), **metrics)
            method = "R MASS::polr, vcov including transformed cut points, normal Wald intervals"
        if op != MULTI:
            labels = dict(term=_labels(terms), statistic=_labels(COEFFICIENTS))
    return dict(data=cells, labels=labels, dims=list(labels), info=info, axis_info=axis), log, method


def _check(op, form, proof):
    actual = proof["observed"]
    expected = proof["expected"]
    tol = proof["tolerance"]
    cells = np.asarray(actual["data"], dtype=float)
    ref = np.asarray(expected["data"], dtype=float)
    assert cells.shape == ref.shape and np.isfinite(cells).all() and np.isfinite(ref).all()
    delta = np.abs(cells-ref)
    dev = proof["deviation"] = dict(max_cell=float(delta.max()), per_column=delta.max(axis=0).tolist())
    if op != ADD:
        assert np.all(ref[:, 3] > 0)
        dev["relative_p"] = float(np.max(np.abs(cells[:, 3]/ref[:, 3]-1)))
    form.validate()
    for field in ("labels", "dims", "axis_info"):
        assert actual[field] == expected[field]
    dev["log"] = _compare(proof["reference_log"], proof["observed_log"])
    assert dev["log"] <= tol["atol"]
    np.testing.assert_allclose(cells, ref, atol=tol["atol"], rtol=tol["rtol"])
    if op != ADD:
        assert dev["relative_p"] <= tol["relative_p"]
    dev["info"] = _compare(expected["info"], actual["info"])
    assert dev["info"] <= tol["atol"]
    assert actual["dtype"] == "float64"


def _helpers(op, folder):
    result = {k: _sha(folder / (k + ".py")) for k in ("_stats21_common", "_observed_values")}
    if op == ADD and "project_metadata" in (folder / (op + ".py")).read_text(encoding="utf-8"):
        result["metadata.py"] = _sha(Path(__file__).resolve().parents[1] / "src/core/forms/metadata.py")
    return result


@pytest.mark.parametrize("op,case", VALID + INVALID)
def test_weather_categories(op, case, record_property):
    step, proof = _source(op)
    form, data, p, meta = _prepare(op, case)
    ctx = _Context(**deepcopy(p))
    folder = (SEED / proof["source"]).parent
    support = ["field_observations", "test_source_file_measurements", "test_source_observation_measurements",
               "test_source_partition_measurements", "test_seed_observation_statistics"]
    proof.update(case=case, parameters=p, provenance=meta, inputs=[_snap(form)], tolerance=TOLERANCES[op],
                 metric="Absolute and relative cell error, relative p, absolute log and metadata error, exact bindings",
                 helper_sha256=_helpers(op, folder), test_sha256=_sha(Path(__file__)),
                 support_sha256={k + ".py": _sha(Path(__file__).with_name(k + ".py")) for k in support},
                 versions={k: version(k) for k in ("numpy", "pandas", "scipy", "statsmodels", "patsy")},
                 limitations="Historical entry only. Single station and week. Wind categories and scaling chosen "
                 "for software comparison. No independence, calibration, forecasting or causality claim. "
                 "The three-hour event count is bounded and does not imply a Poisson process.")
    try:
        schema = json.loads((folder / step.parameters_file).read_bytes())
        Draft202012Validator.check_schema(schema)
        errors = list(Draft202012Validator(schema).iter_errors(p))
        proof["declaration_errors"] = [e.message for e in errors]
        assert bool(errors) == (case in BAD_SCHEMA or (op == ADD and case == "duplicate"))
        if (op, case) in INVALID:
            with pytest.raises((StepError, ValidationError)) as exc:
                step.run(ctx, [form])
            assert not ctx and not ctx.metadata
            proof.update(conclusion="rejected", rejected=dict(fault=case, reason=str(exc.value)))
        else:
            form.validate()
            expected, log, method = _reference(op, p, data, form, proof)
            proof.update(expected=_pack(expected), reference=method, reference_log=_pack(log))
            step.run(ctx, [form])
            assert list(ctx) == ["checked"]
            proof.update(observed=_snap(ctx["checked"]), observed_log=_pack(step.export(ctx)))
            json.dumps(step.export(ctx), allow_nan=False)
            _check(op, ctx["checked"], proof)
            proof.update(conclusion="matched")
        assert _snap(form) == proof["inputs"][0] and p == ctx.step_params
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:1000])
        if "checked" in ctx:
            proof.update(observed=_snap(ctx["checked"]), observed_log=_pack(step.export(ctx)))
        raise
    finally:
        record_property("source_weather_categories", json.dumps(_pack(proof), sort_keys=True,
                                                                 ensure_ascii=False, allow_nan=False))
