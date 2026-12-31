"""Group dispersion on public observations. See docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from functools import lru_cache
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from statsmodels.stats.oneway import test_scale_oneway as scale_oneway

from scripts.build_official_library import SEED
from src.core import StepError, ValidationError
from src.core.encoding import LabelEncoder
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _labels, _sha, _source
from test_source_geometry_measurements import _data
from test_source_observation_measurements import _compare, _pack, _snap
from test_source_ordinal_measurements import _scalar
from test_source_partition_measurements import _matrix
from test_source_variance_measurements import NAMES


COCH, RATIO = "cochran_c_test", "variance_ratio"
FLIG, LEV = "fligner_killeen", "levene_test"
GROUP = (*NAMES, COCH)
METHODS = (*GROUP, RATIO)
TOL = dict(cell_atol=2e-13, cell_rtol=7e-8, relative_p=8e-8, log_atol=2e-10)
POS = [(name, case) for name in METHODS for case in ("iris", "transpose", "palmer", "marker")]
POS += [(name, case) for name in GROUP for case in ("subset", "annotation", "fractional", "wide_ids")]
POS += [(RATIO, case) for case in ("default", "less", "greater")]
POS += [(name, case) for name in (LEV, "brown_forsythe", RATIO) for case in ("small", "large")]
POS += [(name, case) for name in GROUP for case in ("duplicate_binding", "sample_name")]
NEG = [(name, case) for name in METHODS for case in (
    "wrong_dim", "same_dim", "constant", "empty", "wrong_marker", "few",
    "duplicate_x", "duplicate_y", "short_x", "short_y", "infinite_x", "infinite_y", "no_marker_x", "no_marker_y")]
NEG += [(name, case) for name in GROUP for case in (
    "no_groups", "unknown_group", "missing_group", "marked_group", "bad_code",
    "fractional_code", "ambiguous", "disjoint", "annotation_missing")]
NEG += [(LEV, "bad_center"), (COCH, "unbalanced"), (COCH, "unknown_value"), (COCH, "large")]
NEG += [(RATIO, case) for case in ("unknown_value", "bad_level", "bad_tail", "level_text", "wrong_dim_y")]
_R = """
a <- commandArgs(TRUE)
d <- read.csv(file("stdin"), colClasses="character")
d$value <- as.numeric(d$value)
d$group <- factor(d$group, levels=unique(d$group))
r <- switch(a[1],
  cochran_c_test={
    z <- outliers::cochran.test(value ~ group, data=d)
    list(C=unname(z$statistic), p=z$p.value, variances=unname(z$estimate),
         groups=names(z$estimate), n=unname(z$parameter[1]), k=unname(z$parameter[2]))
  },
  variance_ratio={
    x <- split(d$value, d$group)
    z <- stats::var.test(x[[1]], x[[2]], alternative=a[2], conf.level=as.numeric(a[3]))
    list(ratio=unname(z$statistic), df=unname(z$parameter), p=z$p.value,
         bounds=as.numeric(z$conf.int), unbounded=is.infinite(z$conf.int[2]))
  },
  fligner_killeen={
    z <- stats::fligner.test(d$value,d$group)
    list(stat=unname(z$statistic), df=unname(z$parameter), p=z$p.value)
  })
cat(jsonlite::toJSON(list(result=r, R=R.version.string, stats=as.character(packageVersion("stats")),
  outliers=if (a[1]=="cochran_c_test") as.character(packageVersion("outliers")) else NULL),
  digits=NA, auto_unbox=TRUE, na="null"))
"""


@lru_cache
def _r(name, csv, tail, level):
    if not os.environ.get("OPERONSI_CLASSICAL_R"):
        pytest.skip("Requires R with jsonlite and outliers")
    p = subprocess.run([os.environ["OPERONSI_CLASSICAL_R"], "--slave", "--vanilla", "-e", _R, "--args",
                        name, tail, str(level)], input=csv, text=True, capture_output=True, timeout=45)
    assert p.returncode == 0, p.stderr
    return dict(json.loads(p.stdout), diagnostics=p.stderr, alternative=tail, confidence=level)


def _oracle(name, groups, params):
    # Hex literals preserve binary64 ties when R recomputes absolute deviations.
    lines = ["group,value"] + [f"{key},{float(x).hex()}" for key, group in groups.items() for x in group]
    return _r(name, "\n".join(lines)+"\n", params.get("alternative", "two-sided").replace("-", "."),
              params.get("confidence", .95))


def _prepare(name, case):
    palmer = case in ("palmer", "unbalanced") or case == "marker" and name != COCH
    frame, group, units, src = _data(palmer)
    group = group.copy()
    if case == "sample_name":
        frame = frame.rename(index={frame.index[0]: "arm"})
        group.index = frame.index
    src.update(group_field=group.name, feature_units=units, case=case, features=list(frame))
    if name == COCH and case == "palmer":
        # Equal sizes in original file order, prior to any permutation.
        good = frame.dropna()
        part = good.groupby(group, sort=False).head(45)
        frame, group = part, group.loc[part.index]
        src.update(selection="first 45 complete measurements on each island")
    if case == "constant":
        frame[:] = 5.
    if case == "empty":
        frame[:] = np.nan
    if case == "few":
        frame.loc[group == group.iloc[0]] = np.nan
        frame.iloc[0] = 1.
    if case == "marker" and name == COCH:
        frame.loc[group.groupby(group).head(1).index] = np.nan
        src["perturbation"] = "first observation of each group missing"
    if case in ("small", "large"):
        src["unit_multiplier"] = 1e-190 if case == "small" else 1e190
        frame *= src["unit_multiplier"]
    p = dict(output="result")
    transpose = case == "transpose"
    if name == RATIO:
        arms = sorted(group.unique())[:2]
        selected = frame.columns[0] if case == "default" else frame.columns[1]
        src.update(selected_groups=arms, selected_feature=selected)
        if case != "default":
            p.update(first_label=selected, second_label=selected, confidence=.90)
        if case in ("less", "greater", "bad_tail"):
            p.update(alternative=case)
        if case in ("bad_level", "level_text"):
            p.update(confidence=1. if case == "bad_level" else "0.9")
        if case == "unknown_value":
            p.update(first_label="absent")
        fs = []
        for i, arm in enumerate(arms):
            sub = frame.loc[group == arm]
            fs.append(_matrix(sub.values, list(sub.index), "value", list(frame), transpose != bool(i)))
        if case == "wrong_dim_y":
            fs[1].dims[0] = "other"
        groups = {arm: frame.loc[group == arm, selected].dropna() for arm in arms}
    else:
        p.update(group_label="arm")
        if name == LEV and case in ("transpose", "bad_center"):
            p["center"] = "median" if transpose else "trimmed"
        if name == COCH:
            p.update(value_label="absent" if case == "unknown_value" else frame.columns[0])
        if case == "no_groups":
            group[:] = group.iloc[0]
        meta = group.iloc[::-1]
        if case == "subset":
            meta = meta.drop(group.groupby(group).head(3).index)
            src["excluded_ids"] = list(frame.index.difference(meta.index))
        if case == "disjoint":
            meta = meta.add_prefix("outside-")
        encoder = LabelEncoder()
        values = encoder.fit_transform(meta).astype(float)
        decoded = meta.copy()
        if case == "fractional":
            values = values * .25 + .125
            decoded = pd.Series(values, index=meta.index).astype(str)
        if case == "wide_ids":
            values = values.astype(np.int64) + 2**53
            decoded = pd.Series(values, index=meta.index).astype(str)
        f = _matrix(frame.values, list(frame.index), "feature", list(frame), transpose)
        g = _matrix(values[:, None], list(meta.index), "field", ["arm"], not transpose)
        if case == "wide_ids":
            g.data = values[None, :]
        elif case != "fractional":
            g.info["encoders"] = {"field": {"arm": encoder}}
        if case in ("annotation", "annotation_missing", "ambiguous", "duplicate_binding"):
            g.info["arm"] = meta.tolist()
            g.axis_info["sample"].append("arm")
            if case not in ("ambiguous", "duplicate_binding"):
                g.labels["field"] = {"other": 0}
                del g.info["encoders"]
            if case == "annotation_missing":
                g.info["arm"][0:2] = [None, None]
            if case == "ambiguous":
                g.info["arm"] = list(reversed(g.info["arm"]))
        if case in ("missing_group", "marked_group", "bad_code", "fractional_code"):
            if case in ("missing_group", "marked_group"):
                del g.info["encoders"]
                g.info["missing_code"] = np.nan if case == "missing_group" else -999.
                g.data.flat[:2] = g.info["missing_code"]
            else:
                g.data.flat[0] = 29 if case == "bad_code" else .25
        if case == "unknown_group":
            p["group_label"] = "absent"
        fs = [f, g]
        chosen = frame.loc[frame.index.isin(meta.index)]
        groups = {k: block for k, block in chosen.groupby(decoded, sort=True)}
    if case == "marker":
        fs[0].data[np.isnan(fs[0].data)] = -999.
        fs[0].info["missing_code"] = -999.
        if name == RATIO:
            fs[1].data[np.isnan(fs[1].data)] = -999.
            fs[1].info["missing_code"] = -999.
    if case in ("same_dim", "wrong_dim"):
        p["value_dim" if name == RATIO else "feature_dim"] = "sample" if case == "same_dim" else "absent"
    if case == "wrong_marker":
        fs[0].info["missing_code"] = "NA"
    for f, side in zip(fs, ("x", "y"), strict=True):
        if case == "duplicate_" + side:
            f.labels["sample"][next(iter(f.labels["sample"]))] = 0
        if case == "short_" + side:
            f.info["origin"].pop()
        if case == "infinite_" + side:
            f.data.flat[0] = np.inf
        if case == "no_marker_" + side:
            del f.info["missing_code"]
    return fs, p, src, groups


def _reference(name, groups, p, proof):
    proof["used_ids"] = {key: list(group.index) for key, group in groups.items()}
    if "unit_multiplier" in proof["provenance"]:
        proof["reference_units"] = "Divide both groups by the common multiplier before computing the oracle"
    if name == RATIO:
        scale = proof["provenance"].get("unit_multiplier", 1.)
        ref = proof["R_reference"] = _oracle(name, {key: x / scale for key, x in groups.items()}, p)
        z = ref["result"]
        a, b = z["df"]
        row = dict(ratio=z["ratio"], df1=a, df2=b, p=z["p"], ci_lower=float(z["bounds"][0]),
                   ci_upper=z["bounds"][1], n1=a+1, n2=b+1)
        labels = dict(metric={RATIO: 0}, statistic=_labels(row))
        info = dict(missing_code=None, alternative=p.get("alternative", "two-sided"),
                    confidence=p.get("confidence", .95))
        if z["unbounded"]:
            assert row["ci_upper"] is None
            info["ci_upper_unbounded"] = True
        return dict(dims=list(labels), labels=labels, info=info, axis_info={}, dtype="float64",
                    data=[list(row.values())]), row, "stats::var.test, equal null variance, original units"
    if name == COCH:
        columns = {key: x[p["value_label"]].dropna() for key, x in groups.items()}
        proof["used_ids"] = {k: list(v.index) for k, v in columns.items()}
        ref = proof["R_reference"] = _oracle(name, columns, p)
        z = ref["result"]
        assert set(z["groups"]) == set(columns) and all(len(x) == z["n"] for x in columns.values())
        k, n = z["k"], z["n"]
        row = dict(C=z["C"], p=z["p"], n_groups=k, n_per_group=n)
        variances = dict(zip(z["groups"], z["variances"], strict=True))
        meta = dict(variances=variances, outlier_group=max(variances, key=variances.get))
        log = dict(row, **meta)
        row.update(df1=(n-1)*(k-1), df2=n-1)
        form = _scalar(name, row, **meta, group_sizes={key: n for key in columns})
        return form, log, "outliers::cochran.test, maximum sample variance, equal sizes"
    center = p.get("center", "mean" if name == LEV else "median")
    features = list(next(iter(groups.values())))
    rows, refs = [], {}
    for feature in features:
        columns = {key: x[feature].dropna() for key, x in groups.items()}
        scale = proof["provenance"].get("unit_multiplier", 1.)
        arrays = [v.values / scale for v in columns.values()]
        n, k = sum(map(len, arrays)), len(arrays)
        if name == FLIG:
            ref = _oracle(name, columns, p)
            z = ref["result"]
            direct = stats.fligner(*arrays, center="median")
            row = [z["stat"], z["p"], z["df"], k, n]
            method = "stats::fligner.test and scipy.stats.fligner"
        else:
            z = scale_oneway(arrays, method="equal", center=center, transform="abs",
                                  trim_frac_mean=0, trim_frac_anova=0)
            ref = dict(stat=z.statistic, p=z.pvalue, df=z.df)
            direct = stats.levene(*arrays, center=center)
            row = [z.statistic, z.pvalue, *z.df, k, n]
            method = "statsmodels.stats.oneway.test_scale_oneway equal F on absolute deviations and scipy.stats.levene"
        refs[feature] = dict(reference=ref, scipy=list(direct), used_ids={a: list(x.index) for a, x in columns.items()})
        np.testing.assert_allclose(direct, row[:2], rtol=1e-10, atol=1e-14)
        rows.append(row)
    proof["reference_columns"] = refs
    dfs = ["df"] if name == FLIG else ["df1", "df2"]
    labels = dict(feature=_labels(features), statistic=_labels(["statistic", "p", *dfs, "n_groups", "n"]))
    log = dict(n_features=len(features), n_groups=len(groups), center=center, test=NAMES[name])
    form = dict(dims=list(labels), labels=labels, axis_info={}, info=dict(missing_code=None, **log),
                dtype="float32", data=rows)
    del log["center" if name == FLIG else "test"]
    return form, log, method


def _check(name, expected, observed, log, actual_log, proof):
    x = np.asarray(observed.pop("data"), dtype=float)
    y = np.asarray(expected.pop("data"), dtype=float)
    assert x.shape == y.shape
    np.testing.assert_array_equal(np.isnan(x), np.isnan(y))
    error = np.abs(x-y)
    proof["deviation"] = dict(cell_errors=error, max_absolute=np.nanmax(error))
    np.testing.assert_allclose(x, y, rtol=TOL["cell_rtol"], atol=TOL["cell_atol"], equal_nan=True)
    ps = expected["labels"]["statistic"]["p"]
    px, py = (x[ps], y[ps]) if name == COCH else (x[:, ps], y[:, ps])
    assert np.all(py > 0)
    rel = np.max(np.abs(px/py-1))
    proof["deviation"]["p_relative"] = rel
    assert rel <= TOL["relative_p"]
    metadata_err = max(_compare(expected, observed), _compare(log, actual_log))
    proof["deviation"]["metadata_log_max_absolute"] = metadata_err
    assert metadata_err <= TOL["log_atol"]


@pytest.mark.parametrize("name,case", POS+NEG)
def test_public_dispersion(name, case, record_property):
    step, proof = _source(name)
    fs, p, src, groups = _prepare(name, case)
    ctx = _Context(**deepcopy(p))
    folder = (SEED / proof["source"]).parent
    helpers = ["_observed_values", "_ext_common"]
    if name in GROUP:
        helpers.append("_tests50_common")
    if name == COCH:
        helpers.append("_stats20_common")
    if name == "brown_forsythe":
        helpers.append(LEV)
    proof.update(test_sha256=_sha(Path(__file__)), helper_sha256={k: _sha(folder / (k+".py")) for k in helpers},
                 parameters=_pack(p), inputs=list(map(_snap, fs)), provenance=src, case=case, tolerance=TOL,
                 metric="Per-cell absolute plus relative, relative p, exact dimensions and labels, "
                        "maximum absolute error on numeric metadata and log fields.",
                 versions={k: version(k) for k in ("scipy", "numpy", "pandas", "statsmodels")},
                 limitations="Historical entry only. UCI Iris by species and Palmer penguins by island. "
                             "No inference about exchangeability, independence, Gaussian assumptions or study validity.")
    try:
        if (name, case) in NEG:
            with pytest.raises((StepError, ValidationError)) as exc:
                step.run(ctx, fs)
            assert not ctx and not ctx.metadata
            proof.update(rejected=dict(reason=str(exc.value), fault=case), conclusion="rejected")
        else:
            for f in fs:
                f.validate()
            expected, log, method = _reference(name, groups, p, proof)
            proof.update(expected=_pack(expected), reference_log=_pack(log), reference=method)
            step.run(ctx, fs)
            assert list(ctx) == ["result"]
            ctx["result"].validate()
            actual = _snap(ctx["result"])
            observed_log = _pack(step.export(ctx))
            proof.update(observed=deepcopy(actual), observed_log=deepcopy(observed_log))
            _check(name, _pack(expected), actual, _pack(log), observed_log, proof)
            proof["conclusion"] = "matched"
        assert list(map(_snap, fs)) == proof["inputs"] and _pack(ctx.step_params) == proof["parameters"]
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:700])
        if "result" in ctx:
            proof["observed"] = _snap(ctx["result"])
        raise
    finally:
        record_property("source_public_dispersion", json.dumps(_pack(proof), sort_keys=True,
                                                               ensure_ascii=False, allow_nan=False))
