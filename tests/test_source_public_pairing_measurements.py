"""Paired public-source measurements. See docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.stats import kendalltau
from statsmodels.stats.dist_dependence_measures import distance_correlation

from field_observations import ID, MASS, PREDICTORS, observations
from scripts.build_official_library import SEED
from src.core import StepError, ValidationError
from src.core.encoding import LabelEncoder
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _labels, _sha, _source
from test_source_geometry_measurements import _data
from test_source_observation_measurements import _compare, _pack, _snap
from test_source_partition_measurements import _matrix


TAU, DIST, MI = "kendall_tau", "distance_correlation", "mutual_information"
METHODS = (TAU, DIST, MI)
TOL = dict(cell_atol=1e-12, cell_rtol=7e-8, log_atol=5e-12)
VALID = [(k, case) for k in METHODS for case in ("iris", "palmer", "marker", "subset", "transposed")]
VALID += [(MI, case) for case in ("classification", "encoded", "fractional", "wide", "target_marker")]
VALID += [(DIST, case) for case in ("tiny", "large")]
INVALID = [(k, case) for k in METHODS for case in (
    "duplicate_x", "duplicate_y", "short_x", "short_y", "inf_x", "inf_y", "no_marker_x", "no_marker_y",
    "wrong_marker_x", "wrong_marker_y", "same_dim_x", "same_dim_y", "misaligned_x", "misaligned_y")]
INVALID += [(MI, case) for case in ("bad_task", "unknown_code", "fractional_code", "negative_seed", "float_seed",
                                    "zero_k", "float_k", "k_too_large", "missing_target", "one_class",
                                    "no_feature_values", "unknown_target", "all_unique_classes")]
INVALID += [(DIST, "no_feature_values"), (TAU, "short_both"), (DIST, "short_both")]


def _prepare(name, case):
    if case in ("palmer", "marker", "target_marker"):
        _, raw, _, _, details = observations("penguins")
        frame = raw.set_index(ID)
        left, right = frame[PREDICTORS[:2]].copy(), frame[[PREDICTORS[2], MASS]].copy()
        source = dict(details["source"], key=details["key"])
    else:
        frame, labels, _, source = _data(False)
        left, right = frame.iloc[:, :2].copy(), frame.iloc[:, 2:].copy()
    source.update(features=list(left), responses=list(right), target_alignment="sample labels, not insertion order")
    p = dict(output="result")
    axis = "response"
    params = {TAU: ("feature_x", "feature_y"), DIST: ("x_feature_dim", "y_feature_dim"),
              MI: ("feature_dim", "label_dim")}[name]
    encoder = None
    if name == MI:
        task = "regression"
        if case in ("classification", "encoded", "fractional", "wide", "unknown_code", "fractional_code",
                    "one_class", "all_unique_classes"):
            task = "classification"
            codes, levels = pd.factorize(labels, sort=True)
            source.update(class_labels=levels.tolist(), derived="factorize Iris species sorted by name")
            if case == "fractional":
                codes = codes / 8 + .125
            if case == "wide":
                codes = codes + 2**53
            if case in ("encoded", "unknown_code", "fractional_code"):
                encoder = LabelEncoder()
                codes = encoder.fit_transform(labels).astype(float)
            if case == "one_class":
                codes[:] = 1
            if case == "all_unique_classes":
                codes = np.arange(len(left))
            right = pd.DataFrame({"species": codes}, index=left.index)
        p.update(target_label=right.columns[-1], n_neighbors=3, random_state=13, task=task)
        if case == "target_marker":
            right.iloc[12, -1] = np.nan
        if case == "missing_target":
            del p["target_label"]
        p.update(dict(bad_task=dict(task="unknown"), negative_seed=dict(random_state=-1),
                      float_seed=dict(random_state=1.5), float_k=dict(n_neighbors=2.5),
                      zero_k=dict(n_neighbors=0), k_too_large=dict(n_neighbors=len(left)),
                      unknown_target=dict(target_label="absent")).get(case, {}))
    p.update({params[0]: "feature", params[1]: axis})
    if case == "subset":
        left.iloc[2, 0] = np.nan
        left.iloc[-1, 0] = 1e5
        right = right.iloc[:-12]
        source.update(perturbation="First feature missing in row 3, 100000 in final unmatched row. "
                                   "Last twelve IDs removed on right before matching.")
    if case in ("tiny", "large"):
        source.update(multiplier=1e-120 if case == "tiny" else 1e120)
        left *= source["multiplier"]
        right *= source["multiplier"]
    if case in ("short_x", "short_both"):
        left = left.iloc[:2]
    if case in ("short_y", "short_both"):
        right = right.iloc[:2]
    if case == "no_feature_values":
        left.iloc[:, 0] = np.nan
    if case != "short_both":
        right = right.iloc[::-1]
    forms = [_matrix(left.values, left.index.tolist(), "feature", list(left), case != "transposed"),
             _matrix(right.values, right.index.tolist(), axis, list(right), case == "transposed")]
    if case == "wide":
        forms[1].data = right.to_numpy(dtype=np.int64)
    if encoder is not None:
        forms[1].info["encoders"] = {axis: {"species": encoder}}
    if case in ("unknown_code", "fractional_code"):
        forms[1].data[0, 0] = 19 if case == "unknown_code" else .25
    if case in ("marker", "target_marker"):
        for f in forms:
            f.data[np.isnan(f.data)] = -999.
            f.info["missing_code"] = -999.
    for i, side in enumerate(("x", "y")):
        f = forms[i]
        if case == "duplicate_" + side:
            f.labels["sample"][next(iter(f.labels["sample"]))] = 0
        if case == "inf_" + side:
            f.data[0, -1] = np.inf
        if case == "no_marker_" + side:
            del f.info["missing_code"]
        if case == "wrong_marker_" + side:
            f.info["missing_code"] = "absent"
        if case == "same_dim_" + side:
            p[params[i]] = "sample"
        if case == "misaligned_" + side:
            f.info["origin"].pop()
    return forms, p, left, right, source


def _reference(name, p, left, right, source):
    ids = left.index.intersection(right.index, sort=False)
    a, b = left.loc[ids], right.loc[ids]
    details = dict(shared=ids.tolist())
    meta = dict(dtype="float32", info=dict(missing_code=None), axis_info={})
    if name == TAU:
        def tau(u, v):
            valid = (u.notna() & v.notna())
            x, y = u[valid].to_numpy(), v[valid].to_numpy()
            i, j = np.triu_indices(len(x), 1)
            sx, sy = np.sign(x[i]-x[j]), np.sign(y[i]-y[j])
            val = float(np.dot(sx, sy) / (np.linalg.norm(sx)*np.linalg.norm(sy)))
            assert abs(val-kendalltau(x, y, variant="b").statistic) <= TOL["log_atol"]
            return val
        data = [[tau(a[x], b[y]) for y in b] for x in a]
        meta.update(dims=["feature", "response"], labels=dict(feature=_labels(a), response=_labels(b)))
        log = dict(n_x=len(a.columns), n_y=len(b.columns), tau=data)
        method = "Direct concordance enumeration and scipy.stats.kendalltau variant b on finite paired rows"
    elif name == DIST:
        # Match rows before estimating missing cells. Return to the original units for the oracle.
        multiplier = source.get("multiplier", 1.)
        a, b = a / multiplier, b / multiplier
        a, b = a.fillna(a.mean()), b.fillna(b.mean())
        data = [[distance_correlation(a[u].values, b[v].values) for v in b] for u in a]
        meta.update(dims=["x_feature", "y_feature"], labels=dict(x_feature=_labels(a), y_feature=_labels(b)))
        meta["info"]["method"] = name
        log = dict(n_samples=len(ids), n_x_features=len(a.columns), n_y_features=len(b.columns))
        method = "statsmodels.stats.dist_dependence_measures.distance_correlation on shared rows, column means"
    else:
        from sklearn.feature_selection import mutual_info_classif, mutual_info_regression
        target = b[p["target_label"]].dropna()
        features = a.loc[target.index]
        x = features.fillna(features.mean()).to_numpy(dtype=float)
        classify = p["task"] == "classification"
        method_fn = mutual_info_classif if classify else mutual_info_regression
        y = pd.factorize(target, sort=True)[0] if classify else target.to_numpy()
        data = method_fn(x, y, n_neighbors=p["n_neighbors"], random_state=p["random_state"]).reshape(-1, 1)
        meta.update(dims=["feature", "statistic"], labels=dict(feature=_labels(a), statistic={"score": 0}))
        meta["info"].update(task=p["task"], n_neighbors=p["n_neighbors"])
        log = dict(n_samples=len(target), n_features=len(a.columns), task=p["task"])
        details.update(used=target.index.tolist(), target=y.tolist())
        method = "sklearn.feature_selection." + method_fn.__name__ + " after pandas index alignment and means"
    return dict(meta, data=np.array(data)), log, method, details

@pytest.mark.parametrize("name,case", VALID+INVALID)
def test_public_pairing(name, case, record_property):
    pytest.importorskip("sklearn")
    step, proof = _source(name)
    forms, params, left, right, source = _prepare(name, case)
    ctx = _Context(**deepcopy(params))
    folder = (SEED / proof["source"]).parent
    helpers = ["_observed_values", "_ext_common"]
    if name in (DIST, MI):
        helpers.append("_matrix_common")
    if name == MI:
        helpers.append("_metric_common")
    proof.update(case=case, parameters=params, inputs=list(map(_snap, forms)), provenance=source,
                 helper_sha256={k: _sha(folder / (k+".py")) for k in helpers},
                 test_sha256=_sha(Path(__file__)), tolerance=TOL, metric="absolute plus relative per cell, "
                 "exact axes, labels, metadata and counts, absolute maximum log error",
                 versions={k: version(k) for k in ("statsmodels", "numpy", "pandas", "scipy", "scikit-learn")},
                 limitations="Historical source only. Selected columns and scale, missingness or category controls. "
                             "No causal or predictive interpretation.")
    try:
        if (name, case) in INVALID:
            with pytest.raises((StepError, ValidationError)) as exc:
                step.run(ctx, forms)
            assert not ctx and not ctx.metadata
            proof.update(rejected=dict(reason=str(exc.value), fault=case), conclusion="rejected")
        else:
            for f in forms:
                f.validate()
            expected, log, reference, details = _reference(name, params, left, right, source)
            proof.update(expected=_pack(expected), reference_log=_pack(log), reference=reference, details=details)
            step.run(ctx, forms)
            assert list(ctx) == ["result"]
            result = ctx["result"]
            result.validate()
            observed, actual = _snap(result), step.export(ctx)
            proof.update(observed=deepcopy(observed), observed_log=_pack(actual))
            x, y = np.asarray(observed.pop("data"), dtype=float), expected.pop("data")
            assert x.shape == y.shape and np.isfinite(x).all() and np.isfinite(y).all()
            proof["deviation"] = dict(cells=np.abs(x-y).tolist())
            np.testing.assert_allclose(x, y, atol=TOL["cell_atol"], rtol=TOL["cell_rtol"])
            assert observed == expected
            diff = _compare(_pack(log), _pack(actual))
            proof["deviation"]["log"] = diff
            assert diff <= TOL["log_atol"]
            proof.update(conclusion="matched")
        assert list(map(_snap, forms)) == proof["inputs"] and ctx.step_params == params
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:700])
        if "result" in ctx:
            proof.update(observed=_snap(ctx["result"]), observed_log=_pack(getattr(step, "_export", None)))
        raise
    finally:
        record_property("source_public_pairing", json.dumps(_pack(proof), allow_nan=False,
                                                            ensure_ascii=False, sort_keys=True))
