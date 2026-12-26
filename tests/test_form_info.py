"""Review official producers against docs/protocol/form-info.md outside the runtime."""

from copy import deepcopy
import json
import re

import pytest

from operon import _form_info, analysis, root_maintenance
from operon.capsules import frozen, interpreter
from operon.libraries import install_library, uninstall_library
from scripts import build_spatial_library as spatial
from scripts.build_official_library import LIBRARY
from scripts.check_form_info import check_output, check_writes
from test_official_form_formats import _node, official, workspace


def _form(**extra):
    return dict(dims=["sample", "feature"], labels={"sample": {"s": 0}, "feature": {"x": 0}},
                data=[[1]], info=dict(missing_code=None, batch=["A"], **extra),
                axis_info={"sample": ["batch"]})


@pytest.mark.parametrize("values", [
    {"representation": "custom", "transform": "external", "extra": {"id": "001"}},
    {"ploidy": 2, "alphabet": "custom"},
    {"encoders": {"sample": {"batch": {}}, "feature": {"x": {}}}},
    {"transform": "winsorize", "lower": 0, "upper": 100.0},
    *({"transform": "rank", "method": method, "normal_score": False}
      for method in ("average", "min", "max", "dense", "ordinal")),
])
def test_valid_form_properties_remain_unchanged(values):
    form = _form(**values)
    before = deepcopy(form)
    interpreter._validate_form(form)
    check_output(form)
    assert form == before


@pytest.mark.parametrize("values", [
    {"missing_code": 0}, {"representation": {}}, {"representation": " "}, {"alphabet": []},
    {"ploidy": True}, {"ploidy": 0}, {"ploidy": 1.5}, {"encoders": []},
    {"encoders": {"unknown": {}}}, {"encoders": {"feature": {"batch": {}}}},
    {"encoders": {"sample": {"lost": {}}}}, {"encoders": {"sample": None}},
    {"transform": []}, {"transform": "rank"}, {"transform": "rank", "method": "min"},
    {"transform": "rank", "method": "none", "normal_score": False},
    {"transform": "rank", "method": "ordinal", "normal_score": 0},
    {"transform": "rank", "method": "min", "normal_score": True, "upper": 95},
    {"transform": "winsorize", "lower": -1, "upper": 100},
    {"transform": "winsorize", "lower": 0, "upper": 100.01},
    {"transform": "winsorize", "lower": 5, "upper": 5},
    {"transform": "winsorize", "lower": False, "upper": 80},
    {"transform": "winsorize", "lower": 1, "upper": float("nan")},
    {"transform": "winsorize", "upper": 80}, {"transform": "robust_scale", "lower": 5},
    {"method": "min"}, {"normal_score": False}, {"lower": 0, "upper": 100},
])
def test_invalid_form_properties(values):
    form = _form()
    form["info"].update(values)
    with pytest.raises(ValueError, match="info"):
        check_output(form)


def test_reserved_names_cannot_be_bound_to_an_axis():
    form = _form()
    del form["info"]["missing_code"]
    with pytest.raises(ValueError, match="missing_code"):
        check_output(form)
    for name, definition in _form_info.catalog().items():
        if definition["axis"] is None:
            form = _form()
            form["axis_info"]["sample"].append(name)
            form["info"][name] = ["value"]
            with pytest.raises(ValueError, match=name):
                check_output(form)


def test_official_review_is_not_a_runtime_gate():
    form = _form()
    form["axis_info"]["sample"].append("method")
    form["info"]["method"] = ["legacy"]
    before = deepcopy(form)
    interpreter._validate_form(form)
    with pytest.raises(ValueError, match="method"):
        check_output(form)
    assert form == before


def test_check_new_writes_without_claiming_other_columns():
    form = _form(operator_key=1)
    with pytest.raises(ValueError, match="operator_key"):
        check_writes(form, selected=["batch"])
    check_writes(form, inherited={"operator_key"}, selected=["batch"])
    form["info"]["spot"] = ["001"]
    form["axis_info"]["feature"] = ["spot"]
    with pytest.raises(ValueError, match="Wrong axis for info.spot"):
        check_writes(form, inherited={"operator_key"}, selected=["batch"])
    form["axis_info"] = {"sample": ["spot", "batch"]}
    check_writes(form, inherited={"operator_key"}, selected=["batch"])


def test_every_current_form_port_has_reviewed_searchable_help(workspace, tmp_path, record_property):
    install_library(workspace.data, spatial.build(tmp_path / "dist"))
    listing = analysis.discover(data=workspace.data)
    assert not listing.get("unsupported_operators")
    terms = listing["form_info"]
    assert terms == _form_info.catalog()
    coverage = {}
    for operator, help_text in zip(listing["operators"], listing["operator_descriptions"], strict=True):
        library, release, name = (operator[k] for k in ("library_id", "library_version", "operator_id"))
        assert "form_info" not in operator
        if "form" not in [*operator["inputs"].values(), *operator["outputs"].values()]:
            assert "form_info" not in help_text
            continue
        row = root_maintenance.operator_show(workspace.data, name, library=library, library_version=release)
        assert row["declaration"] == operator
        help_info = help_text["form_info"]
        assert help_info == row["form_info"] and help_info.keys() == {"zh", "en"}
        keys = [set(re.findall(r"(?<![A-Za-z_])info\.([a-z_]+)", text)) for text in help_info.values()]
        assert keys[0] == keys[1] and "missing_code" in keys[0] and keys[0] <= terms.keys()
        coverage[name] = dict(library=library, version=release, keys=sorted(keys[0]))
    assert len(coverage) == 19
    assert set().union(*(row["keys"] for row in coverage.values())) == terms.keys()
    for word in ("total", "spot", "transform", "normal_score"):
        hits = analysis.discover(data=workspace.data, query="info." + word)
        assert {op["operator_id"] for op in hits["operators"]} == {
            name for name, entry in coverage.items() if word in entry["keys"]}
    record_property("form_info_help", json.dumps(coverage, ensure_ascii=False))


@pytest.mark.parametrize("name,values,expected", [
    ("min_max_scale", "2,4", [0, 1]),
    ("softmax", "0,1000", [0, 1]),
    ("zscore", "2,2", [0, 0]),
    ("rank_transform", "2,4", [1, 1]),
])
def test_integer_like_transforms_are_not_source_counts(workspace, tmp_path, name, values, expected, record_property):
    install_library(workspace.data, spatial.build(tmp_path / "spatial"))
    inputs = {"raw": f"total,a,b\n2000,{values}\n2000,{values}\n"}
    params = {"method": "dense"} if name == "rank_transform" else {}
    nodes = [_node("read_table", "input.raw", format="csv_header", info_columns="total"),
             _node(name, "read_table.form", **params),
             dict(id="depth", inputs={"form": name + ".form"}, params={"target": 100},
                  operator=dict(library_id=spatial.LIBRARY["name"], library_version=spatial.LIBRARY["version"],
                                operator_id="spatial.normalize"))]
    graph = dict(graph_id="source_counts", inputs={"raw": {"type": "text", "file": "input.csv"}},
                 nodes=nodes, outputs={"depth": "depth.form"})
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps(inputs))["capsule_id"]
    with pytest.raises(analysis.AnalysisError, match="info.transform") as failure:
        workspace.run(cap)
    assert failure.value.code == "step_failed" and failure.value.details["failed_step"] == "depth"
    run_id = failure.value.details["run_id"]
    record = workspace.result(cap, run_id, include_failed=True)["record"]
    assert record["status"] == "failed" and "result" not in record
    form = record["steps"][1]["outputs"]["form"]
    check_writes(form)
    assert form["data"] == [expected] * 2
    assert form["info"]["transform"] == ("rank" if name == "rank_transform" else name)
    record_property("blocked_transform", json.dumps(dict(capsule=cap, run=run_id, info=form["info"],
                                                          values=form["data"], error=record["error"])))


def _plan(workspace):
    nodes = [
        _node("read_table", "input.table", format="csv_header", info_columns="id"),
        _node("missing", "read_table.form", threshold=0, dim="sample"),
        _node("rank_transform", "missing.form", method="dense", normal_score=True),
        _node("winsorize", "rank_transform.form", lower=2, upper=80),
        _node("scale_features", "winsorize.form"),
        _node("transpose", "scale_features.form"),
        _node("to_csv", "scale_features.form"),
    ]
    graph = dict(graph_id="updates", inputs={"table": {"file": "in.csv", "type": "text"}},
                 nodes=nodes, outputs={"csv": "to_csv.csv", "matrix": "transpose.form"})
    revision = workspace.save(json.dumps(graph))["revision"]
    text = "id,x,y\n001,1,0\n002,,4\n003,4,3\n004,7,2\n"
    cap = workspace.build(revision, json.dumps({"table": text}))["capsule_id"]
    plan = json.loads((workspace.capsules / cap / "plan.json").read_bytes())
    uninstall_library(workspace.data, LIBRARY["name"], LIBRARY["version"])
    return cap, frozen.verify(plan, check_operators=interpreter.check_trusted)


def test_frozen_producers_replace_only_applicable_fields(workspace, record_property):
    cap, (graph, _, operators) = _plan(workspace)
    run = workspace.run(cap)
    assert run["status"] == "succeeded"
    interpreter.verify_record(run, graph, operators)
    expected = {
        "read_table": {}, "missing": {},
        "rank_transform": {"transform": "rank", "method": "dense", "normal_score": True},
        "winsorize": {"transform": "winsorize", "lower": 2, "upper": 80},
        "scale_features": {"representation": "scaled"}, "transpose": {"representation": "scaled"},
    }
    observed = {}
    for step in run["steps"]:
        key = step["id"]
        if key == "to_csv":
            assert step["outputs"]["csv"].splitlines()[0] == "x,y,id"
            continue
        form = step["outputs"]["form"]
        check_writes(form, selected=["id"])
        ids = ["001", "002", "003", "004"] if key == "read_table" else ["001", "003", "004"]
        assert form["axis_info"] == {"sample": ["id"]}
        assert form["info"] == {"missing_code": None, "id": ids, **expected[key]}
        observed[key] = dict(operator=step["operator"], info=form["info"], axes=form["axis_info"],
                             outputs_sha256=step["outputs_sha256"])
    assert observed.keys() == expected.keys()
    assert workspace.result(cap, run["run_id"]) == run
    record_property("form_info_producers", json.dumps(dict(
        acceptance=False, capsule=cap, run=run["run_id"], forms=observed, result=run["result_sha256"])))
