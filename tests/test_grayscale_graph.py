"""Check a complete grayscale CSV workflow under docs/protocol/graph.md and capsule-run.md."""

import json
import os

import pytest

from csv_workflow import check_run, cross_system, csv_text, frozen_replay, three_interfaces
from operonsi import analysis
from operonsi.capsules import validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_grayscale_library as library
from test_analysis_surfaces import analysts, provisioned
from test_grayscale_evidence import NAME, fixture, verify
from test_official_form_formats import _node, official, workspace


def graph_and_inputs(case):
    inputs, params = fixture(NAME, case)
    reader = _node("read_table", "input.plane", format="csv_header", info_columns="sid")
    ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
               operator_id="grayscale.otsu_mask")
    method = dict(id=NAME, operator=ref, inputs={"form": "read_table.form"}, params=params)
    writer = dict(_node("to_csv", NAME + ".form"), id="write_" + NAME)
    graph = dict(graph_id="grayscale_" + case, inputs={"plane": dict(type="text", file="plane.csv")},
                 nodes=[reader, method, writer], outputs={NAME: "write_" + NAME + ".csv"})
    return graph, {"plane": csv_text(inputs["form"])}


def _check(graph, case):
    return lambda record: check_run(graph, case, record, fixture, verify)


def test_otsu_frozen_after_uninstall(workspace, tmp_path, record_property):
    pytest.importorskip("skimage.filters")
    graph, raw = graph_and_inputs("tiny")
    terms = ("foreground", "Otsu", "info.missing_code", "灰度", "grayscale", "info.transform=grayscale.otsu_mask")
    record_property("grayscale_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, graph, _check(graph, "tiny"), terms, "OPERONSI_GRAYSCALE_EXPORT"))


def test_missing_pixel_stops_before_writer(workspace, tmp_path, record_property):
    graph, raw = graph_and_inputs("missing")
    install_library(workspace.data, library.build(tmp_path / "wheels"))
    install(workspace.data)
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps(raw))["capsule_id"]
    path = workspace.capsules / cap / "plan.json"
    before = path.read_bytes()
    with pytest.raises(analysis.AnalysisError) as exc:
        workspace.run(cap, retain_forms=True)
    assert exc.value.code == "step_failed"
    record = workspace.result(cap, exc.value.details["run_id"], include_failed=True)["record"]
    reader, mask = record["steps"]
    assert reader["outputs"]["form"]["data"][2][3] is None
    assert mask["id"] == NAME and mask["status"] == record["status"] == "failed"
    assert "Missing grayscale pixel" in record["error"]["message"]
    assert "result" not in record and "file_sha256" not in record
    assert path.read_bytes() == before and not list(workspace.base.parent.glob(".rt-*"))
    record_property("grayscale_missing", validation.canonical(dict(acceptance=False, record=record)).decode())


@pytest.mark.usefixtures("provisioned")
def test_otsu_interfaces(analysts, official, tmp_path, record_property):
    pytest.importorskip("skimage.filters")
    graph, raw = graph_and_inputs("dark")
    record_property("grayscale_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph, "dark")))


@pytest.mark.skipif(not os.getenv("OPERONSI_GRAYSCALE_PEER"), reason="Requires a pinned opposite-system export")
def test_otsu_peer(tmp_path, record_property):
    pytest.importorskip("skimage.filters")
    graph, raw = graph_and_inputs("tiny")
    record_property("grayscale_peer", cross_system(
        tmp_path, "OPERONSI_GRAYSCALE_PEER", library, graph, raw, _check(graph, "tiny")))
