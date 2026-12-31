"""Source comparisons for docs/protocol/operator.md and docs/protocol/form-info.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
import os
import re
from pathlib import Path
from platform import python_version
from statistics import fmean, median
import subprocess
import warnings

import numpy as np
import pandas as pd
import pytest

from field_observations import ID, observations
from public_table_pins import DATA_COMMIT, FILES
from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _labels, _sha, _source
from test_source_observation_measurements import _pack, _snap


NAME = "bootstrap_ci"
SCRIPT = Path(__file__).with_name("bootstrap_ci_reference.R")
COLS = ["TEMP", "PRES", "WSPM", "RAIN"]
NUMERIC = {
    "trees_default": {},
    "trees_transpose": dict(statistic="median", n_boot=799, random_state=12, confidence=.8),
    "trees_reorder": dict(n_boot=997, random_state=272, confidence=.99),
    "huairou": dict(n_boot=509, random_state=171),
    "huairou_median": dict(statistic="median", n_boot=509, random_state=171),
    "missing_mean": dict(n_boot=509, random_state=171),
    "sentinel_mean": dict(n_boot=509, random_state=171),
    "missing_median": dict(statistic="median", n_boot=509, random_state=171),
    "minimum": dict(n_boot=100, statistic="median", confidence=.5, random_state=9),
    "maximum": dict(n_boot=100000, confidence=.999, random_state=9),
    "translated": dict(n_boot=509, random_state=171),
}
PARAMETERS = {
    "zero_confidence": dict(confidence=0), "one_confidence": dict(confidence=1),
    "string_confidence": dict(confidence="0.8"), "too_few_draws": dict(n_boot=99),
    "too_many_draws": dict(n_boot=100001), "zero_draws": dict(n_boot=0),
    "fractional_count": dict(n_boot=100.25), "bad_statistic": dict(statistic="mode"),
}
REJECT = [*PARAMETERS, "negative_seed", "wrong_axis", "same_axis", "one_sample", "empty_columns",
          "infinity", "all_missing", "all_sentinel", "bad_marker", "bool_marker", "no_marker",
          "duplicate", "length", "width", "axis_collision"]
INFO = ("info_mean", "info_median")
TOL = dict(reference_rtol=2e-13, reference_atol=2e-13, output_rtol=7e-8, output_atol=2e-13)


def _canonical(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def _input(case):
    params = deepcopy(NUMERIC.get(case, {}))
    if case.startswith("trees"):
        base = os.getenv("OPERONSI_PUBLIC_INPUTS")
        if not base:
            pytest.skip("Requires local Rdatasets trees.csv")
        path = Path(base) / "trees.csv"
        n, pin = FILES["trees"]
        assert _sha(path) == pin
        frame = pd.read_csv(path, dtype=str).set_index("rownames").astype(float)
        assert len(frame) == n and list(frame) == ["Girth", "Height", "Volume"]
        if case == "trees_reorder":
            frame = frame.iloc[::-1, [2, 0, 1]]
        src = dict(dataset="trees", commit=DATA_COMMIT, repository="vincentarelbundock/Rdatasets",
                   path="csv/datasets/trees.csv", sha256=pin, rows=n)
    else:
        _, table, _, _, details = observations("huairou")
        fields = COLS
        if case.startswith(("missing_", "sentinel_")):
            fields = ["PM2.5", "O3", "TEMP"]
        frame = table.set_index(ID)[fields].copy()
        src = dict(source=details["source"], key=details["key"])
        if case in ("minimum", "maximum") or case in REJECT or case in INFO:
            frame = frame.iloc[:2, :1].copy()
        if case == "translated":
            frame = frame[["TEMP"]] + 2**30
            src["translation"] = 2**30
        if case == "one_sample":
            frame = frame.iloc[:1]
        if case == "empty_columns":
            frame = frame.iloc[:, :0]
        if case in ("all_missing", "all_sentinel"):
            frame["TEMP"] = np.nan
        if case == "infinity":
            frame.iloc[1, 0] = np.inf
    src.update(variant=case, columns=list(frame), rows_used=len(frame))
    sample, feature = "sample", "feature"
    if case == "trees_transpose":
        sample, feature = "行", "字段"
        params.update(sample_dim=sample, feature_dim=feature)
    if case == "axis_collision":
        feature = "statistic"
        params.update(feature_dim=feature)
    if case != "trees_default":
        params["output"] = "区间"
    labels = {sample: dict(reversed(_labels(frame.index).items())),
              feature: dict(reversed(_labels(frame.columns).items()))}
    marker = -9999 if case in ("sentinel_mean", "all_sentinel") else None
    info = dict(missing_code=marker, origin=list(frame.columns), row_key=list(frame.index), tag="keep input")
    x = frame.to_numpy(dtype=float, copy=True)
    data = x.copy() if marker is None else np.where(np.isnan(x), marker, x)
    transpose = case in ("trees_transpose", "sentinel_mean")
    form = Form(data.T if transpose else data, list(labels)[::-1] if transpose else list(labels), labels,
                info, {feature: ["origin"], sample: ["row_key"]})
    if case == "negative_seed":
        params["random_state"] = -1
    elif case in PARAMETERS:
        params.update(PARAMETERS[case])
    elif case in ("wrong_axis", "same_axis"):
        params["sample_dim"] = "absent" if case == "wrong_axis" else feature
    elif case == "duplicate":
        form.labels[sample]["other"] = 0
    elif case == "length":
        form.info["origin"].append("surplus")
    elif case == "width":
        form.labels[feature] = {}
    elif case == "no_marker":
        del form.info["missing_code"]
    elif case in ("bad_marker", "bool_marker"):
        form.info["missing_code"] = False if case == "bool_marker" else "NA"
    elif case in INFO:
        params["statistic"] = case.split("_")[1]
    return form, params, x, list(frame), src


def _scientific(x, labels, params):
    from scipy.stats import bootstrap

    executable = os.getenv("OPERONSI_CLASSICAL_R")
    if not executable:
        pytest.skip("Requires local R with the stats package")
    n, p = x.shape
    count = params.get("n_boot", 2000)
    level = params.get("confidence", .95)
    method = params.get("statistic", "mean")
    stat, point = (np.mean, fmean) if method == "mean" else (np.median, median)
    seed = params.get("random_state", 0)
    rng, index_rng = np.random.default_rng(seed), np.random.default_rng(seed)
    streams, scipy_rows, columns = [], [], []

    def interval(values, stream):
        result = bootstrap((values,), stat, method="percentile", rng=stream, confidence_level=level,
                           n_resamples=count, batch=count)
        return [point(values.tolist()), *result.confidence_interval], result.bootstrap_distribution

    for name, raw in zip(labels, x.T, strict=True):
        valid = raw[np.isfinite(raw)]
        assert len(valid) >= 2
        values = np.where(np.isfinite(raw), raw, fmean(valid.tolist()))
        column_start = deepcopy(rng)
        row, distribution = interval(values, rng)
        scipy_rows.append(row)
        # Validate that the R sample matrix uses the same indices as SciPy for this column.
        idx = index_rng.integers(0, n, size=(count, n))
        np.testing.assert_array_equal(distribution, stat(values[idx], axis=1))
        encoded = idx.astype("<i4").tobytes()
        streams.extend((raw.astype("<f8").tobytes(), encoded))
        col = dict(name=name, measured=len(valid), imputed=n-len(valid),
                   index_i32le_sha256=sha256(encoded).hexdigest(),
                   scipy_distribution_f64le_sha256=sha256(distribution.astype("<f8").tobytes()).hexdigest())
        if len(valid) != n:
            alt, _ = interval(valid, column_start)
            col.update(finite_only=alt, filled_minus_finite_only=np.subtract(row, alt))
        columns.append(col)
    payload = b"".join(streams)
    result = subprocess.run([executable, "--vanilla", "--slave", "-f", str(SCRIPT), "--args",
                             str(n), str(p), str(count), method, str(level)],
                            input=payload, capture_output=True, check=True, timeout=90)
    lines = result.stdout.decode().splitlines()
    assert len(lines) == p+1
    r_version, stats_version = lines[0].split()
    r_rows = np.array([list(map(float, line.split())) for line in lines[1:]])
    assert r_rows.shape == (p, 3)
    np.testing.assert_allclose(scipy_rows, r_rows, rtol=TOL["reference_rtol"], atol=TOL["reference_atol"])
    return dict(implementation="scipy.stats.bootstrap percentile; R mean/median, stats::quantile type 7",
                sampling="Shared NumPy index stream checked against each SciPy replicate. R independently "
                         "summarizes resampled values. Missing cells filled by column mean in each reference. "
                         "Finite-only sensitivity restarts each column at the same RNG state, with fewer draws per sample.",
                scipy=scipy_rows, r=r_rows, columns=columns, seed=seed, n_boot=count, confidence=level, statistic=method,
                r_run=dict(version=r_version, stats=stats_version, binary=_sha(Path(executable)), script=_sha(SCRIPT),
                           stdin=sha256(payload).hexdigest(), stdout=sha256(result.stdout).hexdigest(),
                           stderr=result.stderr.decode()))


def _guard(form):
    try:
        form.validate()
    except ValidationError as exc:
        return str(exc)
    return None


def _numeric(proof, x, fields):
    ref = proof["reference"]
    actual = proof["observed"]
    feature_dim = proof["parameters"].get("feature_dim", "feature")
    cells = np.asarray(actual["form"]["data"])
    expected = dict(dims=[feature_dim, "statistic"], dtype="float32", axis_info={},
                    labels={feature_dim: _labels(fields), "statistic": _labels(["estimate", "lower", "upper"])},
                    info=dict(method="bootstrap_" + ref["statistic"], confidence=ref["confidence"], n_boot=ref["n_boot"]))
    assert {k: v for k, v in actual["form"].items() if k != "data"} == expected
    expected_log = dict(n_samples=len(x), n_features=len(fields), n_boot=ref["n_boot"])
    assert actual["log"] == expected_log
    assert cells.shape == (len(fields), 3) and np.isfinite(cells).all()
    target = np.asarray(ref["r"])
    errors = np.abs(cells - target)
    within = errors <= TOL["output_atol"] + TOL["output_rtol"] * np.abs(target)
    zero_width = (target[:, 2] > target[:, 1]) & (cells[:, 2] <= cells[:, 1])
    proof.update(expected=dict(form=dict(expected, data=target), log=expected_log),
                 errors=errors, deviation=float(errors.max()), collapsed=np.flatnonzero(zero_width),
                 equals_float32_cast=np.equal(cells, target.astype("float32")))
    if not within.all() or zero_width.any():
        proof.update(conclusion="discrepancy", issue="nonzero interval collapsed" if zero_width.any()
                     else "error exceeds tolerance")
    else:
        proof.update(conclusion="matched")


def _check_known(proof):
    case, conclusion = proof["case"], proof["conclusion"]
    if conclusion == "rejected":
        assert case in REJECT and proof["observed"]["message"]
        reasons = {
            "zero_confidence": "confidence", "one_confidence": "confidence", "wrong_axis": "expected dims",
            "same_axis": "expected dims", "one_sample": "two samples", "empty_columns": "one feature",
            "infinity": "finite values", "bad_marker": "numeric missing marker", "bool_marker": "numeric missing marker",
        }
        if case in reasons:
            assert re.search(reasons[case], proof["observed"]["message"])
    elif conclusion == "matched":
        assert case not in REJECT
    else:
        assert conclusion == "discrepancy"
        if case in NUMERIC:
            assert case == "translated" and proof["collapsed"].tolist() == [0]
            assert proof["equals_float32_cast"].all()
        elif case in INFO:
            assert proof["output_conflicts"] == ["absent missing_code", "method reserved for rank"]
        elif case in ("zero_draws", "negative_seed"):
            assert proof["observed"]["exception"] == ("IndexError" if case == "zero_draws" else "ValueError")
        else:
            assert case in ("string_confidence", "too_few_draws", "too_many_draws", "fractional_count",
                            "bad_statistic", "no_marker", "duplicate", "length", "width", "all_missing",
                            "all_sentinel", "axis_collision")
            if case in ("all_missing", "all_sentinel"):
                assert proof["observed"]["form"]["data"] == [[0., 0., 0.]]
            if case in ("width", "axis_collision"):
                assert proof["output_validation_error"]


@pytest.mark.parametrize("case", [*NUMERIC, *INFO, *REJECT])
def test_bootstrap_source(case, record_property):
    from jsonschema import Draft202012Validator

    step, proof = _source(NAME)
    step.name = NAME
    folder = (SEED / proof["source"]).parent
    schema = json.loads((folder / step.parameters_file).read_bytes())
    form, params, x, fields, src = _input(case)
    ctx = _Context(**deepcopy(params))
    form_error = _guard(form)
    param_errors = [e.message for e in Draft202012Validator(schema).iter_errors(params)]
    assert bool(param_errors) == (case in PARAMETERS)
    assert bool(form_error) == (case in ("duplicate", "length", "width"))
    proof.update(case=case, parameters=params, inputs=[_snap(form)], provenance=src,
                 negative=case in REJECT, upstream_form_error=form_error, parameter_schema_errors=param_errors,
                 declaration=step.definition, definition_sha256=_canonical(step.definition),
                 input_output_contract_sha256=_canonical(step.definition["contracts"]),
                 parameter_schema=schema, test_sha256=_sha(Path(__file__)),
                 helper_sha256={f: _sha(folder / f) for f in ("_matrix_common.py", "_ext_common.py")},
                 versions=dict(python=python_version(), **{k: version(k) for k in
                                                           ("scipy", "numpy", "pandas", "jsonschema")}),
                 tolerance=TOL, metric="Compare to R before float32 rounding. Require nonzero interval widths "
                 "to remain nonzero. Check labels, shapes, archived metadata and logs exactly.",
                 limitations="Source invocation only. Form and schema guard results are separate. No capsule "
                 "or acceptance. Temporal independence and inferential coverage untested. Numeric matches use "
                 "historical info fields. Check current mandatory keywords in the two info cases. NaN as null.")
    if case in NUMERIC:
        proof["reference"] = _scientific(x, fields, params)
    elif case in INFO:
        proof.update(reference="docs/protocol/form-info.md", expected="missing_code present, no rank method")
    else:
        proof.update(expected="controlled rejection without output",
                     reference="Form.validate, docs/protocol/form-info.md, parameter schema, finite observations "
                               "and controlled handling of invalid or unsupported input")
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                step.run(ctx, [form])
            except (StepError, ValidationError, ValueError, IndexError) as exc:
                assert case in REJECT and not ctx
                proof.update(observed=dict(exception=type(exc).__name__, message=str(exc)))
                if isinstance(exc, (StepError, ValidationError)):
                    proof.update(conclusion="rejected")
                else:
                    proof.update(conclusion="discrepancy", issue="uncaught " + type(exc).__name__)
            else:
                assert list(ctx) == [params.get("output", NAME)]
                out = ctx[params.get("output", NAME)]
                conflicts = []
                if "missing_code" not in out.info:
                    conflicts.append("absent missing_code")
                if "method" in out.info:
                    conflicts.append("method reserved for rank")
                proof.update(observed=dict(form=_snap(out), log=_pack(step.export(ctx))),
                             output_validation_error=_guard(out), output_conflicts=conflicts,
                             dropped_axis_annotations=[k for k in ("row_key", "origin") if k not in out.info])
                if case in REJECT:
                    proof.update(conclusion="discrepancy", issue="source accepted " + case)
                elif case in INFO:
                    assert not proof["output_validation_error"]
                    proof.update(conclusion="discrepancy" if conflicts else "matched")
                    if conflicts:
                        proof.update(issue=", ".join(conflicts))
                else:
                    assert not proof["output_validation_error"]
                    _numeric(proof, x, fields)
        proof["warnings"] = [dict(type=w.category.__name__, message=str(w.message)) for w in caught]
        assert _snap(form) == proof["inputs"][0] and ctx.step_params == params and not ctx.metadata
    except (Exception, pytest.fail.Exception) as error:
        proof.update(conclusion="failure", issue=str(error)[:1000])
        raise
    finally:
        record_property("source_bootstrap_ci", json.dumps(_pack(proof), sort_keys=True,
                                                          ensure_ascii=False, allow_nan=False))
    _check_known(proof)
    if os.getenv("OPERONSI_BOOTSTRAP_STRICT") == "1":
        assert proof["conclusion"] == ("rejected" if case in REJECT else "matched"), proof.get("issue")
