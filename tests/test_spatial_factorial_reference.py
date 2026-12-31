"""Independent numerical and identifier checks for docs/protocol/operator.md."""

from io import StringIO
from itertools import combinations
import json
import os
from pathlib import Path
from random import Random

import pytest

from test_spatial_factorial import CONDITIONS, LIMITS, SEEDS, _case, _design, _hash, _inputs, _verify, _write


def _deviation(actual, reference, limit):
    import numpy as np

    x, y = np.asarray(actual), np.asarray(reference)
    assert x.shape == y.shape and np.isfinite(x).all() and np.isfinite(y).all()
    absolute = np.abs(x - y)
    relative = absolute / np.maximum(np.abs(y), 1e-12)
    measured = float(absolute.max())
    assert measured <= limit, (measured, limit)
    return dict(atol=limit, max_abs=measured, max_relative=float(relative.max()), relative_floor=1e-12,
                count=int(absolute.size))


def _initial(matrix, seed):
    from scipy.spatial.distance import cdist

    random = Random(seed)
    centers = [random.randrange(len(matrix))]
    for _ in range(6):
        squared = cdist(matrix, matrix[centers], metric="sqeuclidean").min(axis=1)
        centers.extend(random.choices(range(len(matrix)), weights=squared.tolist(), k=1))
    return centers


def _match(a, b):
    import numpy as np
    from scipy.optimize import linear_sum_assignment
    from sklearn.metrics import adjusted_rand_score
    from sklearn.metrics.cluster import contingency_matrix

    cells = contingency_matrix(a, b)
    i, j = linear_sum_assignment(-cells)
    same = int(cells[i, j].sum())
    return dict(ari=float(adjusted_rand_score(a, b)), changed_after_alignment=len(a) - same,
                unaligned_difference=int(np.count_nonzero(np.asarray(a) != np.asarray(b))),
                contingency=cells.tolist(), matched_indices=list(zip(i.tolist(), j.tolist(), strict=True)))


def test_spatial_label_alignment_preserves_partition():
    pytest.importorskip("sklearn")
    a = [0, 1, 2, 2, 1, 0]
    b = [1, 0, 2, 2, 0, 1]
    report = _match(a, b)
    assert report["ari"] == 1 and report["changed_after_alignment"] == 0
    assert report["unaligned_difference"] == 4
    b[-1] = 2
    assert _match(a, b)["changed_after_alignment"] == 1
    with pytest.raises(AssertionError):
        _deviation([0, 1], [0, 1.01], 1e-5)


def _independent_inputs(raw):
    import numpy as np
    import pandas as pd
    from scipy.sparse import csr_matrix
    from scipy.spatial import cKDTree

    counts = pd.read_csv(StringIO(raw["counts"]), dtype={"spot": str})
    labels = pd.read_csv(StringIO(raw["reference"]), dtype=str, keep_default_na=False)
    assert counts.shape == (3639, 38) and labels.shape == (3639, 2)
    assert counts.spot.is_unique and labels.spot.is_unique and set(counts.spot) == set(labels.spot)
    labels = labels.set_index("spot").loc[counts.spot, "label"]
    assert (labels != "").sum() == 3611
    # The embedded lattice has edge length 2. Include each spot itself for the mean.
    coords = np.column_stack((counts.row * np.sqrt(3), counts.col))
    near = cKDTree(coords).query_ball_point(coords, r=2 + 1e-9, return_sorted=True)
    neighbors = [[v for v in row if v != i] for i, row in enumerate(near)]
    assert sum(map(len, neighbors)) == 2 * 10562
    lengths = np.array([len(v) for v in near])
    transition = csr_matrix((np.repeat(1 / lengths, lengths), np.concatenate(near),
                             np.r_[0, np.cumsum(lengths)]), shape=(3639, 3639))
    depth = np.log1p(10000 * counts.iloc[:, 6:].to_numpy(dtype=float) / counts.total.to_numpy()[:, None])
    return counts, labels, depth, transition, neighbors


def _check_trial(data, item, record, output):
    import numpy as np
    import pandas as pd
    from scipy.optimize import linear_sum_assignment
    from sklearn.cluster import KMeans
    from sklearn.metrics import adjusted_rand_score
    from sklearn.metrics.cluster import contingency_matrix
    from sklearn.preprocessing import StandardScaler

    counts, labels, depth, transition, neighbors = data
    steps = {s["id"]: s["outputs"] for s in record["steps"]}
    spots = counts.spot.tolist()
    matrix = steps["matrix"]["form"]
    assert matrix["data"] == counts.iloc[:, 6:].values.tolist()
    assert matrix["labels"]["feature"] == {v: i for i, v in enumerate(counts.columns[6:])}
    assert matrix["info"]["representation"] == "counts"
    for col in counts.columns[:6]:
        assert matrix["info"][col] == counts[col].astype(str).tolist()
    for node in ("matrix", "depth", "scale", *(["smooth"] if item["rounds"] else [])):
        form = steps[node]["form"]
        assert form["dims"] == ["sample", "feature"] and form["axis_info"] == {"sample": counts.columns[:6].tolist()}
        assert form["labels"] == matrix["labels"] and form["info"]["missing_code"] is None
        assert all(form["info"][k] == matrix["info"][k] for k in counts.columns[:6])
    lattice = steps["lattice"]["graph"]
    assert lattice["info"]["spot"] == spots
    assert lattice["data"] == [row + [None] * (6 - len(row)) for row in neighbors]
    observed_depth = np.asarray(steps["depth"]["form"]["data"])
    observed_scale = np.asarray(steps["scale"]["form"]["data"])
    errors = {"depth": _deviation(observed_depth, depth, LIMITS["depth"])}
    scaled = StandardScaler().fit_transform(observed_depth).clip(-5, 5)
    errors["scale"] = _deviation(observed_scale, scaled, LIMITS["scale"])
    reference = observed_scale
    for _ in range(item["rounds"]):
        reference = transition @ reference
    if item["rounds"]:
        assert steps["smooth"]["summary"]["rounds"] == item["rounds"]
        features = np.asarray(steps["smooth"]["form"]["data"])
        errors["smooth"] = _deviation(features, reference, LIMITS["smooth"])
    else:
        assert "smooth" not in steps
        features = observed_scale
    model = steps["domains"]["summary"]
    initial = _initial(features, item["seed"])
    assert initial == model["initial_indices"]
    fit = KMeans(n_clusters=7, init=features[initial], n_init=1, max_iter=100, tol=0, algorithm="lloyd",
                 random_state=item["seed"]).fit(features)
    assignments = steps["domains"]["assignments"]
    assert assignments["info"]["spot"] == spots
    observed = np.array(assignments["data"])[:, 0]
    errors["assignments"] = _deviation(observed, fit.labels_, LIMITS["assignments"])
    errors["iterations"] = _deviation(model["iterations"], fit.n_iter_, LIMITS["iterations"])
    errors["inertia"] = _deviation(model["inertia"], fit.inertia_, LIMITS["inertia"])
    assert model["sizes"] == np.bincount(fit.labels_, minlength=7).tolist()
    assert _match(observed, fit.labels_)["ari"] == 1
    valid = labels.ne("").to_numpy()
    truth = labels.to_numpy()[valid]
    metric = steps["evaluate"]["summary"]
    ref_ari = adjusted_rand_score(truth, fit.labels_[valid])
    errors["ari"] = _deviation(metric["ari"], ref_ari, LIMITS["ari"])
    cells = contingency_matrix(fit.labels_[valid], truth)
    assert metric["labels"] == sorted(set(truth))
    assert metric["contingency"] == cells.tolist() and metric["evaluated"] == 3611
    assert metric["matched"] == int(cells[linear_sum_assignment(-cells)].sum())
    assert metric["total"] == 3639 and metric["unlabeled"] == 28
    encoded = {name: i for i, name in enumerate(sorted(set(truth)))}
    expected = [[int(c), encoded.get(label)] for c, label in zip(fit.labels_, labels, strict=True)]
    assert steps["evaluate"]["comparison"]["data"] == expected
    reread = pd.read_csv(StringIO(record["result"]["domains_csv"]), dtype={"spot": str})
    reference_table = counts[["spot", "x", "y"]].copy()
    reference_table.insert(0, "cluster", fit.labels_.astype("int64"))
    pd.testing.assert_frame_equal(reference_table, reread, check_exact=True)
    path = output / (item["case"] + ".csv")
    reference_table.to_csv(path, index=False, mode="x", lineterminator="\n")
    return observed, dict(errors=errors, initial_indices=initial, sizes=model["sizes"], iterations=model["iterations"],
                          reference_csv_sha256=_hash(path), reference_ari=float(ref_ari), observed_ari=metric["ari"],
                          partition_ari=1.0, run=record["run_id"], capsule=record["capsule_id"])


@pytest.mark.skipif(not os.getenv("OPERONSI_SPATIAL_REFERENCE_OUT"), reason="Requires paired 151673 series")
def test_independent_spatial_series(record_property):
    import numpy as np
    import pandas as pd
    import scipy
    import sklearn

    roots = [Path(os.environ[key]) for key in ("OPERONSI_SPATIAL_LINUX", "OPERONSI_SPATIAL_WINDOWS")]
    output = Path(os.environ["OPERONSI_SPATIAL_REFERENCE_OUT"])
    design = _design()
    assert all(json.loads((p / "design.json").read_bytes()) == design for p in roots)
    raw = _inputs()
    inputs = _independent_inputs(raw)
    output.mkdir()
    trials = {}
    predictions = {}
    invariant = {}
    for i, item in enumerate(design["variants"]):
        source = roots[i % 2] / item["case"]
        meta = json.loads((source / "proof.json").read_bytes())
        assert all(meta[k] == v for k, v in item.items())
        assert all(_hash(source / name) == digest for name, digest in meta["files"].items())
        record = json.loads((source / "record.json").read_bytes())["record"]
        condition = item["rounds"], item["seed"]
        _verify(record, _case(*condition), raw, source)
        assert meta["run"] == record["run_id"] and meta["capsule"] == record["capsule_id"]
        for s in record["steps"]:
            if s["id"] in {"domains", "evaluate", "write"}:
                continue
            key = s["id"], item["rounds"] if s["id"] == "smooth" else None
            assert invariant.setdefault(key, s["outputs_sha256"]) == s["outputs_sha256"]
        prediction, result = _check_trial(inputs, item, record, output)
        predictions[condition] = prediction
        trials[item["case"]] = dict(item, **result)
        record_property("spatial_reference_trial", json.dumps(trials[item["case"]], allow_nan=False))
    assert len({x["run"] for x in trials.values()}) == len({x["capsule"] for x in trials.values()}) == 20
    paired = []
    for left, right in combinations(CONDITIONS, 2):
        if left[0] == right[0] or left[1] == right[1]:
            paired.append(dict(a=left, b=right, fixed="rounds" if left[0] == right[0] else "seed",
                               **_match(predictions[left], predictions[right])))
    assert len(paired) == 4 * 10 + len(SEEDS) * 6
    report = dict(acceptance=False, researcher_review=None, methods={
        "numpy": np.__version__, "pandas": pd.__version__, "scipy": scipy.__version__, "sklearn": sklearn.__version__,
        "kmeans": {"n_init": 1, "algorithm": "lloyd", "tol": 0, "max_iter": 100, "clusters": 7},
        "reference": "matched stage inputs", "lattice": "cKDTree", "scaling": "StandardScaler",
        "clustering": "KMeans", "metric": "adjusted_rand_score", "alignment": "linear_sum_assignment"},
        input_sha256=design["input_sha256"], baseline=design["baseline"], trials=trials, paired=paired)
    _write(output / "comparisons.json", report)
    record_property("spatial_comparison_sha256", _hash(output / "comparisons.json"))
