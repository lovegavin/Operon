"""Independent historical table checks. Library acceptance follows docs/protocol/operator.md."""

from fractions import Fraction
from importlib.metadata import version
from itertools import combinations, product
import json
import math
from pathlib import Path
from statistics import mean, pstdev

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import Form, StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _snapshot
from test_source_regression_diagnostics import isolated_runtime


REG = "conformal_split_regression"
CLS = "conformal_classification_sets"
SEG = "changepoint_pelt"
HMM = "hidden_markov_viterbi"
LEVEL = "kalman_local_level"
# Historical outputs are rounded to nine decimal places.
ATOL = 5.1e-10
INTEGER_FIELDS = {"start_index", "end_index", "length", "time", "state", "set_size", "predicted_label", "covered"}
FIELDS = {
    REG: "y_true y_pred lower upper width covered",
    CLS: "y_true score threshold set_size predicted_label covered",
    SEG: "start_index end_index length mean std",
    HMM: "time state log_emission",
    LEVEL: "time observed filtered_mean filtered_variance innovation gain",
}
REFERENCES = {
    REG: "Exact split rank and numpy.quantile(method='inverted_cdf') on absolute residuals",
    CLS: "Exact split rank and numpy.quantile(method='inverted_cdf') on one minus the true-class probability",
    SEG: "Exhaustive rational least squares over all eligible partitions, statistics.pstdev",
    HMM: "Exhaustive rational path probabilities and scipy.sparse.csgraph.dijkstra on negative log weights",
    LEVEL: "statsmodels.tsa.statespace.kalman_filter.KalmanFilter, known prior (first value, 1+q)",
}


def _labels(keys):
    return {key: i for i, key in reversed(list(enumerate(keys)))}


def _input(rows, fields, names=None, axis="row"):
    names = names or ["001", "1", "甲", "x,y", "005", "6", "Z", "A", "B", "C"][:len(rows)]
    form = Form(np.asarray(rows, dtype=float), [axis, "field"], {axis: _labels(names), "field": _labels(fields)},
                info={"origin": names, "missing_code": np.nan}, axis_info={axis: ["origin"]})
    form.validate()
    return form


def _expected(name, ids, data):
    return dict(data=data, dims=["entry", "statistic"],
                labels=dict(entry=_labels(ids), statistic=_labels(FIELDS[name].split())),
                axis_info={}, info=dict(format="table"), dtype="float64")


def _compare(expected, actual):
    assert {k: v for k, v in actual.items() if k not in ("labels", "data")} == {
        k: v for k, v in expected.items() if k not in ("labels", "data")}
    assert actual["labels"]["statistic"] == expected["labels"]["statistic"]
    assert len(actual["data"]) == len(expected["data"])
    cols = sorted(expected["labels"]["statistic"], key=expected["labels"]["statistic"].get)
    errors, differences = [], []
    for i, (target, row) in enumerate(zip(expected["data"], actual["data"], strict=True)):
        for field, want, got in zip(cols, target, row, strict=True):
            if want == got:
                continue
            if want is None or got is None:
                differences.append([i, field, "missing"])
                continue
            diff = abs(got - want)
            errors.append([diff, diff / abs(want) if want else None])
            if field in INTEGER_FIELDS or diff > ATOL:
                differences.append([i, field, "value"])
    return dict(max_absolute=max((v[0] for v in errors), default=0),
                max_relative_nonzero=max((v[1] for v in errors if v[1] is not None), default=0),
                labels_match=expected["labels"] == actual["labels"], differences=differences)


def _check(record_property, env, name, case, forms, params, expected, conditions, issue=None):
    step, proof = _source(name)
    params = dict(params, output="checked")
    before = [_snapshot(f) for f in forms]
    ctx = _Context(**params)
    result = {}
    try:
        step.run(ctx, forms)
    except StepError as exc:
        assert not ctx and expected["reject"] in str(exc) and not issue
        actual = dict(rejected=str(exc))
        state = "rejected"
    else:
        assert list(ctx) == ["checked"]
        actual = _snapshot(ctx["checked"])
        if "reject" in expected:
            assert issue and actual["data"] and actual["dims"] == ["entry", "statistic"]
            assert actual["labels"]["statistic"] == _labels(FIELDS[name].split())
        else:
            choices = [expected, *conditions.get("alternatives", [])]
            result = min((_compare(candidate, actual) for candidate in choices), key=lambda r: len(r["differences"]))
            assert bool(issue) == bool(result["differences"] or not result["labels_match"]), (case, result)
            if issue == "row_names_lost":
                assert not result["differences"] and not result["labels_match"]
            else:
                assert result["labels_match"]
        state = "discrepancy" if issue else "pass"
    if issue == "clipped_probability_changed_path":
        assert expected["data"][0][1] == 1 and actual["data"][0][1] == 0
    elif issue == "segment_boundaries_changed":
        assert expected["data"][0][1] == 4 and actual["data"][0][1] == 3
    elif issue == "missing_value_propagates":
        assert all(r[2] is None for r in actual["data"][2:]) and all(r[2] is not None for r in expected["data"])
    elif issue == "different_order_statistic":
        assert conditions["rank"] == 3 and actual["data"][0][5] != expected["data"][0][5]
    elif issue == "missing_phase_used_as_test":
        assert "1" in actual["labels"]["entry"]
    elif issue == "missing_score_invalidates_cutoff":
        assert all(row[2] is None for row in actual["data"])
    elif issue == "nonfinite_segment_summary":
        assert actual["data"][0][3:] == [None, None]
    elif issue == "finite_cutoff_without_rank":
        assert conditions["rank"] == conditions["n"] + 1
        assert actual["data"][-1][3] == (1 if name == CLS else 7)
    elif issue == "zero_likelihood_path":
        assert len(actual["data"]) == 2 and all(math.isfinite(r[2]) for r in actual["data"])
    assert before == [_snapshot(f) for f in forms] and params == ctx.step_params and not ctx.metadata
    helper = (SEED / proof["source"]).with_name("_b82_common.py")
    proof.update(test_sha256=_sha(Path(__file__)), helper_sha256=_sha(helper), case=case,
                 parameters=params, input=before, environment=env, reference=REFERENCES[name],
                 versions={k: version(k) for k in ("numpy", "statsmodels", "scipy")},
                 provenance="Small synthetic tables with exact labels, including 001 and 1",
                 metric="Compare integer fields, missingness, axes, label positions and metadata exactly. "
                        "Compare floats by absolute error, recording relative error at nonzero targets.",
                 tolerance=dict(float_absolute=ATOL, discrete=0), expected=expected, observed=actual, errors=result,
                 limitations="Source-level measurements only, no protocol identity. Positional column order. "
                             "No claim about population coverage, statistical power or general numerical stability.",
                 conditions=conditions, issue=issue, conclusion=state)
    record_property("source_prediction", json.dumps(proof, allow_nan=False, sort_keys=True))


def _conformal(name, case):
    prob = name == CLS
    p = dict(alpha=.25)
    if prob:
        data = [[0, .125, 0], [1, .75, 0], [0, .375, 0], [1, .5, 0], [0, .5, 1], [1, .625, 1]]
    else:
        data = [[1, 0, 0], [6, 8, 0], [-4, -1, 0], [0, 4, 0], [9, 5, 1], [0, 3, 1]]
    if case in ("rank", "ties"):
        p["alpha"] = .5
        if case == "ties":
            data[3][:2] = data[2][:2]
    elif case == "reverse":
        data.reverse()
    elif case == "alternate":
        p["row_dim"] = "subject"
    elif case == "few":
        p["alpha"] = .1
    elif case == "invalid_alpha":
        p["alpha"] = 1
    elif case == "short":
        data = data[3:]
    elif case == "no_test":
        data = data[:4]
    elif case == "score_range":
        data[-1][1] = 1.25
    elif case == "class_range":
        data[0][0] = 2
    elif case == "missing_phase":
        data[-1][2] = math.nan
    elif case == "missing_calibration":
        data[0][1] = math.nan
    axis = p.get("row_dim", "row")
    ids = ["a", "b", "c", "d", "001", "1"][-len(data):]
    form = _input(data, ["y", "score" if prob else "pred", "phase"], ids, axis)
    return form, p, data, ids


def _split_reference(name, p, rows, ids):
    training = [(x, y) for x, y, flag in rows if flag == 0]
    n = len(training)
    rank = math.ceil((n + 1) * (1 - Fraction(str(p["alpha"]))))
    # Rank n+1 gives an unbounded interval or the full binary set, not a finite cutoff.
    rule = dict(rank=rank, n=n, convention="ceil((n+1)*(1-alpha)), 1-based, include ties")
    if rank > n:
        return dict(reject="no finite empirical order statistic"), rule
    scores = [abs(y - x) for x, y in training]
    q = sorted(scores)[rank - 1]
    assert q == np.quantile(scores, rank / n, method="inverted_cdf")
    rule.update(scores=scores, cutoff=q)
    values, keys = [], []
    for k, (y, s, phase) in zip(ids, rows, strict=True):
        if phase == 0:
            continue
        keys.append(k)
        if name == REG:
            values.append([y, s, s-q, s+q, 2*q, int(abs(s-y) <= q)])
        else:
            members = [j for j in (0, 1) if abs(j-s) <= q]
            values.append([y, s, 1-q, len(members), int(1 in members), int(y in members)])
    return _expected(name, keys, values), rule


@pytest.mark.parametrize("name", [REG, CLS])
@pytest.mark.parametrize("case", ["boundary", "reverse", "rank", "ties", "alternate", "few", "invalid_alpha",
                                  "short", "no_test", "missing_phase", "missing_calibration"])
def test_split_reference(name, case, isolated_runtime, record_property):
    f, p, rows, ids = _conformal(name, case)
    issues = {"rank": "different_order_statistic", "few": "finite_cutoff_without_rank",
              "alternate": "row_names_lost", "missing_phase": "missing_phase_used_as_test",
              "missing_calibration": "missing_score_invalidates_cutoff"}
    reject = {"invalid_alpha": "alpha must be", "short": "need at least", "no_test": "need at least",
              "missing_phase": "finite phase required", "missing_calibration": "finite calibration required"}
    if case in reject:
        expected, rule = dict(reject=reject[case]), dict(condition="finite split, calibrated scores and test rows")
    else:
        expected, rule = _split_reference(name, p, rows, ids)
    _check(record_property, isolated_runtime, name, case, [f], p, expected, rule, issues.get(case))


@pytest.mark.parametrize("case", ["score_range", "class_range"])
def test_binary_domain(case, isolated_runtime, record_property):
    f, p, _, _ = _conformal(CLS, case)
    _check(record_property, isolated_runtime, CLS, case, [f], p, dict(reject=case),
           dict(labels=[0, 1], probability=[0, 1]), "accepted_invalid_" + case)


def _partition(values, minimum, penalty):
    n = len(values)
    options = []
    for k in range(n // minimum):
        for cuts in combinations(range(1, n), k):
            bounds = (0, *cuts, n)
            ranges = list(zip(bounds[:-1], bounds[1:], strict=True))
            if min(j - i for i, j in ranges) < minimum:
                continue
            parts = [list(map(Fraction, values[i:j])) for i, j in ranges]
            loss = sum(sum((x - mean(chunk)) ** 2 for x in chunk) for chunk in parts)
            options.append((loss + k * Fraction(penalty), ranges))
    options.sort()
    loss, best = options[0]
    assert len(options) == 1 or options[1][0] > loss
    rows = [[i, j, j - i, mean(values[i:j]), pstdev(values[i:j])] for i, j in best]
    return _expected(SEG, [f"segment_{i}" for i in range(len(best))], rows), dict(
        minimum_cost=str(loss), partitions=len(options), cost="sum SSE + penalty per internal cut")


@pytest.mark.parametrize("case", ["two", "three", "constant", "reverse", "singleton", "huge_offset",
                                  "short", "penalty", "minimum", "missing"])
def test_partition_reference(case, isolated_runtime, record_property):
    p = dict(min_size=2, penalty=2.25)
    values = [1, 1, 2, 1, 6, 6, 7, 6]
    if case == "three":
        values = [3, 2, 7, 8, 7, -1, -2, -2]
    elif case == "constant":
        values = [3] * 8
    elif case == "singleton":
        values = [0, 0, 9, 0, 0]
        p["min_size"] = 1
    elif case == "reverse":
        values.reverse()
    elif case == "huge_offset":
        values = [10**12 + x for x in values]
    elif case == "short":
        p["min_size"] = 5
    elif case == "penalty":
        p["penalty"] = 0
    elif case == "minimum":
        p["min_size"] = 0
    elif case == "missing":
        values[1] = math.nan
    f = _input([[i, x] for i, x in enumerate(values)], ["time", "x"])
    reject = {"short": "too short", "penalty": "penalty must", "minimum": "min_size", "missing": "finite series"}
    if case in reject:
        expected, rule = dict(reject=reject[case]), dict(condition="finite series, valid penalty and minimum")
    else:
        expected, rule = _partition(values, p["min_size"], p["penalty"])
    issue = {"huge_offset": "segment_boundaries_changed", "missing": "nonfinite_segment_summary"}.get(case)
    _check(record_property, isolated_runtime, SEG, case, [f], p, expected, rule, issue)


def _path_reference(seq, transition, emission):
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    k, n = len(transition), len(seq)
    scores = []
    for path in product(range(k), repeat=n):
        weight = Fraction(1, k)
        for t, state in enumerate(path):
            weight *= Fraction(emission[state][seq[t]])
            if t:
                weight *= Fraction(transition[path[t-1]][state])
        scores.append((weight, path))
    scores.sort(reverse=True)
    best = scores[0][0]
    assert best > 0
    optimal = [labels for prob, labels in scores if prob == best]
    edges = {}
    for t, symbol in enumerate(seq):
        for j in range(k):
            for prev in range(k if t else 1):
                probability = emission[j][symbol] * (transition[prev][j] if t else 1 / k)
                if probability:
                    i = 1 + (t-1)*k + prev if t else 0
                    edges[i, 1 + t*k + j] = -math.log(probability)
    graph = csr_matrix((list(edges.values()), tuple(zip(*edges))), shape=(n*k+1, n*k+1))
    dist, parents = dijkstra(graph, directed=True, indices=0, return_predecessors=True)
    end = 1 + (n-1)*k + int(np.argmin(dist[-k:]))
    assert math.isclose(float(dist[end]), -math.log(best), abs_tol=1e-12)
    decoded = []
    while end > 0:
        decoded.append((end - 1) % k)
        end = int(parents[end])
    assert end == 0 and tuple(reversed(decoded)) in optimal
    # A tie is a set of valid answers. Do not assume the two decoders use the same tie rule.
    solutions = []
    for labels in optimal:
        rows = [[t, j, math.log(emission[j][seq[t]])] for t, j in enumerate(labels)]
        solutions.append(_expected(HMM, [f"t{i}" for i in range(n)], rows))
    return solutions[0], dict(weight=str(best), start="uniform", paths=len(scores),
                              optimal_paths=optimal, alternatives=solutions[1:])


@pytest.mark.parametrize("case", ["ordered", "reverse", "single", "three", "tie", "rare", "impossible",
                                  "negative", "fraction", "negative_prob", "row_sum", "nonsquare", "rows"])
def test_path_reference(case, isolated_runtime, record_property):
    seq = [0, 0, 1, 1, 1, 0]
    transition = [[.875, .125], [.25, .75]]
    emission = [[.875, .125], [.125, .875]]
    if case == "reverse":
        seq.reverse()
    elif case == "single":
        seq = [1]
    elif case in ("three", "tie"):
        transition = [[.5, .375, .125], [.125, .75, .125], [.125, .375, .5]]
        emission = [[.75, .125, .125], [.125, .75, .125], [.125, .125, .75]]
        seq = [2, 2, 1, 1, 0] if case == "tie" else [2, 2, 1, 1, 0, 0]
    elif case == "rare":
        seq = [1]
        emission = [[1 - 2**-50, 2**-50], [1 - 2**-45, 2**-45]]
    elif case == "impossible":
        transition = emission = [[1, 0], [0, 1]]
        seq = [0, 1]
        assert all(transition[i][j] * emission[i][0] * emission[j][1] == 0 for i, j in product(range(2), repeat=2))
    elif case == "negative":
        seq[0] = -1
    elif case == "fraction":
        seq[0] = .5
    elif case == "negative_prob":
        emission[0] = [1.25, -.25]
    elif case == "row_sum":
        transition[1] = [.8, .8]
    elif case == "nonsquare":
        transition.pop()
    elif case == "rows":
        emission.pop()
    forms = [_input([[i, y] for i, y in enumerate(seq)], ["time", "symbol"])]
    for matrix in (transition, emission):
        forms.append(_input(matrix, [str(i) for i in range(len(matrix[0]))], [str(i) for i in range(len(matrix))]))
    issues = {"rare": "clipped_probability_changed_path", "impossible": "zero_likelihood_path",
              "negative": "negative_index_wrap", "fraction": "symbol_truncated", "row_sum": "invalid_transition",
              "negative_prob": "invalid_emission"}
    reject = {"nonsquare": "square", "rows": "one row per state"}
    if case in reject or (case in issues and case != "rare"):
        expected = dict(reject=reject.get(case, issues.get(case)))
        rule = dict(condition="integer symbols, stochastic matrices, positive probability path")
    else:
        expected, rule = _path_reference(seq, transition, emission)
        assert len(rule["optimal_paths"]) == (2 if case == "tie" else 1)
    _check(record_property, isolated_runtime, HMM, case, forms, {}, expected, rule, issues.get(case))


def _state_reference(x, names, q, r):
    from statsmodels.tsa.statespace.kalman_filter import KalmanFilter

    model = KalmanFilter(k_endog=1, k_states=1)
    model.bind(np.asarray(x, dtype=float).reshape(-1, 1))
    for key, value in {"design": 1., "transition": 1., "selection": 1.,
                       "obs_cov": r, "state_cov": q}.items():
        model[key] = np.array([[value]])
    model.initialize_known(np.array([x[0]]), np.array([[1. + q]]))
    result = model.filter()
    rows = []
    for i, y in enumerate(x):
        missing = math.isnan(y)
        rows.append([i, None if missing else y, float(result.filtered_state[0, i]),
                     float(result.filtered_state_cov[0, 0, i]),
                     None if missing else float(result.forecasts_error[0, i]),
                     float(result.kalman_gain[0, 0, i])])
    return _expected(LEVEL, names, rows), dict(prior_mean=x[0], prior_variance=1+q,
                                               missing="prediction only, gain zero")


@pytest.mark.parametrize("case", ["ordered", "reverse", "one", "alternate", "constant", "missing",
                                  "unequal", "small", "negative", "zero"])
def test_filter_reference(case, isolated_runtime, record_property):
    x = [2., 5., -1., .25, 6., 1., -3.]
    p = dict(process_variance=.125, observation_variance=.25)
    if case == "reverse":
        x.reverse()
    elif case == "one":
        x = [1.25]
    elif case == "constant":
        x = [1.] * 6
    elif case == "missing":
        x[2] = math.nan
    elif case == "alternate":
        p["row_dim"] = "subject"
    elif case == "unequal":
        p.update(process_variance=.015625, observation_variance=12.)
    elif case == "small":
        p.update(process_variance=1e-5, observation_variance=.001)
    elif case == "negative":
        p["process_variance"] = -.125
    elif case == "zero":
        p["observation_variance"] = 0
    f = _input([[i, y] for i, y in enumerate(x)], ["t", "measurement"], axis=p.get("row_dim", "row"))
    if case in ("negative", "zero"):
        expected, rule = dict(reject="variances must be positive"), dict(condition="positive variances")
    else:
        expected, rule = _state_reference(x, f.info["origin"], p["process_variance"], p["observation_variance"])
    issue = {"missing": "missing_value_propagates", "alternate": "row_names_lost"}.get(case)
    _check(record_property, isolated_runtime, LEVEL, case, [f], p, expected, rule, issue)
