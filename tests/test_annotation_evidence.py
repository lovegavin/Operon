"""Cross-check both axes and positional correspondence under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_annotation_library as library
from scripts.check_form_info import check_writes


MODES = ("keep", "drop")
CASES = ("basic", "transpose", "collision", "empty_slots", "literal", "unicode", "spaces", "overlap",
         "wide", "counts", "rank", "winsorize", "encoders", "dropped", "one", "single_field")
TRIALS = [(axis, case, mode) for axis in ("sample", "feature") for mode in MODES for case in CASES]


def _positions(names):
    return {v: i for i, v in reversed(list(enumerate(names)))}


def fixture(axis, case, mode):
    other = "feature" if axis == "sample" else "sample"
    names = ["A", "A#2", "001", "1", "乙", " A "]
    sep = {"literal": ".*", "unicode": "、", "overlap": "||", "spaces": " "}.get(case, ";")
    key = "项,目" if case == "unicode" else "items"
    cells = {
        "collision": ["A#2;A;A", "A", "A#2", "", None, "#"],
        "empty_slots": [None, "", ";;", "; ;", "A;;B;", " ;0"],
        "literal": ["a.*b", "a..*c", ".", "*", ".*.*.*", ""],
        "unicode": ["é、e\u0301", "汉、漢", "１、1", "", "区、地", "ß"],
        "spaces": [" a  b ", "\tc", "d\n", " ", " e f ", ""],
        "overlap": ["A|||B", "||||", "||1|||", "001", "1", None],
        "one": ["just one", "", None, "", ";", ";;"],
        "wide": [str(2**53) + ";" + str(2**53 + 1), "000;0", "1", "001", "1.00", "-0"],
    }.get(case, ["001;1", "a;a", "", None, "x; y ;z", "id,1"])
    info = {"missing_code": None, key: cells, "sid": list(names), "unit": ["ms", "m"],
            "batch": [2**80 + 5, 3, None, 0, -2, 0.5], "custom": {"source": "user"}}
    axes = {axis: ["sid", key, "batch"], other: ["unit"]}
    labels = {axis: _positions(names), other: _positions(["speed", "size"])}
    data = [[2**53 + 1, None], [None, -0.0], [2**80 + 5, -1], [2.5, None], [4, -8], [1, 3]]
    dims = [axis, other]
    if case == "transpose":
        dims.reverse()
        data = [list(col) for col in zip(*data, strict=True)]
    if case == "counts":
        data = [[i, i + 1] for i in range(6)]
        info.update(representation="counts")
    if case == "rank":
        data = [[i + 1, 6 - i] for i in range(6)]
        info.update(transform="rank", method="min", normal_score=False)
    if case == "winsorize":
        info.update(transform="winsorize", lower=0.5, upper=95, representation="measured")
    if case in ("encoders", "dropped", "collision"):
        info["encoders"] = {axis: {"sid": _positions(names), "A": {"α": 1}, "A#2": {"β": 2},
                                    "001": {"γ": 3}, "A#3": {"obsolete": 0}},
                            other: {"unit": {"ms": 0, "m": 1}, "speed": {"x": 2}, "gone": {}}}
        if case == "collision":
            axes[axis].append("A#4")
            info["A#4"] = [None] * len(names)
        if case == "dropped":
            info["encoders"] = {axis: {"001": {"γ": 3}}}
    if case == "single_field":
        axes = {axis: [key]}
        info = {"missing_code": None, key: cells}
    form = dict(dims=dims, data=data, info=info, labels=labels, axis_info=axes)
    return dict(form=form), dict(axis=axis, field=key, separator=sep, empty=mode)


def _reference(inputs, params):
    import pandas as pd

    f = deepcopy(inputs["form"])
    axis, field = params["axis"], params["field"]
    labels, axes, info = f["labels"], f["axis_info"], f["info"]
    index = labels[axis]
    names = sorted(index, key=index.get)
    series = pd.Series(info[field], dtype=object)
    pieces = series.str.split(params["separator"], regex=False).explode()
    part = pieces.groupby(level=0, sort=False).cumcount()
    if params["empty"] == "drop":
        mask = pieces.notna() & pieces.ne("")
        pieces, part = pieces[mask], part[mask]
    rows = pieces.index
    table = pd.DataFrame(f["data"], dtype=object)
    selected = table.iloc[rows, :] if f["dims"][0] == axis else table.iloc[:, rows]
    f["data"] = selected.to_numpy(dtype=object).tolist()
    fields = pd.DataFrame({k: info[k] for k in axes[axis]}, dtype=object).iloc[rows]
    info.update({k: fields[k].tolist() for k in fields})
    info[field] = pieces.tolist()
    reserved = set(names).union(*axes.values())
    chosen = []
    for i, count in pieces.groupby(level=0, sort=False).size().items():
        name = names[i]
        candidates = (name + "#" + str(n) for n in range(2, len(reserved) + count + 2))
        chosen.append(name)
        chosen.extend(next(v for v in candidates if v not in reserved) for _ in range(count - 1))
    labels[axis] = _positions(chosen)
    for dim, mapping in info.pop("encoders", {}).items():
        valid = {key: mapping[key] for key in axes.get(dim, []) if key in mapping}
        if dim == axis:
            for label, i in zip(chosen, rows, strict=True):
                if names[i] in mapping:
                    valid[label] = mapping[names[i]]
        else:
            valid.update({key: mapping[key] for key in labels[dim] if key in mapping})
        if valid:
            info.setdefault("encoders", {})[dim] = valid
    summary = dict(axis=axis, input_size=len(names), output_size=len(pieces),
                   source_index=rows.tolist(), item_index=part.tolist())
    return dict(form=f, summary=summary)


def verify(case, inputs, params, outputs):
    import pandas as pd

    expected = _reference(inputs, params)
    interpreter._validate_form(outputs["form"])
    check_writes(outputs["form"], inherited=inputs["form"]["info"])
    deviation = int(validation.canonical(outputs) != validation.canonical(expected))
    assert deviation == 0, (case, params, outputs, expected)
    return dict(input=dict(source="Synthetic multi-value annotation, " + case, **inputs),
                parameters=params, expected=expected, observed=outputs, metric="exact", tolerance=0, deviation=deviation,
                conclusion="pass", reference=dict(implementation="pandas.Series.str.split(regex=False), explode, "
                "groupby.cumcount and DataFrame.iloc with object dtype", version="pandas " + pd.__version__),
                scope="Exact matrix, labels, order, annotations, encoder targets and zero-based source and item indices. "
                      "Split literal text without trimming, coercion, sorting or deduplication.",
                limitations="Synthetic sample and feature matrices. No nested or encoded target, regular expressions, "
                            "quoted lists, duplication of spatial IDs or inference of statistical independence.")


def measurement(name, source, run):
    assert name == "expand"
    cases = []
    for axis, case, mode in TRIALS:
        inputs, params = fixture(axis, case, mode)
        before = deepcopy((inputs, params))
        outputs = run(inputs, params)
        assert before == (inputs, params)
        cases.append(verify(case, inputs, params, outputs))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    assert name == "expand"
    failures = {}

    def reject(label, reason, mutate, axis="sample"):
        data, params = fixture(axis, "basic", "drop")
        f = data["form"]
        mutate(f, f["info"], params)
        before = deepcopy((data, params))
        with pytest.raises(ValueError, match=reason) as error:
            run(data, params)
        assert before == (data, params)
        failures[label] = str(error.value)

    for axis in ("sample", "feature"):
        reject(axis + "_numeric", "unencoded", lambda f, i, p: i["items"].__setitem__(0, 1), axis)
        reject(axis + "_encoded", "unencoded", lambda f, i, p: i.update(encoders={axis: {"items": {}}}), axis)
        reject(axis + "_absent", "Bind", lambda f, i, p: p.update(field="absent"), axis)
        reject(axis + "_wrong", "Bind", lambda f, i, p: p.update(field="unit"), axis)
        reject(axis + "_empty", "No items", lambda f, i, p: i.update(items=[None, "", "", ";", ";;", None]), axis)
        reject(axis + "_length", "axis annotation", lambda f, i, p: i["batch"].pop(), axis)
        reject(axis + "_mapping", "label positions", lambda f, i, p: f["labels"][axis].update(A=1), axis)
        reject(axis + "_ambiguous", "Ambiguous", lambda f, i, p: (
            f["labels"][axis].update(sid=f["labels"][axis].pop("A")), i.update(encoders={axis: {"sid": {}}})), axis)
        reject(axis + "_limit", "Expansion size", lambda f, i, p: i["items"].__setitem__(0, "a;" * 66667), axis)
        reject(axis + "_text", "metadata size", lambda f, i, p: (
            i["items"].__setitem__(0, "a;" * 200), i["sid"].__setitem__(0, "x" * 50000)), axis)
    reject("missing", "separator", lambda f, i, p: p.pop("field"))
    reject("extra", "separator", lambda f, i, p: p.update(extra=1))
    reject("blank", "separator", lambda f, i, p: p.update(separator=""))
    reject("invalid", "separator", lambda f, i, p: p.update(separator=1))
    reject("axis", "sample or feature", lambda f, i, p: p.update(axis="rows"))
    reject("empty", "keep or drop", lambda f, i, p: p.update(empty=False))
    reject("shape", "rectangular", lambda f, i, p: f["data"][0].pop())
    reject("bool", "finite", lambda f, i, p: f["data"][0].__setitem__(0, False))
    reject("dim", "sample and feature", lambda f, i, p: f.update(dims=["sample", "sample"]))
    reject("marker", "missing_code", lambda f, i, p: i.pop("missing_code"))
    reject("counts", "source counts", lambda f, i, p: i.update(representation="counts"))
    reject("transform", "transform parameters", lambda f, i, p: i.update(transform="rank"))
    reject("rank", "rank parameters", lambda f, i, p: i.update(transform="rank", method="min", normal_score=1))
    reject("percentile", "percentiles", lambda f, i, p: i.update(transform="winsorize", lower=20, upper=10))
    reject("ploidy", "ploidy", lambda f, i, p: i.update(ploidy=False))
    reject("alphabet", "text property", lambda f, i, p: i.update(alphabet=" "))
    reject("reserved", "axis annotation", lambda f, i, p: f["axis_info"]["sample"].append("representation"))
    reject("duplicate", "axis annotation", lambda f, i, p: f["axis_info"]["sample"].append("sid"))
    reject("axes", "axis mappings", lambda f, i, p: i.update(encoders={"absent": {}}))
    for key in ("spot", "row", "col", "x", "y", "total"):
        reject("reserved_" + key, "ordinary", lambda f, i, p: (
            f["axis_info"]["sample"].append(key), i.update({key: list(i["sid"])}), p.update(field=key)))
    reject("duplicate_spot", "unique nonempty", lambda f, i, p: (
        f["axis_info"]["sample"].append("spot"), i.update(spot=["x"] * 6)))
    reject("repeat_spot", "spatial observation", lambda f, i, p: (
        f["axis_info"]["sample"].append("spot"), i.update(spot=list(i["sid"]))))
    return failures


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_annotation_evidence(name, tmp_path, record_property):
    stage, data = tmp_path / "stage", tmp_path / "data"
    stage.mkdir()
    data.mkdir()
    meta = operator_declaration(library.declaration(name, stage), library.LIBRARY)
    source = (stage / name / "operator.py").read_bytes()
    assert source == library.source(name)
    pair = meta, source.decode()
    interpreter.check_trusted({("operonsi-annotation", "1.0.0", "annotation."+name): pair})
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

    indexed = dict(zip(TRIALS, (e["observed"] for e in check["cases"]), strict=True))
    for axis in ("sample", "feature"):
        collision = indexed[axis, "collision", "drop"]
        assert collision["form"]["info"]["items"][:3] == ["A#2", "A", "A"]
        assert collision["form"]["labels"][axis]["A#5"] == 2
        assert collision["form"]["info"]["encoders"][axis]["A#3"] == {"α": 1}
        assert collision["form"]["data"][0][0] == 2**53 + 1
        assert indexed[axis, "empty_slots", "drop"]["summary"]["item_index"] == [1, 0, 2, 0, 1]
        assert indexed[axis, "empty_slots", "keep"]["form"]["info"]["items"][:2] == [None, ""]
        assert "encoders" not in indexed[axis, "dropped", "drop"]["form"]["info"]
    record_property("annotation", validation.canonical(dict(
        operator=name, measured=check, rejected=invalid_inputs(name, run))).decode())
