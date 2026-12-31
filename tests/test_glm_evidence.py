"""Compare each log-link model with statsmodels under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_glm_library as library
from scripts.check_form_info import check_writes


CASES = ("complete", "transpose", "reordered", "single", "categorical", "missing_y",
         "missing_x", "missing_group", "reverse_terms", "missing_both", "shifted", "distinct")
COUNTS = {"poisson", "negative_binomial"}
TOL = 1e-7
PROB_RTOL = 2e-7
FIELDS = ["coef", "se", "z", "p", "log_p", "ci_low", "ci_high", "exp_coef"]


def _inputs(names, data, ids, params, transpose=False):
    dims = ["sample", "feature"]
    if transpose:
        dims.reverse()
        data = [list(r) for r in zip(*data, strict=True)]
    labels = dict(sample={str(i): i for i in range(len(ids))},
                  feature={k: i for i, k in reversed(list(enumerate(names)))})
    form = dict(dims=dims, labels=labels, data=data, axis_info={"sample": ["sid", "batch"]},
                info=dict(missing_code=None, sid=ids, batch=["B"] * len(ids),
                          encoders={"sample": {"batch": {"B": 0}}}, note="unrelated"))
    return {"form": form}, params


def fixture(name, case):
    # Same response and selected inputs as test_source_glm_tables, in predictor order.
    i = np.arange(72)
    x, z = ((i * 17) % 73 - 36) / 19, ((i * 11) % 29 - 14) / 13
    y = ((i * 13) % 9 + 1) * (1.5 + 0.2 * x - 0.1 * z)
    if name in COUNTS:
        y = np.where(i % 5 == 0, 0., np.ceil(y + ((i * 17) % 7)**2 / 3))
    group = (i * 5 + 1) % 3
    params = dict(response="响应", sample_key="sid", output_key="term")
    names, matrix = ["001", "响应", "1"], [x, y, z]
    if case in ("categorical", "missing_group", "distinct"):
        if case == "distinct":
            group = np.array([-3, 5, 12])[group]
        names, matrix = ["组别", "响应", "001"], [group, y, x]
        params["categorical"] = names[0]
    if case == "reverse_terms":
        names, matrix = names[::-1], matrix[::-1]
        params.update(confidence=0.9, max_iter=150)
    if case == "shifted":
        matrix = [x + 1, y, 3 * z]
        params.update(output_key="回归项", categorical="")
    if case == "single":
        names, matrix = names[1:], matrix[1:]
    rows = np.column_stack(matrix).tolist()
    ids = ["001", "1", "甲"] + [f"r{k}" for k in range(3, len(i))]
    if case == "reordered":
        ids.reverse()
        rows.reverse()
    if case.startswith("missing"):
        for j in [2, 9, 17, 24]:
            rows[j][int(case == "missing_y")] = None
        if case == "missing_both":
            rows[2][1] = rows[4][1] = rows[5][2] = None
    return _inputs(names, rows, ids, params, case == "transpose")


def _reference(name, matrix, y, confidence):
    from scipy.special import log_ndtr
    from statsmodels.discrete.discrete_model import NegativeBinomial
    from statsmodels.genmod import families
    from statsmodels.genmod.generalized_linear_model import GLM

    if name == "negative_binomial":
        model = NegativeBinomial(y, matrix, loglike_method="nb2", missing="raise")
        initial = model.fit(disp=False, method="bfgs", maxiter=300)
        assert initial.mle_retvals["converged"]
        result = model.fit(method="newton", start_params=initial.params.copy(), tol=1e-12, maxiter=100, disp=False)
        assert result.mle_retvals["converged"] and result.params[-1] > 0
        dispersion = float(result.params[-1])
        method = "statsmodels.discrete.discrete_model.NegativeBinomial NB2 MLE, BFGS then Newton"
    else:
        family = {"poisson": families.Poisson, "gamma": families.Gamma,
                  "inverse_gaussian": families.InverseGaussian}[name]
        model = GLM(y, matrix, family=family(link=families.links.Log()), missing="raise")
        result = model.fit(maxiter=500, atol=1e-13, rtol=1e-13, tol_criterion="params")
        assert result.converged
        dispersion = float(result.scale)
        method = "statsmodels.genmod.generalized_linear_model.GLM " + family.__name__ + " log link IRLS"
    q = matrix.shape[1]
    coef = result.params[:q]
    ci = result.conf_int(alpha=1 - confidence)[:q]
    z = result.tvalues[:q]
    lp = np.log(2.) + log_ndtr(-np.abs(z))
    data = np.column_stack([coef, result.bse[:q], z, np.exp(lp), lp, *ci.T, np.exp(coef)])
    assert data.shape == (q, len(FIELDS)) and np.isfinite(data).all()
    return method + " and scipy.special.log_ndtr", data.tolist(), dispersion


def verify(name, case, inputs, params, observed):
    form = inputs["form"]
    table = np.asarray(form["data"], dtype=float)
    if form["dims"][0] == "feature":
        table = table.T
    keep = np.isfinite(table).all(axis=1)
    ids = np.asarray(form["info"][params["sample_key"]])
    features = form["labels"]["feature"]
    predictors = sorted(set(features) - {params["response"]}, key=features.get)
    y = table[keep, features[params["response"]]]
    columns, terms, levels = [np.ones(len(y))], ["Intercept"], []
    for k in predictors:
        values = table[keep, features[k]]
        if k == params.get("categorical"):
            levels = np.unique(values).astype(int).tolist()
            columns.extend((values == n) for n in levels[1:])
            terms.extend(f"{k}[{n}]" for n in levels[1:])
        else:
            columns.append(values)
            terms.append(k)
    matrix = np.column_stack(columns)
    assert np.linalg.matrix_rank(matrix) == len(terms)
    confidence = params.get("confidence", 0.95)
    method, expected, dispersion = _reference(name, matrix, y, confidence)
    assert observed.keys() == {"form", "summary"}
    output, log = observed["form"], observed["summary"]
    underflow = [terms[j] for j, row in enumerate(expected) if row[3] == 0]
    limit = params.get("max_iter", 200)
    assert type(log["iterations"]) is int and 0 < log["iterations"] <= limit
    assert log["converged"] is True
    assert log == dict(family=name, link="log", parameters=params, predictors=predictors, terms=terms, levels=levels,
                       n=len(y), included_ids=ids[keep].tolist(), excluded_ids=ids[~keep].tolist(),
                       converged=True, iterations=log["iterations"], max_iter=limit, confidence=confidence,
                       p_underflow=underflow, dispersion=log["dispersion"])
    key = params["output_key"]
    layout = dict(sample={s: j for j, s in enumerate(terms)}, feature={s: j for j, s in enumerate(FIELDS)})
    assert output == dict(dims=["sample", "feature"], data=output["data"], labels=layout,
                          axis_info={"sample": [key]}, info={"missing_code": None, key: terms})
    check_writes(output, selected=[key])
    actual, baseline = [], []
    for term, ref, row in zip(terms, expected, output["data"], strict=True):
        assert len(row) == len(FIELDS) and all(type(v) is float and math.isfinite(v) for v in row if v is not None)
        if term in underflow:
            assert row[3] is None and math.exp(row[4]) == 0
            ref = ref[:3] + ref[4:]
            row = row[:3] + row[4:]
        else:
            assert 0 < row[3] <= 1 and math.isclose(row[3], ref[3], rel_tol=PROB_RTOL)
        actual.append(row)
        baseline.append(ref)
    actual.append([log["dispersion"], log["n"]])
    baseline.append([dispersion, len(y)])
    error = validation._difference(baseline, actual)
    assert error <= TOL, (name, case, error, baseline, actual)
    return dict(input=dict(source="Deterministic unweighted numeric table, " + case, form=form, terms=terms,
                           included_ids=log["included_ids"], excluded_ids=log["excluded_ids"], levels=levels,
                           output_labels=layout, output_info=output["info"], output_axes=output["axis_info"],
                           null_p_terms=underflow, converged=True, iterations=log["iterations"], max_iter=limit),
                parameters=params, reference=dict(implementation=method,
                    version=", ".join(k + " " + version(k) for k in ("statsmodels", "numpy", "scipy"))),
                expected=baseline, observed=actual, metric="max_abs", tolerance=TOL, deviation=error,
                conclusion="pass", scope="Complete rows, intercept, log link. One row per term in output order. "
                "Omit a null p only below binary64 range, check log_p and its mask. Positive p relative tolerance "
                "2e-7. Final row gives dispersion (alpha for NB2) and sample count. Check labels and IDs exactly.",
                limitations="Unweighted full rank only. No offsets, robust covariance, dependence or inference "
                            "on excluded samples. Synthetic comparisons do not assess model suitability.")


def measurement(name, source, run):
    results = []
    for case in CASES:
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == before
        results.append(verify(name, case, inputs, params, result))
    return dict(source_sha256=sha256(source).hexdigest(), cases=results)


def invalid_inputs(name, run):
    failures = {}

    def reject(label, reason, change, case="complete"):
        data, params = fixture(name, case)
        f = data["form"]
        change(f, f["info"], f["data"], params)
        before = deepcopy((data, params))
        with pytest.raises(ValueError, match=reason) as exc:
            run(data, params)
        assert before == (data, params)
        failures[label] = str(exc.value).splitlines()[-1]

    reject("iteration", "did not converge", lambda f, i, d, p: p.update(max_iter=1))
    reject("invalid_count", "integer max_iter", lambda f, i, d, p: p.update(max_iter=True))
    reject("confidence", "Choose confidence", lambda f, i, d, p: p.update(confidence=1))
    reject("unknown_y", "Choose a response", lambda f, i, d, p: p.update(response="unknown"))
    reject("unknown_x", "categorical column", lambda f, i, d, p: p.update(categorical="unknown"))
    reject("missing_parameter", "Supply", lambda f, i, d, p: p.pop("output_key"))
    reject("extra_parameter", "Supply", lambda f, i, d, p: p.update(family="other"))
    reject("empty", "Supply", lambda f, i, d, p: p.update(response=" "))
    reject("unknown_axis", "sample and feature", lambda f, i, d, p: f.update(dims=["time", "feature"]))
    reject("negative", "integer counts|strictly positive", lambda f, i, d, p: d[0].__setitem__(1, -1))
    reject("fraction_or_zero", "integer counts|strictly positive",
           lambda f, i, d, p: d[3].__setitem__(1, 1.5 if name in COUNTS else 0))
    reject("hidden_invalid", "integer counts|strictly positive", lambda f, i, d, p: d[2].__setitem__(1, -1), "missing_x")
    reject("single_category", "two observed", lambda f, i, d, p: [r.__setitem__(0, 2) for r in d], "categorical")
    reject("filtered_category", "two observed",
           lambda f, i, d, p: [r.__setitem__(2, None) for r in d if r[0] != 0], "categorical")
    reject("invalid_category", "integer category", lambda f, i, d, p: p.update(categorical="001"))
    reject("many_categories", "64 regression", lambda f, i, d, p: [r.__setitem__(0, j) for j, r in enumerate(d)],
           "categorical")
    reject("duplicate_id", "unique nonempty", lambda f, i, d, p: i["sid"].__setitem__(0, "1"))
    reject("blank_id", "unique nonempty", lambda f, i, d, p: i["sid"].__setitem__(2, " "), "missing_x")
    reject("encoded_key", "unencoded", lambda f, i, d, p: i["encoders"]["sample"].update(sid={}))
    reject("encoded_x", "unencoded", lambda f, i, d, p: i["encoders"].update(feature={"001": {}}))
    reject("malformed_axis", "axis annotations", lambda f, i, d, p: i["batch"].pop())
    reject("positions", "Invalid labels", lambda f, i, d, p: f["labels"]["feature"].update({"1": 0}))
    reject("ragged", "rectangular", lambda f, i, d, p: d[-1].pop())
    reject("marker", "marker", lambda f, i, d, p: i.pop("missing_code"))
    reject("wrong_marker", "marker", lambda f, i, d, p: i.update(missing_code=-9))
    reject("short", "degrees of freedom", lambda f, i, d, p: [r.__setitem__(0, None) for r in d[4:]])
    reject("singular", "Rank deficient", lambda f, i, d, p: [r.__setitem__(0, 2*r[2]) for r in d])
    reject("constant_x", "Constant", lambda f, i, d, p: [r.__setitem__(0, 2) for r in d])
    reject("constant_y", "nonconstant response", lambda f, i, d, p: [r.__setitem__(1, 3) for r in d])
    reject("conflict", "Conflicting term", lambda f, i, d, p: f["labels"]["feature"].update(
        Intercept=f["labels"]["feature"].pop("001")))
    for key in ("representation", "transform", "method", "normal_score", "lower", "upper", "alphabet", "ploidy"):
        reject(key, "Conflicting", lambda f, i, d, p: i.update({key: "unknown"}))
    for key in ("p", "log_p", "coef", "spot", "total", "transform", "missing_code", "encoders"):
        reject("key_" + key, "non-reserved", lambda f, i, d, p: p.update(output_key=key))
    if name in COUNTS:
        reject("large_count", "integer counts", lambda f, i, d, p: d[0].__setitem__(1, float(2**53)))
        reject("separation", "Rank deficient|did not converge|boundary",
               lambda f, i, d, p: [r.__setitem__(1, 0) for r in d if r[0] == 1], "categorical")
    if name == "negative_binomial":
        reject("underdispersion", "boundary|did not converge",
               lambda f, i, d, p: [r.__setitem__(1, 5 + j % 2) for j, r in enumerate(d)])
    return failures


def varied(name, run, count=16):
    results = []
    for seed in range(count):
        rng = np.random.default_rng(91731 + seed)
        n, p = 90 + 9 * seed, 1 + seed % 5
        x = rng.normal(size=(n, p))
        mu = np.exp(1 + x @ rng.uniform(-0.15, 0.15, p))
        if name == "poisson":
            y = rng.poisson(mu)
        elif name == "negative_binomial":
            size = 0.7 + 0.4 * (seed % 7)
            y = rng.negative_binomial(size, size / (size + mu))
        elif name == "gamma":
            y = rng.gamma(4., mu / 4)
        else:
            y = rng.wald(mu, 20.)
        rows = np.column_stack([x, y]).tolist()
        for j in range(1, n, 13):
            rows[j][j % (p + 1)] = None
        data, params = _inputs([f"x{i}" for i in range(p)] + ["y"], rows, [str(j) for j in range(n)],
                               dict(sample_key="sid", output_key="term", response="y"), bool(seed % 2))
        results.append(verify(name, "seed_" + str(91731 + seed), data, params, run(data, params)))
    return results


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_regression(name, tmp_path, record_property):
    pytest.importorskip("statsmodels.genmod.generalized_linear_model")
    with TemporaryDirectory(dir=tmp_path) as temp:
        root = Path(temp)
        stage, data = root / "stage", root / "data"
        stage.mkdir()
        data.mkdir()
        meta = operator_declaration(library.declaration(name, root, stage), library.LIBRARY)
        raw = (stage / name / "operator.py").read_bytes()
        assert raw == library.source(name)
        pair = meta, raw.decode()
        key = ("operonsi-glm", "1.0.0", "glm." + name)
        interpreter.check_trusted({key: pair})
        receipt = install(data)
        assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
        assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
        env = interpreter._prepare(root / "cache", meta, data)
        assert interpreter._verify_environment(env, meta, pair[1], 30) == (3, 12, 16)

        def run(inputs, params):
            return interpreter._run(env, pair, inputs, params)

        live = measurement(name, raw, run)
        saved = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
        assert live["source_sha256"] == saved["source_sha256"]
        for old, new in zip(saved["cases"], live["cases"], strict=True):
            validation._case(new, meta)
            for field in ("input", "parameters", "metric", "tolerance", "scope", "limitations", "conclusion"):
                assert old[field] == new[field]
            assert old["reference"]["implementation"] == new["reference"]["implementation"]
            for field in ("expected", "observed"):
                assert validation._difference(old[field], new[field]) <= TOL
        record_property("glm", validation.canonical(dict(name=name, measured=live, runtime=receipt["sha256"],
                        rejected=invalid_inputs(name, run), varied=varied(name, run), acceptance=False)).decode())
    assert not Path(temp).exists()
