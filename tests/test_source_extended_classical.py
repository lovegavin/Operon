"""Archived table computations. Compare source units under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import re
import subprocess

import numpy as np
import pandas as pd
import pytest

from public_table_pins import DATA_COMMIT, FILES
from scripts.build_official_library import SEED
from src.core import Form, StepError, ValidationError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_observation_measurements import _pack, _snap
from test_source_partition_measurements import _indexed
from test_source_regression_diagnostics import isolated_runtime


QUADE, GQ, MAUCHLY = "quade_test", "goldfeld_quandt", "mauchly_test"
T2, BOX, TOST = "hotelling_t2", "box_m", "tost_equivalence"
REFERENCE = {
    QUADE: "R stats::quade.test, matrix with complete blocks in rows",
    GQ: "R lmtest::gqtest, intercept plus one predictor, point 0.5",
    MAUCHLY: "R stats::mauchly.test, intercept-only model and identity contrasts, auxiliary chi-square from W",
    T2: "R stats::manova Hotelling-Lawley, cross-checked with statsmodels.stats.multivariate.test_mvmean_2indep",
    BOX: "R stats::cov per group, statsmodels.stats.multivariate.test_cov_oneway chi-square branch",
    TOST: "R stats::t.test at both bounds and central interval, checked with statsmodels.stats.weightstats.ttost_ind",
}
SCRIPT = Path(__file__).with_name("extended_classical_reference.R")
TOL = dict(float32_rtol=8e-8, log_rtol=3e-9, atol=2e-12, probability_atol=0, exact_counts=True)
POS = {
    QUADE: ("orange", "age_subset", "tree_blocks"),
    GQ: ("less", "two_sided", "missing", "order_by_height", "fraction"),
    MAUCHLY: ("iris_all", "iris_setosa", "standardized", "loblolly"),
    T2: ("missing", "subset", "unequal", "swap"),
    BOX: ("subset", "unequal", "two_groups"),
    TOST: ("missing", "pooled", "narrow", "plant_growth", "unequal", "swap"),
}
NEG = {
    QUADE: ("missing", "one_block", "one_treatment"),
    GQ: ("same_field", "unknown", "bad_order", "bad_fraction", "few", "constant"),
    MAUCHLY: ("missing", "one_feature", "few", "singular"),
    T2: ("same_group", "unknown", "too_small", "disjoint", "singular"),
    BOX: ("missing", "unknown", "too_small", "one_group", "singular"),
    TOST: ("same_group", "unknown", "too_small", "disjoint", "bad_margin", "bad_alpha"),
}
MALFORMED = ("no_marker", "wrong_marker", "duplicate", "length", "width")
COMMON_POS = ("base", "transpose", "reorder", "rename")
CASES = [(name, case) for name in REFERENCE for case in (
    *COMMON_POS, *POS[name], "wrong_axis", *NEG[name], *MALFORMED)]
CASES += [(name, "meta_" + case) for name in (T2, TOST) for case in MALFORMED]
STATS = ["diff", "se", "df", "t_low", "p_low", "t_high", "p_high", "p", "equivalent",
         "ci_low", "ci_high", "n_a", "n_b", "mean_diff"]
COUNTS = {"n", "n_a", "n_b", "n_features", "n_groups", "n_samples", "df1", "df2", "n_blocks",
          "n_treatments", "equivalent", "segment1_n", "segment2_n"}


def _digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def _data(dataset):
    if dataset == "iris":
        base = Path(__file__).parent / "fixtures" / "observations"
        source = json.loads((base / "expected.json").read_bytes())["iris"]
        path = base / source["file"]
        assert _sha(path) == source["sha256"]
        frame = pd.read_csv(path, names=source["fields"], dtype=str)
        frame.index = [f"iris-{i:03d}" for i in range(1, len(frame) + 1)]
        assert len(frame) == 150 and frame.species.value_counts().to_dict() == dict.fromkeys(source["groups"], 50)
        return frame, dict(source, dataset=dataset, rows=len(frame))
    folder = os.environ.get("OPERONSI_PUBLIC_INPUTS")
    if not folder:
        pytest.skip("Requires local Rdatasets tables with digests in public_table_pins")
    count, pin = FILES[dataset]
    path = Path(folder) / (dataset + ".csv")
    assert _sha(path) == pin
    frame = pd.read_csv(path, dtype=str).set_index("rownames")
    assert len(frame) == count and frame.index.is_unique
    return frame, dict(dataset=dataset, repository="vincentarelbundock/Rdatasets", commit=DATA_COMMIT,
                       path="csv/datasets/" + path.name, sha256=pin, rows=count)


def _table(name, case):
    wide = name == QUADE or case == "loblolly"
    if wide:
        orange = case == "orange"
        raw, src = _data("Orange" if orange else "Loblolly")
        subject, value = ("Tree", "circumference") if orange else ("Seed", "height")
        assert not raw.duplicated(subset=[subject, "age"]).any()
        src["block_key"], src["value"] = subject, value
        data = raw.pivot(index=subject, columns="age", values=value).astype(float)
        data = data[sorted(data, key=int)]
        assert data.size == len(raw) and data.notna().all().all()
        if case == "age_subset":
            data = data[["3", "5", "10"]]
        if case == "tree_blocks":
            data = data.T
        return data, None, src
    if name == GQ or name == MAUCHLY and not case.startswith("iris"):
        data, src = _data("trees")
        data = data.astype(float)
        if case == "standardized":
            data = (data - data.mean()) / data.std(ddof=1)
            src["preprocessing"] = "center, divide by sample standard deviation per column"
        return data, None, src
    plant = case == "plant_growth"
    raw, src = _data("PlantGrowth" if plant else "iris")
    field = "group" if plant else "species"
    groups = raw.pop(field)
    frame = raw.astype(float)
    if name == MAUCHLY:
        if case == "iris_setosa":
            frame = frame.loc[groups == "Iris-setosa"]
        return frame, None, src
    levels = ["ctrl", "trt1"] if plant else src["groups"][1:]
    if name == BOX and case != "two_groups":
        levels = src["groups"]
    if case == "swap":
        levels = levels[::-1]
    frame = frame.loc[groups.isin(levels)]
    if case == "subset":
        frame = frame[["sepal_width", "sepal_length"]]
    if case == "unequal":
        frame = frame.iloc[7:-3]
    if case == "too_small":
        frame = frame.iloc[[0, *range(50, len(frame))]]
    if case == "one_group":
        frame = frame.iloc[:50]
    codes = groups.loc[frame.index].map({k: float(i) for i, k in enumerate(levels)})
    src.update(group=field, coding=levels)
    return frame, codes, src


def _form(table, row, col, transpose):
    dims = [row, col]
    array = table.to_numpy(dtype=np.float64, copy=True)
    labels = {row: _indexed(table.index.tolist()), col: _indexed(table.columns.tolist())}
    info = dict(missing_code=np.nan, origin=table.index.tolist(), field=table.columns.tolist(),
                unrelated="prior", representation="source")
    result = Form(array.T.copy() if transpose else array, dims[::-1] if transpose else dims, labels,
                  info, {row: ["origin"], col: ["field"]})
    result.validate()
    return result


def _inputs(name, case):
    x, group, src = _table(name, case)
    if case == "reorder":
        x = x.iloc[::-1, ::-1]
    if case == "missing":
        x.iloc[2, 0] = np.nan
        x.iloc[-3, -1] = np.nan
    if case in ("few", "one_block"):
        x = x.iloc[:1 if case == "one_block" else 3]
    if case in ("one_feature", "one_treatment"):
        x = x.iloc[:, :1]
    if case == "singular":
        x.iloc[:, -1] = 0.
    if case == "constant":
        x["Girth"] = 2.
    if group is not None:
        group = group.loc[x.index]
    p = dict(output="result")
    row = "block" if name == QUADE else "sample"
    col = "treatment" if name == QUADE else "variable" if name == GQ else "feature"
    if case == "rename":
        p[row + "_dim"], p[col + "_dim"] = "observations", "fields"
        row, col = "observations", "fields"
    if case == "wrong_axis":
        p[row + "_dim"] = "unknown"
    if name == GQ:
        p.update(regressor="Girth", response="Volume")
        if case in ("less", "two_sided"):
            p["alternative"] = case.replace("_", "-")
        if case == "order_by_height":
            p["order_by"] = "Height"
        if case in ("fraction", "bad_fraction"):
            p["fraction"] = .2 if case == "fraction" else .5
        if case == "bad_order":
            p["order_by"] = "absent"
        if case in ("same_field", "unknown"):
            p["response"] = "Girth" if case == "same_field" else "absent"
    if group is not None:
        p["group_label"] = "absent" if case == "unknown" else "arm"
        if name == BOX:
            x = x.assign(arm=group)
        else:
            p.update(group_a="0", group_b="0" if case == "same_group" else "1", group_dim="code")
            if name == TOST:
                p.update(margin=0 if case == "bad_margin" else .1 if case == "narrow" else .5,
                         alpha=.5 if case == "bad_alpha" else .1 if case == "pooled" else .05,
                         equal_var=case == "pooled")
    src.update(case=case, row_ids=x.index.tolist(), columns=x.columns.tolist())
    forms = [_form(x, row, col, case == "transpose")]
    if name in (T2, TOST):
        meta = group.to_frame("arm").iloc[::-1]
        if case == "disjoint":
            meta.index = "not-" + meta.index
        forms.append(_form(meta, row, "code", case != "transpose"))
    bad = case.removeprefix("meta_")
    if bad in MALFORMED:
        f = forms[int(case.startswith("meta_"))]
        if bad == "no_marker":
            del f.info["missing_code"]
        elif bad == "wrong_marker":
            f.info["missing_code"] = "invalid"
        elif bad == "duplicate":
            first, second = list(f.labels[row])[:2]
            f.labels[row][first] = f.labels[row][second]
        elif bad == "length":
            f.info["origin"].pop()
        elif bad == "width":
            f.data = f.data.take([0], axis=f.dims.index(row))
    return x, group, forms, p, src


@lru_cache
def _oracle(method, params, text):
    binary = os.environ.get("OPERONSI_CLASSICAL_R")
    if not binary:
        pytest.skip("Requires local R with jsonlite and lmtest")
    result = subprocess.run([binary, "--vanilla", "--slave", "-f", str(SCRIPT), "--args", method, params],
                            text=True, capture_output=True, input=text, timeout=45)
    assert result.returncode == 0, result.stderr
    return dict(json.loads(result.stdout), stderr=result.stderr, sha256=_sha(SCRIPT),
                input_sha256=sha256(text.encode()).hexdigest())


def _scalar(fields, info, log):
    return dict(form=dict(data=[[v] for v in fields.values()], dims=["statistic", "value"], dtype="float32",
                          labels={"statistic": _indexed(fields), "value": {"value": 0}},
                          axis_info={}, info=dict(missing_code=None, **info)), log=log)


def _reference(name, x, group, p, proof):
    from statsmodels.stats import multivariate, weightstats

    settings = p.copy()
    frame = x.copy()
    if group is not None:
        if name == BOX:
            frame = frame.drop(columns=["arm"])
        frame.insert(0, "group_code", group)
    if name == GQ:
        for k, v in dict(fraction=0., alternative="greater", order_by=p["regressor"]).items():
            settings.setdefault(k, v)
    text = frame.to_csv(index=False, float_format=float.hex, na_rep="NA")
    proof["control"] = control = _oracle(name, json.dumps(settings, sort_keys=True), text)
    assert control["inputs"]["rows"] == len(frame) and control["inputs"]["columns"] == frame.columns.tolist()
    ref = control["answer"]
    info = dict(method=name)
    if name == QUADE:
        assert len(ref) == 6
        return _scalar(ref, {"method": "Quade"}, ref)
    if name == GQ:
        extra = {k: settings[k] for k in ("fraction", "alternative", "order_by", "response", "regressor")}
        proof["ordered_ids"] = [frame.index[i-1] for i in control["inputs"]["ordered_rows"]]
        return _scalar(ref, info, dict(ref, **extra))
    if name == MAUCHLY:
        meta = dict(method="Mauchly sphericity, chi-square approximation",
                    n_samples=len(x), n_features=len(x.columns))
        return _scalar(ref, meta, ref)
    if name == BOX:
        sizes, covariances, labels = [], [], []
        for key, data in ref.items():
            locations = np.flatnonzero(group.values == float(key))
            assert data["rows"] == (locations + 1).tolist()
            covariances.append(np.asarray(data["covariance"], dtype=float))
            sizes.append(len(locations))
            labels.append(str(float(key)))
        test = multivariate.test_cov_oneway(covariances, sizes)
        fields = dict(M=test.statistic_base, chi2=test.statistic_chi2, df=int(test.df_chi2),
                      p=test.pvalue_chi2, n_groups=len(sizes), n_features=frame.shape[1]-1, n=sum(sizes))
        correction = 1. - fields["chi2"]/fields["M"]
        return _scalar(fields, dict(method="Box's M chi-square approximation", correction=correction),
                       dict(fields, groups=labels, correction=correction))
    both = [x.loc[group == i] for i in (0., 1.)]
    split = dict(group_a=p["group_a"], group_b=p["group_b"])
    if name == T2:
        a, b = [part.dropna().to_numpy() for part in both]
        result = multivariate.test_mvmean_2indep(a, b)
        other = dict(T2=result.t2, F=result.statistic, p=result.pvalue, df1=result.df[0], df2=result.df[1])
        proof["second_control"] = _pack(other)
        np.testing.assert_allclose(list(other.values()), [ref[k] for k in other], rtol=1e-9, atol=0)
        return _scalar(ref, dict(info, test="f", **split), dict(ref, **split))
    additional = []
    for field, values in zip(x.columns, ref, strict=True):
        a, b = [part[field].dropna().to_numpy() for part in both]
        args = dict(low=-p["margin"], upp=p["margin"], usevar="pooled" if p["equal_var"] else "unequal")
        prob, lo, hi = weightstats.ttost_ind(a, b, **args)
        direct = [lo[2], lo[0], lo[1], hi[0], hi[1], prob]
        np.testing.assert_allclose(direct, values[2:8], rtol=1e-9, atol=0)
        additional.append(direct)
    proof["second_control"] = _pack(additional)
    axis = p.get("feature_dim", "feature")
    form = dict(data=ref, dims=[axis, "statistic"], dtype="float32", info=dict(missing_code=None),
                labels={axis: _indexed(x.columns), "statistic": _indexed(STATS)}, axis_info={})
    log = dict(split, margin=p["margin"], alpha=p["alpha"], equal_var=p["equal_var"],
               n_a=len(both[0]), n_b=len(both[1]), n_features=x.shape[1])
    return dict(form=form, log=log)


def _measure(expected, actual):
    errors = []
    columns = {i: k for k, i in expected["form"]["labels"]["statistic"].items()}

    def visit(a, b, path):
        if isinstance(a, dict):
            assert sorted(a) == sorted(b)
            for k in a:
                visit(a[k], b[k], [*path, k])
        elif isinstance(a, list):
            for i, (x, y) in enumerate(zip(a, b, strict=True)):
                visit(x, y, [*path, i])
        elif type(a) in (float, int):
            assert type(b) in (float, int) and math.isfinite(a) and math.isfinite(b)
            cell = path[:2] == ["form", "data"]
            field = columns[path[3] if expected["form"]["dims"][-1] == "statistic" else path[2]] if cell else path[-1]
            scalar_df = field == "df" and expected["form"]["dims"] == ["statistic", "value"]
            exact = field in COUNTS or scalar_df or path[:2] == ["form", "labels"]
            probability = field in ("p", "p_low", "p_high")
            rtol = 0 if exact else TOL["float32_rtol" if cell else "log_rtol"]
            atol = 0 if exact or probability else TOL["atol"]
            error = abs(a-b)
            errors.append(dict(path=path, field=field, absolute=error, relative=error/abs(a) if a else None,
                               limit=atol+rtol*abs(a), expected=a, observed=b, within=error <= atol+rtol*abs(a)))
        else:
            assert type(a) is type(b) and a == b

    visit(expected, actual, [])
    assert errors
    return errors


def _bindings(step, proof):
    path = SEED / proof["source"]
    helpers = {
        QUADE: (), MAUCHLY: ("_stats20_common",), GQ: ("_stats20_common", "_regression54_common"),
        BOX: ("_stats20_common", "_stats21_common"), T2: ("_tests39_common", "_stats20_common"), TOST: (),
    }[proof["operator"]]
    if proof["operator"] != QUADE:
        helpers += ("_ext_common",)
    if "_stats20_common" in helpers:
        helpers += ("_observed_values",)
    proof.update(helper_sha256={k: _sha(path.parent / (k+".py")) for k in helpers},
                 definition_sha256=_digest(step.definition),
                 input_output_contract_sha256=_digest(step.definition["contracts"]),
                 declaration=deepcopy(step.definition),
                 parameter_schema=json.loads((path.parent / step.parameters_file).read_bytes()),
                 test_sha256=_sha(Path(__file__)), reference_sha256=_sha(SCRIPT))


def _guard(forms):
    for item in forms:
        try:
            item.validate()
        except ValidationError as error:
            return dict(rejected=True, reason=str(error))
    return dict(rejected=False)


REASONS = {
    "no_marker": "missing_code", "wrong_marker": "missing_code", "duplicate": "multiple labels",
    "length": "has length", "width": "axis size|two blocks|four complete|sample count", "meta_width": "parallel",
    "wrong_axis": "unknown", "missing": "complete|missing", "one_block": "two blocks",
    "one_treatment": "two treatments", "one_feature": "three features", "few": "sample count|four complete",
    "singular": "singular", "constant": "constant", "bad_fraction": "fraction", "bad_order": "order column",
    "same_field": "different", "same_group": "differ", "unknown": "absent", "one_group": "two groups",
    "too_small": "two samples|more than", "disjoint": "no samples|two samples",
    "bad_margin": "margin", "bad_alpha": "alpha",
}


def _check_record(proof):
    name, case, result = (proof[k] for k in ("operator", "case", "conclusion"))
    if proof["negative"]:
        fault = case.removeprefix("meta_")
        structural = fault in ("duplicate", "length", "width")
        assert proof["upstream_form_guard"]["rejected"] == structural
        if result == "rejected":
            assert re.search(REASONS[case], proof["observed"])
            return
        assert result == "discrepancy"
        if case == "width" and name in (T2, TOST):
            assert proof["issue"] == "uncaught IndexError" and "out of bounds" in proof["observed"]
            return
        assert name != BOX and fault in ("duplicate", "length", "no_marker", "wrong_marker")
        assert proof["issue"] == "source accepted " + case and "form" in proof["observed"]
        return
    if result == "matched":
        assert all(e["within"] for e in proof["errors"])
        return
    assert result == "discrepancy"
    cell, = [e for e in proof["errors"] if not e["within"]]
    assert cell["path"][:2] == ["form", "data"]
    assert 0 < cell["expected"] < np.finfo(np.float32).tiny
    assert cell["observed"] == float(np.float32(cell["expected"]))
    if name == MAUCHLY:
        assert case == "iris_all" and cell["field"] == "p" and cell["observed"] == 0.
        assert proof["observed"]["log"]["p"] > 0
    else:
        assert name == TOST and case in (*COMMON_POS, "missing", "pooled", "swap")
        assert cell["field"] == ("p_low" if case == "swap" else "p_high")
        assert cell["observed"] > 0.
        axis = proof["observed"]["form"]["dims"][0]
        assert proof["observed"]["form"]["labels"][axis]["petal_width"] == cell["path"][2]


@pytest.mark.parametrize("name,case", CASES)
def test_extended_classical(name, case, isolated_runtime, record_property):
    step, proof = _source(name)
    _bindings(step, proof)
    x, groups, forms, params, src = _inputs(name, case)
    ctx = _Context(**deepcopy(params))
    malformed = case.removeprefix("meta_") in MALFORMED
    negative = malformed or case in NEG[name] or case == "wrong_axis"
    proof.update(case=case, provenance=src, parameters=params, inputs=list(map(_snap, forms)),
                 tolerance=TOL, reference=REFERENCE[name], environment=isolated_runtime,
                 versions={k: version(k) for k in ("scipy", "numpy", "pandas", "statsmodels")},
                 metric="Per-number absolute and relative errors. No absolute floor for probabilities. "
                        "Exact counts, IDs, values of non-numeric metadata, annotation bindings and missingness.",
                 limitations="Historical source only. Form NaN recorded as null. No claims about suitability of "
                             "statistical assumptions, parameter choices, study design or a packaged application. "
                             "Record archived statistic method tags separately from their current keyword eligibility.",
                 negative=negative, upstream_form_guard=_guard(forms))
    assert len(forms) == step.definition["inputs_arity"]
    if not malformed:
        assert not proof["upstream_form_guard"]["rejected"]
    try:
        if negative:
            proof.update(expected="rejection")
            try:
                step.run(ctx, forms)
            except (StepError, ValidationError) as error:
                assert not ctx and not ctx.metadata
                proof.update(observed=str(error), rejection_type=type(error).__name__, conclusion="rejected")
            except IndexError as error:
                assert not ctx and not ctx.metadata
                proof.update(observed=str(error), issue="uncaught " + type(error).__name__, conclusion="discrepancy")
            else:
                proof.update(observed=dict(form=_snap(ctx["result"]), log=_pack(step.export(ctx))),
                             issue="source accepted " + case, conclusion="discrepancy")
        else:
            expected = _pack(_reference(name, x, groups, params, proof))
            proof.update(expected=expected)
            step.run(ctx, forms)
            assert list(ctx) == ["result"] and not ctx.metadata
            out = ctx["result"]
            out.validate()
            actual = dict(form=_snap(out), log=_pack(step.export(ctx)))
            proof.update(observed=actual, archived_method_field="method" in out.info)
            errors = _measure(expected, actual)
            outside = [e for e in errors if not e["within"]]
            proof.update(errors=errors, deviation=max(e["absolute"] for e in errors),
                         conclusion="discrepancy" if outside else "matched")
            if outside:
                proof["issue"] = "outside numerical tolerance at " + str([e["path"] for e in outside])
                proof["float32_rounding"] = [e["observed"] == float(np.float32(e["expected"])) for e in outside]
        assert list(map(_snap, forms)) == proof["inputs"] and ctx.step_params == params
    except (Exception, pytest.fail.Exception) as error:
        proof.update(conclusion="failure", issue=str(error)[:1200])
        raise
    finally:
        record_property("source_extended_classical", json.dumps(_pack(proof), sort_keys=True,
                                                                  ensure_ascii=False, allow_nan=False))
    # As in the archived univariate checks, preserve discrepancies in the source ledger.
    _check_record(proof)
    if os.environ.get("OPERONSI_EXTENDED_STRICT") == "1":
        assert proof["conclusion"] == ("rejected" if negative else "matched"), proof.get("issue")
