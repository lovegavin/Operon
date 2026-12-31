"""Check both Studio languages and download the result per docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_calibration_library as library
from scripts.build_operator_runtime import runtime_declaration
from test_calibration_evidence import fixture, verify
from test_calibration_graph import table_text
from test_influence_graph import check_csv
from test_studio_analysis_live import live_studio, studio_chrome
from studio_csv import csv_canvas
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def calibration_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "calibration"))["digest"]


def canvas(name, field, case):
    return csv_canvas("operonsi-calibration", 3, "calibration." + name, fixture(name, case)[1], field,
                      table_text(name, case))


@pytest.mark.parametrize("live_studio,name,case,zh,en", [
    (canvas("calibration_curve", "strategy", "ties"), "calibration_curve", "ties", "分箱方式", "binning strategy"),
    (canvas("calibration_slope", "probability", "missing"), "calibration_slope", "missing", "预测概率", "probability"),
    (canvas("hosmer_lemeshow", "groups", "ties"), "hosmer_lemeshow", "ties", "分组数", "populated groups"),
], indirect=["live_studio"], ids=["curve", "slope", "goodness"])
def test_calibration_csv(calibration_root, live_studio, name, case, zh, en, tmp_path, record_property):
    pytest.importorskip("statsmodels.genmod.generalized_linear_model")
    pytest.importorskip("sklearn.calibration")
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    assert sorted(seen["catalog"]) == [["operonsi-calibration", "1.0.0", "calibration." + n] for n in sorted(library.METHODS)]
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
    assert method["operator"]["operator_id"] == "calibration." + name
    params = fixture(name, case)[1]
    assert graph["nodes"][1]["params"] == params
    check = verify(name, case, reader["outputs"], params, method["outputs"])
    summary = method["outputs"]["summary"]
    if name == "calibration_curve":
        assert len(summary["bin_ids"]) == 4
        for lang in ("zh", "en"):
            assert [v for v, _ in seen["hints"][lang]["choices"]] == ["uniform", "quantile"]
        assert seen["hints"]["zh"]["choices"] != seen["hints"]["en"]["choices"]
    if name == "calibration_slope":
        assert summary["n"] == 29 and summary["excluded_ids"] == ["001", "s9", "s13"]
    if name == "hosmer_lemeshow":
        assert len(summary["bin_ids"]) == 4 and method["outputs"]["form"]["data"][0][1] == 2
    assert writer["outputs"]["csv"] == record["result"]["statistics"] == seen["csv"]
    check_csv(seen["csv"], method["outputs"]["form"])
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    record_property("calibration_studio", validation.canonical(dict(
        acceptance=False, wheel=calibration_root, observed=seen, record=record, measurement=check)).decode())
