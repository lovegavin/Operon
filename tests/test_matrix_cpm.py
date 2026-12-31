"""Independent scale and applicability checks under docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
import json
import runpy

import pytest

from operonsi.capsules.validation import canonical
from scripts.build_matrix_library import SOURCES
from scripts.check_form_info import check_output


PARAMS = {"sample_key": "id"}


def _fixture():
    return dict(dims=["sample", "feature"], data=[[0, 1], [2, 5], [0, 0], [7, 4]],
                labels=dict(sample={"a": 0, "b": 1, "c": 2, "d": 3}, feature={"A": 0, "B": 1}),
                axis_info=dict(sample=["id", "total", "batch"], feature=["category"]),
                info=dict(missing_code=None, representation="counts", id=["001", "1", "甲", "q,2"],
                          total=["0003", 7, "31", 99], batch=["A", "A", "B", "C"], category=["X", "Y"],
                          encoders={"sample": {"batch": {"A": 0, "B": 1, "C": 2}},
                                    "feature": {"A": {"none": 0}}}, extra="retained"))


def _invoke(name, form, params=PARAMS):
    return runpy.run_path(str(SOURCES / (name + ".py")))["run"]({"form": form}, dict(params))


def measurement():
    import pandas as pd

    incoming = _fixture()
    original = deepcopy(incoming)
    frame = pd.DataFrame(incoming["data"], index=incoming["info"]["id"], columns=["A", "B"])
    totals = pd.Series({"q,2": 99, "甲": 31, "1": 7, "001": 3})
    reference = frame.mul(1_000_000).div(totals, axis="index").loc[frame.index, frame.columns]
    output = dict(dims=["sample", "feature"], data=reference.to_numpy().tolist(),
                  labels=dict(sample={"a": 0, "b": 1, "c": 2, "d": 3}, feature={"A": 0, "B": 1}),
                  axis_info=dict(sample=["id", "total", "batch"], feature=["category"]),
                  info=dict(missing_code=None, transform="cpm", id=["001", "1", "甲", "q,2"],
                            total=["0003", 7, "31", 99], batch=["A", "A", "B", "C"], category=["X", "Y"],
                            encoders={"sample": {"batch": {"A": 0, "B": 1, "C": 2}}}, extra="retained"))
    expected = dict(form=output, summary=dict(samples=4, features=2, min_total=3, max_total=99))
    result = _invoke("cpm", incoming)
    assert original == incoming and canonical(result) == canonical(expected)
    check_output(result["form"])
    case = dict(input=dict(source="Synthetic counts with known full totals including omitted features.", form=incoming),
                parameters=PARAMS, reference=dict(implementation="pandas.DataFrame.mul/div", version=pd.__version__),
                expected=expected, observed=result, metric="exact", tolerance=0, deviation=0, conclusion="pass",
                scope="Four labeled rows, two features, original totals as integers or text. Includes a zero subtotal.",
                limitations="No missing counts. Units and the supplied totals need independent source confirmation.")
    return dict(source_sha256=sha256((SOURCES / "cpm.py").read_text(encoding="utf-8").encode()).hexdigest(),
                cases=[case])


def test_cpm_matches_recorded_reference(record_property):
    pytest.importorskip("pandas")
    measured = measurement()
    recorded = json.loads((SOURCES / "cpm.validation.json").read_bytes())
    record_property("cpm_reference", canonical(measured).decode())
    assert recorded["cases"][0]["reference"]["version"]
    measured["cases"][0]["reference"]["version"] = recorded["cases"][0]["reference"]["version"]
    assert canonical(measured) == canonical(recorded)


@pytest.mark.parametrize("state", ["counts", "copy_number", "scaled", "unknown", None])
def test_select_and_cpm_with_identical_values_and_different_provenance(state, record_property):
    form = _fixture()
    if state is None:
        del form["info"]["representation"]
    else:
        form["info"]["representation"] = state
    selected = _invoke("select", form, dict(PARAMS, features='["B"]', samples='["q,2","001"]'))["form"]
    assert selected["data"] == [[4], [1]] and selected["info"]["id"] == ["q,2", "001"]
    assert selected["info"]["total"] == [99, "0003"] and selected["info"].get("representation") == state
    if state == "counts":
        cpm = _invoke("cpm", selected)["form"]
        assert cpm["data"] == [[4_000_000 / 99], [1_000_000 / 3]]
        assert cpm["info"]["transform"] == "cpm" and "representation" not in cpm["info"]
        with pytest.raises(ValueError, match="source counts"):
            _invoke("cpm", cpm)
    else:
        with pytest.raises(ValueError, match="source counts"):
            _invoke("cpm", selected)
    record_property("cpm_state", json.dumps(dict(state=state, selection=True, conversion=state=="counts")))


@pytest.mark.parametrize("value", [None, 0, True, -1, 3.0, 3.5, 2**53, "¼", "８", "+3", "000", "3.0", "", " 3"])
def test_invalid_total(value):
    form = _fixture()
    form["info"]["total"][0] = value
    with pytest.raises(ValueError, match="total"):
        _invoke("cpm", form)


@pytest.mark.parametrize("value", [True, None, -1, 0.75, "2", 3, 4, float("inf"), float("nan")])
def test_invalid_counts_or_subtotal_above_total(value):
    form = _fixture()
    form["data"][0][0] = value
    with pytest.raises(ValueError, match="counts"):
        _invoke("cpm", form)


@pytest.mark.parametrize("case", ["axis", "labels", "marker", "ragged", "duplicate", "blank", "unbound",
                                  "missing", "extra", "encoder", "transform", "method", "normal_score", "lower", "upper"])
def test_reject_conflicting_properties_and_misalignment(case):
    form = _fixture()
    info = form["info"]
    if case == "axis":
        form["dims"].reverse()
    elif case == "labels":
        form["labels"]["feature"]["B"] = 0
    elif case == "marker":
        info.pop("missing_code")
    elif case == "ragged":
        form["data"][-1].pop()
    elif case in ("duplicate", "blank"):
        info["id"][1] = "001" if case == "duplicate" else " "
    elif case == "unbound":
        form["axis_info"]["sample"].remove("total")
    elif case == "missing":
        del info["total"]
    elif case == "extra":
        info["total"].append(4)
    elif case == "encoder":
        info["encoders"]["feature"]["absent"] = {}
    else:
        info[case] = "unexpected"
    with pytest.raises(ValueError):
        _invoke("cpm", form)


def test_largest_totals_do_not_round_intermediate_products():
    form = _fixture()
    total = 2**53 - 1
    form["info"]["total"][0] = str(total)
    form["data"][0] = [total - 19, 19.0]
    result = _invoke("cpm", form)["form"]
    assert result["data"][0] == [float(Fraction(1_000_000 * x, total)) for x in (total - 19, 19)]
