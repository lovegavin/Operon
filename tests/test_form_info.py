"""Review official producers against docs/protocol/form-info.md outside the runtime."""

from copy import deepcopy
from pathlib import Path
import json
import re

import pytest

from operonsi import _form_info, analysis, root_maintenance
from operonsi.capsules import frozen, interpreter
from operonsi.libraries import install_library, uninstall_library
from scripts import build_matrix_library as matrix, build_spatial_library as spatial, build_statistics_library as stats
from scripts.build_official_library import LIBRARY
from runtime_assets import install
from scripts import build_classification_library as classification, build_partition_library as partition
from scripts import build_influence_library as influence
from scripts import build_agreement_library as agreement
from scripts import build_calibration_library as calibration
from scripts import build_grayscale_library as grayscale
from scripts import build_similarity_library as similarity
from scripts import build_partial_library as partial
from scripts import build_probability_library as probability
from scripts import build_posthoc_library as posthoc
from scripts import build_binomial_library as binomial
from scripts import build_alignment_library as alignment
from scripts import build_annotation_library as annotation
from scripts import build_glm_library as glm
from scripts import build_forecast_library as forecast, build_bivariate_library as bivariate
from scripts import build_association_library as association
from scripts import build_diagnostics_library as diagnostics
from scripts import build_twosample_library as twosample
from scripts.check_form_info import check_output, check_writes, official_review, review_keywords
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


@pytest.mark.parametrize("value", [None, 0, -0.0, 1.0, 2**53 + 1])
def test_count_review_accepts_exact_measurements_and_missing_cells(value):
    form = _form(representation="counts")
    form["data"] = [[value]]
    before = deepcopy(form)
    check_writes(form, selected=["batch"])
    assert form == before


@pytest.mark.parametrize("value", [-1, 0.25, False, "1", float("nan"), float("inf")])
def test_count_review_rejects_an_invalid_measurement(value):
    form = _form(representation="counts")
    form["data"] = [[value]]
    with pytest.raises(ValueError, match="info.representation"):
        check_writes(form, selected=["batch"])


def test_review_detects_stale_source_claim_after_integer_valued_transform():
    form = _form(representation="counts", transform="min_max_scale")
    interpreter._validate_form(form)
    with pytest.raises(ValueError, match="info.transform"):
        check_writes(form, selected=["batch"])
    del form["info"]["representation"]
    check_writes(form, selected=["batch"])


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


@pytest.mark.parametrize("fields", [
    {"spot": [""]}, {"spot": [1]}, {"spot": ["s", "s"]}, {"spot": []},
    {"total": [0]}, {"total": ["000"]}, {"total": [False]}, {"total": [-1]},
    {"x": [1]}, {"y": [2]}, {"row": [0]}, {"col": [0]},
    {"row": [0], "col": ["-1"]}, {"x": ["1.0"], "y": [0]},
])
def test_only_semantic_sample_writes_require_official_values(fields):
    form = _form(**fields)
    if fields.get("spot") == ["s", "s"]:
        form["labels"]["sample"]["t"] = 1
        form["data"].append([2])
        form["info"]["batch"].append("B")
    form["axis_info"]["sample"].extend(fields)
    with pytest.raises(ValueError, match="info"):
        check_writes(form, selected=["batch"])
    if all(len(v) == 1 for v in fields.values()):
        check_writes(form, selected=["batch", *fields])


def test_sample_writes_accept_decimal_text_and_ignore_unrelated_passthrough():
    form = _form(spot=["001"], total=["0010"], row=[0], col=["00"], x=["03"], y=[4])
    form["axis_info"]["sample"].extend(["spot", "total", "row", "col", "x", "y"])
    check_writes(form, selected=["batch"])
    form["info"]["total"] = ["未统计"]
    check_writes(form, selected=["batch", "total"])
    check_writes(form, selected=["batch"], inherited=["total"])


def test_every_current_form_port_has_reviewed_searchable_help(workspace, tmp_path, record_property, monkeypatch):
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "absent")
    install_library(workspace.data, classification.build(tmp_path / "dist"))
    install_library(workspace.data, influence.build(tmp_path / "dist"))
    install_library(workspace.data, association.build(tmp_path / "dist"))
    install_library(workspace.data, agreement.build(tmp_path / "dist"))
    install_library(workspace.data, calibration.build(tmp_path / "dist"))
    install_library(workspace.data, grayscale.build(tmp_path / "dist"))
    install_library(workspace.data, similarity.build(tmp_path / "dist"))
    install_library(workspace.data, partial.build(tmp_path / "dist"))
    install_library(workspace.data, probability.build(tmp_path / "dist"))
    install_library(workspace.data, posthoc.build(tmp_path / "dist"))
    install_library(workspace.data, binomial.build(tmp_path / "dist"))
    install_library(workspace.data, alignment.build(tmp_path / "dist"))
    install_library(workspace.data, annotation.build(tmp_path / "dist"))
    install_library(workspace.data, glm.build(tmp_path / "dist"))
    install_library(workspace.data, forecast.build(tmp_path / "dist"))
    install_library(workspace.data, bivariate.build(tmp_path / "dist"))
    install_library(workspace.data, diagnostics.build(tmp_path / "dist"))
    install_library(workspace.data, twosample.build(tmp_path / "dist"))
    install_library(workspace.data, partition.build(tmp_path / "dist"))
    install_library(workspace.data, matrix.build(tmp_path / "dist"))
    install_library(workspace.data, stats.build(tmp_path / "dist"))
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
    assert len(coverage) == len(listing["operators"]) == 119
    assert all(row["library"].startswith("operonsi-") for row in coverage.values())
    assert set().union(*(row["keys"] for row in coverage.values())) == terms.keys()
    for word in ("total", "spot", "transform", "normal_score"):
        hits = analysis.discover(data=workspace.data, query="info." + word)
        assert {op["operator_id"] for op in hits["operators"]} == {
            name for name, entry in coverage.items() if word in entry["keys"]}
    record_property("form_info_help", json.dumps(coverage, ensure_ascii=False))


def test_official_uses_are_exactly_the_current_table(record_property):
    result = official_review()
    forward, reverse = result["by_operator"], result["by_keyword"]
    assert len(forward) == 114 and all(any(entry.values()) for entry in forward.values())
    def entry(module, name):
        lib = module.LIBRARY
        prefix = lib["name"].removeprefix("operonsi-")
        return forward[f"{lib['name']}@{lib['version']}:{prefix}.{name}"]

    for name in diagnostics.METHODS:
        changes = entry(diagnostics, name)
        assert changes["writes"] == ["missing_code"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders"]
    for name in glm.METHODS:
        changes = entry(glm, name)
        assert changes["writes"] == ["missing_code"] and changes["removes"] == ["encoders"]
        assert {"missing_code", "encoders", "representation", "transform"} <= set(changes["depends"])
    for library in (forecast, bivariate):
        for name in library.METHODS:
            changes = entry(library, name)
            assert changes["writes"] == ["missing_code"] and changes["removes"] == ["encoders"]
            assert {"missing_code", "encoders", "representation", "transform"} <= set(changes["depends"])
    expand = forward["operonsi-annotation@1.0.0:annotation.expand"]
    assert expand["updates"] == expand["removes"] == ["encoders"]
    assert {"spot", "row", "col", "x", "y", "total", "missing_code", "encoders"} <= set(expand["depends"])
    join = forward["operonsi-alignment@1.0.0:alignment.join"]
    assert join["writes"] == ["missing_code"] and join["updates"] == ["encoders", "representation"]
    assert {"transform", "representation", "normal_score"} <= set(join["removes"])
    interval = forward["operonsi-binomial@1.0.0:binomial.interval"]
    assert interval["writes"] == ["missing_code", "representation"]
    assert interval["updates"] == interval["removes"] == ["encoders"]
    assert {"missing_code", "encoders", "representation", "transform"} <= set(interval["depends"])
    for name in posthoc.METHODS:
        use = entry(posthoc, name)
        assert use["writes"] == ["missing_code", "representation"] and use["removes"] == ["encoders"]
        assert {"missing_code", "encoders", "representation", "transform"} <= set(use["depends"])
    for name in probability.METHODS:
        use = entry(probability, name)
        assert use["writes"] == ["missing_code", "representation"] and use["updates"] == ["encoders"]
        assert use["removes"] == (["encoders"] if name == "fisher_combined" else [])
    regression = forward["operonsi-partial@1.0.0:partial.pearson"]
    assert regression["writes"] == ["missing_code", "representation"]
    assert regression["removes"] == ["encoders"] and "missing_code" in regression["depends"]
    matrix_info = forward["operonsi-similarity@1.0.0:similarity.sample_matrix"]
    assert matrix_info["writes"] == ["missing_code", "representation"]
    assert "encoders" in matrix_info["updates"] and "transform" in matrix_info["removes"]
    mask = forward["operonsi-grayscale@1.0.0:grayscale.otsu_mask"]
    assert mask["writes"] == ["missing_code", "transform"]
    assert "encoders" in mask["depends"] and mask["updates"] == mask["removes"] == []
    for name in calibration.METHODS:
        changes = entry(calibration, name)
        assert changes["writes"] == ["missing_code"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders"]
    for name in agreement.METHODS:
        changes = entry(agreement, name)
        assert changes["writes"] == ["missing_code"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders", "representation"]
    for name in association.METHODS:
        changes = entry(association, name)
        assert changes["writes"] == ["missing_code"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders", "representation"]
    for name in twosample.METHODS:
        changes = entry(twosample, name)
        assert changes["writes"] == ["missing_code", "representation"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders"]
    for name in influence.TITLES:
        changes = entry(influence, name)
        assert changes["writes"] == ["missing_code"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders"]
    for name in classification.TITLES:
        changes = entry(classification, name)
        assert changes["writes"] == ["missing_code"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders"]
    for name in partition.TITLES:
        changes = forward["operonsi-partition@" + partition.LIBRARY["version"] + ":partition." + name]
        assert changes["writes"] == ["missing_code"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders"]
    for name in stats.COLUMN_TESTS:
        changes = forward["operonsi-statistics@" + stats.LIBRARY["version"] + ":statistics." + name]
        assert changes["writes"] == ["missing_code", "representation"]
        assert changes["updates"] == [] and changes["removes"] == ["encoders"]
    for name in (*stats.EXACT, *stats.CONTINGENCY):
        changes = forward["operonsi-statistics@" + stats.LIBRARY["version"] + ":statistics." + name]
        assert changes["writes"] == ["missing_code", "representation"]
        assert changes["updates"] == changes["removes"] == ["encoders"]
    for name in stats.ADJUSTMENTS:
        changes = forward["operonsi-statistics@" + stats.LIBRARY["version"] + ":statistics." + name]
        assert changes["writes"] == ["missing_code", "transform"]
        assert changes["updates"] == ["encoders"] and changes["removes"] == ["encoders", "representation"]
    assert reverse.keys() == _form_info.catalog().keys()
    for name, entries in reverse.items():
        assert entries == {identity: [action for action, fields in actions.items() if name in fields]
                           for identity, actions in forward.items() if any(name in fields for fields in actions.values())}
    seed = "operonsi-seed@" + LIBRARY["version"] + ":operonsi-seed."
    formats = result["readers_and_writers"]
    reference = "operonsi-spatial@" + spatial.LIBRARY["version"] + ":spatial.read_reference"
    mtx = "operonsi-matrix@" + matrix.LIBRARY["version"] + ":matrix."
    assert formats[mtx + "read_mtx"]["writes"] == ["missing_code", "representation", "total"]
    assert formats[mtx + "to_mtx"]["depends"] == [
        "lower", "method", "missing_code", "normal_score", "representation", "total", "transform", "upper"]
    assert formats.keys() == {seed + "read_table", seed + "to_csv", reference, mtx + "read_mtx", mtx + "to_mtx"}
    assert formats[reference]["writes"] == ["encoders", "missing_code", "spot"]
    assert not formats.keys() & forward.keys()
    assert not formats.keys() & set().union(*(set(entries) for entries in reverse.values()))
    assert formats[seed + "read_table"]["writes"] == ["missing_code", "representation"]
    assert not formats.keys() & reverse["representation"].keys()
    assert formats[seed + "to_csv"]["depends"] == ["missing_code"]
    assert not formats.keys() & reverse["missing_code"].keys()
    for name in ("transpose", "describe"):
        assert set().union(*forward[seed + name].values()) == {"missing_code"}
    normalize = "operonsi-spatial@" + spatial.LIBRARY["version"] + ":spatial.normalize"
    cpm = "operonsi-matrix@" + matrix.LIBRARY["version"] + ":matrix.cpm"
    split = "operonsi-annotation@1.0.0:annotation.expand"
    assert set(reverse["total"]) == {normalize, cpm, split}
    for key in ("spot", "row", "col", "x", "y", "total"):
        assert reverse[key][split] == ["depends"]
    assert reverse["total"][cpm] == ["depends"]
    assert reverse["transform"][cpm] == ["depends", "writes"]
    assert reverse["representation"][cpm] == ["depends", "removes"]
    for key in ("method", "normal_score", "lower", "upper"):
        assert reverse[key][normalize] == ["depends"]
    assert reverse["representation"][normalize] == ["depends", "removes"]
    assert "writes" in reverse["method"][seed + "rank_transform"]
    assert "removes" in reverse["method"][seed + "log_transform"]
    assert "updates" in reverse["encoders"][seed + "missing"]
    record_property("official_keyword_usage", json.dumps(result))


def test_format_only_metadata_does_not_define_or_keep_a_keyword(workspace, monkeypatch):
    from operonsi import form_info_help

    ops = analysis.discover(data=workspace.data)["operators"]
    formats = [op for op in ops if op["operator_id"] in ("operonsi-seed.read_table", "operonsi-seed.to_csv")]
    assert len(formats) == 2
    for operator in formats:
        with pytest.raises(ValueError, match="Duplicate official operator"):
            review_keywords([*formats, operator], {})
    with pytest.raises(ValueError, match="unused definitions.*missing_code"):
        review_keywords(formats, {"missing_code": _form_info.catalog()["missing_code"]})
    usage = form_info_help.usage

    def format_fields(key):
        fields = usage(key)
        fields["writes" if key[2].endswith("read_table") else "depends"].add("instrument_note")
        return fields

    monkeypatch.setattr(form_info_help, "usage", format_fields)
    result = review_keywords(formats, {})
    assert not result["by_keyword"] and len(result["readers_and_writers"]) == 2
    with pytest.raises(ValueError, match="unused definitions.*instrument_note"):
        review_keywords(formats, {"instrument_note": {}})


def test_review_rejects_both_missing_and_unused_definitions(workspace, tmp_path):
    install_library(workspace.data, spatial.build(tmp_path / "spatial"))
    operators = analysis.discover(data=workspace.data)["operators"]
    definitions = _form_info.catalog()
    del definitions["ploidy"]  # Still used, even if no operator currently generates it.
    definitions["unused"] = {"axis": None, "en": "Nothing reads this.", "zh": "无用途。"}
    with pytest.raises(ValueError, match="Undefined.*ploidy.*unused definitions.*unused"):
        review_keywords(operators, definitions)
    reduced = [op for op in operators if op["operator_id"] != "spatial.normalize"]
    with pytest.raises(ValueError, match="unused definitions.*total"):
        review_keywords(reduced, _form_info.catalog())
    changed = dict(operators[0], operator_id="example.new", outputs={"form": "form"})
    with pytest.raises(ValueError, match="keyword review.*example.new"):
        review_keywords([*operators, changed], _form_info.catalog())


@pytest.mark.parametrize("name,values,expected", [
    ("min_max_scale", "2,4", [0, 1]),
    ("softmax", "0,1000", [0, 1]),
    ("zscore", "2,2", [0, 0]),
    ("rank_transform", "2,4", [1, 1]),
])
def test_integer_like_transforms_are_not_source_counts(workspace, tmp_path, name, values, expected, record_property):
    install_library(workspace.data, spatial.build(tmp_path / "spatial"))
    install(workspace.data)
    inputs = {"raw": f"total,a,b\n2000,{values}\n2000,{values}\n"}
    params = {"method": "dense"} if name == "rank_transform" else {}
    nodes = [_node("read_table", "input.raw", format="csv_header", info_columns="total"),
             _node(name, "read_table.form", **params),
             dict(id="depth", inputs={"form": name + ".form"}, params={"target": 100},
                  operator=dict(library_id=spatial.LIBRARY["name"], library_version=spatial.LIBRARY["version"],
                                operator_id="spatial.normalize"))]
    graph = dict(graph_id="source_counts", inputs={"raw": {"type": "text", "file": "input.csv"}},
                 nodes=nodes, outputs={})
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps(inputs))["capsule_id"]
    with pytest.raises(analysis.AnalysisError, match="info.transform") as failure:
        workspace.run(cap, retain_forms=True)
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
                 nodes=nodes, outputs={"csv": "to_csv.csv"})
    revision = workspace.save(json.dumps(graph))["revision"]
    text = "id,x,y\n001,1,0\n002,,4\n003,4,3\n004,7,2\n"
    cap = workspace.build(revision, json.dumps({"table": text}))["capsule_id"]
    plan = json.loads((workspace.capsules / cap / "plan.json").read_bytes())
    uninstall_library(workspace.data, LIBRARY["name"], LIBRARY["version"])
    return cap, frozen.verify(plan, check_operators=interpreter.check_trusted)


def test_frozen_producers_replace_only_applicable_fields(workspace, record_property):
    install(workspace.data)
    cap, (graph, _, operators) = _plan(workspace)
    run = workspace.run(cap, retain_forms=True)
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


def test_every_declared_form_output_is_checked_in_a_frozen_run(workspace, tmp_path, record_property):
    install_library(workspace.data, spatial.build(tmp_path / "spatial"))
    listing = analysis.discover(data=workspace.data)
    assert not listing.get("unsupported_operators")

    def identity(operator, port):
        return operator["library_id"], operator["library_version"], operator["operator_id"], port

    declared = {identity(operator, port) for operator in listing["operators"]
                for port, kind in operator["outputs"].items() if kind == "form"}

    refs = {op["operator_id"]: {key: op[key] for key in ("library_id", "library_version", "operator_id")}
            for op in listing["operators"]}

    def spatial_node(name, source=None, params=None, **ports):
        if source is not None:
            ports["form"] = source
        return dict(id=name, operator=refs["spatial." + name], params=params or {}, inputs=ports)

    # The unregistered user columns must stay aligned, including a case-distinct name.
    fields = "id,Method,spot,row,col,x,y,total"
    rows = [
        "001,A,s0,0,0,10,2,100,8,0",
        "002,B,s1,0,2,13,2,200,16,0",
        "003,C,s2,0,4,15,3,100,,2",
        "004,D,s3,1,9,20,4,100,0,8",
        "005,E,s4,1,11,24,4,100,0,8",
    ]
    text = "\n".join([fields + ",a,b", *rows]) + "\n"
    shared = [
        _node("read_table", "input.table", format="csv_header", info_columns=fields, representation="counts"),
        _node("missing", "read_table.form", threshold=0, dim="sample"),
        _node("rank_transform", "missing.form", method="dense", normal_score=False),
        spatial_node("neighbors", "missing.form"),
        spatial_node("normalize", "missing.form", {"target": 100}),
        spatial_node("smooth", "normalize.form", {"rounds": 1}, graph="neighbors.graph"),
        spatial_node("partition", "smooth.form", {"clusters": 2, "iterations": 100, "seed": 42}),
    ]
    numeric = [
        *shared,
        _node("describe", "read_table.form"),
        _node("impute", "read_table.form", dim="sample", method="mean"),
        _node("log_transform", "missing.form"),
        _node("winsorize", "rank_transform.form", lower=2, upper=80),
        _node("scale_features", "winsorize.form"),
        _node("transpose", "scale_features.form"),
    ]
    regional = [
        *shared,
        *(_node(name, "rank_transform.form") for name in ("robust_scale", "min_max_scale", "softmax", "zscore")),
        spatial_node("read_reference", text="input.reference"),
        spatial_node("agreement", assignments="partition.assignments", reference="read_reference.form"),
        dict(id="groups", operator=refs["table.group"], params={"group": "region", "value": "v"},
             inputs={"csv": "input.groups"}),
        dict(id="regions", operator=refs["table.m49_region"], params={"column": "region", "value": "v"},
             inputs={"csv": "input.groups"}),
    ]
    raw = {"table": text, "reference": "spot,label\ns0,A\ns1,A\ns3,B\ns4,\n",
           "groups": "region,v\n002,1\n142,3\n002,5\n"}
    install(workspace.data)
    analysis.blob_store.add_asset(workspace.data, str(Path(__file__).resolve().parents[1]
                                                       / "assets/tables/m49-regions.csv"))
    runs, documents, steps = [], {}, {}
    for title, nodes, data in (("numeric", numeric, {"table": text}), ("regional", regional, raw)):
        inputs = {k: {"file": k + ".csv", "type": "text"} for k in data}
        graph = dict(graph_id=title, inputs=inputs, nodes=nodes, outputs={})
        revision = workspace.save(json.dumps(graph))["revision"]
        cap = workspace.build(revision, json.dumps(data))["capsule_id"]
        for op in workspace.preview(cap, expanded=True)["operators"]:
            note = op["documentation"]["markdown"]
            assert documents.setdefault(op["operator_id"], note) == note
        run = workspace.run(cap, retain_forms=True)
        assert run["status"] == "succeeded" and run["result"] == {}
        assert run == workspace.result(cap, run["run_id"])
        runs.append(dict(capsule=cap, run=run["run_id"], revision=revision))
        for step in run["steps"]:
            assert steps.setdefault(step["id"], step) == step
    expected = {
        "read_table": {"representation": "counts"}, "missing": {"representation": "counts"},
        "impute": {"representation": "impute"}, "log_transform": {"representation": "log_transform"},
        "rank_transform": {"transform": "rank", "method": "dense", "normal_score": False},
        "winsorize": {"transform": "winsorize", "lower": 2, "upper": 80},
        "scale_features": {"representation": "scaled"}, "transpose": {"representation": "scaled"},
        "robust_scale": {"transform": "robust_scale"}, "min_max_scale": {"transform": "min_max_scale"},
        "softmax": {"transform": "softmax"}, "zscore": {"transform": "zscore"},
        "normalize": {"transform": "spatial.normalize"}, "smooth": {"transform": "spatial.smooth"},
        "partition": {}, "neighbors": {}, "describe": {}, "groups": {}, "regions": {},
        "read_reference": {"encoders": {"feature": {"label": {"A": 0, "B": 1}}}},
        "agreement": {"encoders": {"feature": {"label": {"A": 0, "B": 1}}}},
    }
    assert len(declared) == 21
    values = [row.split(",") for row in rows]
    observed = {}
    for step in steps.values():
        name = step["id"]
        for port, form in step["outputs"].items():
            binding = identity(step["operator"], port)
            if binding not in declared:
                continue
            check_writes(form, selected=["id", "Method"])
            kept = values if name in ("read_table", "impute") else values[:2] + values[3:]
            annotations = {key: [row[i] for row in kept] for i, key in enumerate(fields.split(","))}
            if name in ("partition", "agreement"):
                annotations = {"spot": annotations["spot"], "x": [10, 13, 20, 24], "y": [2, 2, 4, 4]}
            elif name == "neighbors":
                annotations = {key: annotations[key] for key in ("spot", "row", "col")}
            elif name == "read_reference":
                annotations = {"spot": annotations["spot"]}
                assert form["data"] == [[0], [0], [1], [None]]
            elif name in ("groups", "regions", "describe"):
                annotations = {}
                if name != "describe":
                    labels = ["002", "142"] if name == "groups" else ["Africa", "Asia"]
                    assert form["labels"]["sample"] == dict(zip(labels, range(2)))
                    assert form["data"] == [[2, 6, 3], [1, 3, 3]]
            assert form["axis_info"] == ({"sample": list(annotations)} if annotations else {})
            assert form["info"] == {"missing_code": None, **annotations, **expected[name]}
            note = documents[step["operator"]["operator_id"]]
            excerpt = {line.split("`")[1] for line in note.splitlines() if line.startswith("| `")}
            assert form["info"].keys() - {"id", "Method"} <= excerpt <= _form_info.catalog().keys()
            observed[binding] = dict(node=name, operator=step["operator"], port=port, info=form["info"],
                                     axes=form["axis_info"], excerpt=sorted(excerpt),
                                     outputs_sha256=step["outputs_sha256"])
    assert observed.keys() == declared
    assert {row["node"] for row in observed.values()} == expected.keys()
    record_property("checked_form_outputs", json.dumps(dict(
        acceptance=False, runs=runs, declared=len(declared), checked=list(observed.values()))))
