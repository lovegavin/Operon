"""Independent synthetic partition checks for docs/protocol/operator.md."""

from copy import deepcopy
import csv
from fractions import Fraction
from io import StringIO
from itertools import combinations, permutations
import json
from pathlib import Path
import runpy

import pytest


SPATIAL = Path(__file__).resolve().parents[1] / "library/spatial"
MODULE = runpy.run_path(str(SPATIAL / "agreement.py"))
READER = runpy.run_path(str(SPATIAL / "read_reference.py"))
run = MODULE["run"]


def _read(text):
    return READER["run"]({"text": text}, {})["form"]


def _inputs(clusters, truth):
    n = len(clusters)
    ids = [f"p{i}" for i in range(n)]
    form = dict(dims=["sample", "feature"], data=[[c] for c in clusters],
                labels={"feature": {"cluster": 0}, "sample": {str(i): i for i in range(n)}},
                info=dict(spot=ids, x=list(range(n)), y=[10_000_000] * n, missing_code=None),
                axis_info={"sample": ["spot", "x", "y"]})
    reference = StringIO(newline="")
    writer = csv.writer(reference)
    writer.writerow(["spot", "label"])
    writer.writerows(reversed(list(zip(ids, truth, strict=True))))
    return {"assignments": form, "reference": _read("\ufeff" + reference.getvalue())}


def _partitions(n):
    if n == 1:
        yield [0]
        return
    for prefix in _partitions(n - 1):
        for value in range(max(prefix) + 2):
            yield [*prefix, value]


def _pair_score(a, b):
    # Direct pair decisions and exact rational expected agreement, no contingency table.
    pairs = list(combinations(range(len(a)), 2))
    if not pairs:
        return 1.0
    left = {(i, j) for i, j in pairs if a[i] == a[j]}
    right = {(i, j) for i, j in pairs if b[i] == b[j]}
    actual = 1 - Fraction(len(left ^ right), len(pairs))
    p, q = Fraction(len(left), len(pairs)), Fraction(len(right), len(pairs))
    expected = p * q + (1 - p) * (1 - q)
    return 1.0 if expected == 1 else float((actual - expected) / (1 - expected))


def test_every_pair_of_partitions_through_five_points(record_property):
    checked = 0
    for n in range(1, 6):
        for a in _partitions(n):
            for b in _partitions(n):
                summary = run(_inputs(a, b), {})["summary"]
                assert summary["ari"] == _pair_score(a, b)
                k, m = max(a) + 1, max(b) + 1
                candidates = permutations(range(max(k, m)), k)
                optimum = max(sum(cols[i] == j for i, j in zip(a, b)) for cols in candidates)
                mapping = summary["mapping"]
                used = [col for col in mapping if col is not None]
                assert len(mapping) == k and len(used) == len(set(used)) == min(k, m)
                assert all(0 <= col < m for col in used)
                assert summary["matched"] == optimum == sum(mapping[i] == j for i, j in zip(a, b))
                checked += 1
    assert checked == 2959
    record_property("exact_pair_and_permutation_cases", checked)


def test_labels_follow_ids_and_ignore_unlabeled_points():
    inputs = _inputs([1, 0, 0, 2, 1], ["z", "α,b", "", None, "z"])
    before = deepcopy(inputs)
    summary = dict(total=5, evaluated=3, unlabeled=2, ari=1.0, labels=["z", "α,b"],
                   contingency=[[0, 1], [2, 0], [0, 0]], matched=3, mapping=[1, 0, None])
    form = inputs["assignments"]
    expected = dict(dims=form["dims"], data=[[1, 0], [0, 1], [0, None], [2, None], [1, 0]],
                    labels=dict(sample=form["labels"]["sample"], feature={"cluster": 0, "label": 1}),
                    info=dict(form["info"], encoders={"feature": {"label": {"z": 0, "α,b": 1}}}),
                    axis_info=form["axis_info"])
    result = run(inputs, {})
    assert inputs == before and inputs["reference"]["info"]["spot"] == list(reversed(form["info"]["spot"]))
    assert json.loads(json.dumps(result, allow_nan=False)) == {"summary": summary, "comparison": expected}


def test_color_assignment_is_global_and_independent_of_ari():
    clusters = [0] * 9 + [1] * 4
    labels = ["a"] * 5 + ["b"] * 4 + ["a"] * 4
    summary = run(_inputs(clusters, labels), {})["summary"]
    assert summary["contingency"] == [[5, 4], [4, 0]]
    assert summary["matched"] == 8 and summary["mapping"] == [1, 0]
    assert summary["ari"] == _pair_score(clusters, labels)
    assert run(_inputs([0, 0, 1, 1], ["b", "a", "a", "b"]), {})["summary"]["ari"] == -0.5


def test_large_partition_matches_sklearn(record_property):
    sklearn = pytest.importorskip("sklearn")
    from sklearn.metrics import adjusted_rand_score

    clusters = [i % 10 for i in range(10_000)]
    truth = [None if i % 19 == 0 else (c + i // 47) % 10 for i, c in enumerate(clusters)]
    labeled = [(a, b) for a, b in zip(clusters, truth) if b is not None]
    expected = adjusted_rand_score(*zip(*labeled))
    summary = run(_inputs(clusters, truth), {})["summary"]
    assert summary["ari"] == pytest.approx(expected, abs=1e-15, rel=0)
    assert summary["evaluated"] == len(labeled)
    record_property("adjusted_rand_score", json.dumps(dict(
        sklearn=sklearn.__version__, expected=expected, observed=summary["ari"], rows=len(clusters))))


@pytest.mark.parametrize("text", [
    None, "", "label,spot\na,p0\nb,p1", "spot,label\np0,a", "spot,label\np0,a\np0,b",
    "spot,label\np0,a\nother,b", "spot,label\np0,a\n,b", "spot,label\np0,a,b\np1,c",
    "spot,label\np0,\np1,", "spot,label\np0,a\np1, ", 'spot,label\np0,a\np1,"b',
    "spot,label\np0,a\np1,b\x00", "spot,label\np0,a\np1,b\n\n",
])
def test_reference_must_match_exactly(text):
    with pytest.raises(ValueError):
        run({**_inputs([0, 1], ["a", "b"]), "reference": _read(text)}, {})


@pytest.mark.parametrize("path,bad", [
    (("dims",), ["feature", "sample"]), (("axis_info",), {}), (("axis_info", "sample"), ["x", "y"]),
    (("labels", "sample"), {"a": 0, "b": 0}), (("labels", "feature"), {"cluster": False}),
    (("info", "spot"), ["p0", "p0"]), (("info", "spot"), ["", "p1"]), (("info", "spot"), [0, "p1"]),
    (("info", "x"), [1, 1]), (("info", "x"), [-1, 2]), (("info", "x"), [0.0, 1]),
    (("info", "y"), [0, True]), (("info", "y"), [1]), (("info", "y"), [0, 10_000_001]),
    (("data",), []), (("data",), [[0], [2]]), (("data",), [[1], [1]]), (("data",), [[0], [-1]]),
    (("data",), [[True], [0]]), (("data",), [[0.0], [1]]), (("data",), [[0, 0], [1]]),
])
def test_wrong_form_or_value_rejected(path, bad):
    inputs = _inputs([0, 1], ["a", "b"])
    obj = inputs["assignments"]
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = bad
    with pytest.raises(ValueError):
        run(inputs, {})


@pytest.mark.parametrize("path,bad", [
    (("dims",), ["feature", "sample"]), (("axis_info",), {}), (("labels", "feature"), {"label": False}),
    (("info", "spot"), ["p1", "p1"]), (("info", "spot"), ["p1", "other"]), (("info", "missing_code"), -1),
    (("info", "encoders"), {}), (("info", "encoders", "feature", "label"), {"a": 0, "b": 0}),
    (("info", "encoders", "feature", "label"), {"a": False, "b": 1}),
    (("data",), [[1], [True]]), (("data",), [[1], [0.0]]), (("data",), [[0], [2]]),
    (("data",), [[1], [1]]), (("data",), [[None], [None]]),
])
def test_reference_form_must_match_encoding_and_ids(path, bad):
    inputs = _inputs([0, 1], ["a", "b"])
    obj = inputs["reference"]
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = bad
    with pytest.raises(ValueError):
        run(inputs, {})


def test_size_and_contract_limits():
    assert READER["INPUTS"] == {"text": "text"} and READER["OUTPUTS"] == {"form": "form"}
    assert MODULE["INPUTS"] == {"assignments": "form", "reference": "form"}
    assert MODULE["PARAMETERS"] == {} and MODULE["OUTPUTS"] == {"summary": "json", "comparison": "form"}
    for inputs in (_inputs(range(11), ["a"] * 11), {}, {**_inputs([0], ["a"]), "extra": 0},
                   {**_inputs([0], ["a"]), "reference": "spot,label\np0,a\n"}):
        with pytest.raises(ValueError):
            run(inputs, {})
    for n, truth in [(11, range(11)), (10_001, ["a"] * 10_001)]:
        with pytest.raises(ValueError):
            _inputs([0] * n, truth)
    with pytest.raises(ValueError):
        run(_inputs([0], ["a"]), {"extra": 0})
    with pytest.raises(ValueError):
        READER["run"]({"text": "spot,label\np0,a\n"}, {"extra": 0})
