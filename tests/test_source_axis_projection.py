"""Independent positional and labeled controls for historical Forms, per docs/protocol/operator.md."""

from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from field_observations import ID, MASS, observations
from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _snapshot, _source
from test_source_regression_diagnostics import isolated_runtime


IDS = ["001", "1", "东,区", "q\t4", "É", "末"]
OTHER = ["左", "01", "1"]
METHODS = {
    "select": "DataFrame.loc",
    "drop": "DataFrame.drop",
    "rename_dim": "DataFrame.rename_axis",
    "order_axis": "Series.sort_values with exact integer keys and missing values last",
    "filter_by": "DataFrame.reindex by ID followed by Series.ge and Series.le",
}
SPECIAL = {
    "select": ["singleton", "reverse"],
    "drop": ["singleton", "repeat"],
    "rename_dim": ["unicode"],
    "order_axis": ["descending", "integer_order", "integer_log"],
    "filter_by": ["single_min", "single_max", "partial", "metrics_transposed", "integer_boundary"],
}
INVALID = {
    "select": {"empty": "non-empty list", "absent": "labels not found", "repeat": "indices must be unique"},
    "drop": {"all": "zero positions", "absent": "not found"},
    "rename_dim": {"collision": "already exists", "blank": "non-empty string"},
    "order_axis": {"unbound": "not declared parallel", "missing": "no finite values", "short": "has shape"},
    "filter_by": {"unbound": "not in metrics", "no_common": "share no labels", "none": "every position",
                  "no_bounds": "at least one", "empty": "non-empty list", "missing_axis": "not in metrics form"},
}
CASES = [(method, axis, case) for method in METHODS for axis in ("sample", "feature")
         for case in ["base", "transposed", "reverse_map", "reversed", "wrong_axis",
                      *SPECIAL[method], *INVALID[method]]]


CASES.extend((n, "sample", c) for n in METHODS for c in ("palmer", "palmer_transposed"))


def _public_axis(name, case):
    _, table, fields, _, details = observations("penguins")
    ids = table[ID].tolist()
    order = [None if pd.isna(v) else float(v) for v in table[MASS]]
    info = dict(missing_code=np.nan, representation="measured", order=order,
                location=table["Island"].tolist(), units=list(details["source"]["units"].values()),
                encoders={"sample": {"location": _mapping(table["Island"].unique())}})
    data = table[fields].to_numpy()
    transposed = case.endswith("transposed")
    form = Form(data.T if transposed else data, ["feature", "sample"] if transposed else ["sample", "feature"],
                dict(sample=_mapping(ids, True), feature=_mapping(fields, True)), info,
                {"sample": ["location", "order"], "feature": ["units"]})
    forms = [form]
    params = dict(dim="sample")
    if name in ("drop", "select"):
        params["labels"] = ids[::-11]
    elif name == "order_axis":
        params.update(descending=transposed, by="order")
    elif name == "rename_dim":
        params = {"from": "sample", "to": "record"}
    else:
        params.update(rules=[dict(field=MASS, min=3800, max=5000)])
        forms.append(Form(table[[MASS]].to_numpy()[::-1], ["sample", "statistic"],
                          dict(sample=_mapping(ids[::-1]), statistic={MASS: 0}), dict(missing_code=np.nan)))
    return forms, params, dict(details["source"], key=details["key"], order_by=MASS)


def _mapping(ids, reverse=False):
    items = list(zip(ids, range(len(ids)), strict=True))
    return dict(reversed(items) if reverse else items)


def _fixture(name, axis, case):
    other = "feature" if axis == "sample" else "sample"
    ids = IDS[::-1] if case == "reversed" else IDS
    data = np.array([[4, np.nan, 0], [9, 0, 3], [1, 7, 5], [6, 8, np.nan], [0, 2, 5], [-1, 10, 3]], dtype=float)
    order = [3, 0, 5, -1, 2, None]
    if case == "integer_order":
        order = [2**53 + 1, 2**53, 0, 1, 4, 5]
    if case == "integer_log":
        order = [2**53 + 1, 0, 1, 4, 5, 12]
    if case == "missing":
        order = [None] * len(ids)
    info = dict(missing_code=np.nan, representation="measured", units=["a", "b", "c"], order=order,
                source_id=IDS.copy(), batch=["01", "1", "", "甲", "NA", "乙"],
                encoders={axis: {"001": {"a": 1}, "batch": {"01": 1, "1": 2}}, other: {"左": {"b": 0}}})
    if case == "reversed":
        data = data[::-1].copy()
        for key in ("order", "source_id", "batch"):
            info[key].reverse()
    dims = [axis, other]
    if case == "transposed":
        dims.reverse()
        data = data.T.copy()
    form = Form(data=data, dims=dims, labels={axis: _mapping(ids, case == "reverse_map"), other: _mapping(OTHER)},
                axis_info={axis: ["source_id", "batch", "order"], other: ["units"]}, info=info)
    inputs = [form]
    target = "unknown" if case == "wrong_axis" else axis
    if name in ("select", "drop"):
        labels = {"singleton": ["001"], "reverse": IDS[::-1], "repeat": ["1", "1"],
                  "all": IDS, "empty": [], "absent": ["001", "not_here"]}.get(case, ["末", "1", "q\t4"])
        params = dict(dim=target, labels=labels)
    elif name == "rename_dim":
        params = {"from": target, "to": {"unicode": "观测", "blank": "", "collision": other}.get(case, "object")}
    elif name == "order_axis":
        params = dict(dim=target, by="units" if case == "unbound" else "order", descending=case == "descending")
    else:
        fields, obs = ["quality", "cost"], IDS[2:] + IDS[:2]
        metrics = np.array([[2, 0], [3, 1], [np.nan, 2], [5, 3], [1, 0], [2, 1]])
        rules = [dict(field="quality", min=2, max=5), dict(field="cost", max=1)]
        if case == "integer_boundary":
            metrics = np.array([[2**53 + 1, 0], [2**53, 1], [3, 0], [7, 0], [1, 0], [8, 1]], dtype=np.int64)
            rules = [dict(field="quality", max=2**53)]
        if case == "partial":
            obs = obs[:-1] + ["extra"]
        if case == "no_common":
            obs = [v + "_other" for v in obs]
        if case == "single_min":
            rules = [dict(field="quality", min=3)]
        if case == "single_max":
            rules = [dict(field="quality", max=2)]
        if case == "none":
            rules = [dict(field="quality", min=100)]
        if case == "unbound":
            rules = [dict(field="unknown", max=1)]
        if case == "no_bounds":
            rules = [dict(field="quality")]
        if case == "empty":
            rules = []
        params = dict(dim=target, rules=rules)
        shared = "other" if case == "missing_axis" else axis
        dims = [shared, "statistic"]
        if case == "metrics_transposed":
            dims.reverse()
            metrics = metrics.T.copy()
        inputs.append(Form(data=metrics, dims=dims, labels={shared: _mapping(obs, True), "statistic": _mapping(fields)},
                           axis_info={}, info=dict(missing_code=np.nan)))
    return inputs, params


def _labels(form, dim):
    return sorted(form.labels[dim], key=form.labels[dim].get)


def _frame(form):
    rows, cols = form.dims
    return pd.DataFrame(form.data.copy(), index=pd.Index(_labels(form, rows), name=rows),
                        columns=pd.Index(_labels(form, cols), name=cols))


def _filter(frame, metric, rules):
    scores = metric.reindex(frame.index[frame.index.isin(metric.index)])
    keep = pd.Series(True, index=scores.index)
    reasons = {}
    for rule in rules:
        key = rule["field"]
        values = scores[key]
        for bound, op, relation in (("min", values.ge, "<"), ("max", values.le, ">")):
            if bound not in rule:
                continue
            meets = values.notna() & op(rule[bound])
            for label, value in values[keep & ~meets].items():
                reasons[label] = (f"{key} is missing" if pd.isna(value)
                                  else f"{key}={value:.4g} {relation} {bound} {float(rule[bound])}")
            keep &= meets
    kept, dropped = list(scores.index[keep]), list(scores.index[~keep])
    log = dict(dim=frame.index.name, stat_dim="statistic", rules=rules, n_common=len(scores),
               n_before=len(frame), n_after=len(kept), n_removed=len(frame)-len(kept),
               kept_labels=kept, dropped_labels=dropped, dropped_with_reason=reasons)
    return frame.loc[kept], log


def _reference(name, inputs, axis, params):
    form = inputs[0]
    frame = _frame(form)
    transposed = form.dims[0] != axis
    if transposed:
        frame = frame.T
    labels = list(frame.index)
    if name == "order_axis":
        scores = pd.Series(form.info["order"], index=frame.index, dtype=object)
        ordered = scores.sort_values(ascending=not params["descending"], na_position="last", kind="stable")
        frame = frame.reindex(ordered.index)
        log = dict(**params, n_positions=len(scores), n_missing=int(scores.isna().sum()),
                   order=[dict(position=i, label=key, value=value) for i, (key, value) in enumerate(ordered.items())])
    elif name == "filter_by":
        metric = _frame(inputs[1])
        frame, log = _filter(frame, metric if metric.index.name == axis else metric.T, params["rules"])
    elif name == "rename_dim":
        frame = frame.rename_axis(params["to"])
        log = dict(**params, input_dims=form.dims, output_dims=[params["to"] if d == axis else d for d in form.dims])
    else:
        selecting = name == "select"
        frame = frame.loc[params["labels"]] if selecting else frame.drop(index=params["labels"])
        log = dict(dim=axis, n_before=len(labels), n_after=len(frame))
        log["selected_labels" if selecting else "dropped_labels"] = params["labels"]
    kept = list(frame.index)
    if transposed:
        frame = frame.T
    dims = [frame.index.name, frame.columns.name]
    axes = {params.get("to", axis) if d == axis else d: v for d, v in form.axis_info.items()}
    info = deepcopy(form.info)
    info["missing_code"] = None
    for key in form.axis_info[axis]:
        lookup = dict(zip(labels, info[key], strict=True))
        info[key] = [lookup[k] for k in kept]
    fields = info["encoders"].pop(axis)
    info["encoders"][params.get("to", axis)] = {k: v for k, v in fields.items() if k in kept or k in form.axis_info[axis]}
    data = frame.astype(object).where(frame.notna(), None).values.tolist()
    return dict(form=dict(dims=dims, data=data, labels={dims[0]: _mapping(frame.index), dims[1]: _mapping(frame.columns)},
                          info=info, axis_info=axes), log=log)


def _compare(a, b, path=()):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(a.keys() | b.keys()):
            if k in a and k in b:
                yield from _compare(a[k], b[k], (*path, k))
            else:
                yield dict(path=[*path, k], expected=a.get(k), observed=b.get(k), missing_key=True)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            yield dict(path=[*path, "length"], expected=len(a), observed=len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            yield from _compare(x, y, (*path, i))
    elif a != b:
        row = dict(path=list(path), expected=a, observed=b)
        if type(a) in (int, float) and type(b) in (int, float):
            diff = abs(a-int(b)) if type(a) is int and type(b) is float and b.is_integer() else abs(a-b)
            row.update(absolute=diff, relative=diff / abs(a) if a else None)
        yield row


@pytest.mark.parametrize("name,axis,case", CASES)
def test_axis_projection(name, axis, case, isolated_runtime, record_property):
    step, proof = _source(name)
    step.name = name
    provenance = "Synthetic labeled matrices with distinct text IDs and both axis orientations."
    if case.startswith("palmer"):
        inputs, params, provenance = _public_axis(name, case)
    else:
        inputs, params = _fixture(name, axis, case)
    before = deepcopy([_snapshot(f) for f in inputs])
    iteration = [{k: list(v) for k, v in f.labels.items()} for f in inputs]
    # A malformed parallel field is tested at the source call boundary.
    if case == "short":
        inputs[0].info["order"].pop()
        before[0]["info"]["order"].pop()
    ctx = _Context(**deepcopy(params))
    invalid = INVALID[name].get(case)
    if case == "wrong_axis":
        invalid = "not present" if name in {"rename_dim", "order_axis"} else "not in"
    errors = []
    if invalid:
        with pytest.raises((StepError, ValidationError)) as exc:
            step.run(ctx, inputs)
        assert invalid in str(exc.value) and not ctx and not ctx.metadata
        expected = dict(reject=invalid)
        actual = dict(exception=type(exc.value).__name__, reason=str(exc.value))
        state = "rejected"
    else:
        expected = _reference(name, inputs, axis, params)
        step.run(ctx, inputs)
        assert list(ctx) == [name]
        actual = dict(form=_snapshot(ctx[name]), log=step.export(ctx))
        errors = list(_compare(expected, actual))
        state = "discrepancy" if errors else "pass"
    if case == "short":
        assert inputs[0].info["order"] == before[0]["info"]["order"]
        restored = deepcopy(inputs[0])
        restored.info["order"].append(None)
        valid = deepcopy(before[0])
        valid["info"]["order"].append(None)
        assert _snapshot(restored) == valid
    else:
        assert [_snapshot(f) for f in inputs] == before
    assert iteration == [{k: list(v) for k, v in f.labels.items()} for f in inputs]
    assert ctx.step_params == params
    helpers = ["src/core/forms/form.py", "src/core/forms/metadata.py"]
    if name == "filter_by":
        helpers.extend("library/seed/src/task/step/steps/" + k for k in ("_axis_contracts.py", "_microbiome.py"))
    root = SEED.parents[1]
    proof.update(axis=axis, case=case, parameters=params, inputs=before, versions=dict(numpy=np.__version__, pandas=pd.__version__),
                 label_iteration=iteration, input_dtypes=[str(f.data.dtype) for f in inputs],
                 environment=isolated_runtime, test_sha256=_sha(Path(__file__)), helpers={k: _sha(root / k) for k in helpers},
                 reference="pandas." + METHODS[name] + " and annotation lookup by original position",
                 provenance=provenance,
                 tolerance=0, metric="Exact positions, cells, missingness, labels, annotations, encoder targets and log. "
                 "Filter survivors retain input position order independently of dictionary insertion order.",
                 limitations="Archived in-memory 2D Forms only. No external file paths, arbitrary rank or tie rule claims.",
                 expected=expected, observed=actual, errors=errors, deviation=len(errors), conclusion=state)
    record_property("source_axis", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
    assert state == ("rejected" if invalid else "pass"), errors
