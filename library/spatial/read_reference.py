"""Decode spot labels into a sample by feature Form per docs/protocol/form-info.md."""

import csv
from io import StringIO


INPUTS = {"text": "text"}
PARAMETERS = {}
OUTPUTS = {"form": "form"}


def _name(value):
    return value and value == value.strip() and value.isprintable()


def run(inputs, params):
    if (not isinstance(inputs, dict) or inputs.keys() != INPUTS.keys()
            or not isinstance(inputs["text"], str) or params != {}):
        raise ValueError("Expected a reference CSV without parameters")
    by_id = {}
    try:
        records = csv.reader(StringIO(inputs["text"].removeprefix("\ufeff"), newline=""), strict=True)
        if next(records, None) != ["spot", "label"]:
            raise ValueError("Expected reference header spot,label")
        for row in records:
            if len(row) != 2:
                raise ValueError("Expected two fields per reference record")
            spot, label = row
            if not _name(spot) or spot in by_id:
                raise ValueError("Invalid or duplicate reference ID")
            if label and not _name(label):
                raise ValueError("Invalid reference label")
            by_id[spot] = label
            if len(by_id) > 10_000:
                raise ValueError("Expected at most 10000 reference IDs")
    except csv.Error as exc:
        raise ValueError("Invalid reference CSV") from exc
    labels = sorted(set(by_id.values()) - {""})
    if not 1 <= len(labels) <= 10:
        raise ValueError("Expected 1 to 10 nonempty reference labels")
    codes = {name: i for i, name in enumerate(labels)}
    return {"form": {"dims": ["sample", "feature"],
                     "data": [[codes.get(label)] for label in by_id.values()],
                     "labels": {"sample": {str(i): i for i in range(len(by_id))}, "feature": {"label": 0}},
                     "info": {"spot": list(by_id), "missing_code": None, "encoders": {"feature": {"label": codes}}},
                     "axis_info": {"sample": ["spot"]}}}
