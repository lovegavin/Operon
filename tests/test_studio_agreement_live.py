"""Check both Studio languages and download the result per docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_agreement_library as library
from scripts.build_operator_runtime import runtime_declaration
from test_agreement_evidence import fixture, verify
from test_agreement_graph import table_text
from test_influence_graph import check_csv
from test_studio_analysis_live import live_studio, studio_chrome
from studio_csv import csv_canvas
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def agreement_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "agreement"))["digest"]


def canvas(name, field, case):
    return csv_canvas("operonsi-agreement", 5, "agreement." + name, fixture(name, case)[1], field,
                      table_text(name, case), counts=True)


@pytest.mark.parametrize("live_studio,name,case,zh,en", [
    (canvas("cohens_kappa", "weights", "wide"), "cohens_kappa", "wide", "分歧权重", "disagreement weights"),
    (canvas("fleiss_kappa", "method", "wide"), "fleiss_kappa", "wide", "机会一致率", "chance agreement"),
    *((canvas(name, "row_key", "reorder_rows"), name, "reorder_rows", "行标识", "row IDs")
      for name in ("cochran_q", "bhapkar_test", "stuart_maxwell_test")),
], indirect=["live_studio"], ids=["cohen", "fleiss", "cochran", "bhapkar", "stuart"])
def test_agreement_csv(agreement_root, live_studio, name, case, zh, en, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.inter_rater")
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    assert sorted(seen["catalog"]) == [["operonsi-agreement", "1.0.0", "agreement." + n] for n in sorted(library.METHODS)]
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
    assert method["operator"]["operator_id"] == "agreement." + name
    params = fixture(name, case)[1]
    assert graph["nodes"][1]["params"] == params
    check = verify(name, case, reader["outputs"], params, method["outputs"])
    if name in ("cohens_kappa", "fleiss_kappa"):
        options = ("none", "linear", "quadratic") if name == "cohens_kappa" else ("fleiss", "randolph")
        hints = seen["hints"]
        for lang in ("zh", "en"):
            assert tuple(row[0] for row in hints[lang]["choices"]) == options
        assert hints["zh"]["choices"] != hints["en"]["choices"]
    if name in ("bhapkar_test", "stuart_maxwell_test"):
        summary = method["outputs"]["summary"]
        assert summary["input_rows"][::-1] == summary["rows"] == summary["columns"]
    assert writer["outputs"]["csv"] == record["result"]["statistics"] == seen["csv"]
    check_csv(seen["csv"], method["outputs"]["form"])
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    record_property("agreement_studio", validation.canonical(dict(
        acceptance=False, wheel=agreement_root, observed=seen, record=record, measurement=check)).decode())
