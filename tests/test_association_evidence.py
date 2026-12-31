"""Compare each declared implementation with SciPy under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json
import math

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_association_library as library
from scripts.check_form_info import check_writes


NOMINAL = {"cramer_v": "cramer", "tschuprow_t": "tschuprow", "pearson_contingency": "pearson"}
CASES = ("ordered", "other_direction", "transpose", "reverse", "diagonal", "opposite", "independent", "sparse")
ATOL = 5e-12


def fixture(name, case):
    # Include the non-square ordinal example from test_source_ordinal_measurements.
    data = [[3, 1, 0, 1], [0, 2, 4, 1], [1, 0, 3, 3]]
    if case == "transpose":
        data = [list(row) for row in zip(*data, strict=True)]
    elif case == "reverse":
        data = [row[::-1] for row in data]
    elif case == "diagonal":
        data = [[1, 0, 0], [0, 5, 0], [0, 0, 4]]
    elif case == "opposite":
        data = [[0, 0, 2], [0, 3, 0], [4, 0, 0]]
    elif case == "independent":
        data = [[3, 6, 9], [1, 2, 3]]
    elif case == "sparse":
        data = [[0, 1, 7, 0], [0, 0, 0, 2], [13, 0, 0, 0]]
    ids = ["001", "1", "甲", "B,2"][:len(data)]
    columns = ["II", "I", "零", "x"][:len(data[0])]
    form = dict(dims=["sample", "feature"], data=data,
                labels={"sample": {str(i): i for i in range(len(data))},
                        "feature": {key: i for i, key in reversed(list(enumerate(columns)))}},
                info=dict(missing_code=None, representation="counts", category=ids, source="synthetic",
                          batch=["run"] * len(data), encoders={"sample": {"batch": {"run": 1}}},
                          unit=["objects"] * len(columns)),
                axis_info={"sample": ["category", "batch"], "feature": ["unit"]})
    params = dict(row_key="category")
    if name not in NOMINAL:
        params["order"] = "as_supplied"
    if name == "somers_d":
        params["dependent"] = "row" if case in ("other_direction", "sparse", "transpose") else "column"
    return {"form": form}, params


def verify(name, case, inputs, params, result):
    import scipy
    from scipy import stats

    form = inputs["form"]
    table = form["data"]
    columns = sorted(form["labels"]["feature"], key=form["labels"]["feature"].get)
    assert table == fixture(name, case)[0]["form"]["data"]
    assert columns == ["II", "I", "零", "x"][:len(table[0])]
    rows = [sum(int(x) for x in row) for row in table]
    cols = [sum(int(x) for x in col) for col in zip(*table, strict=True)]
    if name in NOMINAL:
        method = "scipy.stats.contingency.association"
        settings = dict(method=NOMINAL[name], correction=False)
        expected = stats.contingency.association([[int(x) for x in row] for row in table], **settings)
    else:
        points = [(r, c) for r, row in enumerate(table) for c, n in enumerate(row) for _ in range(int(n))]
        x, y = zip(*points, strict=True)
        if name == "somers_d":
            method = "scipy.stats.somersd"
            settings = {"dependent": params["dependent"], "order": "observed indices"}
            expected = stats.somersd(y, x).statistic if params["dependent"] == "row" else stats.somersd(x, y).statistic
        else:
            method = "scipy.stats.kendalltau"
            settings = {"variant": "b"}
            expected = stats.kendalltau(x, y, **settings).statistic
    assert result.keys() == {"form", "summary"}
    out, summary = result["form"], result["summary"]
    value = summary["value"]
    assert type(value) is float and math.isfinite(value)
    assert summary == dict(method=name, rows=form["info"]["category"], columns=columns, parameters=params,
                           row_totals=rows, column_totals=cols, n=sum(rows), value=value)
    assert all(type(n) is int for n in [summary["n"], *summary["column_totals"], *summary["row_totals"]])
    assert out == dict(dims=["sample", "feature"], data=[[value]], info=dict(missing_code=None), axis_info={},
                       labels={"sample": {"0": 0}, "feature": {name: 0}})
    check_writes(out)
    error = abs(float(expected) - value)
    assert error <= ATOL
    return dict(input=dict(source="Fixed synthetic frequency table, " + case, form=form, reference_settings=settings),
                reference=dict(implementation=method, version=scipy.__version__), parameters=params,
                expected=float(expected), observed=value, metric="max_abs", tolerance=ATOL, deviation=error,
                conclusion="pass", scope="One coefficient per full table. Check positional labels, margins, axis "
                "direction, output annotation loss and exact agreement between Form and computation log.",
                limitations="Small unweighted integer tables with positive margins. No inference, continuity "
                "correction, sampling design, sparse-table bias correction or extreme-size accuracy claim.")


def measurement(name, source, run):
    cases = []
    for case in CASES:
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == before
        cases.append(verify(name, case, inputs, params, result))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def prepare(name, root, *, reviewed=True):
    stage = root / "stage"
    stage.mkdir(parents=True)
    meta = operator_declaration(library.declaration(name, root, stage), library.LIBRARY)
    raw = (stage / name / "operator.py").read_bytes()
    assert raw == library.source(name)
    pair = meta, raw.decode()
    if reviewed:
        interpreter.check_trusted({("operonsi-association", "1.0.0", "association." + name): pair})
    data = root / "data"
    data.mkdir()
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(root / "cache", meta, data)
    runtime = interpreter._verify_environment(env, meta, pair[1], 30)
    assert meta["python_runtime"]["version"] == ".".join(map(str, runtime))
    return meta, raw, lambda inputs, params: interpreter._run(env, pair, inputs, params)


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_scientific_comparisons(name, tmp_path, record_property):
    pytest.importorskip("scipy.stats")
    meta, source, run = prepare(name, tmp_path / name)
    result = measurement(name, source, run)
    saved = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert result["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], result["cases"], strict=True):
        validation._case(new, meta)
        for k in ("input", "parameters", "metric", "tolerance", "scope", "limitations", "conclusion"):
            assert old[k] == new[k]
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        for k in ("expected", "observed"):
            assert validation._difference(old[k], new[k]) <= ATOL
    record_property("association", validation.canonical(dict(name=name, **result)).decode())


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_reject_inapplicable_counts_and_metadata(name, tmp_path, record_property):
    _, _, run = prepare(name, tmp_path / name)
    failures = {}

    def reject(label, change, reason):
        inputs, params = fixture(name, "ordered")
        form = inputs["form"]
        change(form, form["info"], form["data"], params)
        with pytest.raises(ValueError, match=reason) as exc:
            run(inputs, params)
        failures[label] = str(exc.value)[-180:]

    for value in (None, False, -1, 2.5, 2**53):
        reject("cell_" + str(value), lambda f, i, d, p: d[0].__setitem__(0, value), "integer counts")
    reject("large_total", lambda f, i, d, p: d[0].__setitem__(0, 2**53-1), "Table total")
    reject("ragged", lambda f, i, d, p: d[1].pop(), "rectangular")
    reject("row_empty", lambda f, i, d, p: d.__setitem__(1, [0]*4), "positive total")
    reject("column_empty", lambda f, i, d, p: [row.__setitem__(1, 0) for row in d], "positive total")
    reject("duplicate", lambda f, i, d, p: i["category"].__setitem__(0, "1"), "unique nonempty")
    reject("category", lambda f, i, d, p: p.update(row_key="absent"), "row_key")
    reject("labels", lambda f, i, d, p: f["labels"]["feature"].update(II=1), "unique labels")
    reject("axes", lambda f, i, d, p: f["dims"].reverse(), "sample by feature")
    reject("annotation", lambda f, i, d, p: i["category"].pop(), "axis annotation")
    reject("marker", lambda f, i, d, p: i.pop("missing_code"), "missing_code")
    reject("unconfirmed", lambda f, i, d, p: i.pop("representation"), "raw frequencies")
    reject("scaled", lambda f, i, d, p: i.update(representation="scaled"), "raw frequencies")
    reject("encoded_id", lambda f, i, d, p: i["encoders"]["sample"].update(category={}), "Encoded")
    reject("encoded_cell", lambda f, i, d, p: i.update(encoders={"feature": {"II": {}}}), "Encoded")
    for key in ("ploidy", "alphabet", "transform", "method", "normal_score", "lower", "upper"):
        reject(key, lambda f, i, d, p: i.update({key: "unknown"}), "Conflicting")
    if name not in NOMINAL:
        reject("order", lambda f, i, d, p: p.update(order="alphabetical"), "ordinal order")
    if name == "somers_d":
        reject("dependent", lambda f, i, d, p: p.update(dependent="unknown"), "dependent variable")
    record_property("association_rejections", json.dumps(dict(name=name, rejected=failures)))


def test_somers_fractional_total_and_integer_control(tmp_path, record_property):
    """Replay the disputed 8.5 total from test_source_ordinal_measurements on the new input contract."""
    stats = pytest.importorskip("scipy.stats")
    meta, source, run = prepare("somers_d", tmp_path / "somers_d")
    form = dict(dims=["sample", "feature"], data=[[2.5, 1], [3, 2]],
                labels=dict(sample={"0": 0, "1": 1}, feature={"I": 1, "II": 0}),
                info=dict(missing_code=None, representation="counts", category=["001", "1"]),
                axis_info={"sample": ["category"]})
    settings = dict(row_key="category", order="as_supplied", dependent="column")
    with pytest.raises(ValueError, match="integer counts") as rejected:
        run({"form": form}, settings)
    control = deepcopy(form)
    control["data"][0][0] = 3
    output = run({"form": control}, settings)
    ref = float(stats.somersd(control["data"]).statistic)
    assert output["summary"]["n"] == 9 and output["summary"]["row_totals"] == [4, 5]
    assert output["summary"]["value"] == output["form"]["data"][0][0]
    assert abs(output["summary"]["value"] - ref) <= ATOL
    record_property("somers_count_control", validation.canonical(dict(
        operator=meta["operator_id"], source_sha256=sha256(source).hexdigest(), settings=settings,
        fractional=form, rejected=str(rejected.value)[-180:], integer=control, observed=output, expected=ref,
        tolerance=ATOL, historical_validation=False)).decode())
