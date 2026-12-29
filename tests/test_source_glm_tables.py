"""Historical table wrappers only. See docs/protocol/operator.md for current operator validation."""

from copy import deepcopy
from importlib.metadata import version
import json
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
            assert set(values) == {0., 1., 2.}
            design.extend([values == 1, values == 2])
            names.extend([GROUP + "_1.0", GROUP + "_2.0"])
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
    info = dict(method=METHODS[name], terms=names, n=len(y), aic=float(result.aic))
    log = dict(terms=names, n=len(y), aic=float(result.aic), coef=params_fit.tolist(),
               se=se.tolist(), p=result.pvalues[:size].tolist())
    if name != IG:
        info["llf"] = log["llf"] = float(result.llf)
    if name in COUNTS:
        axis = "term"
        info["missing_code"] = None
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
        except (StepError, np.linalg.LinAlgError) as exc:
            assert not ctx
            result = dict(exception=type(exc).__name__, reason=str(exc))
        else:
            assert list(ctx) == ["checked"]
            result = dict(form=_snapshot(ctx["checked"]), log=step.export(ctx))
    assert ctx.step_params == params and not ctx.metadata
    return result, [str(item.message) for item in caught]


@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("case", CASES)
def test_source_glm_tables(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    step.name = name
    form, params, columns = _inputs(name, case)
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
                 provenance="Deterministic artificial numeric table, unique IDs, full or transposed.",
                 metric="Absolute error <= atol + rtol * abs(reference). Compare names, positions and n exactly. "
                        "Use complete rows for selected columns. Check invalid count support and convergence.",
                 limitations="Historical source only. No offset, weights, alternative parameterizations, "
                             "general missingness policy, protocol acceptance or production use.")
    issue = None
    expected = None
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
    if reason:
        if name in COUNTS and case in ("negative", "fraction_or_zero"):
            assert "form" in actual
            issue = "silently_removed_negative" if case == "negative" else "fractional_count"
            assert actual["log"]["n"] == len(form.info["origin"]) - (case == "negative")
            # Separately identify the subset used by an out-of-scope fit.
            if case == "negative":
                remaining = {k: v[1:] for k, v in columns.items()}
                subset, detail = _reference(name, params, remaining)
                assert detail["converged"]
                proof["subset"] = dict(kept_rows=list(range(1, 72)), reference=subset,
                                       errors=_compare(subset, actual))
        else:
            assert actual["exception"] == "StepError" and reason in actual["reason"]
    elif case in ("missing_x", "missing_group") and name not in COUNTS:
        if case == "missing_x":
            assert actual["exception"] == "LinAlgError" and "SVD" in actual["reason"]
            issue = "rank_before_missing_filter"
        else:
            assert actual["log"]["n"] == 72 and "组别_nan" in actual["log"]["terms"]
            issue = "missing_category_became_level"
        ids = settings["rows"]
        clean = _matrix(form.data[ids], [form.info["origin"][i] for i in ids], "feature", [Z, Y, GROUP, X], False)
        control, _ = _source(name)
        control.name = name
        before = _snapshot(clean)
        result, _ = _observe(control, clean, params)
        assert _snapshot(clean) == before
        proof["control"] = dict(input=before, observed=result, errors=_compare(expected, result))
    else:
        proof["errors"] = _compare(expected, actual)
        if case == "iteration":
            assert not settings["converged"] and "converged" not in actual["log"]
            issue = "unmarked_nonconvergence"
            retry = dict(params, maxiter=200)
            full, conditions = _reference(name, retry, columns)
            assert conditions["converged"]
            assert conditions["matrix"] == settings["matrix"] and conditions["rows"] == settings["rows"]
            control, _ = _source(name)
            control.name = name
            result, _ = _observe(control, form, retry)
            assert _snapshot(form) == original and result["log"]["coef"] != actual["log"]["coef"]
            proof["retry"] = dict(parameters=retry, conditions=conditions, expected=full,
                                  observed=result, errors=_compare(full, result))
    state = "discrepancy" if issue else ("rejected" if reason else "pass")
    proof.update(expected=expected, observed=actual, conclusion=state, issue=issue, warnings=notes)
    record_property("source_glm", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))
