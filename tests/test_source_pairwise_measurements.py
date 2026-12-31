"""Source comparisons only. Release evidence is governed by docs/protocol/operator.md."""

from copy import deepcopy
from importlib.metadata import version
from itertools import combinations
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import Form, StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _indexed, _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


DIST, CORR, GOWER, MAHAL, PART = (
    "distance_matrix", "correlation", "gower_distance", "mahalanobis_distance", "partial_correlation")
DISTANCES = ("euclidean", "manhattan", "cosine", "correlation", "braycurtis", "jaccard", "hamming")
SIMILARITIES = ("pearson", "spearman", "kendall", "cosine", "jaccard", "overlap")
CASES = [(n, c + "_" + m) for n, metrics in ((DIST, DISTANCES), (CORR, SIMILARITIES))
         for m in metrics for c in ("ordered", "transpose", "reverse", "missing", "constant")]
CASES += [(CORR, c) for c in ("tiny_pearson", "tiny_cosine", "minimum_spearman",
                              "vectors", "vectors_reverse", "vectors_subset", "vectors_missing")]
CASES += [(n, c) for n in (GOWER, MAHAL, PART) for c in ("ordered", "transpose", "reverse", "missing")]
CASES += [(MAHAL, "univariate"), (GOWER, "constant"), (GOWER, "disjoint"), (GOWER, "categorical"),
          (PART, "subset"), (PART, "redundant"), (PART, "two_controls")]
REJECTIONS = {
    (DIST, "too_short"): "only 1 position", (CORR, "too_short"): "only 1 position",
    (DIST, "limit"): "max_positions", (CORR, "limit"): "max_positions",
    (CORR, "vectors_disjoint"): "no usable labels", (CORR, "min_valid"): "min_valid",
    (GOWER, "unknown"): "not found", (GOWER, "too_short"): "two samples",
    (MAHAL, "missing"): "complete numeric", (MAHAL, "too_short"): "more samples",
    (MAHAL, "singular"): "singular", (PART, "too_short"): "not enough shared",
    (PART, "wrong_width"): "same number of features", (PART, "disjoint"): "shared samples",
}
REJECTIONS.update({(n, "wrong_axis"): "not present" if n in (DIST, CORR) else "dim"
                   for n in (DIST, CORR, GOWER, MAHAL, PART)})
CASES += [pair for pair in REJECTIONS if pair not in CASES]
IDS = ["001", "1", "甲", "a,4", "S", "u", "v", "z", "end"]
FEATURES = ["A", "B", "组", "D", "E"]
DATA = [[0, 1, 3, 1, 6], [1, 0, 0, 2, 5], [4, 1, 2, 7, 1], [3, 3, 0, 1, 0],
        [7, 8, 2, 0, 1], [1, 2, 0, 4, 3], [5, 8, 3, 1, 7], [2, 5, 2, 0, 9], [6, 0, 3, 1, 1]]
REFERENCES = {
    DIST: "scipy.spatial.distance.pdist and squareform, missing cells set to zero, binary tests use > 0",
    CORR: "Pairwise complete records, scipy.stats pearsonr/spearmanr/kendalltau, scipy.spatial.distance "
          "cosine/jaccard and Python set overlap. Matrix diagonal fixed at one",
    GOWER: "Unit-range pandas numeric columns and one-hot nominal blocks, scipy.spatial.distance.cityblock "
           "on shared fields, constant fields retain their weight. Component check only",
    MAHAL: "Sample covariance from pandas, scipy.spatial.distance.mahalanobis squared, scipy.special.gammaincc",
    PART: "statsmodels OLS coefficient test with intercept and controls. Partial r from signed t and residual df. "
          "Columns paired positionally, mean imputation before sample intersection",
}
HELPERS = {DIST: ["_microbiome"], CORR: ["_microbiome"], GOWER: ["_ext_common"],
           MAHAL: ["_stats21_common"], PART: ["_matrix_common", "_ext_common"]}
TOLERANCE = {"form": 2e-6, "log": 5e-11, "counts_and_df": 0}


CASES.extend((name, "iris") for name in (DIST, CORR, MAHAL, GOWER, PART))


def _public_pairs(name):
    import pandas as pd
    from field_observations import BASE

    src = json.loads((BASE / "expected.json").read_bytes())["iris"]
    path = BASE / src["file"]
    assert _sha(path) == src["sha256"]
    frame = pd.read_csv(path, names=src["fields"])
    fields = src["fields"][:-1]
    ids = [f"iris-{i:03d}" for i in range(1, len(frame)+1)]
    if name == CORR:
        src["sample_rows_one_based"] = list(range(1, 151, 5))
        frame, ids = frame.iloc[::5], ids[::5]
    if name == PART:
        return [_matrix(frame[[fields[0]]], ids, "feature", [fields[0]], False),
                _matrix(frame[[fields[2]]].iloc[::-1], ids[::-1], "feature", [fields[2]], True),
                _matrix(frame[fields[1::2]], ids, "feature", fields[1::2], False)], {}, src
    params = {}
    if name in (DIST, CORR):
        params.update(dim="sample", metric="euclidean" if name == DIST else "pearson")
    if name == GOWER:
        fields = fields + ["species"]
        frame = frame.assign(species=pd.factorize(frame.species, sort=False)[0])
        params["categorical_labels"] = ["species"]
    return [_matrix(frame[fields], ids, "feature", fields, True)], params, src


def _fixture(name, case):
    a = np.asarray(DATA, dtype=float)
    ids, features = IDS[:], FEATURES[:]
    kind = case.split("_")[0]
    if kind == "vectors":
        left, right = a[:, 0:1], a[:, 1:2]
        keys = ids[:]
        if case == "vectors_reverse":
            right, keys = right[::-1], keys[::-1]
        if case == "vectors_missing":
            left[0], right[6] = np.nan, np.nan
        if case in ("vectors_subset", "vectors_disjoint"):
            right, keys = right[2:], keys[2:]
            if case == "vectors_disjoint":
                keys = ["other" + k for k in keys]
        return [_matrix(left, ids, "feature", ["x"], False), _matrix(right, keys, "feature", ["y"], True)], {}
    if kind == "missing":
        a[0, 1:4], a[3, 0], a[5, 2] = np.nan, np.nan, np.nan
    if kind == "reverse":
        a, ids, features = a[::-1, ::-1], ids[::-1], features[::-1]
    if kind == "constant":
        if name == GOWER:
            a[:, 0] = 7
        else:
            a[:2] = 0
    if kind == "tiny":
        a *= 2**-52
    if case == "too_short":
        n = 3 if name == PART else 1
        a, ids = a[:n], ids[:n]
    if case == "singular":
        a[:, 0] = 2 * a[:, 1]
    if case == "univariate":
        a, features = a[:, :1], features[:1]
    transposed = kind == "transpose"
    p = {}
    if name in (DIST, CORR):
        p["dim"] = "sample"
        if (name, case) not in REJECTIONS:
            p["metric"] = case.split("_")[1]
        if case == "limit":
            p["max_positions"] = 4
        if case == "min_valid" or kind == "minimum":
            p["min_valid"] = 1 if case == "min_valid" else 6
    if name == GOWER:
        p["categorical_labels"] = features[:] if case == "categorical" else ["组"]
        if case == "unknown":
            p["categorical_labels"] = ["absent"]
        if case == "disjoint":
            a[0, :2], a[1, 2:] = np.nan, np.nan
    if case == "wrong_axis":
        p["dim" if name in (DIST, CORR) else "sample_dim"] = "unknown"
    if name != PART:
        return [_matrix(a, ids, "feature", features, transposed)], p

    x, y, control = a[:, :2], a[:, 2:4], a[:, 4:]
    if case == "redundant":
        control = np.column_stack([control, 2 * control])
    if case == "two_controls":
        control = np.column_stack([control, np.arange(len(ids))])
    keys = ids[::-1]
    y = y[::-1]
    if case == "wrong_width":
        y = y[:, :1]
    if case == "disjoint":
        keys = ["absent" + k for k in keys]
    if case == "subset":
        keys, y = keys[2:], y[2:]
    return [_matrix(x, ids, "feature", ["x1", "x2"], transposed),
            _matrix(y, keys, "feature", ["y1", "y2"][:y.shape[1]], not transposed),
            _matrix(control, ids, "feature", ["c1", "c2"][:control.shape[1]], transposed)], p


def _table(f):
    import pandas as pd

    def labels(axis):
        return sorted(f.labels[axis], key=f.labels[axis].get)

    table = pd.DataFrame(f.data.copy(), index=labels(f.dims[0]), columns=labels(f.dims[1]))
    return table.T if f.dims[0] == "feature" else table


def _similarity(a, b, method, minimum):
    from scipy import stats
    from scipy.spatial import distance

    keep = np.isfinite(a) & np.isfinite(b)
    x, y = a[keep], b[keep]
    if len(x) < minimum:
        return np.nan
    if method in ("jaccard", "overlap"):
        sx, sy = (set(np.flatnonzero(v > 0)) for v in (x, y))
        if method == "overlap":
            size = min(len(sx), len(sy))
            return len(sx & sy) / size if size else np.nan
        return 1 - distance.jaccard(x > 0, y > 0) if sx or sy else np.nan
    if method == "cosine":
        return 1 - distance.cosine(x, y) if x.any() and y.any() else np.nan
    if np.ptp(x) == 0 or np.ptp(y) == 0:
        return np.nan
    fn = {"pearson": stats.pearsonr, "spearman": stats.spearmanr, "kendall": stats.kendalltau}
    return fn[method](x, y).statistic


def _gower(table, categories):
    import pandas as pd
    from scipy.spatial.distance import cityblock

    blocks = []
    for key, column in table.items():
        if key in categories:
            blocks.append(pd.get_dummies(column, dtype=float) / 2)
        else:
            span = column.max() - column.min()
            blocks.append(((column - column.min()) / (span or 1)).to_frame())
    values = np.zeros((len(table), len(table)))
    for i, j in combinations(range(len(table)), 2):
        both = table.iloc[[i, j]].notna().all().to_numpy()
        if both.any():
            rows = pd.concat([b for b, keep in zip(blocks, both, strict=True) if keep], axis=1)
            value = cityblock(rows.iloc[i], rows.iloc[j]) / both.sum()
        else:
            value = np.nan
        values[i, j] = values[j, i] = value
    return values


def _reference(name, forms, p):
    from scipy import special, stats
    from scipy.spatial import distance
    from statsmodels.regression.linear_model import OLS

    table, *rest = [_table(f) for f in forms]
    samples, fields = list(table.index), list(table.columns)
    n, width = table.shape
    info, axes = dict(missing_code=np.nan), {}
    dims = ["sample", "sample_b"]
    labels = {k: _indexed(samples) for k in dims}
    if name == MAHAL:
        center = table.mean().to_numpy()
        inverse = np.linalg.solve(table.cov().to_numpy(), np.eye(width))
        squared = np.array([distance.mahalanobis(row, center, inverse)**2 for row in table.to_numpy()])
        probs = special.gammaincc(width/2, squared/2)
        values = np.column_stack([squared, probs])
        dims[1] = "statistic"
        labels = dict(sample=_indexed(samples), statistic=_indexed(["distance", "p"]))
        info["method"] = "squared Mahalanobis distance"
        log = dict(n_samples=n, n_features=width, center=center.tolist(), min_p=min(probs),
                   mean_distance=squared.mean(), max_distance=max(squared))
    elif name == GOWER:
        cats = p["categorical_labels"]
        values = _gower(table, cats)
        log = dict(n_samples=n, n_features=width, numeric_features=[k for k in fields if k not in cats],
                   categorical_features=[k for k in fields if k in cats])
    elif name == PART:
        left, right, controls = [t.fillna(t.mean()) for t in (table, *rest)]
        shared = left.index.intersection(right.index).intersection(controls.index)
        rows = []
        for j in range(width):
            design = np.column_stack([np.ones(len(shared)), controls.loc[shared], left.loc[shared].iloc[:, j]])
            fit = OLS(right.loc[shared].iloc[:, j].to_numpy(), design).fit()
            t, df = fit.tvalues[-1], fit.df_resid
            rows.append([t/np.hypot(t, np.sqrt(df)), t, fit.pvalues[-1], df])
        values = np.asarray(rows)
        dims = ["feature", "statistic"]
        labels = dict(feature=_indexed(fields), statistic=_indexed(["r", "t", "p", "df"]))
        info["method"] = "partial_pearson"
        log = dict(n_samples=len(shared), n_features=width, n_covariates=controls.shape[1])
    elif rest:
        paired = table.join(rest[0], how="inner")
        complete = paired.dropna()
        x, y = complete.to_numpy().T
        keys = ["pearson_r", "pearson_p", "spearman_r", "spearman_p", "n"]
        values = np.array([*stats.pearsonr(x, y), *stats.spearmanr(x, y), len(x)])
        dims, labels = ["metric"], dict(metric=_indexed(keys))
        info.update(representation=CORR, mode="vectors", alignment="labels",
                    aligned_labels=list(paired.index), n_pairs=len(x))
        log = dict(dim="metric", metric="vectors", output_dims=dims, n_positions=len(x),
                   alignment="labels", n_pairs=len(x), **dict(zip(keys[:4], values[:4], strict=True)))
    else:
        metric = p["metric"]
        a = table.to_numpy()
        if name == DIST:
            a = np.nan_to_num(a)
            if metric in ("hamming", "jaccard"):
                a = a > 0
            values = distance.squareform(distance.pdist(a, {"manhattan": "cityblock"}.get(metric, metric)))
            if metric == "braycurtis":
                empty = ~a.any(axis=1)
                values[np.ix_(empty, empty)] = 0
            finite = values[np.isfinite(values)]
        else:
            values = np.eye(n)
            for i, j in combinations(range(n), 2):
                values[i, j] = values[j, i] = _similarity(a[i], a[j], metric, p.get("min_valid", 3))
            finite = values[np.isfinite(values) & ~np.eye(n, dtype=bool)]
        info.update(representation="distance" if name == DIST else CORR, origin=samples)
        axes["sample"] = ["origin"]
        log = dict(dim="sample", metric=metric, n_positions=n, output_dims=dims,
                   min=min(finite) if finite.size else None, max=max(finite) if finite.size else None,
                   mean=finite.mean() if finite.size else None)
        if name == CORR:
            log.update(n_finite_pairs=int(finite.size), n_total_pairs=n*(n-1))
    return dict(form=_snapshot(Form(values, dims, labels, info, axes)), log=log)


def _compare(name, expected, actual):
    errors, changed = [], []

    def visit(a, b, path):
        if isinstance(a, dict):
            assert a.keys() == b.keys()
            for k in a:
                visit(a[k], b[k], path + [k])
        elif isinstance(a, list):
            for i, (x, y) in enumerate(zip(a, b, strict=True)):
                visit(x, y, path + [i])
        elif path == ["form", "dtype"]:
            assert (a, b) == ("float64", "float32")
        elif a is None or b is None:
            if a != b:
                changed.append(path)
        elif isinstance(a, (int, float)):
            assert np.isfinite(a) and np.isfinite(b)
            exact = isinstance(a, int) or (path[:2] == ["form", "data"] and (
                (name == PART and path[-1] == 3) or (name == CORR and len(path) == 3 and path[-1] == 4)))
            limit = 0 if exact else TOLERANCE[path[0]]
            delta = abs(a - b)
            errors.append(dict(path=path, absolute=delta, relative=delta/abs(a) if a else None, limit=limit))
        else:
            assert a == b, (path, a, b)

    visit(expected, actual, [])
    violations = [row["path"] for row in errors if row["absolute"] > row["limit"]]
    return dict(values=errors, missingness=changed, out_of_bounds=violations,
                max_abs=max(row["absolute"] for row in errors),
                max_relative_nonzero_reference=max(row["relative"] for row in errors if row["relative"] is not None))


@pytest.mark.parametrize(("name", "case"), CASES)
def test_archived_pairwise(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    if case == "iris":
        forms, params, provenance = _public_pairs(name)
    else:
        forms, params = _fixture(name, case)
        provenance = "Synthetic labeled numeric matrices"
    folder = (SEED / proof["source"]).parent
    proof.update(case=case, input=[_snapshot(f) for f in forms], parameters=deepcopy(params),
                 test_sha256=_sha(Path(__file__)), provenance=provenance,
                 helper_sha256={h + ".py": _sha(folder / (h + ".py")) for h in HELPERS[name]},
                 python=isolated_runtime["python"], runtime_sha256=isolated_runtime["asset_sha256"],
                 wheels=isolated_runtime["wheels"], reference=REFERENCES[name],
                 versions={k: version(k) for k in ("numpy", "scipy", "pandas", "statsmodels")},
                 limitations="Source-only checks. Small labeled inputs. No memory, format or protocol credit. "
                             "Only the archived single-matrix distance and correlation retain sample origin.")
    ctx = _Context(**params)
    if (name, case) in REJECTIONS:
        match = REJECTIONS[name, case]
        with pytest.raises(StepError, match=match) as err:
            step.run(ctx, forms)
        assert not ctx
        proof.update(conclusion="rejected", expected=match, observed=str(err.value))
    else:
        expected = _reference(name, forms, params)
        step.run(ctx, forms)
        assert list(ctx) == [step.name]
        actual = dict(form=_snapshot(ctx[step.name]), log=step.export(ctx))
        errors = _compare(name, expected, actual)
        passed = not (errors["missingness"] or errors["out_of_bounds"])
        proof.update(expected=expected, observed=actual, errors=errors, tolerance=TOLERANCE,
                     metric="Absolute error per value, exact counts, df, labels, metadata and missing positions",
                     conclusion="pass" if passed else "discrepancy")
    assert ctx.step_params == proof["parameters"] and [_snapshot(f) for f in forms] == proof["input"]
    record_property("source_pairwise", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))
    if case in ("tiny_pearson", "tiny_cosine"):
        baseline = _reference(name, *_fixture(name, "ordered_" + params["metric"]))
        assert expected["form"]["data"] == baseline["form"]["data"]
        assert expected["log"]["n_finite_pairs"] == actual["log"]["n_finite_pairs"] == 72
    elif case == "redundant":
        assert name == PART
        baseline = _reference(name, *_fixture(name, "ordered"))
        np.testing.assert_allclose(expected["form"]["data"], baseline["form"]["data"], rtol=0, atol=1e-12)
        assert [r[-1] for r in actual["form"]["data"]] == [6, 6]
    assert proof["conclusion"] != "discrepancy", (name, case)
