"""Direct numerical checks of spatial operators under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
import math
from pathlib import Path
import runpy

import pytest


ROOT = Path(__file__).resolve().parents[1] / "library" / "spatial"
NAMES = ("read_reference", "neighbors", "normalize", "smooth", "partition", "agreement")
INITIAL = [6, 10, 5]


def _form(rows, features, **sample):
    return dict(dims=["sample", "feature"], data=rows,
                labels=dict(sample={str(i): i for i in range(len(rows))},
                            feature={key: i for i, key in enumerate(features)}),
                info=dict(missing_code=None, **sample), axis_info=dict(sample=list(sample)))


def _fixture(name):
    if name == "read_reference":
        text = '\ufeffspot,label\r\n001,B\r\n1,\r\n００１,"A,1"\r\n"q,2",NA\r\nz,B\r\n'
        return {"text": text}, {}
    if name == "neighbors":
        form = _form([[v] for v in range(8)], ["a"], spot=["001", "1", "００１", "d", "e", "f", "g", "h"],
                     row=[2, 1, 3, 2, 12, 1, 3, 2], col=[4, 5, 3, 2, 12, 3, 5, 6])
        return {"form": form}, {}
    if name == "normalize":
        form = _form([[0, 1, 3], [6, 0, 2], [1, 2, 0]], ["a", "b", "c"],
                     spot=["001", "1", "００１"], total=[8, "12", 5])
        form["info"].update(representation="counts", encoders={"sample": {"spot": {"001": 0, "1": 1, "００１": 2}}})
        return {"form": form}, {"target": 10000}
    if name == "smooth":
        coords = dict(spot=["a", "b", "c", "d", "e"], row=[2, 2, 1, 3, 10], col=[4, 6, 3, 3, 10])
        form = _form([[2, 8], [5, -4], [0, 1], [-1, 3], [9, -3]], ["a", "b"], **coords)
        form["info"]["representation"] = "scaled"
        rows = [[1, 2, 3], [0], [0], [0], []]
        graph = _form([row + [None] * (6 - len(row)) for row in rows],
                      [f"neighbor_{i + 1}" for i in range(6)], **coords)
        return {"form": form, "graph": graph}, {"rounds": 4}
    if name == "partition":
        rows = [[1, 5], [2, 0], [6, 2], [8, 1], [9, 4], [11, 1],
                [4, 5], [11, 6], [9, 8], [7, 7], [1, 2], [10, 11]]
        form = _form(rows, ["a", "b"], spot=[f"s{i}" for i in range(12)],
                     x=list(range(12)), y=list(range(110, 98, -1)))
        return {"form": form}, {"clusters": 3, "seed": 0, "iterations": 100}
    assert name == "agreement"
    spots = ["001", "1", "００１", "d", "e", "f", "g", "h", "i", "j"]
    assigned = _form([[v] for v in (0, 1, 1, 2, 0, 1, 2, 2, 0, 1)], ["cluster"],
                     spot=spots, x=list(range(10)), y=[7] * 10)
    labels = _form([[v] for v in (None, 1, 1, 0, 2, 1, 0, 0, 2, 1)], ["label"], spot=spots[::-1])
    labels["info"]["encoders"] = {"feature": {"label": {"a": 0, "b": 1, "c": 2}}}
    return {"assignments": assigned, "reference": labels}, {}


def _observe(name, inputs, params):
    before = deepcopy((inputs, params))
    run = runpy.run_path(str(ROOT / (name + ".py")))["run"]
    output = run(inputs, params)
    assert (inputs, params) == before
    if name == "read_reference":
        return output["form"]
    if name == "agreement":
        assigned = inputs["assignments"]
        labels = inputs["reference"]
        by_id = dict(zip(labels["info"]["spot"], labels["data"], strict=True))
        codes = [by_id[spot][0] for spot in assigned["info"]["spot"]]
        rows = [[c, y] for (c,), y in zip(assigned["data"], codes, strict=True)]
        expected = _form(rows, ["cluster", "label"], **{k: assigned["info"][k] for k in ("spot", "x", "y")})
        expected["info"]["encoders"] = labels["info"]["encoders"]
        assert output["comparison"] == expected
        stats = output["summary"]
        assert (stats["total"], stats["unlabeled"], stats["evaluated"]) == (10, 1, 9)
        assert stats["labels"] == ["a", "b", "c"]
        return stats
    form = inputs["form"]
    if name == "neighbors":
        actual = output["graph"]
        assert actual["info"] == form["info"] and actual["axis_info"] == form["axis_info"]
        assert actual["labels"]["feature"] == {f"neighbor_{i + 1}": i for i in range(6)}
        assert output["summary"] == dict(spots=8, edges=12, isolated=1, degree_counts=[1, 0, 0, 6, 0, 0, 1])
    elif name == "partition":
        actual = output["assignments"]
        assert actual["info"] == form["info"] and actual["axis_info"] == form["axis_info"]
        assert actual["labels"]["feature"] == {"cluster": 0}
        assert output["summary"]["initial_indices"] == INITIAL
    else:
        actual = output["form"]
        info = dict(form["info"], transform="spatial." + name)
        del info["representation"]
        assert actual["info"] == info and actual["axis_info"] == form["axis_info"]
        assert actual["labels"] == form["labels"]
    assert actual["dims"] == form["dims"] and actual["labels"]["sample"] == form["labels"]["sample"]
    if name == "partition":
        return dict(assignments=actual["data"], **output["summary"])
    return actual["data"]


def _references(name, inputs, params, actual):
    # One fixed source fixture per operator, with one or more independently checked projections.
    if name == "read_reference":
        pd = pytest.importorskip("pandas")
        frame = pd.read_csv(StringIO(inputs["text"]), dtype=str, keep_default_na=False)
        codes, names = pd.factorize(frame.label.mask(frame.label.eq("")), sort=True)
        expected = _form([[None if v < 0 else int(v)] for v in codes], ["label"], spot=frame.spot.tolist())
        expected["info"]["encoders"] = {"feature": {"label": {v: i for i, v in enumerate(names)}}}
        yield ("pandas.read_csv", pd.__version__, expected, actual, None,
               "CSV rows, literal IDs, missing labels and sorted pandas.factorize codes in the full Form.",
               "Valid UTF-8 text with BOM and CRLF only. No alternate dialect or encoding.")
    elif name == "neighbors":
        spatial = pytest.importorskip("scipy.spatial")
        np = pytest.importorskip("numpy")
        info = inputs["form"]["info"]
        points = np.column_stack((np.sqrt(3) * np.array(info["row"]), info["col"]))
        # Consecutive distance shells have radii 2 and sqrt(12) on this single-parity lattice.
        index = spatial.cKDTree(points)
        groups = index.query_ball_point(points, r=2.5, p=2, eps=0, return_sorted=True)
        rows = [[j for j in row if j != i] for i, row in enumerate(groups)]
        expected = [row + [None] * (6 - len(row)) for row in rows]
        yield ("scipy.spatial.cKDTree.query_ball_point", pytest.importorskip("scipy").__version__,
               expected, actual, None,
               "Sorted sample indices and null padding for six neighbors, boundary points and one isolate. "
               "Euclidean radius 2.5 on (sqrt(3) * row, col), excluding the center.",
               "One valid doubled-column lattice. No large coordinate or irregular geometry case.")
    elif name == "normalize":
        np = pytest.importorskip("numpy")
        x = np.asarray(inputs["form"]["data"], dtype=float)
        total = np.asarray(inputs["form"]["info"]["total"], dtype=float)
        expected = np.log1p(x * params["target"] / total[:, None])
        yield ("numpy.log1p", np.__version__, expected.tolist(), actual, 5.00001e-9,
               "Cellwise log1p of scaled counts divided by row totals larger than panel sums. "
               "Eight-decimal output compared with unrounded binary64 values.",
               "Three finite rows including zeros. No extreme totals or rounding ties.")
    elif name == "smooth":
        np = pytest.importorskip("numpy")
        # Fixed reference transition matrix for the star and isolated vertex, including self weights.
        matrix = np.array([[1, 1, 1, 1, 0], [2, 2, 0, 0, 0], [2, 0, 2, 0, 0],
                           [2, 0, 0, 2, 0], [0, 0, 0, 0, 4]], dtype=float) / 4
        expected = np.linalg.matrix_power(matrix, params["rounds"]) @ inputs["form"]["data"]
        yield ("numpy.linalg.matrix_power", np.__version__, expected.tolist(), actual, 0,
               "Four synchronous rounds on a three-leaf star and an isolate, including each central value.",
               "Dyadic weights with exact intermediate decimals. Does not test cumulative rounding error.")
    elif name == "partition":
        cluster = pytest.importorskip("sklearn.cluster")
        np = pytest.importorskip("numpy")
        data = np.asarray(inputs["form"]["data"], dtype=float)
        fit = cluster.KMeans(n_clusters=3, init=data[INITIAL], n_init=1, tol=0.0, max_iter=100,
                             random_state=0, algorithm="lloyd").fit(data)
        expected = dict(assignments=fit.labels_[:, None].tolist(), sizes=np.bincount(fit.labels_).tolist(),
                        initial_indices=INITIAL, iterations=int(fit.n_iter_), inertia=round(float(fit.inertia_), 6))
        yield ("sklearn.cluster.KMeans.fit", pytest.importorskip("sklearn").__version__, expected, actual, None,
               "Ordered assignments, sizes, iterations and six-decimal inertia. Lloyd with fixed initial rows "
               "[6, 10, 5], n_init=1, tol=0, max_iter=100.",
               "One fixed starting configuration. No independent validation of random initialization or ties.")
    else:
        sk = pytest.importorskip("sklearn")
        metrics = pytest.importorskip("sklearn.metrics")
        opt = pytest.importorskip("scipy.optimize")
        # In assignment order, the final spot is unlabelled. The reference Form reverses sample order.
        clusters = [0, 1, 1, 2, 0, 1, 2, 2, 0]
        labels = [1, 2, 0, 0, 1, 2, 0, 1, 1]
        ari = float(metrics.adjusted_rand_score(labels, clusters))
        yield ("sklearn.metrics.adjusted_rand_score", sk.__version__, ari, actual["ari"], 1e-14,
               "Chance-corrected agreement on nine matched IDs in assignment order, excluding one missing label.",
               "Three classes with imperfect agreement. No single-class or empty comparison.")
        matrix = metrics.cluster.contingency_matrix(clusters, labels)
        yield ("sklearn.metrics.cluster.contingency_matrix", sk.__version__, matrix.tolist(),
               actual["contingency"], None, "Cluster rows and reference columns aligned by literal ID.",
               "Each class occurs among evaluated rows. No entirely unlabelled cluster.")
        rows, cols = opt.linear_sum_assignment(matrix, maximize=True)
        assert rows.tolist() == list(range(3))
        expected = dict(mapping=cols.tolist(), matched=int(matrix[rows, cols].sum()))
        yield ("scipy.optimize.linear_sum_assignment", pytest.importorskip("scipy").__version__,
               expected, {k: actual[k] for k in expected}, None,
               "Maximize matched samples over the ordered contingency matrix with a nonidentity assignment.",
               "Unique optimum in a square matrix. No rectangular or tied assignment.")


def _deviation(left, right, metric):
    if metric == "exact":
        return int(left != right)
    assert metric == "max_abs"
    if isinstance(left, list):
        return max(_deviation(a, b, metric) for a, b in zip(left, right, strict=True))
    assert all(type(v) in (int, float) and math.isfinite(v) for v in (left, right))
    return abs(left - right)


def _evidence(name):
    inputs, params = _fixture(name)
    actual = _observe(name, inputs, params)
    cases = []
    for impl, version, expected, observed, limit, scope, limitations in _references(name, inputs, params, actual):
        metric = "exact" if limit is None else "max_abs"
        deviation = _deviation(expected, observed, metric)
        assert deviation <= (limit or 0)
        cases.append(dict(reference=dict(implementation=impl, version=version),
                          input=dict(source="Fixed synthetic fixture in test_spatial_validation_evidence.py", **inputs),
                          parameters=params, expected=expected, observed=observed, metric=metric,
                          tolerance=limit or 0, deviation=deviation, scope=scope, limitations=limitations))
    return dict(source_sha256=sha256((ROOT / (name + ".py")).read_bytes()).hexdigest(), cases=cases)


def test_spatial_evidence_coverage():
    assert {p.stem for p in ROOT.glob("*.py")} == set(NAMES)
    assert {p.name for p in ROOT.glob("*.validation.json")} == {name + ".validation.json" for name in NAMES}


@pytest.mark.parametrize("name", NAMES)
def test_replay_spatial_evidence(name, record_property):
    stored = json.loads((ROOT / (name + ".validation.json")).read_bytes())
    live = _evidence(name)
    assert stored["source_sha256"] == live["source_sha256"]
    for saved, current in zip(stored["cases"], live["cases"], strict=True):
        assert saved["reference"]["implementation"] == current["reference"]["implementation"]
        assert saved["reference"]["version"].strip()
        for field in ("input", "parameters", "metric", "tolerance", "scope", "limitations"):
            assert saved[field] == current[field]
        metric, limit = current["metric"], current["tolerance"]
        assert _deviation(saved["expected"], saved["observed"], metric) == saved["deviation"] <= limit
        for field in ("expected", "observed"):
            assert _deviation(saved[field], current[field], metric) <= limit
    record_property("spatial_reference", json.dumps(live, ensure_ascii=False, allow_nan=False))


@pytest.mark.parametrize("name,path,value,reason", [
    ("read_reference", ("text",), "spot,label\n001,A\n001,B\n", "duplicate"),
    ("read_reference", ("text",), "spot,label\na,\nb,\n", "nonempty reference"),
    ("neighbors", ("form", "info", "spot", 1), "001", "distinct"),
    ("neighbors", ("form", "info", "row", 1), 2, "same hexagonal grid"),
    ("neighbors", ("form", "axis_info", "sample"), ["spot", "row"], "Annotate"),
    ("normalize", ("form", "data", 0, 0), None, "nonnegative counts"),
    ("normalize", ("form", "info", "total", 1), 0, "Invalid sample total"),
    ("normalize", ("form", "info", "representation"), "scaled", "representation=counts"),
    ("normalize", ("form", "info", "transform"), "rank", "source counts"),
    ("normalize", ("form", "dims"), ["feature", "sample"], "full count total"),
    ("smooth", ("graph", "info", "spot"), ["b", "a", "c", "d", "e"], "ordered spot IDs"),
    ("smooth", ("graph", "data", 1, 0), None, "symmetric"),
    ("smooth", ("graph", "info", "row"), [2, 2, 1, 3, 14], "same lattice coordinates"),
    ("smooth", ("form", "data", 0, 0), None, "finite measurements"),
    ("partition", ("form", "info", "spot", 2), "s1", "Duplicate"),
    ("partition", ("form", "dims"), ["feature", "sample"], "sample by feature"),
    ("partition", ("form", "data", 0, 1), None, "finite sample"),
    ("agreement", ("reference", "info", "spot", 0), "other", "match assignment IDs"),
    ("agreement", ("reference", "info", "spot", 1), "j", "distinct nonempty"),
    ("agreement", ("reference", "info", "encoders"), {}, "reference encoding"),
    ("agreement", ("assignments", "info", "missing_code"), -1, "Form metadata"),
    ("agreement", ("assignments", "axis_info", "sample"), ["spot", "x"], "x and y on the sample axis"),
])
def test_spatial_invalid_input(name, path, value, reason, record_property):
    inputs, params = _fixture(name)
    target = inputs
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    before = deepcopy(inputs)
    run = runpy.run_path(str(ROOT / (name + ".py")))["run"]
    with pytest.raises(ValueError, match=reason) as failure:
        run(inputs, params)
    assert inputs == before
    record_property("spatial_rejection", json.dumps(
        dict(operator=name, field=path, value=value, error=str(failure.value)), ensure_ascii=False))
