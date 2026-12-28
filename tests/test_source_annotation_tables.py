"""Historical annotation tables only, separate from validation under docs/protocol/operator.md."""

from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_axis_projection import _compare, _labels, _mapping
from test_source_file_measurements import _sha, _source
from test_source_regression_diagnostics import isolated_runtime
from test_source_table_combinations import _dump


IDS = ["001", "1", "甲", "1 ", "É", "E\u0301"]
ORDINARY = ["base", "transposed", "reverse_map", "reverse_rows", "integer", "missing", "unicode"]
CASES = {
    "attach_info": ["partial", "disjoint", "single", "text_codes", "exact_codes", "categories",
                    "replace", "source_transposed", "source_other_axis", "source_encoder", "multiple"],
    "explode": ["keep", "empty_keep", "separators", "multi_char", "numeric_ids", "large_codes",
                "repeated", "spaces", "empty_slot", "one", "encoded_field", "encoded_only", "label_encoder",
                "encoded_and_other", "collision", "literal_hash"],
}
REJECT = {
    "attach_info": {"wrong_axis": "not present", "no_field": "not in source.info",
                    "unbound": "not declared parallel", "mixed_axes": "different source dims",
                    "short": "has length", "conflict": "already belongs to", "empty": "different source dims"},
    "explode": {"wrong_axis": "not present", "unbound": "not declared parallel", "short": "has length",
                "empty": "zero output positions", "no_axis": "'dim' is required", "no_field": "'field' is required"},
}
METHODS = {"attach_info": "pandas.Series.reindex on exact labels and pandas.factorize in matched order",
           "explode": "pandas.Series.str.split with regex=False, Series.explode and DataFrame.iloc"}
PROBES = [(name, axis, case) for name in CASES for axis in ("sample", "feature")
          for case in [*ORDINARY, *CASES[name], *REJECT[name]]]


def _target(axis, case):
    other = "feature" if axis == "sample" else "sample"
    ids = IDS.copy()
    data = np.arange(12, dtype=np.int64).reshape((6, 2))
    if case == "integer":
        data += 2**53
    if case == "missing":
        data = data.astype(float)
        data[0, 0] = data[4, 1] = np.nan
    if case == "reverse_rows":
        ids.reverse()
        data = data[::-1].copy()
    dims = [axis, other]
    if case == "transposed":
        data = data.T.copy()
        dims.reverse()
    labels = {axis: _mapping(ids, case == "reverse_map"), other: _mapping(["left", "right"])}
    info = dict(missing_code=np.nan, representation="measured", source_id=ids, unit=["km", "min"],
                encoders={other: {"unit": {"km": 0, "min": 1}}})
    return Form(data, dims, labels, info, {axis: ["source_id"], other: ["unit"]})


def _attach_case(axis, case):
    f = _target(axis, case)
    other = next(k for k in f.dims if k != axis)
    key = "键,值" if case == "unicode" else "code"
    source_dim = "record" if case == "source_other_axis" else axis
    ids = IDS[3:] + IDS[:3]
    if case in ("partial", "single"):
        ids = ids[:1 if case == "single" else 4]
    if case == "disjoint":
        ids = ["missing", "elsewhere"]
    cells = {
        "text_codes": ["001", "1", "0002", "02", "-0", "000"],
        "exact_codes": [2**53 + i for i in range(6)],
        "categories": ["north", "north", None, "east", "south", "east"],
        "source_encoder": [1, 0, 1, 0, 0, 1],
        "unicode": ["É", "E\u0301", "１", "1", "甲", "甲 "],
    }.get(case, ["north", "east", "west", "东", "west", "south"])
    info = {key: cells[:len(ids)], "batch": list(range(len(ids))), "origin": ["a", "b"], "missing_code": np.nan}
    axes = {source_dim: [key, "batch"], "field": ["origin"]}
    if case == "source_encoder":
        info["encoders"] = {source_dim: {key: {"east": 0, "west": 1}}}
    if case == "unbound":
        axes[source_dim].remove(key)
    if case in ("conflict", "replace"):
        bound = other if case == "conflict" else axis
        f.axis_info[bound].append(key)
        f.info[key] = ["old"] * len(f.labels[bound])
        f.info["encoders"].setdefault(bound, {})[key] = {"old": 0}
    labels = {source_dim: _mapping(ids, case == "reverse_map"), "field": _mapping(["a", "b"])}
    g = Form(np.arange(len(ids) * 2).reshape(-1, 2), [source_dim, "field"], labels, info, axes)
    if case == "source_transposed":
        g.dims.reverse()
        g.data = g.data.T.copy()
    fields = {"no_field": ["absent"], "mixed_axes": [key, "origin"], "multiple": ["batch", key],
              "empty": []}.get(case, [key])
    return [f, g], dict(fields=fields, target_dim="absent" if case == "wrong_axis" else axis)


def _attach(inputs, params):
    f, src = inputs
    dim, fields = params["target_dim"], params["fields"]
    source = next(k for k, names in src.axis_info.items() if fields[0] in names)
    ids = pd.Index(_labels(f, dim))
    original = pd.Index(_labels(src, source))
    out = _dump(f)
    props, axes = out["info"], out["axis_info"]
    created = []
    for key in fields:
        sequence = pd.Series(src.info[key], index=original, dtype=object).reindex(ids)
        aligned = sequence.where(sequence.notna(), None).tolist()
        props[key] = aligned
        codes = props["encoders"].setdefault(dim, {})
        codes.pop(key, None)
        src_codes = src.info.get("encoders", {}).get(source, {})
        if key in src_codes:
            codes[key] = deepcopy(src_codes[key])
        elif any(v is not None and not str(v).isdecimal() and v != "-0" for v in aligned):
            _, levels = pd.factorize(sequence.fillna("__missing__"), sort=False)
            codes[key] = _mapping(levels)
            created.append(key)
        if not codes:
            del props["encoders"][dim]
    axes[dim] = sorted(set(axes[dim]) | set(fields))
    hits = len(original.intersection(ids))
    log = dict(fields=fields, target_dim=dim, source_dim=source, target_shape=list(f.data.shape),
               n_target_labels=len(ids), n_matched=hits, n_unmatched=len(ids) - hits, encoded_fields=created)
    return dict(form=out, log=log, metadata={})


def _explode_case(axis, case):
    f = _target(axis, case)
    key = "项,目" if case == "unicode" else "items"
    sep = {"multi_char": "||", "unicode": "、", "separators": "."}.get(case, ";")
    cells = {
        "empty": [None] * 6, "empty_keep": ["", None, ";", "  ", ";;", " ;  "],
        "multi_char": ["a||b", "c|d", "01", "1", "q||r", "x"],
        "unicode": ["é、e\u0301", "汉、漢", "１、1", "", "区、地", "ß"],
        "numeric_ids": ["01;1", "001", "000", "1.00", "-0", "0"],
        "large_codes": [2**53 + i for i in range(6)],
        "repeated": ["x;x", "y;x", "y", None, "x", "y"],
        "spaces": [" a ;  b ", "\tc", "d\n", " ", " e f ", "; "],
        "empty_slot": [None, "1", "a;b", "0", "", "ok"],
        "one": ["single", "", "", "", "", None],
        "collision": ["A#2;A;A", "Q", "", "T", "Z", None],
        "literal_hash": ["A#1;B", "C#empty", "", None, "1#", "#"],
    }.get(case, ["a" + sep + "b", "c", "", None, "d", "e" + sep + "f"])
    f.info[key] = cells
    f.axis_info[axis].append(key)
    codes = f.info["encoders"]
    if case in ("encoded_field", "encoded_only", "encoded_and_other"):
        if case == "encoded_only":
            codes.clear()
        codes[axis] = {key: _mapping([v for v in cells if v is not None])}
        if case == "encoded_and_other":
            codes[axis]["source_id"] = _mapping(IDS)
    if case == "label_encoder":
        codes[axis] = {"001": {"a": 0, "b": 1}}
    if case == "unbound":
        f.axis_info[axis].remove(key)
    dim = {"wrong_axis": "absent", "no_axis": ""}.get(case, axis)
    return [f], dict(dim=dim, field="" if case == "no_field" else key, sep=sep,
                     keep_empty=case in ("keep", "empty_keep", "empty_slot"))


def _explode(inputs, params):
    f, = inputs
    dim, field, sep = (params[k] for k in ("dim", "field", "sep"))
    raw = pd.Series(f.info[field], dtype=object).astype("string")
    split = raw.str.split(sep, regex=False).explode().str.strip()
    split = split[split.notna() & split.ne("")]
    if params["keep_empty"]:
        absent = raw.index.difference(split.index)
        placeholders = pd.Series([f"{i}#empty" for i in absent], index=absent, dtype=object)
        split = pd.concat([split, placeholders]).sort_index(kind="stable")
    positions = split.index.tolist()
    names = []
    for j, value in enumerate(split):
        label = value
        while label in names:
            label += f"#{j}"
        names.append(label)
    values = pd.DataFrame(f.data)
    taken = values.iloc[positions, :] if dim == f.dims[0] else values.iloc[:, positions]
    out = _dump(f)
    out["data"] = taken.astype(object).where(taken.notna(), None).to_numpy().tolist()
    out["labels"][dim] = _mapping(names)
    axes, props = out["axis_info"], out["info"]
    axes[dim].remove(field)
    del props[field]
    for k in axes[dim]:
        props[k] = pd.Series(props[k], dtype=object).iloc[positions].tolist()
    if not axes[dim]:
        del axes[dim]
    if dim in props["encoders"]:
        valid = set(axes.get(dim, []))
        retained = {k: v for k, v in props["encoders"].pop(dim).items() if k in valid}
        if retained:
            props["encoders"][dim] = retained
    if not props["encoders"]:
        del props["encoders"]
    info = dict(dim=dim, field=field, n_before=len(raw), n_after=len(split))
    expansion = [dict(source=i, label=v) for i, v in split.items()]
    log = dict(info, sep=sep, keep_empty=params["keep_empty"], expansion=expansion)
    return dict(form=out, log=log, metadata=info)


def _observed(form):
    out = _dump(form)
    for fields in out["info"].get("encoders", {}).values():
        for key, encoder in list(fields.items()):
            if not isinstance(encoder, dict):
                assert encoder.inverse == {i: v for v, i in encoder.mapping.items()}
                fields[key] = encoder.mapping
    return out


@pytest.mark.parametrize("name,axis,case", PROBES)
def test_annotation_tables(name, axis, case, isolated_runtime, record_property):
    step, proof = _source(name)
    step.name = name
    fixture, reference = (_attach_case, _attach) if name == "attach_info" else (_explode_case, _explode)
    inputs, params = fixture(axis, case)
    params["output"] = "checked"
    before = [_dump(f) for f in inputs]
    order = [{k: list(v) for k, v in f.labels.items()} for f in inputs]
    if case == "short":
        field = params["fields"][0] if name == "attach_info" else params["field"]
        original = inputs[-1].info[field].pop()
        before[-1]["info"][field].pop()
    ctx = _Context(**deepcopy(params))
    invalid = REJECT[name].get(case)
    if invalid:
        with pytest.raises(StepError) as exc:
            step.run(ctx, inputs)
        assert invalid in str(exc.value) and not ctx and not ctx.metadata
        expected = dict(reject=invalid)
        actual = dict(exception=type(exc.value).__name__, reason=str(exc.value))
        checked = deepcopy(inputs)
        if case == "short":
            checked[-1].info[field].append(original)
        restored = [_dump(f) for f in checked]
        if case == "short":
            restored[-1]["info"][field].pop()
        assert restored == before
        state, errors = "rejected", []
    else:
        expected = dict(reference(inputs, params), inputs_after=before)
        try:
            step.run(ctx, inputs)
        except ValidationError as exc:
            assert not ctx and not ctx.metadata
            actual = dict(exception=type(exc).__name__, reason=str(exc))
        else:
            assert list(ctx) == ["checked"]
            actual = dict(form=_observed(ctx["checked"]), log=step.export(ctx),
                          metadata=ctx.metadata.get(name, {}).get("checked", {}))
            assert ctx.metadata == ({name: {"checked": actual["metadata"]}} if name == "explode" else {})
        actual["inputs_after"] = [_dump(f) for f in inputs]
        errors = list(_compare(expected, actual))
        state = "discrepancy" if errors else "pass"
    assert ctx.step_params == params and order == [{k: list(v) for k, v in f.labels.items()} for f in inputs]
    helpers = ["src/core/forms/form.py", "tests/test_source_table_combinations.py", "tests/test_source_axis_projection.py",
               "tests/test_source_file_measurements.py", "tests/test_source_regression_diagnostics.py",
               "tests/test_seed_observation_statistics.py", "library/seed/src/reader/readers/_labels.py",
               "library/seed/src/reader/readers/_encoder.py"]
    proof.update(mode=axis, case=case, parameters=params, inputs=before, label_iteration=order,
                 input_dtypes=[str(f.data.dtype) for f in inputs], versions=dict(numpy=np.__version__, pandas=pd.__version__),
                 environment=isolated_runtime, test_sha256=_sha(Path(__file__)),
                 helpers={k: _sha(SEED.parents[1] / k) for k in helpers}, reference=METHODS[name],
                 provenance="Synthetic labeled matrices with exact text IDs, codes, delimiters and empty positions.",
                 tolerance=0, metric="Exact positions, values, metadata, input preservation and logs. "
                 "Retain mappings for aligned codes, drop obsolete label mappings, keep expanded labels distinct.",
                 limitations="Historical 2D source comparisons only. No registration, production run, "
                 "higher ranks, arbitrary encoder formats or acceptance.",
                 expected=expected, observed=actual, errors=errors, deviation=len(errors), conclusion=state)
    record_property("source_annotation", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
    # Keep the reference verdict separate from reproducing a specific archived defect.
    if case in ("collision", "label_encoder"):
        message = "has unlabeled positions" if case == "collision" else "column '001'"
        assert state == "discrepancy" and actual["exception"] == "ValidationError"
        assert message in actual["reason"] and actual["inputs_after"] == before
    elif case in ("source_encoder", "encoded_field", "encoded_only", "encoded_and_other"):
        archived = deepcopy(expected)
        if name == "attach_info":
            del archived["form"]["info"]["encoders"][axis]
        else:
            codes = archived["inputs_after"][0]["info"]["encoders"]
            del codes[axis][params["field"]]
            if not codes[axis]:
                del codes[axis]
        assert state == "discrepancy" and len(errors) == 1 and actual == archived
    else:
        assert state == ("rejected" if invalid else "pass") and not errors
