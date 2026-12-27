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


def _geometry(name, classes):
    from sklearn import metrics

    points = POINTS[:len(classes)]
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
        scores = dict(zip(IDS[:len(points)], map(float, metrics.silhouette_samples(points, classes)), strict=True))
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
        limitations="Synthetic integer labels and small planar point sets. Class calls only.", **fields)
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
    assert out["dims"] == ["pair_a", "pair_b"] and out["axis_info"] == {} and out["dtype"] == "float32"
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
    assert [observed[k] for k in COLUMNS] == counts[::-1] != counts
    deviation = max(abs(expected[k] - observed[k]) for k in COLUMNS)
    _record(record_property, proof, reference="sklearn.metrics.pair_confusion_matrix and explicit ordered pairs",
            expected=expected, observed=observed, metric="max_abs_by_label", deviation=deviation, tolerance=0,
            conclusion="differs", issue="both_axes_reversed")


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
    if case == "transposed":
        with pytest.raises(IndexError) as exc:
            step.run(ctx, [first, second])
        assert not ctx
        proof.update(conclusion="differs", issue="label_axis_index_error", observed=None, deviation=None,
                     error=type(exc.value).__name__)
    else:
        step.run(ctx, [first, second])
        log = step.export(ctx)
        observed = log["silhouette"]
        out = _snapshot(ctx["out"])
        assert out["data"] == [[float(np.float32(observed))]]
        assert out["dims"] == ["statistic", "value"] and out["axis_info"] == {}
        assert out["labels"] == {"statistic": {"silhouette": 0}, "value": {"score": 0}}
        assert out["info"] == dict(metric="euclidean", n_samples=len(IDS), n_classes=len(set(RIGHT)))
        deviation = abs(expected - observed)
        proof.update(output=out, log=log, observed=observed, deviation=deviation)
        if case == "reordered_keys":
            assert deviation > LIMIT
            assert abs(observed - metrics.silhouette_score(POINTS, RIGHT[::-1])) <= LIMIT
            proof.update(conclusion="differs", issue="uses_label_insertion_order")
        else:
            assert deviation <= LIMIT
            proof.update(conclusion="matched")
    assert list(map(_snapshot, (first, second))) == before
    _record(record_property, proof)


@pytest.mark.skipif(not os.getenv("OPERON_PARTITION_PROOF"), reason="Requires the two pinned wheels and an installed package")
def test_released_partition_files_by_name(tmp_path, record_property):
    from test_codex_library_graph_live import _application, _change
    from test_codex_portable_peer_live import _release_sums
    from test_partition_graph import graph, raw, verify_run
    from test_public_case_matrix import _produce, _write

    pytest.importorskip("sklearn")
    pytest.importorskip("pandas")
    archive = Path(os.environ["OPERON_TEST_INITIATOR_ARCHIVE"])
    directory = archive.parent
    assert _sha(directory / "SHA256SUMS.txt") == os.environ["OPERON_TEST_SUMS_SHA256"]
    sums = _release_sums(directory)
    out = Path(os.environ["OPERON_PARTITION_PROOF"])
    out.mkdir()
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["archive_sha256"] == sums[archive.name]
    assert app.call("version")["build"] == int(os.environ["OPERON_TEST_CANVAS_BUILD"])
    libraries = {}
    for name in ("seed", "partition"):
        wheel, = directory.glob(f"operon_library-operon-{name}-*.whl")
        assert _sha(wheel) == sums[wheel.name]
        assert _change(app, "install", "--file", str(wheel))["digest"] == sums[wheel.name]
        libraries[wheel.name] = sums[wheel.name]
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
