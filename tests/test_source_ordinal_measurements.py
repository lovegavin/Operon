"""Measurements of archived numeric source only. See docs/protocol/operator.md for operator validation."""

from collections import Counter
from copy import deepcopy
from importlib.metadata import version
from itertools import combinations, permutations
import json
import math
from pathlib import Path
from statistics import pvariance

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _indexed, _matrix, _snapshot

TABLES = ("goodman_kruskal_gamma", "somers_d")
NAMES = (*TABLES, "kendall_tau", "kendall_w", "weighted_kappa")
IDS = ["001", "1", "z", "a,b", "４", "甲", "AB"]
ATOL = 4e-7
LOG_ATOL = 5e-12


@pytest.fixture(scope="module", autouse=True)
def reference_packages():
    pytest.importorskip("scipy.stats")
    pytest.importorskip("sklearn.metrics")


def _key_orders(forms):
    return [{axis: list(keys) for axis, keys in form.labels.items()} for form in forms]


def _run(name, forms, params, case, reject=None, *, index_error=False):
    step, source = _source(name)
    before = list(map(_snapshot, forms))
    path = SEED / Path(source["source"]).parent
    helpers = ["_ext_common.py"]
    if name in ("mutual_information", "distance_correlation"):
        helpers.append("_matrix_common.py")
    elif name != "kendall_tau":
        helpers.append("_stats20_common.py")
    if name in (*TABLES, "kendall_w"):
        helpers.append("_ordinal38_common.py")
    proof = dict(source, case=case, inputs=before, parameters=deepcopy(params), test_sha256=_sha(Path(__file__)),
                 label_key_orders=_key_orders(forms), helper_sha256={file: _sha(path / file) for file in helpers},
                 versions={p: version(p) for p in ("numpy", "scipy", "scikit-learn")},
                 limitations="Small synthetic source comparisons only. No operator identity or capsule execution.")
    ctx = _Context(**params)
    if index_error:
        with pytest.raises(IndexError, match="axis 0") as exc:
            step.run(ctx, forms)
        assert not ctx
        proof.update(error=str(exc.value), outputs=[])
    elif reject:
        with pytest.raises(StepError, match=reject) as exc:
            step.run(ctx, forms)
        assert not ctx
        proof.update(conclusion="rejection", expected_error=reject, error=str(exc.value), outputs=[])
    else:
        step.run(ctx, forms)
        assert set(ctx) == {"result"}
        proof.update(observed=_snapshot(ctx["result"]), observed_log=step.export(ctx))
    assert list(map(_snapshot, forms)) == before and ctx.step_params == proof["parameters"]
    assert _key_orders(forms) == proof["label_key_orders"]
    return proof


def _plain(obj):
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    if isinstance(obj, float) and math.isnan(obj):
        return None
    return obj


def _record(record_property, proof):
    record_property("source_ordinal", json.dumps(_plain(proof), ensure_ascii=False, allow_nan=False, sort_keys=True))


def _difference(expected, observed):
    if isinstance(expected, dict):
        assert expected.keys() == observed.keys()
        return max((_difference(v, observed[k]) for k, v in expected.items()), default=0)
    if isinstance(expected, list):
        return max((_difference(x, y) for x, y in zip(expected, observed, strict=True)), default=0)
    if type(expected) is float:
        assert math.isfinite(expected) and math.isfinite(observed)
        return abs(expected - observed)
    assert expected == observed
    return 0


def _compare(proof, expected, log, reference, **extra):
    diff = _difference(expected, proof["observed"])
    delta = _difference(_plain(log), _plain(proof["observed_log"]))
    assert diff <= ATOL and delta <= LOG_ATOL
    proof.update(expected=expected, expected_log=log, reference=reference,
                 differences=dict(form_max_abs=diff, form_atol=ATOL, log_max_abs=delta, log_atol=LOG_ATOL),
                 conclusion="matched", **extra)


def _scalar(name, values, **metadata):
    return dict(dims=["statistic", "value"], dtype="float32", axis_info={},
                labels={"statistic": _indexed(values), "value": {"value": 0}},
                info=dict(missing_code=None, method=name, **metadata), data=[[v] for v in values.values()])


def _table(values, transpose=False):
    columns = ["II", "I", "零", "x"][:len(values[0])]
    form = _matrix(values, IDS[:len(values)], "level", columns, transpose)
    return form, dict(output="result", row_dim="sample", column_dim="level")


def _pairs(x, y):
    pairs = list(combinations(zip(x, y, strict=True), 2))
    signs = [(a - b) * (u - v) for (a, u), (b, v) in pairs]
    return (sum(s > 0 for s in signs), sum(s < 0 for s in signs),
            sum(a != b for (a, _), (b, _) in pairs), sum(u != v for (_, u), (_, v) in pairs))


@pytest.mark.parametrize("name", TABLES)
@pytest.mark.parametrize("case", ["ordered", "transposed", "reversed", "symmetric", "perfect"])
def test_ordered_counts(name, case, record_property):
    from scipy.stats import somersd

    counts = [[3, 1, 0, 1], [0, 2, 4, 1], [1, 0, 3, 3]]
    if case == "reversed":
        counts = [line[::-1] for line in counts]
    elif case == "symmetric":
        counts = [[1, 2, 1], [3, 5, 3]]
    elif case == "perfect":
        counts = [[0, 0, 2], [0, 3, 0], [4, 0, 0]]
    form, p = _table(counts, case == "transposed")
    rows, columns = len(counts), len(counts[0])
    points = [(i, j) for i, line in enumerate(counts) for j, n in enumerate(line) for _ in range(n)]
    x, y = zip(*points, strict=True)
    c, d, nx, ny = _pairs(x, y)
    direction = "column" if case in ("transposed", "reversed") else "row"
    metadata = dict(row_labels=IDS[:rows], column_labels=["II", "I", "零", "x"][:columns])
    if name == "somers_d":
        p["direction"] = metadata["direction"] = direction
        value = float(somersd(y, x).statistic if direction == "row" else somersd(x, y).statistic)
        pairs = ny if direction == "row" else nx
        assert math.isclose(value, (c - d) / pairs, abs_tol=LOG_ATOL)
        statistics = dict(D=value, concordant=c, discordant=d, comparable_pairs=pairs)
        reference = "scipy.stats.somersd with dependent axis second, checked by enumerating observation pairs"
    else:
        value = (c - d) / (c + d)
        assert math.isclose(value, float(somersd(x, y).statistic) * nx / (c + d), abs_tol=LOG_ATOL)
        statistics = dict(gamma=value, concordant=c, discordant=d)
        reference = "Expanded observation pairs, checked by scipy.stats.somersd excluding pairs tied on either axis"
    proof = _run(name, [form], p, case)
    expected = _scalar(name, dict(statistics, n=len(points), n_rows=rows, n_columns=columns), **metadata)
    log = dict(statistics, n=len(points))
    if name == "somers_d":
        log["direction"] = direction
    _compare(proof, expected, log, reference, input_total=len(points))
    _record(record_property, proof)


@pytest.mark.parametrize("name", TABLES)
def test_fractional_total_in_source_log(name, record_property):
    counts = [[2.5, 1], [3, 2]]
    form, p = _table(counts)
    proof = _run(name, [form], p, "fractional_total")
    out = proof["observed"]
    form_n = out["data"][out["labels"]["statistic"]["n"]][0]
    log_n = proof["observed_log"]["n"]
    total = math.fsum(value for row in counts for value in row)
    assert form_n == total == 8.5 and log_n == 8
    proof.update(conclusion="discrepancy", reference="math.fsum of all input cells against both reported totals",
                 reason="form_and_log_total_differ", expected_total=total, observed_totals=[form_n, log_n],
                 differences=dict(tolerance=0, log_abs=abs(log_n - total), form_abs=abs(form_n - total)))
    _record(record_property, proof)


@pytest.mark.parametrize("case", ["linear", "quadratic", "transposed", "missing", "perfect", "opposite"])
def test_kappa_by_permutation(case, record_property):
    from sklearn.metrics import cohen_kappa_score

    data = [[-3, 1], [7, 7], [1, -3], [7, 12], [1, 1], [12, 1], [-3, -3]]
    if case == "missing":
        data[2][1] = np.nan
    elif case in ("perfect", "opposite"):
        data = [[a, a if case == "perfect" else 6 - a] for a in range(7)]
    weight = "quadratic" if case in ("quadratic", "transposed", "opposite") else "linear"
    p = dict(subject_dim="sample", rater_dim="rater", output="result", weights=weight)
    form = _matrix(data, IDS, "rater", ["z", "a"], case == "transposed")
    proof = _run("weighted_kappa", [form], p, case)
    valid = [i for i, pair in enumerate(data) if all(map(math.isfinite, pair))]
    left, right = zip(*(data[i] for i in valid), strict=True)
    levels = sorted(set(left) | set(right))
    n = len(valid)
    kappa = float(cohen_kappa_score(left, right, labels=levels, weights=weight))
    # Exhaust the right-rater permutations. Scale the fixed-margin variance
    # by (n-1)/n for independent sampling under the null of no agreement.
    power = 2 if weight == "quadratic" else 1
    costs = [[abs(levels.index(a) - levels.index(b)) ** power for b in right] for a in left]
    chance = sum(map(sum, costs)) / n
    null = [1 - sum(costs[i][j] for i, j in enumerate(order)) / chance for order in permutations(range(n))]
    assert len(null) == math.factorial(n) and abs(null[0] - kappa) <= LOG_ATOL
    se = math.sqrt(pvariance(null) * (n - 1) / n)
    z = kappa / se
    prob = math.erfc(abs(z) / math.sqrt(2))
    values = dict(kappa=kappa, se=se, z=z, p_value=prob, n_subjects=n, n_categories=len(levels))
    log = dict(kappa=kappa, se=se, z=z, p=prob, weights=weight, n_categories=len(levels))
    _compare(proof, _scalar("weighted_kappa", values), log,
             "sklearn.metrics.cohen_kappa_score, exhaustive permutations for null SE and math.erfc",
             permutations=len(null), used_ids=[IDS[i] for i in valid], levels=levels)
    _record(record_property, proof)


RATERS = ["乙", "a", "001", "1"]
RATINGS = [[1, 5, 3, 1], [2, 3, 4, 5], [3, 2, 5, 3], [4, 4, 1, 2], [5, 1, 2, 4]]


@pytest.mark.parametrize("case", ["ordered", "transposed", "ties", "selected", "perfect"])
def test_rater_concordance_without_tie_correction(case, record_property):
    from scipy.stats import friedmanchisquare

    data = deepcopy(RATINGS)
    if case == "ties":
        data[1][2] = data[0][2]
        data[2][1] = data[1][1]
    if case == "perfect":
        data = [[a] * len(RATERS) for a in range(len(data))]
    p = dict(subject_dim="sample", rater_dim="judge", output="result")
    if case == "selected":
        p["raters"] = ["1", "乙", "a"]
    selected = p.get("raters", RATERS)
    form = _matrix(data, IDS[:len(data)], "judge", RATERS, case == "transposed")
    proof = _run("kendall_w", [form], p, case)
    ratings = [[row[RATERS.index(key)] for key in selected] for row in data]
    n, m = len(data), len(selected)
    ties = sum(t**3 - t for col in zip(*ratings, strict=True) for t in Counter(col).values())
    factor = 1 - ties / (m * (n**3 - n))
    statistic = float(friedmanchisquare(*ratings).statistic) * factor
    w = statistic / (m * (n - 1))
    # Direct comparison counts give centered midranks without a ranking routine.
    centered = [sum((a > b) - (a < b) for other in ratings for a, b in zip(row, other, strict=True)) / 2
                for row in ratings]
    s = sum(v**2 for v in centered)
    assert abs(12 * s / (m**2 * (n**3 - n)) - w) <= LOG_ATOL
    assert n == 5
    prob = (1 + statistic / 2) * math.exp(-statistic / 2)
    values = dict(W=w, chisq=statistic, df=n-1, p=prob, S=s, n_subjects=n, n_raters=m)
    expected = _scalar("kendall_w", values, raters=selected, tie_correction=False)
    _compare(proof, expected, dict(values, raters=selected),
             "scipy.stats.friedmanchisquare with tie correction undone, pairwise midranks and exact chi-square(4) tail",
             factor=factor)
    _record(record_property, proof)


@pytest.mark.parametrize("case", ["ordered", "transposed", "subset", "missing", "constant", "same_dim"])
def test_tau_b_by_sample_and_feature(case, record_property):
    from scipy.stats import kendalltau

    left = [[-3, 1], [0, 1], [8, 0], [7, 0], [1, 0], [-1, 1], [1, 1]]
    right = [[1, 1], [0, 2], [7, 0], [4, 1], [1, 5], [0, 3], [-3, 1]]
    if case == "missing":
        left[2][0] = np.nan
        for row in right[2:]:
            row[1] = np.nan
    if case == "constant":
        for row in left:
            row[1] = 2
    keys = IDS if case == "ordered" else IDS[::-1]
    if case == "subset":
        keys = keys[1:] + ["new"]
    x, y = ["z", "a"], ["III", "I"]
    fy = "left" if case == "same_dim" else "right"
    dims = ["left", fy + "_b" if fy == "left" else fy]
    forms = [_matrix(left, IDS, "left", x, case == "transposed"),
             _matrix([right[IDS.index(k)] if k in IDS else [19, -99] for k in keys],
                     keys, fy, y, case == "transposed")]
    p = dict(feature_x="left", feature_y=fy, output="result")
    proof = _run("kendall_tau", forms, p, case)
    rows, aligned = [], []
    for i in range(len(x)):
        row = []
        for j in range(len(y)):
            used = [k for k, a, b in zip(IDS, left, right, strict=True)
                    if k in keys and math.isfinite(a[i]) and math.isfinite(b[j])]
            aligned.append(dict(x=x[i], y=y[j], ids=used))
            a, b = [left[IDS.index(k)][i] for k in used], [right[IDS.index(k)][j] for k in used]
            c, d, nx, ny = _pairs(a, b)
            value = None
            if len(used) >= 3 and nx and ny:
                value = (c - d) / math.sqrt(nx * ny)
                assert abs(value - float(kendalltau(a, b, variant="b").statistic)) <= LOG_ATOL
            row.append(value)
        rows.append(row)
    expected = dict(dims=dims, dtype="float32", labels={dims[0]: _indexed(x), dims[1]: _indexed(y)},
                    info=dict(missing_code=None), axis_info={}, data=rows)
    _compare(proof, expected, dict(n_x=len(x), n_y=len(y), tau=rows),
             "All unordered pairs and scipy.stats.kendalltau on aligned finite pairs", aligned=aligned)
    _record(record_property, proof)


@pytest.mark.parametrize("name", TABLES)
@pytest.mark.parametrize("case,counts,error", [
    ("missing", [[1, np.nan], [2, 1]], "finite"),
    ("negative", [[1, -1], [2, 1]], "non-negative"),
    ("empty_column", [[1, 0], [2, 0]], "empty row or column"),
    ("empty_row", [[0, 0], [2, 1]], "empty row or column"),
    ("zero", [[0, 0], [0, 0]], "total must be positive"),
    ("single_row", [[1, 2]], "two rows"),
])
def test_reject_invalid_contingency(name, case, counts, error, record_property):
    form, p = _table(counts)
    _record(record_property, _run(name, [form], p, case, error))


@pytest.mark.parametrize("name", NAMES)
def test_missing_dimension_rejected(name, record_property):
    form = _matrix([[1, 0], [0, 2]], IDS[:2], "score", ["x", "y"], False)
    forms = [form, form] if name == "kendall_tau" else [form]
    _record(record_property, _run(name, forms, dict(output="result"), "missing_dimension", "not in"))


@pytest.mark.parametrize("name,case,error", [
    ("weighted_kappa", "three_raters", "exactly two"),
    ("weighted_kappa", "bad_weights", "weights must be"),
    ("weighted_kappa", "one_level", "two rating categories"),
    ("weighted_kappa", "incomplete", "two rated subjects"),
    ("kendall_w", "unknown", "unknown raters"),
    ("kendall_w", "nonfinite", "ratings must be finite"),
    ("kendall_w", "one_column", "two raters"),
    ("somers_d", "direction", "direction must be"),
    ("kendall_tau", "disjoint", "three shared"),
])
def test_invalid_settings_or_values(name, case, error, record_property):
    p = dict(output="result")
    if name == "somers_d":
        form, p = _table([[1, 2], [3, 4]])
        p["direction"] = "unknown"
        forms = [form]
    elif name == "kendall_tau":
        forms = [_matrix([[1], [2], [3]], keys, "feature", ["x"], False) for keys in (IDS[:3], IDS[-3:])]
    else:
        p.update(subject_dim="sample")
        data = [[1, 2], [2, 1]]
        if case == "three_raters":
            data = [[1, 2, 3], [2, 1, 3]]
        elif case == "one_column":
            data = [[1], [2]]
        elif case in ("nonfinite", "incomplete"):
            data[0][1] = np.nan
        elif case == "one_level":
            data = [[1, 1], [1, 1]]
        elif case == "unknown":
            p["raters"] = ["absent", "乙"]
        elif case == "bad_weights":
            p["weights"] = "cubic"
        forms = [_matrix(data, IDS[:2], "rater", RATERS[:len(data[0])], True)]
    _record(record_property, _run(name, forms, p, case, error))


@pytest.mark.parametrize("case", ["ordered", "transposed", "independent", "perfect", "fractional"])
def test_uncertainty_from_expanded_categories(case, record_property):
    from scipy.stats import entropy
    from sklearn.metrics import mutual_info_score, normalized_mutual_info_score

    data = [[1, 2, 3], [5, 1, 0], [7, 1, 6]]
    if case == "independent":
        data = [[2, 4, 6], [1, 2, 3]]
    elif case == "perfect":
        data = [[0, 1], [4, 0]]
    elif case == "fractional":
        data = [[2.5, 1], [3, 2]]
    form, p = _table(data, case == "transposed")
    proof = _run("theil_u", [form], p, case)
    points = [(i, j) for i, row in enumerate(data) for j, count in enumerate(row) for _ in range(int(2 * count))]
    a, b = zip(*points, strict=True)
    mi = float(mutual_info_score(a, b))
    hx, hy, joint = [float(entropy(list(Counter(column).values()))) for column in (a, b, points)]
    symmetric = float(normalized_mutual_info_score(a, b, average_method="arithmetic"))
    measures = dict(u_row_given_column=mi / hx, u_column_given_row=mi / hy, u_symmetric=symmetric,
                    h_row=hx, h_column=hy, h_joint=joint)
    totals = dict(n=len(points) / 2, n_rows=len(data), n_columns=len(data[0]))
    expected = _scalar("theil_u", measures, log_base="natural", **totals)
    _compare(proof, expected, dict(measures, **totals),
             "scipy.stats.entropy and sklearn.metrics mutual_info_score, normalized_mutual_info_score",
             expansion_factor=2)
    _record(record_property, proof)


@pytest.mark.parametrize("case", ["ordered", "transposed", "subset", "constant", "missing", "disjoint"])
def test_feature_distances(case, record_property):
    from scipy.spatial.distance import pdist, squareform

    xnames, ynames = ["m", "b"], ["z", "b"]
    left = [[i - 3, (i % 3) / 4] for i in range(len(IDS))]
    right = [[a * a, 2 * a + b] for a, b in left]
    keys = IDS if case == "ordered" else IDS[::-1]
    if case == "subset":
        keys = ["unmatched"] + keys[1:]
    if case == "disjoint":
        keys = [k + "!" for k in keys]
    if case == "constant":
        right = [[0, b] for _, b in right]
    if case == "missing":
        left[0][1] = np.nan
    aligned = [k for k in keys if k in IDS]
    forms = [_matrix(left, IDS, "feature", xnames, case == "transposed"),
             _matrix([right[IDS.index(k)] if k in IDS else [-19, 300] for k in keys],
                     keys, "metric", ynames, case != "transposed")]
    params = dict(output="result", y_feature_dim="metric")
    rejection = "shared samples" if case == "disjoint" else None
    proof = _run("distance_correlation", forms, params, case, rejection)
    if rejection:
        return _record(record_property, proof)

    def centered(values):
        cells = [values[IDS.index(k)] for k in aligned]
        n = len(cells)
        projection = np.eye(n) - np.ones((n, n)) / n
        for col in zip(*cells, strict=True):
            avg = math.fsum(v for v in col if math.isfinite(v)) / sum(map(math.isfinite, col))
            column = np.array([[v if math.isfinite(v) else avg] for v in col])
            yield (projection @ squareform(pdist(column)) @ projection).ravel()

    def measure(a, b):
        denom = np.linalg.norm(a) * np.linalg.norm(b)
        return math.sqrt(max(0, float(np.dot(a, b) / denom))) if denom else None

    data = [[measure(a, b) for b in centered(right)] for a in centered(left)]
    expected = dict(data=data, dtype="float32", dims=["x_feature", "y_feature"],
                    labels=dict(x_feature=_indexed(xnames), y_feature=_indexed(ynames)),
                    info=dict(missing_code=None, method="distance_correlation"), axis_info={})
    log = dict(n_samples=len(aligned), n_x_features=len(xnames), n_y_features=len(ynames))
    _compare(proof, expected, log, "scipy.spatial.distance.pdist and projection onto centered vectors", aligned=aligned)
    _record(record_property, proof)


@pytest.mark.parametrize("task", ["regression", "classification"])
@pytest.mark.parametrize("case", ["ordered", "permuted", "reindexed", "transposed", "missing", "invalid", "short"])
def test_mutual_information_by_label_position(task, case, record_property):
    from sklearn.feature_selection import mutual_info_classif, mutual_info_regression

    keys = IDS + ["s" + str(i) for i in range(13)]
    n = len(keys)
    order = list(range(n))
    if case == "permuted":
        order = order[4:] + order[:4]
    if case == "short":
        order = order[:7]
    labels = [keys[i] for i in order]
    features = [[i * i + i / 21, (i * 7) % n - i / 29] for i in range(n)]
    target = [int(i >= n // 2) if task == "classification" else float(i**3 - i / 31) for i in range(n)]
    if case == "missing":
        target[3] = np.nan
    forms = [_matrix(features, keys, "feature", ["z", "a"], case == "permuted"),
             _matrix([[target[i], -17] for i in order], labels, "label", ["target", "extra"], case == "transposed")]
    # Reorder dictionary insertion only. Every label is still bound to its original row.
    insertion = list(range(0, n, 2)) + list(range(1, n, 2)) if case == "reindexed" else range(len(labels))
    forms[1].labels["sample"] = {labels[i]: i for i in insertion}
    params = dict(output="result", task=task, target_label="absent" if case == "invalid" else "target",
                  n_neighbors=3, random_state=13)
    reject = {"invalid": "target_label", "short": "shared samples"}.get(case)
    proof = _run("mutual_information", forms, params, case, reject, index_error=case == "transposed")
    if reject:
        return _record(record_property, proof)
    method = mutual_info_regression if task == "regression" else mutual_info_classif

    def scores(y):
        indices = [i for i, x in enumerate(y) if math.isfinite(x)]
        a = np.array([features[i] for i in indices], dtype=float)
        b = np.array([y[i] for i in indices])
        data = method(a, b, random_state=13, n_neighbors=3).reshape(-1, 1).tolist()
        return dict(data=data, dims=["feature", "statistic"], dtype="float32", axis_info={},
                    labels={"feature": _indexed(["z", "a"]), "statistic": {"score": 0}},
                    info=dict(task=task, n_neighbors=3)), dict(n_samples=len(indices), n_features=2, task=task)

    expected, log = scores(target)
    reference = "sklearn.feature_selection." + method.__name__ + " using declared label indices"
    if case in ("reindexed", "transposed"):
        control = _matrix([[v, -17] for v in target], keys, "label", ["target", "extra"], False)
        control.labels["sample"] = {k: i for i, k in enumerate(keys)}
        baseline = _run("mutual_information", [forms[0], control], params, "ordered")
        _compare(baseline, expected, log, reference)
        assert baseline["inputs"][0] == proof["inputs"][0]
        assert baseline["inputs"][1]["labels"] == proof["inputs"][1]["labels"]
        proof["control"] = baseline
        if case == "reindexed":
            assert proof["inputs"] == baseline["inputs"] and proof["label_key_orders"] != baseline["label_key_orders"]
        else:
            assert np.array_equal(np.asarray(proof["inputs"][1]["data"]).T, baseline["inputs"][1]["data"])
    if case == "transposed":
        proof.update(conclusion="discrepancy", reason="sample_positions_taken_from_axis_zero",
                     expected=expected, expected_log=log, reference=reference)
    elif case == "reindexed":
        # The historical implementation enumerates dictionary keys instead of using their indices.
        offsets = {k: i for i, k in enumerate(forms[1].labels["sample"])}
        alternate, altlog = scores([target[order[offsets[k]]] for k in keys])
        _compare(proof, alternate, altlog, reference)
        error = _difference(expected, proof["observed"])
        assert error > ATOL and proof["observed"]["data"] != baseline["observed"]["data"]
        proof.update(conclusion="discrepancy", reason="mapping_iteration_instead_of_position",
                     expected=expected, expected_log=log, expected_max_abs=error, diagnostic_expected=alternate,
                     deviation_basis="mapping_iteration")
    else:
        _compare(proof, expected, log, reference)
    _record(record_property, proof)
