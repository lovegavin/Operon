"""Direct reference calls on public observations under docs/protocol/operator.md (source units)."""

import csv
from copy import deepcopy
from importlib.metadata import version
import json
import os
from pathlib import Path

import numpy as np
import pytest

from public_table_pins import DATA_COMMIT, FILES
from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


SINGLE = {"ttest_one_sample": "T P", "normaltest": "K2 P", "shapiro": "W P", "jarque_bera": "JB P"}
BETWEEN = {"anova": "F P", "kruskal": "H P", "levene": "W P", "welch_anova": "F P",
           "fligner_kruskal": "W P", "bartlett": "T P"}
PAIRED = {"ttest_paired": "T P", "sign_test": "POS NEG P", "wilcoxon": "W P", "friedman": "chi2 P"}
EFFECTS = {"cohens_d": "d hedges_g", "cliffs_delta": "delta", "rank_biserial": "r"}
TWO = {"mann_whitney": "U P", "brunner_munzel": "W P", "cramer_von_mises": "W P", "ks_2samp": "KS P",
       "var_test": "F df1 df2 p_value ci_low ci_high", "mood_median": "Z p_value n_x n_y", **EFFECTS}
FIELDS = {**SINGLE, **BETWEEN, **PAIRED, **TWO}
TAILS = {"ttest_one_sample", "ttest_paired", "sign_test", "wilcoxon", "mann_whitney",
         "brunner_munzel", "ks_2samp", "mood_median"}
REJECT = {"bad_axis", "empty_feature", "missing_group", "one_level", "unbalanced_pairs", "bad_group_field",
          "too_few", "bad_alternative", "same_axis", "bad_level"}
RTOL, ATOL = 8e-8, 2e-14


def _cases(name):
    yield from ("original", "transpose", "reordered", "missing", "bad_axis", "empty_feature", "same_axis", "too_few")
    if name not in SINGLE:
        yield from ("missing_group", "one_level", "bad_group_field")
    if name in PAIRED:
        yield "unbalanced_pairs"
    if name in TAILS:
        yield from ("greater", "less", "bad_alternative")
    if name == "mood_median":
        yield "untied"
    if name == "var_test":
        yield from ("large_ratio", "bad_level")


def _table(name, case):
    dataset = "trees" if name in SINGLE else "Loblolly" if name in PAIRED else "PlantGrowth"
    n, pin = FILES[dataset]
    path = Path(os.environ["OPERONSI_PUBLIC_INPUTS"]) / (dataset + ".csv")
    assert _sha(path) == pin
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == n
    provenance = dict(dataset=dataset, commit=DATA_COMMIT, repository="vincentarelbundock/Rdatasets",
                      sha256=pin, rows=n)
    arms, key = [], None
    if name in SINGLE:
        fields = ["Height", "Girth", "Volume"]
    elif name in PAIRED:
        key, fields = "age", ["height"]
        arms = ["3", "5", "10"] if name == "friedman" else ["3", "5"]
        rows = sorted([r for r in rows if r[key] in arms], key=lambda r: (int(r["Seed"]), int(r[key])))
        subjects = [r["Seed"] for r in rows[::len(arms)]]
        assert len(set(subjects)) == len(subjects) == 14
        assert [(r["Seed"], r[key]) for r in rows] == [(s, a) for s in subjects for a in arms]
        provenance["paired_by_seed"] = subjects
    else:
        key, fields = "group", ["weight"]
        arms = ["ctrl", "trt1", "trt2"] if name in BETWEEN else ["ctrl", "trt1"]
        rows = [r for r in rows if r[key] in arms]
    p = dict(output="observed")
    if name == "ttest_one_sample":
        p["popmean"] = 15.5
    if name in TAILS:
        p["alternative"] = (case if case in ("less", "greater") else
                            "unknown" if case == "bad_alternative" else "two-sided")
    if name == "var_test":
        p["conf_level"] = 1.5 if case == "bad_level" else 0.9
    if name in ("levene", "fligner_kruskal"):
        p["center"] = "mean" if case == "transpose" else "median"
    if case in ("bad_axis", "same_axis"):
        p["sample_dim"] = "feature" if case == "same_axis" else "absent"
    if case == "untied":
        rows.pop(0)
    if case == "unbalanced_pairs":
        rows.pop()
    if case == "reordered":
        rows.reverse()
        fields.reverse()
    ids = [r["rownames"] for r in rows]
    x = np.array([[float(r[k]) for k in fields] for r in rows])
    codes = np.array([arms.index(r[key]) if key else 0 for r in rows], dtype=float)
    if case == "large_ratio":
        x[codes == 0] *= 300
    if case == "missing":
        x[2, 0] = np.nan
        x[-1, -1] = np.nan
    if case == "empty_feature":
        x[:, 0] = np.nan
    if case == "too_few":
        x[np.where(codes == 0)[0][1:], 0] = np.nan
    if case == "missing_group":
        codes[2] = np.nan
    if case == "one_level":
        codes[:] = 0
    provenance.update(group_field=key, group_order=arms, columns=fields, row_ids=ids, perturbation=case)
    forms = [_matrix(x, ids, "feature", fields, case == "transpose")]
    if key:
        p["group_label"] = "absent" if case == "bad_group_field" else key
        # Preserve group encounter order in metadata, deliberately scramble within groups.
        order = np.concatenate([np.where(codes == j)[0][::-1] for j in range(len(arms))] +
                               [np.where(np.isnan(codes))[0]])
        assert sorted(order) == list(range(len(ids)))
        forms.append(_matrix(codes[order, None], [ids[j] for j in order], "field", [key],
                             case in ("transpose", "reordered")))
    return forms, p, x, codes, provenance


def _reference(name, samples, p):
    from scipy import stats

    a = samples[0]
    alt = p.get("alternative", "two-sided")
    if name == "ttest_one_sample":
        return "scipy.stats.ttest_1samp", stats.ttest_1samp(a, p["popmean"], alternative=alt)
    if name == "ttest_paired":
        return "scipy.stats.ttest_1samp on differences", stats.ttest_1samp(a-samples[1], 0, alternative=alt)
    if name == "sign_test":
        delta = a-samples[1]
        high, low = int(sum(delta > 0)), int(sum(delta < 0))
        return "scipy.stats.binomtest", [high, low, stats.binomtest(high, high+low, alternative=alt).pvalue]
    if name == "var_test":
        b = samples[1]
        m, n = len(a)-1, len(b)-1
        ratio = np.var(a, ddof=1)/np.var(b, ddof=1)
        t = (1-p["conf_level"])/2
        prob = 2*min(stats.f.cdf(1/ratio, n, m), stats.f.cdf(ratio, m, n))
        return "scipy.stats.f with reciprocal distribution", [
            ratio, m, n, prob, ratio*stats.f.ppf(t, n, m), ratio*stats.f.ppf(1-t, n, m)]
    if name in EFFECTS:
        b = samples[1]
        if name == "cohens_d":
            from statsmodels.stats.meta_analysis import effectsize_smd

            g, _ = effectsize_smd(a.mean(), a.std(ddof=1), len(a), b.mean(), b.std(ddof=1), len(b))
            d = stats.ttest_ind(a, b, equal_var=True).statistic*np.sqrt(1/len(a) + 1/len(b))
            return "statsmodels.effectsize_smd and scipy.stats.ttest_ind", [d, g]
        if name == "cliffs_delta":
            u = stats.mannwhitneyu(a, b).statistic
            return "scipy.stats.mannwhitneyu, 2U/(n*m)-1", [2*u/(len(a)*len(b))-1]
        from statsmodels.stats.nonparametric import rank_compare_2indep

        return "statsmodels.rank_compare_2indep", [2*rank_compare_2indep(a, b).prob1-1]
    if name == "anova":
        from statsmodels.stats.oneway import anova_oneway

        result = anova_oneway(samples, use_var="equal")
        return "statsmodels.stats.oneway.anova_oneway(equal)", [result.statistic, result.pvalue]
    method = dict(welch_anova="f_oneway", fligner_kruskal="fligner", friedman="friedmanchisquare",
                  brunner_munzel="brunnermunzel", cramer_von_mises="cramervonmises_2samp",
                  mann_whitney="mannwhitneyu", mood_median="mood").get(name, name)
    kw = {k: p[k] for k in ("alternative", "center") if k in p}
    if name == "welch_anova":
        kw["equal_var"] = False
    result = getattr(stats, method)(*samples, **kw)
    values = [result.statistic, result.pvalue]
    if name == "mood_median":
        values.extend(map(len, samples))
    return "scipy.stats." + method, values


def _expected(name, x, codes, provenance, p):
    labels = provenance["columns"]
    levels = provenance["group_order"]
    k = len(levels)
    masks = [codes == i for i in range(k or 1)]
    rows, samples = [], []
    for col in x.T:
        groups = [col[m] for m in masks]
        if name in PAIRED:
            keep = np.isfinite(groups).all(axis=0)
            groups = [v[keep] for v in groups]
        else:
            groups = [v[np.isfinite(v)] for v in groups]
        method, row = _reference(name, groups, p)
        rows.append(list(map(float, row)))
        samples.append([v.tolist() for v in groups])
    assert np.isfinite(rows).all()
    info = dict(missing_code=None)
    log = dict(n_features=len(labels))
    if name in SINGLE:
        if name in ("shapiro", "normaltest"):
            log.update(n_samples=len(x))
            if np.isnan(x).any():
                log["n_used"] = [len(row[0]) for row in samples]
        if name != "shapiro":
            log["method"] = name
        if name == "ttest_one_sample":
            log.update(method="one_sample_t_test", popmean=p["popmean"])
    elif name in EFFECTS:
        log.update(n_groups=2)
        if name == "cohens_d":
            log.update(group0=0, group1=1)
    elif name in ("var_test", "mood_median"):
        log = dict(method=name, groups=[0, 1], features=labels)
        if name == "var_test":
            log.update(conf_level=p["conf_level"])
        else:
            log.update(n_features=len(labels))
    else:
        if name != "mann_whitney":
            log.update(n_groups=k, method="paired_t_test" if name == "ttest_paired" else name)
        if name not in ("welch_anova", "cramer_von_mises"):
            log.update(groups=list(range(k)))
    fields = FIELDS[name].split()
    axes = {dim: {v: i for i, v in enumerate(keys)} for dim, keys in
            [("feature", labels), ("statistic", fields)]}
    return method, samples, dict(form=dict(data=rows, dims=["feature", "statistic"], labels=axes, info=info,
                                           axis_info={}, dtype="float32"), log=log)


@pytest.mark.skipif(not os.getenv("OPERONSI_PUBLIC_INPUTS"), reason="Requires pinned public R tables")
@pytest.mark.parametrize("name,case", [(name, case) for name in FIELDS for case in _cases(name)])
def test_classical_tables(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    step.name = name
    forms, p, x, codes, provenance = _table(name, case)
    before = list(map(_snapshot, forms))
    directory = (SEED / proof["source"]).parent
    proof.update(case=case, test_sha256=_sha(Path(__file__)), provenance=provenance, inputs=before,
                 parameters=p, environment=isolated_runtime, versions={
                     k: version(k) for k in ("numpy", "scipy", "statsmodels")},
                 helper_sha256={k: _sha(directory / (k + ".py")) for k in ("_matrix_common", "_ext_common")},
                 tolerance=dict(absolute=ATOL, relative=RTOL, nonzero_reference_probability_must_survive=True),
                 metric="absolute error <= atol + rtol * abs(reference), exact axes, metadata, log and input integrity",
                 limitations="Source only. Available observations per feature, complete blocks for paired comparisons. "
                             "Fixed group order. No inference of pairing from raw IDs or test of model assumptions. "
                             "Data derived from the named files with recorded perturbations. No protocol acceptance.")
    ctx = _Context(**deepcopy(p))
    if case not in REJECT:
        method, samples, expected = _expected(name, x, codes, provenance, p)
        proof.update(expected=expected, reference=method, compared_samples=samples)
    else:
        proof.update(expected="StepError before output", reference="precondition")
    try:
        step.run(ctx, forms)
    except StepError as exc:
        assert not ctx and str(exc)
        proof.update(observed=dict(exception="StepError", reason=str(exc)),
                     conclusion="rejected" if case in REJECT else "unexpected_rejection")
    else:
        assert list(ctx) == ["observed"]
        actual = dict(form=_snapshot(ctx["observed"]), log=step.export(ctx))
        proof.update(observed=actual)
        if case in REJECT:
            proof.update(conclusion="unexpected_acceptance")
        elif dict(actual, form=dict(actual["form"], data=expected["form"]["data"])) != expected:
            proof.update(conclusion="metadata_difference")
        else:
            a = np.asarray(actual["form"]["data"], dtype=float)
            b = np.asarray(expected["form"]["data"], dtype=float)
            assert a.shape == b.shape
            d = np.abs(a-b)
            ok = np.all(d <= ATOL + RTOL*np.abs(b))
            for j, label in enumerate(FIELDS[name].split()):
                if label in ("P", "p_value"):
                    ok &= np.all((a[:, j] > 0) == (b[:, j] > 0))
            proof.update(errors=np.where(np.isfinite(d), d, None).tolist(),
                         deviation=float(d.max()) if np.isfinite(d).all() else None,
                         conclusion="matched" if ok else "difference")
    assert list(map(_snapshot, forms)) == before and ctx.step_params == p and not ctx.metadata
    if name == "mood_median" and case not in REJECT:
        _check_mood(proof, record_property)
    record_property("source_classical", json.dumps(proof, allow_nan=False, ensure_ascii=False))
    assert proof["conclusion"] == ("rejected" if case in REJECT else "matched")


def _mood_randomization(a, b, tail):
    from itertools import combinations
    from math import comb, fsum
    from scipy.stats import norm

    pooled = [*a, *b]
    ranks = sorted(pooled)
    mid = (len(pooled)+1)/2
    scores = [fsum((i-mid)**2 for i, v in enumerate(ranks, 1) if v == x) / ranks.count(x) for x in pooled]
    n = comb(len(scores), len(a))
    totals = np.fromiter(map(sum, combinations(scores, len(a))), float, count=n)
    z = (sum(scores[:len(a)]) - totals.mean())/totals.std()
    p = {"less": norm.cdf(z), "greater": norm.sf(z), "two-sided": 2*norm.sf(abs(z))}[tail]
    return dict(scores=scores, assignments=n, null_mean=float(totals.mean()), null_variance=float(totals.var()),
                z=float(z), normal_tail=float(p))


def _r_mood(samples, params):
    import subprocess

    runtime = Path(os.environ["OPERONSI_CLASSICAL_R"])
    a, b = samples
    code = """
    x <- scan(file="stdin", quiet=TRUE)
    m <- x[1L]
    r <- stats::mood.test(x[2L:(m+1L)], x[(m+2L):length(x)], alternative=commandArgs(TRUE)[1L])
    cat(as.character(getRversion()), as.character(packageVersion("stats")), sprintf("%.17g", r$statistic),
        sprintf("%.17g", r$p.value))
    """
    env = dict(os.environ)
    if env.get("OPERONSI_R_LIBS"):
        env["LD_LIBRARY_PATH"] = env["OPERONSI_R_LIBS"]
    cmd = [str(runtime), "--vanilla", "--slave", "-e", code, "--args", params["alternative"].replace("-", ".")]
    result = subprocess.run(cmd, env=env, check=True, input=" ".join(map(str, [len(a), *a, *b]))+"\n",
                            text=True, capture_output=True, timeout=30)
    r, stats, z, p = result.stdout.split()
    return dict(implementation="stats::mood.test", R=r, stats=stats, runtime_sha256=_sha(runtime),
                expression=code, stderr=result.stderr), [float(z), float(p)]


def _check_mood(proof, record_property):
    samples, = proof["compared_samples"]
    computed = _mood_randomization(*samples, proof["parameters"]["alternative"])
    check = [computed["z"], computed["normal_tail"]]
    np.testing.assert_allclose(proof["expected"]["form"]["data"][0][:2], check, rtol=3e-13, atol=3e-14)
    proof["enumeration"] = computed
    if not os.getenv("OPERONSI_CLASSICAL_R"):
        proof["r_comparison"] = "not run"
        return
    reference, target = _r_mood(samples, proof["parameters"])
    measured = proof["observed"]["form"]["data"][0][:2]
    delta = np.abs(np.subtract(measured, target))
    matched = np.all(delta <= ATOL + RTOL*np.abs(target))
    if not matched:
        assert len(set(samples[0]+samples[1])) < sum(map(len, samples))
        assert abs(target[0] - computed["z"]) > ATOL + RTOL*abs(target[0])
    comparison = dict(proof, reference=reference, expected=target, errors=delta.tolist(),
                      deviation=float(delta.max()), conclusion="matched" if matched else "discrepancy",
                      issue=None if matched else "R tied-rank null variance differs from enumerated allocation variance",
                      compared_columns=["Z", "p_value"])
    record_property("source_mood_r", json.dumps(comparison, allow_nan=False, ensure_ascii=False))
