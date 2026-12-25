"""Check numerical boundaries and frozen declarations from docs/protocol/operator.md."""

from copy import deepcopy
import math
import runpy

import pytest

from operon.capsules.interpreter import check_trusted
from operon.libraries.manifest import operator_entries
from operon.libraries.package import read_library_wheel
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
    assert graph["neighbors"] == [[1], [0, 2], [1, 3], [2]]
    inputs = dict(form=data, graph=graph)
    assert invoke("smooth", inputs, rounds=1)["form"]["data"] == [[1.5], [3], [6], [7.5]]
    assert invoke("smooth", inputs, rounds=2)["form"]["data"] == [[2.25], [3.5], [5.5], [6.75]]
    for field, bad in [("spots", list(reversed(graph["spots"]))), ("row", ["2"] * 4),
                       ("col", ["0", "2", "4", "8"]), ("neighbors", [[1], [], [3], [2]])]:
        with pytest.raises(ValueError):
            invoke("smooth", dict(form=data, graph={**graph, field: bad}), rounds=1)


@pytest.mark.parametrize("value", [True, None, -1, 1.5, 11, float("nan"), float("inf")])
def test_normalize_against_complete_total(value):
    valid = invoke("normalize", {"form": form([2])}, target=100)
    assert valid["form"]["data"] == [[round(math.log1p(20), 8)]]
    with pytest.raises(ValueError):
        invoke("normalize", {"form": form([value])}, target=100)


def test_trust_requires_exact_source_declaration_and_version(tmp_path):
    package = read_library_wheel(spatial.build(tmp_path))
    for meta, path, _ in operator_entries(package["manifest"], package["files"]):
        key = ("operon-spatial", "1.0.1", meta["operator_id"])
        source = package["files"][path].decode()
        check_trusted({key: (meta, source)})
        with pytest.raises(ValueError, match="source"):
            check_trusted({key: (meta, source + "\n")})
        with pytest.raises(ValueError, match="metadata"):
            check_trusted({key: ({**meta, "outputs": {"other": "json"}}, source)})
        with pytest.raises(ValueError, match="unapproved"):
            check_trusted({(key[0], "1.0.2", key[2]): ({**meta, "library_version": "1.0.2"}, source)})
