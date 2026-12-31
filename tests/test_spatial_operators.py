"""Check numerical boundaries and frozen declarations from docs/protocol/operator.md."""

from copy import deepcopy
import math
import runpy

import pytest

from operonsi.capsules.interpreter import check_trusted
from operonsi.libraries.manifest import operator_entries
from operonsi.libraries.package import read_library_wheel
from scripts import build_spatial_library as spatial


def invoke(name, inputs, **params):
    original = deepcopy(inputs)
    module = runpy.run_path(str(spatial.SOURCES / (name + ".py")))
    output = module["run"](inputs, params)
    assert inputs == original and output.keys() == module["OUTPUTS"].keys()
    return output


def form(values=(2, 2, 3, 3)):
    n = len(values)
    fields = {"spot": [f"p{i}" for i in range(n)], "x": list(range(n)), "y": [1] * n,
              "row": ["0"] * n, "col": [str(i * 2) for i in range(n)], "total": ["10"] * n}
    return dict(dims=["sample", "feature"], data=[[v] for v in values],
                labels={"sample": {str(i): i for i in range(n)}, "feature": {"f": 0}},
                info={**fields, "missing_code": None}, axis_info={"sample": list(fields)})


def test_stationary_centers_converge_in_one_iteration():
    params = dict(clusters=2, seed=1, iterations=1)
    result = invoke("partition", {"form": form()}, **params)
    assert result["summary"] == dict(initial_indices=[1, 3], sizes=[2, 2], iterations=1, inertia=0)
    assert result["assignments"]["data"] == [[0], [0], [1], [1]]
    with pytest.raises(ValueError, match="did not converge"):
        invoke("partition", {"form": form([1, 2, 7, 8])}, **params)
    with pytest.raises(ValueError, match="distinct"):
        invoke("partition", {"form": form([1, 1, 1])}, **params)


def test_smoothing_includes_self_and_requires_same_lattice():
    data = form([0, 3, 6, 9])
    graph = invoke("neighbors", {"form": data})["graph"]
    assert graph["data"] == [[1] + [None] * 5, [0, 2] + [None] * 4,
                             [1, 3] + [None] * 4, [2] + [None] * 5]
    assert graph["labels"]["feature"] == {f"neighbor_{i+1}": i for i in range(6)}
    assert graph["labels"]["sample"] == data["labels"]["sample"]
    assert graph["axis_info"] == {"sample": ["spot", "row", "col"]}
    assert graph["info"] == {k: data["info"][k] for k in ("spot", "row", "col", "missing_code")}
    inputs = dict(form=data, graph=graph)
    assert invoke("smooth", inputs, rounds=1)["form"]["data"] == [[1.5], [3], [6], [7.5]]
    assert invoke("smooth", inputs, rounds=2)["form"]["data"] == [[2.25], [3.5], [5.5], [6.75]]
    for field, bad in [("spot", list(reversed(graph["info"]["spot"]))), ("row", ["2"] * 4),
                       ("col", ["0", "2", "4", "8"]), ("missing_code", -1)]:
        with pytest.raises(ValueError):
            invoke("smooth", dict(form=data, graph=dict(graph, info=dict(graph["info"], **{field: bad}))), rounds=1)
    for bad in ([None] * 6, [0, 0], [0, 0] + [None] * 4, [0, None, 2] + [None] * 3, [0, True] + [None] * 4,
                [0, 2.0] + [None] * 4, [0, 1] + [None] * 4, [2, 0] + [None] * 4, [0, 4] + [None] * 4):
        broken = deepcopy(inputs)
        broken["graph"]["data"][1] = bad
        with pytest.raises(ValueError):
            invoke("smooth", broken, rounds=1)


@pytest.mark.parametrize("col", [["x", "2"], ["-1", "1"], [False, "2"], [0.0, 2], [0, 1],
                                 ["0", 0], ["０", 2], [0, 10000002], ["000000000", "2"]])
def test_smooth_checks_even_identical_coordinates(col):
    data = form([2, 4])
    graph = invoke("neighbors", {"form": data})["graph"]
    data["info"]["col"] = graph["info"]["col"] = col
    with pytest.raises(ValueError, match="lattice coordinates"):
        invoke("smooth", dict(form=data, graph=graph), rounds=1)


def test_smooth_accepts_integer_coordinates_without_changing_input_spelling():
    data = form([2, 4])
    data["info"]["row"] = ["00", "0"]
    graph = invoke("neighbors", {"form": data})["graph"]
    graph["info"].update(row=[0, 0], col=[0, 2])
    result = invoke("smooth", dict(form=data, graph=graph), rounds=1)["form"]
    assert result["data"] == [[3], [3]]
    assert result["info"]["row"] == ["00", "0"] and result["info"]["col"] == ["0", "2"]
    graph["info"]["row"][0] = False
    with pytest.raises(ValueError, match="lattice coordinates"):
        invoke("smooth", dict(form=data, graph=graph), rounds=1)


@pytest.mark.parametrize("value", [True, None, -1, 1.5, 11, float("nan"), float("inf")])
def test_normalize_against_complete_total(value):
    source = form([2])
    source["info"]["representation"] = "counts"
    valid = invoke("normalize", {"form": source}, target=100)
    assert valid["form"]["data"] == [[round(math.log1p(20), 8)]]
    source["data"] = [[value]]
    with pytest.raises(ValueError, match="nonnegative counts"):
        invoke("normalize", {"form": source}, target=100)


@pytest.mark.parametrize("properties", [
    {"transform": "rank", "method": "dense", "normal_score": False},
    {"transform": "winsorize", "lower": 1, "upper": 99},
    {"representation": "scaled"}, {"transform": "spatial.normalize"},
])
def test_spatial_value_changes_do_not_leave_obsolete_metadata(properties):
    data = form()
    data["info"].update(properties, batch=["B"] * 4, extra={"note": "kept"}, ploidy=2, alphabet="ACGT",
                        encoders={"sample": {"spot": {}, "0": {}}, "feature": {"f": {}}})
    data["axis_info"]["sample"].append("batch")
    graph = invoke("neighbors", {"form": data})["graph"]
    with pytest.raises(ValueError, match="info.transform"):
        invoke("normalize", {"form": data}, target=100)
    smoothed = invoke("smooth", {"form": data, "graph": graph}, rounds=1)["form"]
    expected = dict(form()["info"], batch=["B"] * 4, extra={"note": "kept"}, encoders={"sample": {"spot": {}}})
    assert smoothed["info"] == dict(expected, transform="spatial.smooth")
    assert smoothed["axis_info"] == data["axis_info"]
    for key in properties:
        del data["info"][key]
    data["info"]["representation"] = "counts"
    normalized = invoke("normalize", {"form": data}, target=100)["form"]
    assert normalized["info"] == dict(expected, transform="spatial.normalize")
    assert normalized["axis_info"] == data["axis_info"]


@pytest.mark.parametrize("bad", [None, [], {"feature": None}])
def test_invalid_spatial_encodings(bad):
    data = form()
    data["info"]["representation"] = "counts"
    data["info"]["encoders"] = bad
    graph = invoke("neighbors", {"form": data})["graph"]
    with pytest.raises(ValueError, match="info.encoders"):
        invoke("normalize", {"form": data}, target=100)
    with pytest.raises(ValueError, match="info.encoders"):
        invoke("smooth", {"form": data, "graph": graph}, rounds=1)


def test_trust_requires_exact_source_declaration_and_version(tmp_path):
    package = read_library_wheel(spatial.build(tmp_path))
    for meta, path, _ in operator_entries(package["manifest"], package["files"]):
        key = ("operonsi-spatial", "1.3.0", meta["operator_id"])
        source = package["files"][path].decode()
        check_trusted({key: (meta, source)})
        with pytest.raises(ValueError, match="source"):
            check_trusted({key: (meta, source + "\n")})
        with pytest.raises(ValueError, match="metadata"):
            check_trusted({key: ({**meta, "outputs": {"other": "form"}}, source)})
        with pytest.raises(ValueError, match="unapproved"):
            check_trusted({(key[0], "1.0.3", key[2]): ({**meta, "library_version": "1.0.3"}, source)})
