"""Author and run historical failure inputs in Studio under docs/protocol/operator.md."""

from hashlib import sha256
import json

import pytest

from csv_workflow import csv_text
from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_forecast_library as library
from scripts.build_operator_runtime import runtime_declaration
from studio_csv import csv_canvas
from test_forecast_evidence import fixture
from test_forecast_graph import EXAMPLES, check_values
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def forecast_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "forecast"))["digest"]


def settings(name):
    inputs, params = fixture(name, EXAMPLES[name])
    return {k: csv_text(v) for k, v in inputs.items()}, params


def canvas(name):
    text, params = settings(name)
    return csv_canvas(library.LIBRARY["name"], len(library.METHODS), "forecast." + name, params, "sample_key", text)


@pytest.mark.parametrize("live_studio,name", [(canvas(k), k) for k in library.METHODS],
                         indirect=["live_studio"], ids=list(library.METHODS))
def test_forecast_csv(forecast_root, live_studio, name, tmp_path, record_property):
    seen = live_studio[0].get(timeout=90)
    assert "csv" in seen, seen
    assert sorted(seen["catalog"]) == [["operonsi-forecast", "1.0.0", "forecast." + k] for k in sorted(library.METHODS)]
    for lang, text in zip(("zh", "en"), ("唯一文本编号", "unique text IDs"), strict=True):
        hint = seen["hints"][lang]
        assert text in hint["argument"]
        assert hint["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, raw, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert len(ops) == 3 and all(runtime_declaration().items() <= meta.items() for meta, _ in ops.values())
    text, params = settings(name)
    assert raw == {f"csv{i}": t.replace("\r\n", "\n") for i, t in enumerate(text.values(), 1)}
    *readers, fit, writer = record["steps"]
    inputs = {k: step["outputs"]["form"] for k, step in zip(text, readers, strict=True)}
    assert fit["operator"]["operator_id"] == "forecast." + name
    assert graph["nodes"][-2]["params"] == params
    assert writer["outputs"]["csv"] == seen["csv"] == record["result"]["statistics"]
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    error = check_values(name, EXAMPLES[name], params, inputs, fit["outputs"], seen["csv"])
    record_property("forecast_studio", validation.canonical(dict(
        acceptance=False, wheel=forecast_root, observed=seen, record=record, deviation=error)).decode())
