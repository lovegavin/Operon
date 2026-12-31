"""Check both Studio languages and download the result per docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_diagnostics_library as library
from scripts.build_operator_runtime import runtime_declaration
from test_diagnostics_evidence import fixture, verify
from test_diagnostics_graph import graph_and_inputs
from test_influence_graph import check_csv
from test_studio_analysis_live import live_studio, studio_chrome
from studio_csv import csv_canvas
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def diagnostics_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "diagnostics"))["digest"]


def canvas(name, field):
    return csv_canvas("operonsi-diagnostics", 4, "diagnostics." + name, fixture(name, "missing_x")[1], field,
                      graph_and_inputs("missing_x")[1]["table"])


@pytest.mark.parametrize("live_studio,name,zh,en", [
    (canvas("breusch_godfrey", "lags"), "breusch_godfrey", "滞后阶数", "Number of lags"),
    (canvas("reset_test", "power"), "reset_test", "最高次数", "Highest power"),
], indirect=["live_studio"], ids=["godfrey", "reset"])
def test_diagnostics_csv(diagnostics_root, live_studio, name, zh, en, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.diagnostic")
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    assert sorted(seen["catalog"]) == [["operonsi-diagnostics", "1.0.0", "diagnostics." + n] for n in sorted(library.METHODS)]
    for lang, text in [("zh", zh), ("en", en)]:
        assert text in seen["hints"][lang]["argument"]
        assert seen["hints"][lang]["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, _, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert all(runtime_declaration().items() <= meta.items() for meta, _ in ops.values())
    reader, method, writer = record["steps"]
    assert method["operator"]["operator_id"] == "diagnostics." + name
    params = fixture(name, "missing_x")[1]
    assert graph["nodes"][1]["params"] == params
    check = verify(name, "missing_x", reader["outputs"], params, method["outputs"])
    assert method["outputs"]["summary"]["excluded_ids"] == ["1", "s5", "s8", "s13"]
    assert writer["outputs"]["csv"] == record["result"]["statistics"] == seen["csv"]
    check_csv(seen["csv"], method["outputs"]["form"])
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    record_property("diagnostics_studio", validation.canonical(dict(
        acceptance=False, wheel=diagnostics_root, observed=seen, record=record, measurement=check)).decode())
