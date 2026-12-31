"""Exercise probability inputs, consent and CSV output in Studio per docs/protocol/operator.md."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_probability_library as library
from scripts.build_operator_runtime import runtime_declaration
from studio_csv import csv_canvas
from test_probability_graph import CORRECTION, FISHER, STOREY, check_values, csv_text, settings, table
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def probability_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "probability"))["digest"]


HINTS = {CORRECTION: ("method", "错误发现率", "false discovery rate"),
         FISHER: ("confirm_independent", "独立", "independent tests"),
         STOREY: ("lambda", "零假设占比", "null fraction")}


def canvas(name):
    return csv_canvas(library.LIBRARY["name"], len(library.METHODS), "probability." + name, settings(name),
                      HINTS[name][0], csv_text(table()))


@pytest.mark.parametrize("live_studio,name", [(canvas(k), k) for k in HINTS], indirect=["live_studio"], ids=HINTS)
def test_probability_csv(probability_root, live_studio, name, tmp_path, record_property):
    seen = live_studio[0].get(timeout=75)
    assert "csv" in seen, seen
    assert sorted(seen["catalog"]) == [["operonsi-probability", "1.0.0", "probability." + k]
                                       for k in sorted(library.METHODS)]
    for lang, text in zip(("zh", "en"), HINTS[name][1:], strict=True):
        hint = seen["hints"][lang]
        assert text in hint["argument"]
        assert hint["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
        if name == CORRECTION:
            assert [v for v, _ in hint["choices"]] == ["bh", "by", "holm", "bonferroni"]
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, raw, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert len(ops) == 3 and all(runtime_declaration().items() <= meta.items() for meta, _ in ops.values())
    assert raw == {"source1": csv_text(table()).replace("\r\n", "\n")}
    reader, method, writer = record["steps"]
    assert method["operator"]["operator_id"] == "probability." + name
    assert graph["nodes"][1]["params"] == settings(name)
    assert reader["outputs"]["form"] == table()
    assert writer["outputs"]["csv"] == seen["csv"] == record["result"]["statistics"]
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    deviation = check_values(name, table(), settings(name), method["outputs"], seen["csv"])
    record_property("probability_studio", validation.canonical(dict(
        acceptance=False, wheel=probability_root, observed=seen, record=record, deviation=deviation)).decode())
