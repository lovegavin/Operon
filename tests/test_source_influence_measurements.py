"""Measure historical source, without authorizing it as an operator under docs/protocol/operator.md."""

from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pytest

import influence_reference as ref
from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _indexed, _matrix, _snapshot


def _expected(name, expected, names, ids):
    y, predictors = names[1], names[:1] + names[2:]
    n, p = len(ids), len(names)
    summary = dict(n=n, p=p, response=y)
    info = dict(missing_code=None, response=y, predictors=predictors, p=p)
    values = np.asarray(expected)
    dtype = "float64" if name in ("press", "standardized_residuals", "studentized_residuals") else "float32"
    fields = [name.removesuffix("s") if name.endswith("residuals") else name]
    dims = ["sample", "metric"]
    if name == "press":
        dims, ids = ["metric", "statistic"], ["press"]
        fields = ["press", "press_rmse", "n", "p"]
        info.pop("p")
        summary.update(press=expected[0][0], press_rmse=expected[0][1])
    elif name == "covratio":
        info["n"] = n
        summary.update(predictors=predictors, min_covratio=float(values.min()), max_covratio=float(values.max()),
                       min_sample=ids[values.argmin()], max_sample=ids[values.argmax()])
    elif name == "leverage":
        summary.update(min_leverage=float(values.min()), max_leverage=float(values.max()))
    elif name == "dfbetas":
        dims[1] = "coefficient"
        fields = ["intercept", *predictors]
        info.update(coefficient_order=fields, statistic=name)
        i, j = np.unravel_index(abs(values).argmax(), values.shape)
        summary.update(predictors=predictors, coefficients=fields, max_abs_dfbetas=abs(expected[i][j]),
                       max_sample=ids[i], max_coefficient=fields[j])
    else:
        key = "max_distance" if name == "cooks_distance" else "max_abs_" + fields[0]
        summary.update(max_sample=ids[abs(values).argmax()])
        summary[key] = float(abs(values).max())
    form = dict(dims=dims, labels={dims[0]: _indexed(ids), dims[1]: _indexed(fields)},
                info=info, axis_info={}, dtype=dtype, data=expected)
    return form, summary


def _run(name, form, response, case, error=None):
    step, source = _source(name)
    params = dict(output="result", sample_dim="sample", feature_dim="feature", response=response)
    folder = (SEED / source["source"]).parent
    before = _snapshot(form)
    proof = dict(source, inputs=[before], parameters=deepcopy(params), case=case,
                 test_sha256=_sha(Path(__file__)), reference_sha256=_sha(Path(ref.__file__)),
                 helper_sha256={k: _sha(folder / k) for k in ("_influence66_common.py", "_ext_common.py")},
                 versions={k: version(k) for k in ("scipy", "numpy")},
                 limitations="Historical OLS with an intercept. Full columns only. No capsule or release credit.")
    ctx = _Context(**params)
    if error:
        with pytest.raises(StepError, match=error) as exc:
            step.run(ctx, [form])
        assert not ctx
        proof.update(error=str(exc.value), expected_error=error, conclusion="rejection", outputs=[])
    else:
        step.run(ctx, [form])
        assert set(ctx) == {"result"}
        proof.update(observed=_snapshot(ctx["result"]), observed_log=step.export(ctx))
    assert _snapshot(form) == before and ctx.step_params == proof["parameters"]
    return proof


def _record(record_property, proof):
    record_property("source_influence", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))


@pytest.mark.parametrize("name", ref.NAMES)
@pytest.mark.parametrize("case", [*ref.CASES, "iris"])
def test_influence_by_direct_refits(name, case, record_property):
    pytest.importorskip("scipy.linalg")
    ids, columns, rows = ref.fixture(case)
    keep, design, y = ref.complete(columns, rows)
    expected = ref.refits(design, y)[name]
    reference, log = _expected(name, expected, columns, [ids[i] for i in keep])
    atol = 2e-6 if reference["dtype"] == "float32" else ref.ATOL
    form = _matrix(rows, ids, "feature", columns, case == "transposed")
    proof = _run(name, form, columns[1], case)
    observed = proof["observed"]
    assert observed == dict(reference, data=observed["data"])
    diff = float(np.max(abs(np.asarray(expected) - observed["data"])))
    assert diff <= atol
    assert log.keys() == proof["observed_log"].keys()
    delta = 0.
    for key, value in log.items():
        got = proof["observed_log"][key]
        if type(value) is float:
            delta = max(delta, abs(value - got))
        else:
            assert got == value
    assert delta <= ref.ATOL
    proof.update(reference="scipy.linalg.lstsq(gelsd) on full data and each deletion, pinv, det",
                 expected=reference, expected_log=log, included_ids=[ids[i] for i in keep],
                 differences=dict(form_max_abs=diff, form_atol=atol, log_max_abs=delta, log_atol=ref.ATOL),
                 conclusion="matched")
    _record(record_property, proof)


@pytest.mark.parametrize("name", ref.NAMES)
@pytest.mark.parametrize("case,match", [
    ("response", "not in"), ("no_predictors", "at least one predictor"), ("short", "at least four"),
    ("no_deletion_df", "more than"), ("singular", "rank deficient"), ("zero", "zero variance"),
    ("singleton", "leverage too close to one"),
])
def test_influence_preconditions(name, case, match, record_property):
    pytest.importorskip("scipy.linalg")
    ids, columns, rows = ref.fixture("ordered")
    if case == "no_predictors":
        columns, rows = columns[1:2], [[row[1]] for row in rows]
    if case in ("short", "no_deletion_df"):
        rows = rows[:3 if case == "short" else 4]
    for i, row in enumerate(rows):
        if case == "singular":
            row[-1] = 2 * row[0]
        if case == "zero":
            row[1] = 0
        if case == "singleton":
            row[-1] = int(i == 2)
    form = _matrix(rows, ids[:len(rows)], "feature", columns, False)
    proof = _run(name, form, "absent" if case == "response" else "response", case, match)
    _record(record_property, proof)
