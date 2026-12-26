"""Independent matrix comparisons and rejection cases under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json
import runpy
from sys import float_info

import pytest

from operon.capsules.validation import canonical
from scripts.build_matrix_library import SOURCES, TITLES
from scripts.check_form_info import check_output

IDS = ["001", "1", "００１", "q,2"]
FEATURES = ["a", "b", "β"]
PARAMS = {
    "select": {"sample_key": "id", "samples": '["q,2", "001", "００１"]', "features": '["β", "a"]'},
    "score_difference": {"sample_key": "id", "left_state": "scaled", "right_state": "zscore"},
}
REFERENCE = {
    "select": ("pandas.DataFrame.loc", "Reorder and subset two axes, with missing cells and aligned annotations."),
    "score_difference": ("pandas.DataFrame.sub", "Subtract matched standardized scores with reordered rows, columns and nulls."),
}
SCOPE = "Small synthetic matrices with distinct text IDs and sample rows. No claim for unverified units or population comparability."


def _form():
    return dict(dims=["sample", "feature"], data=[[1.0, None, -1.5], [1.0, 2.5, -0.5],
                                               [0.5, -1.0, None], [0.0, 1.0, 2.0]],
                labels=dict(sample={f"s{i}": i for i in range(4)}, feature={"a": 0, "b": 1, "β": 2}),
                axis_info=dict(sample=["id", "batch"], feature=["unit"]),
                info=dict(missing_code=None, representation="scaled", id=IDS.copy(), batch=["A", "A", "B", "C"],
                          unit=["u", "v", "w"], encoders={"sample": {"batch": {"A": 0, "B": 1, "C": 2}}},
                          unbound="source note"))


def _inputs(name):
    if name == "select":
        form = _form()
        form["info"]["encoders"]["feature"] = {"a": {}, "b": {}}
        return {"form": form}
    right = dict(dims=["sample", "feature"], data=[[1.0, 1.25, 2.0], [0.25, 0.75, None],
                                                 [-1.0, 0.0, 1.5], [None, 2.25, 0.5]],
                 labels=dict(sample={"t0": 0, "t1": 1, "t2": 2, "t3": 3}, feature={"β": 0, "b": 1, "a": 2}),
                 axis_info=dict(sample=["id"]), info=dict(missing_code=None, transform="zscore",
                                                           id=["1", "q,2", "001", "００１"]))
    return {"left": _form(), "right": right}


def _dataframe(form):
    import pandas as pd

    features = sorted(form["labels"]["feature"], key=form["labels"]["feature"].get)
    return pd.DataFrame(form["data"], index=form["info"]["id"], columns=features, dtype=float)


def _reference(name, inputs):
    if name == "select":
        data = _dataframe(inputs["form"]).loc[["q,2", "001", "００１"], ["β", "a"]]
        form = dict(dims=["sample", "feature"], labels=dict(sample={"s3": 0, "s0": 1, "s2": 2}, feature={"β": 0, "a": 1}),
                    axis_info=dict(sample=["id", "batch"], feature=["unit"]),
                    info=dict(missing_code=None, representation="scaled", id=["q,2", "001", "００１"], batch=["C", "A", "B"],
                              unit=["w", "u"], encoders={"sample": {"batch": {"A": 0, "B": 1, "C": 2}},
                                                         "feature": {"a": {}}}, unbound="source note"))
        summary = dict(input_shape=[4, 3], output_shape=[3, 2])
    else:
        data = _dataframe(inputs["left"]).sub(_dataframe(inputs["right"])).loc[IDS, FEATURES]
        form = _form()
        form["info"].pop("unbound")
        form["info"].pop("representation")
        form["info"]["transform"] = "score_difference"
        summary = dict(samples=4, features=3, samples_reordered=True, features_reordered=True,
                       missing=int(data.isna().to_numpy().sum()))
    assert data.index.tolist() == form["info"]["id"]
    form["data"] = data.astype(object).where(data.notna(), None).to_numpy().tolist()
    return dict(form=form, summary=summary)


def _run(name):
    return runpy.run_path(str(SOURCES / (name + ".py")))["run"]


def measurement(name):
    import pandas as pd

    params = deepcopy(PARAMS[name])
    inputs = _inputs(name)
    before = deepcopy((params, inputs))
    expected = _reference(name, inputs)
    actual = _run(name)(inputs, params)
    assert before == (params, inputs)
    check_output(actual["form"])
    deviation = int(canonical(actual) != canonical(expected))
    assert deviation == 0
    implementation, scope = REFERENCE[name]
    case = dict(input=dict(source="Synthetic 4 by 3 matrix fixture with text IDs and nulls", inputs=inputs),
                parameters=params, reference=dict(implementation=implementation, version=pd.__version__),
                expected=expected, observed=actual, metric="exact", tolerance=0, deviation=deviation,
                scope=scope, limitations=SCOPE, conclusion="pass")
    return dict(source_sha256=sha256((SOURCES / (name + ".py")).read_text(encoding="utf-8").encode()).hexdigest(),
                cases=[case])


@pytest.mark.parametrize("name", sorted(TITLES))
def test_reference_matches_recorded_inputs_metadata_and_cells(name, record_property):
    pytest.importorskip("pandas")
    current = measurement(name)
    stored = json.loads((SOURCES / (name + ".validation.json")).read_bytes())
    item, = current["cases"]
    recorded, = stored["cases"]
    assert recorded["reference"]["version"] and current["source_sha256"] == stored["source_sha256"]
    assert canonical(dict(item, reference=dict(item["reference"], version=recorded["reference"]["version"]))) == canonical(recorded)
    record_property("matrix_validation", canonical(dict(operator=name, measurements=current)).decode())


@pytest.mark.parametrize("name", sorted(TITLES))
@pytest.mark.parametrize("problem", ["duplicate", "blank", "numeric", "unbound", "marker", "shape", "indices",
                                      "bad_annotation", "nonfinite", "encoder", "axis", "reserved", "empty"])
def test_invalid_matrix_inputs(name, problem):
    inputs = _inputs(name)
    matrix = inputs["form" if name == "select" else "right"]
    if problem in ("duplicate", "blank", "numeric"):
        ids = matrix["info"]["id"]
        ids[0] = {"duplicate": ids[1], "blank": " ", "numeric": 1}[problem]
    elif problem == "unbound":
        matrix["axis_info"].pop("sample")
    elif problem == "marker":
        matrix["info"].pop("missing_code")
    elif problem == "shape":
        matrix["data"][1].pop()
    elif problem == "indices":
        matrix["labels"]["feature"]["b"] = 22
    elif problem == "bad_annotation":
        matrix["info"]["id"].pop()
    elif problem == "nonfinite":
        matrix["data"][0][0] = float("inf")
    elif problem == "encoder":
        matrix["info"]["encoders"] = {"feature": {"lost": {}}}
    elif problem == "axis":
        matrix["dims"].reverse()
    elif problem == "reserved":
        matrix["axis_info"]["sample"].append("transform")
        matrix["info"]["transform"] = IDS.copy()
    else:
        matrix["data"] = []
    with pytest.raises(ValueError):
        _run(name)(inputs, PARAMS[name])


@pytest.mark.parametrize("selector", ["1", "[]", "{}", '["a","a"]', '["a",1]', '["missing"]', "a,b", '[" "]'])
def test_invalid_selection(selector):
    with pytest.raises(ValueError, match="features"):
        _run("select")(_inputs("select"), dict(PARAMS["select"], features=selector))


@pytest.mark.parametrize("change", ["scope", "features", "missing", "wrong", "params", "conflict", "unknown"])
def test_refuse_incomparable_branches(change):
    inputs = _inputs("score_difference")
    params = dict(PARAMS["score_difference"])
    right = inputs["right"]
    reason = "score state"
    if change == "scope":
        right["info"]["id"][0] = "01"
        reason = "Sample ID sets"
    elif change == "features":
        right["labels"]["feature"]["c"] = right["labels"]["feature"].pop("b")
        reason = "Feature sets"
    elif change == "missing":
        inputs["left"]["info"].pop("representation")
    elif change == "wrong":
        right["info"]["transform"] = "rank"
    elif change == "params":
        right["info"]["normal_score"] = True
    elif change == "conflict":
        right["info"]["representation"] = "scaled"
    else:
        params["left_state"] = "arbitrary"
        reason = "left_state"
    with pytest.raises(ValueError, match=reason):
        _run("score_difference")(inputs, params)


def test_exact_mixed_integer_difference_and_overflow_rejection():
    inputs = _inputs("score_difference")
    left, right = inputs["left"], inputs["right"]
    left["data"][0][0] = 2**60 + 1
    right["data"][2][2] = float(2**60)
    run = _run("score_difference")
    assert run(inputs, PARAMS["score_difference"])["form"]["data"][0][0] == 1.0
    left["data"][0][0], right["data"][2][2] = float_info.max, -float_info.max
    with pytest.raises(ValueError, match="finite range"):
        run(inputs, PARAMS["score_difference"])
