"""Check file and annotation behavior per docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
import math

import pytest

from operonsi.capsules import interpreter, validation
from scripts import build_tabular_library as prior
from scripts import build_tabular_roundtrip_library as library
from scripts.verify_operator_assets import operators
import test_tabular_library as previous


def identified():
    return dict(
        data=[[None, -0.], [1e-180, 2.], [3., None], [None, None]],
        dims=["sample", "feature"],
        labels={"sample": {"3": 3, "1": 1, "2": 2, "0": 0}, "feature": {"y": 1, "x": 0}},
        info=dict(missing_code=None, sample_id=["001", "甲,乙", "NaN", "é"], unit=["m", "kg"],
                  panel=[1, 1, 2, 2], transform="box_cox", representation="box_cox",
                  encoders={"sample": {"panel": {"a": 1, "b": 2}}}),
        axis_info={"sample": ["sample_id", "panel"], "feature": ["unit"]},
    )


def panels():
    yield "panel", identified(), "sample_id"
    for name, ids in (
        ("quoted", ['x"y', "x,y", "a\tb", "x\r\ny"]),
        ("spelling", ["1", "01", " 1", "1 "]),
        ("unicode", ["é", "e\u0301", " 甲 ", "Δ"]),
        ("literal", ["NULL", "NA", "null", "nan"]),
        ("text", ["-1", "+1", "=1", "@1"]),
    ):
        f = identified()
        f["info"]["sample_id"] = ids
        yield name, f, "sample_id"
    f = identified()
    f["dims"].reverse()
    f["data"] = [list(x) for x in zip(*f["data"], strict=True)]
    yield "other_axis", f, "unit"
    f = identified()
    f["axis_info"] = {"sample": ["sample_id"]}
    f["info"] = dict(missing_code=None, sample_id=f["info"]["sample_id"])
    yield "only_field", f, "sample_id"
    f = identified()
    f["info"]["检验标识"] = f["info"].pop("sample_id")
    f["axis_info"]["sample"][0] = "检验标识"
    yield "named_field", f, "检验标识"
    f = identified()
    f["data"] = [[None, None] for _ in f["data"]]
    yield "all_missing", f, "sample_id"


def cases():
    for key, f, opts, origin in previous.cases():
        yield key, f, opts, origin
        yield "empty_"+key, f, dict(opts, missing="empty"), origin
    for key, f, field in panels():
        for fmt, marker in product(("csv", "tsv"), ("empty", "nan")):
            yield f"id_{key}_{fmt}_{marker}", f, dict(format=fmt, missing=marker, row_key=field), dict(panel=key)


def invalid():
    yield from previous.invalid()
    for name, choices in (
        ("missing", [None, True, 0, [], {}, "", "NAN", "blank", "null", "1", " empty"]),
        ("row_key", [False, None, 0, {}, [], "unknown", "", " ", "unit", "panel", "missing_code"]),
    ):
        for i, value in enumerate(choices):
            yield f"{name}_{i}", identified(), {name: value}
    opts = dict(row_key="sample_id")
    yield "ids_hidden", identified(), dict(opts, include_labels=False)
    for i, v in enumerate(("001", "", "  ", None, 2, False, "x\0", [], {})):
        f = identified()
        f["info"]["sample_id"][2] = v
        yield f"invalid_id_{i}", f, opts
    for i, key in enumerate(("x", "y", " name", "name ", "\ufeffname")):
        f = identified()
        f["info"][key] = f["info"].pop("sample_id")
        f["axis_info"]["sample"][0] = key
        yield f"bad_header_{i}", f, dict(row_key=key)
    for i, codec in enumerate(([], {"sample": []}, {"sample": {"sample_id": {"a": 1}}})):
        f = identified()
        f["info"]["encoders"] = codec
        yield f"bad_encoder_{i}", f, opts


def reference(form, params):
    names = form["dims"]
    rows, cols = (sorted(form["labels"][d], key=form["labels"][d].get) for d in names)
    labels = params.get("include_labels", True)
    field = params.get("row_key")
    marker = "" if params.get("missing") == "empty" else "nan"
    annotations = {key: [v for v in values if v != field] for key, values in form["axis_info"].items()}
    if field:
        rows = form["info"][field]
        if not annotations[names[0]]:
            annotations.pop(names[0])
    body = [[str(v) if v is not None else marker for v in row] for row in form["data"]]
    literal = [[field or names[0], *cols]] if labels else []
    literal.extend(([row] if labels else []) + values for row, values in zip(rows, body, strict=True))
    tab = params.get("format", "").lower() in ("tsv", ".tsv")
    sep = "\t" if tab else ","

    def record(values):
        if values == [""]:
            return '""'
        return sep.join('"' + v.replace('"', '""') + '"' if any(c in v for c in (sep, '"', "\r", "\n"))
                        else v for v in values)

    text = "".join(record(values) + "\r\n" for values in literal)
    log = dict(rows=len(rows), columns=len(cols), format="tsv" if tab else "csv", missing_token=marker,
               missing=sum(v is None for row in form["data"] for v in row), labels_included=labels,
               omitted_info=sorted(k for k in form["info"] if k != field), omitted_axis_info=annotations,
               omitted_dimensions=list(names) if field or not labels else names[1:])
    if field:
        log.update(row_key=field, omitted_labels=[names[0]])
    return dict(text=text, summary=log), literal


def readback(pd, path, outputs, form, params):
    raw = outputs["text"].encode("utf-8")
    path.write_bytes(raw)
    expected, records = reference(form, params)
    assert validation.canonical(outputs) == validation.canonical(expected)
    label = int(params.get("include_labels", True))
    table = pd.read_csv(path, encoding="utf-8", engine="c", header=None, dtype=str,
                        sep="\t" if expected["summary"]["format"] == "tsv" else ",",
                        skip_blank_lines=False, na_filter=False, keep_default_na=False)
    cells = table.values.tolist()
    assert records == cells
    for source, observed in zip(form["data"], cells[label:], strict=True):
        for value, spelling in zip(source, observed[label:], strict=True):
            if value is None:
                assert spelling == expected["summary"]["missing_token"]
            elif type(value) is int:
                assert int(spelling) == value
            else:
                assert math.isfinite(value) and float(spelling).hex() == value.hex()
    assert raw == path.read_bytes()
    return dict(sha256=sha256(raw).hexdigest(), bytes=len(raw), fields=cells)


def implementation():
    scope = {}
    exec(compile(library.source(), library.NAME, "exec"), scope)
    return scope["run"]


def test_tabular_literal_readback(tmp_path):
    pd = pytest.importorskip("pandas")
    run = implementation()
    seen = set()
    for name, form, opts, _ in cases():
        assert name not in seen
        seen.add(name)
        before = deepcopy([form, opts])
        interpreter._validate_form(form)
        out = run({"form": form}, opts)
        assert before == [form, opts]
        readback(pd, tmp_path / name, out, form, opts)
    assert len(seen) == 192


def test_prior_outputs_are_preserved():
    current, old = implementation(), previous.implementation()
    count = 0
    for _, f, o, _ in previous.cases():
        assert current({"form": f}, o) == old({"form": f}, o)
        count += 1
    assert count == 76


def test_reject_ambiguous_or_malformed_rows():
    run = implementation()
    seen = set()
    for key, f, opts in invalid():
        assert key not in seen
        seen.add(key)
        with pytest.raises(ValueError):
            run({"form": f}, opts)
    assert len(seen) == 72
    for v in (float("inf"), -float("inf"), float("nan")):
        f = identified()
        f["data"][0][0] = v
        with pytest.raises(ValueError):
            run({"form": f}, dict(missing="empty"))


def test_paired_tabular_wheels(tmp_path):
    old = prior.build(tmp_path)
    new = library.build(tmp_path)
    assert old != new and old.exists()
    assert sha256(old.read_bytes()).hexdigest() == "cc3dfed538bb480b243b4b5db8d105f9541b5be4547c0eed897e411ba8e70ca0"
    assert library.KEY == ("operonsi-tabular", "1.1.0", "tabular.export_results")
    for lib, wheel in ((prior, old), (library, new)):
        (meta, files), = operators(wheel)
        assert meta == lib.metadata() and files["operator.py"] == lib.source()
        validation.check_files(lib.KEY, (meta, lib.source().decode()), files)
    rows = json.loads(files["validation.json"])["cases"]
    assert len(rows) == 192
    for row, (k, f, opts, origin) in zip(rows, cases(), strict=True):
        assert row["input"]["case"] == k and row["input"]["form"] == f
        assert row["input"]["origin"] == origin and row["parameters"] == opts
        assert row["expected"] == row["observed"] == reference(f, opts)[0]
        assert row["conclusion"] == "pass" and row["deviation"] == row["tolerance"] == 0
