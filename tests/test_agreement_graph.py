"""Exercise paired tables through CSV and frozen plans under docs/protocol/capsule-run.md."""

import os

import pytest

from csv_workflow import check_run, cross_system, csv_text, frozen_replay, three_interfaces
from scripts import build_agreement_library as library
from test_agreement_evidence import COHEN, FLEISS, Q, SQUARE, fixture, verify
from test_analysis_surfaces import analysts, provisioned
from test_official_form_formats import _node, official, workspace


def table_text(name, case):
    return csv_text(fixture(name, case)[0]["form"])


def graph_and_inputs(case):
    nodes, writers, raw, files, outputs = [], [], {}, {}, {}
    for key, name in (("binary", Q), ("paired", COHEN), ("votes", FLEISS)):
        files[key] = dict(type="text", file=key + ".csv")
        raw[key] = table_text(name, case)
        reader = _node("read_table", "input." + key, format="csv_header", info_columns="sid", representation="counts")
        nodes.append(dict(reader, id="read_" + key))
    for name in sorted(library.METHODS):
        _, params = fixture(name, case)
        key = "paired" if name in SQUARE else "votes" if name == FLEISS else "binary"
        assert raw[key] == table_text(name, case)
        ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                   operator_id="agreement." + name)
        nodes.append(dict(id=name, operator=ref, inputs={"form": "read_" + key + ".form"}, params=params))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    return dict(graph_id="agreement_" + case, nodes=nodes + writers, outputs=outputs, inputs=files), raw


def _check(graph, case):
    return lambda record: check_run(graph, case, record, fixture, verify, counts=True)


def test_replay_after_uninstall_with_reordered_categories(workspace, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.inter_rater")
    graph, raw = graph_and_inputs("reorder_rows")
    # Submit a different reader order. The saved revision is canonical by level and node ID.
    submitted = dict(graph, nodes=graph["nodes"][1:3] + graph["nodes"][:1] + graph["nodes"][3:])
    terms = ("row_key", "info.representation=counts", "info.missing_code", "行标识", "row ID")
    record_property("agreement_graph", frozen_replay(
        workspace, tmp_path, library, graph, raw, submitted, _check(graph, "reorder_rows"), terms,
        "OPERONSI_AGREEMENT_EXPORT"))


@pytest.mark.usefixtures("provisioned")
def test_same_agreement_through_three_interfaces(analysts, official, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.inter_rater")
    graph, raw = graph_and_inputs("wide")
    record_property("agreement_interfaces", three_interfaces(
        analysts, official, tmp_path, library, graph, raw, _check(graph, "wide")))


@pytest.mark.skipif(not os.getenv("OPERONSI_AGREEMENT_PEER"), reason="Requires a pinned opposite-system export")
def test_agreement_peer(tmp_path, record_property):
    graph, raw = graph_and_inputs("reorder_rows")
    record_property("agreement_peer", cross_system(
        tmp_path, "OPERONSI_AGREEMENT_PEER", library, graph, raw, _check(graph, "reorder_rows")))
