"""Two archived source entries, checked under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version
import json
import os
import re
from pathlib import Path
from platform import python_version
import subprocess

import numpy as np
import pandas as pd
import pytest

from field_observations import observations
from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _labels, _sha, _source
from test_source_observation_measurements import _pack, _snap


STANDARD, PRINCIPAL = "corresp", "correspondence_analysis"
SCRIPT = Path(__file__).with_name("correspondence_reference.R")
WIND = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()
POS = ("hours", "day16", "transpose", "reorder", "rename", "swap", "two_by_two")
ZERO = ("independent_exact", "independent_fraction")
REJECT = ("wrong_axis", "same_axis", "zero_components", "fractional_components", "one_row", "one_column",
          "nonfinite", "nan", "negative", "zero_total", "zero_row", "zero_column", "no_marker",
          "bad_marker", "sentinel", "duplicate_position", "annotation_length", "label_width", *ZERO)
TOL = dict(float32_rtol=7e-8, float64_rtol=2e-10, atol=2e-12, probability_atol=0.0, counts_atol=0)


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def _table(case):
    if case in ZERO:
        # Exact independence with two different sets of integer margins.
        x = [[1, 1], [1, 1]] if case == "independent_exact" else [[2, 3], [4, 6]]
        return pd.DataFrame(x, index=["a", "b"], columns=["u", "v"]), None
    _, data, _, _, detail = observations("huairou")
    assert set(data.wd) == set(WIND)
    wind = data.wd.map(_labels(WIND))
    hour = data.hour.astype(int)
    src = dict(source=detail["source"], key=detail["key"], variant=case, wind_order=WIND)
    if case in ("day16", "transpose", "reorder", "swap"):
        frame = pd.crosstab(data.day, data.wd)[WIND]
        src["aggregation"] = "March day by recorded wind direction"
        assert frame.shape == (7, 16) and frame.sum(axis=1).eq(24).all()
    else:
        size = 2 if case == "two_by_two" else 4
        frame = pd.crosstab(hour // (24 // size), wind // (16 // size))
        frame.index = [f"{j*24//size:02d}h" for j in range(size)]
        frame.columns = [WIND[j*16//size] + ".." + WIND[(j+1)*16//size-1] for j in range(size)]
        src["aggregation"] = dict(hour_bin_width=24//size, wind_directions_per_bin=16//size)
    assert frame.to_numpy().sum() == 168
    if case == "swap":
        frame = frame.T
    if case == "reorder":
        frame = frame.iloc[::-1, list(range(1, 16, 2)) + list(range(0, 16, 2))]
    if case == "one_row":
        frame = frame.iloc[:1, :]
    if case == "one_column":
        frame = frame.iloc[:, :1]
    return frame, src


def _inputs(case):
    frame, src = _table(case)
    rows, cols = list(map(str, frame.index)), list(map(str, frame.columns))
    params = {} if case == "hours" else {"output": "结果"}
    if case in ("two_by_two", "transpose", *ZERO):
        params["n_components"] = 1
    elif case in ("day16", "rename", "reorder"):
        params["n_components"] = min(frame.shape) - 1
    row, col = "row", "column"
    if case == "rename":
        row, col = "时段", "方位"
        params.update(row_dim=row, column_dim=col)
    if case in ("wrong_axis", "same_axis"):
        params["column_dim"] = row if case == "same_axis" else "absent"
    if case in ("zero_components", "fractional_components"):
        params["n_components"] = 0 if case == "zero_components" else 1.25
    labels = {row: dict(reversed(_labels(rows).items())), col: dict(reversed(_labels(cols).items()))}
    info = dict(missing_code=None, row_keys=rows.copy(), column_keys=cols.copy(), representation="counts",
                extra="unrelated")
    x = frame.to_numpy(dtype=float, copy=True)
    if case in ("negative", "nonfinite", "nan", "sentinel"):
        x[0, 0] = {"negative": -1, "nonfinite": np.inf, "nan": np.nan, "sentinel": 999}[case]
    if case == "zero_total":
        x[:] = 0
    if case == "zero_row":
        x[0, :] = 0
    if case == "zero_column":
        x[:, 0] = 0
    if case == "sentinel":
        info["missing_code"] = 999
    if case == "no_marker":
        del info["missing_code"]
    if case == "bad_marker":
        info["missing_code"] = "NA"
    if case == "duplicate_position":
        labels[row][rows[1]] = 0
    if case == "annotation_length":
        info["column_keys"].pop()
    if case == "label_width":
        labels[col].pop(cols[0])
    transposed = case in ("transpose", "rename")
    form = Form(x.T.copy() if transposed else x.copy(), [col, row] if transposed else [row, col], labels,
                info, {row: ["row_keys"], col: ["column_keys"]})
    return form, params, x, rows, cols, src


@lru_cache(maxsize=12)
def _oracle(nr, nc, raw):
    from scipy.stats import chi2_contingency

    runtime = Path(os.environ["OPERONSI_CLASSICAL_R"])
    call = subprocess.run([str(runtime), "--vanilla", "--slave", "-f", str(SCRIPT), "--args", str(nr), str(nc)],
                          input=raw, capture_output=True, check=True, timeout=60)
    lines = call.stdout.decode().splitlines()
    assert len(lines) == 7
    rv, mass, stats = lines[0].split()
    (chi, df, prob, minimum), a, b, singular, u, v = [np.array(list(map(float, line.split()))) for line in lines[1:]]
    check = chi2_contingency(np.fromstring(raw, dtype=float, sep=" ").reshape(nr, nc), correction=False)
    assert check.dof == df == (nr-1)*(nc-1)
    np.testing.assert_allclose([chi, prob, minimum], [check.statistic, check.pvalue, check.expected_freq.min()],
                               atol=0, rtol=TOL["float64_rtol"])
    k = min(nr, nc) - 1
    assert len(singular) == k
    return dict(implementation="R MASS::corresp, stats::chisq.test and scipy.stats.chi2_contingency, no correction",
                version=dict(R=rv, MASS=mass, stats=stats, scipy=version("scipy")), stderr=call.stderr.decode(),
                executable_sha256=_sha(runtime), script_sha256=_sha(SCRIPT), stdin_sha256=sha256(raw).hexdigest(),
                stdout_sha256=sha256(call.stdout).hexdigest(), chi_square=chi, df=int(df), p_value=prob,
                scipy=dict(chi_square=check.statistic, p_value=check.pvalue, df=check.dof),
                min_expected=minimum, singular=singular, row_mass=a, column_mass=b,
                rscore=u.reshape(nr, k, order="F"), cscore=v.reshape(nc, k, order="F"))


def _reference(x):
    assert np.array_equal(x.astype(int), x)
    raw = (" ".join(map(str, x.astype(int).ravel())) + "\n").encode()
    return _oracle(*x.shape, raw)


def _details(data, mass, secondary_mass, standard, principal):
    # Squared chi-square profile distance over all categories, including omitted axes.
    from scipy.spatial.distance import cdist

    profile = data / data.sum(axis=1, keepdims=True)
    d2 = cdist(profile, secondary_mass[None], metric="sqeuclidean", w=1/secondary_mass)
    assert np.all(d2 > 0)
    contribution = standard**2 * mass[:, None]
    np.testing.assert_allclose(contribution.sum(axis=0), 1, atol=TOL["atol"], rtol=0)
    return contribution, principal**2 / d2


def _expected(name, ref, x, rows, cols, params, observed):
    n = params.get("n_components", 2)
    singular = ref["singular"][:n]
    sr, sc = ref["rscore"][:, :n], ref["cscore"][:, :n]
    a, b = ref["row_mass"], ref["column_mass"]
    total = ref["chi_square"] / x.sum()
    assert min(ref["singular"]) > 1e-8 and np.all(np.diff(ref["singular"]) < -1e-8)
    np.testing.assert_allclose(np.sum(ref["singular"]**2), total, rtol=TOL["float64_rtol"], atol=0)
    np.testing.assert_allclose(((ref["rscore"] * ref["singular"]) @ ref["cscore"].T + 1)
                               * np.outer(a, b) * x.sum(), x, rtol=0, atol=TOL["atol"])
    # A common orientation for row and column scores, determined from the row scores alone.
    actual_rows = np.asarray(observed["form"]["data"])[:len(rows)]
    assert actual_rows.shape == sr.shape
    signs = np.sign((sr * actual_rows).sum(axis=0))
    assert np.all(np.abs(signs) == 1)
    sr, sc = sr * signs, sc * signs
    inertia = singular**2
    share = inertia / total
    if name == STANDARD:
        row = params.get("row_dim", "row")
        fields = dict(column_labels=cols, column_scores=sc, eigenvalues=inertia, singular_values=singular,
                      proportions=share, total_inertia=total)
        form = dict(data=sr, dtype="float32", dims=[row, "component"], axis_info={},
                    labels={row: _labels(rows), "component": _labels(f"CA{i+1}" for i in range(n))},
                    info=dict(fields, missing_code=None, n_components=n))
        return dict(form=form, log=dict(fields, inertia=inertia)), signs
    pr, pc = sr * singular, sc * singular
    rc, rcos = _details(x, a, b, sr, pr)
    cc, ccos = _details(x.T, b, a, sc, pc)
    points = ["row:" + r for r in rows] + ["column:" + c for c in cols]
    fit = dict(total_inertia=total, chi_square=ref["chi_square"], df=ref["df"])
    form = dict(data=np.vstack([pr, pc]), dtype="float64", dims=["point", "component"], axis_info={},
                labels=dict(point=_labels(points), component=_labels(f"PC{i+1}" for i in range(n))),
                info=dict(fit, method=PRINCIPAL, n=int(x.sum()), n_rows=len(rows), n_columns=len(cols),
                          p_value=ref["p_value"]))
    log = dict(fit, row_labels=rows, column_labels=cols, row_mass=a, column_mass=b, singular_values=singular,
               inertia=inertia, explained=share, cumulative=np.cumsum(share), standard_row_coordinates=sr,
               standard_column_coordinates=sc, principal_row_coordinates=pr, principal_column_coordinates=pc,
               row_contribution=rc, column_contribution=cc, row_cos2=rcos, column_cos2=ccos)
    return dict(form=form, log=log), signs


def _compare(target, actual):
    groups = {}

    def visit(path, left, right):
        if isinstance(left, dict):
            assert left.keys() == right.keys(), path
            for k in left:
                visit((*path, k), left[k], right[k])
        elif isinstance(left, list):
            assert len(left) == len(right), path
            for i, value in enumerate(left):
                visit((*path, i), value, right[i])
        elif type(left) is float:
            assert type(right) is float and np.isfinite([left, right]).all(), path
            single = path[:2] == ("form", "data") and target["form"]["dtype"] == "float32"
            relative = TOL["float32_rtol"] if single else TOL["float64_rtol"]
            floor = TOL["probability_atol"] if path[-1] == "p_value" else TOL["atol"]
            deviation = abs(left-right)
            limit = floor + relative * abs(left)
            group = ".".join(k for k in path if type(k) is str)
            error = groups.setdefault(group, dict(checked=0, maximum=0, outside=[]))
            error["checked"] += 1
            error["maximum"] = max(error["maximum"], deviation)
            if deviation > limit:
                error["outside"].append(dict(path=path, target=left, observed=right, limit=limit))
        else:
            assert type(left) is type(right) and left == right, path

    visit((), target, actual)
    assert groups
    return groups


def _guard(form):
    try:
        form.validate()
    except ValidationError as error:
        return str(error)
    return None


def _check(proof):
    case, conclusion = proof["case"], proof["conclusion"]
    if conclusion == "matched":
        assert case in (*POS, "info")
    elif conclusion == "rejected":
        assert case in REJECT and proof["observed"]["message"]
        reasons = {
            "wrong_axis": "absent", "zero_components": "components", "one_row": "two rows",
            "one_column": "two columns", "nonfinite": "finite", "nan": "finite", "negative": "negat",
            "zero_total": "zero|empty", "zero_row": "empty row|positive margin",
            "zero_column": "empty row|positive margin", "label_width": "label", "independent_exact": "inertia",
        }
        if case in reasons:
            assert re.search(reasons[case], proof["observed"]["message"])
    else:
        assert conclusion == "discrepancy"
        if case == "info":
            assert proof["operator"] == PRINCIPAL and proof["keyword_conflicts"] == [
                "missing_code absent", "method reserved for rank"]
        elif case == "independent_fraction":
            log = proof["observed"]["log"]
            assert proof["reference"]["chi_square"] == 0 and 0 < log["total_inertia"] < 1e-29
        else:
            assert case in ("no_marker", "bad_marker", "sentinel", "annotation_length", "duplicate_position",
                            "same_axis", "fractional_components")
            assert proof["issue"] == "source accepted " + case


@pytest.mark.skipif(not os.getenv("OPERONSI_CLASSICAL_R"), reason="Requires local R with MASS and stats")
@pytest.mark.parametrize("name", [STANDARD, PRINCIPAL])
@pytest.mark.parametrize("case", [*POS, "info", *REJECT])
def test_source_correspondence(name, case, record_property):
    from jsonschema import Draft202012Validator

    step, proof = _source(name)
    step.name = name
    folder = (SEED / proof["source"]).parent
    helpers = ["_ext_common"] if name == STANDARD else ["_stats21_common", "_observed_values"]
    form, params, x, rows, cols, src = _inputs(case)
    ctx = _Context(**deepcopy(params))
    schema = json.loads((folder / step.parameters_file).read_bytes())
    param_errors = [e.message for e in Draft202012Validator(schema).iter_errors(params)]
    assert bool(param_errors) == (case in ("zero_components", "fractional_components"))
    form_error = _guard(form)
    assert bool(form_error) == (case in ("annotation_length", "duplicate_position", "label_width"))
    proof.update(case=case, parameters=params, inputs=[_snap(form)], provenance=src,
                 upstream_form_error=form_error, parameter_schema_errors=param_errors,
                 declaration=step.definition, definition_sha256=_digest(step.definition),
                 input_output_contract_sha256=_digest(step.definition["contracts"]), parameter_schema=schema,
                 helper_sha256={h: _sha(folder / (h + ".py")) for h in helpers},
                 test_sha256=_sha(Path(__file__)), reference_sha256=_sha(SCRIPT),
                 versions=dict(python=python_version(), **{k: version(k) for k in
                                                           ("numpy", "scipy", "pandas", "jsonschema")}),
                 tolerance=TOL, negative=case in REJECT,
                 metric="Elementwise magnitude tolerance. One common sign per axis for both point sets. "
                        "Check all counts, labels, shapes, dtype, archived metadata and exported fields.",
                 limitations="Direct archived entry only. Compare legacy numeric results and current keywords in "
                             "separate cases. Schema and structural guards run separately. NaN encoded as null. "
                             "No assumption of independent hours or adequate expected counts for inference. "
                             "Repeated singular values and independently rotated subspaces untested. "
                             "Positive sentinel is a legacy source-adapter probe only.")
    if case in (*POS, *ZERO):
        proof["reference"] = _reference(x)
        if case in ZERO:
            assert np.array_equal(x*x.sum(), np.outer(x.sum(axis=1), x.sum(axis=0)))
            assert proof["reference"]["chi_square"] == 0
    else:
        proof["reference"] = "docs/protocol/form-info.md, parameter schema, Form.validate, finite contingency inputs"
    if case in REJECT:
        proof["expected"] = "controlled rejection with no output"
        if case in ZERO:
            proof["reason"] = "Exact integer independence implies zero inertia and undefined inertia shares."
        if case == "sentinel":
            proof["reason"] = "Positive legacy missing marker must not be counted as 999 actual observations."
    elif case == "info":
        proof["expected"] = "missing_code present and null, no rank method field"
    try:
        try:
            step.run(ctx, [form])
        except (StepError, ValidationError) as exc:
            assert case in REJECT and not ctx
            proof.update(conclusion="rejected", observed=dict(exception=type(exc).__name__, message=str(exc)))
        else:
            assert list(ctx) == [params.get("output", name)]
            out = ctx[params.get("output", name)]
            actual = dict(form=_snap(out), log=_pack(step.export(ctx)))
            conflicts = []
            if "missing_code" not in out.info:
                conflicts.append("missing_code absent")
            elif actual["form"]["info"]["missing_code"] is not None:
                conflicts.append("missing_code must encode to null")
            if "method" in out.info:
                conflicts.append("method reserved for rank")
            proof.update(observed=actual, keyword_conflicts=conflicts, output_guard=_guard(out),
                         dropped_axis_annotations=[k for k in ("row_keys", "column_keys") if k not in out.info])
            if case in REJECT:
                proof.update(conclusion="discrepancy", issue="source accepted " + case)
            elif case == "info":
                assert not proof["output_guard"]
                proof.update(conclusion="discrepancy" if conflicts else "matched")
                if conflicts:
                    proof.update(issue=", ".join(conflicts))
            else:
                assert not proof["output_guard"]
                expected, signs = _expected(name, proof["reference"], x, rows, cols, params, actual)
                errors = _compare(_pack(expected), actual)
                outside = [group for group, e in errors.items() if e["outside"]]
                proof.update(conclusion="discrepancy" if outside else "matched", expected=expected,
                             orientation=signs, errors=errors, deviation=max(e["maximum"] for e in errors.values()))
                if outside:
                    proof.update(issue="outside tolerance for " + ", ".join(outside))
        assert _snap(form) == proof["inputs"][0] and params == ctx.step_params and not ctx.metadata
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:1000])
        raise
    finally:
        record_property("source_correspondence", json.dumps(_pack(proof), sort_keys=True, allow_nan=False,
                                                             ensure_ascii=False))
    _check(proof)
    if os.environ.get("OPERONSI_CORRESPONDENCE_STRICT") == "1":
        assert proof["conclusion"] == ("rejected" if case in REJECT else "matched"), proof.get("issue")
