"""Verify the bilingual Studio mask and writer result under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json

import pytest

from operonsi.capsules import frozen, interpreter, validation
from operonsi.libraries import install_library
from runtime_assets import install
from scripts import build_grayscale_library as library
from scripts.build_operator_runtime import runtime_declaration
from studio_csv import csv_canvas
from test_grayscale_evidence import NAME, fixture, verify
from test_grayscale_graph import graph_and_inputs
from test_influence_graph import check_csv
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


@pytest.fixture
def grayscale_root(official_library, tmp_path):
    install(tmp_path / "data")
    return install_library(tmp_path / "data", library.build(tmp_path / "grayscale"))["digest"]


def canvas(case):
    return csv_canvas("operonsi-grayscale", 1, "grayscale.otsu_mask", fixture(NAME, case)[1], "foreground",
                      graph_and_inputs(case)[1]["plane"])


@pytest.mark.parametrize("live_studio,case", [(canvas(c), c) for c in ("tiny", "dark")],
                         indirect=["live_studio"], ids=["tiny", "dark"])
def test_grayscale_csv(grayscale_root, live_studio, case, tmp_path, record_property):
    pytest.importorskip("skimage.filters")
    seen = live_studio[0].get(timeout=65)
    assert "csv" in seen, seen
    assert seen["catalog"] == [["operonsi-grayscale", "1.0.0", "grayscale.otsu_mask"]]
    for lang, text, options in [("zh", "选择前景", ["亮区", "暗区"]), ("en", "foreground", ["Bright", "Dark"])]:
        hint = seen["hints"][lang]
        assert text in hint["argument"]
        assert hint["runtime"] == "Python 3.12.16 · cpython_3_12_16_x86_64"
        assert hint["choices"] == [["bright", options[0]], ["dark", options[1]]]
    path, = (tmp_path / "data/analysis").glob("*/capsules/*/runs/*.json")
    record = json.loads(path.read_bytes())["record"]
    assert record["status"] == "succeeded" and record["run_id"] == seen["run"] and record["retain_forms"]
    assert record["revision"] == seen["saved"] and record["capsule_id"] == seen["capsule"]
    plan = json.loads((path.parent.parent / "plan.json").read_bytes())
    graph, _, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    interpreter.verify_record(record, graph, ops)
    assert all(runtime_declaration().items() <= meta.items() for meta, _ in ops.values())
    reader, method, writer = record["steps"]
    assert method["operator"]["operator_id"] == "grayscale.otsu_mask"
    params = fixture(NAME, case)[1]
    assert graph["nodes"][1]["params"] == params
    check = verify(NAME, case, reader["outputs"], params, method["outputs"])
    assert method["outputs"]["summary"]["foreground_pixels"] == 6
    assert method["outputs"]["form"]["info"]["sid"] == ["001", "1", "A,3"]
    assert writer["outputs"]["csv"] == record["result"]["statistics"] == seen["csv"]
    check_csv(seen["csv"], method["outputs"]["form"])
    assert sha256(seen["csv"].encode()).hexdigest() == record["file_sha256"]["statistics"]
    record_property("grayscale_studio", validation.canonical(dict(
        acceptance=False, wheel=grayscale_root, observed=seen, record=record, measurement=check)).decode())
