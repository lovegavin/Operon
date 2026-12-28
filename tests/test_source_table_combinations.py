"""Source-only table combination comparisons under docs/protocol/operator.md."""

from contextlib import closing
from copy import deepcopy
import json
import math
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd
import pytest

from scripts.build_official_library import SEED
from src.core import Form, StepError
from test_seed_observation_statistics import _Context
from test_source_axis_projection import _compare, _frame, _mapping
from test_source_file_measurements import _sha, _source
from test_source_regression_diagnostics import isolated_runtime


SAMPLES = ["001", "1", "甲", "end"]
RIGHT = ["甲", "01", "001", "1"]
METHODS = {
    "join": "pandas.DataFrame.join, one-to-one left and inner joins in left position order",
    "concat": "pandas.concat, inner intersection in first-input position order",
    "pivot": "SQLite GROUP BY with original row numbers for first values and axis order",
}
REJECT = {
    "join": {"no_overlap": "no common row", "missing": "not found", "empty": "non-empty",
             "how": "how must be", "axis": "first dim", "collision": "already exists",
             "duplicate": "already exists", "other_axis": "metadata's first dim"},
    "concat": {"no_overlap": "no common labels", "one": "at least two", "axis": "identical dimensions",
               "collision": "duplicate label", "conflict": "conflicting info", "markers": "missing_code differs",
               "bad_key": "missing key label", "duplicate_key": "unique and nonmissing",
               "nonfinite_key": "unique and nonmissing", "empty_keys": "no common alignment keys",
               "key_encoding": "encodings differ", "rename": "merged key label already exists"},
    "pivot": {"axis": "index_name and columns_name must differ", "bad_method": "agg must be",
              "bad_value": "not in field", "absent": "not in field", "missing_index": "is required"},
}
VALID = {
    "join": ["base", "partial", "disjoint_left", "project", "prefix", "reverse_rows", "reverse_columns",
             "other_dim", "missing_code", "encoded", "row_encoder", "exact_integer"],
    "concat": ["base", "transposed", "reverse_map", "third", "reverse_inputs", "partial_annotations",
               "representation", "keys", "merged_key", "exact_integer", "exact_key"],
    "pivot": ["base", "unit_counts", "reverse_map", "reverse_rows", "rename", "zeros", "missing",
              "missing_code", "all_missing", "exact_integer", "exact_code"],
}
PROBES = [(name, case, mode) for name, cases in VALID.items()
          for mode in (["sum", "first", "count", "min", "max"] if name == "pivot" else
                       ["inner", "left"] if name == "join" else ["feature", "sample"])
          for case in cases + list(REJECT[name])
          if not (name == "join" and (case, mode) in {("no_overlap", "left"), ("disjoint_left", "inner")})
          and not (name == "pivot" and case in REJECT[name] and mode != "sum")]


def _dump(form):
    form.validate()
    data = form.data.astype(object)
    data[np.isnan(form.data)] = None
    properties = deepcopy(form.info)
    if math.isnan(properties["missing_code"]):
        properties["missing_code"] = None
    return dict(data=data.tolist(), dims=list(form.dims), labels=deepcopy(form.labels),
                info=properties, axis_info=deepcopy(form.axis_info))


def _expected(frame, dims, info, axes):
    data = frame.astype(object).where(frame.notna(), None).values.tolist()
    return dict(dims=dims, labels={dims[0]: _mapping(frame.index), dims[1]: _mapping(frame.columns)},
                data=data, info=info, axis_info=axes)


def _join_case(case, how):
    left = [[1, 2], [5, 6], [7, 8], [9, 10]]
    right = [[0, 3], [1, 9], [0, 7], [1, 11]]
    rows = RIGHT if case != "base" else SAMPLES[::-1]
    if case in ("no_overlap", "disjoint_left"):
        rows = ["r0", "r1", "r2", "r3"]
    columns = ["group", "z"]
    if case in ("collision", "prefix"):
        columns[1] = "x"
    field = "attribute" if case == "other_dim" else "feature"
    if case == "exact_integer":
        left[0] = [2**24, 2**24 + 1]
        right[0][1] = -(2**24 + 1)
    code = -999 if case == "missing_code" else np.nan
    if case in ("missing_code", "partial"):
        left[1][0] = right[0][1] = code
    info = dict(batch=["A", "B", "01", "1"], unit=["mm", "ms"], missing_code=code, representation="measured")
    if case == "row_encoder":
        info["encoders"] = {"sample": {"batch": {"A": 0, "B": 1, "01": 2, "1": 3}}}
    meta = dict(missing_code=code)
    if case in ("encoded", "row_encoder"):
        meta["encoders"] = {field: {"group": {"east": 0, "west": 1}}}
    base = Form(np.array(left), ["sample", "feature"],
                {"sample": _mapping(SAMPLES, case == "reverse_rows"), "feature": _mapping(["x", "y"])},
                info, {"sample": ["batch"], "feature": ["unit"]})
    other = Form(np.array(right), ["sample", field],
                 {"sample": _mapping(rows), field: _mapping(columns, case == "reverse_columns")}, meta, {})
    if case == "other_axis":
        other.dims.reverse()
        other.data = other.data.T.copy()
    params = dict(dim="feature" if case == "axis" else "sample", how="right" if case == "how" else how)
    if case in ("prefix", "encoded", "row_encoder"):
        params["prefix"] = "extra."
    selection = {"missing": ["absent"], "empty": [], "duplicate": ["group", "group"], "project": ["z", "group"]}
    if case in selection:
        params["columns"] = selection[case]
    return [base, other], params


def _join(inputs, params):
    base, other = inputs
    left, right = (_frame(f).replace(f.info["missing_code"], np.nan) for f in inputs)
    prefix = params.get("prefix", "")
    attach = right.loc[:, params.get("columns", list(right.columns))].add_prefix(prefix)
    out = left.join(attach, how=params["how"], sort=False, validate="one_to_one")
    ids = out.index
    missing = int((~ids.isin(right.index)).sum())
    batch = pd.Series(base.info["batch"], index=left.index)
    props = dict(batch=batch.loc[ids].tolist(), unit=base.info["unit"] + [None] * attach.shape[1],
                 missing_code=None, representation="joined")
    encoded = {prefix + k: v for k, v in other.info.get("encoders", {}).get(other.dims[1], {}).items()
               if prefix + k in attach}
    if encoded:
        props["encoders"] = dict(base.info.get("encoders", {}), feature=encoded)
    log = dict(dim="sample", how=params["how"], columns_attached=list(attach.columns), n_rows=len(ids),
               n_data_features=2, n_attached_features=attach.shape[1], n_output_features=out.shape[1],
               n_unmatched_rows=missing, encoder_features=list(encoded))
    metadata = dict(dim="sample", how=params["how"], n_rows=len(ids), n_attached=attach.shape[1],
                    n_unmatched=missing)
    return dict(form=_expected(out, base.dims, props, base.axis_info), log=log, metadata=metadata)


def _concat_case(case, axis):
    shared = "sample" if axis == "feature" else "feature"
    key_cases = {"keys", "merged_key", "exact_key", "bad_key", "duplicate_key", "nonfinite_key",
                 "empty_keys", "key_encoding", "rename"}
    key = case in key_cases
    rows = [SAMPLES, RIGHT]
    if case == "no_overlap":
        rows[1] = ["r0", "r1", "r2", "r3"]
    if case == "third":
        rows.append(["1", "end", "甲", "001"])
    if key:
        rows[1] = ["r0", "r1", "r2", "r3"]
    keys = [[3, 1, 2, 4], [2, 0, 3, 1], [1, 4, 2, 3]]
    if case == "exact_key":
        keys = [[2**24, 2**24 + 1, 2, 4], [2, 0, 2**24, 2**24 + 1]]
    if case == "duplicate_key":
        keys[1][0] = 0
    if case == "nonfinite_key":
        keys[1][0] = np.nan
    if case == "empty_keys":
        keys[1] = [8, 9, 10, 11]
    dims = [shared, axis]
    if case == "transposed":
        dims.reverse()
    inputs = []
    for j, ids in enumerate(rows):
        names = [f"key{j}", f"value{j}"]
        if j and case == "collision":
            names[0] = "key0"
        values = [[code, i + 10 * j] for i, code in enumerate(keys[j])]
        if j and case == "exact_integer":
            values[2][1] = 2**24 + 1
        if j and case == "base":
            values[0][1] = np.nan
        info = dict(group=[str(v) for v in keys[j]], units=["n", "min"], missing_code=np.nan,
                    representation="measured")
        if j and case == "representation":
            info["representation"] = "scaled"
        if j and case == "conflict":
            info["group"][0] = "changed"
        if j and case == "markers":
            info["missing_code"] = -999
        if case == "key_encoding":
            info["encoders"] = {axis: {names[0]: {"A": j}}}
        axes = {shared: ["group"], axis: ["units"]}
        if j and case == "partial_annotations":
            del axes[axis], info["units"]
        data = np.array(values)
        if dims[0] == axis:
            data = data.T.copy()
        labels = {shared: _mapping(ids, case == "reverse_map"), axis: _mapping(names, case == "reverse_map")}
        inputs.append(Form(data, dims.copy(), labels, info, axes))
    if case == "one":
        inputs.pop()
    if case == "reverse_inputs":
        inputs.reverse()
    params = dict(axis="unknown" if case == "axis" else axis, _input_names=["A", "B", "C"][:len(inputs)])
    if key:
        params["align"] = dict(dim=shared, key={"A": "key0", "B": "absent" if case == "bad_key" else "key1"})
        if case in ("merged_key", "exact_key", "rename"):
            params["label"] = "value0" if case == "rename" else "combined"
    return inputs, params


def _concat(inputs, params):
    axis = params["axis"]
    dims = inputs[0].dims
    other = next(d for d in dims if d != axis)
    tables, units = [], []
    for f in inputs:
        table = _frame(f)
        if dims[0] == axis:
            table = table.T
        u = f.info.get("units", [None] * table.shape[1])
        if "align" in params:
            table = table.set_index(table.columns[0], drop=False, verify_integrity=True)
            if "label" in params:
                if tables:
                    table = table.iloc[:, 1:]
                    u = u[1:]
                else:
                    table = table.rename(columns={table.columns[0]: params["label"]})
        units.extend(u)
        tables.append(table)
    ids = sorted(inputs[0].labels[other], key=inputs[0].labels[other].get)
    out = pd.concat(tables, axis=1, join="inner", sort=False, verify_integrity=True)
    group = pd.Series(inputs[0].info["group"], index=tables[0].index)
    props = dict(group=group.loc[out.index].tolist(), units=units, missing_code=None)
    if len({f.info["representation"] for f in inputs}) == 1:
        props["representation"] = "measured"
    if "align" in params:
        out.index = pd.Series(ids, index=tables[0].index).loc[out.index].tolist()
    if dims[0] == axis:
        out = out.T
    log = dict(axis=axis, n_inputs=len(inputs), input_names=params["_input_names"],
               input_shapes=[list(f.data.shape) for f in inputs], output_shape=list(out.shape),
               output_dims=dims, output_label_counts=dict(zip(dims, out.shape, strict=True)))
    return dict(form=_expected(out, dims, props, inputs[0].axis_info), log=log, metadata={})


def _pivot_case(case, agg):
    code = -999 if case == "missing_code" else np.nan
    values = [[8, 6, 3], [2, 6, -4], [8, 3, 0], [8, 6, 5], [7, 1, 2], [2, 6, 2], [7, 6, -3]]
    if case == "reverse_rows":
        values.reverse()
    if case == "zeros":
        for row in values:
            row[2] = 0
    if case in ("missing", "missing_code"):
        values[0][2] = values[5][2] = code
    if case == "all_missing":
        values[4][2] = np.nan
    if case == "exact_integer":
        values[4][2] = 2**24 + 1
    if case == "exact_code":
        for row in values:
            if row[0] != 7:
                row[0] = 2**53 + (row[0] == 2)
    arr = np.array(values, dtype=np.int64 if case == "exact_code" else None)
    rev = case == "reverse_map"
    labels = dict(pair=_mapping([f"id{i}" for i in range(len(values))], rev), field=_mapping(["r", "c", "v"], rev))
    form = Form(arr, ["pair", "field"], labels, dict(missing_code=code), {})
    params = dict(index_label="r", columns_label="c", agg=agg)
    if case != "unit_counts":
        params["values_label"] = "v"
    if case == "rename":
        params.update(index_name="样本", columns_name="kind")
    if case == "axis":
        params["index_name"] = "c"
    if case == "absent":
        params["columns_label"] = "other"
    if case == "bad_value":
        params["values_label"] = "other"
    if case == "bad_method":
        params["agg"] = "unknown"
    if case == "missing_index":
        del params["index_label"]
    return [form], params


def _pivot(inputs, params):
    form, = inputs
    agg = params["agg"]
    fields = form.labels["field"]
    row, col, value = params["index_label"], params["columns_label"], params.get("values_label")
    dims = [params.get("index_name", row), params.get("columns_name", col)]
    records = []
    for i, cells in enumerate(form.data.tolist()):
        v = cells[fields[value]] if value else 1
        missing = math.isnan(v) or v == form.info["missing_code"]
        records.append((i, int(cells[fields[row]]), int(cells[fields[col]]), None if missing else v))
    expr = {
        "count": "COUNT(*)", "sum": "COALESCE(SUM(v), 0)", "max": "MAX(v)", "min": "MIN(v)",
        "first": "(SELECT v FROM pairs b WHERE b.r=a.r AND b.c=a.c AND v IS NOT NULL ORDER BY pos LIMIT 1)",
    }[agg]
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE pairs (pos INTEGER PRIMARY KEY, r INTEGER, c INTEGER, v NUMERIC)")
        db.executemany("INSERT INTO pairs VALUES (?, ?, ?, ?)", records)
        rows = [v for v, in db.execute("SELECT r FROM pairs GROUP BY r ORDER BY MIN(pos)")]
        cols = [v for v, in db.execute("SELECT c FROM pairs GROUP BY c ORDER BY MIN(pos)")]
        query = f"SELECT r, c, {expr} FROM pairs a GROUP BY r, c"
        cells = {(r, c): v for r, c, v in db.execute(query)}
    data = [[cells.get((r, c), 0) for c in cols] for r in rows]
    labels = {dims[0]: _mapping(list(map(str, rows))), dims[1]: _mapping(list(map(str, cols)))}
    n, m = len(rows), len(cols)
    nonzero = sum(v is not None and v != 0 for line in data for v in line)
    result = dict(data=data, labels=labels, dims=dims, axis_info={}, info=dict(missing_code=None))
    log = dict(index_label=row, columns_label=col, values_label=value, index_name=dims[0], columns_name=dims[1],
               agg=agg, n_input_rows=len(records), n_index=n, n_columns=m, n_cells=n * m, n_nonzero=nonzero,
               sparsity=1.0 - nonzero / (n * m))
    metadata = dict(index_name=dims[0], columns_name=dims[1], shape=[n, m])
    return dict(form=result, log=log, metadata=metadata)


def _check_result(name, case, mode, state, expected, actual):
    if case in REJECT[name]:
        assert state == "rejected"
        return

    # Pin the measured failures separately from the independent comparison.
    historical = deepcopy(expected)
    form, log = historical["form"], historical["log"]
    if name == "join" and case == "reverse_rows":
        form["labels"]["sample"] = _mapping(list(form["labels"]["sample"])[::-1])
        form["data"].reverse()
        form["info"]["batch"].reverse()
    elif name == "join" and case == "reverse_columns":
        form["labels"]["feature"].update(z=2, group=3)
        for row in form["data"]:
            row[2], row[3] = row[3], row[2]
        log["columns_attached"].reverse()
    elif name == "join" and case == "row_encoder":
        del form["info"]["encoders"]["sample"]
    elif case in ("exact_integer", "exact_key") and mode != "count":
        for row in form["data"]:
            for i, value in enumerate(row):
                if value in (2**24 + 1, -(2**24 + 1)):
                    row[i] = math.copysign(2**24, value)
    elif name == "pivot" and case == "exact_code":
        assert form["labels"]["r"] == {str(2**53): 0, str(2**53 + 1): 1, "7": 2}
        form["labels"]["r"] = {str(2**53): 0, "7": 1}
        del form["data"][1]
        form["data"][0][0] = {"sum": 6, "count": 4, "min": -4, "max": 5, "first": 3}[mode]
        historical["metadata"]["shape"] = [2, 3]
        n = 4 if mode == "count" else 3
        log.update(n_index=2, n_cells=6, n_nonzero=n, sparsity=1 - n / 6)
    elif name == "pivot" and case == "missing_code" and mode in ("sum", "first", "min"):
        form["data"][0][0], form["data"][1][0] = {
            "sum": (-994, -1003), "first": (-999, -4), "min": (-999, -999),
        }[mode]
    elif name == "pivot" and case == "all_missing" and mode in ("first", "min", "max"):
        assert form["data"][2][2] is None and log["n_nonzero"] == 3
        log.update(n_nonzero=4, sparsity=1 - 4 / 9)
    else:
        assert state == "pass" and actual == expected
        return
    assert state == "discrepancy" and actual == historical


@pytest.mark.parametrize("name,case,mode", PROBES)
def test_table_combinations(name, case, mode, isolated_runtime, record_property):
    step, proof = _source(name)
    step.name = name
    fixture, reference = {"concat": (_concat_case, _concat), "join": (_join_case, _join),
                          "pivot": (_pivot_case, _pivot)}[name]
    inputs, params = fixture(case, mode)
    params["output"] = "checked"
    before = [_dump(f) for f in inputs]
    dtypes = [str(f.data.dtype) for f in inputs]
    iteration = [{k: list(v) for k, v in f.labels.items()} for f in inputs]
    ctx = _Context(**deepcopy(params))
    invalid = REJECT[name].get(case)
    errors = []
    if invalid:
        with pytest.raises(StepError) as exc:
            step.run(ctx, inputs)
        assert invalid in str(exc.value) and not ctx and not ctx.metadata
        expected = dict(reject=invalid)
        actual = dict(exception=type(exc.value).__name__, reason=str(exc.value))
        state = "rejected"
    else:
        expected = deepcopy(reference(inputs, params))
        step.run(ctx, inputs)
        assert list(ctx) == ["checked"]
        actual = dict(form=_dump(ctx["checked"]), log=step.export(ctx),
                      metadata=ctx.metadata.get(name, {}).get("checked", {}))
        assert ctx.metadata == ({name: {"checked": actual["metadata"]}} if name != "concat" else {})
        errors = list(_compare(expected, actual))
        state = "discrepancy" if errors else "pass"
    assert [_dump(f) for f in inputs] == before
    assert dtypes == [str(f.data.dtype) for f in inputs]
    assert iteration == [{k: list(v) for k, v in f.labels.items()} for f in inputs]
    assert ctx.step_params == params
    helpers = ["src/core/forms/form.py", "src/core/forms/metadata.py", "tests/test_source_axis_projection.py",
               "tests/test_source_file_measurements.py", "tests/test_source_regression_diagnostics.py",
               "tests/test_seed_observation_statistics.py"]
    if name == "join":
        helpers.append("library/seed/src/task/step/steps/_microbiome.py")
    root = SEED.parents[1]
    proof.update(mode=mode, case=case, parameters=params, inputs=before, input_dtypes=dtypes,
                 versions=dict(numpy=np.__version__, pandas=pd.__version__, sqlite=sqlite3.sqlite_version),
                 label_iteration=iteration, environment=isolated_runtime, test_sha256=_sha(Path(__file__)),
                 helpers={k: _sha(root / k) for k in helpers}, reference=METHODS[name],
                 provenance="Synthetic labeled matrices, integer values and codes, repeated pairs and missing cells.",
                 tolerance=0, metric="Exact positions, values, labels, annotations, encodings, metadata and logs. "
                 "Nulls do not count as nonzero. Count includes all pairs. First skips missing values.",
                 limitations="Historical in-memory 2D Forms only. No external files, higher ranks, arbitrary "
                 "encoders, memory limits or current operator identity tested.",
                 expected=expected, observed=actual, errors=errors, deviation=len(errors), conclusion=state)
    record_property("source_combination", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
    _check_result(name, case, mode, state, expected, actual)
