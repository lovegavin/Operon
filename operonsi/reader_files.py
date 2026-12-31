"""File contracts for reviewed reader releases. See docs/protocol/graph.md."""

import csv
from io import StringIO
import json
from pathlib import Path

from .form_info_help import description_key
from .graphs.bindings import _identity
from .operator_help import _TABLE_READERS

_FORMAT = {"csv_header": ".csv", "csv_no_header": ".csv", "tsv_header": ".tsv",
           "tsv_no_header": ".tsv", "json": ".json"}
_PORTS = {
    **{key: {"text": {"extensions": [".csv", ".tsv", ".json"], "formats": _FORMAT, "kind": "table"}}
       for key in _TABLE_READERS},
    ("operonsi-matrix", "1.2.0", "matrix.read_mtx"): {
        "matrix": {"extensions": [".mtx"], "kind": "matrix"},
        "features": {"extensions": [".tsv"], "kind": "features"},
        "barcodes": {"extensions": [".tsv"], "kind": "barcodes"}},
    ("operonsi-spatial", "1.3.0", "spatial.read_reference"): {
        "text": {"extensions": [".csv"], "kind": "reference"}},
}
EXTENSIONS = frozenset(ext for ports in _PORTS.values() for rule in ports.values() for ext in rule["extensions"])
_PREFIX = 65536


def ports(key):
    return _PORTS.get(description_key(key), {})


def constraints(graph):
    result = {}
    for node in graph["nodes"]:
        reader = ports(_identity(node["operator"]))
        for port, source in node["inputs"].items():
            if port in reader and source.startswith("input."):
                result.setdefault(source[6:], []).append((reader[port], node.get("params", {}).get("format")))
    return result


def requested(readers):
    if not isinstance(readers, list) or not readers:
        raise ValueError
    rules = []
    for row in readers:
        if not isinstance(row, dict) or not isinstance(row.get("port"), str):
            raise ValueError
        spec = ports(_identity(row.get("operator"))).get(row["port"])
        if not spec:
            raise ValueError
        rules.append((spec, row.get("format")))
    return rules


def _mismatch(rule, expected=None):
    from .analysis import AnalysisError
    raise AnalysisError("reader_format", "Expected " + " / ".join([expected] if expected else rule["extensions"]) +
                        " matching the selected reader port and format")


def check_name(path, rules):
    ext = Path(path).suffix.lower()
    for rule, layout in rules:
        if layout and "formats" in rule:
            expected = rule["formats"].get(str(layout).lower())
            if expected != ext:
                _mismatch(rule, expected)
        elif ext not in rule["extensions"]:
            _mismatch(rule)


def check_content(path, rules, text, complete=True):
    # The streaming inspection checks the file signature, not the whole experiment.
    # Full parsing, dimensions, field semantics and cross-file checks belong to the operator.
    if not rules:
        return
    sample = text[:_PREFIX].removeprefix("\ufeff")
    complete = complete and len(text) <= _PREFIX
    first = sample.split("\n", 1)[0].split("\r", 1)[0]
    ext = Path(path).suffix.lower()
    for rule, _ in rules:
        kind = rule["kind"]
        if kind == "matrix":
            if first.lower().split() != ["%%matrixmarket", "matrix", "coordinate", "integer", "general"]:
                _mismatch(rule)
        elif kind == "reference":
            try:
                if next(csv.reader(StringIO(sample, newline=""), strict=True), []) != ["spot", "label"]:
                    _mismatch(rule)
            except csv.Error:
                _mismatch(rule)
        elif ext == ".tsv":
            # Column counts and row annotations are not file-type checks.
            continue
        elif ext == ".json":
            if sample.strip() and sample.lstrip()[0] not in "[{":
                _mismatch(rule)
            if complete:
                try:
                    data = json.loads(sample)
                except (ValueError, RecursionError):
                    _mismatch(rule)
                if not ((isinstance(data, list) and data and all(isinstance(row, dict) for row in data))
                        or (isinstance(data, dict) and data and all(isinstance(col, list) for col in data.values()))):
                    _mismatch(rule)
        elif first.lower().startswith("%%matrixmarket"):
            _mismatch(rule)
        elif "\n" in sample or "\r" in sample or complete:
            # A single column is valid. Quoted delimiters do not indicate another format.
            delimiter, other = (",", "\t") if ext == ".csv" else ("\t", ",")
            try:
                fields = next(csv.reader(StringIO(sample, newline=""), delimiter=delimiter, strict=True), [])
                if len(fields) == 1 and not first.startswith('"') and other in first:
                    _mismatch(rule)
            except csv.Error:
                if complete:
                    _mismatch(rule)
