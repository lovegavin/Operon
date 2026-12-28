"""Independent checks of historical source only. See docs/protocol/operator.md for library evidence."""

from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


CURVE, SLOPE, HL = "calibration_curve", "calibration_slope", "hosmer_lemeshow"
BLAND, DEMING = "bland_altman", "deming_regression"
METHODS = (CURVE, SLOPE, HL, BLAND, DEMING)
HELPERS = {
    CURVE: ("_stats21_common",),
    SLOPE: ("_clinical22_common", "_stats21_common", "_ext_common"),
    HL: ("_stats21_common", "_ext_common"),
    BLAND: ("_ext_common",),
    DEMING: ("_stats20_common", "_method33_common", "_agreement32_common", "_stats21_common", "_ext_common"),
}
X, Y = "001", "1"
FORM_ATOL, LOG_ATOL = 5e-6, 2e-10
CASES = ("ordered", "transpose", "reverse", "missing", "ties", "invalid", "absent", "short")
EXTRA = ((CURVE, "bounds"), (CURVE, "constant"), (SLOPE, "constant"), (HL, "two_groups"),
         (HL, "empty_bins"), (HL, "zero_expected"), (HL, "constant"), (BLAND, "same"),
         (DEMING, "constant"), (DEMING, "negative"))


def _fixture(name, case):
    params = {"output": "checked"}
    i = np.arange(32)
    x = ((11 * i % 32) * 2 + 1) / 64
    y = ((i * 13 + 5) % 31 < 4 + 20 * x).astype(float)
    if case in ("ties", "empty_bins"):
        x = np.repeat([.125, .375, .625, .875], 8)
    elif case == "bounds":
        x[x.argmin()], x[x.argmax()] = 0., 1.
    elif case == "zero_expected":
        x[x <= .25] = 0.
    if name in (DEMING, BLAND):
        y = (1.6 if case != "negative" else -1.6) * x + ((i * 3 % 7) - 2) / 20
        params.update(method_a=X, method_b=Y if case != "same" else X)
        if name == DEMING:
            params["error_ratio"] = 0 if case == "invalid" else 2.25 if case == "transpose" else 1.
        else:
            params["confidence"] = 1. if case == "invalid" else .9 if case == "transpose" else .95
    else:
        if case == "invalid":
            x[1] = 1.1
        if name == CURVE:
            params.update(true_label=Y, prob_label=X, n_bins=4,
                          strategy="quantile" if case in ("ties", "transpose", "missing") else "uniform")
        if name == SLOPE:
            params.update(outcome_label=Y, risk_label=X)
        if name == HL:
            params.update(outcome_label=Y, probability_label=X,
                          groups={"two_groups": 2, "empty_bins": 8}.get(case, 4))
    if case == "constant":
        x[:] = .5
    if case == "missing":
        x[[0, 9]] = np.nan
        y[[9, 13]] = np.nan
    if case == "absent":
        params["feature_dim"] = "absent"
    data = np.column_stack([x, i, y])
    ids = ["001", "1", "s,3", "甲"] + [f"s{j}" for j in i[4:]]
    cols = [X, "旁列", Y]
    if case == "reverse":
        ids, data = ids[::-1], data[::-1]
    if case == "short":
        ids, data = ids[:1], data[:1]
    if case == "transpose":
        cols, data = cols[::-1], data[:, ::-1]
    form = _matrix(data, ids, "feature", cols, case == "transpose")
    a, b = data[:, cols.index(X)], data[:, cols.index(Y)]
    keep = np.isfinite(a) & np.isfinite(b)
    return params, form, a[keep], b[keep], [k for k, flag in zip(ids, keep, strict=True) if flag]


def _reference(name, p, x, y):
    import pandas as pd
    from scipy import stats

    n = len(x)
    info = dict(missing_code=None)
    if name == CURVE:
        strategy, k = p["strategy"], p["n_bins"]
        edges = np.linspace(0, 1, k + 1)
        frame = pd.DataFrame(dict(prob=x, label=y))
        if strategy == "quantile":
            edges[1:-1] = frame.prob.quantile(edges[1:-1]).to_numpy()
        index = pd.cut(frame.prob, edges, labels=False, include_lowest=True)
        bins, values, labels, boundaries = [], [], {}, []
        for j, group in frame.groupby(index):
            a, b = float(edges[j]), float(edges[j+1])
            mean, frac = float(group.prob.mean()), float(group.label.mean())
            labels[f"{a:.6g}-{b:.6g}"] = len(values)
            boundaries.append((a, b))
            values.append([a, b, mean, frac, float(len(group))])
            bins.append(dict(lower=a, upper=b, mean_predicted=mean, observed_fraction=frac, n=len(group)))
        log = dict(strategy=strategy, n_bins=len(bins), n_samples=n, bins=bins)
        info.update(method=name, strategy=strategy, requested_bins=k, n_bins=len(bins), n_samples=n,
                    bin_edges=boundaries)
        labels = dict(bin=labels, metric=dict(bin_lower=0, bin_upper=1, mean_predicted=2, observed_fraction=3, n=4))
        return values, labels, log, info, "pandas.cut/right-closed, DataFrame.groupby, Series.quantile"
    if name == SLOPE:
        from scipy.special import logit
        from statsmodels.genmod.generalized_linear_model import GLM
        from statsmodels.genmod.families import Binomial

        linear = logit(x)
        intercept = GLM(y, np.ones((n, 1)), family=Binomial(), offset=linear).fit()
        fit = GLM(y, np.column_stack((np.ones(n), linear)), family=Binomial()).fit()
        assert intercept.converged and fit.converged and np.linalg.matrix_rank(fit.model.exog) == 2
        metrics = dict(calibration_intercept=intercept.params[0], intercept_se=intercept.bse[0],
                       intercept_z=intercept.tvalues[0], intercept_p=intercept.pvalues[0],
                       calibration_slope=fit.params[1], slope_se=fit.bse[1],
                       slope_z=fit.tvalues[1], slope_p=fit.pvalues[1], n=n, events=int(y.sum()))
        log = {k: metrics[k] for k in ("calibration_intercept", "calibration_slope", "slope_se", "n", "events")}
        method = "statsmodels.GLM Binomial with logit offset and separate two-parameter fit"
    elif name == HL:
        marked = pd.qcut(x, p["groups"], labels=False, duplicates="drop")
        groups = pd.DataFrame(dict(p=x, y=y)).groupby(marked)
        counts = groups.size().to_numpy()
        pos = groups.sum().y.to_numpy()
        pred = groups.sum().p.to_numpy()
        k = len(counts)
        assert k > 2 and np.all((pred > 0) & (pred < counts))
        result = stats.chisquare(np.r_[pos, counts-pos], np.r_[pred, counts-pred], ddof=k+1)
        metrics = dict(statistic=float(result.statistic), df=k-2, p=float(result.pvalue), n_bins=k, n=n)
        log = dict(metrics, groups=p["groups"])
        method = "pandas.qcut populated groups and scipy.stats.chisquare over both classes, df=populated-2"
    elif name == BLAND:
        from statsmodels.stats.weightstats import DescrStatsW

        diff = DescrStatsW(x - y, ddof=1)
        lo, hi = diff.tconfint_mean(alpha=1-p["confidence"])
        metrics = dict(mean_a=float(x.mean()), mean_b=float(y.mean()), mean_diff=diff.mean, sd_diff=diff.std,
                       ci_low=lo, ci_high=hi, loa_low=diff.mean-1.96*diff.std, loa_high=diff.mean+1.96*diff.std, n=n)
        log = dict(metrics, confidence=p["confidence"])
        method = "statsmodels.DescrStatsW.tconfint_mean, sample SD, fixed 1.96 SD limits"
    else:
        from scipy.linalg import svd

        assert name == DEMING
        ratio = p["error_ratio"]
        z = np.column_stack((x, y / np.sqrt(ratio)))
        _, _, vt = svd(z - z.mean(axis=0), full_matrices=False)
        slope = float(np.sqrt(ratio) * vt[0, 1] / vt[0, 0])
        metrics = dict(slope=slope, intercept=float((y - slope*x).mean()), n=n)
        log = dict(metrics, error_ratio=ratio)
        info.update(method="Deming", error_ratio=ratio, ci_method="none", n=n)
        method = "scipy.linalg.svd first axis after scaling second method by inverse error SD ratio"
    labels = dict(statistic={k: i for i, k in enumerate(metrics)}, value={"value": 0})
    return [[float(v)] for v in metrics.values()], labels, log, info, method


def _invalid_fit(case, x, y, result, log):
    from scipy import stats
    from scipy.special import logit

    if case == "constant":
        rank = int(np.linalg.matrix_rank(np.column_stack((np.ones(len(x)), logit(x)))))
        assert rank == 1 and log["calibration_slope"] == log["slope_se"] == 0
        assert result["data"][4:6] == [[0.], [0.]]
        return dict(reason="non_identifiable_slope", control=dict(reference="numpy.linalg.matrix_rank", rank=rank))
    if case == "two_groups":
        assert log["df"] == 0 and log["p"] == 1 and log["n_bins"] == 2
        assert np.isnan(stats.chi2.sf(log["statistic"], 0)) and result["data"][2] == [1.]
        return dict(reason="undefined_tail_given_zero_df", control=dict(reference="scipy.stats.chi2.sf", p=None))
    assert case == "zero_expected" and np.sum(y[x == 0]) > 0 and 0 < log["p"] < 1
    order = np.argsort(x)
    expected = x[order].reshape(4, -1).sum(axis=1)
    observed = y[order].reshape(4, -1).sum(axis=1)
    assert expected[0] == 0 and observed[0] > 0
    with np.errstate(divide="ignore"):
        test = stats.chisquare(np.r_[observed, 8-observed], np.r_[expected, 8-expected], ddof=5)
    assert np.isinf(test.statistic) and np.isfinite(log["statistic"])
    return dict(reason="impossible_events_omitted", control=dict(reference="scipy.stats.chisquare",
                expected=expected.tolist(), observed=observed.tolist(), statistic="infinite"))


def _compare(result, log, target):
    values, labels, expected_log, info, _ = target
    assert result["dtype"] == "float32" and result["dims"] == list(labels) and result["labels"] == labels
    assert not result["axis_info"] and result["info"] == info
    actual = np.asarray(result["data"])
    assert actual.shape == np.shape(values)
    diff = np.abs(actual - values)
    assert np.isfinite(diff).all()
    fields = list(labels.get("statistic", {}))
    for key in ("df", "n_bins", "n", "events"):
        if key in fields:
            assert diff[fields.index(key), 0] == 0
    if "bin" in labels:
        assert (diff[:, -1] == 0).all()
    log_errors = {}

    def visit(a, b, key):
        if isinstance(b, dict):
            assert a.keys() == b.keys()
            for k in b:
                visit(a[k], b[k], key + "." + k)
        elif isinstance(b, list):
            for i, (u, v) in enumerate(zip(a, b, strict=True)):
                visit(u, v, key + "." + str(i))
        elif isinstance(b, (int, str)):
            assert type(a) is type(b) and a == b
        else:
            log_errors[key] = float(abs(a - b))
            assert np.isfinite(log_errors[key])

    visit(log, expected_log, "log")
    return dict(form=diff.tolist(), log=log_errors, max_form=float(diff.max()), max_log=max(log_errors.values()))


@pytest.mark.parametrize(("name", "case"), [(name, case) for name in METHODS for case in CASES] + list(EXTRA))
def test_source_calibration_and_pairs(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    p, form, x, y, ids = _fixture(name, case)
    folder = (SEED / proof["source"]).parent
    proof.update(test_sha256=_sha(Path(__file__)), case=case, parameters=deepcopy(p), input=_snapshot(form),
                 python=isolated_runtime["python"], retained_ids=ids, runtime_sha256=isolated_runtime["asset_sha256"],
                 wheels=isolated_runtime["wheels"], helper_sha256={k: _sha(folder / (k + ".py")) for k in HELPERS[name]},
                 versions={k: version(k) for k in ("scipy", "statsmodels", "numpy", "pandas")},
                 provenance="Deterministic synthetic measurements",
                 limitations="Historical API, selected scalar and table cases only. No protocol credit.")
    ctx = _Context(**p)
    if case in ("zero_expected", "two_groups") or (case == "constant" and name == SLOPE):
        step.run(ctx, [form])
        assert list(ctx) == ["checked"]
        result, log = _snapshot(ctx["checked"]), step.export(ctx)
        proof.update(conclusion="discrepancy", expected="StepError and no output", observed=result,
                     observed_log=log, **_invalid_fit(case, x, y, result, log))
    elif case in ("invalid", "absent", "short", "same") or (case == "constant" and name in (HL, DEMING)):
        with pytest.raises(StepError) as err:
            step.run(ctx, [form])
        assert not ctx
        proof.update(conclusion="rejected", expected="StepError and no output", observed=str(err.value))
    else:
        target = _reference(name, p, x, y)
        step.run(ctx, [form])
        assert list(ctx) == ["checked"]
        result, log = _snapshot(ctx["checked"]), step.export(ctx)
        proof.update(expected=target[0], labels=target[1], reference_log=target[2], expected_info=target[3],
                     reference=target[4], observed=result, observed_log=log, metric="per-field absolute error",
                     tolerance=dict(form=FORM_ATOL, log=LOG_ATOL))
        if case == "empty_bins":
            from scipy.stats import chi2

            # Four populated groups. Reproduce the old p-value with the two extra empty groups.
            expected = target[2]
            assert expected["n_bins"] == 4 and expected["df"] == 2 and log["n_bins"] == 6
            legacy = dict(expected, df=4, n_bins=6, p=float(chi2.sf(expected["statistic"], 4)))
            check = ([[legacy[k]] for k in target[1]["statistic"]], target[1], legacy, *target[3:])
            control = _compare(result, log, check)
            assert control["max_form"] <= FORM_ATOL and control["max_log"] <= LOG_ATOL
            error = float(abs(expected["p"] - log["p"]))
            assert error > LOG_ATOL
            proof.update(conclusion="discrepancy", reason="empty_bins_in_df", control=legacy,
                         control_errors=control, deviation=dict(df=2, n_bins=2, p=error))
        else:
            diff = _compare(result, log, target)
            assert diff["max_form"] <= FORM_ATOL and diff["max_log"] <= LOG_ATOL
            proof.update(conclusion="pass", deviation=diff)
    assert ctx.step_params == proof["parameters"] and _snapshot(form) == proof["input"]
    record_property("source_calibration", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))
