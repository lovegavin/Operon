"""Measure original count methods independently under docs/protocol/operator.md."""

from copy import deepcopy
from importlib.metadata import version
import json
from math import hypot
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pytest
from scipy import stats

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


EXACT = ("barnard_test", "boschloo_exact", "fisher_exact")
EFFECTS = ("odds_ratio", "risk_ratio", "cohens_h")
TABLES = (*EXACT, *EFFECTS, "chi_square", "g_test")
FIT = ("chi_square_gof", "chisq_gof")
METHODS = (*TABLES, *FIT, "binomial_test", "mcnemar")
CASES = ("ordered", "transposed", "reversed", "boundary")
ATOL = {"float32": 2e-6, "float64": 1e-11}
LOG_ATOL = 1e-11


def _record(record_property, proof, **data):
    where = SEED / Path(proof["source"]).parent
    helpers = ["_stats20_common", "_stats21_common", "_ext_common", "_epi64_common"]
    evidence = dict(proof, test_sha256=_sha(Path(__file__)),
                    versions={k: version(k) for k in ("numpy", "pandas", "scipy", "statsmodels")},
                    support_sha256={k: _sha(where / (k + ".py")) for k in helpers},
                    scope_limits="Synthetic counts and paired flags. No power or population effect claims.", **data)
    record_property("source_counts", json.dumps(evidence, sort_keys=True, ensure_ascii=False, allow_nan=False))


def _fixture(name, case):
    swapped = case == "transposed"
    edge = case == "boundary"
    reverse = case == "reversed"
    p = dict(output="measured")
    if name in (*EXACT, "binomial_test"):
        p["alternative"] = ("two-sided", "less", "greater", "two-sided")[CASES.index(case)]
    if name in TABLES:
        values = [[0 if edge else 11, 7], [5, 13]]
        ids, columns = ["001", "1"], ["甲", "乙"]
        if reverse:
            values.reverse()
            ids.reverse()
        p["row_dim"] = "sample"
        p["col_dim" if name in (*EFFECTS, "chi_square", "fisher_exact") else "column_dim"] = "feature"
        if name in EFFECTS:
            p["confidence"] = .90 if reverse else .95
            if name != "cohens_h":
                p["correction"] = "none" if swapped else "haldane"
        if name == "barnard_test":
            p.update(pooled=not reverse, integration_points=64 if swapped else 32)
        if name == "chi_square":
            p["correction"] = not reverse
    elif name in FIT:
        counts = [0 if edge else 13, 16, 11, 8]
        ids, columns = ["01", "1", "003", "甲"], ["1", "001"]
        weights = [2, 3, 2, 1]
        if reverse:
            ids.reverse()
            counts.reverse()
            weights.reverse()
        values = [[-j, x] for j, x in enumerate(counts)]
        if name == "chi_square_gof":
            p.update(category_dim="sample", count_label="001")
        else:
            p["counts_label"] = "001"
        if reverse or swapped:
            p["expected" if name == "chi_square_gof" else "probabilities"] = weights
    else:
        values = [[int(i % 3 == 0), int(i % 5 < 2)] for i in range(29)]
        ids, columns = [f"obs-{(i * 7) % 29}" for i in range(29)], ["1", "001"]
        if swapped:
            values[5][1] = np.nan
            values[9][0] = np.nan
        if reverse:
            values = [row[::-1] for row in values[::-1]]
            columns.reverse()
            ids.reverse()
        if name == "binomial_test":
            p.update(value_label="001", success_value=int(not reverse), null_probability=.375, confidence=.90)
            if edge:
                values = [[0, 1] for _ in ids]
        else:
            p.update(label_a="001", label_b="1", exact=not swapped)
            if edge:
                values = [[x, x] for x, _ in values]
    form = _matrix(values, ids, "feature", columns, swapped)
    return form, p, np.array(values, dtype=float), ids, columns


def _effects(name, p, raw):
    from statsmodels.stats.contingency_tables import Table2x2
    from statsmodels.stats.proportion import proportion_effectsize

    shifted = p.get("correction") == "haldane" and bool((raw == 0).any())
    x = raw + .5 if shifted else raw
    t = Table2x2(x, shift_zeros=False)
    alpha = 1 - p["confidence"]
    a, b = x[:, 0] / x.sum(axis=1)
    if name == "cohens_h":
        n1, n2 = x.sum(axis=1)
        h = float(proportion_effectsize(a, b))
        half = NormalDist().inv_cdf(1 - alpha / 2) * hypot(n1 ** -.5, n2 ** -.5)
        row = dict(cohens_h=h, ci_lower=h - half, ci_upper=h + half, p1=a, p2=b, n1=n1, n2=n2)
        return "statsmodels.stats.proportion.proportion_effectsize + NormalDist", row, row, {}
    if name == "odds_ratio":
        low, high = t.oddsratio_confint(alpha=alpha)
        row = dict(odds_ratio=t.oddsratio, ci_lower=low, ci_upper=high, log_or=t.log_oddsratio,
                   se=t.log_oddsratio_se, n=x.sum())
        meta = dict(correction=p["correction"], correction_applied=shifted)
    else:
        low, high = t.riskratio_confint(alpha=alpha)
        row = dict(risk_ratio=t.riskratio, ci_lower=low, ci_upper=high, p_exposed=a, p_unexposed=b, n=x.sum())
        meta = dict(correction="haldane" if shifted else "none")
    return "statsmodels.stats.contingency_tables.Table2x2", row, dict(row, **meta), meta


def _table(name, p, values, ids, columns):
    if name in EFFECTS:
        return _effects(name, p, values)
    n = values.sum()
    x = values.astype(int)
    if name in EXACT:
        alt = p["alternative"]
        fisher = stats.fisher_exact(x, alternative=alt)
        if name == "fisher_exact":
            row = dict(odds_ratio=fisher.statistic, P=fisher.pvalue)
            return "scipy.stats.fisher_exact", row, dict(odds_ratio=fisher.statistic, p=fisher.pvalue), {}
        if name == "barnard_test":
            res = stats.barnard_exact(x, alternative=alt, pooled=p["pooled"], n=p["integration_points"])
            row = dict(statistic=res.statistic, p=res.pvalue, odds_ratio=fisher.statistic, n=n)
            log = dict(row, alternative=alt, pooled=p["pooled"])
            meta = dict(test="Barnard", method="SciPy unconditional exact", alternative=alt, pooled=p["pooled"],
                        integration_points=p["integration_points"], rows=ids, columns=columns)
            return "scipy.stats.barnard_exact + fisher_exact", row, log, meta
        res = stats.boschloo_exact(x, alternative=alt)
        row = dict(p=res.pvalue, fisher_p=res.statistic, odds_ratio=fisher.statistic, n=n)
        meta = dict(method="Boschloo exact unconditional", alternative=alt)
        return "scipy.stats.boschloo_exact + fisher_exact", row, dict(row, alternative=alt), meta
    if name == "g_test":
        v, prob, df, _ = stats.chi2_contingency(x, correction=False, lambda_="log-likelihood")
        row = dict(G=v, df=int(df), p=prob, n=n, n_rows=len(ids), n_columns=len(columns))
        meta = dict(method=name, row_labels=ids, column_labels=columns, correction="none")
        return "scipy.stats.chi2_contingency(log-likelihood)", row, row, meta
    assert name == "chi_square"
    v, prob, df, _ = stats.chi2_contingency(x, correction=p["correction"])
    effect = stats.contingency.association(x, method="cramer", correction=p["correction"])
    row = dict(chi2=v, P=prob, dof=int(df), cramers_v=effect)
    log = dict(chi2=v, p=prob, dof=int(df), cramers_v=effect)
    return "scipy.stats.chi2_contingency + contingency.association", row, log, {}


def _reference(name, p, values, ids, columns):
    from statsmodels.stats.contingency_tables import mcnemar

    if name in TABLES:
        return _table(name, p, values, ids, columns)
    x = values[:, columns.index("001")]
    if name in FIT:
        w = p.get("expected", p.get("probabilities"))
        expected = np.full(len(ids), x.mean()) if w is None else np.asarray(w) * (x.sum() / sum(w))
        stat, prob = stats.chisquare(x, f_exp=expected)
        if name == "chi_square_gof":
            row = dict(statistic=stat, df=len(ids) - 1, p=prob, n_categories=len(ids), n=x.sum())
            meta = dict(method=name, categories=ids, expected="uniform" if w is None else "user",
                        expected_rescaled=w is not None)
            return "scipy.stats.chisquare", row, dict(row, expected_rescaled=w is not None), meta
        row = dict(statistic=stat, degrees_of_freedom=len(ids) - 1, p_value=prob, total=x.sum())
        meta = dict(method="Pearson chi-square goodness-of-fit", n_categories=len(ids))
        return "scipy.stats.chisquare", row, dict(row, expected=expected.tolist()), meta
    if name == "binomial_test":
        n = int(np.isfinite(x).sum())
        k = int((x == p["success_value"]).sum())
        result = stats.binomtest(k, n, p["null_probability"], alternative=p["alternative"])
        ci = result.proportion_ci(confidence_level=p["confidence"], method="exact")
        row = dict(successes=k, n=n, p0=p["null_probability"], p=result.pvalue,
                   ci_low=ci.low, ci_high=ci.high, confidence=p["confidence"])
        meta = dict(method="exact binomial / Clopper-Pearson", alternative=p["alternative"])
        return "scipy.stats.binomtest + proportion_ci", row, dict(row, alternative=p["alternative"]), meta
    assert name == "mcnemar"
    y = values[:, columns.index("1")]
    keep = np.isfinite(x) & np.isfinite(y)
    pairs = np.histogram2d(x[keep], y[keep], bins=[[-.5, .5, 1.5]] * 2)[0]
    assert pairs.sum() == keep.sum()
    result = mcnemar(pairs, exact=p["exact"], correction=True)
    row = dict(b01=int(pairs[0, 1]), b10=int(pairs[1, 0]), statistic=float(result.statistic), p=float(result.pvalue))
    return "statsmodels.stats.contingency_tables.mcnemar", row, dict(row, exact=p["exact"]), {}


def _log_errors(observed, expected):
    assert observed.keys() == expected.keys()
    errors = {}
    for key, value in expected.items():
        if isinstance(value, (bool, str)):
            assert type(value) is type(observed[key]) and observed[key] == value
        else:
            ref, result = np.asarray(value), np.asarray(observed[key])
            assert ref.shape == result.shape
            errors[key] = float(np.abs(ref - result).max())
    assert np.isfinite(list(errors.values())).all()
    return errors


def _layout(name, fields):
    stats_axis = {f: i for i, f in enumerate(fields)}
    if name in (*EFFECTS, "chi_square", "fisher_exact"):
        return dict(metric={name: 0}, statistic=stats_axis)
    if name == "barnard_test":
        return dict(statistic=stats_axis)
    return dict(statistic=stats_axis, value={"value": 0})


@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("case", CASES)
def test_original_count_methods(name, case, record_property):
    step, proof = _source(name)
    form, p, values, ids, fields = _fixture(name, case)
    before = _snapshot(form)
    ref, expected, reference_log, metadata = _reference(name, p, values, ids, fields)
    ctx = _Context(**p)
    step.run(ctx, [form])
    assert list(ctx) == ["measured"] and before == _snapshot(form)
    actual = _snapshot(ctx["measured"])
    labels = _layout(name, expected)
    assert actual["dims"] == list(labels) and actual["labels"] == labels
    if name == "chi_square_gof":
        # The standalone class uses its Step name, before any descriptor binding.
        runtime = actual["info"]["method"]
        assert runtime == step.name and runtime in {"unnamed", name}
        metadata["method"] = runtime
    assert actual["axis_info"] == {} and actual["info"] == dict(metadata, missing_code=None)
    assert actual["dtype"] == ("float64" if name in EFFECTS else "float32")
    tolerance = ATOL[actual["dtype"]]
    arr = np.asarray(actual["data"])
    assert arr.shape == tuple(len(a) for a in labels.values())
    errors = {k: abs(float(x) - float(expected[k])) for k, x in zip(expected, arr.flat, strict=True)}
    assert np.isfinite(arr).all() and max(errors.values()) <= tolerance
    actual_log = step.export(ctx)
    log_errors = _log_errors(actual_log, reference_log)
    assert max(log_errors.values()) <= LOG_ATOL
    adjusted = name in ("odds_ratio", "risk_ratio")
    shift = float(actual_log["n"] - values.sum()) if adjusted else None
    if adjusted:
        assert shift == (2 if case == "boundary" else 0)
    _record(record_property, proof, case=case, inputs=before, parameters=p, output=actual, log=actual_log,
            reference=ref, expected=expected, expected_log=reference_log, errors=errors, log_errors=log_errors,
            observed_total_shift=shift,
            step_name=step.name, method_unbound=name == "chi_square_gof" and step.name == "unnamed",
            tolerance=tolerance, deviation=max(errors.values()), log_tolerance=LOG_ATOL,
            log_deviation=max(log_errors.values()), conclusion="matched")


def _invalid(name, original, p):
    if name in TABLES:
        bad = deepcopy(original)
        bad.data[0, 0] = -1
        yield "negative", bad, p, "non-negative"
        yield "shape", _matrix([[1, 2]], ["single"], "feature", ["甲", "乙"], False), p, "2x2|two rows|2 rows"
        if name not in ("chi_square", "fisher_exact"):
            bad = deepcopy(original)
            bad.data[1, 0] = np.nan
            yield "missing", bad, p, "finite"
        if name in ("barnard_test", "boschloo_exact"):
            bad = deepcopy(original)
            bad.data[0, 0] += .25
            yield "fraction", bad, p, "integer"
        if name in ("risk_ratio", "odds_ratio"):
            bad = deepcopy(original)
            bad.data[0, 0] = 0
            yield "zero", bad, dict(p, correction="none"), "positive"
    elif name in FIT:
        key = "expected" if name == "chi_square_gof" else "probabilities"
        yield "shape", original, dict(p, **{key: [1, 1]}), "match|one entry"
        yield "weight", original, dict(p, **{key: [1, 0, 1, 2]}), "positive"
        bad = deepcopy(original)
        bad.data[:, 1] = 0
        yield "empty", bad, p, "positive"
    elif name == "mcnemar":
        for key in ("label_a", "label_b"):
            yield key, original, dict(p, **{key: "absent"}), "not found"
    else:
        yield "null", original, dict(p, null_probability=1.), "strictly between"
        yield "confidence", original, dict(p, confidence=0.), "strictly between"
        bad = deepcopy(original)
        bad.data[:, 1] = np.nan
        yield "empty", bad, p, "at least one observation"


@pytest.mark.parametrize("name", METHODS)
def test_count_method_rejections(name, record_property):
    form, p, *_ = _fixture(name, "ordered")
    failures = {}
    for label, bad, params, cause in _invalid(name, form, p):
        step, proof = _source(name)
        ctx = _Context(**params)
        before = _snapshot(bad)
        with pytest.raises(StepError, match=cause) as exc:
            step.run(ctx, [bad])
        assert not ctx and _snapshot(bad) == before
        failures[label] = dict(inputs=before, parameters=params, reason=str(exc))
    assert len(failures) >= 2
    _record(record_property, proof, case="invalid", rejected=failures, conclusion="rejected")


def test_fisher_fractional_counts_are_silently_truncated(record_property):
    name = "fisher_exact"
    step, proof = _source(name)
    form, params, *_ = _fixture(name, "ordered")
    form.data[0, 0] = 11.75
    before = _snapshot(form)
    ctx = _Context(**params)
    step.run(ctx, [form])
    log = step.export(ctx)
    assert before == _snapshot(form) and list(ctx) == ["measured"]
    # This control diagnoses conversion only. The submitted table is not valid for the exact test.
    truncated = stats.fisher_exact([[11, 7], [5, 13]])
    rounded = stats.fisher_exact([[12, 7], [5, 13]])
    assert log == {"odds_ratio": truncated.statistic, "p": truncated.pvalue}
    assert log["p"] > .05 > rounded.pvalue
    _record(record_property, proof, case="fractional", inputs=before, parameters=params,
            expected="reject_non_integer_counts", output=_snapshot(ctx["measured"]), log=log,
            reference="scipy.stats.fisher_exact on integer controls", truncated_p=float(truncated.pvalue),
            rounded_p=float(rounded.pvalue), metric="invalid_input_accepted", tolerance=0, deviation=1,
            conclusion="fractional_truncation")


def test_chi_square_missing_count_does_not_produce_finite_log(record_property):
    name = "chi_square"
    step, proof = _source(name)
    form, params, *_ = _fixture(name, "ordered")
    form.data[0, 1] = np.nan
    before = _snapshot(form)
    ctx = _Context(**params)
    step.run(ctx, [form])
    log = step.export(ctx)
    assert before == _snapshot(form) and list(ctx) == ["measured"]
    with pytest.raises(ValueError):
        json.dumps(log, allow_nan=False)
    nonfinite = sorted(k for k, v in log.items() if not np.isfinite(v))
    assert nonfinite == ["chi2", "cramers_v", "p"]
    _record(record_property, proof, case="missing", inputs=before, parameters=params,
            expected="reject_missing_count", output=_snapshot(ctx["measured"]), nonfinite_log_keys=nonfinite,
            finite_log={k: v for k, v in log.items() if k not in nonfinite}, reference="json.dumps(allow_nan=False)",
            metric="nonfinite_log_entries", tolerance=0, deviation=len(nonfinite), conclusion="nonfinite_output")
