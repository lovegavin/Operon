"""Archived monotone fits under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
from platform import python_version
import subprocess

import numpy as np
import pytest

from field_observations import ID, observations
from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _labels, _sha, _source
from test_source_observation_measurements import _pack, _snap


NAME = "isotonic"
SCRIPT = Path(__file__).with_name("isotonic_reference.R")
FITS = ("temperature", "down", "transpose", "rename", "reorder", "missing", "sentinel",
        "constant", "minimum", "six", "tiny")
REJECT = ("duplicate_x", "two_pairs", "empty", "inf", "unknown_label", "missing_label", "bad_bounds",
          "bad_direction", "wrong_axis", "same_axis", "no_marker", "text_marker", "bool_marker",
          "duplicate_position", "annotation_length", "label_width")
TOL = dict(atol=4e-12, rtol=2e-12, scaled_atol=2e-26, counts_atol=0)


def _digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False,
                             ensure_ascii=False).encode()).hexdigest()


def _inputs(case):
    _, data, _, _, details = observations("huairou")
    y = {"down": "WSPM", "missing": "PM2.5", "sentinel": "PM2.5", "constant": "RAIN"}.get(case, "TEMP")
    frame = data.set_index(ID)[["No", y]].astype(float)
    take = {"minimum": 3, "two_pairs": 2, "tiny": 6, "six": 6}.get(case, 168 if case in FITS else 8)
    frame = frame.iloc[:take].copy()
    scale = 2.0**-44 if case == "tiny" else 1.
    frame[y] *= scale
    if case == "reorder":
        frame = frame.iloc[::-1]
    src = dict(source=details["source"], key=details["key"], first_hours=take, x="No", y=y,
               y_multiplier=scale, variant=case, order="reversed" if case == "reorder" else "chronological")
    sample, feature = "sample", "feature"
    params = dict(x_label="No", y_label=y)
    if case != "temperature":
        params.update(output="回归", increasing=case not in ("down", "minimum", "six", "tiny"))
    if case == "rename":
        sample, feature = "时刻", "记录"
        params.update(sample_dim=sample, feature_dim=feature)
    if case in ("transpose", "down", "bad_bounds"):
        params["out_of_bounds"] = {"transpose": "nan", "down": "raise", "bad_bounds": "other"}[case]
    if case == "wrong_axis":
        params["feature_dim"] = "absent"
    if case == "same_axis":
        params["feature_dim"] = sample
    if case == "bad_direction":
        params["increasing"] = "false"
    if case == "unknown_label":
        params["y_label"] = "absent"
    if case == "missing_label":
        del params["x_label"]
    x = frame.to_numpy(dtype=float, copy=True)
    if case == "duplicate_x":
        x[0, 0] = x[1, 0]
    if case == "empty":
        x[:, 1] = np.nan
    if case == "inf":
        x[0, 1] = np.inf
    ids = list(frame.index)
    labels = {sample: dict(reversed(_labels(ids).items())), feature: {y: 1, "No": 0}}
    info = dict(missing_code=None, station_ids=ids.copy(), origin=["No", y], extra="other")
    values = x.copy()
    if case == "sentinel":
        info["missing_code"] = -999
        values[np.isnan(values)] = -999
    if case == "no_marker":
        del info["missing_code"]
    if case in ("text_marker", "bool_marker"):
        info["missing_code"] = "NA" if case == "text_marker" else False
    if case == "duplicate_position":
        labels[sample][ids[1]] = 0
    if case == "annotation_length":
        info["station_ids"].pop()
    if case == "label_width":
        labels[feature].pop(y)
    transposed = case in ("transpose", "sentinel")
    form = Form(values.T if transposed else values, [feature, sample] if transposed else [sample, feature],
                labels, info, {sample: ["station_ids"], feature: ["origin"]})
    return form, params, src, x, ids


def _levels(values, sign):
    # Least prefix means with exact decimal fractions, pooling tied minima into a single block.
    remaining = [Fraction(str(float(v))) * sign for v in values]
    result, indices, ends = [], [], []
    while remaining:
        partial = Fraction(0)
        candidates = []
        for size, v in enumerate(remaining, 1):
            partial += v
            candidates.append((partial / size, -size))
        mean, negative_size = min(candidates)
        first = len(result)
        result.extend([float(sign * mean)] * (-negative_size))
        ends.append(len(result))
        indices.extend([first] if negative_size == -1 else [first, len(result)-1])
        remaining = remaining[-negative_size:]
    return np.array(result), indices, ends


def _expected(params, raw, ids, atol):
    executable = Path(os.environ["OPERONSI_CLASSICAL_R"])
    increasing = params.get("increasing", True)
    sign = 1 if increasing else -1
    payload = "".join(f"{i} {x:.17g} {y:.17g}\n" for i, (x, y) in enumerate(raw)).encode()
    call = subprocess.run([str(executable), "--vanilla", "--slave", "-f", str(SCRIPT), "--args", str(sign)],
                          input=payload, capture_output=True, check=True, timeout=45)
    lines = call.stdout.decode().splitlines()
    assert len(lines) == 7
    rv, sv = lines[0].split()
    index, x, y, fitted, residual, knots = (np.array(list(map(float, s.split()))) for s in lines[1:])
    keep = sorted(np.flatnonzero(np.isfinite(raw).all(axis=1)), key=lambda i: raw[i, 0])
    np.testing.assert_array_equal(keep, index)
    np.testing.assert_array_equal(np.column_stack([x, y]), raw[keep])
    levels, edges, ends = _levels(y, sign)
    np.testing.assert_allclose(fitted, levels, atol=atol, rtol=TOL["rtol"])
    np.testing.assert_allclose(residual, y-levels, atol=atol, rtol=TOL["rtol"])
    names = [ids[i] for i in keep]
    n = len(names)
    ref = dict(implementation="R stats::isoreg, negate y before and after for a decreasing fit",
               versions=dict(R=rv, stats=sv), executable_sha256=_sha(executable), script_sha256=_sha(SCRIPT),
               stdin_sha256=sha256(payload).hexdigest(), stdout_sha256=sha256(call.stdout).hexdigest(),
               stderr=call.stderr.decode(), fitted=fitted, residual=residual, selected_input_positions=index,
               excluded_ids=[v for i, v in enumerate(ids) if i not in keep], r_knots=knots,
               block_reference="Exact decimal minimum prefix means. Keep each maximal flat interval's endpoints.",
               block_ends=ends, decimal_fitted=levels, max_r_vs_decimal=float(np.max(np.abs(levels-fitted))))
    info = dict(method="isotonic regression", increasing=increasing, n=n, n_blocks=len(ends),
                out_of_bounds=params.get("out_of_bounds", "clip"))
    labels = dict(sample=_labels(names), statistic=_labels(["x", "y", "fitted", "residual"]))
    form = dict(dims=["sample", "statistic"], data=np.column_stack([x, y, fitted, residual]),
                labels=labels, axis_info={}, dtype="float64", info=info)
    log = dict(samples=names, x=x, y=y, fitted=fitted, residual=residual, n=n, increasing=increasing,
               thresholds_x=x[edges], thresholds_y=fitted[edges])
    return ref, _pack(dict(form=form, log=log))


def _measure(expected, observed, atol):
    faults, errors = [], {}

    def compare(path, a, b):
        if isinstance(a, dict):
            assert a.keys() == b.keys(), path
            for key in a:
                compare((*path, key), a[key], b[key])
        elif isinstance(a, list):
            assert len(a) == len(b), path
            for i, v in enumerate(a):
                compare((*path, i), v, b[i])
        elif isinstance(a, float):
            assert type(b) is float and np.isfinite([a, b]).all()
            exact = path[:2] in (("log", "x"), ("log", "y"), ("log", "thresholds_x"))
            exact |= path[:2] == ("form", "data") and path[-1] < 2
            deviation = abs(a-b)
            limit = 0 if exact else atol + TOL["rtol"] * abs(a)
            group = ".".join(k for k in path if isinstance(k, str))
            errors[group] = max(errors.get(group, 0.), deviation)
            if deviation > limit:
                faults.append(dict(path=path, expected=a, observed=b, limit=limit))
        elif type(a) is not type(b) or a != b:
            faults.append(dict(path=path, expected=a, observed=b, limit=0))

    compare((), expected, observed)
    return errors, faults


def _check(proof):
    case = proof["case"]
    if proof["conclusion"] == "matched":
        assert case in (*FITS, "info")
    elif proof["conclusion"] == "rejected":
        assert case in REJECT and proof["observed"]["message"]
    else:
        assert proof["conclusion"] == "discrepancy"
        if case == "tiny":
            assert proof["faults"] == [dict(path=("form", "info", "n_blocks"), expected=6, observed=1, limit=0)]
        elif case == "info":
            assert proof["conflicts"] == ["missing_code absent", "method reserved for rank"]
        elif case == "bad_direction":
            assert proof["observed"]["log"]["increasing"] is True
        else:
            assert case == "missing_label" and proof["observed"]["exception"] == "KeyError"


@pytest.mark.skipif(not os.getenv("OPERONSI_CLASSICAL_R"), reason="Requires local R with stats")
@pytest.mark.parametrize("case", [*FITS, "info", *REJECT])
def test_isotonic_source(case, record_property):
    from jsonschema import Draft202012Validator

    step, proof = _source(NAME)
    step.name = NAME
    form, params, src, x, ids = _inputs(case)
    ctx = _Context(**deepcopy(params))
    folder = (SEED / proof["source"]).parent
    schema = json.loads((folder / step.parameters_file).read_bytes())
    param_errors = [e.message for e in Draft202012Validator(schema).iter_errors(params)]
    assert bool(param_errors) == (case in ("bad_direction", "bad_bounds", "missing_label"))
    form_error = None
    try:
        form.validate()
    except ValidationError as exc:
        form_error = str(exc)
    assert bool(form_error) == (case in ("duplicate_position", "annotation_length", "label_width"))
    atol = TOL["scaled_atol"] if case == "tiny" else TOL["atol"]
    proof.update(case=case, parameters=params, provenance=src, inputs=[_snap(form)], negative=case in REJECT,
                 helper_sha256={k: _sha(folder / (k+".py")) for k in ("_stats21_common", "_observed_values")},
                 parameter_schema=schema, declaration=step.definition, definition_sha256=_digest(step.definition),
                 input_output_contract_sha256=_digest(step.definition["contracts"]),
                 test_sha256=_sha(Path(__file__)), reference_sha256=_sha(SCRIPT),
                 upstream_form_error=form_error, parameter_schema_errors=param_errors, tolerance=TOL, applied_atol=atol,
                 versions=dict(python=python_version(), **{k: version(k) for k in
                               ("numpy", "scipy", "pandas", "jsonschema", "scikit-learn")}),
                 metric="Elementwise absolute and relative errors. IDs, labels, x, y, counts and metadata exact.",
                 limitations="Historical source only. Numeric and keyword comparisons are separate. "
                             "No packaging or capsule. No forecasts, out-of-range predictions or station inference. "
                             "Input NaN as null. Structural and parameter guards evaluated separately.")
    if case in FITS:
        ref, expected = _expected(params, x, ids, atol)
        proof.update(reference=ref, expected=expected)
    else:
        proof.update(reference="Parameter schema, Form.validate, distinct finite x and docs/protocol/form-info.md",
                     expected="controlled rejection" if case in REJECT else "null missing_code and no rank method")
    try:
        try:
            step.run(ctx, [form])
        except (StepError, ValidationError, KeyError) as exc:
            assert case in REJECT and not ctx
            proof.update(observed=dict(exception=type(exc).__name__, message=str(exc)))
            if isinstance(exc, KeyError):
                proof.update(conclusion="discrepancy", issue="uncaught KeyError")
            else:
                proof.update(conclusion="rejected")
        else:
            assert list(ctx) == [params.get("output", NAME)]
            out = ctx[params.get("output", NAME)]
            out.validate()
            actual = dict(form=_snap(out), log=_pack(step.export(ctx)))
            conflicts = []
            if "missing_code" not in out.info:
                conflicts.append("missing_code absent")
            elif actual["form"]["info"]["missing_code"] is not None:
                conflicts.append("missing_code nonnull")
            if "method" in out.info:
                conflicts.append("method reserved for rank")
            proof.update(observed=actual, conflicts=conflicts,
                         removed_annotations=[k for k in ("station_ids", "origin") if k not in out.info])
            if case in REJECT:
                proof.update(conclusion="discrepancy", issue="source accepted " + case)
            elif case == "info":
                proof.update(conclusion="discrepancy" if conflicts else "matched")
                if conflicts:
                    proof["issue"] = ", ".join(conflicts)
            else:
                errors, faults = _measure(proof["expected"], actual, atol)
                proof.update(errors=errors, faults=faults, deviation=max(errors.values()),
                             conclusion="discrepancy" if faults else "matched")
                if faults:
                    proof["issue"] = "different " + str([f["path"] for f in faults])
        assert _snap(form) == proof["inputs"][0] and ctx.step_params == params and not ctx.metadata
    except (Exception, pytest.fail.Exception) as exc:
        proof.update(conclusion="failure", issue=str(exc)[:1000])
        raise
    finally:
        record_property("source_isotonic", json.dumps(_pack(proof), ensure_ascii=False, allow_nan=False, sort_keys=True))
    _check(proof)
    if os.getenv("OPERONSI_ISOTONIC_STRICT") == "1":
        assert proof["conclusion"] == ("rejected" if case in REJECT else "matched"), proof.get("issue")
