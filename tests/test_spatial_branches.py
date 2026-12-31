"""Check branching and ordered sample bindings in docs/protocol/{graph,form-info}.md."""

from fractions import Fraction
import json

import pytest

from operonsi import analysis
from scripts import build_spatial_library as spatial
from test_official_form_formats import _node
from test_spatial_capsule import installed


# One complete hexagon with a center, plus an isolated observation.
ROWS = (("001", 1, 3, 7, 42), ("1", 1, 1, 11, 9), ("００１", 1, 5, 6, 3),
        ("D", 0, 2, 1, 7), ("E", 0, 4, 0, 8), ("F", 2, 2, 5, 2),
        ("G", 2, 4, 20, 1), ("孤立", 8, 8, 23, 100))


def _spec():
    def reader(name):
        return dict(_node("read_table", "input." + name, format="csv_no_header",
                          column_names="spot,row,col,a,b", info_columns="spot,row,col"), id=name)

    def node(name, operation, inputs, **params):
        op = dict(library_id=spatial.LIBRARY["name"], library_version=spatial.LIBRARY["version"],
                  operator_id="spatial." + operation)
        return dict(id=name, operator=op, params=params, inputs=inputs)

    shared = dict(form="matrix.form", graph="lattice.graph")
    return dict(graph_id="shared_neighborhood",
                inputs={n: dict(type="text", file=n + ".csv") for n in ("matrix", "positions")},
                nodes=[reader("matrix"), reader("positions"),
                       node("lattice", "neighbors", dict(form="positions.form")),
                       node("once", "smooth", shared, rounds=1), node("four", "smooth", shared, rounds=4)],
                outputs={})


def _build(ws, matrix, positions):
    def text(rows):
        return "".join(",".join(map(str, row)) + "\n" for row in rows)

    saved = ws.save(json.dumps(_spec()))
    return ws.build(saved["revision"], json.dumps(dict(matrix=text(matrix), positions=text(positions))))["capsule_id"]


def _reference():
    # Compute all distances directly in lattice coordinates, independently of graph indexing.
    vectors = {spot: (Fraction(a), Fraction(b)) for spot, _, _, a, b in ROWS}
    members = {spot: [other for other, r, c, *_ in ROWS if 3 * (r - row) ** 2 + (c - col) ** 2 <= 4]
               for spot, row, col, *_ in ROWS}
    assert len(members["001"]) == 7 and members["孤立"] == ["孤立"]
    results = {}
    for iteration in range(1, 5):
        vectors = {spot: tuple(sum(vectors[key][i] for key in group) / len(group)
                               for i in range(2)) for spot, group in members.items()}
        if iteration in (1, 4):
            results["once" if iteration == 1 else "four"] = vectors
    assert results["once"] != results["four"]
    return results


def test_shared_graph_is_equivariant_to_joint_permutation(installed, record_property):
    expected = _reference()
    runs, aligned, errors = [], {}, {}
    for rows in (ROWS, [ROWS[i] for i in (7, 2, 4, 5, 1, 6, 0, 3)]):
        cap = _build(installed, rows, rows)
        plan = json.loads((installed.capsules / cap / "plan.json").read_bytes())
        assert sum(k.endswith("/operator.md") for k in plan["files"]) == 3
        run = installed.run(cap, retain_forms=True)
        assert run["result"] == {}
        assert run["status"] == "succeeded" and len(run["steps"]) == 5
        steps = {step["id"]: step for step in run["steps"]}
        for name, iterations in (("once", 1), ("four", 4)):
            form = steps[name]["outputs"]["form"]
            assert form["info"]["spot"] == [row[0] for row in rows]
            assert form["info"]["row"] == [str(row[1]) for row in rows]
            assert form["info"]["col"] == [str(row[2]) for row in rows]
            assert form["info"]["transform"] == "spatial.smooth"
            values = dict(zip(form["info"]["spot"], form["data"], strict=True))
            assert values.keys() == expected[name].keys()
            assert values == aligned.setdefault(name, values)
            # Compare against exact, unrounded rational means. Averaging cannot amplify the
            # maximum prior error. Each round adds at most half a decimal unit plus float error.
            error = max(abs(Fraction(a) - b) for spot, row in values.items()
                        for a, b in zip(row, expected[name][spot], strict=True))
            assert error <= iterations * (5e-9 + 1e-13)
            errors[name] = float(error)
        assert steps["once"]["operator"] == steps["four"]["operator"]
        graph = steps["lattice"]["outputs"]["graph"]
        assert graph["data"][graph["info"]["spot"].index("孤立")] == [None] * 6
        assert set(graph["data"][graph["info"]["spot"].index("001")]) == {
            i for i, row in enumerate(rows) if row[0] not in ("孤立", "001")}
        runs.append(dict(capsule=cap, run=run["run_id"], revision=run["revision"],
                         steps={key: step["outputs_sha256"] for key, step in steps.items()}))
    assert runs[0]["revision"] == runs[1]["revision"] and runs[0]["capsule"] != runs[1]["capsule"]
    record_property("aligned_branches", json.dumps(dict(runs=runs, by_spot=aligned, max_error=errors),
                                                   ensure_ascii=False))


@pytest.mark.parametrize("change,reason", [
    ("missing", "ordered spot IDs"), ("duplicate", "ordered spot IDs"),
    ("reordered", "ordered spot IDs"), ("shifted", "lattice coordinates")])
def test_inconsistent_matrix_fails_before_either_branch_publishes(installed, change, reason):
    matrix = list(ROWS)
    if change == "missing":
        matrix.pop()
    elif change == "duplicate":
        matrix[0] = (matrix[1][0], *matrix[0][1:])
    elif change == "reordered":
        matrix.reverse()
    else:
        matrix[-1] = ("孤立", 8, 10, 23, 100)
    cap = _build(installed, matrix, ROWS)
    with pytest.raises(analysis.AnalysisError, match=reason) as caught:
        installed.run(cap)
    assert caught.value.code == "step_failed"
    failure = caught.value.details
    record = installed.result(cap, failure["run_id"], include_failed=True)["record"]
    assert record["status"] == "failed" and "result" not in record
    assert failure["failed_step"] in ("once", "four")
    assert [step["status"] for step in record["steps"]] == ["succeeded"] * 3 + ["failed"]
    assert "outputs" not in record["steps"][-1]


def test_two_readers_with_identical_invalid_coordinates_do_not_authorize_smoothing(installed):
    graph = _spec()
    smooth = graph["nodes"][3]
    smooth["inputs"] = dict(form="matrix.form", graph="positions.form")
    graph["nodes"] = [dict(_node("read_table", "input." + name, format="csv_header",
                                 info_columns="spot,row,col"), id=name) for name in graph["inputs"]] + [smooth]
    saved = installed.save(json.dumps(graph))
    fields = ",".join("neighbor_" + str(i) for i in range(1, 7))
    raw = dict(matrix="spot,row,col,value\nS,x,-1,4\n", positions=f"spot,row,col,{fields}\nS,x,-1,,,,,,\n")
    cap = installed.build(saved["revision"], json.dumps(raw))["capsule_id"]
    with pytest.raises(analysis.AnalysisError, match="lattice coordinates") as caught:
        installed.run(cap)
    assert caught.value.code == "step_failed" and caught.value.details["failed_step"] == "once"
    record = installed.result(cap, caught.value.details["run_id"], include_failed=True)["record"]
    assert [s["status"] for s in record["steps"]] == ["succeeded", "succeeded", "failed"]
    assert record["status"] == "failed" and "result" not in record
