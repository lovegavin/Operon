"""Historical group comparisons, separate from the identity evidence in docs/protocol/operator.md."""

from copy import deepcopy
from fractions import Fraction
from importlib.metadata import version
from itertools import combinations
import json
import math
from pathlib import Path
from statistics import mean

import numpy as np
import pytest

from group_reference import FIXTURE, SCRIPT, SIZES, aligned, inputs
from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _indexed, _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


ETA, PERM = "eta_squared", "permutation_test"
DUNN, CONOVER, NEMENYI = "dunn_test", "conover_test", "nemenyi_test"
TUKEY, HSD, SNK = "tukey_test", "tukey_hsd", "snk_test"
GH, SCHEFFE, TAMHANE = "games_howell", "scheffe_test", "tamhane_t2"
METHODS = (ETA, PERM, DUNN, CONOVER, NEMENYI, TUKEY, HSD, SNK, GH, SCHEFFE, TAMHANE)
COLUMNS = {
    ETA: "eta2", PERM: "D P", DUNN: "z P P_adj mean_rank_a mean_rank_b n_a n_b",
    CONOVER: "rank_diff statistic p mean_rank_a mean_rank_b n_a n_b",
    NEMENYI: "rank_diff p z mean_rank_a mean_rank_b n_a n_b",
    HSD: "diff P CI_low CI_high reject", SCHEFFE: "diff p ci_low ci_high mean_a mean_b n_a n_b",
    GH: "diff q df p mean_a mean_b n_a n_b", TUKEY: "diff q df p mean_a mean_b n_a n_b",
    SNK: "diff q span p mean_a mean_b n_a n_b", TAMHANE: "diff t df p mean_a mean_b n_a n_b",
}
REFERENCE = {
    ETA: "statsmodels OLS R-squared on categorical indicators",
    PERM: "scipy.stats.permutation_test and independent enumeration or seeded sampling of mean contrasts",
    DUNN: "scikit_posthocs.posthoc_dunn plus average ranks and rank sample variance",
    CONOVER: "scikit_posthocs.posthoc_conover, signed OLS contrasts on ranks, statsmodels multipletests",
    NEMENYI: "scikit_posthocs.posthoc_nemenyi with dist=tukey and average ranks",
    TUKEY: "scipy.stats.tukey_hsd and scikit_posthocs.posthoc_tukey with OLS contrast statistics",
    HSD: "statsmodels pairwise_tukeyhsd numeric attributes, checked against scipy.stats.tukey_hsd",
    SNK: "OLS contrasts with range of ordered means, two-group t and full-span scipy.stats.tukey_hsd checks",
    GH: "scipy.stats.tukey_hsd(equal_var=False) and ttest_ind(equal_var=False)",
    SCHEFFE: "scikit_posthocs.posthoc_scheffe and simultaneous OLS contrast intervals",
    TAMHANE: "scipy.stats.ttest_ind and statsmodels Sidak over all pairs. Separately compare posthoc_tamhane.",
}
ERRORS = {"wrong_data_axis": "expected dims", "wrong_meta_axis": "metadata: dim",
          "missing_field": "not found", "disjoint": "shared samples", "too_few": "shared samples",
          "one_group": "need at least two groups", "singleton": "fewer than two", "three_groups": "exactly two"}
EXTRA = {
    PERM: ["less", "greater", "seed_7", "seed_41", "three_groups"],
    DUNN: ["none", "bonferroni", "fdr"],
    CONOVER: ["none", "bonferroni", "fdr", "BH", "BY", "less", "greater", "less_reverse", "greater_reverse"],
    HSD: ["alpha", "edge"], SCHEFFE: ["alpha"],
}
COMMON = ["transposed", "permuted", "renamed", "subset", "relabelled"]
CASES = [(name, case) for name in METHODS for case in (
    *(["two"] if name == PERM else SIZES), *COMMON, *EXTRA.get(name, []), *list(ERRORS)[:-1])]
TOL = dict(absolute=3e-6, relative=1e-7, near_zero=1e-8, exact=0)
CONTROL = json.loads(FIXTURE.read_bytes())


def _forms(name, case):
    key = "two" if name == PERM and case != "three_groups" else case if case in SIZES else "balanced"
    if case in ("less", "greater", "less_reverse", "greater_reverse") and name == CONOVER:
        key = "ordered"
    values = inputs(key)
    rows = [(g, v) for g, block in enumerate(values) for v in block]
    ids = ["001", "1", "s,3", "甲"] + [f"id{i:02d}" for i in range(4, len(rows))]
    data = [v for _, v in rows]
    codes = [(47, -9, 21, 3)[g] for g, _ in rows]
    order = list(range(len(rows)))
    if case == "permuted":
        order = order[::2] + order[1::2]
    if case == "relabelled" or case.endswith("_reverse"):
        order.reverse()
    if case == "one_group":
        codes = [11]*len(codes)
    if case == "singleton":
        codes = [11]*(len(codes)-1)+[27]
    if case == "too_few":
        order = order[:3]
    meta_ids = [ids[i] if case != "disjoint" else "other"+ids[i] for i in order]
    labels = [codes[i] for i in order]
    if case == "subset":
        ids.append("data only")
        data.append([4096, -4096])
        meta_ids.append("meta only")
        labels.append(92)
    feature = "variable" if case == "renamed" else "feature"
    features = ["001", "1"] if case != "renamed" else ["甲,乙", "结果"]
    table = _matrix(data, ids, feature, features, case in ("transposed", "permuted"))
    meta = _matrix([[-5, v] for v in labels], meta_ids, "field", ["unused", "group"], case == "transposed")
    params = dict(group_label="group", output="result")
    if case == "renamed":
        params["feature_dim"] = feature
    if case == "wrong_data_axis":
        params["sample_dim"] = "absent"
    if case == "wrong_meta_axis":
        params["group_dim"] = "absent"
    if case == "missing_field":
        params["group_label"] = "absent"
    if case == "alpha":
        params["alpha"] = 0.1
    if case == "edge":
        params["alpha"] = 0.10322
    if case in ("none", "bonferroni", "BH", "BY", "fdr"):
        params["method"] = case
    if case.startswith(("less", "greater")):
        params["alternative"] = case.split("_")[0]
        if name == CONOVER:
            params["method"] = "none"
    if case.startswith("seed_"):
        params.update(random_state=int(case[5:]), n_perm=23)
    return [table, meta], params, key, features


def _aligned(forms, key):
    table, meta = forms
    data = table.data if table.dims[0] == "sample" else table.data.T
    labels = meta.data if meta.dims[0] == "sample" else meta.data.T
    ids = sorted(table.labels["sample"], key=table.labels["sample"].get)
    others = sorted(meta.labels["sample"], key=meta.labels["sample"].get)
    groups = dict(zip(others, labels[:, 1].astype(int).tolist(), strict=True))
    common = [k for k in ids if k in groups]
    levels = list(dict.fromkeys(groups[k] for k in others if k in common))
    members = [[k for k in common if groups[k] == g] for g in levels]
    order = [(47, -9, 21, 3).index(g) for g in levels]
    assert len(common) == sum(SIZES[key]) and sorted(order) == list(range(len(levels)))
    values = []
    for j, control in enumerate(CONTROL["cases"][key]):
        lookup = {k: float(data[table.labels["sample"][k], j]) for k in common}
        replacement = mean(v for v in lookup.values() if math.isfinite(v))
        blocks = [[lookup[k] if math.isfinite(lookup[k]) else replacement for k in group] for group in members]
        assert blocks == [control["inputs"][i] for i in order]
        values.append(blocks)
    return values, dict(group_codes=levels, sample_ids=members, control_order=order)


def _permutation(blocks, params):
    from scipy.stats import permutation_test

    a, b = blocks
    alt = params.get("alternative", "two-sided")
    count, seed = params.get("n_perm", 1000), params.get("random_state", 0)
    direct = permutation_test((a, b), lambda x, y: np.mean(x)-np.mean(y), vectorized=False,
                              alternative=alt, n_resamples=count, random_state=seed)
    values = [Fraction(str(v)) for v in a + b]
    n, k = len(values), len(a)

    def delta(indices):
        left = sum(values[i] for i in indices)
        return left/k - (sum(values)-left)/(n-k)

    exact = count >= math.comb(n, k)
    rng = np.random.RandomState(seed)
    samples = combinations(range(n), k) if exact else (rng.permutation(n)[:k] for _ in range(count))
    observed = delta(range(k))
    null = [delta(indices) for indices in samples]
    add = int(not exact)
    lo = (sum(v <= observed for v in null)+add)/(len(null)+add)
    hi = (sum(v >= observed for v in null)+add)/(len(null)+add)
    prob = {"less": lo, "greater": hi, "two-sided": min(1, 2*min(lo, hi))}[alt]
    assert math.isclose(direct.statistic, float(observed), abs_tol=1e-14)
    assert math.isclose(direct.pvalue, prob, abs_tol=1e-14)
    assert np.allclose(sorted(direct.null_distribution), sorted(map(float, null)), rtol=0, atol=1e-14)
    return [[float(observed), prob]], dict(seed=seed, resamples=len(null), exact=exact, alternative=alt)


def _adjust(raw, method):
    from statsmodels.stats.multitest import multipletests

    if method == "none":
        return list(raw)
    key = {"fdr": "fdr_bh", "BH": "fdr_bh", "BY": "fdr_by"}.get(method, method)
    return multipletests(raw, method=key)[1].tolist()


def _fit(blocks, ranks=False):
    from scipy.stats import rankdata
    from statsmodels.regression.linear_model import OLS

    y = np.concatenate(blocks)
    if ranks:
        y = rankdata(y, method="average")
    design = np.repeat(np.eye(len(blocks)), list(map(len, blocks)), axis=0)
    return OLS(y, design, hasconst=True).fit()


def _contrast(fit, a, b):
    delta = np.zeros(len(fit.params))
    delta[a], delta[b] = 1, -1
    result = fit.t_test(delta)
    return result.effect.item(), result.sd.item(), result.tvalue.item()


def _ranks(name, blocks, params, pairs, controls):
    from scipy.stats import norm, t

    fit = _fit(blocks, ranks=True)
    n = sum(map(len, blocks))
    rows, probs = [], []
    alt = params.get("alternative", "two.sided")
    for a, b in pairs:
        diff, _, stat = _contrast(fit, a, b)
        na, nb = len(blocks[a]), len(blocks[b])
        rest = [*fit.params[[a, b]], na, nb]
        if name == CONOVER:
            assert abs(2*t.sf(abs(stat), fit.df_resid) - controls(a, b, "conover")) <= 5e-12
            prob = {"less": t.cdf(stat, fit.df_resid), "greater": t.sf(stat, fit.df_resid),
                    "two.sided": controls(a, b, "conover")}[alt]
            rows.append([diff, stat, None, *rest])
        elif name == DUNN:
            z = diff / math.sqrt(np.var(fit.model.endog, ddof=1)*(1/na+1/nb))
            prob = controls(a, b, "dunn")
            assert abs(2*norm.sf(abs(z))-prob) <= 5e-12
            rows.append([z, prob, None, *rest])
        else:
            z = diff / math.sqrt(n*(n+1)/12*(1/na+1/nb))
            rows.append([diff, controls(a, b, "nemenyi"), z, *rest])
            continue
        probs.append(prob)
    if probs:
        for row, p in zip(rows, _adjust(probs, params.get("method", "holm")), strict=True):
            row[2] = p
    return rows, dict(alternative=alt)

def _means(name, blocks, params, pairs, controls):
    from scipy import stats
    from statsmodels.stats.multicomp import pairwise_tukeyhsd

    fit = _fit(blocks)
    k, alpha = len(blocks), params.get("alpha", 0.05)
    order = sorted(range(k), key=lambda i: (-mean(blocks[i]), i))
    if name in (TUKEY, HSD, SNK, GH):
        direct = stats.tukey_hsd(*blocks, equal_var=name != GH)
    if name == HSD:
        group = np.repeat(range(k), list(map(len, blocks)))
        numeric = pairwise_tukeyhsd(np.concatenate(blocks), group, alpha=alpha)
        assert list(combinations(numeric.groupsunique, 2)) == pairs
    rows, info = [], {}
    for i, (a, b) in enumerate(pairs):
        x, y = blocks[a], blocks[b]
        diff, se, stat = _contrast(fit, a, b)
        rest = [mean(x), mean(y), len(x), len(y)]
        if name == HSD:
            assert abs(numeric.meandiffs[i]+direct.statistic[a, b]) <= 1e-12
            assert abs(numeric.pvalues[i]-direct.pvalue[a, b]) <= 1e-10
            low, high = numeric.confint[i]
            assert bool(numeric.reject[i]) == (numeric.pvalues[i] < alpha)
            rows.append([numeric.meandiffs[i], numeric.pvalues[i], low, high, int(numeric.reject[i])])
        elif name in (TUKEY, SNK):
            q = abs(stat)*math.sqrt(2)
            assert abs(direct.pvalue[a, b]-controls(a, b, "tukey")) <= 1e-10
            if name == TUKEY:
                rows.append([diff, q, int(fit.df_resid), direct.pvalue[a, b], *rest])
            else:
                span = abs(order.index(a)-order.index(b))+1
                if span == 2:
                    p = 2*stats.t.sf(abs(stat), fit.df_resid)
                elif span == k:
                    p = direct.pvalue[a, b]
                else:
                    p = stats.studentized_range.sf(q, span, fit.df_resid)
                rows.append([diff, q, span, p, *rest])
        elif name == SCHEFFE:
            half = se * math.sqrt((k-1)*stats.f.isf(alpha, k-1, fit.df_resid))
            rows.append([diff, controls(a, b, "scheffe"), diff-half, diff+half, *rest])
        else:
            welch = stats.ttest_ind(x, y, equal_var=False)
            if name == GH:
                rows.append([diff, abs(welch.statistic)*math.sqrt(2), welch.df, direct.pvalue[a, b], *rest])
            else:
                # Distinguish the two exponents when there are two or four groups.
                p = _adjust([welch.pvalue]*len(pairs), "sidak")[0]
                external = controls(a, b, "tamhane")
                assert abs(_adjust([welch.pvalue]*k, "sidak")[0]-external) <= 1e-12
                info.setdefault("sidak", []).append(dict(groups=k, pairs=len(pairs), raw=float(welch.pvalue),
                                                         by_groups=external, by_pairs=p))
                rows.append([diff, abs(welch.statistic), welch.df, p, *rest])
    return rows, info


def _reference(name, key, params, features, values, mapping, *, controls_by_feature=None):
    order = mapping["control_order"]
    k = len(order)
    pairs = list(combinations(range(k), 2))
    if name in (CONOVER, TUKEY, SNK, GH, TAMHANE):
        pairs.sort(key=lambda pair: pair[::-1])
    names, rows, details = [], [], []
    if controls_by_feature is None:
        controls_by_feature = CONTROL["cases"][key]
    for feature, blocks, source in zip(features, values, controls_by_feature, strict=True):
        def controls(a, b, method):
            index = source["pairs"].index(sorted((order[a], order[b])))
            return source["probabilities"][method][index]

        if name == ETA:
            result, extra = [[_fit(blocks).rsquared]], {}
        elif name == PERM:
            result, extra = _permutation(blocks, params)
        elif name in (DUNN, NEMENYI, CONOVER):
            result, extra = _ranks(name, blocks, params, pairs, controls)
        else:
            result, extra = _means(name, blocks, params, pairs, controls)
        rows.extend([[float(x) for x in row] for row in result])
        details.append(extra)
        names.extend([feature] if name in (ETA, PERM) else [f"{feature}: {a} vs {b}" for a, b in pairs])

    method = params.get("method", "holm")
    alpha = params.get("alpha", 0.05)
    props = {DUNN: dict(method=method), NEMENYI: dict(method="Nemenyi", distribution="tukey"),
             CONOVER: dict(method="Conover", adjustment=method, alternative=params.get("alternative", "two.sided")),
             GH: dict(method="Games-Howell", distribution="studentized_range"),
             SCHEFFE: dict(method="Scheffe", alpha=alpha),
             SNK: dict(method="Student-Newman-Keuls", distribution="studentized_range", adjustment="step-down"),
             TUKEY: dict(method="Tukey HSD", distribution="studentized_range", adjustment="single-step"),
             TAMHANE: dict(method="Tamhane T2", welch=True, adjustment="Sidak", n_comparisons=len(pairs))}
    log = dict(n_features=len(features), n_groups=k)
    if name == PERM:
        log.update(groups=list(range(k)), method=PERM)
    if name not in (ETA, PERM):
        log["n_comparisons"] = len(pairs) if name == TAMHANE else len(rows)
    if name in (HSD, SCHEFFE):
        log["alpha"] = alpha
    if name == DUNN:
        log["method"] = method
    if name == CONOVER:
        log["adjustment"] = method
    axis = params.get("feature_dim", "feature") if name in (ETA, PERM) else "comparison"
    form = dict(data=rows, dims=[axis, "statistic"], dtype="float64" if name == HSD else "float32",
                info=dict(missing_code=None, **props.get(name, {})),
                axis_info={}, labels={axis: _indexed(names), "statistic": _indexed(COLUMNS[name].split())})
    return dict(form=form, log=log), details


def _compare(name, expected, actual):
    assert expected["log"] == actual["log"]
    f, g = expected["form"], actual["form"]
    for key in ("dims", "labels", "axis_info", "info", "dtype"):
        assert f[key] == g[key]
    errors = []
    for i, (row, observed) in enumerate(zip(f["data"], g["data"], strict=True)):
        for column, x, y in zip(COLUMNS[name].split(), row, observed, strict=True):
            assert math.isfinite(x) and math.isfinite(y)
            exact = column in ("n_a", "n_b", "span", "reject") or (column == "df" and name == TUKEY)
            ab = abs(x-y)
            rel = ab/abs(x) if x else None
            limit = TOL["exact" if exact else "absolute"]
            ok = ab <= limit and (abs(x) <= TOL["near_zero"] or rel <= TOL["relative"])
            errors.append(dict(row=i, column=column, expected=x, observed=y, absolute=ab, relative=rel,
                               limit=limit, within=ok))
    return errors


@pytest.mark.parametrize("name,case", CASES)
def test_archived_group_contrasts(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    forms, params, key, features = _forms(name, case)
    before = list(map(_snapshot, forms))
    ctx = _Context(**deepcopy(params))
    helpers = ["_matrix_common.py", "_ext_common.py"]
    if name in (SNK, TUKEY, TAMHANE):
        helpers.append("_posthoc57_common.py")
    proof.update(inputs=before, parameters=params, case=case, key=key, test_sha256=_sha(Path(__file__)),
                 reference=REFERENCE[name], reference_versions=CONTROL["versions"], reference_script=_sha(SCRIPT),
                 fixture=_sha(FIXTURE), environment=isolated_runtime, tolerance=TOL,
                 versions={n: version(n) for n in ("numpy", "scipy", "statsmodels", "pandas")},
                 helper_sha256={h: _sha(SEED / "src/task/step/steps" / h) for h in helpers},
                 metric="Exact identifiers, metadata, logs, counts and decisions. Absolute and relative cell error.",
                 provenance="Synthetic tables. Group codes follow first appearance in the metadata table.",
                 limitations="Source-only finite controls. Missing feature values use the supplied column mean. "
                             "No claim about study suitability, population validity or all step-down decisions.")
    errors = []
    if case in ERRORS:
        with pytest.raises(StepError, match=ERRORS[case]) as exc:
            step.run(ctx, forms)
        assert not ctx
        expected, actual, outcome = "reject", str(exc.value), "rejected"
    else:
        values, mapping = _aligned(forms, key)
        expected, details = _reference(name, key, params, features, values, mapping)
        proof.update(mapping=mapping, reference_details=details)
        step.run(ctx, forms)
        assert list(ctx) == ["result"]
        actual = dict(form=_snapshot(ctx["result"]), log=step.export(ctx))
        errors = _compare(name, expected, actual)
        outcome = "pass" if all(e["within"] for e in errors) else "discrepancy"
        if name == HSD:
            assert all(e["observed"] == e["expected"] for e in errors)
            proof["rounded_decision_conflicts"] = [
                i for i, row in enumerate(actual["form"]["data"]) if (row[1] < actual["log"]["alpha"]) != bool(row[4])]
        if name == PERM and case.startswith("seed_"):
            again, _ = _source(name)
            ctx2 = _Context(**deepcopy(params))
            again.run(ctx2, forms)
            repeated = dict(form=_snapshot(ctx2["result"]), log=again.export(ctx2))
            assert repeated == actual
            proof.update(repeated=repeated)
    assert before == list(map(_snapshot, forms)) and params == ctx.step_params
    proof.update(expected=expected, observed=actual, errors=errors, conclusion=outcome)
    record_property("source_groups", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
    if name == HSD and case not in ERRORS:
        assert not proof["rounded_decision_conflicts"]
    if case in ERRORS:
        assert outcome == "rejected"
    else:
        assert outcome == "pass", [e for e in errors if not e["within"]]


def test_group_reference_inputs(record_property):
    assert CONTROL["source"] == _sha(SCRIPT)
    assert CONTROL["cases"].keys() == SIZES.keys()
    for key in SIZES:
        assert [r["inputs"] for r in CONTROL["cases"][key]] == aligned(key)
    record_property("group_controls", json.dumps(dict(
        cases=len(SIZES), fixture=_sha(FIXTURE), source=CONTROL["source"], versions=CONTROL["versions"])))


@pytest.mark.parametrize("name", METHODS)
def test_unpaired_rows_cannot_change_imputation(name, isolated_runtime, record_property):
    """Isolate the imputation order. This compares source runs, not independent methods."""
    forms, params, _, features = _forms(name, "two" if name == PERM else "missing")
    table, meta = forms
    if name == PERM:
        table.data[0, 0] = np.nan
    ids = sorted(table.labels["sample"], key=table.labels["sample"].get)
    assert set(ids) == set(meta.labels["sample"])
    where, = np.flatnonzero(np.isnan(table.data[:, 0]))
    _, proof = _source(name)

    def measured(data, keys):
        source = [_matrix(data, keys, "feature", features, False), deepcopy(meta)]
        before = list(map(_snapshot, source))
        step, _ = _source(name)
        ctx = _Context(**params)
        step.run(ctx, source)
        assert before == list(map(_snapshot, source)) and ctx.step_params == params
        assert list(ctx) == ["result"]
        return dict(form=_snapshot(ctx["result"]), log=step.export(ctx))

    baseline = measured(table.data, ids)
    trials = []
    for value in (-32, 64):
        extended = np.vstack([table.data, [value, 0]])
        actual = measured(extended, [*ids, "outside"])
        filled = table.data.copy()
        fill = mean(float(x) for x in table.data[:, 0] if math.isfinite(x))
        filled[where, 0] = fill
        explicit = measured(filled, ids)
        assert actual == explicit
        f, g = baseline["form"], actual["form"]
        for k in ("dims", "labels", "info", "axis_info", "dtype"):
            assert f[k] == g[k]
        assert baseline["log"] == actual["log"]
        a, b = np.array(f["data"]), np.array(g["data"])
        mid = len(a)//2
        assert len(a) == 2*mid and np.array_equal(a[mid:], b[mid:])
        changed = np.argwhere(a != b).tolist()
        assert not changed
        trials.append(dict(unpaired=[value, 0], fill=fill, observed=actual, explicit_fill=explicit,
                           changed=changed, maximum_change=float(np.max(abs(a-b)))))
    assert trials[0]["observed"] == trials[1]["observed"] == baseline
    proof.update(case="unpaired_imputation", inputs=list(map(_snapshot, forms)), parameters=params,
                 environment=isolated_runtime, baseline=baseline, trials=trials, missing_id=ids[where],
                 unpaired_id="outside", test_sha256=_sha(Path(__file__)),
                 helper_sha256=_sha(SEED / "src/task/step/steps/_matrix_common.py"),
                 conclusion="invariant", independent_comparison=False,
                 limitations="Sensitivity probe with a missing value. The second feature is the unchanged control.")
    record_property("group_sensitivity", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))


@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("fault", ["missing_group", "empty_feature"])
def test_invalid_aligned_groups(name, fault, isolated_runtime, record_property):
    forms, params, _, _ = _forms(name, "two" if name == PERM else "balanced")
    if fault == "missing_group":
        forms[1].data[1, 1] = np.nan
        reason = "group label"
    else:
        forms[0].data[:, 0] = np.nan
        reason = "each aligned feature"
    before = list(map(_snapshot, forms))
    step, proof = _source(name)
    ctx = _Context(**params)
    with pytest.raises(StepError, match=reason) as error:
        step.run(ctx, forms)
    assert not ctx and list(map(_snapshot, forms)) == before
    proof.update(case=fault, inputs=before, parameters=params, environment=isolated_runtime,
                 test_sha256=_sha(Path(__file__)), expected=reason, observed=str(error.value),
                 helper_sha256=_sha(SEED / "src/task/step/steps/_matrix_common.py"), conclusion="rejected")
    record_property("source_groups", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
