"""Exercise three CSV readers and the partial correlation operator through Studio."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_partial_library as library
from scripts.build_operator_runtime import runtime_declaration
from studio_csv import csv_canvas
from test_partial_evidence import PORTS, fixture
from test_partial_graph import check_tables, graph_and_inputs
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def partial_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "partial"))["digest"]


def canvas(case):
    return csv_canvas("operonsi-partial", 1, "partial.pearson", fixture(case)[1], "pairing",
                      graph_and_inputs(case)[1])


CASES = ("redundant", "mean_shared", "by_label")


@pytest.mark.parametrize("live_studio,case", [(canvas(c), c) for c in CASES], indirect=["live_studio"], ids=CASES)
def test_partial_csv(partial_root, live_studio, case, tmp_path, record_property):
    seen = live_studio[0].get(timeout=75)
    assert "csv" in seen, seen
    assert seen["catalog"] == [["operonsi-partial", "1.0.0", "partial.pearson"]]
    for lang, text, options in [("zh", "按特征名配对", ["按特征名", "按列位置"]),
                                ("en", "Match features", ["By feature name", "By column position"])]:
        hint = seen["hints"][lang]
        assert text in hint["argument"]
        assert hint["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
        assert hint["choices"] == [["label", options[0]], ["position", options[1]]]
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, raw, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert len(ops) == 3 and all(runtime_declaration().items() <= meta.items() for meta, _ in ops.values())
    csvs = graph_and_inputs(case)[1]
    assert raw == {f"csv{i}": csvs[k].replace("\r\n", "\n") for i, k in enumerate(PORTS, 1)}
    left, right, controls, method, writer = record["steps"]
    assert method["operator"]["operator_id"] == "partial.pearson"
    assert graph["nodes"][3]["params"] == fixture(case)[1]
    assert graph["nodes"][3]["inputs"] == {k: f"n{i}.form" for i, k in enumerate(PORTS, 1)}
    inputs = {k: s["outputs"]["form"] for k, s in zip(PORTS, (left, right, controls), strict=True)}
    assert writer["outputs"]["csv"] == record["result"]["statistics"] == seen["csv"]
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    check = check_tables(case, inputs, method["outputs"], seen["csv"])
    record_property("partial_studio", validation.canonical(dict(
        acceptance=False, wheel=partial_root, observed=seen, record=record, measurement=check)).decode())
