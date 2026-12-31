"""Direct comparisons for original numeric wrappers, scoped by docs/protocol/operator.md."""

from copy import deepcopy
import csv
from importlib import import_module
from importlib.metadata import version
from inspect import signature
import json
from math import isfinite
from pathlib import Path
from statistics import fmean

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_estimator_measurements import _delta
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot


# Class, component label prefix, explicit settings exposed by the original wrapper.
METHODS = {
    "factor_analysis": ("decomposition.FactorAnalysis", "Factor", dict(max_iter=300, random_state=8)),
    "gaussian_random_projection": ("random_projection.GaussianRandomProjection", "GRP", dict(random_state=8)),
    "ica": ("decomposition.FastICA", "IC", dict(whiten="unit-variance", random_state=8, max_iter=1500)),
    "isomap": ("manifold.Isomap", "Isomap", dict(n_neighbors=13)),
    "kernel_pca": ("decomposition.KernelPCA", "KPC", dict(kernel="rbf", gamma=.12, random_state=8)),
    "locally_linear_embedding": ("manifold.LocallyLinearEmbedding", "LLE",
                                 dict(method="standard", n_neighbors=13, random_state=8)),
    "mds": ("manifold.MDS", "MDS", dict(metric=True, random_state=8)),
    "nmf": ("decomposition.NMF", "NMF", dict(init="nndsvda", max_iter=1500, random_state=8)),
    "spectral_embedding": ("manifold.SpectralEmbedding", "SE", dict(affinity="rbf", gamma=.08, random_state=8)),
    "topic_lda": ("decomposition.LatentDirichletAllocation", "Topic",
                  dict(max_iter=6, learning_method="batch", random_state=8)),
    "truncated_svd": ("decomposition.TruncatedSVD", "SVD", dict(random_state=8)),
    "tsne": ("manifold.TSNE", "TSNE", dict(perplexity=6., max_iter=500, random_state=8, learning_rate=40.)),
    "power_transform": ("preprocessing.PowerTransformer", None, dict(method="box-cox", standardize=False)),
    "quantile_transform": ("preprocessing.QuantileTransformer", None,
                           dict(n_quantiles=13, output_distribution="uniform", random_state=8)),
    "agglomerative": ("cluster.AgglomerativeClustering", None, dict(n_clusters=3, linkage="average", metric="manhattan")),
    "birch": ("cluster.Birch", None, dict(threshold=.65, branching_factor=7, n_clusters=3)),
    "dbscan": ("cluster.DBSCAN", None, dict(eps=2., min_samples=3, metric="euclidean")),
    "gaussian_mixture": ("mixture.GaussianMixture", None,
                         dict(n_components=3, covariance_type="diag", max_iter=160, random_state=8)),
    "hdbscan": ("cluster.HDBSCAN", None, dict(min_cluster_size=4, min_samples=3, metric="euclidean",
                                             cluster_selection_method="leaf", cluster_selection_epsilon=.05)),
    "isolation_forest": ("ensemble.IsolationForest", None,
                         dict(n_estimators=17, random_state=8, contamination=.15)),
    "optics": ("cluster.OPTICS", None, dict(min_samples=4, xi=.07, metric="euclidean")),
}
STANDARDIZED = {"factor_analysis", "ica", "isomap", "kernel_pca", "mds", "truncated_svd", "tsne"}
WITH_FEATURE_COUNT = {"ica", "gaussian_random_projection", "locally_linear_embedding",
                      "nmf", "spectral_embedding", "topic_lda"}
CASES = ("ordered", "transposed", "missing")
FORM_ATOL = 3e-5
SUMMARY_ATOL = 1e-9


def _fixture(name, case):
    keys = ["001", "1", "甲", "a,b"] + [f"s_{i}" for i in range(26)]
    features = ["left", "001", "1", "高度"]
    rows = [[(i // 10) * 3 + 1 + ((7 * i) % 17) / 8, 2 + ((i * i + 3 * i) % 19) / 8,
             1 + ((11 * i + 2) % 23) / 8, (2 - i // 10) * 2 + 1 + ((i ** 3 + 5) % 29) / 16]
            for i in range(len(keys))]
    if case == "transposed":
        rows = [r[::-1] for r in rows[::-1]]
        keys.reverse()
        features.reverse()
    if case == "missing":
        for i, j in ((1, 0), (6, 1), (23, 2), (24, 2)):
            rows[i][j] = np.nan
    if case == "single":
        keys, rows = keys[:1], rows[:1]
    if case == "iris":
        from field_observations import BASE

        spec = json.loads((BASE / "expected.json").read_bytes())["iris"]
        path = BASE / spec["file"]
        assert _sha(path) == spec["sha256"]
        with path.open(encoding="ascii", newline="") as stream:
            records = [row for row in csv.reader(stream) if row]
        assert len(records) == 150 and all(len(row) == 5 for row in records)
        rows = [list(map(float, row[:4])) for row in records]
        keys = [f"iris-{i:03d}" for i in range(len(records))]
        features = spec["fields"][:4]
    form = _matrix(rows, keys, "feature", features, case == "transposed")
    _, prefix, settings = METHODS[name]
    options = dict(settings)
    if prefix:
        options["n_components"] = 2
    params = dict(sample_dim="sample", feature_dim="feature", output="measured", **options)
    return form, rows, keys, features, params, options


def _record(record_property, proof, **data):
    folder = SEED / Path(proof["source"]).parent
    record = dict(proof, versions={lib: version(lib) for lib in ("scikit-learn", "scipy", "numpy")},
                  implementation_helpers={"_matrix_common.py": _sha(folder / "_matrix_common.py")},
                  test_sha256=_sha(Path(__file__)), **data)
    record_property("source_unsupervised", json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False))


def _direct_inputs(name, rows, options):
    from sklearn.preprocessing import StandardScaler

    cls, _, _ = METHODS[name]
    mod, attr = cls.split(".")
    constructor = getattr(import_module("sklearn." + mod), attr)
    means = [fmean(x for x in col if isfinite(x)) for col in zip(*rows, strict=True)]
    clean = np.array([[x if isfinite(x) else means[j] for j, x in enumerate(row)] for row in rows])
    if name in STANDARDIZED:
        clean = StandardScaler().fit_transform(clean)
    kwargs = dict(options)
    if name == "mds":
        kwargs.update(n_init=1, max_iter=300)
        if "metric_mds" in signature(constructor).parameters:
            kwargs["metric_mds"] = kwargs.pop("metric")
            kwargs["metric"] = "euclidean"
    if name == "tsne":
        kwargs["init"] = "pca"
    if name == "quantile_transform":
        kwargs["subsample"] = len(rows)
    if name == "hdbscan" and "copy" in signature(constructor).parameters:
        kwargs["copy"] = True
    return constructor, kwargs, clean, dict(column_means=means, standardized=name in STANDARDIZED,
                                            effective_input=clean.tolist())


def _cluster(name, fitted, x, options):
    summary = dict(n_samples=len(x), n_features=x.shape[1])
    if name == "isolation_forest":
        flags = fitted.predict(x) == -1
        summary.update(n_outliers=int(flags.sum()), contamination=options["contamination"])
        return np.column_stack((fitted.score_samples(x), flags)), "result", ["score", "outlier"], summary
    if name == "gaussian_mixture":
        summary.update(n_components=options["n_components"], covariance_type=options["covariance_type"],
                       converged=bool(fitted.converged_), bic=float(fitted.bic(x)), aic=float(fitted.aic(x)))
        values = np.column_stack((fitted.predict(x), fitted.predict_proba(x).max(axis=1)))
        return values, "cluster", ["cluster", "probability"], summary
    labels = fitted.labels_
    summary["n_clusters"] = len(set(labels) - {-1})
    if name == "agglomerative":
        summary.update(linkage=options["linkage"], metric=options["metric"])
    elif name == "birch":
        centers = fitted.subcluster_centers_
        summary.update(n_subclusters=len(centers), subcluster_centers=centers.round(12).tolist(),
                       threshold=options["threshold"], branching_factor=options["branching_factor"],
                       requested_n_clusters=options["n_clusters"])
    else:
        summary.update(n_noise=int(np.count_nonzero(labels == -1)), min_samples=options["min_samples"])
        if name == "dbscan":
            summary.update(eps=options["eps"])
        if name == "hdbscan":
            summary.update(options)
            values = np.column_stack((labels, fitted.probabilities_))
            return values, "statistic", ["cluster", "probability"], summary
        if name == "optics":
            unreachable = np.isinf(fitted.reachability_)
            summary.update(options, max_eps=None, cluster_method="xi", infinite_reachability=int(unreachable.sum()),
                           infinite_core_distances=int(np.isinf(fitted.core_distances_).sum()),
                           ordering=fitted.ordering_.tolist())
            reach = np.where(unreachable, np.nan, fitted.reachability_)
            values = np.column_stack((labels, reach, fitted.core_distances_))
            return values, "statistic", ["cluster", "reachability", "core_distance"], summary
    return labels[:, None], "cluster", ["cluster"], summary


def _predict(name, model, x, options, case, keys, features):
    prefix = METHODS[name][1]
    meta = {"missing_code": None}
    if prefix:
        data = model.fit_transform(x)
        axis = "component"
        names = [prefix + str(j + 1) for j in range(options["n_components"])]
        summary = dict(n_samples=len(x), n_components=len(names))
        if name in WITH_FEATURE_COUNT:
            summary["n_features"] = x.shape[1]
        if name == "tsne":
            summary["perplexity"] = options["perplexity"]
    elif name in {"power_transform", "quantile_transform"}:
        data = model.fit_transform(x)
        axis, names = "feature", features
        summary = dict(n_samples=len(x), n_features=x.shape[1])
        if name == "power_transform":
            summary["method"] = options["method"]
            meta.update(transform="power", method=options["method"])
        else:
            summary["n_quantiles"] = options["n_quantiles"]
            meta.update(transform="quantile", output_distribution=options["output_distribution"])
    else:
        data, axis, names, summary = _cluster(name, model.fit(x), x, options)
    dims = ["sample", axis]
    if axis == "feature" and case == "transposed":
        data, dims = data.T, dims[::-1]
    labels = {"sample": {k: i for i, k in enumerate(keys)}, axis: {k: i for i, k in enumerate(names)}}
    assert np.isfinite(data[~np.isnan(data)]).all()
    expected = dict(data=np.where(np.isnan(data), None, data).tolist(), labels=labels, dims=dims,
                    info=meta, axis_info={}, dtype="float32")
    return expected, summary


@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("case", (*CASES, "iris"))
def test_original_numeric_wrappers_against_direct_calls(name, case, record_property):
    step, proof = _source(name)
    form, rows, keys, features, params, options = _fixture(name, case)
    before = _snapshot(form)
    constructor, kwargs, x, conditions = _direct_inputs(name, rows, options)
    config = dict(case=case, inputs=[before], parameters=params, reference="sklearn." + METHODS[name][0],
                  reference_options=kwargs, conditions=conditions,
                  limitations="Synthetic numeric matrix. The wrapper drops the sample annotation. "
                              "The nonempty columns use the full column mean for NaN. "
                              "Coordinates and label numbers are compared only within a given environment.")
    if case == "iris":
        from field_observations import BASE

        spec = json.loads((BASE / "expected.json").read_bytes())["iris"]
        config.update(provenance=dict(source="UCI Iris, Bezdek", sha256=spec["sha256"], doi=spec["doi"],
                                      units=spec["units"], selection="all four measurements, 150 rows in file order"),
                      limitations="Direct wrapper comparison only. Labels and coordinates apply to this fit. "
                                  "No assessment of species recovery. Sample annotation is dropped.")
    ctx = _Context(**deepcopy(params))
    model = constructor(**kwargs)
    expected, summary = _predict(name, model, x, options, case, keys, features)
    step.run(ctx, [form])
    assert list(ctx) == ["measured"] and before == _snapshot(form)
    output = _snapshot(ctx["measured"])
    actual = step.export(ctx)
    delta = _delta(expected, output)
    log_delta = _delta(summary, actual)
    assert delta <= FORM_ATOL and log_delta <= SUMMARY_ATOL, (delta, log_delta)
    rounded = np.array(expected["data"], dtype=np.float32)
    np.testing.assert_array_equal(ctx["measured"].data, rounded)
    _record(record_property, proof, **config, conclusion="matched", expected=expected, output=output,
            expected_metrics=summary, observed_metrics=actual, metric="maximum_absolute_difference",
            deviation=delta, tolerance=FORM_ATOL, metrics_deviation=log_delta, metrics_tolerance=SUMMARY_ATOL)


@pytest.mark.parametrize("name", METHODS)
def test_original_numeric_wrappers_require_axes_and_multiple_samples(name, record_property):
    cases = {}
    for fault in ("sample_dim", "feature_dim", "single"):
        step, proof = _source(name)
        form, _, _, _, params, _ = _fixture(name, fault)
        if fault != "single":
            params[fault] = "unknown"
        ctx = _Context(**deepcopy(params))
        before = _snapshot(form)
        with pytest.raises(StepError, match="two samples" if fault == "single" else "expected dims") as error:
            step.run(ctx, [form])
        assert not ctx and _snapshot(form) == before
        cases[fault] = dict(inputs=[before], parameters=params, reason=str(error.value))
    _record(record_property, proof, case="invalid", conclusion="rejected", rejected=cases)


def test_original_bounded_optics_distinguishes_infinite_core_and_missing_reachability(record_property):
    """Check both radius-limited distance columns and their separate summary counts."""
    from sklearn.cluster import OPTICS

    form, rows, keys, _, params, options = _fixture("optics", "ordered")
    before = _snapshot(form)
    params["max_eps"] = options["max_eps"] = 1.6
    reference = OPTICS(**options).fit(np.array(rows))
    step, proof = _source("optics")
    ctx = _Context(**deepcopy(params))
    step.run(ctx, [form])
    assert before == _snapshot(form) and list(ctx) == ["measured"]
    result = ctx["measured"]
    output = _snapshot(result)
    assert output["dims"] == ["sample", "statistic"] and output["info"] == {"missing_code": None}
    assert output["labels"]["statistic"] == {"cluster": 0, "reachability": 1, "core_distance": 2}
    assert output["labels"]["sample"] == dict(zip(keys, range(len(keys)), strict=True))
    expected = np.column_stack((reference.labels_, reference.reachability_, reference.core_distances_))
    assert not np.isnan(expected).any() and not np.isneginf(expected).any()
    flags = np.isposinf(expected)
    assert 0 < flags[:, 1].sum() < len(keys) and 0 < flags[:, 2].sum() < len(keys)
    assert np.array_equal(np.isnan(result.data[:, 1]), flags[:, 1])
    assert np.array_equal(np.isnan(result.data), flags)
    assert step.export(ctx)["infinite_core_distances"] == flags[:, 2].sum()
    assert step.export(ctx)["infinite_reachability"] == flags[:, 1].sum()
    error = float(np.max(np.abs(expected[~flags] - result.data[~flags])))
    assert error <= FORM_ATOL
    json.dumps(output, allow_nan=False)
    _record(record_property, proof, case="bounded_radius", conclusion="matched",
            inputs=[before], parameters=params, reference="sklearn.cluster.OPTICS", reference_options=options,
            expected=np.where(flags, None, expected).tolist(), output=output, observed_metrics=step.export(ctx),
            metric="max_abs_finite_cells_and_exact_null_locations", deviation=error, tolerance=FORM_ATOL,
            missing_reachability=[k for k, flag in zip(keys, flags[:, 1], strict=True) if flag],
            infinite_core=[k for k, flag in zip(keys, flags[:, 2], strict=True) if flag],
            strict_json_serializable=True,
            limitations="Unreachable distances and missing cells both serialize to null. "
                        "Separate counts remain in the summary for this bounded-radius example.")
