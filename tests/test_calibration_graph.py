"""Check calibrated predictions through one shared reader and three writers per docs/protocol/graph.md."""

import os

import pytest

from csv_workflow import check_run, cross_system, csv_text, frozen_replay, three_interfaces
from scripts import build_calibration_library as library
from test_calibration_evidence import fixture, verify
from test_analysis_surfaces import analysts, provisioned
from test_official_form_formats import _node, official, workspace


def table_text(name, case):
    return csv_text(fixture(name, case)[0]["form"])


def graph_and_inputs(case):
    raw = table_text("calibration_curve", case)
    reader = _node("read_table", "input.predictions", format="csv_header", info_columns="sid")
    methods, writers, outputs = [], [], {}
    for name in sorted(library.METHODS):
        assert raw == table_text(name, case)
        ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                   operator_id="calibration." + name)
        params = fixture(name, case)[1]
        methods.append(dict(id=name, operator=ref, inputs={"form": "read_table.form"}, params=params))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    graph = dict(graph_id="calibration_" + case, inputs={"predictions": dict(type="text", file="predictions.csv")},
                 nodes=[reader, *methods, *writers], outputs=outputs)
    return graph, {"predictions": raw}


def _check(graph, case):
    return lambda record: check_run(graph, case, record, fixture, verify)


def test_tied_groups_after_uninstall(workspace, tmp_path, record_property):
    pytest.importorskip("sklearn.calibration")
    pytest.importorskip("statsmodels.genmod.generalized_linear_model")
    graph, raw = graph_and_inputs("ties")
    terms = ("sample_key", "probability", "info.missing_code", "样本标识", "sample ID")
    record_property("calibration_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph, "ties"), terms, "OPERONSI_CALIBRATION_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_calibration_interfaces(analysts, official, tmp_path, record_property):
    pytest.importorskip("sklearn.calibration")
    pytest.importorskip("statsmodels.genmod.generalized_linear_model")
    graph, raw = graph_and_inputs("missing")
    record_property("calibration_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph, "missing")))


@pytest.mark.skipif(not os.getenv("OPERONSI_CALIBRATION_PEER"), reason="Requires a pinned opposite-system export")
def test_calibration_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs("ties")
    record_property("calibration_peer", cross_system(
        tmp_path, "OPERONSI_CALIBRATION_PEER", library, graph, raw, _check(graph, "ties")))
