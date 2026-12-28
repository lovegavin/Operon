"""Check a complete similarity CSV workflow under docs/protocol/graph.md and capsule-run.md."""

import json
import os

import pytest

from csv_workflow import check_run, cross_system, csv_text, frozen_replay, three_interfaces
from operon import analysis
from operon.capsules import validation
from operon.libraries import install_library
from runtime_assets import install
from scripts import build_similarity_library as library
from test_analysis_surfaces import analysts, provisioned
from test_similarity_evidence import NAME, fixture, verify
from test_official_form_formats import _node, official, workspace


def graph_and_inputs(case):
    inputs, params = fixture(NAME, case)
    reader = _node("read_table", "input.plane", format="csv_header", info_columns="sid")
    ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
               operator_id="similarity.sample_matrix")
    method = dict(id=NAME, operator=ref, inputs={"form": "read_table.form"}, params=params)
    writer = dict(_node("to_csv", NAME + ".form"), id="write_" + NAME)
    graph = dict(graph_id="similarity_" + case, inputs={"plane": dict(type="text", file="plane.csv")},
                 nodes=[reader, method, writer], outputs={NAME: "write_" + NAME + ".csv"})
    return graph, {"plane": csv_text(inputs["form"])}


def _check(graph, case):
    return lambda record: check_run(graph, case, record, fixture, verify)


def test_similarity_frozen_after_uninstall(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs("pearson_unscaled")
    terms = ("similarity", "Pearson", "info.missing_code", "相似", "sample_matrix")
    record_property("similarity_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph, "pearson_unscaled"),
        terms, "OPERON_SIMILARITY_EXPORT"))


def test_missing_values_are_preserved(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs("pearson_missing")
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps(raw))["capsule_id"]
    record = workspace.run(cap, retain_forms=True)
    assert record["status"] == "succeeded"
    reader, method, writer = record["steps"]
    assert reader["outputs"]["form"]["data"][1][2] is None
    assert method["id"] == NAME and method["status"] == "succeeded"
    check = _check(graph, "pearson_missing")(record)
    assert check == {"sample_matrix": 0}
    assert record["result"] and record["file_sha256"]
    record_property("similarity_missing", validation.canonical(dict(acceptance=False, record=record)).decode())


@pytest.mark.usefixtures("provisioned")
def test_similarity_interfaces(analysts, official, tmp_path, record_property):
    graph, raw = graph_and_inputs("spearman_labels")
    record_property("similarity_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph, "spearman_labels")))


@pytest.mark.skipif(not os.getenv("OPERON_SIMILARITY_PEER"), reason="Requires a pinned opposite-system export")
def test_similarity_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs("cosine_tiny")
    record_property("similarity_peer", cross_system(
        tmp_path, "OPERON_SIMILARITY_PEER", library, graph, raw, _check(graph, "cosine_tiny")))
