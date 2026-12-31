"""Numerical and metadata checks under docs/protocol/{operator,form-info,capsule-run}.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path

import numpy as np
import pytest

import influence_reference as ref
from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_influence_library as library
from scripts.check_form_info import check_writes


def fixture(case):
    ids, names, rows = ref.fixture(case)
    labels = dict(sample={f"r{i}": i for i in range(len(rows))},
                  feature={name: i for i, name in reversed(list(enumerate(names)))})
    dims = ["sample", "feature"]
    if case == "transposed":
        dims.reverse()
        rows = list(map(list, zip(*rows, strict=True)))
    form = dict(dims=dims, labels=labels, data=rows, axis_info=dict(sample=["sid", "batch"]),
                info=dict(sid=ids, missing_code=None, batch=["A"] * len(ids), note="unrelated",
                          encoders={"sample": {"batch": {"first": 0}}}))
    return {"form": form}, {"sample_key": "sid", "response": names[1]}


def verify(name, inputs, params, result, case, *, use_r=False):
    form = inputs["form"]
    key = params["sample_key"]
    names = sorted(form["labels"]["feature"], key=form["labels"]["feature"].get)
    samples = sorted(form["labels"]["sample"], key=form["labels"]["sample"].get)
    ids = form["info"][key]
    rows = form["data"] if form["dims"][0] == "sample" else list(map(list, zip(*form["data"], strict=True)))
    assert names[1] == params["response"]
    keep, x, y = ref.complete(names, rows)
    predictors = names[:1] + names[2:]
    excluded = [value for i, value in enumerate(ids) if i not in keep]
    assert result.keys() == {"form", "summary"}
    assert result["summary"] == dict(n=len(keep), p=len(names), response=names[1], predictors=predictors,
                                     missing_excluded=len(excluded), excluded_ids=excluded)
    if use_r:
        checked = ref.r_stats(x, y)
        target = checked["values"][name]
        reference = dict(implementation="R stats lm influence diagnostics and predictive rstandard",
                         version=checked["R"] + ", stats " + checked["stats"])
    else:
        target = ref.refits(x, y)[name]
        reference = dict(implementation="scipy.linalg.lstsq (gelsd), pinv and det, refitting once per deleted row",
                         version="SciPy " + version("scipy") + ", NumPy " + version("numpy"))
    heading = dict(standardized_residuals=["standardized_residual"], studentized_residuals=["studentized_residual"],
                   dfbetas=["intercept", *["slope." + s for s in predictors]],
                   press=["press", "press_rmse", "n", "p"]).get(name, [name])
    labels = ["fit"] if name == "press" else [samples[i] for i in keep]
    layout = dict(sample={v: i for i, v in enumerate(labels)}, feature={v: i for i, v in enumerate(heading)})
    info, axes = {"missing_code": None}, {}
    if name != "press":
        info[key] = [ids[i] for i in keep]
        axes["sample"] = [key]
    out = result["form"]
    actual = out["data"]
    assert out == dict(labels=layout, data=actual, dims=["sample", "feature"], info=info, axis_info=axes)
    check_writes(out, selected={key})
    assert np.shape(actual) == np.shape(target)
    error = validation._difference(target, actual)
    assert error <= ref.ATOL, (case, name, error)
    source = ("UCI Iris, DOI 10.24432/C56C76, bezdekIris.data in source order, four numeric columns"
              if case == "iris" else "Fixed synthetic unweighted regression, " + case)
    return dict(input=dict(source=source, form=form, output_labels=layout, output_info=info, output_axes=axes,
                           log=result["summary"]), parameters=params, expected=target, observed=actual,
                reference=reference, metric="max_abs", tolerance=ref.ATOL, deviation=error, conclusion="pass",
                scope="Full-rank OLS with an intercept. Check every case or aggregate, exclusions, ID order and labels.",
                limitations="Finite small unweighted designs. No extrapolation to deficient designs, weights or causal effects.")


def measurement(name, source, run):
    cases = []
    for case in ref.CASES:
        inputs, params = fixture(case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert before == (inputs, params)
        cases.append(verify(name, inputs, params, result, case))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def prepare(name, root, *, reviewed=True):
    root.mkdir()
    dest = root / "stage"
    dest.mkdir()
    metadata = operator_declaration(library.declaration(name, root, dest), library.LIBRARY)
    source = (dest / name / "operator.py").read_bytes()
    assert source == library.source(name)
    pair = metadata, source.decode()
    if reviewed:
        interpreter.check_trusted({("operonsi-influence", "1.0.0", "influence." + name): pair})
    data = root / "data"
    data.mkdir()
    receipt = install(data)
    assert metadata["environment"] == [metadata["python_runtime"]["asset"]] and len(metadata["assets"]) == 1
    assert metadata["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(root / "cache", metadata, data)
    version_tuple = interpreter._verify_environment(env, metadata, pair[1], 30)
    assert metadata["python_runtime"]["version"] == ".".join(map(str, version_tuple))
    return metadata, source, lambda inputs, params: interpreter._run(env, pair, inputs, params)


@pytest.mark.parametrize("name", ref.NAMES)
def test_independent_influence(name, tmp_path, record_property):
    meta, raw, run = prepare(name, tmp_path / name)
    measured = measurement(name, raw, run)
    original = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert original["source_sha256"] == measured["source_sha256"]
    for old, new in zip(original["cases"], measured["cases"], strict=True):
        validation._case(new, meta)
        for field in ("input", "parameters", "metric", "tolerance", "conclusion", "scope", "limitations"):
            assert validation.canonical(old[field]) == validation.canonical(new[field])
        assert new["reference"]["implementation"] == old["reference"]["implementation"]
        for field in ("expected", "observed"):
            assert validation._difference(old[field], new[field]) <= ref.ATOL
    record_property("influence_diagnostics", validation.canonical(dict(operator=name, **measured)).decode())


@pytest.mark.skipif(not os.getenv("OP_RSCRIPT"), reason="Requires an independent R stats and jsonlite installation")
@pytest.mark.parametrize("name", ref.NAMES)
def test_influence_against_r(name, tmp_path, record_property):
    _, source, run = prepare(name, tmp_path / name)
    cases = []
    for case in (*ref.CASES, "iris"):
        inputs, params = fixture(case)
        checked = verify(name, inputs, params, run(inputs, params), case, use_r=True)
        cases.append(checked)
    record_property("influence_R", validation.canonical(dict(operator=name, cases=cases,
                    source_sha256=sha256(source).hexdigest(), reference_sha256=sha256(ref._R.encode()).hexdigest())).decode())


@pytest.mark.parametrize("name", ref.NAMES)
def test_preconditions_and_numeric_limits(name, tmp_path, record_property):
    _, _, run = prepare(name, tmp_path / name)
    rejected = {}

    def reject(label, modify, reason):
        inputs, params = fixture("ordered")
        form = inputs["form"]
        modify(form, form["data"], form["info"], params)
        with pytest.raises(ValueError, match=reason) as caught:
            run(inputs, params)
        rejected[label] = str(caught.value)[-190:]

    reject("missing_id", lambda f, r, i, p: p.update(sample_key="other"), "unencoded")
    reject("duplicated_id", lambda f, r, i, p: i["sid"].__setitem__(1, i["sid"][0]), "unique")
    reject("blank_id", lambda f, r, i, p: i["sid"].__setitem__(2, " "), "unique")
    reject("absent_response", lambda f, r, i, p: p.update(response="absent"), "response")
    reject("dup_position", lambda f, r, i, p: f["labels"]["feature"].update(z=0), "positions")
    reject("wrong_size", lambda f, r, i, p: i["sid"].pop(), "annotations")
    reject("wrong_dims", lambda f, r, i, p: f["dims"].reverse(), "positions")
    reject("ragged", lambda f, r, i, p: r[0].pop(), "rectangular")
    reject("marker", lambda f, r, i, p: i.pop("missing_code"), "missing_code")
    reject("encoded", lambda f, r, i, p: i.update(encoders={"feature": {"x": {"A": 1}}}), "unencoded")
    reject("boolean", lambda f, r, i, p: r[0].__setitem__(1, True), "rectangular")
    reject("rank", lambda f, r, i, p: [row.__setitem__(0, row[-1]*3) for row in r], "Rank deficient")
    reject("few", lambda f, r, i, p: [row.__setitem__(1, None) for row in r[4:]], "degrees")
    for prop in ("transform", "representation", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"):
        reject(prop, lambda f, r, i, p: i.update({prop: "unknown"}), "Conflicting")
    if name != "leverage":
        reject("one", lambda f, r, i, p: [row.__setitem__(2, int(j == 2)) for j, row in enumerate(r)], "unit leverage")
    if name not in ("leverage", "press"):
        reject("perfect", lambda f, r, i, p: [row.__setitem__(1, row[0]*2) for row in r], "residual variance")
    if name in ("dffits", "dfbetas", "covratio", "studentized_residuals"):
        reject("one_outlier", lambda f, r, i, p: [row.__setitem__(1, int(j == 3)) for j, row in enumerate(r)],
               "residual variance")
    else:
        inputs, params = fixture("ordered")
        for j, row in enumerate(inputs["form"]["data"]):
            row[1] = int(j == 3)
        assert run(inputs, params)["summary"]["n"] == len(ref.IDS)
    inputs, params = fixture("ordered")
    params["response"] = "x"
    baseline = run(inputs, params)
    assert baseline["summary"]["predictors"] == ["response", "z"]
    transposed = deepcopy(inputs)
    transposed["form"]["dims"].reverse()
    transposed["form"]["data"] = list(map(list, zip(*inputs["form"]["data"], strict=True)))
    assert baseline == run(transposed, params)
    record_property("influence_rejections", json.dumps(dict(name=name, rejected=rejected)))
