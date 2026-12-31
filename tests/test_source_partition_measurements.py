"""Original class measurements and an independent public package check under docs/protocol/operator.md."""

from collections import Counter
from copy import deepcopy
from itertools import combinations
import json
from math import dist, isnan
import os
from pathlib import Path

import numpy as np
import pytest

from src.core import Form, StepError
from test_partition_evidence import COLUMNS, IDS, LEFT, PAIR, RIGHT, ordered_counts
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source


HCV = "homogeneity_completeness_v_measure"
VI = "variation_of_information"
INFO = ("adjusted_mutual_info", "normalized_mutual_info")
PAIRED = ("adjusted_rand_index", "fowlkes_mallows", HCV, PAIR, VI, *INFO)
QUALITY = ("calinski_harabasz", "davies_bouldin", "dunn_index", "silhouette_score", "silhouette_samples")
DISTANCE = ("dunn_index", "silhouette_score", "silhouette_samples")
METHODS = {"ordered": "max", "transposed": "geometric", "renamed": "arithmetic", "subset": "min"}
LIMIT = 5e-12
POINTS = [[x, y] for x, y in ((0, 1), (-2, 2), (0, 3), (7, 2), (5, 2), (6, 0),
                               (7, 5), (6, 2), (1, 8), (1, 7), (0, 9))]


def _indexed(names):
    return {value: i for i, value in reversed(list(enumerate(names)))}


def _matrix(values, ids, axis, columns, transpose):
    data = np.asarray(values, dtype=np.float64)
    dims = ["sample", axis]
    form = Form(data.T.copy() if transpose else data.copy(), dims[::-1] if transpose else dims,
                {"sample": _indexed(ids), axis: _indexed(columns)},
                info={"missing_code": np.nan, "origin": list(ids)}, axis_info={"sample": ["origin"]})
    form.validate()
    return form


def _snapshot(form):
    form.validate()
    info = deepcopy(form.info)
    if "missing_code" in info:
        assert isnan(info["missing_code"])
        info["missing_code"] = None
    data = np.where(np.isnan(form.data), None, form.data).tolist()
    return dict(data=data, dims=list(form.dims), labels=deepcopy(form.labels),
                info=info, axis_info=deepcopy(form.axis_info), dtype=str(form.data.dtype))


def _fixture(name, case):
    y = [90 - i for i in LEFT] if case == "renamed" else RIGHT.copy()
    subset = case == "subset"
    count = len(IDS) - int(subset)
    left, right = LEFT[:count], y[:count]
    perm = list(range(count))
    if case != "ordered":
        perm.reverse()
    if subset:
        perm.append(-1)
    keys = [IDS[i] if i >= 0 else "other" for i in perm]
    params = dict(output="measurement", sample_dim="sample", label_dim="label")
    transposed = case == "transposed"
    if name == "adjusted_rand":
        params.update(true_label="a", pred_label="b")
        rows = [[b, -7, a] for a, b in zip(left, right, strict=True)]
        return [_matrix(rows, IDS[:count], "label", ["b", "unused", "a"], transposed)], params, left, right
    if name in QUALITY:
        params.update(feature_dim="feature", target_label="b")
        first = _matrix(POINTS, IDS, "feature", ["x", "y"], transposed)
        right = left.copy()
    else:
        params.update(label_a="a", label_b="b")
        first = _matrix([[v, -5] for v in LEFT], IDS, "label", ["a", "unused"], transposed)
        if name in INFO:
            params["average_method"] = METHODS[case]
        if name == HCV:
            params["beta"] = 0.5 if subset else 1.5
    rows = [[-1, right[i] if i >= 0 else 99] for i in perm]
    second = _matrix(rows, keys, "label", ["unused", "b"], transposed or subset)
    return [first, second], params, left, right


def _partition(name, a, b, params):
    from scipy.stats import entropy
    from sklearn import metrics

    extra = {}
    if name in ("adjusted_rand", "adjusted_rand_index"):
        values = {name: float(metrics.adjusted_rand_score(a, b))}
    elif name in INFO:
        extra["average_method"] = params["average_method"]
        values = {name: float(getattr(metrics, name + "_score")(a, b, **extra))}
    elif name == "fowlkes_mallows":
        values = {name: float(metrics.fowlkes_mallows_score(a, b))}
    elif name == HCV:
        extra["beta"] = params["beta"]
        scores = metrics.homogeneity_completeness_v_measure(a, b, **extra)
        values = dict(zip(("homogeneity", "completeness", "v_measure"), map(float, scores), strict=True))
    else:
        assert name == VI
        ha, hb, hab = (float(entropy(list(Counter(v).values()))) for v in (a, b, zip(a, b, strict=True)))
        mi = float(metrics.mutual_info_score(a, b))
        vi = ha + hb - 2 * mi
        values = {VI: vi, "normalized_variation_of_information": vi / hab, "mutual_information": mi,
                  "entropy_a": ha, "entropy_b": hb, "joint_entropy": hab}
        extra["normalization"] = "joint_entropy"
    values.update(n_samples=len(a))
    if name != "adjusted_rand":
        values.update(n_clusters_a=len(set(a)), n_clusters_b=len(set(b)))
    return values, extra, dict(values, **({} if name == VI else extra))


def _geometry(name, classes, points=POINTS, ids=IDS):
    from sklearn import metrics

    points = points[:len(classes)]
    extra = {"metric": "euclidean"} if name in DISTANCE else {}
    summary = dict(n_samples=len(points), n_clusters=len(set(classes)))
    if name == "dunn_index":
        by_pair = [(classes[i] == classes[j], dist(points[i], points[j]))
                   for i, j in combinations(range(len(points)), 2)]
        intra = max(v for same, v in by_pair if same)
        inter = min(v for same, v in by_pair if not same)
        scores = {name: inter / intra}
        extra_log = dict(min_between=inter, max_diameter=intra)
    elif name == "silhouette_samples":
        scores = dict(zip(ids[:len(points)], map(float, metrics.silhouette_samples(points, classes)), strict=True))
        clusters = dict(zip(scores, map(str, classes), strict=True))
        return scores, extra, dict(silhouette=scores, clusters=clusters, **summary, **extra)
    else:
        method = name if name == "silhouette_score" else name + "_score"
        scores = {name: float(getattr(metrics, method)(points, classes))}
        extra_log = {}
    scores.update(summary)
    return scores, extra, dict(scores, **extra, **extra_log)


def _differences(expected, actual):
    if isinstance(expected, dict):
        assert expected.keys() == actual.keys()
        return max((_differences(v, actual[k]) for k, v in expected.items()), default=0)
    if type(expected) is float:
        assert np.isfinite(actual)
        return abs(expected - actual)
    assert expected == actual
    return 0


def _record(record_property, proof, **fields):
    import scipy
    import sklearn

    evidence = dict(proof, test_sha256=_sha(Path(__file__)), versions={
        "sklearn": sklearn.__version__, "numpy": np.__version__, "scipy": scipy.__version__},
        limitations=("Complete cases on three or four measurements in matching units. No clustering validity claim."
                     if fields.get("provenance") else "Synthetic integer labels and small planar point sets. Class calls only."),
        **fields)
    record_property("source_partition", json.dumps(evidence, sort_keys=True, ensure_ascii=False, allow_nan=False))


def _run(name, case):
    step, proof = _source(name)
    forms, params, a, b = _fixture(name, case)
    before = list(map(_snapshot, forms))
    ctx = _Context(**params)
    step.run(ctx, forms)
    assert set(ctx) == {"measurement"} and list(map(_snapshot, forms)) == before
    out = _snapshot(ctx["measurement"])
    log = step.export(ctx)
    proof.update(case=case, inputs=before, parameters=params, aligned_ids=IDS[:len(a)], output=out, log=log)
    return proof, a, b


@pytest.mark.parametrize("case", METHODS)
@pytest.mark.parametrize("name", ("adjusted_rand", *sorted(set(PAIRED) - {PAIR}), *QUALITY))
def test_source_partition_values_and_log(name, case, record_property):
    pytest.importorskip("sklearn")
    proof, a, b = _run(name, case)
    out = proof["output"]
    if name in QUALITY:
        values, info, log = _geometry(name, b)
        routine = {"dunn_index": "math.dist, minimum across / maximum within",
                   "silhouette_samples": "sklearn.metrics.silhouette_samples",
                   "silhouette_score": "sklearn.metrics.silhouette_score"}.get(name, "sklearn.metrics." + name + "_score")
    else:
        values, info, log = _partition(name, a, b, proof["parameters"])
        routine = {VI: "sklearn.metrics.mutual_info_score and scipy.stats.entropy",
                   "adjusted_rand_index": "sklearn.metrics.adjusted_rand_score",
                   HCV: "sklearn.metrics." + HCV}.get(name, "sklearn.metrics." + name + "_score")
    rows = np.asarray(list(values.values()), dtype=np.float32).reshape(-1, 1)
    labels = {"metric": _indexed(values), "value": {"value": 0}}
    if name == "silhouette_samples":
        labels = {"sample": _indexed(values), "metric": {"silhouette": 0}}
    assert out == dict(data=rows.tolist(), dims=list(labels), labels=labels, axis_info={},
                       info=dict(missing_code=None, **info), dtype="float32")
    deviation = _differences(log, proof["log"])
    assert deviation <= LIMIT
    _record(record_property, proof, reference=routine, expected=values, expected_log=log,
            metric="exact_after_float32_and_max_abs_log", deviation=deviation, tolerance=LIMIT, conclusion="matched")


@pytest.mark.parametrize("case", METHODS)
def test_source_pair_labels_against_direct_enumeration(case, record_property):
    metrics = pytest.importorskip("sklearn.metrics")
    proof, a, b = _run(PAIR, case)
    out = proof["output"]
    counts = ordered_counts(a, b)
    assert counts == metrics.pair_confusion_matrix(a, b).ravel().tolist()
    assert sum(counts) == len(a) * (len(a) - 1)
    assert out["dims"] == ["pair_a", "pair_b"] and out["axis_info"] == {} and out["dtype"] == "int64"
    axes = out["labels"]
    totals = dict(n_samples=len(a), n_clusters_a=len(set(a)), n_clusters_b=len(set(b)))
    assert out["info"] == dict(missing_code=None, **totals)
    # Read by the advertised label, independently of the physical position in the matrix.
    expected = dict(zip(COLUMNS, counts, strict=True))
    observed = {}
    for left in ("same", "different"):
        for right in ("same", "different"):
            row, col = left + "_cluster", right + "_label"
            value = out["data"][axes["pair_a"][row]][axes["pair_b"][col]]
            assert proof["log"][row + "_" + col] == value
            observed[f"left_{left}_right_{right}"] = value
    assert all(proof["log"][k] == v for k, v in totals.items())
    assert [v for row in out["data"] for v in row] == counts
    assert [observed[k] for k in COLUMNS] == counts != counts[::-1]
    deviation = max(abs(expected[k] - observed[k]) for k in COLUMNS)
    _record(record_property, proof, reference="sklearn.metrics.pair_confusion_matrix and explicit ordered pairs",
            expected=expected, observed=observed, metric="max_abs_by_label", deviation=deviation, tolerance=0,
            conclusion="matched")


@pytest.mark.parametrize("name", ("adjusted_rand", *PAIRED, *QUALITY))
def test_source_partition_rejections(name, record_property):
    pytest.importorskip("sklearn")
    step, proof = _source(name)
    forms, params, _, _ = _fixture(name, "ordered")
    invalid = {"absent_column": "target_label" if name in QUALITY else
               "pred_label" if name == "adjusted_rand" else "label_b", "unknown_axis": "sample_dim"}
    rejected = {}
    for fault, key in invalid.items():
        arg = dict(params, **{key: "absent"})
        ctx = _Context(**arg)
        with pytest.raises(StepError) as exc:
            step.run(ctx, forms)
        assert not ctx and "absent" in str(exc.value)
        rejected[fault] = dict(parameters=arg, error=str(exc.value))
    if name == "adjusted_rand":
        changed = deepcopy(forms)
        changed[0].data[1, 0] = np.nan
        ctx = _Context(**params)
        with pytest.raises(StepError, match="must not be missing") as exc:
            step.run(ctx, changed)
        assert not ctx
        rejected["missing_label"] = dict(input_a=_snapshot(changed[0]), error=str(exc.value))
    if name in PAIRED:
        for fault in ("disjoint", "missing_label"):
            changed = deepcopy(forms)
            if fault == "disjoint":
                changed[1].labels["sample"] = _indexed(["extra-" + i for i in IDS])
                reason = "shared samples"
            else:
                changed[1].data[3, 1] = np.nan
                reason = "must not be missing"
            changed[1].validate()
            ctx = _Context(**params)
            with pytest.raises(StepError, match=reason) as exc:
                step.run(ctx, changed)
            assert not ctx
            rejected[fault] = dict(input_b=_snapshot(changed[1]), error=str(exc.value))
    _record(record_property, proof, inputs=list(map(_snapshot, forms)), parameters=params,
            case="preconditions", rejected=rejected, conclusion="rejected")


@pytest.mark.parametrize("case", ("ordered", "reordered_keys", "transposed"))
def test_source_silhouette_positions(case, record_property):
    metrics = pytest.importorskip("sklearn.metrics")
    step, proof = _source("silhouette")
    first = _matrix(POINTS, IDS, "feature", ["x", "y"], False)
    second = _matrix([[v] for v in RIGHT], IDS, "label", ["b"], case == "transposed")
    if case != "reordered_keys":
        second.labels["sample"] = dict(zip(IDS, range(len(IDS)), strict=True))
    before = list(map(_snapshot, (first, second)))
    params = dict(output="out", target_label="b", metric="euclidean")
    ctx = _Context(**params)
    expected = float(metrics.silhouette_score(POINTS, RIGHT, metric=params["metric"]))
    proof.update(inputs=before, parameters=params, case=case, reference="sklearn.metrics.silhouette_score",
                 expected=expected, metric="max_abs_log", tolerance=LIMIT)
    step.run(ctx, [first, second])
    log = step.export(ctx)
    observed = log["silhouette"]
    out = _snapshot(ctx["out"])
    assert out["data"] == [[float(np.float32(observed))]]
    assert out["dims"] == ["statistic", "value"] and out["axis_info"] == {}
    assert out["labels"] == {"statistic": {"silhouette": 0}, "value": {"score": 0}}
    assert out["info"] == dict(missing_code=None, metric="euclidean", n_samples=len(IDS), n_classes=len(set(RIGHT)))
    deviation = abs(expected - observed)
    proof.update(output=out, log=log, observed=observed, deviation=deviation)
    assert deviation <= LIMIT
    proof.update(conclusion="matched")
    assert list(map(_snapshot, (first, second))) == before
    _record(record_property, proof)


def _public_points(dataset):
    from field_observations import BASE, ID, PREDICTORS, observations
    import pandas as pd
    from sklearn.cluster import KMeans

    if dataset == "iris":
        src = json.loads((BASE / "expected.json").read_bytes())["iris"]
        path = BASE / src["file"]
        assert _sha(path) == src["sha256"]
        frame = pd.read_csv(path, names=src["fields"])
        frame.index = [f"iris:{i+1:03d}" for i in range(len(frame))]
        cols, group = src["fields"][:-1], "species"
        assert frame.shape == (150, 5)
    else:
        _, raw, _, _, details = observations("penguins")
        src = dict(details["source"], key=details["key"])
        cols, group = PREDICTORS, "Species"
        frame = raw.set_index(ID).dropna(subset=cols)
        assert len(frame) == 342
        src["excluded"] = raw.loc[~raw[ID].isin(frame.index), ID].tolist()
    points = frame[cols].to_numpy(dtype=float)
    classes, names = pd.factorize(frame[group], sort=False)
    options = dict(n_clusters=3, init="k-means++", n_init=10, random_state=271828, algorithm="lloyd",
                   max_iter=300, tol=1e-4)
    kmeans = KMeans(**options).fit(points)
    assigned = kmeans.labels_.tolist()
    assert len(names) == len(set(assigned)) == 3 and kmeans.n_iter_ < options["max_iter"]
    src.update(selected=cols, labels=group, order=names.tolist(), model="sklearn.cluster.KMeans",
               scaling="none", parameters=options, iterations=int(kmeans.n_iter_),
               interpretation="Compare the metric with its external implementation. Species labels need not match clusters.")
    return frame.index.tolist(), cols, points.tolist(), classes.tolist(), assigned, src


def _public_case(name, dataset, encoding):
    ids, columns, points, a, b, src = _public_points(dataset)
    p = dict(output="measurement", sample_dim="sample", label_dim="label")
    transpose = dataset == "penguins"
    if encoding == "fractional":
        b = [(i + 1) / 8 for i in b]
    if encoding == "large_integer":
        b = [2**53 + i for i in b]
    src["class_code"] = encoding
    if name in ("silhouette", *QUALITY):
        first = _matrix(points, ids, "feature", columns, transpose)
        p.update(target_label="b", feature_dim="feature")
    elif name == "adjusted_rand":
        p.update(true_label="a", pred_label="b")
        first = _matrix(list(zip(b, a, strict=True)), ids, "label", ["b", "a"], transpose)
    else:
        p.update(label_a="a", label_b="b")
        first = _matrix([[v] for v in a], ids, "label", ["a"], transpose)
        if name in INFO:
            p["average_method"] = "arithmetic"
        if name == HCV:
            p["beta"] = 1.0
    forms = [first]
    if name != "adjusted_rand":
        forms.append(_matrix([[v] for v in b[::-1]], ids[::-1], "label", ["b"], not transpose))
    if encoding == "large_integer":
        rows = np.array(list(zip(b, a, strict=True)) if name == "adjusted_rand" else [[v] for v in b[::-1]],
                        dtype=np.int64)
        forms[-1].data = rows if forms[-1].dims[0] == "sample" else rows.T
    return forms, p, ids, points, a, list(map(str, b)), src


@pytest.mark.parametrize("dataset", ["iris", "penguins"])
@pytest.mark.parametrize("name", ["adjusted_rand", *PAIRED, *QUALITY, "silhouette"])
@pytest.mark.parametrize("encoding", ["original", "fractional", "large_integer"])
def test_public_cluster_metrics(name, dataset, encoding, record_property):
    from scripts.build_official_library import SEED

    metrics = pytest.importorskip("sklearn.metrics")
    step, proof = _source(name)
    forms, p, ids, points, a, b, src = _public_case(name, dataset, encoding)
    helpers = ["_metric_common"]
    if name in PAIRED:
        helpers.append("_cluster_agreement")
    if name in (*QUALITY, "silhouette"):
        helpers.append("_matrix_common")
    before = list(map(_snapshot, forms))
    ctx = _Context(**deepcopy(p))
    step.run(ctx, forms)
    assert list(ctx) == ["measurement"] and ctx.step_params == p and before == list(map(_snapshot, forms))
    out, log = _snapshot(ctx["measurement"]), step.export(ctx)
    info = dict(missing_code=None)
    if name == PAIR:
        counts = metrics.pair_confusion_matrix(a, b).ravel().tolist()
        assert counts == ordered_counts(a, b)
        data = [counts[:2], counts[2:]]
        labels = dict(pair_a={"different_cluster": 0, "same_cluster": 1},
                      pair_b={"different_label": 0, "same_label": 1})
        summary = dict(n_samples=len(ids), n_clusters_a=len(set(a)), n_clusters_b=len(set(b)))
        info.update(summary)
        expected_log = {**summary, **{f"{key}_{other}": data[i][j] for key, i in labels["pair_a"].items()
                                      for other, j in labels["pair_b"].items()}}
        reference = "sklearn.metrics.pair_confusion_matrix, all ordered distinct pairs"
    elif name == "silhouette":
        score = float(metrics.silhouette_score(points, b, metric="euclidean"))
        data = [[score]]
        labels = {"statistic": {"silhouette": 0}, "value": {"score": 0}}
        info.update(metric="euclidean", n_samples=len(ids), n_classes=len(set(b)))
        expected_log = dict(silhouette=score, n_samples=len(ids), n_classes=len(set(b)))
        reference = "sklearn.metrics.silhouette_score"
    else:
        if name in QUALITY:
            values, extra, expected_log = _geometry(name, b, points, ids)
            reference = {"dunn_index": "math.dist on all pairs. Minimum inter / maximum intra",
                         "silhouette_score": "sklearn.metrics.silhouette_score",
                         "silhouette_samples": "sklearn.metrics.silhouette_samples"}.get(name, "sklearn.metrics."+name+"_score")
            if name == "dunn_index":
                from scipy.spatial.distance import pdist, squareform
                distances = squareform(pdist(points, "euclidean"))
                same = np.equal.outer(b, b)
                score = distances[~same].min()/distances[same].max()
                assert abs(score - values[name]) < LIMIT
                reference += " and SciPy pdist"
        else:
            values, extra, expected_log = _partition(name, a, b, p)
            reference = {VI: "sklearn.metrics.mutual_info_score and scipy.stats.entropy",
                         "adjusted_rand_index": "sklearn.metrics.adjusted_rand_score",
                         HCV: "sklearn.metrics."+HCV}.get(name, "sklearn.metrics."+name+"_score")
        info.update(extra)
        data = [[v] for v in values.values()]
        labels = {"metric": _indexed(values), "value": {"value": 0}}
        if name == "silhouette_samples":
            labels = {"sample": _indexed(ids), "metric": {"silhouette": 0}}
    dtype = "int64" if name == PAIR else "float32"
    cast = np.asarray(data, dtype=dtype)
    expected = dict(data=cast.tolist(), dims=list(labels), labels=labels, axis_info={}, info=info, dtype=dtype)
    assert out == expected
    deviation = _differences(expected_log, log)
    assert deviation <= LIMIT
    folder = (SEED / proof["source"]).parent
    _record(record_property, proof, parameters=p, case=dataset, inputs=before, provenance=src, aligned_ids=ids,
            helper_sha256={k: _sha(folder / (k+".py")) for k in helpers},
            expected=expected, output=out, expected_log=expected_log, log=log, reference=reference,
            unrounded=data, cast_error=float(np.abs(np.asarray(data)-cast).max()),
            metric="exact after indicated cast, max absolute error on unrounded log",
            deviation=deviation, tolerance=LIMIT, conclusion="matched")


@pytest.mark.parametrize("name", ["adjusted_rand", *PAIRED, *QUALITY, "silhouette"])
@pytest.mark.parametrize("fault", ["fractional_code", "unknown_code", "duplicate_position", "infinite_code"])
def test_cluster_label_preconditions(name, fault, record_property):
    from src.core import ValidationError
    from src.core.encoding import LabelEncoder

    pytest.importorskip("sklearn")
    step, proof = _source(name)
    forms, p, ids, _, _, _, src = _public_case(name, "iris", "original")
    ctx = _Context(**p)
    f = forms[-1]
    column = f.labels["label"]["b"]
    data = (f.data if f.dims[0] == "sample" else f.data.T)[:, column]
    encoder = LabelEncoder()
    data[:] = encoder.fit_transform([f"group_{int(v)}" for v in data])
    before = list(map(_snapshot, forms))
    f.info["encoders"] = {"label": {"b": encoder}}
    if fault == "duplicate_position":
        f.labels["sample"]["alias"] = 0
    else:
        data[0] = {"fractional_code": .5, "unknown_code": 9, "infinite_code": np.inf}[fault]
    with pytest.raises((StepError, ValidationError), match="code|multiple labels|finite") as exc:
        step.run(ctx, forms)
    assert not ctx
    _record(record_property, proof, parameters=p, case=fault, provenance=src, original_inputs=before,
            aligned_ids=ids, encoder=encoder.mapping, rejected=dict(fault=fault, index=0, reason=str(exc.value)),
            conclusion="rejected")


@pytest.mark.skipif(not os.getenv("OPERONSI_PARTITION_PROOF"), reason="Requires the two pinned wheels and an installed package")
def test_released_partition_files_by_name(tmp_path, record_property):
    from runtime_assets import supply_portable
    from test_codex_library_graph_live import _application, _change
    from test_codex_portable_peer_live import _release_sums
    from test_partition_graph import graph, raw, verify_run
    from test_public_case_matrix import _produce, _write

    pytest.importorskip("sklearn")
    pytest.importorskip("pandas")
    archive = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    directory = archive.parent
    assert _sha(directory / "SHA256SUMS.txt") == os.environ["OPERONSI_TEST_SUMS_SHA256"]
    sums = _release_sums(directory)
    out = Path(os.environ["OPERONSI_PARTITION_PROOF"])
    out.mkdir()
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["archive_sha256"] == sums[archive.name]
    assert app.call("version")["build"] == int(os.environ["OPERONSI_TEST_CANVAS_BUILD"])
    libraries = {}
    for name in ("seed", "partition"):
        wheel, = directory.glob(f"operonsi_library-operonsi-{name}-*.whl")
        assert _sha(wheel) == sums[wheel.name]
        assert _change(app, "install", "--file", str(wheel))["digest"] == sums[wheel.name]
        libraries[wheel.name] = sums[wheel.name]
    record_property("runtime_sha256", supply_portable(app, tmp_path))
    app.call("logout")
    app.login("alice", app.analyst)
    trials = {}
    try:
        for group in ("pairs", "information"):
            g = graph(group)
            task = g["graph_id"]
            proof, = _produce(app, out, task, g, raw())
            folder = out / task
            record = json.loads((folder / "record.json").read_bytes())["record"]
            checks = verify_run(record, g)
            for name, check in checks.items():
                assert check["error"] <= check["tolerance"]
                assert _sha(folder / (name + ".csv")) == record["file_sha256"][name]
            if group == "pairs":
                assert checks[PAIR]["expected"] == dict(zip(COLUMNS, ordered_counts(LEFT, RIGHT), strict=True))
                assert checks[PAIR]["observed"] == ordered_counts(LEFT, RIGHT)
            trials[task] = dict(run=proof["run"], capsule=proof["capsule"], checks=checks, results=proof["results"])
        assert len({row["run"] for row in trials.values()}) == 2
        assert sum(len(row["checks"]) for row in trials.values()) == 8
    finally:
        app.call("logout")
    _write(out / "results.json", dict(trials=trials, package=app.proof, wheels=libraries,
                                       acceptance=False, physical_counts_added=0))
    record_property("partition_round_trip_sha256", _sha(out / "results.json"))
