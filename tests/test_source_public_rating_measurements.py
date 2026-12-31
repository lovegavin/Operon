"""Independent public rating comparisons. See docs/protocol/operator.md for the delivery boundary."""

from copy import deepcopy
from functools import lru_cache
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from statsmodels.stats import contingency_tables as tables, inter_rater

from field_ratings import _ratings
from scripts.build_official_library import SEED
from src.core import StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_agreement_measurements import COCHRAN, COHEN, FLEISS, PAIRS, SQUARE, STUART
from test_source_file_measurements import _labels, _sha, _source
from test_source_observation_measurements import _compare, _pack, _snap
from test_source_ordinal_measurements import _pairs, _scalar
from test_source_partition_measurements import _matrix


GAMMA, SOMERS, V = "goodman_kruskal_gamma", "somers_d", "cramer_v"
BP, AC, CONGER = "brennan_prediger", "gwet_ac1", "conger_kappa"
W, WK, ALPHA, ICC = "kendall_w", "weighted_kappa", "cronbach_alpha", "intraclass_correlation"
MC = "mcnemar"
RAW = (BP, AC, CONGER)
COUNTS = (*SQUARE, GAMMA, SOMERS, V)
ALL = (*COUNTS, FLEISS, *RAW, W, WK, ALPHA, ICC, MC, PAIRS, COCHRAN)
ORDER = ["less", "unchanged", "more"]
EXPERTS = [f"E{i}" for i in range(1, 12)]
TOL = dict(cell_atol=4e-12, cell_rtol=7e-8, log_atol=1e-10, tail_rtol=2e-10, irrCAC_rounding=5.00001e-6)
MORE = {
    W: ["one_rater", "duplicate_rater", "unobserved", "marker"],
    WK: ["one_rater", "constant"], COCHRAN: ["duplicate_rater", "nonbinary"],
    ICC: ["one_rater", "duplicate_rater", "bad_confidence", "bad_model", "bad_type", "bad_unit", "perfect"],
    ALPHA: ["one_rater", "duplicate_rater", "constant"], MC: ["duplicate_rater", "nonbinary", "empty", "bad_exact"],
    FLEISS: ["fractional", "one_rating", "unknown_method", "constant"],
    **{k: ["one_rater", "unobserved", "constant"] for k in RAW},
    **{k: ["fractional", "marker"] for k in COUNTS},
}
NEG = [(k, c) for k in ALL for c in ["duplicate", "misaligned", "infinity", "same_dim", "no_marker", *MORE.get(k, [])]]
POS = [(k, c) for k in ALL for c in ["ordered", "transpose"]] + [
    (ICC, c) for c in ["oneway", "oneway_average", "consistency", "consistency_average"]] + [
    (k, "marker_missing") for k in [*RAW, WK, ICC, ALPHA, MC, PAIRS, COCHRAN]]


@lru_cache
def _input(pooled):
    case = SimpleNamespace()
    frame = _ratings(case, "diagnoses" if pooled else "SC_test")
    assert frame.shape == ((30, 6) if pooled else (34, 50))
    return frame, case.details


def _prepare(name, case):
    source, details = _input(name == FLEISS)
    meta = deepcopy(details)
    p = dict(output="checked")
    transposed = case == "transpose"
    if name == FLEISS:
        cats = ["Depression", "PD", "Schizophrenia", "Neurosis", "Other"]
        frame = pd.DataFrame({k: source.eq(k).sum(axis=1) for k in cats})
        assert frame.sum(axis=1).eq(6).all()
        meta["derived"] = "Counts of the six responses per subject. No shared rater identity assumed."
        p.update(subject_dim="sample", category_dim="feature", method="randolph" if transposed else "fleiss")
    else:
        frame = source[EXPERTS].astype(float)
        meta["derived"] = "SC_test original expert columns"
        if name in (*COUNTS, PAIRS):
            frame = np.sign(frame[["E1", "E2"]]) + 1
            meta.update(derived="sign(E1), sign(E2) shifted by 1", ordered_categories=ORDER,
                        directions=frame.to_numpy().tolist())
            if name in COUNTS:
                frame = pd.crosstab(frame.E1, frame.E2)
                frame.index = frame.columns = ORDER
                assert frame.values.sum() == 34
                p["row_dim"] = "sample"
                p["col_dim" if name == COHEN else "column_dim"] = "feature"
                if name == COHEN:
                    p["weights"] = "linear" if transposed else "none"
                if name == SOMERS:
                    p["direction"] = "row" if transposed else "column"
            else:
                p.update(rater_a="E1", rater_b="E2")
        elif name in (COCHRAN, MC):
            frame = (frame > 0).astype(float)
            meta["derived"] = "1 when expert score is positive, 0 otherwise"
            if name == MC:
                p.update(label_a="E1", label_b="E2", exact=not transposed)
            else:
                p["conditions"] = EXPERTS[::-1]
        elif name in (*RAW, WK, W):
            p.update(subject_dim="sample", rater_dim="feature")
            if name == WK:
                frame = frame[["E1", "E2"]]
                p["weights"] = "linear" if transposed else "quadratic"
            if name == W:
                p["raters"] = EXPERTS[::-1]
        elif name == ICC:
            p.update(raters=EXPERTS, confidence=.9 if transposed else .95,
                     model="oneway" if case.startswith("oneway") else "twoway",
                     type="consistency" if case.startswith("consistency") else "agreement",
                     unit="average" if transposed or case.endswith("average") else "single")
        elif name == ALPHA:
            p.update(feature_dim="feature", items=EXPERTS)
    frame = frame.astype(float).copy()
    if case == "one_rater":
        frame = frame.iloc[:, :1]
        if name in (ICC, W, ALPHA):
            p["items" if name == ALPHA else "raters"] = ["E1"]
    if case == "constant":
        frame.iloc[:, :] = 1
        if name == FLEISS:
            frame.iloc[:, 1:] = 0
            frame.iloc[:, 0] = 6
    if case == "one_rating":
        frame[:] = np.eye(len(frame.columns))[np.arange(len(frame)) % len(frame.columns)]
    if case == "perfect":
        frame[:] = frame.iloc[:, [0]].values
    if case == "fractional":
        if name == FLEISS:
            present = int(frame.iloc[0].argmax())
            frame.iloc[0, present] -= .25
            frame.iloc[0, (present+1) % frame.shape[1]] += .25
        else:
            frame.iloc[0, 0] += .25
    if case in ("marker_missing", "marker", "infinity", "nonbinary"):
        row = int(np.flatnonzero(frame.E1 != frame.E2)[0]) if name == MC and case == "marker_missing" else 0
        frame.iloc[row, 0] = {"infinity": np.inf, "nonbinary": 2.}.get(case, np.nan)
    if case in ("unobserved", "empty"):
        frame.iloc[:len(frame) if case == "empty" else 1] = np.nan
    if case == "duplicate_rater":
        if name == MC:
            p["label_b"] = p["label_a"]
        else:
            key = "conditions" if name == COCHRAN else "items" if name == ALPHA else "raters"
            p[key] = ["E1", "E2", "E1"]
    if case.startswith("bad_"):
        key = case[4:]
        p[key] = {"confidence": 1., "exact": "no"}.get(key, "unknown")
    if case == "unknown_method":
        p["method"] = "unknown"
    if case == "same_dim":
        key = ("col_dim" if name == COHEN else "column_dim" if name in COUNTS else "category_dim"
               if name == FLEISS else "rater_dim" if name in (*RAW, WK, W) else "feature_dim")
        p[key] = "sample"
    provided = frame.iloc[::-1] if name in SQUARE and transposed else frame
    f = _matrix(provided.to_numpy(), list(provided.index), "feature", list(provided), transposed)
    if case in ("marker", "marker_missing"):
        f.data[np.isnan(f.data)] = 999
        f.info["missing_code"] = 999
    if case == "no_marker":
        del f.info["missing_code"]
    if case == "duplicate":
        f.labels["sample"][provided.index[0]] = 1
    if case == "misaligned":
        f.info["origin"].pop()
    return f, p, frame, meta

_R_SCRIPT = """
a <- commandArgs(trailingOnly=TRUE)
x <- read.csv(file("stdin"), row.names=1,check.names=FALSE,na.strings="NA")
fn <- a[1]
if(fn %in% c("conger_kappa","gwet_ac1","brennan_prediger")){
  pkg <- "irrCAC"
  fit <- switch(fn, conger_kappa=irrCAC::conger.kappa.raw(x),
                gwet_ac1=irrCAC::gwet.ac1.raw(x), brennan_prediger=irrCAC::bp.coeff.raw(x))
  y <- as.list(fit$est[1,c("pa","pe","coeff.val","tot.obs")])
} else if(fn=="cronbach_alpha"){
  pkg <- "psych"
  fit <- psych::alpha(na.omit(x), warnings=FALSE, check.keys=FALSE)
  y <- as.list(fit$total[1,c("raw_alpha","std.alpha","average_r")])
} else if(fn=="kendall_w"){
  pkg <- "irr"
  fit <- irr::kendall(x,correct=FALSE)
  y <- unclass(fit)
} else {
  pkg <- "irr"
  fit <- irr::icc(x,model=a[2],type=a[3],unit=a[4],conf.level=as.numeric(a[5]))
  long <- data.frame(score=as.vector(as.matrix(na.omit(x))),
                     subject=factor(rep(1:nrow(na.omit(x)),ncol(x))),
                     rater=factor(rep(1:ncol(x),each=nrow(na.omit(x)))))
  ms <- anova(lm(score~subject+rater,data=long))$"Mean Sq"
  y <- c(unclass(fit),list(msr=ms[1],msc=ms[2],mse=ms[3]))
}
cat(jsonlite::toJSON(list(R=R.version.string,package=pkg,
    version=as.character(packageVersion(pkg)),values=y),digits=NA,auto_unbox=TRUE))
"""


@lru_cache
def _r(name, content, options):
    if not os.getenv("OPERONSI_CLASSICAL_R"):
        pytest.skip("Requires an external R reference environment with irr, irrCAC, psych and jsonlite")
    proc = subprocess.run([os.environ["OPERONSI_CLASSICAL_R"], "--vanilla", "--slave", "-e", _R_SCRIPT,
                           "--args", name, *options], text=True, capture_output=True, input=content, timeout=40)
    assert proc.returncode == 0, proc.stderr
    return dict(json.loads(proc.stdout), warnings=proc.stderr, options=options)


def _reference(name, frame, p, meta, proof):
    x = frame.to_numpy()
    n, k = x.shape
    info = dict(missing_code=None)
    if name in (*RAW, ALPHA, ICC, W):
        options = tuple(str(p[key]) for key in ("model", "type", "unit", "confidence")) if name == ICC else ()
        data = frame[p["raters"]] if name == W else frame
        proof["R_reference"] = _r(name, data.to_csv(na_rep="NA"), options)
        fit = proof["R_reference"]["values"]
    if name in RAW:
        a, e = fit["pa"], fit["pe"]
        assert fit["tot.obs"] == np.isfinite(x).sum()
        value = (a-e)/(1-e)
        assert abs(value-fit["coeff.val"]) <= TOL["irrCAC_rounding"]
        stats_ = dict(pa=a, pe=e, n_subjects=n, n_raters=k, n_categories=len(np.unique(x[np.isfinite(x)])))
        log = {name: value, **stats_}
        labels = {"metric": {name: 0}, "statistic": _labels(["ac1" if name == AC else name, *stats_])}
        ref = dict(dtype="float64", dims=["metric", "statistic"], axis_info={}, labels=labels,
                   info=dict(info, weights="unweighted"), data=[list(log.values())])
        return ref, log, "irrCAC::" + {AC: "gwet.ac1.raw", BP: "bp.coeff.raw", CONGER: "conger.kappa.raw"}[name] + (
            " with unweighted categories, unrounded pa and pe, coefficient also compared at five decimals")
    if name == W:
        s = (frame.rank().sum(axis=1) - k*(n+1)/2).pow(2).sum()
        row = dict(W=fit["value"], chisq=fit["statistic"], df=n-1, p=fit["p.value"], S=s, n_subjects=n, n_raters=k)
        log = dict(row, raters=p["raters"])
        method = "irr::kendall(correct=FALSE) and pandas midranks. Ties present, no correction."
        info.update(method=W, raters=p["raters"], tie_correction=False)
    elif name == ALPHA:
        row = dict(raw_alpha=fit["raw_alpha"], std_alpha=fit["std.alpha"], average_r=fit["average_r"],
                   n_items=k, n_subjects=len(frame.dropna()))
        log = dict(row, items=list(frame))
        method = "psych::alpha, complete cases, original item polarity"
        info.update(method=name, items=list(frame), n_subjects=row["n_subjects"], n_items=k)
    elif name == ICC:
        row = dict(subjects=fit["subjects"], raters=fit["raters"], icc=fit["value"], f=fit["Fvalue"],
                   df1=fit["df1"], df2=fit["df2"], p=fit["p.value"], ci_low=fit["lbound"],
                   ci_high=fit["ubound"], msr=fit["msr"], msc=fit["msc"], mse=fit["mse"])
        options = dict(model=p["model"], type=p["type"] if p["model"] == "twoway" else "oneway", unit=p["unit"])
        log = {key: row[key] for key in ("subjects", "raters", "icc", "f", "p", "ci_low", "ci_high")}
        log.update(options)
        info.update(method="ICC", confidence=p["confidence"], **options)
        method = "irr::icc with R anova(lm(score~subject+rater)) mean squares"
    elif name == WK:
        used = frame.dropna()
        levels = sorted(set(used.values.ravel()))
        counts = pd.crosstab(used.E1, used.E2).reindex(index=levels, columns=levels, fill_value=0)
        out = inter_rater.cohens_kappa(counts, weights=np.arange(len(levels)), wt=p["weights"])
        row = dict(kappa=out.kappa, se=out.std_kappa0, z=out.z_value, p_value=out.pvalue_two_sided,
                   n_subjects=len(used), n_categories=len(levels))
        log = dict(kappa=row["kappa"], se=row["se"], z=row["z"], p=row["p_value"],
                   weights=p["weights"], n_categories=len(levels))
        method = "statsmodels.stats.inter_rater.cohens_kappa with null SE and ordered levels"
        info.update(method=name)
    elif name in (GAMMA, SOMERS, V):
        info.update(method=name, row_labels=ORDER, column_labels=ORDER)
        if name == V:
            chisq, prob, df, expected = stats.chi2_contingency(x, correction=False)
            value = stats.contingency.association(x.astype(int), method="cramer", correction=False)
            log = dict(V=value, chisq=chisq, df=int(df), p=prob, n=int(x.sum()), n_rows=n, n_columns=k)
            row = dict(log, min_dim=min(n, k))
            log.update(row_labels=ORDER, column_labels=ORDER)
            info.update(expected_min=float(expected.min()))
            method = "scipy.stats.contingency.association and chi2_contingency, no continuity correction"
        else:
            a, b = np.asarray(meta["directions"]).T.tolist()
            c, d, nx, ny = _pairs(a, b)
            if name == SOMERS:
                direction = p["direction"]
                value = stats.somersd(b, a).statistic if direction == "row" else stats.somersd(a, b).statistic
                v = ny if direction == "row" else nx
                log = dict(D=value, concordant=float(c), discordant=float(d), comparable_pairs=float(v), n=len(a))
                info["direction"] = direction
            else:
                gamma = stats.somersd(a, b).statistic * nx / (c+d)
                assert math.isclose(gamma, (c-d)/(c+d), abs_tol=1e-14)
                log = dict(gamma=gamma, concordant=float(c), discordant=float(d), n=len(a))
            row = dict(log, n_rows=n, n_columns=k)
            if name == SOMERS:
                log["direction"] = direction
            method = "scipy.stats.somersd and direct enumeration of all original item pairs with ties"
    elif name == MC:
        complete = frame[["E1", "E2"]].dropna()
        cells = pd.crosstab(complete.E1, complete.E2).to_numpy()
        result = tables.mcnemar(cells, exact=p["exact"], correction=True)
        row = dict(b01=int(cells[0, 1]), b10=int(cells[1, 0]), statistic=float(result.statistic), p=result.pvalue)
        log = dict(row, exact=p["exact"])
        method = "statsmodels.stats.contingency_tables.mcnemar"
    elif name == COCHRAN:
        complete = frame[p["conditions"]].dropna()
        result = tables.cochrans_q(complete)
        row = dict(statistic=result.statistic, df=int(result.df), p=result.pvalue, n=len(complete), n_conditions=k)
        log = dict(row, conditions=p["conditions"])
        method = "statsmodels.stats.contingency_tables.cochrans_q"
    else:
        from test_source_agreement_measurements import _reference as agree
        variant = name
        if name == PAIRS:
            complete = frame.dropna()
            x = pd.crosstab(complete.E1, complete.E2).to_numpy()
            variant = STUART
        row, log, info, method = agree(variant, p, x)
        if name == PAIRS:
            row.pop("N")
            row.update(n=int(x.sum()), n_categories=len(x))
            info, log = dict(missing_code=None), row.copy()
    return dict(_scalar(name, row), info=info), log, method

def _helpers(name, folder):
    names = ["_agreement68_common"] if name in RAW else ["_ext_common"]
    if name in (*COUNTS, WK, W, ICC, FLEISS):
        names.append("_stats20_common")
    if name in (W, GAMMA, SOMERS):
        names.append("_ordinal38_common")
    if name in (COCHRAN, PAIRS, ICC, ALPHA):
        names.append("_stats21_common")
    if name in (ICC, ALPHA):
        names.append("_agreement32_common" if name == ICC else "_multivariate35_common")
    names.append("_observed_values")
    return {k: _sha(folder / (k+".py")) for k in names}


@pytest.mark.parametrize("name,case", POS+NEG)
def test_public_ratings(name, case, record_property):
    step, proof = _source(name)
    f, p, frame, meta = _prepare(name, case)
    ctx = _Context(**deepcopy(p))
    folder = (SEED / proof["source"]).parent
    proof.update(case=case, inputs=[_snap(f)], parameters=p, provenance=meta,
                 versions={k: version(k) for k in ("statsmodels", "pandas", "scipy", "numpy")},
                 test_sha256=_sha(Path(__file__)), helper_sha256=_helpers(name, folder),
                 tolerance=TOL, metric="cellwise absolute plus relative, exact categories and Form metadata, "
                 "absolute maximum log error with additional relative p-value check",
                 limitations="Archived source only. Fixed observations and transformations for software comparison. "
                             "No inference about raters or assessment quality.")
    try:
        if (name, case) in NEG:
            with pytest.raises((StepError, ValidationError)) as exc:
                step.run(ctx, [f])
            assert not ctx and not ctx.metadata
            proof.update(conclusion="rejected", rejected=dict(fault=case, reason=str(exc.value)))
        else:
            f.validate()
            expected, log, method = _reference(name, frame, p, meta, proof)
            proof.update(expected=_pack(expected), reference_log=_pack(log), reference=method)
            step.run(ctx, [f])
            assert list(ctx) == ["checked"]
            out = ctx["checked"]
            out.validate()
            observed = _snap(out)
            actual = step.export(ctx)
            json.dumps(actual, allow_nan=False)
            proof.update(observed=deepcopy(observed), observed_log=_pack(actual))
            cells = np.asarray(observed.pop("data"))
            target = np.asarray(expected.pop("data"))
            assert cells.shape == target.shape and np.isfinite(cells).all() and np.isfinite(target).all()
            diff = np.abs(cells-target)
            proof["deviation"] = dict(cells=diff.tolist(), maximum=float(diff.max()))
            np.testing.assert_allclose(cells, target, rtol=1e-12 if name in RAW else TOL["cell_rtol"],
                                       atol=TOL["cell_atol"])
            assert _compare(_pack(expected), observed) <= TOL["log_atol"]
            delta = _compare(_pack(log), _pack(actual))
            proof["deviation"]["log"] = delta
            assert delta <= TOL["log_atol"]
            if "p" in log and log["p"] > 0:
                rel = abs(actual["p"]/log["p"]-1)
                proof["deviation"]["p_relative"] = rel
                assert rel <= TOL["tail_rtol"]
                for field in ("p", "p_value"):
                    if field in out.labels.get("statistic", {}):
                        cell = cells[out.labels["statistic"][field], 0]
                        assert math.isclose(cell, log["p"], rel_tol=TOL["cell_rtol"])
            proof.update(conclusion="matched")
        assert _snap(f) == proof["inputs"][0] and ctx.step_params == p
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:700])
        if "checked" in ctx:
            proof.update(observed=_snap(ctx["checked"]), observed_log=_pack(step.export(ctx)))
        raise
    finally:
        record_property("source_public_ratings", json.dumps(_pack(proof), allow_nan=False,
                                                            ensure_ascii=False, sort_keys=True))
