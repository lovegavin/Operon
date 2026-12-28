"""Measure the historical implementations separately from docs/protocol/operator.md validation."""

from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot
from test_source_regression_diagnostics import isolated_runtime


COHEN, FLEISS = "cohens_kappa", "fleiss_kappa"
STUART, BHAPKAR = "stuart_maxwell_test", "bhapkar_test"
PAIRS, COCHRAN = "stuart_maxwell", "cochran_q"
SQUARE = (COHEN, STUART, BHAPKAR)
METHODS = (*SQUARE, FLEISS, COCHRAN, PAIRS)
CASES = ("ordered", "transpose", "reorder_rows", "sparse", "missing", "wrong_axis", "invalid")
FORM_ATOL, LOG_ATOL = 2e-6, 5e-11
COUNTS = [[14, 2, 5], [4, 19, 3], [1, 8, 12]]
LABELS = ["001", "1", "甲"]


def _fixture(name, case):
    p = dict(output="checked")
    cols = LABELS.copy()
    data = deepcopy(COUNTS)
    if case == "sparse":
        data = [[5, 0, 1], [2, 7, 0], [0, 3, 8]]
    if name in SQUARE:
        ids = cols.copy()
        p["row_dim"] = "sample"
        p["col_dim" if name == COHEN else "column_dim"] = "feature"
        if name == COHEN:
            p["weights"] = {"transpose": "linear", "sparse": "quadratic"}.get(case, "none")
    else:
        if name == FLEISS:
            data = [[4, 0, 0], [1, 2, 1], [0, 2, 2], [3, 0, 1], [1, 0, 3], [0, 3, 1]]
            p.update(subject_dim="sample", category_dim="feature",
                     method="randolph" if case in ("transpose", "sparse") else "fleiss")
        elif name == COCHRAN:
            data = [[int(i % 2 == 0), int(i % 3 == 0), int(i % 5 != 0)] for i in range(19)]
            p["conditions"] = ["甲", "001", "1"]
        else:
            data = [[j, 9, i] for i, row in enumerate(data) for j, n in enumerate(row) for _ in range(n)]
            p.update(rater_a="甲", rater_b="001")
        if case == "sparse" and name != PAIRS:
            data = data[1:-1]
        ids = ["s," + str(i) for i in range(len(data))]
    if case == "reorder_rows":
        ids.reverse()
        data.reverse()
    if case == "missing":
        data[1][0] = np.nan
    if case == "invalid":
        if name == PAIRS:
            p["rater_a"] = p["rater_b"]
        else:
            data[0][1] = -1
    if case == "wrong_axis":
        p["row_dim" if name in SQUARE else "subject_dim" if name == FLEISS else "sample_dim"] = "absent"
    form = _matrix(data, ids, "feature", cols, case == "transpose")
    return p, form, np.asarray(data, dtype=float), ids


def _reference(name, params, data):
    from statsmodels.stats import contingency_tables as tables, inter_rater

    info = {"missing_code": None}
    if name not in (COCHRAN, PAIRS):
        info["method"] = name
    if name == COHEN:
        weights = params["weights"]
        options = {} if weights == "none" else dict(wt=weights, weights=np.arange(len(data)))
        r = inter_rater.cohens_kappa(data, **options)
        sizes = dict(kappa=r.kappa, std_kappa=r.std_kappa, z=r.z_value,
                     p=r.pvalue_two_sided, ci_low=r.kappa_low, ci_high=r.kappa_upp)
        log = dict(kappa=r.kappa, p=r.pvalue_two_sided, weights=weights, n_categories=len(data))
        method = "inter_rater.cohens_kappa"
    elif name == FLEISS:
        kappa = inter_rater.fleiss_kappa(data, method=params["method"])
        sizes = dict(kappa=kappa, n_subjects=len(data), n_categories=data.shape[1])
        log = dict(sizes, method=params["method"])
        method = "inter_rater.fleiss_kappa"
    elif name == COCHRAN:
        complete = data[np.isfinite(data).all(axis=1)][:, [2, 0, 1]]
        r = tables.cochrans_q(complete)
        sizes = dict(statistic=r.statistic, df=int(r.df), p=r.pvalue, n=len(complete), n_conditions=3)
        log = dict(sizes, conditions=params["conditions"])
        method = "contingency_tables.cochrans_q"
    else:
        if name == PAIRS:
            a, b = data[np.isfinite(data).all(axis=1)][:, [2, 0]].astype(int).T
            data = np.histogram2d(a, b, bins=[np.arange(4), np.arange(4)])[0]
        table = tables.SquareTable(data, shift_zeros=False)
        mode = "bhapkar" if name == BHAPKAR else "stuart_maxwell"
        r = table.homogeneity(method=mode)
        method = "contingency_tables.SquareTable.homogeneity/" + mode
        sizes = dict(statistic=r.statistic, df=int(r.df), p=r.pvalue)
        if name == STUART:
            sizes["N"] = float(data.sum())
        else:
            sizes.update(n=int(data.sum()), n_categories=len(data))
        log = sizes.copy()
        if name == BHAPKAR:
            base = table.homogeneity(method="stuart_maxwell").statistic
            info.update(correction="bhapkar", stuart_maxwell_statistic=base)
            log.update(stuart_maxwell=base)
    return sizes, log, info, "statsmodels.stats." + method


def _errors(snapshot, log, reference):
    values, expected_log, info, _ = reference
    assert snapshot["labels"] == {"statistic": {k: i for i, k in enumerate(values)}, "value": {"value": 0}}
    assert snapshot["dims"] == ["statistic", "value"] and not snapshot["axis_info"]
    assert snapshot["dtype"] == "float32" and len(snapshot["data"]) == len(values)
    measured = {}
    for key, row in zip(values, snapshot["data"], strict=True):
        x, = row
        measured[key] = x
    errors = {}
    for port, actual, target in (("form", measured, values), ("log", log, expected_log),
                                 ("info", snapshot["info"], info)):
        assert actual.keys() == target.keys()
        errors[port] = {}
        for k, x in target.items():
            if isinstance(x, (str, list)) or x is None:
                assert actual[k] == x
                continue
            if isinstance(x, int) or k == "N":
                assert actual[k] == x and (port == "form" or type(actual[k]) is type(x))
            delta = float(abs(actual[k] - x))
            assert np.isfinite(delta)
            errors[port][k] = dict(absolute=delta, relative=delta / abs(float(x)) if x else None)
    return errors


def _within(errors):
    return all(v["absolute"] <= (FORM_ATOL if port == "form" else LOG_ATOL)
               for port, row in errors.items() for v in row.values())


@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("case", CASES)
def test_source_agreement(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    p, form, data, ids = _fixture(name, case)
    folder = (SEED / proof["source"]).parent
    common = "_stats21_common" if name in (COCHRAN, PAIRS) else "_stats20_common"
    proof.update(test_sha256=_sha(Path(__file__)), case=case, parameters=deepcopy(p),
                 input=_snapshot(form), python=isolated_runtime["python"],
                 runtime_sha256=isolated_runtime["asset_sha256"], wheels=isolated_runtime["wheels"],
                 helper_sha256={m: _sha(folder / (m + ".py")) for m in (common, "_ext_common")},
                 versions={k: version(k) for k in ("scipy", "statsmodels", "numpy", "pandas")},
                 provenance="Fixed synthetic counts, paired ratings or binary observations",
                 limitations="Column order defines category order. Historical source API only. No protocol credit.")
    ctx = _Context(**p)
    if case == "wrong_axis" and name == BHAPKAR:
        # This source consumes the physical array even with a nonexistent row dimension.
        step.run(ctx, [form])
        assert list(ctx) == ["checked"]
        observed, log = _snapshot(ctx["checked"]), step.export(ctx)
        ref = _reference(name, p, data)
        control = _errors(observed, log, ref)
        assert _within(control)
        proof.update(conclusion="discrepancy", expected="StepError and no output", observed=observed,
                     observed_log=log, reason="row_dimension_ignored", control=ref, control_errors=control,
                     tolerance=dict(form=FORM_ATOL, log=LOG_ATOL))
    elif case in ("invalid", "wrong_axis") or (case == "missing" and name not in (PAIRS, COCHRAN)):
        proof.update(expected="StepError and no output")
        with pytest.raises(StepError) as error:
            step.run(ctx, [form])
        assert not ctx
        proof.update(conclusion="rejected", observed=str(error.value))
    else:
        aligned = data[[ids.index(k) for k in LABELS]] if name in SQUARE else data
        ref = _reference(name, p, aligned)
        step.run(ctx, [form])
        assert list(ctx) == ["checked"]
        result, log = _snapshot(ctx["checked"]), step.export(ctx)
        errors = _errors(result, log, ref)
        proof.update(expected=ref[0], reference_log=ref[1], expected_info=ref[2], reference=ref[3],
                     observed=result, observed_log=log, deviation=errors, tolerance=dict(form=FORM_ATOL, log=LOG_ATOL),
                     metric="per-field absolute and relative errors, absolute threshold; counts exact")
        if name in SQUARE and case == "reorder_rows":
            # A positional control explains the discrepancy without accepting it.
            positional = _reference(name, p, data)
            control = _errors(result, log, positional)
            assert not _within(errors) and _within(control)
            proof.update(conclusion="discrepancy", reason="categories_compared_by_position",
                         control=positional, control_errors=control)
        else:
            assert _within(errors), errors
            proof["conclusion"] = "pass"
    assert _snapshot(form) == proof["input"] and ctx.step_params == proof["parameters"]
    record_property("source_agreement", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))
