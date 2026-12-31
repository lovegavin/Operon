"""Historical table wrappers only. See docs/protocol/operator.md for current operator validation."""

from copy import deepcopy
import csv
from importlib.metadata import version
import json
import os
from pathlib import Path
import warnings

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


POISSON, NB, GAMMA, IG = (
    "poisson_regression", "negative_binomial_regression", "gamma_regression", "inverse_gaussian_regression")
COUNTS = (POISSON, NB)
METHODS = {POISSON: "Poisson GLM", NB: "negative binomial NB2", GAMMA: "Gamma GLM", IG: "Inverse Gaussian GLM"}
X, Y, Z, GROUP = "001", "响应", "1", "组别"
CASES = ("complete", "transpose", "reordered", "single", "categorical", "missing_y", "missing_x",
         "missing_group", "unused_missing", "renamed", "reverse_terms", "negative", "fraction_or_zero",
         "unknown_axis", "unknown_y", "unknown_x", "empty", "one_level", "singular", "too_short", "iteration")
REJECTIONS = dict(unknown_axis="expected dims", unknown_y="not found", unknown_x="not found",
                  empty="non-empty list", one_level="only one level", singular="rank deficient",
                  too_short="observations")
TOLERANCES = {"data": [1e-8, 7e-8], "info": [5e-10, 1e-10], "log": [5e-10, 1e-10]}


def _inputs(name, case):
    n = 4 if case == "too_short" else 72
    i = np.arange(n)
    x = ((i * 17) % 73 - 36) / 19
    z = ((i * 11) % 29 - 14) / 13
    group = (i * 5 + 1) % 3
    y = ((i * 13) % 9 + 1) * (1.5 + 0.2 * x - 0.1 * z)
    if name in COUNTS:
        y = np.where(i % 5 == 0, 0., np.ceil(y + ((i * 17) % 7) ** 2 / 3))
    data = np.column_stack((z, y, group, x))
    ids = ["001", "1", "甲"] + [f"r{k}" for k in range(3, n)]
    p = dict(response_label=Y, predictors=[X, Z], output="checked")
    if name == IG:
        p["confidence"] = 0.90 if case == "reverse_terms" else 0.95
    if case == "reordered":
        ids.reverse()
        data = data[::-1].copy()
    if case == "single":
        p["predictors"] = [Z]
    if case in ("categorical", "missing_group", "one_level"):
        p.update(predictors=[GROUP, X], categorical=[GROUP])
    if case == "reverse_terms":
        p["predictors"].reverse()
    if case.startswith("missing_") or case == "unused_missing":
        col = {"missing_x": 3, "missing_y": 1, "missing_group": 2, "unused_missing": 2}[case]
        data[[2, 9, 17, 24], col] = np.nan
    if case == "negative":
        data[0, 1] = -1.0
    if case == "fraction_or_zero":
        data[3, 1] = 1.5 if name in COUNTS else 0.0
    if case == "unknown_y":
        p["response_label"] = "absent"
    if case == "unknown_x":
        p["predictors"] = ["absent"]
    if case == "unknown_axis":
        p["sample_dim"] = "absent"
    if case == "empty":
        p["predictors"] = []
    if case == "one_level":
        data[:, 2] = 0
    if case == "singular":
        data[:, 0] = data[:, 3] * 2
    if case == "iteration":
        p["maxiter"] = 1
    columns = [Z, Y, GROUP, X]
    f = _matrix(data, ids, "feature", columns, case == "transpose")
    if case == "renamed":
        p.update(sample_dim="row", feature_dim="column")
        f.dims = ["row", "column"]
        f.labels = {"row": f.labels["sample"], "column": f.labels["feature"]}
        f.axis_info = {"row": ["origin"]}
    return f, p, dict(zip(columns, data.T, strict=True))


def _reference(name, params, columns):
    from statsmodels.discrete.discrete_model import NegativeBinomial
    from statsmodels.genmod import families
    from statsmodels.genmod.generalized_linear_model import GLM

    selected = [Y, *params["predictors"]]
    keep = np.isfinite(np.stack([columns[k] for k in selected])).all(axis=0)
    y = columns[Y][keep]
    design, names = [np.ones(len(y))], ["Intercept"]
    for key in params["predictors"]:
        values = columns[key][keep]
        if key == GROUP:
            levels = sorted(set(values))
            assert levels == list(range(len(levels)))
            design.extend(values == j for j in levels[1:])
            names.extend([f"{GROUP}_{j}" for j in levels[1:]])
        else:
            design.append(values)
            names.append(key)
    matrix = np.column_stack(design)
    assert np.linalg.matrix_rank(matrix) == len(names)
    iterations = params.get("maxiter", 200)
    if name == NB:
        result = NegativeBinomial(y, matrix, loglike_method="nb2").fit(maxiter=iterations, disp=False)
        converged = bool(result.mle_retvals["converged"])
    else:
        family = {POISSON: families.Poisson, GAMMA: families.Gamma, IG: families.InverseGaussian}[name]
        result = GLM(y, matrix, family=family(link=families.links.Log())).fit(maxiter=iterations, disp=False)
        converged = bool(result.converged)
    size = len(names)
    params_fit, se = result.params[:size], result.bse[:size]
    ci = result.conf_int(alpha=1.0 - params.get("confidence", 0.95))[:size]
    stats = ["coef", "se", "z", "P", "CI_low", "CI_high"]
    numbers = [params_fit, se, result.tvalues[:size], result.pvalues[:size], *ci.T, np.exp(params_fit)]
    info = dict(missing_code=None, method=METHODS[name], terms=names, n=len(y), aic=float(result.aic))
    log = dict(terms=names, n=len(y), aic=float(result.aic), coef=params_fit.tolist(),
               se=se.tolist(), p=result.pvalues[:size].tolist())
    if name != IG:
        info["llf"] = log["llf"] = float(result.llf)
    if name in COUNTS:
        axis = "term"
        stats.extend(["rate_ratio", "RR_CI_low", "RR_CI_high"])
        numbers.extend(np.exp(ci).T)
        log["rate_ratio"] = np.exp(params_fit).tolist()
        if name == NB:
            info["alpha"] = log["alpha"] = float(result.params[-1])
    else:
        axis = "row"
        stats.append("exp_coef")
        info.update(family="Gamma" if name == GAMMA else "InverseGaussian", link="log")
        info["deviance"] = log["deviance"] = float(result.deviance)
        if name == IG:
            info["confidence"] = params["confidence"]
            info["null_deviance"] = log["null_deviance"] = float(result.null_deviance)
    labels = {axis: {k: i for i, k in enumerate(names)}, "statistic": {k: i for i, k in enumerate(stats)}}
    expected = dict(data=np.column_stack(numbers).tolist(), dims=[axis, "statistic"], labels=labels,
                    info=info, axis_info={}, dtype="float32")
    return dict(form=expected, log=log), dict(rows=np.flatnonzero(keep).tolist(), matrix=matrix.tolist(),
                                              converged=converged, maxiter=iterations)


def _compare(expected, actual):
    errors = []

    def visit(path, a, b):
        if isinstance(a, dict):
            assert set(a) == set(b)
            for key, value in a.items():
                visit(path + [key], value, b[key])
        elif isinstance(a, list):
            for j, (x, y) in enumerate(zip(a, b, strict=True)):
                visit(path + [j], x, y)
        elif type(a) is float:
            assert type(b) is float and np.isfinite(a) and np.isfinite(b)
            atol, rtol = TOLERANCES[path[1] if path[0] == "form" else "log"]
            diff = abs(a - b)
            assert diff <= atol + rtol * abs(a), (path, a, b)
            errors.append(dict(path=path, absolute=diff, relative=diff / abs(a) if a else None))
        else:
            assert type(a) is type(b) and a == b, (path, a, b)

    visit([], expected, actual)
    assert errors
    return errors


def _observe(step, form, params):
    ctx = _Context(**deepcopy(params))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            step.run(ctx, [form])
        except StepError as exc:
            assert not ctx
            result = dict(exception=type(exc).__name__, reason=str(exc))
        else:
            assert list(ctx) == ["checked"]
            result = dict(form=_snapshot(ctx["checked"]), log=step.export(ctx))
    assert ctx.step_params == params and not ctx.metadata
    return result, [str(item.message) for item in caught]


def _public(name):
    from public_table_pins import DATA_COMMIT, FILES

    dataset = "InsectSprays" if name in COUNTS else "trees"
    path = Path(os.environ["OPERONSI_PUBLIC_INPUTS"]) / (dataset + ".csv")
    n, digest = FILES[dataset]
    assert _sha(path) == digest
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == n
    ids = [r["rownames"] for r in rows]
    params = dict(output="checked", response_label=Y)
    source = dict(dataset=dataset, repository="vincentarelbundock/Rdatasets", commit=DATA_COMMIT,
                  sha256=digest, rows=n, selection="all rows in original file order")
    if name in COUNTS:
        levels = sorted({r["spray"] for r in rows})
        assert levels == list("ABCDEF")
        source.update(mapping={GROUP: "spray", Y: "count"}, levels=levels)
        columns = {GROUP: [levels.index(r["spray"]) for r in rows], Y: [int(r["count"]) for r in rows]}
        params.update(predictors=[GROUP], categorical=[GROUP])
    else:
        fields = {Z: "Height", Y: "Volume", X: "Girth"}
        source.update(mapping=fields)
        columns = {k: [float(r[field]) for r in rows] for k, field in fields.items()}
        params["predictors"] = [X, Z]
        if name == IG:
            params["confidence"] = 0.95
    data = np.asarray(list(columns.values()), dtype=float)
    return (_matrix(data.T, ids, "feature", list(columns), True), params,
            dict(zip(columns, data, strict=True)), source)


@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("case", [*CASES, pytest.param("public", marks=pytest.mark.skipif(
    not os.getenv("OPERONSI_PUBLIC_INPUTS"), reason="Requires pinned public R tables"))])
def test_source_glm_tables(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    step.name = name
    if case == "public":
        form, params, columns, provenance = _public(name)
    else:
        form, params, columns = _inputs(name, case)
        provenance = "Deterministic artificial numeric table, unique IDs, full or transposed."
    original = _snapshot(form)
    files = ["_stats21_common"]
    if name in COUNTS:
        files.extend(["_count_common", "_ext_common"])
    directory = (SEED / proof["source"]).parent
    reference = "statsmodels.discrete.discrete_model.NegativeBinomial" if name == NB else (
        "statsmodels.genmod.generalized_linear_model.GLM with log link")
    proof.update(test_sha256=_sha(Path(__file__)), case=case, parameters=deepcopy(params),
                 input=original, environment=isolated_runtime, tolerance=TOLERANCES,
                 helper_sha256={k: _sha(directory / (k + ".py")) for k in files},
                 reference=reference, versions={k: version(k) for k in ("numpy", "statsmodels", "pandas", "scipy")},
                 provenance=provenance,
                 metric="Absolute error <= atol + rtol * abs(reference). Compare names, positions and n exactly. "
                        "Use complete rows for selected columns. Check invalid count support and convergence.",
                 limitations="Historical source only. No offset, weights, alternative parameterizations, "
                             "general missingness policy, protocol acceptance or production use.")
    reason = REJECTIONS.get(case)
    if case in ("negative", "fraction_or_zero"):
        reason = "nonnegative integer counts" if name in COUNTS else "strictly positive"
    if reason:
        expected = dict(reject=reason)
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            expected, settings = _reference(name, params, columns)
        proof["conditions"] = settings
        assert settings["converged"] == (case != "iteration")
    actual, notes = _observe(step, form, params)
    assert _snapshot(form) == original
    if case == "iteration":
        reason = "did not converge"
        proof["unconverged_reference"] = expected
        expected = dict(reject=reason)
        retry = dict(params, maxiter=200)
        full, conditions = _reference(name, retry, columns)
        assert conditions["converged"]
        assert conditions["matrix"] == settings["matrix"] and conditions["rows"] == settings["rows"]
        control, _ = _source(name)
        control.name = name
        result, _ = _observe(control, form, retry)
        assert _snapshot(form) == original
        proof["retry"] = dict(parameters=retry, conditions=conditions, expected=full,
                              observed=result, errors=_compare(full, result))
    if reason:
        assert actual["exception"] == "StepError" and reason in actual["reason"]
    else:
        proof["errors"] = _compare(expected, actual)
    proof.update(expected=expected, observed=actual, conclusion="rejected" if reason else "pass", warnings=notes)
    record_property("source_glm", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))
