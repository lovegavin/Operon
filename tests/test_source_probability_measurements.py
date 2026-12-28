"""Archived source comparisons only. See docs/protocol/operator.md for independent release evidence."""

from copy import deepcopy
from fractions import Fraction
from importlib.metadata import version
import json
import math
from pathlib import Path

import numpy as np
import pytest

from scripts.build_official_library import SEED
from src.core import Form, StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _indexed, _snapshot
from test_source_regression_diagnostics import isolated_runtime


FDR, CORRECTION, STOREY, FISHER = "stats_fdr", "correction", "storey_qvalue", "fisher_combined"
IDS = ["001", "1", "甲", "s,4", "b", "a", "last", "8"]
P = [0.5, 0.003, 1.0, 0.003, 0.0, 0.25, 0.015, 0.77]
ALPHA = 0.125
METHODS = {"bh": "fdr_bh", "by": "fdr_by", "holm": "holm", "bonferroni": "bonferroni"}
CASES = [(FDR, m, c) for m in METHODS for c in ("regular", "reversed", "boundary", "singleton", "renamed")]
CASES += [(CORRECTION, m, c) for m in ("fdr", "bonferroni")
          for c in ("regular", "transposed", "missing", "reversed", "boundary", "renamed", "singleton")]
CASES += [(STOREY, str(lam), c) for lam in (0.25, 0.5, 0.75)
          for c in ("regular", "transposed", "reversed", "no_tail", "all_tail", "singleton")]
CASES += [(FISHER, "fisher", c) for c in ("regular", "transposed", "reversed", "singleton", "renamed", "three")]
INVALID = {
    FDR: ("missing", "negative", "above_one", "width", "unknown"),
    CORRECTION: ("negative", "above_one", "all_missing", "unknown", "absent_label", "collision", "alpha_zero"),
    STOREY: ("missing", "negative", "above_one", "width", "lambda_one"),
    FISHER: ("missing", "negative", "above_one", "absent_label", "wrong_axis"),
}
CASES += [(name, "invalid", case) for name, items in INVALID.items() for case in items]
CASES.append((STOREY, "default", "schema_default_axis"))
REFERENCE = {
    FDR: "statsmodels.stats.multitest.multipletests on the entire test family",
    CORRECTION: "statsmodels.stats.multitest.multipletests on finite rows, strict adjusted p < alpha",
    STOREY: "Fixed-lambda tail fraction computed with fractions.Fraction, multiplied by scipy.stats.false_discovery_control (BH)",
    FISHER: "scipy.stats.combine_pvalues(method='fisher') directly on selected columns, cross-checked by scipy.special.gammaincc",
}
LIMITS = dict(float64=2e-13, float32=5e-8, fisher_statistic=4e-6, decision_or_count=0)


def _fixture(name, method, case):
    p = np.asarray(P[:1] if case == "singleton" else P, dtype=np.float64)
    ids = IDS[:len(p)]
    if case == "reversed":
        p, ids = p[::-1].copy(), ids[::-1]
    elif case == "boundary":
        p[:] = 1.0
        p[2] = ALPHA / len(p)
    elif case in ("all_tail", "no_tail"):
        p[:] = 1.0 if case == "all_tail" else 0.01
    elif case in ("negative", "above_one", "missing"):
        p[1] = {"negative": -0.1, "above_one": 1.1, "missing": np.nan}[case]
    elif case == "all_missing":
        p[:] = np.nan
    params = dict(output="measured")
    row, col = "feature", "statistic"
    columns = ["P"]
    data = p[:, None]
    if name == FDR:
        row, col = ("hypothesis", "prob") if case == "renamed" else ("test", "pvalue")
        params.update(test_dim=row, pvalue_dim=col, alpha=ALPHA,
                      method="invalid" if case == "unknown" else "bh" if method == "invalid" else method)
    elif name == CORRECTION:
        col = "fields" if case == "renamed" else col
        columns = ["score", "概率" if case == "renamed" else "P"]
        params.update(dim=col, pfield="absent" if case == "absent_label" else columns[1],
                      method="invalid" if case == "unknown" else "bonferroni" if method == "invalid" else method,
                      alpha=0.0 if case == "alpha_zero" else ALPHA)
        if case == "collision":
            columns[0] = "SIGNIFICANT"
        data = np.column_stack(([IDS.index(i) - 3 for i in ids], p))
    elif name == STOREY:
        schema = json.loads((SEED / "src/task/step/steps/storey_qvalue.StoreyQvalueStep.parameters.json").read_bytes())
        col = schema["properties"]["value_dim"]["default"]
        if method != "default":
            params.update(value_dim=col)
            params["lambda"] = 1.0 if case == "lambda_one" else 0.5 if method == "invalid" else float(method)
    else:
        assert name == FISHER
        columns = ["first", "score", "second"] if case == "renamed" else ["pvalue_2", "score", "PValue"]
        if case == "renamed":
            params["pvalue_dims"] = ["second", "first"]
        if case == "absent_label":
            params["pvalue_dims"] = ["absent"]
        if case == "wrong_axis":
            params["statistic_dim"] = "absent"
        right = np.array([(IDS.index(i) + 1) / 9 for i in ids])
        data = np.column_stack((np.where(p == 0, 1e-9, p), np.full(len(p), 15), right))
        if case == "three":
            columns.append("pvalue_3")
            data = np.column_stack((data, 1 - right))
    if case == "width":
        columns.append("other")
        data = np.column_stack((p, p))
    dims = [row, col]
    if case == "transposed":
        data, dims = data.T, dims[::-1]
    form = Form(data.copy(), dims, {row: _indexed(ids), col: _indexed(columns)},
                info={"missing_code": np.nan, "origin": ids, "fields_original": columns},
                axis_info={row: ["origin"], col: ["fields_original"]})
    return form, params, ids, p


def _reference(name, params, ids, p, source):
    from scipy.special import gammaincc
    from scipy.stats import combine_pvalues, false_discovery_control
    from statsmodels.stats.multitest import multipletests

    n = len(ids)
    row = params.get("test_dim", "feature")
    method = params.get("method")
    dtype = "float64" if name == FDR else "float32"
    if name == FDR:
        reject, adjusted, *_ = multipletests(p, alpha=ALPHA, method=METHODS[method])
        data = np.column_stack((p, adjusted, reject))
        cols = ["p_value", "adjusted_p", "rejected"]
        log = dict(method=method, n_tests=n, n_rejected=int(reject.sum()))
        info = dict(log, alpha=ALPHA)
    elif name == CORRECTION:
        keep = np.isfinite(p)
        adjusted = np.full(n, np.nan)
        adjusted[keep] = multipletests(p[keep], alpha=ALPHA, method="fdr_bh" if method == "fdr" else method)[1]
        reject = adjusted < ALPHA
        data = np.column_stack(([IDS.index(i) - 3 for i in ids], p, adjusted, reject))
        if source["dims"][0] != row:
            data = data.T
        details = [dict(label=i, p=float(v) if finite else None, q=float(q) if finite else None, significant=bool(r))
                   for i, v, q, r, finite in zip(ids, p, adjusted, reject, keep, strict=True)]
        log = dict(method=method, alpha=ALPHA, n_tests=int(keep.sum()), n_significant=int(reject.sum()),
                   min_q=float(np.nanmin(adjusted)), results=details)
        form = deepcopy(source)
        form["labels"][params["dim"]].update(Q_VALUE=2, SIGNIFICANT=3)
        form["info"]["fields_original"].extend([None, None])
        form["info"]["correction_method"] = method
        form.update(data=np.where(np.isnan(data), None, data).tolist(), dtype=dtype)
        return dict(form=form, log=log)
    elif name == STOREY:
        lam = params.get("lambda", 0.5)
        weight = min(1.0, float(Fraction(int((p >= lam).sum()), n) / (1 - Fraction(lam))))
        q = false_discovery_control(p, method="bh") * weight
        data, cols = q[:, None], ["qvalue"]
        # Synthetic families have p in [0,1]. The BH minimum includes the last rank.
        log = {"n_tests": n, "pi0": weight, "lambda": lam, "n_q_lt_0_05": int((q < 0.05).sum())}
        info = {"method": "storey_fixed_lambda", "missing_code": None, "lambda": lam, "pi0": weight}
    else:
        assert name == FISHER
        table = np.asarray(source["data"], dtype=float)
        if source["dims"][0] != row:
            table = table.T
        chosen = [2, 0] if params.get("pvalue_dims") else [0, 2, 3] if table.shape[1] == 4 else [0, 2]
        values = table[:, chosen]
        stat, prob = combine_pvalues(values, method="fisher", axis=1)
        half = np.array([-math.fsum(math.log(t) for t in r) for r in values])
        np.testing.assert_allclose(stat, 2 * half, rtol=0, atol=LIMITS["float64"])
        np.testing.assert_allclose(prob, gammaincc(len(chosen), half), rtol=0, atol=LIMITS["float64"])
        data = np.column_stack((stat, prob))
        cols = ["chi2", "P"]
        log = dict(method="fisher", n_features=n, n_pvalues=len(chosen))
        info = dict(method="fisher", missing_code=None)
    return dict(form=dict(data=data.tolist(), dtype=dtype, dims=[row, "statistic"],
                          labels={row: _indexed(ids), "statistic": _indexed(cols)}, info=info, axis_info={}), log=log)


def _compare(name, expected, actual):
    errors = []
    for key in ("labels", "axis_info", "info", "dims", "dtype"):
        assert expected["form"][key] == actual["form"][key]
    mask = []
    for i, (row, other) in enumerate(zip(expected["form"]["data"], actual["form"]["data"], strict=True)):
        for j, (x, y) in enumerate(zip(row, other, strict=True)):
            if x is None:
                assert y is None
                mask.append([i, j])
                continue
            assert math.isfinite(x) and math.isfinite(y)
            field = i if expected["form"]["dims"][0] in ("statistic", "fields") else j
            decision = name == FDR and field == 2 or name == CORRECTION and field == 3
            limit = "fisher_statistic" if name == FISHER and field == 0 else actual["form"]["dtype"]
            if decision:
                limit = "decision_or_count"
            errors.append(dict(path=["form", i, j], absolute=abs(x - y), limit=LIMITS[limit],
                               relative=abs(x - y) / abs(x) if x else None))

    def trace(x, y, path):
        if isinstance(x, dict):
            assert x.keys() == y.keys()
            for key in x:
                trace(x[key], y[key], path + [key])
        elif isinstance(x, list):
            for i, (a, b) in enumerate(zip(x, y, strict=True)):
                trace(a, b, path + [i])
        elif type(x) is float:
            assert math.isfinite(x) and math.isfinite(y)
            errors.append(dict(path=path, absolute=abs(x - y), limit=LIMITS["float64"],
                               relative=abs(x - y) / abs(x) if x else None))
        else:
            assert x == y and type(x) is type(y)

    trace(expected["log"], actual["log"], ["log"])
    return dict(values=errors, missing=mask, outside=[row["path"] for row in errors if row["absolute"] > row["limit"]])


@pytest.mark.parametrize("name,method,case", CASES)
def test_archived_probabilities(name, method, case, isolated_runtime, record_property):
    step, proof = _source(name)
    form, params, ids, p = _fixture(name, method, case)
    before = _snapshot(form)
    ctx = _Context(**deepcopy(params))
    proof.update(case=case, method=method, input=before, parameters=params, test_sha256=_sha(Path(__file__)),
                 provenance="Synthetic labeled probabilities and a decoy score column where applicable",
                 runtime_sha256=isolated_runtime["asset_sha256"], python=isolated_runtime["python"],
                 wheels=isolated_runtime["wheels"], versions={k: version(k) for k in ("numpy", "scipy", "statsmodels")},
                 reference=REFERENCE[name], tolerance=LIMITS, metric="Absolute error per value, exact masks, counts and decisions",
                 limitations="Archive source checks only. Small synthetic families. No protocol credit. Storey tests cover "
                             "a fixed-lambda estimate and BH components only. Fisher checks use positive probabilities.")
    proof["helper_sha256"] = {path.as_posix(): _sha(path) for path in {
        Path("src/core/forms/metadata.py"), Path("library/seed/src/task/step/steps/_ml_validation.py")}}
    no_tail = name == STOREY and case == "no_tail"
    if no_tail:
        control = Path(__file__).parent / "fixtures" / "probability_qvalue.json"
        table = json.loads(control.read_bytes())
        assert table["script"] == _sha(Path(__file__).with_name("probability_reference.R"))
        answer, = [v for v in table["records"] if v["inputs"] == [params["lambda"], *p.tolist()]]
        assert answer["outputs"] is None and not (p >= params["lambda"]).any()
        proof.update(reference="Bioconductor qvalue::qvalue(p, lambda, lfdr.out=FALSE)",
                     control_sha256=_sha(control), control=answer, metric="Reject nonpositive pi0",
                     limitations="Archived source only. Fixed lambda and no p-value in the upper tail.")
        proof["versions"].update(R=table["R"], qvalue=table["qvalue"])
        expected = "reject nonpositive pi0"
    else:
        expected = "reject invalid input" if method == "invalid" else _reference(name, params, ids, p, before)
    try:
        step.run(ctx, [form])
    except StepError as error:
        assert not ctx
        actual = str(error)
        outcome = "rejected" if method == "invalid" else "discrepancy"
    else:
        assert list(ctx) == ["measured"]
        actual = dict(form=_snapshot(ctx["measured"]), log=step.export(ctx))
        if method == "invalid" or no_tail:
            outcome = "discrepancy"
        else:
            errors = _compare(name, expected, actual)
            proof["errors"] = errors
            outcome = "discrepancy" if errors["outside"] else "pass"
    assert _snapshot(form) == before and params == ctx.step_params
    proof.update(conclusion=outcome, expected=expected, observed=actual)
    record_property("source_probabilities", json.dumps(proof, ensure_ascii=False, allow_nan=False, sort_keys=True))
    # Keep the initial mismatches visible independently of the test-runner exit status.
    if name == CORRECTION and case in ("negative", "above_one"):
        assert outcome == "discrepancy" and method == "invalid"
        adjusted = -0.8 if case == "negative" else 1.0
        assert actual["log"]["results"][1] == {
            "label": "1", "p": p[1], "q": adjusted, "significant": case == "negative"}
        assert actual["form"]["data"][1][2:] == [float(np.float32(adjusted)), float(case == "negative")]
    elif no_tail:
        assert outcome == "discrepancy" and actual["log"]["pi0"] == 0
        assert actual["form"]["data"] == [[0.0] for _ in ids]
    elif case == "schema_default_axis":
        assert name == STOREY and before["dims"] == ["feature", "pvalue"]
        assert outcome == "discrepancy" and "expected 'feature' and 'statistic'" in actual
        explicit, args, _, _ = _fixture(STOREY, "0.5", "regular")
        assert _snapshot(explicit) == before and args["value_dim"] == "pvalue"
    elif method == "invalid":
        assert outcome == "rejected"
        message = {"missing": "p-values", "negative": "p-values", "above_one": "p-values",
                   "width": "p-value", "unknown": "method", "absent_label": "absent",
                   "all_missing": "no finite", "collision": "already exists", "alpha_zero": "alpha",
                   "lambda_one": "lambda", "wrong_axis": "absent"}
        assert message[case] in actual
    else:
        assert outcome == "pass"
        if case == "boundary" and method in ("bh", "bonferroni", "fdr"):
            assert actual["form"]["data"][2][-2:] == [ALPHA, float(name == FDR)]
