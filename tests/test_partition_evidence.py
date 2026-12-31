"""Compare exact sample correspondence and ordered pairs under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import permutations
import json
from math import isfinite
from random import Random
import runpy

import pytest

from operonsi.capsules.validation import canonical
from scripts import build_partition_library as library
from scripts.check_form_info import check_writes


TOLERANCE = 5e-12
IDS = ["001", "1", "００１", "甲", "a,b", "s5", "s6", "s7", "s8", "s9", "s10"]
LEFT = [0, 0, 0, 1, 1, 1, 1, 1, 2, 2, 2]
RIGHT = [1, 1, 0, 0, 0, 0, 2, 2, 2, 3, 3]
PARAMS = {"sample_key": "object_id"}
PAIR = "pair_confusion_matrix"
COLUMNS = ("left_different_right_different", "left_different_right_same",
           "left_same_right_different", "left_same_right_same")
CASES = ("asymmetric", "renamed", "singletons")


def _column(ids, values, feature):
    return dict(dims=["sample", "feature"], data=[[n] for n in values],
                labels=dict(sample={str(i): i for i in range(len(ids))}, feature={feature: 0}),
                info=dict(missing_code=None, object_id=list(ids), note="input only", source=["source"],
                          encoders={"feature": {feature: {"label " + str(i): i for i in sorted(set(values))}}}),
                axis_info={"sample": ["object_id"], "feature": ["source"]})


def fixture(case):
    other = {"asymmetric": RIGHT, "renamed": [99 - x for x in LEFT], "singletons": list(range(len(IDS)))}[case]
    return dict(left=_column(IDS, LEFT, "cluster"), right=_column(IDS[::-1], other[::-1], "assigned"))


def ordered_counts(a, b):
    assert len(a) == len(b)
    counts = [0] * 4
    for i, j in permutations(range(len(a)), 2):
        counts[2 * (a[i] == a[j]) + (b[i] == b[j])] += 1
    return counts


def reference(name, a, b):
    import sklearn
    from sklearn import metrics

    a, b = list(map(int, a)), list(map(int, b))
    routine = name
    if name == PAIR:
        counts = [int(v) for v in metrics.pair_confusion_matrix(a, b).ravel()]
        if len(a) <= 100:
            assert counts == ordered_counts(a, b)
        expected = dict(zip(COLUMNS, counts, strict=True))
    elif name == "variation_of_information":
        routine = "mutual_info_score + scipy.stats.entropy"
        import scipy
        from scipy.stats import entropy
        from collections import Counter

        ha, hb, joint = (float(entropy(list(Counter(items).values()))) for items in (a, b, zip(a, b, strict=True)))
        vi = ha + hb - 2 * float(metrics.mutual_info_score(a, b))
        expected = dict(variation_of_information_nats=vi, normalized_variation_of_information=vi / joint)
    elif name == "homogeneity_completeness_v_measure":
        values = metrics.homogeneity_completeness_v_measure(a, b, beta=1.0)
        expected = dict(zip(("homogeneity", "completeness", "v_measure"), map(float, values), strict=True))
    else:
        routine = {"adjusted_rand_index": "adjusted_rand_score", "rand_index": "rand_score",
                   "fowlkes_mallows": "fowlkes_mallows_score", "mutual_info_score": "mutual_info_score",
                   "normalized_mutual_info": "normalized_mutual_info_score"}[name]
        kwargs = {"average_method": "arithmetic"} if name == "normalized_mutual_info" else {}
        observed = getattr(metrics, routine)(a, b, **kwargs)
        output = "mutual_information_nats" if name == "mutual_info_score" else name
        expected = {output: float(observed)}
    version = sklearn.__version__
    if name == "variation_of_information":
        version += " + SciPy " + scipy.__version__
    return dict(implementation="sklearn.metrics." + routine, version=version), expected


def verify(name, inputs, result, key="object_id"):
    left, right = (inputs[k] for k in ("left", "right"))
    ids = left["info"][key]
    other = right["info"][key]
    assert len(ids) == len(other) == len(set(ids)) and set(ids) == set(other)
    a = [row[0] for row in left["data"]]
    lookup = dict(zip(other, right["data"], strict=True))
    b = [lookup[k][0] for k in ids]
    ref, expected = reference(name, a, b)
    assert set(result) == {"summary", "form"}
    assert result["summary"] == dict(samples=len(ids), left_classes=len(set(a)), right_classes=len(set(b)),
                                     right_reordered=ids != other)
    form = result["form"]
    check_writes(form)
    assert form == dict(dims=["sample", "feature"], labels=dict(sample={"comparison": 0},
                        feature={k: i for i, k in enumerate(expected)}), data=form["data"],
                        info={"missing_code": None}, axis_info={})
    observed, = form["data"]
    assert all(isfinite(x) for x in observed)
    error = max(abs(x - y) for x, y in zip(observed, expected.values(), strict=True))
    limit = 0 if name == PAIR else TOLERANCE
    assert error <= limit, (name, observed, expected)
    if name == PAIR:
        assert all(type(v) is int for v in observed) and sum(observed) == len(ids) * (len(ids) - 1)
    return ref, expected, observed, error, limit


def measurement(name, path):
    run = runpy.run_path(str(path))["run"]
    cases = []
    for case in CASES:
        inputs, params = fixture(case), PARAMS.copy()
        original = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == original
        ref, expected, actual, error, limit = verify(name, inputs, result)
        cases.append(dict(input=dict(source=f"Synthetic 11-object partitions, {case}, reversed right IDs.",
                                     **inputs, output_columns=list(expected), log=result["summary"]),
                          parameters=params, reference=ref, expected=list(expected.values()), observed=actual,
                          metric="max_abs", tolerance=limit, deviation=error, conclusion="pass",
                          scope="Match complete integer classifications by text ID. Check named columns, sample and "
                                "class counts, removal of annotations and label encodings. Left is the reference.",
                          limitations="Synthetic examples only. No missing classes, partial overlaps or scientific "
                                      "interpretation of agreement. Natural logs and equal weights where applicable."))
    return dict(source_sha256=sha256(path.read_bytes()).hexdigest(), cases=cases)


def _source(name, tmp_path):
    f = tmp_path / (name + ".py")
    f.write_bytes(library.source(name))
    return f


@pytest.mark.parametrize("name", sorted(library.TITLES))
def test_exact_evidence(name, tmp_path, record_property):
    pytest.importorskip("sklearn")
    computed = measurement(name, _source(name, tmp_path))
    original = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert original["source_sha256"] == computed["source_sha256"]
    for a, b in zip(original["cases"], computed["cases"], strict=True):
        assert a["reference"]["implementation"] == b["reference"]["implementation"]
        for k in ("input", "parameters", "metric", "tolerance", "conclusion", "scope", "limitations"):
            assert canonical(a[k]) == canonical(b[k])
        for k in ("expected", "observed"):
            assert max(abs(i - j) for i, j in zip(a[k], b[k], strict=True)) <= a["tolerance"]
    record_property("partition_evidence", canonical(dict(name=name, **computed)).decode())


@pytest.mark.parametrize("name", sorted(library.TITLES))
def test_partition_permutations_and_orientation(name, tmp_path, record_property):
    pytest.importorskip("sklearn")
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    rows = []
    for seed in range(12):
        random = Random(seed)
        size = 20 + 5 * seed
        ids = [str(i) for i in range(size)]
        labels = [0, 1] + [random.randrange(2 + seed) for _ in range(size - 2)]
        assigned = [3, 4] + [random.randrange(3, 8) for _ in range(size - 2)]
        second = list(zip(ids, assigned, strict=True))
        random.shuffle(second)
        right, values = zip(*second, strict=True)
        a, b = _column(ids, labels, "A"), _column(right, values, "B")
        for inputs in [dict(left=a, right=b), dict(left=b, right=a)]:
            output = run(inputs, PARAMS)
            ref, expected, got, error, limit = verify(name, inputs, output)
            rows.append(dict(seed=seed, reversed=inputs["left"] is b, reference=ref, expected=expected,
                             observed=got, deviation=error, tolerance=limit))
    record_property("partition_permutations", canonical(dict(operator=name, cases=rows)).decode())


@pytest.mark.parametrize("fault", [
    "missing", "boolean", "fraction", "precision", "ragged", "unknown_id", "duplicate_id", "empty_id",
    "annotation", "one_class", "encoding", "marker", "unbound", "transform", "count", "dimension",
    "duplicate_position", "unrelated_encoder", "stale_parameter", "parameter", "label_encoding_gap",
])
def test_malformed_partitions_fail_before_summary(tmp_path, fault):
    for name in sorted(library.TITLES):
        run = runpy.run_path(str(_source(name, tmp_path)))["run"]
        params, inputs = PARAMS.copy(), fixture("asymmetric")
        f = inputs["right"]
        info, data = f["info"], f["data"]
        if fault in ("missing", "boolean", "fraction", "precision"):
            data[0][0] = {"missing": None, "boolean": True, "fraction": 0.5, "precision": 2**53}[fault]
        elif fault == "ragged":
            data[0].append(0)
        elif fault in ("unknown_id", "duplicate_id", "empty_id"):
            info["object_id"][0] = {"unknown_id": "extra", "duplicate_id": IDS[0], "empty_id": ""}[fault]
        elif fault == "annotation":
            info["object_id"].pop()
        elif fault == "one_class":
            f["data"] = [[1] for _ in IDS]
        elif fault == "encoding":
            info["encoders"]["feature"]["assigned"]["alias"] = 1
        elif fault == "label_encoding_gap":
            info["encoders"]["feature"]["assigned"].pop("label 0")
        elif fault == "marker":
            del info["missing_code"]
        elif fault == "unbound":
            del f["axis_info"]["sample"]
        elif fault == "transform":
            info["transform"] = "rank"
        elif fault == "count":
            info["representation"] = "counts"
        elif fault == "dimension":
            f["dims"].reverse()
        elif fault == "duplicate_position":
            f["labels"]["sample"]["1"] = 0
        elif fault == "unrelated_encoder":
            info["encoders"]["feature"]["unknown"] = {}
        elif fault == "stale_parameter":
            info["normal_score"] = False
        else:
            params["sample_key"] = "absent"
        before = deepcopy(inputs)
        with pytest.raises(ValueError):
            run(inputs, params)
        assert inputs == before


def test_original_pair_column_interpretation_is_not_inherited(tmp_path, record_property):
    pytest.importorskip("sklearn")
    from scripts.build_official_library import SEED
    from src.task.step.steps.pair_confusion_matrix import PairConfusionMatrixStep
    from test_seed_observation_statistics import _Context, _form
    from inspect import getfile
    from pathlib import Path

    directory = SEED / "src/task/step/steps"
    source = Path(getfile(PairConfusionMatrixStep)).resolve()
    assert source == directory / "pair_confusion_matrix.py"
    step = PairConfusionMatrixStep()
    ctx = _Context(label_a="cluster", label_b="cluster", output="out")
    step.run(ctx, [_form([[v] for v in data], sample=IDS, label=["cluster"]) for data in (LEFT, RIGHT)])
    expected = ordered_counts(LEFT, RIGHT)
    old = ctx["out"]
    named = step.export(ctx)
    assert old.data.ravel().tolist() == expected == [68, 10, 20, 12]
    assert named["same_cluster_same_label"] == expected[0] != expected[3]
    path = _source(PAIR, tmp_path)
    result = runpy.run_path(str(path))["run"](fixture("asymmetric"), PARAMS)
    assert result["form"]["data"] == [expected]
    assert result["form"]["labels"]["feature"] == dict(zip(COLUMNS, range(4), strict=True))
    files = [source, directory / step.parameters_file, directory / "_cluster_agreement.py", directory / "_metric_common.py"]
    record_property("legacy_pair_label_failure", canonical(dict(
        acceptance=False, historical_entry=step.__class__.__module__ + ":" + step.__class__.__name__,
        historical_files={p.relative_to(SEED).as_posix(): sha256(p.read_bytes()).hexdigest() for p in files},
        historical_conclusion="fail", historical_summary=named, historical_labels=old.labels,
        inputs=[LEFT, RIGHT], ordered_pairs=expected, expected_same_same=expected[3],
        corrected=result, corrected_source_sha256=sha256(path.read_bytes()).hexdigest())).decode())
