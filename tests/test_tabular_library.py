"""Independent serialization and file readback under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
import math
from pathlib import Path

import pytest

from operonsi.capsules import documentation, interpreter, validation
from scripts import build_item_analysis_library as items
from scripts import build_ratings_library as ratings
from scripts import build_tabular_library as library
from scripts.verify_operator_assets import operators


def sample():
    return dict(
        dims=["statistic", "value"],
        labels={"statistic": {"NaN": 2, "001": 1, "水平,1": 0, "A\tB": 3},
                "value": {'a"b': 1, "数值": 0, "value\nline": 2}},
        data=[[None, -0.0, 1.25], [2**60 + 1, 5e-324, -8.25], [0, None, 1.5], [1e308, 0.0, 4]],
        info={"missing_code": None, "unit": ["kg", "s", "m"], "group": ["A", "A", "B", "B"],
              "representation": "scaled", "transform": "zscore"},
        axis_info={"statistic": ["group"], "value": ["unit"]},
    )


def controls():
    f = sample()
    yield "quoted", f
    yield "rotated", {**f, "dims": f["dims"][::-1], "data": [list(r) for r in zip(*f["data"], strict=True)]}
    yield "missing", dict(dims=["s", "v"], labels={"s": {"nan": 0}, "v": {"nan": 0}}, data=[[None]],
                          info={"missing_code": None}, axis_info={})
    yield "multiline", dict(dims=["a,b", "col"], labels={"a,b": {'a\r\n"b"': 0, " x ": 1}, "col": {"q": 0}},
                            data=[[-1.7976931348623157e308], [9007199254740993]], info={"missing_code": None}, axis_info={})
    yield "encodings", dict(dims=["sample", "feature"], labels={"sample": {"B": 1, "A": 0}, "feature": {"score": 0}},
                            data=[[0], [1]], info={"missing_code": None, "encoders": {"feature": {"score": {"L": 0, "H": 1}}}},
                            axis_info={})
    yield "annotation", dict(dims=["sample", "feature"], labels={"sample": {"B": 1, "A": 0}, "feature": {"spot": 0}},
                             data=[[1.125], [-1]], info={"missing_code": None, "site": [None, "east"], "custom": 9},
                             axis_info={"sample": ["site"]})


def producer_panels():
    paths = [ratings.SOURCES / m / "validation.json" for m in sorted(ratings.METHODS)]
    paths.append(items.SOURCES / items.NAME / "validation.json")
    for path in paths:
        raw = path.read_bytes()
        doc = json.loads(raw)
        name = path.parent.name
        pin = items.MEASUREMENT if name == items.NAME else ratings.MEASUREMENTS[name]
        assert sha256(raw).hexdigest() == pin
        unique = set()
        for i, case in enumerate(doc["cases"]):
            form = case["input"]["observed_form"]
            key = validation.canonical(form)
            if key in unique:
                continue
            unique.add(key)
            yield f"{name}_{i}", form, dict(identity=doc["operator"], case_index=i, validation_sha256=pin)
            if len(unique) == 4:
                break
        assert len(unique) == 4


def cases():
    panels = [(name, form, {"control": name}) for name, form in controls()] + list(producer_panels())
    for name, form, origin in panels:
        for fmt, labels in product(("csv", "tsv"), (True, False)):
            yield f"{name}_{fmt}_{int(labels)}", form, dict(format=fmt, include_labels=labels), origin
    for i, opts in enumerate([{}, {"format": "auto"}, {"format": ".CSV"}, {"format": "TSV", "include_labels": False}]):
        yield f"alias_{i}", sample(), opts, {"control": "quoted"}


def reference(form, params):
    # Construct a complete rectangular array first, then encode it without Python's csv module.
    dims = form["dims"]
    literal = [[str(v) if v is not None else "nan" for v in row] for row in form["data"]]
    labels = params.get("include_labels", True)
    if labels:
        left, top = [[k for k, _ in sorted(form["labels"][dim].items(), key=lambda x: x[1])] for dim in dims]
        literal = [[dims[0], *top]] + [[k, *row] for k, row in zip(left, literal, strict=True)]
    tab = params.get("format", "").lower() in {"tsv", ".tsv"}
    sep = "\t" if tab else ","

    def quoted(value):
        if any(c in value for c in (sep, '"', "\r", "\n")):
            return '"' + value.replace('"', '""') + '"'
        return value

    text = "".join(sep.join(quoted(s) for s in r) + "\r\n" for r in literal)
    log = dict(rows=len(form["data"]), columns=len(form["data"][0]), format="tsv" if tab else "csv",
               missing=sum(v is None for row in form["data"] for v in row), missing_token="nan",
               labels_included=labels, omitted_info=sorted(form["info"]), omitted_axis_info=deepcopy(form["axis_info"]),
               omitted_dimensions=[dims[1]] if labels else list(dims))
    return {"text": text, "summary": log}, literal


def readback(pd, path, outputs, form, params):
    raw = outputs["text"].encode("utf-8")
    path.write_bytes(raw)
    expected, records = reference(form, params)
    assert validation.canonical(outputs) == validation.canonical(expected)
    label = int(params.get("include_labels", True))
    table = pd.read_csv(path, encoding="utf-8", engine="c", header=None, dtype=str, sep="\t" if
                        expected["summary"]["format"] == "tsv" else ",", skip_blank_lines=False,
                        na_filter=False, keep_default_na=False)
    cells = table.values.tolist()
    assert records == cells
    for source, observed in zip(form["data"], cells[label:], strict=True):
        for value, spelling in zip(source, observed[label:], strict=True):
            if value is None:
                assert spelling == "nan"
            elif type(value) is int:
                assert int(spelling) == value
            else:
                assert math.isfinite(value) and float(spelling).hex() == value.hex()
    assert path.read_bytes() == raw
    return dict(sha256=sha256(raw).hexdigest(), bytes=len(raw), fields=cells)


def invalid():
    f = sample()
    for name, data in [
        ("missing_matrix", []), ("empty_row", [[]]), ("ragged", [*f["data"][:-1], [3]]),
        ("string", [*f["data"][:-1], ["2", 3, 7]]), ("boolean", [*f["data"][:-1], [True, 1, 4]]),
    ]:
        yield name, {**f, "data": data}, {}
    for name, dims in [("same", ["value", "value"]), ("empty", []), ("short", ["value"]),
                       ("absent", ["sample", "feature"]), ("extra", ["statistic", "value", "z"])]:
        yield name, {**f, "dims": dims}, {}
    for name, keys in [("duplicate", {"a": 1, "b": 1, "c": 2}), ("blank", {"": 0, "b": 1, "c": 2}),
                       ("not_integer", {"a": False, "b": 1, "c": 2}), ("gap", {"a": 0, "b": 1, "c": 3}),
                       ("missing_column", {"a": 0}), ("nul", {"a\0b": 0, "b": 1, "c": 2})]:
        yield name, {**f, "labels": {**f["labels"], "value": keys}}, {}
    bom = "\ufeffstatistic"
    yield "leading_bom", {**f, "dims": [bom, "value"], "axis_info": {},
                          "labels": {bom: f["labels"]["statistic"], "value": f["labels"]["value"]}}, {}
    yield "marker_absent", {**f, "info": {}}, {}
    yield "marker_conflict", {**f, "info": {**f["info"], "missing_code": -1}}, {}
    yield "misaligned", {**f, "info": {**f["info"], "unit": ["kg", "s"]}}, {}
    yield "non_scalar", {**f, "info": {**f["info"], "unit": ["kg", {}, "s"]}}, {}
    yield "reserved", {**f, "axis_info": {"value": ["method"]},
                       "info": {**f["info"], "method": [1, 2, 3]}}, {}
    for name, axes in [("bad_axis", {"wrong": []}), ("field_missing", {"value": ["x"]}),
                       ("twice", {"value": ["unit", "unit"]}), ("bad_keys", {"value": "unit"})]:
        yield name, {**f, "axis_info": axes}, {}
    for name, opts in [("path", {"filename": "out"}), ("list", {"format": ["tsv"]}),
                       ("unknown", {"format": "json"}), ("prefix", {"format": "..CSV"}),
                       ("integer", {"include_labels": 1}), ("null", {"include_labels": None})]:
        yield name, f, opts


def implementation():
    ns = {}
    exec(compile(library.source(), library.NAME, "exec"), ns)
    return ns["run"]


def test_independent_file_readback(tmp_path):
    pd = pytest.importorskip("pandas")
    run = implementation()
    meta = library.metadata()
    documentation.check(library.KEY, meta, library.describe(meta), {})
    for name, form, opts, _ in cases():
        interpreter._validate_form(form)
        before = deepcopy([form, opts])
        outputs = run({"form": form}, opts)
        assert before == [form, opts]
        readback(pd, tmp_path / name, outputs, form, opts)


def test_unrepresentable_tables_and_omissions():
    run = implementation()
    for _, f, opts in invalid():
        with pytest.raises(ValueError):
            run({"form": f}, opts)
    for value in [float("nan"), float("inf"), -float("inf"), 10**309]:
        f = sample()
        f["data"][0][1] = value
        with pytest.raises(ValueError):
            run({"form": f}, {})
    for inputs in [{}, {"form": sample(), "extra": 2}]:
        with pytest.raises(ValueError):
            run(inputs, {})
    a, b = sample(), sample()
    b["info"]["unit"][0] = "lb"
    b["info"]["group"].reverse()
    assert run({"form": a}, {}) == run({"form": b}, {})
    assert run({"form": a}, {})["summary"]["omitted_axis_info"] == a["axis_info"]


def test_wheel_and_bound_comparisons(tmp_path):
    wheel = library.build(tmp_path / "release")
    assert wheel.read_bytes() == library.build(tmp_path / "rebuilt").read_bytes()
    (meta, files), = operators(wheel)
    assert meta == library.metadata() and files["operator.py"] == library.source()
    assert set(files) == {"operator.py", *validation.REQUIRED}
    validation.check_files(library.KEY, (meta, files["operator.py"].decode()), files)
    saved = json.loads(files["validation.json"])["cases"]
    known = {name: (form, opts, origin) for name, form, opts, origin in cases()}
    assert len(known) == len(saved) == 76
    run = implementation()
    for row in saved:
        name = row["input"]["case"]
        f, opts, origin = known.pop(name)
        assert row["input"]["form"] == f and row["input"]["origin"] == origin and row["parameters"] == opts
        expected, records = reference(f, opts)
        assert row["input"]["readback"]["fields"] == records
        assert row["expected"] == row["observed"] == expected == run({"form": f}, opts)
        assert row["metric"] == "exact" and row["tolerance"] == row["deviation"] == 0
        assert row["conclusion"] == "pass"
    assert not known
