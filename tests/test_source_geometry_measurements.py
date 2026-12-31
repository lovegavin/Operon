"""Public multivariate source comparisons. See docs/protocol/operator.md and form-info.md."""

from collections import Counter
from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import special, stats
from scipy.cluster import hierarchy
from scipy.spatial.distance import pdist

from field_observations import BASE, ID, PREDICTORS, observations, predictions
from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _labels, _sha, _source
from test_source_observation_measurements import _compare, _pack, _snap


PCA, LOAD, BOX = "pca", "pca_loadings", "box_cox"
TREE, CLUSTER, CONFUSION = "hierarchical_clustering", "cluster_axis", "confusion_matrix"
AXES = ["sample", "feature"]
EPS = dict(cell_atol=2e-7, cell_rtol=8e-8, diagnostics_atol=2e-10)
INVALID = {
    PCA: ["no_marker", "zero_k", "fractional_k", "empty_column", "constant", "one_row"],
    LOAD: ["zero_k", "fractional_k", "empty_column", "constant", "one_row", "bad_scale", "same_axis"],
    BOX: ["negative", "constant", "empty_column", "bad_lambda", "bad_shift", "same_axis", "overflow"],
    TREE: ["fractional_k", "zero_k", "ward_manhattan", "one_row", "missing", "sentinel", "constant", "same_axis"],
    CLUSTER: ["fractional_k", "zero_k", "too_many", "bad_resolution", "bad_seed", "empty_column", "constant"],
    CONFUSION: ["missing", "sentinel", "three_classes", "invalid_column", "same_axis"],
}
CASES = {
    PCA: ["iris", "transpose", "palmer", "sentinel", "tiny", "constant_column"],
    LOAD: ["iris", "transpose", "palmer", "sentinel", "tiny", "unscaled", "constant_column"],
    BOX: ["iris", "transpose", "palmer", "sentinel", "fixed", "shift", "near_zero", "partial"],
    TREE: ["average", "single", "complete", "ward.D2", "manhattan", "palmer", "transpose"],
    CLUSTER: ["iris", "transpose", "palmer", "sentinel", "hierarchical", "louvain"],
    CONFUSION: ["palmer", "transpose", "fractional", "wide_ids"],
}
REJECTIONS = [(n, c) for n, items in INVALID.items()
              for c in [*items, "wrong_axis", "duplicate", "length", "infinity"]]


def _data(palmer):
    if palmer:
        _, raw, _, _, details = observations("penguins")
        table = raw.set_index(ID)
        return table[PREDICTORS], table.Island, ["mm"]*3, dict(details["source"], key=details["key"])
    src = json.loads((BASE / "expected.json").read_bytes())["iris"]
    path = BASE / src["file"]
    assert _sha(path) == src["sha256"]
    table = pd.read_csv(path, names=src["fields"])
    table.index = [f"iris-{i:03d}" for i in range(1, 151)]
    return table[src["fields"][:-1]], table.species, ["cm"]*4, src


def _classification(case):
    _, raw, _, _, details = observations("penguins")
    table, model = predictions(raw)
    used = table[table["male"].notna() & (table["phase"] == 1)].set_index(ID)
    assert len(used) == 84 and len(model["evaluation"]) == 93
    unknown = table.loc[table.male.isna(), ID].tolist()
    assert len(unknown) == 9 and used.index.tolist() == [k for k in model["evaluation"] if k not in unknown]
    model["excluded_unknown"] = unknown
    assert set(used.index).isdisjoint(model["training"] + model["calibration"])
    pair = pd.DataFrame({"pred": (used["probability_male"] >= .5).astype(int), "truth": used["male"].astype(int)})
    if case == "wide_ids":
        pair += 2**53
    if case == "fractional":
        pair = pair / 8 + .125
    if case in ("missing", "sentinel"):
        pair = pair.astype(float)
        pair.iloc[0, 0] = np.nan
    if case == "three_classes":
        pair.iloc[0, 0] = 2
    src = dict(details["source"], model=model, condition="recorded sex and evaluation split only",
               probabilities=used["probability_male"].tolist(), threshold=.5)
    return pair, used["Island"], ["code"]*2, src


def _input(name, case):
    if name == CONFUSION:
        frame, group, units, src = _classification(case)
    else:
        frame, group, units, src = _data(case in ("palmer", "sentinel"))
    if name == TREE and case == "palmer":
        src.update(excluded=frame.index[frame.isna().any(axis=1)].tolist())
        frame = frame.dropna()
    if case == "one_row":
        frame = frame.iloc[:1]
    if case == "tiny":
        frame = frame * 1e-16
    if case == "constant":
        frame = frame * 0 + 7
    if case in ("empty_column", "constant_column"):
        frame.iloc[:, 0] = np.nan if case == "empty_column" else 4.
    if name != CONFUSION and case in ("missing", "negative", "infinity"):
        frame.iloc[0, 1] = {"missing": np.nan, "negative": -1., "infinity": np.inf}[case]
    elif case == "infinity":
        frame = frame.astype(float)
        frame.iloc[0, 1] = np.inf
    axis = "label" if name == CONFUSION else "feature"
    ids = frame.index.tolist()
    labels = {"sample": dict(reversed(_labels(ids).items())), axis: dict(reversed(_labels(frame.columns).items()))}
    info = dict(missing_code=-999 if case == "sentinel" else np.nan, site=group.loc[ids].tolist(),
                input_unit=units, representation="source", note="public")
    dims = ["sample", axis]
    data = frame.fillna(-999).to_numpy(copy=True) if case == "sentinel" else frame.to_numpy(copy=True)
    if case == "transpose":
        dims.reverse()
        data = data.T.copy()
    f = Form(data, dims, labels, info, {"sample": ["site"], axis: ["input_unit"]})
    if case == "no_marker":
        del f.info["missing_code"]
    if case == "duplicate":
        f.labels["sample"]["alias"] = 0
    if case == "length":
        f.info["site"].pop()
    p = dict(output="result")
    k = {"fractional_k": 2.5, "zero_k": 0, "too_many": len(frame)+1}.get(case, 3 if name in (CLUSTER, TREE) else 2)
    if name == PCA:
        p.update(dim="feature", n_components=k)
    if name == LOAD:
        p.update(n_components=k, scale="false" if case == "bad_scale" else case != "unscaled")
    if name == BOX:
        lambdas = {"shift": 0., "fixed": .5, "near_zero": 1e-11, "overflow": 1000.,
                   "bad_lambda": {frame.columns[0]: "1.1"}, "partial": {frame.columns[0]: -.5}}
        if case in lambdas:
            p["lambdas"] = lambdas[case]
        p["shift"] = True if case == "bad_shift" else .25 if case == "shift" else .0
    if name == TREE:
        p.update(linkage=case if case in ("complete", "single", "ward.D2") else "average",
                 n_clusters=k, metric="manhattan" if case == "manhattan" else "euclidean")
        if case == "ward_manhattan":
            p.update(linkage="ward.D2", metric="manhattan")
    if name == CLUSTER:
        method = "louvain" if case in ("bad_resolution", "louvain") else "hierarchical" if case == "hierarchical" else "kmeans"
        p.update(dim="sample", method=method, random_state=False if case == "bad_seed" else 2718)
        if method != "louvain":
            p["n_clusters"] = k
        else:
            p.update(resolution=-1. if case == "bad_resolution" else 1., n_neighbors=8)
    if name == CONFUSION:
        p.update(true_label="truth", pred_label="absent" if case == "invalid_column" else "pred")
    if case == "same_axis":
        p["label_dim" if name == CONFUSION else "feature_dim"] = "sample"
    if case == "wrong_axis":
        p["dim" if name in (CLUSTER, PCA) else "sample_dim"] = "absent"
    return f, p, frame, dict(src, variant=case, selected=list(frame.columns))


def _derived(f, axis, columns, dim, representation=None):
    info = dict(missing_code=None, note="public")
    if representation:
        info.update(representation=representation)
    field = "site" if axis == "sample" else "input_unit"
    info[field] = deepcopy(f.info[field])
    return dict(dims=[axis, dim], labels={axis: f.labels[axis], dim: _labels(columns)}, info=info,
                axis_info={axis: [field]}, dtype="float32")


def _pca(name, frame, f, p):
    from scipy.linalg import eigh
    from sklearn.decomposition import PCA as PrincipalComponents
    from sklearn.preprocessing import StandardScaler

    scaled = p.get("scale", True)
    z = StandardScaler(with_std=scaled).fit_transform(frame)
    z = np.nan_to_num(z, nan=0.)
    k = p["n_components"]
    model = PrincipalComponents(n_components=k, svd_solver="full").fit(z)
    vals, vecs = eigh(z.T @ z)
    indices = np.argsort(vals)[::-1]
    assert np.all(np.diff(vals[indices][:k+1]) < -1e-8)
    basis = vecs[:, indices[:k]]
    np.testing.assert_allclose(np.abs(basis.T @ model.components_.T), np.eye(k), atol=1e-11, rtol=1e-11)
    log = dict(explained_variance_ratio=model.explained_variance_ratio_.tolist(), n_components=k)
    axis = "sample" if name == PCA else "feature"
    meta = _derived(f, axis, [f"PC{i+1}" for i in range(k)], "component", "scores" if name == PCA else None)
    if name == PCA:
        result = model.transform(z)
        log.update(dim="feature", n_observations=len(z), singular_values=model.singular_values_.tolist())
    else:
        result = model.components_.T
        log.update(scale=scaled, features=frame.columns.tolist())
    return result, meta, log, dict(method="sklearn StandardScaler, zero centered missing cells, PCA(full) and "
                                   "SciPy eigh of the centered cross-product", eigenvalues=vals[indices].tolist())


def _box(frame, f, p):
    values = np.full(frame.shape, np.nan)
    shift, lambdas, counts = p["shift"], {}, {}
    raw = p.get("lambdas", {})
    for col, (key, series) in enumerate(frame.items()):
        selected = series.notna()
        x = series[selected].to_numpy() + shift
        coefficient = raw.get(key) if isinstance(raw, dict) else raw
        if coefficient is None:
            y, coefficient = stats.boxcox(x)
        else:
            y = special.boxcox(x, coefficient)
        values[selected.to_numpy(), col] = y
        lambdas[key], counts[key] = float(coefficient), len(x)
    out = values if f.dims == AXES else values.T
    info = dict(missing_code=None, site=f.info["site"], input_unit=f.info["input_unit"], note="public",
                shift=shift, lambdas=lambdas, n_valid=counts, representation="box_cox")
    meta = dict(dims=f.dims, labels=f.labels, info=info, axis_info=f.axis_info, dtype="float32")
    log = dict(shift=shift, lambdas=lambdas, n_valid=counts, n_features=len(frame.columns), n_samples=len(frame),
               transformed_min=float(np.float32(np.nanmin(out))), transformed_max=float(np.float32(np.nanmax(out))))
    return out, meta, log, dict(method="scipy.stats.boxcox maximum likelihood and scipy.special.boxcox")


def _tree(frame, f, p):
    from sklearn.metrics import adjusted_rand_score

    k = p["n_clusters"]
    metric = "cityblock" if p["metric"] == "manhattan" else "euclidean"
    method = "ward" if p["linkage"] == "ward.D2" else p["linkage"]
    tree = hierarchy.linkage(frame.to_numpy(), metric=metric, method=method)
    assigned = hierarchy.cut_tree(tree, n_clusters=k).ravel()
    coph = hierarchy.cophenet(tree)
    r = float(stats.pearsonr(coph, pdist(frame, metric=metric)).statistic)
    assert adjusted_rand_score(assigned, hierarchy.cut_tree(tree)[:, -k]) == 1.
    log = dict(method=TREE, linkage=p["linkage"], metric=p["metric"], n_clusters=k, n=len(frame),
               n_features=len(frame.columns), labels=assigned.tolist(), heights=tree[:, 2].tolist(),
               merge=[[int(a), int(b), float(h), int(s)] for a, b, h, s in tree], cophenetic_correlation=r)
    meta = _derived(f, "sample", ["cluster"], "cluster", "clusters")
    return assigned[:, None], meta, log, dict(method="SciPy linkage on observations, cut_tree, cophenet and pearsonr")


def _cluster(frame, f, p):
    from sklearn.cluster import KMeans
    from sklearn.impute import SimpleImputer

    data = SimpleImputer(strategy="mean").fit_transform(frame)
    ref = dict(imputation="sklearn.impute.SimpleImputer(mean)")
    if p["method"] == "hierarchical":
        groups = hierarchy.fcluster(hierarchy.ward(pdist(data)), t=p["n_clusters"], criterion="maxclust")
        ref.update(method="scipy.cluster.hierarchy.ward on condensed distances and fcluster")
    elif p["method"] == "louvain":
        import networkx as nx
        from sklearn.neighbors import kneighbors_graph
        a = kneighbors_graph(data, p["n_neighbors"], mode="distance", include_self=False)
        a.data = 1/(a.data + 1e-9)
        graph = nx.from_scipy_sparse_array(a.maximum(a.T))
        assert not nx.number_of_selfloops(graph) and len(graph) == len(data)
        blocks = nx.community.louvain_communities(graph, seed=p["random_state"], resolution=p["resolution"])
        groups = np.empty(len(data), dtype=int)
        for i, block in enumerate(blocks):
            groups[list(block)] = i
        ref.update(method="sklearn.kneighbors_graph excluding self, sparse maximum and NetworkX Louvain",
                   networkx=nx.__version__, edges=graph.number_of_edges(), distance_offset=1e-9)
    else:
        km = KMeans(n_init=10, random_state=p["random_state"], n_clusters=p["n_clusters"]).fit(data)
        groups = km.labels_
        ref.update(method="sklearn.cluster.KMeans.fit.labels_", n_init=10)
    codes = pd.factorize(groups, sort=False)[0]
    counts = Counter(map(str, codes))
    log = dict(dim="sample", method=p["method"], n_clusters=len(counts), n_positions=len(frame),
               n_features=len(frame.columns), cluster_sizes=dict(counts), labels=frame.index.tolist(), clusters=codes.tolist())
    meta = _derived(f, "sample", ["cluster"], "cluster", "clusters")
    return codes[:, None], meta, log, ref


def _confusion(frame):
    from sklearn.metrics import confusion_matrix
    truth = frame.truth.astype(str).tolist()
    pred = frame.pred.astype(str).tolist()
    labels = sorted(set(truth) | set(pred))
    counts = confusion_matrix(truth, pred, labels=labels)
    assert np.array_equal(pd.crosstab(frame.truth, frame.pred).to_numpy(), counts)
    log = dict(classes=labels, n_samples=len(frame), matrix=counts.astype(float).tolist())
    meta = dict(dims=["actual", "predicted"], labels=dict(actual=_labels(labels), predicted=_labels(labels)),
                info=dict(missing_code=None, classes=labels), dtype="float32", axis_info={})
    return counts, meta, log, dict(method="sklearn.metrics.confusion_matrix and pandas.crosstab")


def _reference(name, frame, f, p):
    if name in (PCA, LOAD):
        return _pca(name, frame, f, p)
    if name == TREE:
        return _tree(frame, f, p)
    if name == CLUSTER:
        return _cluster(frame, f, p)
    if name == BOX:
        return _box(frame, f, p)
    assert name == CONFUSION
    return _confusion(frame)


@pytest.mark.parametrize("name,case", [(n, c) for n, items in CASES.items() for c in items] + REJECTIONS)
def test_multivariate_observations(name, case, record_property):
    pytest.importorskip("sklearn")
    step, proof = _source(name)
    f, p, frame, src = _input(name, case)
    ctx = _Context(**deepcopy(p))
    invalid = (name, case) in REJECTIONS
    helpers = ["_metric_common"] if name == CONFUSION else ["_observed_values"]
    if name in (PCA, LOAD):
        helpers.append("_principal_components")
    if name in (CLUSTER, TREE):
        helpers.append("_microbiome")
    folder = (SEED / proof["source"]).parent
    digests = {h: _sha(folder / (h+".py")) for h in helpers}
    if name != CONFUSION:
        digests["metadata.py"] = _sha(SEED.parents[1] / "src/core/forms/metadata.py")
    proof.update(test_sha256=_sha(Path(__file__)), inputs=[_snap(f)], parameters=p, case=case, provenance=src,
                 helper_sha256=digests,
                 tolerance=EPS, versions={k: version(k) for k in ("numpy", "pandas", "scipy", "scikit-learn")},
                 metric="absolute plus relative per finite cell, exact missing positions, classes, counts and metadata; "
                        "one whole-column sign per component; absolute error for diagnostic logs",
                 limitations="Historical source calls. Specified columns, row exclusions and transformations only. "
                             "Classification split and cluster solutions do not establish scientific suitability.")
    try:
        if invalid:
            with pytest.raises((StepError, ValidationError)) as exc:
                step.run(ctx, [f])
            assert not ctx and not ctx.metadata
            proof.update(conclusion="rejected", rejected=dict(case=case, reason=str(exc.value)))
        else:
            f.validate()
            expected, meta, log, ref = _reference(name, frame, deepcopy(f), p)
            proof.update(expected=_pack(dict(form=dict(meta, data=expected), log=log)), reference=ref)
            step.run(ctx, [f])
            assert list(ctx) == ["result"]
            result = ctx["result"]
            result.validate()
            observed = _snap(result)
            exported = step.export(ctx)
            json.dumps(exported, allow_nan=False)
            proof.update(observed=dict(form=deepcopy(observed), log=exported))
            observed.pop("data")
            x = result.data.astype(float)
            assert x.shape == expected.shape and np.array_equal(np.isnan(x), np.isnan(expected))
            assert not np.isinf(x).any()
            if name in (PCA, LOAD):
                signs = np.sign(np.sum(x*expected, axis=0))
                assert np.all(np.abs(signs) == 1)
                proof.update(signs=signs.tolist())
                x *= signs
            if name in (TREE, CLUSTER, CONFUSION):
                np.testing.assert_array_equal(x, expected)
            delta = float(np.nanmax(np.abs(x-expected)))
            proof.update(deviation=dict(cells=delta))
            np.testing.assert_allclose(x, expected, atol=EPS["cell_atol"], rtol=EPS["cell_rtol"], equal_nan=True)
            assert observed == _pack(meta)
            error = _compare(_pack(log), _pack(exported))
            proof["deviation"]["log"] = error
            assert error <= EPS["diagnostics_atol"]
            proof.update(conclusion="matched")
        assert ctx.step_params == p and proof["inputs"] == [_snap(f)]
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:800])
        raise
    finally:
        record_property("source_geometry", json.dumps(proof, allow_nan=False, ensure_ascii=False, sort_keys=True))
