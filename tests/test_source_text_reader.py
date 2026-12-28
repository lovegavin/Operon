"""Source-only TxtReader checks through the archived registry. See docs/protocol/operator.md."""

from copy import deepcopy
from importlib import import_module
from importlib.metadata import version
import inspect
import json
import math
from pathlib import Path

import pytest

from scripts.build_official_library import SEED
from src.core import ReaderError
from src.reader import READERS, pick_reader, read_source
from test_source_file_measurements import _sha, _snapshot
from test_source_regression_diagnostics import isolated_runtime
from text_io_cases import MALFORMED, TABLES


DIMS = ["sample", "feature"]
REJECT = {
    "reader_type": ({"reader": 7}, "not of type 'string'"),
    "unknown": ({"reader": "not_a_reader"}, "no reader named"),
    "recursive": ({"reader": " tXt "}, "no reader named"),
    "blank_reader": ({"reader": "  "}, "no reader named"),
    "empty_separator": ({"sep": ""}, "non-empty"),
    "dimensions": ({"dims": ["sample"]}, "exactly two dims"),
    "unknown_axis": ({"labels": {"other": "auto"}}, "not one of"),
    "label_index": ({"labels": {"sample": {"feature": 4}}}, "out of range"),
    "overlap": ({"info_columns": {"id": "id"}}, "consumed as a label"),
    "missing_info": ({"info_columns": {"unknown": "unit"}}, "not in header"),
    "duplicate_info": ({"info_columns": {"x": "same", "y": "same"}}, "declared twice"),
    "missing_column": ({"columns": ["absent"]}, "not in header"),
    "empty_columns": ({"columns": []}, "non-empty list"),
    "duplicate_selection": ({"columns": ["x", "x"]}, "duplicates"),
    "no_measurement": ({"columns": ["id"]}, "no data columns"),
}
# Exact preservation of an input field is a separate comparison from
# uniqueness of Form labels. Even documented renaming loses a spelling.
LOSSES = {
    "leading_zero": ("samples", ["1", "1#1", "10"]),
    "duplicate_id": ("samples", ["same", "same#1", "last"]),
    "empty_id": ("samples", ["nan", "A"]),
    "na_id": ("samples", ["nan", "nan#1", "nan#2"]),
    "numeric_info": ("batch", ["1", "1", "10"]),
    "na_info": ("group", ["", "", ""]),
    "exponent_info": ("code", ["1000.0", "1000.0"]),
    "large_integer": ("data", [[9007199254740992], [9007199254740992]]),
    "adjacent": ("data", [[0.3], [0.3]]),
}
UNDETECTED = {
    "duplicate_header": (["x", "x.1"], ["A"], [[1, 2]]),
    "empty_header": (["Unnamed: 1", "x"], ["A"], [[1, 2]]),
    "short": (["x", "y"], ["A", "B"], [[1, 2], [3, None]]),
    "wide": (["x"], ["1", "3"], [[2], [4]]),
}


@pytest.fixture(scope="module")
def registry(isolated_runtime):
    index = json.loads((SEED / "reader_index.json").read_bytes())
    sources = {}
    for name in ("TxtReader", "CsvReader", "TsvReader"):
        row, = [x for x in index if x["id"] == name]
        proxy, = [r for r in READERS if type(r).__name__ == name]
        module, symbol = row["entry_point"].split(":")
        cls = getattr(import_module(module), symbol)
        path = SEED / row["doc"]
        assert Path(inspect.getfile(cls)).resolve() == path
        bound = proxy.implementation()
        assert isinstance(bound, cls) and bound.read.__func__ is cls.read
        assert cls.definition["version"] == row["version"] and cls.definition["id"] == bound.name == name
        params = path.parent / cls.parameters_file
        assert json.loads(params.read_bytes()) == proxy.parameters_schema
        sources[name] = dict(operator=name, entry_point=row["entry_point"], version=row["version"],
                             source=row["doc"], source_sha256=_sha(path), parameters_sha256=_sha(params))
    return dict(sources.pop("TxtReader"), delegates=sources, scope="source_unit", acceptance=False,
                protocol_identity=None, environment=isolated_runtime, test_sha256=_sha(Path(__file__)),
                inputs_sha256=_sha(Path(__file__).with_name("text_io_cases.py")),
                registry_sha256=_sha(SEED / "operon/builtin_packages.json"),
                versions={k: version(k) for k in ("pandas", "numpy", "jsonschema", "pydantic")})


def _reference(table):
    ref = table.reference()
    fields = ref["annotations"]
    keys = fields.pop(table.annotations[0]) if fields else list(map(str, range(len(ref["data"]))))
    expected = dict(samples=keys, features=ref["features"], data=ref["data"],
                    info=dict(missing_code=None, **fields), dims=DIMS, axis_info={"sample": list(fields)} if fields else {})
    options = {}
    if table.annotations:
        options["labels"] = {"sample": {"feature": list(table.records()[0]).index(table.annotations[0])}}
    if fields:
        options["info_columns"] = {k: k for k in fields}
    if table.delegate is not None:
        options["reader"] = table.delegate
    if not table.header:
        options["header"] = False
    if table.delimiter != "\t":
        options["sep"] = table.delimiter
    if table.features != ("x",) and table.annotations:
        options["columns"] = list(table.features)
    return expected, options


def _observed(form):
    values = _snapshot(form)
    labels = values.pop("labels")
    for axis, field in zip(DIMS, ("samples", "features"), strict=True):
        values[field] = sorted(labels[axis], key=labels[axis].get)
        assert list(range(len(values[field]))) == [labels[axis][k] for k in values[field]]
    return values


def _errors(expected, actual):
    assert all(expected[k] == actual[k] for k in ("features", "axis_info", "dims"))
    assert expected["info"].keys() == actual["info"].keys() and actual["info"]["missing_code"] is None
    for k in ("samples", *expected["axis_info"].get("sample", [])):
        a, b = (d[k] if k == "samples" else d["info"][k] for d in (expected, actual))
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            if x != y:
                yield dict(field=k, row=i, expected=x, observed=y)
    for i, (a, b) in enumerate(zip(expected["data"], actual["data"], strict=True)):
        for j, (x, y) in enumerate(zip(a, b, strict=True)):
            assert (x is None) == (y is None)
            if x is None:
                continue
            if x != y or (x == 0 and math.copysign(1, x) != math.copysign(1, y)):
                diff = abs(x - int(y)) if type(x) is int and float(y).is_integer() else abs(x - y)
                yield dict(field="data", row=i, column=j, expected=x, observed=y,
                           absolute=diff, relative=diff / abs(x) if x else None)


@pytest.mark.parametrize("case", [*TABLES, *MALFORMED, *REJECT])
def test_txt_registry(case, registry, tmp_path, record_property):
    table = TABLES.get(case)
    options = dict(dims=DIMS, labels={})
    error = None
    if table:
        raw = table.text
        expected, settings = _reference(table)
        options.update(settings)
    else:
        expected = "reject"
        raw = MALFORMED.get(case, "id\tx\ty\nA\t1\t2\n")
        options.update(labels={"sample": {"feature": 0}})
        if case in REJECT:
            settings, error = REJECT[case]
            options.update(settings)
        else:
            error = {"empty": "No columns", "no_rows": "zero data rows", "unclosed": "EOF inside"}.get(case)
    path = tmp_path / ("matrix" + (table.suffix if table else ".txt"))
    path.write_bytes(raw.encode("utf8"))
    assert type(pick_reader(path)).__name__ == "TxtReader"
    errors = []
    if error:
        with pytest.raises((ReaderError, ValueError)) as exc:
            read_source(path, **deepcopy(options))
        actual = dict(exception=type(exc.value).__name__, reason=str(exc.value).replace(str(path), path.name))
        assert error in actual["reason"]
        conclusion = "rejected"
    else:
        actual = _observed(read_source(path, **deepcopy(options)))
        if case in UNDETECTED:
            features, samples, data = UNDETECTED[case]
            assert actual == dict(features=features, samples=samples, data=data, dims=DIMS,
                                  info=dict(missing_code=None), axis_info={})
            errors = [dict(field="structure", expected="reject", observed="accepted")]
        else:
            errors = list(_errors(expected, actual))
            if case in LOSSES:
                name, values = LOSSES[case]
                assert (actual if name in actual else actual["info"])[name] == values
                assert {e["field"] for e in errors} == {name}
            else:
                assert not errors
        conclusion = "discrepancy" if errors else "pass"
    assert path.read_bytes() == raw.encode("utf8")
    proof = dict(registry, case=case, input=raw, filename=path.name, input_sha256=_sha(path), parameters=options,
                 reference="Python csv.reader(strict=True), original UTF-8 fields and explicit rejection controls",
                 provenance="Synthetic delimited tables", tolerance=0, metric="Exact cells, signs, shape, labels, "
                 "missing positions and annotations. Reject malformed or ambiguous structure and bad selections.",
                 limitations="Archived TxtReader with CSV and TSV delegates only. No other formats or encoders.",
                 expected=expected, observed=actual, errors=errors, deviation=len(errors), conclusion=conclusion)
    record_property("source_text", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))
