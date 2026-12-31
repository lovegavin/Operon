"""Verify the bilingual Studio similarity operator and writer result."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_similarity_library as library
from scripts.build_operator_runtime import runtime_declaration
from studio_csv import csv_canvas
from test_similarity_evidence import NAME, fixture, verify
from test_similarity_graph import graph_and_inputs
from test_influence_graph import check_csv
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def similarity_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "similarity"))["digest"]


def canvas(case):
    return csv_canvas("operonsi-similarity", 1, "similarity.sample_matrix", fixture(NAME, case)[1], "metric",
                      graph_and_inputs(case)[1]["plane"])


@pytest.mark.parametrize("live_studio,case", [(canvas(c), c) for c in ("pearson_tiny", "spearman_labels", "cosine_tiny")],
                         indirect=["live_studio"], ids=["pearson_tiny", "spearman_labels", "cosine_tiny"])
def test_similarity_csv(similarity_root, live_studio, case, tmp_path, record_property):
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    assert seen["catalog"] == [["operonsi-similarity", "1.0.0", "similarity.sample_matrix"]]
    for lang, text, options in [("zh", "选择相似度", ["Pearson 相关", "Spearman 秩相关", "余弦相似度"]),
                                ("en", "similarity", ["Pearson correlation", "Spearman rank correlation",
                                                      "Cosine similarity"])]:
        hint = seen["hints"][lang]
        assert text in hint["argument"]
        assert hint["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
        assert hint["choices"] == [["pearson", options[0]], ["spearman", options[1]], ["cosine", options[2]]]
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, _, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert all(runtime_declaration().items() <= meta.items() for meta, _ in ops.values())
    reader, method, writer = record["steps"]
    assert method["operator"]["operator_id"] == "similarity.sample_matrix"
    params = fixture(NAME, case)[1]
    assert graph["nodes"][1]["params"] == params
    check = verify(NAME, case, reader["outputs"], params, method["outputs"])
    assert method["outputs"]["summary"]["valid_pairs"] == 36
    assert method["outputs"]["form"]["info"]["sid"] == ["001", "1", "甲", "a,4", "S", "u", "v", "z", "end"]
    assert writer["outputs"]["csv"] == record["result"]["statistics"] == seen["csv"]
    check_csv(seen["csv"], method["outputs"]["form"])
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    record_property("similarity_studio", validation.canonical(dict(
        acceptance=False, wheel=similarity_root, observed=seen, record=record, measurement=check)).decode())
