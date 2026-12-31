"""Direct categorical comparisons under docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_agreement_library as library
from scripts.check_form_info import check_writes


COHEN, FLEISS, Q = "cohens_kappa", "fleiss_kappa", "cochran_q"
STUART, BHAPKAR = "stuart_maxwell_test", "bhapkar_test"
SQUARE = (COHEN, STUART, BHAPKAR)
CASES = ("ordered", "transpose", "reorder_rows", "sparse", "other_order", "balanced", "wide", "two_or_three")
ATOL = 5e-11


def _data(name, case):
    if name in SQUARE:
        if case == "sparse":
            return [[5, 0, 1], [2, 7, 0], [0, 3, 8]]
        if case == "balanced":
            return [[4, 3, 1], [3, 10, 5], [1, 5, 8]]
        if case == "wide":
            return [[7, 2, 0, 1], [4, 9, 3, 0], [3, 0, 7, 1], [0, 6, 2, 4]]
        if case == "two_or_three":
            return [[19, 1], [8, 15]]
        return [[14, 2, 5], [4, 19, 3], [1, 8, 12]]
    if name == FLEISS:
        if case == "sparse":
            return [[4, 0, 0], [0, 4, 0], [0, 0, 4]]
        if case == "wide":
            return [[4, 1, 0, 1], [1, 0, 3, 2], [2, 2, 1, 1], [1, 2, 2, 1]]
        if case == "balanced":
            return [[1, 1, 1], [1, 1, 1], [1, 1, 1]]
        if case == "two_or_three":
            return [[1, 1], [2, 0], [0, 2], [1, 1]]
        return [[4, 0, 0], [1, 2, 1], [0, 2, 2], [3, 0, 1], [1, 0, 3], [0, 3, 1]]
    assert name == Q
    if case == "balanced":
        return [[1, 0, 0], [0, 0, 1], [0, 1, 0]]
    if case == "sparse":
        return [[0, 0, 0], [1, 0, 0], [0, 0, 0], [1, 1, 0]]
    if case == "two_or_three":
        return [[1, 1, 1], [0, 1, 1]]
    return [[int(i % 2 == 0), int(i % 3 == 0), int(i % 5 != 0)] + ([i % 2] if case == "wide" else [])
            for i in range(19)]


def _form(data, ids, cols, transpose=False):
    dims = ["sample", "feature"]
    if transpose:
        dims.reverse()
        data = [list(row) for row in zip(*data, strict=True)]
    labels = dict(sample={str(i): i for i in range(len(ids))},
                  feature={key: i for i, key in reversed(list(enumerate(cols)))})
    return {"form": dict(data=data, dims=dims, labels=labels,
                         info=dict(missing_code=None, representation="counts", sid=ids, note="untouched",
                                   group=["X"] * len(ids), encoders={"sample": {"group": {"X": 1}}},
                                   unit=["counts"] * len(cols)),
                         axis_info={"sample": ["sid", "group"], "feature": ["unit"]})}


def fixture(name, case):
    data = _data(name, case)
    cols = ["001", "1", "甲", "B,2"][:len(data[0])]
    ids = cols.copy() if name in SQUARE else ["s," + str(i) for i in range(len(data))]
    params = dict(row_key="sid")
    if name == COHEN:
        params["weights"] = {"transpose": "linear", "sparse": "quadratic", "other_order": "linear",
                             "wide": "quadratic"}.get(case, "none")
    if name == FLEISS:
        params["method"] = "randolph" if case in ("transpose", "sparse", "wide") else "fleiss"
    if case == "reorder_rows":
        data.reverse()
        ids.reverse()
    if case == "other_order":
        cols = cols[1:] + cols[:1]
        data = [row[1:] + row[:1] for row in data]
    return _form(data, ids, cols, case == "transpose"), params


def _reference(name, params, matrix):
    from statsmodels.stats import contingency_tables as tables, inter_rater

    x = matrix.to_numpy(dtype=np.int64)
    n, k = x.shape
    if name == COHEN:
        from sklearn.metrics import cohen_kappa_score

        a, b = np.nonzero(x)
        weights = params["weights"]
        value = cohen_kappa_score(a, b, labels=np.arange(k), sample_weight=x[a, b],
                                  weights=None if weights == "none" else weights)
        return "sklearn.metrics.cohen_kappa_score", dict(kappa=float(value), n=int(x.sum()), n_categories=k)
    if name == FLEISS:
        value = inter_rater.fleiss_kappa(x, method=params["method"])
        return "statsmodels.stats.inter_rater.fleiss_kappa", dict(
            kappa=float(value), n_subjects=n, n_categories=k, n_raters=int(x[0].sum()))
    if name == Q:
        test = tables.cochrans_q(x)
        last = dict(n=n, n_conditions=k)
        method = "cochrans_q"
    else:
        mode = "bhapkar" if name == BHAPKAR else "stuart_maxwell"
        test = tables.SquareTable(x, shift_zeros=False).homogeneity(method=mode)
        last = dict(n=int(x.sum()), n_categories=k)
        method = "SquareTable(shift_zeros=False).homogeneity/" + mode
    return "statsmodels.stats.contingency_tables." + method, dict(
        statistic=float(test.statistic), df=int(test.df), p=float(test.pvalue), **last)


def verify(name, case, inputs, params, result):
    import pandas as pd

    form = inputs["form"]
    features = form["labels"]["feature"]
    cols = sorted(features, key=features.get)
    ids = form["info"][params["row_key"]]
    raw = np.asarray(form["data"])
    if form["dims"][0] == "feature":
        raw = raw.T
    matrix = pd.DataFrame(raw, index=ids, columns=cols)
    if name in SQUARE:
        matrix = matrix.loc[cols, cols]
    implementation, expected = _reference(name, params, matrix)
    log = dict(parameters=params, input_rows=ids, rows=matrix.index.tolist(), columns=cols,
               row_totals=matrix.sum(axis=1).astype(int).tolist(),
               column_totals=matrix.sum(axis=0).astype(int).tolist())
    assert result.keys() == {"form", "summary"} and validation.canonical(result["summary"]) == validation.canonical(log)
    out = result["form"]
    labels = dict(sample={"summary": 0}, feature={key: i for i, key in enumerate(expected)})
    actual, = out["data"]
    assert out == dict(dims=["sample", "feature"], data=[actual], labels=labels,
                       info=dict(missing_code=None), axis_info={})
    check_writes(out)
    for x, v in zip(actual, expected.values(), strict=True):
        assert type(x) is type(v) and (type(v) is float or x == v)
    values = list(expected.values())
    error = validation._difference(values, actual)
    assert error <= ATOL, (case, name, expected, actual, error)
    return dict(input=dict(source="Fixed synthetic count matrix, " + case, form=form, log=log,
                           output_labels=labels, output_info=out["info"], output_axes=out["axis_info"]),
                reference=dict(implementation=implementation, version=", ".join(
                    k + " " + version(k) for k in ("statsmodels", "scikit-learn", "numpy", "scipy", "pandas"))),
                parameters=params, expected=[values], observed=[actual], metric="max_abs",
                tolerance=ATOL, deviation=error, conclusion="pass",
                scope="Complete integer counts. Compare statistics, exact counts, label order, annotations, "
                      "margins and logged parameters. Paired category tables use column order on both axes.",
                limitations="Small deterministic tables. No missing count imputation, survey weights, "
                            "confidence intervals or inference about the adequacy of asymptotic tests.")


def measurement(name, source, run):
    results = []
    for case in CASES:
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert before == (inputs, params)
        results.append(verify(name, case, inputs, params, result))
    assert results[0]["observed"] == results[2]["observed"]
    return dict(source_sha256=sha256(source).hexdigest(), cases=results)


def _prepare(name, root):
    stage = root / "stage"
    stage.mkdir(parents=True)
    meta = operator_declaration(library.declaration(name, root, stage), library.LIBRARY)
    raw = (stage / name / "operator.py").read_bytes()
    assert raw == library.source(name)
    pair = meta, raw.decode()
    interpreter.check_trusted({("operonsi-agreement", "1.0.0", "agreement." + name): pair})
    data = root / "data"
    data.mkdir()
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(root / "cache", meta, data)
    runtime = interpreter._verify_environment(env, meta, pair[1], 30)
    assert meta["python_runtime"]["version"] == ".".join(map(str, runtime))
    return meta, raw, lambda inputs, params: interpreter._run(env, pair, inputs, params)


@pytest.fixture
def agreement_runtime(name, tmp_path):
    with TemporaryDirectory(dir=tmp_path) as temp:
        yield _prepare(name, Path(temp))


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_agreement_reference(name, agreement_runtime, record_property):
    pytest.importorskip("statsmodels.stats.inter_rater")
    pytest.importorskip("sklearn.metrics")
    meta, source, run = agreement_runtime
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
    record_property("agreement", validation.canonical(dict(name=name, **result)).decode())


def invalid_inputs(name, run):
    failures = {}

    def reject(label, reason, change):
        inputs, params = fixture(name, "ordered")
        form = inputs["form"]
        change(form, form["info"], form["data"], params)
        with pytest.raises(ValueError, match=reason) as exc:
            run(inputs, params)
        failures[label] = str(exc.value).splitlines()[-1]

    reject("absent_row_key", "unencoded row", lambda f, i, d, p: p.update(row_key="missing"))
    reject("duplicate_id", "unique nonempty", lambda f, i, d, p: i["sid"].__setitem__(1, i["sid"][0]))
    reject("empty_id", "unique nonempty", lambda f, i, d, p: i["sid"].__setitem__(1, " "))
    reject("encoded_id", "unencoded row", lambda f, i, d, p: i["encoders"]["sample"].update(sid={}))
    reject("encoded_value", "unencoded row", lambda f, i, d, p: i["encoders"].update(feature={"001": {}}))
    reject("short_axis", "axis annotations", lambda f, i, d, p: i["group"].pop())
    reject("labels", "Invalid labels", lambda f, i, d, p: f["labels"]["feature"].update({"001": 1}))
    reject("wrong_axis", "sample and feature", lambda f, i, d, p: f["dims"].__setitem__(0, "absent"))
    reject("ragged", "rectangular", lambda f, i, d, p: d[-1].pop())
    reject("no_marker", "missing_code", lambda f, i, d, p: i.pop("missing_code"))
    reject("wrong_marker", "missing_code", lambda f, i, d, p: i.update(missing_code=-1))
    reject("no_counts", "representation", lambda f, i, d, p: i.pop("representation"))
    reject("scaled", "representation", lambda f, i, d, p: i.update(representation="scaled"))
    for key in ("transform", "method", "normal_score", "lower", "upper", "alphabet", "ploidy"):
        reject(key, "Conflicting", lambda f, i, d, p: i.update({key: "unknown"}))
    for value in (None, True, -1, 1.2, 2**53):
        reject("cell_" + str(value), "integer counts", lambda f, i, d, p: d[1].__setitem__(0, value))
    reject("unsafe_total", "Table total", lambda f, i, d, p: d[0].__setitem__(0, 2**53-1))
    if name in SQUARE:
        reject("mismatch", "match exactly", lambda f, i, d, p: i["sid"].__setitem__(0, "01"))
    if name in (STUART, BHAPKAR):
        reject("diagonal", "Singular", lambda f, i, d, p: d.__setitem__(slice(None), np.eye(3, dtype=int).tolist()))
        reject("disconnected", "Singular", lambda f, i, d, p: d.__setitem__(
            slice(None), [[1, 0, 0], [0, 5, 8], [0, 2, 3]]))
        reject("empty", "Empty", lambda f, i, d, p: d.__setitem__(slice(None), [[0]*3]*3))
        reject("size", "at most 64", lambda f, i, d, p: f.update(_form(
            [[1]*65]*65, list(map(str, range(65))), list(map(str, range(65))))["form"]))
    if name == COHEN:
        reject("unknown_weight", "linear or quadratic", lambda f, i, d, p: p.update(weights="proportional"))
        reject("no_variation", "disagreement", lambda f, i, d, p: d.__setitem__(
            slice(None), [[1, 0, 0], [0, 0, 0], [0, 0, 0]]))
    if name == FLEISS:
        reject("one_rater", "same number", lambda f, i, d, p: d.__setitem__(slice(None), [[1, 0, 0]]*6))
        reject("unequal", "same number", lambda f, i, d, p: d[0].__setitem__(0, 2))
        reject("one_category", "disagreement", lambda f, i, d, p: d.__setitem__(slice(None), [[4, 0, 0]]*6))
        reject("unknown_method", "fleiss or randolph", lambda f, i, d, p: p.update(method="other"))
    if name == Q:
        reject("two_conditions", "three paired", lambda f, i, d, p: f.update(_form(
            [[0, 1], [1, 1]], ["a", "b"], ["A", "B"])["form"]))
        reject("nonbinary", "binary", lambda f, i, d, p: d[0].__setitem__(1, 2))
        reject("no_changes", "within-subject", lambda f, i, d, p: d.__setitem__(slice(None), [[1]*3]*len(d)))
    return failures


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_invalid_agreement(name, agreement_runtime, record_property):
    _, _, run = agreement_runtime
    failures = invalid_inputs(name, run)
    record_property("agreement_rejections", json.dumps(dict(name=name, rejected=failures)))


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_varied_agreement_tables(name, agreement_runtime, record_property):
    pytest.importorskip("statsmodels.stats.inter_rater")
    pytest.importorskip("sklearn.metrics")
    _, raw, run = agreement_runtime
    checks = []
    for j in range(12):
        rng = np.random.default_rng(3100 + j)
        k = 3 + j
        params = dict(row_key="sid")
        cols = [f"c{i}" for i in range(k)]
        if name in SQUARE:
            data = rng.integers(1, 30, (k, k))
            ids = cols
            if name == COHEN:
                params["weights"] = ("linear", "none", "quadratic")[j % 3]
        elif name == FLEISS:
            data = rng.multinomial(j + 3, rng.dirichlet(np.ones(k)), size=24 + j)
            ids = [f"s{i}" for i in range(len(data))]
            params["method"] = "fleiss" if j % 2 else "randolph"
        else:
            data = rng.integers(0, 2, size=(20 + j, k))
            ids = [f"s{i}" for i in range(len(data))]
        order = rng.permutation(len(data))
        inputs = _form(data[order].tolist(), [ids[i] for i in order], cols, j % 3 == 0)
        result = run(inputs, params)
        checks.append(verify(name, "seed_" + str(3100 + j), inputs, params, result))
    record_property("additional_agreement", validation.canonical(dict(
        name=name, source_sha256=sha256(raw).hexdigest(), cases=checks, acceptance=False)).decode())
