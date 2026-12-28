"""Independent, source-only matrix checks under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
import json
import math
from pathlib import Path
import statistics

import numpy as np
import pandas as pd
import pytest

from scripts.build_official_library import SEED
from src.core import Form, StepError
from test_seed_observation_statistics import _Context
from test_source_axis_projection import _compare, _frame, _mapping
from test_source_file_measurements import _sha, _source
from test_source_regression_diagnostics import isolated_runtime
from test_source_table_combinations import _dump, _expected


ROWS = ["001", "1", "南", "q\t4", "a,b", "终"]
COLS = ["01", "1", "西", "tail"]
VALUES = [[2, 0, 1, 4], [5, 3, 1, 7], [0, 4, 2, 1], [9, 1, 6, 2], [5, 2, 4, 8], [3, 2, 1, 9]]
STATS = ["mean", "sum", "min", "max", "var", "std", "median", "count", "nonzero"]
RANK = ["mean", "sum", "max", "variance", "std", "abs_mean", "nonzero"]
NORMAL = ["cpm", "total", "zscore", "quantile", "median_of_ratios"]
METHODS = {
    "filter_min": "pandas.Series.map using exact Python comparisons, DataFrame.sum and loc",
    "rank_axis": "Python statistics and pandas.Series.sort_values (stable, undefined last)",
    "reduce_axis": "Python statistics population moments, math.fsum and exact integer summaries",
    "normalize": "pandas ordinal ranks, Python statistics geometric means, SciPy zscore or pandas row sums",
    "log_transform": "math.log1p and pandas linear quantiles with missing cells excluded",
    "reduce": "SciPy gesvd on centered observations, including original points behind Euclidean distances",
}
INVALID = {
    "filter_min": {"no_dim": "is required", "unknown": "is not present", "none": "every position",
                   "zero": "must be >= 1"},
    "rank_axis": {"no_dim": "is required", "unknown": "not present", "stat": "must be one of",
                  "none": "no positions survived", "zero": "must be >= 1", "invalid": "at least one",
                  "all_missing": "no finite values"},
    "reduce_axis": {"no_dim": "is required", "unknown": "not present", "blank": "non-empty",
                    "stat": "unknown statistic", "duplicate": "duplicate statistic"},
    "normalize": {"no_dim": "is required", "unknown": "is not present", "stat": "must be one of",
                  "zero": "target_sum", "empty_row": "zero total", "no_ranks": "no valid values",
                  "no_ratio": "no gene has all-positive"},
    "log_transform": {"zero": "pseudocount", "bad_base": "base must be", "bad_text": "base string"},
    "reduce": {"no_dim": "is required", "unknown": "not present", "stat": "must be one of",
               "zero": "must be >= 1", "not_square": "must be a square", "not_aligned": "must be a square",
               "not_features": "use method='pcoa'", "no_variation": "no positive eigenvalues"},
}
STANDARD = ["base", "transposed", "reverse_map", "reversed", "nan", "missing_code"]
CASES = {
    "filter_min": {"minimum": [*STANDARD, "default", "all_pass", "edge", "integer", "empty_record"]},
    "rank_axis": {m: [*STANDARD, "ascending", "ties", "both", "threshold", "cutoff",
                      *(["empty_low", "empty_high"] if m not in ("sum", "nonzero") else []),
                      *(["integer"] if m in ("sum", "max") else [])] for m in RANK},
    "reduce_axis": {"summary": [*STANDARD, "integer", "empty_record", "all_null", "prior", "one", "permuted"]},
    "log_transform": {m: [*STANDARD, "empty_record", "all_null", "prior", "small", "shift"]
                      for m in ("2", "10", "e")},
    "normalize": {m: [*STANDARD, "prior", *(["target"] if m == "cpm" else []),
                      *(["small", "constant"] if m == "zscore" else [])] for m in NORMAL},
    "reduce": {"pca": [*STANDARD, "prior", "center", "constant", "one", "empty_record"],
               "pcoa": ["base", "reverse_map", "reversed", "one", "scaled", "small"]},
}
PROBES = [(name, mode, case) for name, modes in CASES.items()
          for mode, cases in [*modes.items(), ("invalid", INVALID[name])] for case in cases]
# Derived Forms use float32. Nulls, counts, original values, integer reductions
# and all label/annotation fields compare exactly. Never rescale a data set.
TOLERANCE = dict(derived=[2e-7, 2e-6], log=[2e-10, 2e-10], small=[1e-28, 2e-6], exact=[0, 0])


def _options(name, mode, case):
    params = dict(dim="sample", output="checked")
    if name == "filter_min":
        limits = {"default": {}, "all_pass": dict(min_value=0), "none": dict(min_value=30),
                  "edge": dict(min_value=5, min_samples=1), "zero": dict(min_samples=0),
                  "integer": dict(min_value=2**53 + 1)}
        params.update(limits.get(case, dict(min_value=3, min_samples=2)))
    elif name == "rank_axis":
        params.update(by="bad" if case == "stat" else "mean" if mode == "invalid" else mode,
                      descending=case not in ("ascending", "empty_low"), keep_ties=case == "ties")
        if case not in ("threshold", "invalid"):
            params["top_n"] = 0 if case == "zero" else 1 if case in ("cutoff", "ties", "integer") else 3
        if case in ("threshold", "both", "none"):
            params["min_value"] = 100 if case == "none" else 3
    elif name == "reduce_axis":
        params.update(dim="feature", stats={"blank": [], "one": "mean", "stat": "unknown", "permuted": STATS[::-1],
                                            "duplicate": ["mean", "mean"]}.get(case, STATS.copy()))
    elif name == "log_transform":
        del params["dim"]
        params["base"] = {"bad_base": 1, "bad_text": "other"}.get(case, "e" if mode == "e" else 10 if mode == "10" else 2)
        if case in ("zero", "shift"):
            params["pseudocount"] = 0 if case == "zero" else 0.25
    elif name == "normalize":
        params["method"] = {"no_ranks": "quantile", "no_ratio": "median_of_ratios", "stat": "bad"}.get(
            case, "cpm" if mode == "invalid" else mode)
        if case in ("zero", "target"):
            params["target_sum"] = 0 if case == "zero" else 137
    else:
        use_distances = mode == "pcoa" or case in ("not_square", "not_aligned", "no_variation")
        params.update(dim="sample" if use_distances or case == "not_features" else "feature",
                      method="pcoa" if use_distances else "bad" if case == "stat" else "pca",
                      standardize=case != "center", n_components=0 if case == "zero" else 1 if case == "one" else 2)
    if case == "no_dim":
        del params["dim"]
    if case == "unknown":
        params["dim"] = "unbound"
    return params


def _fixture(name, mode, case):
    from scipy.spatial.distance import pdist, squareform

    rows, cols, data = ROWS.copy(), COLS.copy(), np.array(VALUES, dtype=float)
    if name == "rank_axis":
        data[0, 2] = -2
        if case in ("ties", "cutoff"):
            data[1:4] = [1, 3, 38, 7]
            data[[0, 4, 5], 0] = 0
    if case in ("nan", "missing_code"):
        data[3, 1] = data[2, 3] = np.nan
    if case in ("empty_record", "empty_low", "empty_high", "empty_row", "no_ranks"):
        data[2, :] = np.nan
    if case in ("all_null", "all_missing"):
        data[:] = np.nan
    if case == "no_ratio":
        data[0] = 0
    if case == "constant":
        if name == "normalize":
            data[3] = 4
        else:
            data[:, 3] = 4
    if case == "integer":
        data = data.astype(np.int64)
        power = 24 if name == "reduce_axis" else 53
        data[:2] = [[2**power, 0, 0, 0], [2**power + 1, 0, 0, 0]]
    if case == "small":
        data *= 1e-6 if name == "reduce" else 1e-18
    if case == "scaled":
        data *= 4000
    if case == "reversed":
        rows.reverse()
        data = data[::-1].copy()
    info = dict(missing_code=np.nan, representation="measured", source_id=rows.copy(),
                batch=[["甲", "乙", "甲"][ROWS.index(x) % 3] for x in rows],
                unit=["mm", "s", "ms", "m"], encoders={"sample": {"batch": {"甲": 0, "乙": 1}}})
    if case == "prior":
        data = pd.DataFrame(data).rank(axis=1, method="first").to_numpy()
        info.update(transform="rank", method="ordinal", normal_score=False)
    if case == "missing_code":
        info["missing_code"] = -999
        data[np.isnan(data)] = -999
    axes = {"sample": ["batch", "source_id"], "feature": ["unit"]}
    dims = ["sample", "feature"]
    points = None
    if mode == "pcoa" or case in ("not_features", "not_aligned", "no_variation"):
        if case == "no_variation":
            data[:] = 0
        points = data.tolist()
        data = squareform(pdist(data, "euclidean"))
        dims[1] = "sample_b"
        cols = rows[::-1] if case == "not_aligned" else rows.copy()
        del info["unit"], axes["feature"]
        info["representation"] = "distances"
    labels = {dims[0]: _mapping(rows, case == "reverse_map"), dims[1]: _mapping(cols, case == "reverse_map")}
    if case == "transposed":
        dims.reverse()
        data = data.T.copy()
    return Form(data, dims, labels, info, axes), points


def _result(form, frame, log, keys, representation=None):
    info, axes = deepcopy(form.info), deepcopy(form.axis_info)
    if representation:
        for key in ("transform", "normal_score", "method"):
            info.pop(key, None)
        info.update(representation=representation, missing_code=None)
    elif math.isnan(info["missing_code"]):
        info["missing_code"] = None
    for axis, fields in form.axis_info.items():
        labels = next((idx for idx in frame.axes if idx.name == axis), None)
        if labels is None:
            del axes[axis]
            for field in fields:
                del info[field]
        else:
            for field in fields:
                source = info[field]
                info[field] = [source[form.labels[axis][i]] for i in labels]
    return dict(form=_expected(frame, [a.name for a in frame.axes], info, axes),
                log=log, metadata={k: log[k] for k in keys.split()})


def _summary(row, stat):
    values = row.dropna().tolist()
    if stat == "count":
        return len(values)
    if stat == "nonzero":
        return sum(v != 0 for v in values)
    if stat == "sum":
        return sum(values) if all(type(v) is int for v in values) else math.fsum(values)
    if not values:
        return None
    if stat == "abs_mean":
        return statistics.mean(map(abs, values))
    return {"mean": statistics.mean, "median": statistics.median, "min": min, "max": max,
            "var": statistics.pvariance, "variance": statistics.pvariance, "std": statistics.pstdev}[stat](values)


def _select(form, data, frame, params, rank):
    ids = data.index
    if rank:
        method, top, threshold = params["by"], params.get("top_n"), params.get("min_value")
        reverse, ties = params["descending"], params["keep_ties"]
        stats = {label: _summary(row, method) for label, row in data.iterrows()}
        order = pd.Series(stats, dtype=object).sort_values(ascending=not reverse, kind="stable").dropna()
        chosen = order
        if top is not None:
            chosen = order.iloc[:top]
            if ties and len(chosen):
                chosen = order[order.ge(chosen.iloc[-1]) if reverse else order.le(chosen.iloc[-1])]
        if threshold is not None:
            chosen = chosen[chosen.ge(threshold) if reverse else chosen.le(threshold)]
        keep = ids.isin(chosen.index)
        log = dict(by=method, descending=reverse, keep_ties=ties, top_n=top, min_value=threshold,
                   stat_by_label=stats, top_ranked_labels=order.index[:top].tolist())
        keys = "dim by n_before n_after"
    else:
        minimum, hits = params.get("min_value", 1), params.get("min_samples", 1)
        mask = data.apply(lambda column: column.map(lambda v: bool(pd.notna(v) and v >= minimum)))
        keep = mask.sum(axis=1).ge(hits).to_numpy()
        log = dict(min_value=minimum, min_samples=hits)
        keys = "dim min_value min_samples n_before n_after n_removed"
    kept, dropped = ids[keep].tolist(), ids[~keep].tolist()
    log.update(dim="sample", n_before=len(ids), n_after=len(kept), n_removed=len(dropped),
               kept_labels=kept, dropped_labels=dropped)
    result = frame.loc[kept] if form.dims[0] == "sample" else frame.loc[:, kept]
    return _result(form, result, log, keys)


def _reduce_axis(form, data, params):
    names = params["stats"]
    if isinstance(names, str):
        names = [names]
    values = [[_summary(row, key) for key in names] for _, row in data.iterrows()]
    output = pd.DataFrame(values, index=data.index, columns=pd.Index(names, name="statistic"), dtype=object)
    log = dict(dim="feature", stats=names, n_reduced=len(data.columns), n_outer=len(data.index),
               input_dims=form.dims, input_shape=list(form.data.shape), output_dims=["sample", "statistic"],
               output_shape=list(output.shape))
    return _result(form, output, log, "dim stats n_reduced n_outer", "summary")


def _moments(values, quantiles=False):
    data = pd.Series(values, dtype=float).dropna()
    names = ["min", "max", "mean", "std"]
    result = {k: _summary(data, k) for k in names}
    if quantiles:
        for q in (25, 50, 75):
            result["q" + str(q)] = float(data.quantile(q / 100, interpolation="linear")) if len(data) else None
    else:
        result["sum"] = math.fsum(data)
    return result


def _normalize(data, params):
    from scipy.stats import zscore

    method = params["method"]
    target = params.get("target_sum", 1_000_000) if method == "cpm" else None
    factors = None
    if method == "quantile":
        # All test rows have distinct valid entries. The historical rule
        # caps the rank at the smallest number of observed cells in a row.
        depth = int(data.count(axis=1).min())
        ordered = [sorted(row.dropna())[:depth] for _, row in data.iterrows()]
        means = {i: statistics.mean(values) for i, values in enumerate(zip(*ordered, strict=True), 1)}
        derived = data.rank(axis=1).clip(upper=depth).apply(lambda column: column.map(means))
    elif method == "zscore":
        def standard(row):
            good = row.dropna()
            if good.nunique() == 1:
                return row * 0
            return pd.Series(zscore(row.to_numpy(), ddof=0, nan_policy="omit"), index=row.index)
        derived = data.apply(standard, axis=1)
    else:
        if method == "median_of_ratios":
            eligible = data.loc[:, data.min(axis=0).gt(0)]
            means = eligible.apply(lambda col: statistics.geometric_mean(col.dropna()))
            factors = eligible.div(means, axis=1).median(axis=1)
        else:
            factors = data.sum(axis=1) / (target or 1)
        derived = data.div(factors, axis=0)
    per_sample = {}
    for label in data.index:
        row = {key + "_" + when: value for when, table in (("before", data), ("after", derived))
               for key, value in _moments(table.loc[label]).items()}
        if factors is not None:
            row["size_factor"] = float(factors[label])
        per_sample[label] = row
    log = dict(method=method, dim="sample", target_sum=target, n_samples=len(data), per_sample=per_sample)
    return derived, log, "method dim n_samples", "normalize"


def _log(data, params):
    base_input = params["base"]
    base = math.e if base_input == "e" else float(base_input)
    shift = float(params.get("pseudocount", 1))
    derived = data.apply(lambda col: col.map(lambda x: (math.log1p(x / shift) + math.log(shift)) / math.log(base)))
    missing = int(data.isna().sum().sum())
    log = dict(base_input=base_input, base=base, pseudocount=shift,
               formula=f"log_{base:g}(x + {shift:g})", n_missing=missing, n_valid=data.size - missing,
               before=_moments(data.to_numpy().ravel(), True), after=_moments(derived.to_numpy().ravel(), True))
    return derived, log, "base pseudocount n_valid n_missing", "log_transform"


def _canonical(values):
    # Only whole-column sign flips are allowed, applied separately to
    # reference and observed components. Never reorder samples or components.
    scores = np.asarray(values, dtype=float)
    anchors = np.argmax(abs(scores), axis=0)
    return (scores * np.sign(scores[anchors, np.arange(scores.shape[1])])).tolist()


def _components(form, data, params, points):
    from scipy.linalg import svd

    matrix = pd.DataFrame(points, index=data.index) if points is not None else data
    centered = matrix - matrix.mean()
    if points is None and params["standardize"]:
        centered = centered / matrix.std(ddof=0).replace(0, 1)
    left, singular, _ = svd(centered.fillna(0).to_numpy(), full_matrices=False, lapack_driver="gesvd")
    count = params["n_components"]
    assert all(singular[i] > 1.01 * singular[i + 1] for i in range(count))
    weights = singular**2
    names = [("PCo" if points is not None else "PC") + str(i + 1) for i in range(count)]
    output = pd.DataFrame(left[:, :count] * singular[:count], index=data.index,
                          columns=pd.Index(names, name="component"))
    log = dict(dim=params["dim"], method=params["method"], n_observations=len(data), n_components=count,
               input_kind="distance" if points is not None else "features",
               explained_variance_ratio=(weights[:count] / weights.sum()).tolist())
    return _result(form, output, log, "method dim n_components", "scores")


def _reference(name, form, params, points):
    frame = _frame(form)
    swap = form.dims[0] != "sample"
    data = frame.T if swap else frame
    if not math.isnan(form.info["missing_code"]):
        data = data.replace(form.info["missing_code"], np.nan)
    if name in ("rank_axis", "filter_min"):
        return _select(form, data, frame, params, name == "rank_axis")
    if name == "reduce_axis":
        return _reduce_axis(form, data, params)
    if name == "reduce":
        return _components(form, data, params, points)
    function = _log if name == "log_transform" else _normalize
    derived, log, keys, representation = function(data, params)
    return _result(form, derived.T if swap else derived, log, keys, representation)


def _rule(name, case, expected, path):
    if path[:2] == ["form", "data"]:
        if name in ("rank_axis", "filter_min"):
            return "exact"
        if name == "reduce_axis":
            key = expected["form"]["labels"]["statistic"]
            if path[-1] in {key.get(k) for k in ("count", "nonzero")}:
                return "exact"
            if case == "integer" and path[-1] in {key[k] for k in ("min", "max", "sum")}:
                return "exact"
        return "small" if name == "log_transform" and case == "small" else "derived"
    if path[0] == "log":
        if name == "normalize" and path[1] == "per_sample":
            return "log"
        if name == "reduce" and path[1] == "explained_variance_ratio":
            return "log"
        if (name == "rank_axis" and path[1] == "stat_by_label" and case != "integer"
                and expected["log"]["by"] not in ("sum", "max", "nonzero")):
            return "log"
        if name == "log_transform" and path[1] in ("before", "after"):
            if path[1] == "after":
                return "small" if case == "small" else "derived"
            return "log"
    return "exact"


def _measure(name, case, expected, actual):
    reference, observed = deepcopy(expected), deepcopy(actual)
    if name == "reduce" and "form" in observed:
        for item in (reference, observed):
            item["form"]["data"] = _canonical(item["form"]["data"])
    errors, deviations = [], []
    for d in _compare(reference, observed):
        if "absolute" in d:
            rule = _rule(name, case, expected, d["path"])
            atol, rtol = TOLERANCE[rule]
            limit = atol + rtol * abs(d["expected"])
            d.update(rule=rule, limit=limit)
            deviations.append(d)
            if d["absolute"] <= limit:
                continue
        errors.append(d)
    return errors, deviations


def _check_source(name, mode, case, state, expected, actual, errors):
    # Keep the observed source behavior separate from the reference verdict.
    paths = [e["path"] for e in errors]
    if mode == "invalid":
        assert state == "rejected"
        return
    if case == "prior":
        assert paths == [["form", "info", k] for k in ("method", "normal_score", "transform")]
        assert [e["observed"] for e in errors] == ["ordinal", False, "rank"]
    elif case == "integer" and name == "reduce_axis":
        assert paths == [["form", "data", 1, k] for k in (1, 3)]
        assert all(e["expected"] == 2**24 + 1 and e["observed"] == 2**24 for e in errors)
    elif case == "integer":
        assert expected["log"]["kept_labels"] == ["1"]
        if name == "filter_min":
            assert actual["log"]["kept_labels"] == ["001", "1"] and len(errors) == 21
            assert actual["log"]["min_value"] == 2**53
        else:
            assert actual["log"]["kept_labels"] == ["001"] and len(errors) == 9
            assert actual["log"]["stat_by_label"]["1"] == 2**53
    elif case == "empty_low":
        order = expected["log"]["top_ranked_labels"]
        assert len(errors) == (14 if mode == "max" else 13)
        assert actual["log"]["top_ranked_labels"] == ["南", *order[:-1]]
        assert actual["log"]["stat_by_label"]["南"] is None
        assert "南" in actual["log"]["kept_labels"] and "南" not in expected["log"]["kept_labels"]
    elif name == "log_transform" and case == "missing_code":
        assert paths == [["log", "before", key] for key in ("mean", "min", "q25", "q50", "std")]
        assert actual["log"]["before"]["min"] == -999
    elif case == "small" and name == "log_transform":
        assert len(errors) == 28 and all(e["observed"] == 0 and e["relative"] == 1 for e in errors)
        assert all(v == 0 for row in actual["form"]["data"] for v in row)
    elif case == "small" and name == "normalize":
        assert len(errors) == 42 and sum(path[:2] == ["form", "data"] for path in paths) == 24
        for key, row in actual["log"]["per_sample"].items():
            assert 0 < row["std_after"] < 1e-16
            assert math.isclose(expected["log"]["per_sample"][key]["std_after"], 1)
    elif case == "small" and name == "reduce":
        assert actual["exception"] == "StepError" and "no positive eigenvalues" in actual["reason"]
        assert len(errors) == 5 and expected["log"]["n_components"] == 2
    else:
        assert state == "pass", errors
        return
    assert state == "discrepancy"


@pytest.mark.parametrize("name,mode,case", PROBES)
def test_matrix_statistics(name, mode, case, isolated_runtime, record_property):
    import scipy

    step, proof = _source(name)
    step.name = name
    params = _options(name, mode, case)
    ctx = _Context(**deepcopy(params))
    form, points = _fixture(name, mode, case)
    before, dtype = _dump(form), str(form.data.dtype)
    iteration = {k: list(v) for k, v in form.labels.items()}
    errors, deviations = [], []
    if mode == "invalid":
        expected = dict(reject=INVALID[name][case])
        with pytest.raises(StepError) as exc:
            step.run(ctx, [form])
        assert expected["reject"] in str(exc.value) and not ctx and not ctx.metadata
        actual = dict(exception=type(exc.value).__name__, reason=str(exc.value))
        state = "rejected"
    else:
        expected = deepcopy(_reference(name, form, params, points))
        try:
            step.run(ctx, [form])
        except StepError as exc:
            assert not ctx and not ctx.metadata
            actual = dict(exception=type(exc).__name__, reason=str(exc))
        else:
            assert list(ctx) == ["checked"] and set(ctx.metadata) == {name} and list(ctx.metadata[name]) == ["checked"]
            actual = dict(form=_dump(ctx["checked"]), log=step.export(ctx), metadata=ctx.metadata[name]["checked"])
        errors, deviations = _measure(name, case, expected, actual)
        state = "discrepancy" if errors else "pass"
    assert before == _dump(form) and str(form.data.dtype) == dtype and ctx.step_params == params
    assert iteration == {k: list(v) for k, v in form.labels.items()}
    helpers = ["src/core/forms/form.py", "src/core/forms/metadata.py", "tests/test_source_axis_projection.py",
               "tests/test_source_file_measurements.py", "tests/test_source_regression_diagnostics.py",
               "tests/test_seed_observation_statistics.py", "tests/test_source_table_combinations.py"]
    if name in ("rank_axis", "reduce_axis"):
        helpers.append("library/seed/src/task/step/steps/_axis_contracts.py")
    if name in ("reduce_axis", "reduce"):
        helpers.append("library/seed/src/task/step/steps/_microbiome.py")
    root = SEED.parents[1]
    proof.update(mode=mode, case=case, parameters=params, inputs=[before], input_dtypes=[dtype],
                 label_iteration=[iteration], original_points=points, test_sha256=_sha(Path(__file__)),
                 versions=dict(numpy=np.__version__, pandas=pd.__version__, scipy=scipy.__version__),
                 environment=isolated_runtime, helpers={k: _sha(root / k) for k in helpers}, reference=METHODS[name],
                 provenance="Synthetic labeled 2D matrices. Euclidean distances from scipy.spatial.distance.pdist.",
                 tolerance=TOLERANCE, metric="Absolute plus relative times absolute reference. Exact original cells, "
                 "counts, missingness and metadata. Component signs by largest absolute score. All nonzero deltas saved.",
                 limitations="Historical source only, small 2D inputs. No arbitrary rank, quantile ties, stochastic "
                 "embedding, non-Euclidean dissimilarities or repeated singular values.",
                 expected=expected, observed=actual, numerical_differences=deviations,
                 errors=errors, deviation=len(errors), conclusion=state)
    record_property("source_matrix", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
    _check_source(name, mode, case, state, expected, actual, errors)
