"""Exact join measurements and rejection checks under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_alignment_library as library
from scripts.check_form_info import check_writes


MODES = ("exact", "inner", "left")
ALL = ("complete", "prefix", "large", "transposed", "right_transposed", "left_transposed", "different_keys",
       "plain", "encoders", "shared", "wide_fields", "transformed", "counts", "matching", "unequal_representation")
PARTIAL = ("partial", "prefix_partial", "empty_annotation", "one_common")
CASES = [(case, mode) for case in ALL + PARTIAL + ("disjoint",) for mode in MODES
         if (case in ALL or mode != "exact") and (case != "disjoint" or mode == "left")]


def _positions(labels):
    return {k: i for i, k in reversed(list(enumerate(labels)))}


def fixture(case, how):
    a = ["001", "1", "甲", "id,4", "A ", "A"]
    b = [a[i] for i in (1, 3, 0, 5, 4, 2)]
    if case in PARTIAL:
        b[0], b[-1] = "absent", "01"
    if case == "one_common":
        b = ["A ", "new", "B"]
    if case == "disjoint":
        b = ["a", "b"]
    if case == "large":
        a[:2] = [str(2**53), str(2**53 + 1)]
        b[0], b[2] = a[1], a[0]
    params = dict(how=how, left_key="sid", right_key="rid" if case == "different_keys" else "sid")
    if case.startswith("prefix"):
        params["prefix"] = "R."
    inputs = {}
    for side, ids in (("left", a), ("right", b)):
        left = side == "left"
        n = len(ids)
        key = params[side + "_key"]
        names = ["measure", "数值"] if left else ["measure" if "prefix" in params else "value", "r,2"]
        rows = [[j + (0 if left else 10), j / 8 if j else None] for j in range(n)]
        if case == "large":
            rows[0][1], rows[1][1] = 2**53 + 1, 2**53
            rows[2] = [2**24 + 1, -(2**24 + 1)] if left else [-0.0, 2**80 + 5]
        dims = ["sample", "feature"]
        if case in ("transposed", side + "_transposed"):
            dims.reverse()
            rows = [list(v) for v in zip(*rows, strict=True)]
        labels = dict(sample=_positions([side + str(j) for j in range(n)]), feature=_positions(names))
        info = {"missing_code": None, key: ids, "unrelated": {"description": side}}
        axes = dict(sample=[key])
        if case != "plain":
            field = "batch" if left else "group"
            axes["sample"].append(field)
            info[field] = ["east" if j % 2 else "west" for j in range(n)]
            if case == "empty_annotation":
                info[field][1:3] = [None, ""]
            if case != "wide_fields" or left:
                axes["feature"] = ["unit"]
                info["unit"] = ["mm", "ms"] if left else ["s", "min"]
            if case == "shared":
                axes["sample"].append("cohort")
                info["cohort"] = ["a" if v == "001" else "b" for v in ids]
            if case == "encoders":
                info["encoders"] = {"sample": {field: {"east": 0, "west": 1}},
                                    "feature": {"unit": {"mm": 1, "ms": 2, "s": 3, "min": 4}}}
            if case == "counts":
                info["representation"] = "counts"
                rows = [[int(8 * v) if v is not None else None for v in row] for row in rows]
            if case == "transformed":
                info.update(representation="scaled", transform="min_max_scale")
            if case == "matching":
                info["representation"] = "measured"
            if case == "unequal_representation":
                info["representation"] = "measured" if left else "scaled"
        inputs[side] = dict(dims=dims, labels=labels, data=rows, info=info, axis_info=axes)
    return inputs, params


def _frame(form, key, *, annotations=False):
    import pandas as pd

    index = pd.Index(form["info"][key], dtype=object)
    if annotations:
        return pd.DataFrame({k: form["info"][k] for k in form["axis_info"]["sample"]}, index=index, dtype=object)
    names = form["labels"]["feature"]
    data = form["data"]
    if form["dims"][0] == "feature":
        data = list(zip(*data, strict=True))
    return pd.DataFrame(data, index=index, columns=sorted(names, key=names.get), dtype=object)


def _reference(inputs, params):
    import pandas as pd

    a, b = inputs["left"], inputs["right"]
    ka, kb = params["left_key"], params["right_key"]
    left, right = _frame(a, ka), _frame(b, kb).add_prefix(params.get("prefix", ""))
    how = params["how"]
    if how == "exact":
        assert left.index.symmetric_difference(right.index).empty
    frame = left.join(right, how="inner" if how == "inner" else "left", sort=False, validate="one_to_one")
    frame = frame.astype(object).where(frame.notna(), None)
    left_fields = _frame(a, ka, annotations=True)
    right_fields = _frame(b, kb, annotations=True).drop(columns=[kb])
    right_fields = right_fields.drop(columns=right_fields.columns.intersection(left_fields.columns))
    sample = pd.concat([left_fields.reindex(frame.index), right_fields.reindex(frame.index)], axis=1)
    sample = sample.astype(object).where(sample.notna(), None)
    info = dict(missing_code=None, **{k: sample[k].tolist() for k in sample})
    axes = {"sample": list(sample)}
    units = []
    for f, width in ((a, len(left.columns)), (b, len(right.columns))):
        if "unit" in f["axis_info"].get("feature", []):
            axes["feature"] = ["unit"]
        units.extend(f["info"].get("unit", [None] * width))
        for dim, codes in f["info"].get("encoders", {}).items():
            info.setdefault("encoders", {}).setdefault(dim, {}).update(codes)
    if "feature" in axes:
        info["unit"] = units
    if (a["info"].get("representation") in ("counts", "measured")
            and a["info"]["representation"] == b["info"].get("representation")):
        info["representation"] = a["info"]["representation"]
    names = a["labels"]["sample"]
    ids = pd.Series(sorted(names, key=names.get), index=left.index).loc[frame.index].tolist()
    labels = dict(sample=_positions(ids), feature=_positions(frame.columns))
    output = dict(dims=["sample", "feature"], data=frame.values.tolist(), labels=labels, info=info, axis_info=axes)
    summary = dict(rows=len(frame), features=len(frame.columns), how=how,
                   left_only=len(left.index.difference(right.index)), right_only=len(right.index.difference(left.index)),
                   matched=len(left.index.intersection(right.index)))
    return dict(form=output, summary=summary)


def verify(case, inputs, params, outputs):
    import pandas as pd

    expected = _reference(inputs, params)
    actual = outputs["form"]
    fields = {key for axis in actual["axis_info"].values() for key in axis}
    check_writes(actual, inherited=fields)
    deviation = int(validation.canonical(outputs) != validation.canonical(expected))
    assert deviation == 0, (case, params, outputs, expected)
    return dict(input=dict(source="Synthetic paired tables with text identifiers, " + case, **inputs),
                parameters=params, expected=expected, observed=outputs, metric="exact", tolerance=0, deviation=deviation,
                conclusion="pass", reference=dict(implementation="pandas.DataFrame.join with one-to-one validation, "
                "Index set operations, reindex and concat, object columns for exact integer and missing values",
                version="pandas " + pd.__version__),
                scope="Compare both outputs exactly, including row and feature order, labels, missingness, "
                      "annotation alignment, encodings and unmatched counts. Exact mode checks ID sets before joining.",
                limitations="Synthetic two-axis tables, distinct text IDs and unencoded numeric features. "
                            "No fuzzy, compound, many-to-many or out-of-core joins.")


def measurement(name, source, run):
    assert name == "join"
    cases = []
    for case, how in CASES:
        inputs, params = fixture(case, how)
        before = deepcopy((inputs, params))
        outputs = run(inputs, params)
        assert before == (inputs, params)
        cases.append(verify(case, inputs, params, outputs))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    failures = {}

    def reject(label, message, update, *, side="right", case="complete"):
        values, p = fixture(case, "exact")
        f = values[side]
        update(f, f["info"], p)
        before = deepcopy((values, p))
        with pytest.raises(ValueError, match=message) as exc:
            run(values, p)
        assert before == (values, p)
        failures[label] = str(exc.value)

    for side in ("left", "right"):
        for case, value in (("null", None), ("empty", ""), ("space", "  "), ("numeric", 1), ("repeat", "A")):
            reject(side + case, "distinct nonempty", lambda f, i, p: i["sid"].__setitem__(0, value), side=side)
        reject(side + "_encoded", "unencoded", lambda f, i, p: i.update(encoders={"sample": {"sid": {}}}), side=side)
        reject(side + "_wrong_axis", "sample and feature", lambda f, i, p: f.update(dims=["pair", "feature"]), side=side)
        reject(side + "_unknown", "unencoded", lambda f, i, p: p.update({side + "_key": "absent"}), side=side)
    reject("missing", "parameters", lambda f, i, p: p.pop("left_key"))
    reject("extra", "parameters", lambda f, i, p: p.update(unused=1))
    reject("how", "exact, inner or left", lambda f, i, p: p.update(how="full"))
    reject("exact", "identical ID sets", lambda f, i, p: None, case="partial")
    reject("none", "No matching IDs", lambda f, i, p: p.update(how="inner"), case="disjoint")
    reject("collision", "Duplicate output feature", lambda f, i, p: p.pop("prefix"), case="prefix")
    reject("annotation", "conflicts with a sample", lambda f, i, p: f["labels"]["feature"].update(
        batch=f["labels"]["feature"].pop("value")))
    reject("group", "Conflicting sample", lambda f, i, p: i["cohort"].__setitem__(0, "c"), case="shared")
    reject("two_axes", "different axes", lambda f, i, p: (
        f["axis_info"].update(feature=["batch"]), i.update(batch=i.pop("unit"))))
    reject("codes", "Conflicting encoders", lambda f, i, p: i["encoders"]["feature"]["unit"].update(s=100),
           case="encoders")
    reject("unbound", "annotation encoders", lambda f, i, p: i.update(encoders={"feature": {"other": {}}}))
    reject("encoded_value", "annotation encoders", lambda f, i, p: i.update(encoders={"feature": {"value": {}}}))
    reject("size", "size limit", lambda f, i, p: p.update(prefix="p" * 500001))
    reject("annotation_size", "axis annotation", lambda f, i, p: i["group"].pop())
    reject("positions", "label positions", lambda f, i, p: f["labels"]["sample"].update(right0=1))
    reject("shape", "rectangular", lambda f, i, p: f["data"][1].pop())
    reject("bool", "finite", lambda f, i, p: f["data"][0].__setitem__(0, True))
    reject("marker", "missing_code", lambda f, i, p: i.update(missing_code=-999))
    reject("no_marker", "missing_code", lambda f, i, p: i.pop("missing_code"))
    reject("counts", "source counts", lambda f, i, p: i.update(representation="counts"))
    reject("empty_representation", "representation", lambda f, i, p: i.update(representation=""))
    reject("reserved", "axis annotation", lambda f, i, p: f["axis_info"]["feature"].append("representation"))
    reject("repeated_field", "axis annotation", lambda f, i, p: f["axis_info"]["sample"].append("group"))
    reject("unknown_axis", "axis mappings", lambda f, i, p: i.update(encoders={"other": {}}))
    reject("orphaned_code", "Conflicting encoders", lambda f, i, p: i["encoders"].pop("feature"), case="encoders")
    reject("output_encoder", "Ambiguous output", lambda f, i, p: (
        f["labels"]["feature"].update(t=f["labels"]["feature"].pop("value")), p.update(prefix="uni")), case="encoders")
    return failures


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_alignment_evidence(name, tmp_path, record_property):
    stage, data = tmp_path / "stage", tmp_path / "data"
    stage.mkdir()
    data.mkdir()
    meta = operator_declaration(library.declaration(name, stage), library.LIBRARY)
    source = (stage / name / "operator.py").read_bytes()
    assert source == library.source(name)
    pair = meta, source.decode()
    interpreter.check_trusted({("operonsi-alignment", "1.0.0", "alignment."+name): pair})
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(tmp_path / "cache", meta, data)
    assert tuple(interpreter._verify_environment(env, meta, pair[1], 30)) == (3, 12, 16)

    def run(values, params):
        return interpreter._run(env, pair, values, params)

    check = measurement(name, source, run)
    stored = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert check["source_sha256"] == stored["source_sha256"]
    for old, new in zip(stored["cases"], check["cases"], strict=True):
        validation._case(new, meta)
        for field in ("input", "parameters", "scope", "limitations", "metric", "tolerance", "conclusion"):
            assert old[field] == new[field]
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        for field in ("expected", "observed"):
            assert validation.canonical(old[field]) == validation.canonical(new[field])

    indexed = {(c, mode): entry["observed"] for (c, mode), entry in zip(CASES, check["cases"], strict=True)}
    for mode in MODES:
        for case in ("transposed", "right_transposed", "left_transposed"):
            assert indexed[case, mode] == indexed["complete", mode]
        assert indexed["large", mode]["form"]["data"][0][1] == 2**53 + 1
        assert indexed["large", mode]["form"]["data"][0][-1] == 2**80 + 5
    assert indexed["partial", "inner"]["summary"]["rows"] == 4
    assert indexed["partial", "left"]["form"]["data"][1][-2:] == [None, None]
    assert indexed["disjoint", "left"]["summary"]["matched"] == 0
    record_property("alignment", validation.canonical(dict(
        operator=name, measured=check, rejected=invalid_inputs(name, run))).decode())
