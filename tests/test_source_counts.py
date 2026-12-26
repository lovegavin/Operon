"""Source counts, annotation fidelity and replay under docs/protocol/form-info.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy

import pytest

from operon import analysis
from operon.libraries import install_library, uninstall_library
from scripts import build_official_library as seed, build_spatial_library as spatial
from test_official_form_formats import _node
from test_spatial_capsule import installed


read = runpy.run_path(str(seed.SOURCES / "read_table.py"))["run"]
normalize = runpy.run_path(str(spatial.SOURCES / "normalize.py"))["run"]
RAW = "id,total,a,b\n001,10,2,4\n1,20,7,3\n"
PARAMS = {"format": "csv_header", "info_columns": "id,total"}
INFO = {"missing_code": None, "id": ["001", "1"], "total": ["10", "20"]}
EXPECTED = [[3.04452244, 3.71357207], [3.58351894, 2.77258872]]


def _tables():
    raw = RAW + "003,30,,0\n"
    for kind, delimiter in (("csv", ","), ("tsv", "\t")):
        text = raw.replace(",", delimiter)
        yield dict(format=kind + "_header"), text
        yield dict(format=kind + "_no_header", column_names="id,total,a,b"), text.split("\n", 1)[1]
    columns = {"id": ["001", "1", "003"], "total": [10, 20, 30], "a": [2, 7, None], "b": [4, 3, 0]}
    yield dict(format="json"), json.dumps(columns)
    yield dict(format="json"), json.dumps([dict(zip(columns, row)) for row in zip(*columns.values())])


@pytest.mark.parametrize("options,text", list(_tables()), ids=["csv", "csv_raw", "tsv", "tsv_raw", "columns", "records"])
def test_only_explicit_confirmation_marks_counts(options, text):
    params = dict(options, info_columns="id,total")
    plain = read({"text": text}, params)["form"]
    assert plain["data"] == [[2, 4], [7, 3], [None, 0]]
    assert plain["axis_info"] == {"sample": ["id", "total"]}
    assert plain["info"] == {"missing_code": None, "id": ["001", "1", "003"], "total": ["10", "20", "30"]}
    confirmed = read({"text": text}, dict(params, representation="counts"))["form"]
    assert confirmed == dict(plain, info=dict(plain["info"], representation="counts"))


@pytest.mark.parametrize("value", ["", "Counts", "counts ", "scaled", "unknown"])
def test_unsupported_claim_is_rejected(value):
    with pytest.raises(ValueError, match="representation"):
        read({"text": RAW}, dict(PARAMS, representation=value))


@pytest.mark.parametrize("literal", ["-1", "1.5", "0.99999999999999999", "1.00000000000000001",
                                     "4503599627370496.25", "-1e-500", "1.0000000000000001e18"])
def test_rounded_values_cannot_be_claimed_as_counts(literal):
    for kind, text in [("csv_header", f"a\n{literal}\n"), ("json", '[{"a":' + literal + '}]')]:
        for selection in ({}, {"columns": "a"}):
            with pytest.raises(ValueError, match="counts|Precision loss"):
                read({"text": text}, dict(selection, format=kind, representation="counts"))


def test_explicit_large_integer_remains_exact():
    result = read({"text": "a\n9007199254740993\n"}, dict(format="csv_header", columns="a", representation="counts"))
    assert result["form"]["data"] == [[9007199254740993]]


@pytest.mark.parametrize("token,expected", [
    ("1000000000000000128", "1000000000000000128"), (str(2**100), str(2**100)),
    ("9007199254740993", "9007199254740993"), ("9007199254740992", "9007199254740992.0"),
    ("1e18", "1e+18"), ("-0", "-0.0"), ("123", "123.0"),
])
def test_confirmed_count_json_preserves_integer_and_float_spelling(token, expected):
    for kind, text in [("csv_header", f"a\n{token}\n"), ("json", '[{"a":' + token + '}]')]:
        params = dict(format=kind, columns="a", representation="counts")
        form = read({"text": text}, params)["form"]
        assert form["info"]["representation"] == "counts"
        assert json.dumps(form["data"]) == f"[[{expected}]]"


@pytest.mark.parametrize("conflict", [
    {"representation": "scaled"}, {"representation": None}, {"representation": "impute"},
    {"transform": "rank"}, {"transform": None}, {"method": "dense"}, {"normal_score": False},
    {"lower": 0}, {"upper": 99},
])
def test_normalization_rejects_conflicting_state(conflict):
    source = read({"text": RAW}, dict(PARAMS, representation="counts"))
    source["form"]["info"].update(conflict)
    before = deepcopy(source)
    key = "representation" if "representation" in conflict else "transform"
    with pytest.raises(ValueError, match=r"info\." + key):
        normalize(source, {"target": 100})
    assert source == before


def test_normalization_preserves_unrelated_metadata_and_case_distinct_annotations():
    source = read({"text": RAW}, dict(PARAMS, representation="counts"))
    form = source["form"]
    form["axis_info"]["sample"].append("Method")
    extra = {"Method": ["甲", "乙"], "instrument": {"method": ["01"], "transform": "unknown"}}
    form["info"].update(extra)
    before = deepcopy(source)
    output = normalize(source, {"target": 100})["form"]
    assert source == before
    assert output == dict(form, data=EXPECTED, info=dict(INFO, **extra, transform="spatial.normalize"))


PREVIOUS = {
    "operon-seed": ("2.3.3", "31e80707455165fa4bf8e5182472b9b4c9e03336377ff1c2c8130011c8ace066"),
    "operon-spatial": ("1.0.2", "6cde1f3d7caaea7cf1e2b8b3a332e486755e3e0a0926cf78b5031fa8a994e25d"),
}


def _use_previous(ws, library):
    name = library["name"]
    version, digest = PREVIOUS[name]
    directory = os.getenv("OPERON_TEST_PREVIOUS_LIBRARIES")
    if not directory:
        pytest.skip("Supply the previous seed and spatial wheels")
    wheel = Path(directory) / f"operon_library-{name}-{version}-py3-none-any.whl"
    assert sha256(wheel.read_bytes()).hexdigest() == digest
    uninstall_library(ws.data, name, library["version"])
    install_library(ws.data, wheel)
    return version


@pytest.mark.parametrize("case,success", [
    ("confirmed", True), ("unknown", False), ("filtered", True), ("scaled", False),
    ("csv", False), ("scaled_csv", False), ("reconfirmed_csv", True),
    ("old_reader", False), ("old_normalize", True), ("old_pair", True),
])
def test_frozen_counts_after_library_removal(installed, case, success, record_property):
    ws = installed
    confirm = case not in ("unknown", "old_reader", "old_pair")
    params = dict(PARAMS, representation="counts") if confirm else PARAMS
    reader = _node("read_table", "input.raw", **params)
    if case in ("old_reader", "old_pair"):
        reader["operator"]["library_version"] = _use_previous(ws, seed.LIBRARY)
    version = spatial.LIBRARY["version"]
    if case in ("old_normalize", "old_pair"):
        version = _use_previous(ws, spatial.LIBRARY)
    nodes = [reader]
    raw = RAW
    if case == "filtered":
        raw += "003,30,,0\n"
        nodes.append(_node("missing", "read_table.form", dim="sample", threshold=0))
    if case.startswith("scaled"):
        nodes.append(_node("min_max_scale", "read_table.form"))
    if case.endswith("csv"):
        nodes.append(_node("to_csv", nodes[-1]["id"] + ".form"))
        reread = params if case == "reconfirmed_csv" else PARAMS
        nodes.append(dict(_node("read_table", "to_csv.csv", **reread), id="again"))
    operator = dict(library_id="operon-spatial", library_version=version, operator_id="spatial.normalize")
    nodes.append(dict(id="depth", operator=operator, inputs={"form": nodes[-1]["id"] + ".form"},
                      params={"target": 100}))
    graph = dict(graph_id="source_counts", inputs={"raw": {"type": "text", "file": "values.csv"}},
                 nodes=nodes, outputs={"normalized": "depth.form"})
    revision = ws.save(json.dumps(graph))["revision"]
    capsule = ws.build(revision, json.dumps({"raw": raw}))["capsule_id"]
    plan = ws.capsules / capsule / "plan.json"
    original = plan.read_bytes()
    for op in (reader["operator"], operator):
        uninstall_library(ws.data, op["library_id"], op["library_version"])
    if success:
        record = ws.run(capsule)
        assert record["status"] == "succeeded" and not record.get("reused_steps")
        result = record["result"]["normalized"]
        assert result["data"] == EXPECTED
        assert result["info"] == dict(INFO, transform="spatial.normalize")
    else:
        expected = "transform" if case == "scaled" else "representation"
        with pytest.raises(analysis.AnalysisError, match=r"info\." + expected) as failure:
            ws.run(capsule)
        assert failure.value.code == "step_failed" and failure.value.details["failed_step"] == "depth"
        record = ws.result(capsule, failure.value.details["run_id"], include_failed=True)["record"]
        assert record["status"] == "failed" and "result" not in record
        assert record["steps"][-1]["status"] == "failed" and "outputs" not in record["steps"][-1]
        assert record["error"]["code"] == "step_failed" and "info." + expected in record["error"]["message"]
    assert ws.result(capsule, record["run_id"], include_failed=True)["record"] == record
    assert plan.read_bytes() == original
    assert [s["operator"] for s in record["steps"]] == [node["operator"] for node in nodes]
    outputs = {s["id"]: s["outputs"] for s in record["steps"][:-1]}
    source = outputs["missing" if case == "filtered" else "read_table"]["form"]
    assert source["data"] == [[2, 4], [7, 3]]
    assert source["info"] == (dict(INFO, representation="counts") if confirm else INFO)
    if "min_max_scale" in outputs:
        assert outputs["min_max_scale"]["form"]["info"] == dict(INFO, transform="min_max_scale")
    if "again" in outputs:
        assert outputs["to_csv"]["csv"].splitlines()[0] == "a,b,id,total"
        assert outputs["again"]["form"]["data"] == ([[0, 1], [1, 0]] if case == "scaled_csv" else [[2, 4], [7, 3]])
        assert outputs["again"]["form"]["info"] == (dict(INFO, representation="counts") if success else INFO)
    evidence = dict(case=case, acceptance=False, plan_sha256=sha256(original).hexdigest(), record=record)
    record_property("source_counts", json.dumps(evidence, sort_keys=True))


@pytest.mark.parametrize("case", ["confirmed", "plain", "negative", "long_id"])
def test_frozen_csv_boundary_after_library_removal(installed, case, record_property):
    ws = installed
    value = 123 if case == "long_id" else 1000000000000000128
    if case == "negative":
        value = -value
    exported = "123.0" if case == "long_id" else str(value)
    label = "0" * 131072 + "1" if case == "long_id" else "001"
    raw = json.dumps([{"v": value, "id": label}])
    plain = dict(columns="v", info_columns="id")
    counts = dict(plain, representation="counts")
    first = counts if case in ("confirmed", "long_id") else plain
    nodes = [_node("read_table", "input.raw", format="json", **first),
             _node("to_csv", "read_table.form"),
             dict(_node("read_table", "to_csv.csv", format="csv_header", **counts), id="again")]
    graph = dict(graph_id="csv_boundary", inputs={"raw": {"type": "text", "file": "input.json"}},
                 nodes=nodes, outputs={"roundtrip": "again.form"})
    revision = ws.save(json.dumps(graph))["revision"]
    capsule = ws.build(revision, json.dumps({"raw": raw}))["capsule_id"]
    plan = ws.capsules / capsule / "plan.json"
    original = plan.read_bytes()
    for library in (seed.LIBRARY, spatial.LIBRARY):
        uninstall_library(ws.data, library["name"], library["version"])
    if case == "negative":
        with pytest.raises(analysis.AnalysisError, match="nonnegative integer source counts") as failure:
            ws.run(capsule)
        assert failure.value.code == "step_failed" and failure.value.details["failed_step"] == "again"
        record = ws.result(capsule, failure.value.details["run_id"], include_failed=True)["record"]
        assert record["status"] == "failed" and "result" not in record
        assert record["steps"][-1]["status"] == "failed" and "outputs" not in record["steps"][-1]
    else:
        record = ws.run(capsule)
        assert record["status"] == "succeeded" and not record.get("reused_steps")
        result = record["result"]["roundtrip"]
        assert json.dumps(result["data"]) == f"[[{exported}]]"
        assert result["info"] == dict(missing_code=None, id=[label], representation="counts")
    assert plan.read_bytes() == original
    assert ws.result(capsule, record["run_id"], include_failed=True)["record"] == record
    assert [step["operator"] for step in record["steps"]] == [node["operator"] for node in nodes]
    form = record["steps"][0]["outputs"]["form"]
    assert form["data"] == [[value]] and form["info"]["id"] == [label]
    assert type(form["data"][0][0]) is (int if case == "confirmed" else float)
    assert form["info"].get("representation") == first.get("representation")
    text = record["steps"][1]["outputs"]["csv"]
    assert text == f"v,id\r\n{exported},{label}\r\n"
    evidence = dict(case=case, acceptance=False, capsule=capsule, run=record["run_id"], status=record["status"],
                    plan_sha256=sha256(original).hexdigest(), csv_sha256=sha256(text.encode()).hexdigest(),
                    steps=[(step["id"], step.get("outputs_sha256")) for step in record["steps"]])
    record_property("csv_boundary", json.dumps(evidence, sort_keys=True))
