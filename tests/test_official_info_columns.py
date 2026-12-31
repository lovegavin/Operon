"""Official table operators and the Form metadata keys in docs/protocol/form-info.md."""

from copy import deepcopy
from pathlib import Path
import re
import runpy

import pytest

from operonsi import _form_info


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = (ROOT / "docs/protocol/form-info.md").read_text(encoding="utf-8")
TABLE = re.findall(r"^\|\s*`([a-z][a-z0-9_]*)`\s*\|\s*([-a-z]+)\s*\|", PROTOCOL, re.MULTILINE)
KEYS = [key for key, axis in TABLE if axis == "-"]
SOURCES = ROOT / "library/official"
read = runpy.run_path(str(SOURCES / "read_table.py"))["run"]
missing = runpy.run_path(str(SOURCES / "missing.py"))["run"]
rank = runpy.run_path(str(SOURCES / "rank_transform.py"))["run"]
write = runpy.run_path(str(SOURCES / "to_csv.py"))["run"]


def test_reserved_info_keys_cannot_be_sample_annotations():
    assert KEYS and len(KEYS) == len(set(KEYS))
    catalog = _form_info.catalog()
    assert len(TABLE) == len(catalog)
    assert {name: spec["axis"] or "-" for name, spec in catalog.items()} == dict(TABLE)
    catalog[KEYS[0]].clear()
    assert _form_info.catalog()[KEYS[0]]
    for key in KEYS:
        text = f"value,id,{key}\n1,001,A\n"
        with pytest.raises(ValueError, match="reserved"):
            read({"text": text}, {"format": "csv_header", "info_columns": f"id,{key}"})


@pytest.mark.parametrize("key", KEYS)
def test_numeric_labels_and_case_distinct_annotations_survive_filter_rank_and_csv(key):
    annotation = key.capitalize()
    text = f"id,{key},{annotation}\n001,1,A\n002,,B\n003,3,C\n"
    params = {"format": "csv_header", "info_columns": f"{annotation},id"}
    table = read({"text": text}, params)
    filtered = missing(table, {"dim": "sample", "threshold": 0})["form"]
    ranked = rank({"form": filtered}, {"method": "dense"})["form"]
    assert ranked["labels"] == {"sample": {"0": 0, "2": 1}, "feature": {key: 0}}
    assert ranked["axis_info"] == {"sample": [annotation, "id"]}
    annotations = {annotation: ["A", "C"], "id": ["001", "003"]}
    assert ranked["info"] == {**annotations, "missing_code": None, "transform": "rank",
                              "method": "dense", "normal_score": False}

    before = deepcopy(ranked)
    csv = write({"form": ranked}, {})["csv"]
    assert ranked == before
    assert csv == f"{key},{annotation},id\r\n1.0,A,001\r\n2.0,C,003\r\n"
    restored = read({"text": csv}, params)["form"]
    assert restored["data"] == ranked["data"]
    assert restored["labels"]["feature"] == {key: 0}
    assert restored["axis_info"] == ranked["axis_info"]
    assert restored["info"] == {**annotations, "missing_code": None}
