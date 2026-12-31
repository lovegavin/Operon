"""Direct OLS comparisons for docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pytest

import influence_reference
from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_diagnostics_library as library
from scripts.check_form_info import check_writes


CASES = ("complete", "transpose", "reversed", "missing_x", "missing_y", "mixed", "univariate", "iris")
ATOL = 5e-9


def fixture(name, case):
    # Reproduce the missing-predictor inputs in test_source_regression_diagnostics.
    i = np.arange(24, dtype=float)
    x, z = ((7 * i) % 24 - 11) / 6, ((11 * i) % 29 - 14) / 7
    y = (x - 2 * z) / 5 + ((i * i + 5 * i) % 19 - 9) * (1 + x / 5) / 8
    rows = np.column_stack([x, y, z]).tolist()
    names = ["001", "响应", "1"]
    ids = ["001", "1", "s,3", "甲"] + [f"s{n}" for n in range(4, 24)]
    response = names[1]
    dims = ["sample", "feature"]
    if case == "iris":
        ids, names, rows = influence_reference.fixture("iris")
        response = names[1]
    if case in ("missing_x", "missing_y"):
        for j in (1, 5, 8, 13):
            rows[j][int(case == "missing_y")] = None
    if case == "mixed":
        rows[0][2] = rows[0][1] = rows[4][0] = rows[-1][1] = None
        names = names[1:] + names[:1]
        rows = [r[1:] + r[:1] for r in rows]
    if case == "univariate":
        names, rows = names[:2], [row[:2] for row in rows]
    if case == "reversed":
        ids.reverse()
        rows.reverse()
    if case == "transpose":
        dims.reverse()
        names.reverse()
        rows = [list(row) for row in zip(*(r[::-1] for r in rows), strict=True)]
    params = dict(response=response, sample_key="sid")
    if name == "breusch_godfrey":
        params["lags"] = 3 if case == "transpose" else 1
    if name == "reset_test":
        params["power"] = 3 if case == "reversed" else 2
    labels = dict(sample={str(i): i for i in range(len(ids))},
                  feature={key: i for i, key in reversed(list(enumerate(names)))})
    form = dict(dims=dims, data=rows, labels=labels, axis_info=dict(sample=["sid", "batch"]),
                info=dict(missing_code=None, sid=ids, batch=["A"] * len(ids), note="unrelated",
                          encoders={"sample": {"batch": {"first": 0}}}))
    return {"form": form}, params


def reference(name, y, x, params):
    from statsmodels.regression.linear_model import OLS
    from statsmodels.stats import diagnostic

    model = OLS(y, x, missing="raise").fit()
    if name == "reset_test":
        test = diagnostic.linear_reset(model, power=params["power"], test_type="fitted", use_f=True)
        return "linear_reset", [float(test.statistic), float(test.pvalue), int(test.df_num),
                                int(test.df_denom), len(y)]
    if name == "breusch_godfrey":
        df, method = params["lags"], "acorr_breusch_godfrey"
        test = diagnostic.acorr_breusch_godfrey(model, nlags=df)[:4]
        residual_df = int(model.df_resid) - df
    elif name == "breusch_pagan":
        df, method = int(model.df_model), "het_breuschpagan"
        test = diagnostic.het_breuschpagan(model.resid, x, robust=True)
        residual_df = int(model.df_resid)
    else:
        assert name == "white_test"
        aux = np.column_stack([x[:, i] * x[:, j] for i in range(x.shape[1]) for j in range(i + 1)])
        df, method = int(np.linalg.matrix_rank(aux)) - 1, "het_white"
        assert df == aux.shape[1] - 1
        test = diagnostic.het_white(model.resid, x)
        residual_df = len(y) - df - 1
    lm, prob, stat, fp = map(float, test)
    return method, [stat, fp, df, residual_df, len(y), lm, prob]


def verify(name, case, inputs, params, result):
    form = inputs["form"]
    features = form["labels"]["feature"]
    names = sorted(features, key=features.get)
    response = names.index(params["response"])
    predictors = [s for s in names if s != params["response"]]
    rows = np.array(form["data"], dtype=float)
    if form["dims"][0] == "feature":
        rows = rows.T
    keep = np.isfinite(rows).all(axis=1)
    ids = np.array(form["info"][params["sample_key"]])
    y = rows[keep, response]
    x = np.column_stack([np.ones(len(y)), np.delete(rows[keep], response, axis=1)])
    method, expected = reference(name, y, x, params)
    headings = ["f_statistic", "f_p", "df_num", "df_denom", "n"]
    if name != "reset_test":
        headings += ["lm_statistic", "lm_p"]
    assert result.keys() == {"form", "summary"}
    log = dict(n=len(y), parameters=params, predictors=predictors,
               included_ids=ids[keep].tolist(), excluded_ids=ids[~keep].tolist())
    assert result["summary"] == log
    out = result["form"]
    layout = dict(sample={"fit": 0}, feature={k: i for i, k in enumerate(headings)})
    actual, = out["data"]
    assert out == dict(dims=["sample", "feature"], data=[actual], labels=layout,
                       info=dict(missing_code=None), axis_info={})
    check_writes(out)
    assert actual[2:5] == expected[2:5] and all(type(z) is int for z in actual[2:5])
    error = validation._difference(expected, actual)
    assert error <= ATOL, (case, name, expected, actual, error)
    source = ("UCI Iris 10.24432/C56C76, bezdekIris.data, four measurements in file order"
              if case == "iris" else "Fixed synthetic unweighted regression, " + case)
    return dict(input=dict(source=source, form=form, log=log, output_labels=layout,
                           output_info=out["info"], output_axes=out["axis_info"]),
                reference=dict(implementation="statsmodels.stats.diagnostic." + method,
                               version=", ".join(k + " " + version(k) for k in ("statsmodels", "numpy", "scipy"))),
                parameters=params, expected=[expected], observed=[actual], metric="max_abs",
                tolerance=ATOL, deviation=error, conclusion="pass",
                scope="OLS with intercept and complete rows in input order. Check all statistics, probabilities, "
                      "degrees of freedom, sample IDs, metadata and exclusions.",
                limitations="Small unweighted full-rank designs. Numerical comparison only. File order alone "
                            "does not justify serial inference. No causal or large-scale accuracy claim.")


def measurement(name, source, run):
    results = []
    for case in CASES:
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert before == (inputs, params)
        results.append(verify(name, case, inputs, params, result))
    return dict(source_sha256=sha256(source).hexdigest(), cases=results)


def _prepare(name, root):
    stage = root / "stage"
    stage.mkdir(parents=True)
    meta = operator_declaration(library.declaration(name, root, stage), library.LIBRARY)
    raw = (stage / name / "operator.py").read_bytes()
    assert raw == library.source(name)
    pair = meta, raw.decode()
    interpreter.check_trusted({("operonsi-diagnostics", "1.0.0", "diagnostics." + name): pair})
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
def diagnostic_runtime(name, tmp_path):
    # Release the copied asset and uncompressed interpreter after each test, including on failure.
    with TemporaryDirectory(dir=tmp_path) as temp:
        yield _prepare(name, Path(temp))
    assert not Path(temp).exists()


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_diagnostics_reference(name, diagnostic_runtime, record_property):
    pytest.importorskip("statsmodels.stats.diagnostic")
    meta, source, run = diagnostic_runtime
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
    record_property("diagnostics", validation.canonical(dict(name=name, **result)).decode())


def invalid_inputs(name, run):
    failures = {}

    def reject(label, reason, change, case="complete"):
        inputs, params = fixture(name, case)
        f = inputs["form"]
        change(f, f["info"], f["data"], params)
        with pytest.raises(ValueError, match=reason) as exc:
            run(inputs, params)
        failures[label] = str(exc.value).splitlines()[-1]

    reject("response", "Choose a response", lambda f, i, d, p: p.update(response="absent"))
    reject("duplicate_id", "unique nonempty", lambda f, i, d, p: i["sid"].__setitem__(1, "001"))
    reject("missing_id", "unique nonempty", lambda f, i, d, p: i["sid"].__setitem__(1, None))
    reject("sample_key", "unencoded sample", lambda f, i, d, p: p.update(sample_key="absent"))
    reject("encoded_key", "unencoded sample", lambda f, i, d, p: i["encoders"]["sample"].update(sid={}))
    reject("encoded_x", "unencoded numeric", lambda f, i, d, p: i["encoders"].update(feature={"001": {}}))
    reject("short_axis", "axis annotations", lambda f, i, d, p: i["batch"].pop())
    reject("labels", "Invalid labels", lambda f, i, d, p: f["labels"]["feature"].update({"001": 2}))
    reject("axes", "sample and feature", lambda f, i, d, p: f["dims"].__setitem__(0, "time"))
    reject("ragged", "rectangular", lambda f, i, d, p: d[-1].pop())
    reject("marker", "marker", lambda f, i, d, p: i.pop("missing_code"))
    reject("wrong_marker", "marker", lambda f, i, d, p: i.update(missing_code=-9))
    for key in ("representation", "transform", "method", "normal_score", "lower", "upper", "alphabet", "ploidy"):
        reject(key, "Conflicting", lambda f, i, d, p: i.update({key: "unknown"}))
    reject("short", "degrees of freedom", lambda f, i, d, p: [r.__setitem__(0, None) for r in d[4:]])
    reject("singular", "Rank deficient", lambda f, i, d, p: [r.__setitem__(0, r[2]) for r in d])
    reject("constant_y", "residual variance", lambda f, i, d, p: [r.__setitem__(1, 5) for r in d])
    reject("exact_fit", "residual variance", lambda f, i, d, p: [r.__setitem__(1, r[0] - r[2]) for r in d])
    reject("near_fit", "residual variance", lambda f, i, d, p: [r.__setitem__(1, r[0] + r[1]*1e-14) for r in d])
    if name == "breusch_godfrey":
        for lag in (-1, 0, True, 1.5, 21):
            reject("lags_" + str(lag), "integer lags", lambda f, i, d, p: p.update(lags=lag))
        reject("filtered_df", "integer lags", lambda f, i, d, p: p.update(lags=17), "missing_x")
    if name == "reset_test":
        for power in (1, 4, True, 2.0):
            reject("power_" + str(power), "RESET power", lambda f, i, d, p: p.update(power=power))
    if name == "white_test":
        reject("aux_short", "degrees of freedom", lambda f, i, d, p: [r.__setitem__(0, None) for r in d[6:]])
        reject("aux_rank", "Rank deficient", lambda f, i, d, p: [r.__setitem__(0, int(r[0] > 0)) for r in d])
    if name in ("breusch_pagan", "white_test"):
        def equal_magnitudes(form, info, rows, params):
            for j, row in enumerate(rows):
                row[:] = [j, j + (1, -1, -1, 1)[j % 4]]

        reject("constant_squares", "Constant diagnostic target", equal_magnitudes, "univariate")
    return failures


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_reject_invalid_ols_inputs(name, diagnostic_runtime, record_property):
    _, _, run = diagnostic_runtime
    failures = invalid_inputs(name, run)
    record_property("diagnostics_rejections", json.dumps(dict(name=name, rejected=failures)))


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_varied_designs(name, diagnostic_runtime, record_property):
    pytest.importorskip("statsmodels.stats.diagnostic")
    _, source, run = diagnostic_runtime
    checks = []
    for seed in range(12):
        rng = np.random.default_rng(1910 + seed)
        n, p = 40 + 11 * seed, seed % 4 + 1
        x = rng.normal(size=(n, p))
        y = x @ rng.uniform(-1, 1, p) + rng.normal(size=n) * (1 + np.abs(x[:, -1]))
        rows = np.column_stack([x, y]).tolist()
        names = [f"x{i}" for i in range(p)] + ["y"]
        for index in range(0, n, 13):
            rows[index][index % (p + 1)] = None
        ids = [f"s{i}" for i in range(n)]
        labels = dict(sample={s: i for i, s in enumerate(ids)}, feature={s: i for i, s in enumerate(names)})
        inputs = {"form": dict(dims=["sample", "feature"], data=rows, labels=labels,
                               axis_info={"sample": ["sid"]}, info=dict(missing_code=None, sid=ids))}
        params = dict(response="y", sample_key="sid")
        if name == "breusch_godfrey":
            params["lags"] = 1 + seed % 5
        if name == "reset_test":
            params["power"] = 2 + seed % 2
        result = run(inputs, params)
        check = verify(name, "seed_" + str(1910 + seed), inputs, params, result)
        checks.append(check)
    record_property("additional_diagnostics", validation.canonical(dict(
        name=name, source_sha256=sha256(source).hexdigest(), cases=checks, acceptance=False)).decode())
