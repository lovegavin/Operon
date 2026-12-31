"""Exercise annotation expansion and CSV output in Studio per docs/protocol/operator.md."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_annotation_library as library
from scripts.build_operator_runtime import runtime_declaration
from studio_csv import csv_canvas
from test_annotation_evidence import MODES
from test_annotation_graph import check_values, graph_and_inputs, settings, table
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def annotation_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "annotation"))["digest"]


def canvas(mode):
    return csv_canvas(library.LIBRARY["name"], 1, "annotation.expand", settings(mode),
                      "empty", graph_and_inputs(mode)[1]["data"], info_columns="sid,tags", columns="value,score")


@pytest.mark.parametrize("live_studio,name", [(canvas(k), k) for k in MODES], indirect=["live_studio"], ids=MODES)
def test_annotation_csv(annotation_root, live_studio, name, tmp_path, record_property):
    seen = live_studio[0].get(timeout=75)
    assert "csv" in seen, seen
    assert seen["catalog"] == [["operonsi-annotation", "1.0.0", "annotation.expand"]]
    for lang, text in zip(("zh", "en"), ("跳过空项", "Drop empty items"), strict=True):
        hint = seen["hints"][lang]
        assert text in hint["argument"]
        assert hint["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
        assert [v for v, _ in hint["choices"]] == list(MODES)
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, raw, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert len(ops) == 3 and all(runtime_declaration().items() <= meta.items() for meta, _ in ops.values())
    assert raw == {"csv" + str(i): text.replace("\r\n", "\n")
                   for i, text in enumerate(graph_and_inputs(name)[1].values(), 1)}
    reader, method, writer = record["steps"]
    assert method["operator"]["operator_id"] == "annotation.expand"
    assert graph["nodes"][1]["params"] == settings(name)
    inputs = dict(form=reader["outputs"]["form"])
    assert inputs == {"form": table()}
    assert writer["outputs"]["csv"] == seen["csv"] == record["result"]["statistics"]
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    deviation = check_values(inputs, settings(name), method["outputs"], seen["csv"])
    record_property("annotation_studio", validation.canonical(dict(
        acceptance=False, wheel=annotation_root, observed=seen, record=record, deviation=deviation)).decode())
