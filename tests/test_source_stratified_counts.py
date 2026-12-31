"""Source-only count comparisons under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version
import json
import os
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


TREND, MH, WOOLF = "cochran_armitage", "mantel_haenszel", "woolf_test"
SCRIPT = Path(__file__).with_name("stratified_counts_reference.R")
OCCUPATIONS = "2eb17e4b288ddba3500284dbf9f50e58feae1d82d27218736b11858da131ee36"
WIND = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()
COLUMNS = {
    TREND: ["cases", "total"],
    MH: ["case_exposed", "case_unexposed", "control_exposed", "control_unexposed"],
    WOOLF: ["a", "b", "c", "d"],
}
OPTIONS = {TREND: ["cases_column", "total_column"], MH: COLUMNS[MH], WOOLF: [c+"_label" for c in COLUMNS[WOOLF]]}
FIELDS = {
    TREND: ["statistic", "p", "z", "slope", "n_total", "n_groups"],
    MH: ["mh_statistic", "p", "odds_ratio", "ci_low", "ci_high", "n_strata", "n_total"],
    WOOLF: ["statistic", "df", "p", "n_strata", "n_total", "pooled_or"],
}
POS = ("days", "transpose", "rename", "reverse", "clock", "occupations")
EXTRA = {TREND: ("scores", "missing"), MH: ("confidence", "missing", "large"), WOOLF: ()}
REJECT = ("negative", "fraction", "near_integer", "infinite", "zero_table", "bad_axis", "absent_column",
          "no_marker", "bad_marker", "sentinel", "duplicate_position", "annotation_length", "label_width")
NEG = {TREND: ("score_length", "equal_scores", "excess", "one_group"),
       MH: ("bad_confidence", "no_information"), WOOLF: ("missing", "one_group")}
CASES = [(op, case) for op in COLUMNS for case in (*POS, *EXTRA[op], "info", *REJECT, *NEG[op])]
TOL = dict(form_rtol=7e-8, log_rtol=2e-10, atol=2e-12, probability_atol=0, counts_atol=0)


def _digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


@lru_cache(maxsize=40)
def _r(name, raw=b"", confidence=.95):
    executable = os.environ["OPERONSI_CLASSICAL_R"]
    call = subprocess.run([executable, "--vanilla", "--slave", "-f", str(SCRIPT), "--args", name, str(confidence)],
                          input=raw, capture_output=True, timeout=40, check=True)
    return call.stdout, dict(binary_sha256=_sha(Path(executable)), stdin_sha256=sha256(raw).hexdigest(),
                             stdout_sha256=sha256(call.stdout).hexdigest(), stderr=call.stderr.decode())


def _table(name, case):
    if case == "large":
        base = 65536
        values = [[base+k, base, base, base+k] for k in (4, 8)]
        return np.asarray(values, dtype=float), ["first", "second"], None, dict(kind="synthetic count control")
    if case == "occupations":
        raw, run = _r("occupationalStatus")
        assert run["stdout_sha256"] == OCCUPATIONS
        tab = np.fromstring(raw, dtype=int, sep=" ").reshape(8, 8)
        assert tab.sum() == 3498
        strata = np.column_stack([tab[:, :4].sum(axis=1), tab[:, 4:].sum(axis=1)])
        data = np.column_stack([strata[:, 0], strata.sum(axis=1)]) if name == TREND else strata.reshape(4, 4)
        source = dict(kind="additional public control", dataset="R datasets::occupationalStatus",
                      sha256=OCCUPATIONS, extraction=run, table=tab, encoding="row-major space-separated integers",
                      aggregation="First four versus last four destination columns. For stratified tables "
                                  "pair consecutive origin rows. Computational grouping only.")
        return data.astype(float), [str(i+1) for i in range(len(data))], None, source
    _, table, _, _, details = observations("huairou")
    assert set(table.wd) == set(WIND) and table.WSPM.notna().all()
    clock = case == "clock"
    first = table.wd.map(_labels(WIND)) // 8
    second = table.hour.astype(int) // 12 if clock else (table.WSPM >= 1.5).astype(int)
    freq = pd.crosstab(table.day, first*2 + second)
    assert freq.shape == (7, 4) and freq.sum(axis=1).eq(24).all()
    if name == TREND:
        events = freq[1] if clock else freq[1] + freq[3]
        data = np.column_stack([events, freq.sum(axis=1)]).astype(float)
    else:
        data = freq.to_numpy(dtype=float)
    grouping = dict(day="March 1 to March 7", first="wind index divided into two consecutive halves", wind_order=WIND,
                    second="hour >= 12" if clock else "WSPM >= 1.5", cells="2*first + second",
                    events=("cell 1" if clock else "cells 1 and 3") if name == TREND else None)
    src = dict(source=details["source"], key=details["key"], variant=case, grouping=grouping)
    return data, list(freq.index), src, None


def _inputs(name, case):
    data, ids, src, control = _table(name, case)
    params = {} if case == "days" else dict(output="结果")
    row, col = ("group" if name == TREND else "stratum"), "feature"
    names = COLUMNS[name]
    if case == "rename":
        params[row+"_dim"], params["feature_dim"] = "层", "字段"
        row, col = "层", "字段"
        names = ["格"+str(i) for i in range(len(names))]
        params.update(zip(OPTIONS[name], names, strict=True))
    if case == "reverse":
        ids, data = ids[::-1], data[::-1].copy()
        if name == TREND:
            params["group_scores"] = list(range(len(ids)))[::-1]
    if case == "scores":
        params["group_scores"] = [0, .5, 1, 1, 3, 7, 10]
    if case == "confidence":
        params["confidence"] = .8
    if case == "score_length":
        params["group_scores"] = [1, 2]
    if case == "equal_scores":
        params["group_scores"] = [1] * len(ids)
    if case == "bad_confidence":
        params["confidence"] = 1
    if case == "bad_axis":
        params["feature_dim"] = "absent"
    if case == "absent_column":
        params[OPTIONS[name][0]] = "absent"
    if case == "one_group":
        ids, data = ids[:1], data[:1]
    if case == "zero_table":
        data[:] = 0
    if case == "no_information":
        data[:, :2] = 0
    if case == "excess":
        data[1, 0] = data[1, 1] + 1
    if case in ("negative", "fraction", "near_integer", "infinite", "missing"):
        data[1, 0] = {"negative": -1, "fraction": 1.5, "near_integer": 1.999999,
                      "infinite": np.inf, "missing": np.nan}[case]
    info = dict(missing_code=None, representation="counts", groups=ids.copy(), cell_names=names.copy(),
                extra="unrelated")
    if case == "no_marker":
        del info["missing_code"]
    if case == "bad_marker":
        info["missing_code"] = "NA"
    if case == "sentinel":
        data[0, -1] = 999
        info["missing_code"] = 999
    labels = {row: dict(reversed(_labels(ids).items())), col: dict(reversed(_labels(names).items()))}
    if case == "duplicate_position":
        labels[row][ids[1]] = 0
    if case == "annotation_length":
        info["groups"].pop()
    if case == "label_width":
        labels[row].pop(ids[-1])
    values = data.copy()
    if case == "rename":
        values = values[:, ::-1]
        labels[col] = _labels(names[::-1])
        info["cell_names"].reverse()
    transposed = case == "transpose"
    form = Form(values.T if transposed else values, [col, row] if transposed else [row, col], labels, info,
                {row: ["groups"], col: ["cell_names"]})
    return form, params, data, names, src, control


def _exact_mh(x):
    numerators, variances, offsets = [], [], []
    for a, b, c, d in x.astype(int).tolist():
        n = a+b+c+d
        numerator = (a+b)*(c+d)*(a+c)*(b+d)
        numerators.append(numerator)
        variances.append(Fraction(numerator, n*n*(n-1)))
        offsets.append(a-Fraction((a+b)*(a+c), n))
    exact = sum(offsets)**2 / sum(variances)
    return dict(integer_variance_numerators=numerators, exceeds_int64=any(v > 2**63-1 for v in numerators),
                variance=str(sum(variances)), delta=str(sum(offsets)), statistic=float(exact))


def _expected(name, raw, params, cells):
    keep = np.isfinite(raw).all(axis=1)
    x = raw[keep]
    assert np.array_equal(x, x.astype(int))
    scores = params.get("group_scores", list(range(len(x))))
    matrix = np.column_stack([x, scores]) if name == TREND else x
    payload = "".join(" ".join(format(k, ".17g") for k in row)+"\n" for row in matrix).encode()
    confidence = params.get("confidence", .95)
    stdout, meta = _r(name, payload, confidence)
    lines = stdout.decode().splitlines()
    rv, stats, datasets = lines[0].split()
    values = np.array(list(map(float, lines[1].split())))
    names = FIELDS[name]
    main = values[:len(names)]
    log = dict(zip(names, main, strict=True))
    for key in ("n_groups", "n_total", "n_strata", "df"):
        if key in log and not (name == WOOLF and key == "n_total"):
            assert log[key].is_integer()
            log[key] = int(log[key])
    info = dict(missing_code=None)
    ref = dict(run=meta, versions=dict(R=rv, stats=stats, datasets=datasets), kept_rows=np.flatnonzero(keep))
    if name == TREND:
        ref.update(implementation="R stats::prop.trend.test and a weighted stats::lm slope", scores=scores)
    elif name == MH:
        from statsmodels.stats.contingency_tables import StratifiedTable

        comparison = StratifiedTable(x.reshape(-1, 2, 2).transpose(1, 2, 0))
        statsmodels = [comparison.test_null_odds(correction=False).statistic, comparison.oddsratio_pooled,
                       *comparison.oddsratio_pooled_confint(alpha=1-confidence)]
        exact = _exact_mh(x)
        np.testing.assert_allclose(main[[0, 2, 3, 4]], statsmodels, rtol=TOL["log_rtol"], atol=TOL["atol"])
        np.testing.assert_allclose(main[0], exact["statistic"], rtol=TOL["log_rtol"], atol=TOL["atol"])
        ref.update(implementation="R stats::mantelhaen.test, uncorrected, asymptotic; "
                                  "statsmodels StratifiedTable and exact rational score statistic",
                   statsmodels_statistic_or_interval=statsmodels, exact=exact)
        log.update(statistic=log["mh_statistic"], confidence=confidence)
    else:
        from statsmodels.stats.meta_analysis import combine_effects, effectsize_2proportions

        corrected = bool((x == 0).any())
        k = len(x)
        odds, weights = values[len(names):len(names)+k], values[len(names)+k:]
        a, b, c, d = (x + (0.5 if corrected else 0.)).T
        estimates, variances = effectsize_2proportions(a, a+b, c, c+d, statistic="odds-ratio")
        model = combine_effects(estimates, variances, method_re="chi2")
        np.testing.assert_allclose([model.q, np.exp(model.mean_effect_fe), *np.exp(estimates), *(1/variances)],
                                   [main[0], main[-1], *odds, *weights], rtol=TOL["log_rtol"], atol=TOL["atol"])
        alternative = np.array(list(map(float, lines[2].split())))
        ref.update(implementation="R stats::lm weighted intercept deviance, stats::pchisq and "
                                  "statsmodels combine_effects fixed-effect Q",
                   statsmodels=dict(q=model.q, pooled_log_or=model.mean_effect_fe, effects=estimates, variances=variances),
                   observed_total=int(x.sum()), adjusted_total=main[4],
                   half_cell_rule="Apply 0.5 to all cells when any is zero. Separately retain the always-add "
                                  "convention from the R stats::mantelhaen.test example, using direct upper tails.",
                   always_add_half=dict(zip(names, alternative[:len(names)], strict=True)))
        info.update(method=name, cells=cells, odds_ratios=odds, weights=weights, zero_correction=corrected)
        log.update(odds_ratios=odds)
    labels = dict(statistic=_labels(names), value={"value": 0})
    form = dict(dims=["statistic", "value"], labels=labels, info=info, axis_info={}, dtype="float32",
                data=main[:, None])
    return ref, _pack(dict(form=form, log=log))


def _compare(name, expected, observed):
    errors = []

    def visit(path, a, b):
        if isinstance(a, dict):
            assert a.keys() == b.keys(), path
            for k in a:
                visit((*path, k), a[k], b[k])
        elif isinstance(a, list):
            assert len(a) == len(b), path
            for i, value in enumerate(a):
                visit((*path, i), value, b[i])
        elif type(a) is float:
            assert type(b) is float and np.isfinite([a, b]).all()
            cell = path[:2] == ("form", "data")
            field = FIELDS[name][path[2]] if cell else path[-1]
            rtol = TOL["form_rtol" if cell else "log_rtol"]
            limit = (0 if field == "p" else TOL["atol"]) + rtol*abs(a)
            if field in ("n_groups", "n_strata", "n_total", "df", "confidence"):
                limit = 0.
            deviation = abs(a-b)
            errors.append(dict(path=path, field=field, expected=a, observed=b, limit=limit, deviation=deviation,
                               within=deviation <= limit))
        else:
            assert type(a) is type(b) and a == b, path

    visit((), expected, observed)
    return errors


def _check(proof):
    name, case, verdict = (proof[k] for k in ("operator", "case", "conclusion"))
    if verdict == "matched":
        assert not proof["negative"]
    elif verdict == "rejected":
        reasons = {
            "negative": "cases" if name == TREND else "negative", "fraction": "integers", "infinite": "finite",
            "bad_axis": "absent", "absent_column": "absent", "zero_table": "positive", "score_length": "length",
            "equal_scores": "variance", "excess": "cases", "one_group": "at least two", "bad_confidence": "confidence",
            "no_information": "variance", "no_marker": "missing_code", "bad_marker": "missing_code",
            "sentinel": "finite", "missing": "finite", "duplicate_position": "multiple labels",
            "annotation_length": "length", "label_width": "unlabeled",
        }
        assert proof["negative"] and reasons.get(case, "") in proof["observed"]["message"]
    else:
        assert verdict == "discrepancy"
        if case == "large":
            assert name == MH and proof["reference"]["exact"]["exceeds_int64"]
            assert {e["field"] for e in proof["errors"] if not e["within"]} == {"statistic", "mh_statistic", "p"}
            assert proof["observed"]["log"]["p"] < .05 < proof["expected"]["log"]["p"]
        elif case == "occupations":
            assert name == TREND
            error, = [e for e in proof["errors"] if not e["within"]]
            assert error["field"] == "p" and error["observed"] == 0 < error["expected"]
            assert proof["observed"]["log"]["p"] > 0
        elif case == "info":
            assert name == WOOLF and proof["conflicts"] == ["method reserved for rank"]
        else:
            accepted = (("near_integer", "zero_table", "fraction") if name == WOOLF else
                        ("near_integer", "infinite", "no_marker", "bad_marker", "sentinel",
                         "duplicate_position", "annotation_length", "label_width"))
            assert case in accepted and proof["issue"] == "source accepted " + case


@pytest.mark.skipif(not os.getenv("OPERONSI_CLASSICAL_R"), reason="Requires local R with stats and datasets")
@pytest.mark.parametrize("name,case", CASES)
def test_stratified_count_source(name, case, record_property):
    from jsonschema import Draft202012Validator

    step, proof = _source(name)
    step.name = name
    form, params, x, fields, src, control = _inputs(name, case)
    ctx = _Context(**deepcopy(params))
    folder = (SEED / proof["source"]).parent
    helpers = ["_ext_common"] + (["_stats20_common", "_observed_values"] if name == WOOLF else [])
    schema = json.loads((folder / step.parameters_file).read_bytes())
    errors = [e.message for e in Draft202012Validator(schema).iter_errors(params)]
    assert bool(errors) == (case == "bad_confidence")
    form_error = None
    try:
        form.validate()
    except ValidationError as exc:
        form_error = str(exc)
    assert bool(form_error) == (case in ("duplicate_position", "annotation_length", "label_width"))
    negative = case in (*REJECT, *NEG[name])
    proof.update(case=case, inputs=[_snap(form)], parameters=params, negative=negative,
                 provenance=src, additional_control=control, upstream_form_error=form_error, parameter_schema_errors=errors,
                 declaration=step.definition, definition_sha256=_digest(step.definition),
                 input_output_contract_sha256=_digest(step.definition["contracts"]), parameter_schema=schema,
                 helper_sha256={h: _sha(folder / (h+".py")) for h in helpers},
                 test_sha256=_sha(Path(__file__)), reference_sha256=_sha(SCRIPT),
                 versions=dict(python=python_version(), **{k: version(k) for k in
                               ("numpy", "pandas", "scipy", "statsmodels", "jsonschema")}),
                 tolerance=TOL, metric="Elementwise absolute and relative errors. Counts and labels exact. "
                                       "No absolute tolerance for probabilities.",
                 limitations="Source entry only. NaN as null. Complete rows for trend and MH, renumbered default "
                             "scores after omission. Woolf adjusted total separately from actual counts. "
                             "Numeric comparisons use archived fields. Current keyword probe separate. "
                             "No inferential claims about station records or aggregated categories. "
                             "No packaging or capsule validation.")
    if negative:
        proof.update(reference="Whole counts, finite values, informative table, parameter and structural checks "
                               "and docs/protocol/form-info.md", expected="controlled rejection without output")
    elif case == "info":
        proof.update(reference="docs/protocol/form-info.md", expected="null missing_code and no rank method")
    else:
        ref, expected = _expected(name, x, params, fields)
        proof.update(reference=ref, expected=expected)
    try:
        try:
            step.run(ctx, [form])
        except (StepError, ValidationError) as exc:
            assert negative and not ctx
            proof.update(conclusion="rejected", observed=dict(exception=type(exc).__name__, message=str(exc)))
        else:
            assert list(ctx) == [params.get("output", name)]
            out = ctx[params.get("output", name)]
            out.validate()
            observed = dict(form=_snap(out), log=_pack(step.export(ctx)))
            conflicts = []
            if "missing_code" not in out.info or observed["form"]["info"]["missing_code"] is not None:
                conflicts.append("null missing_code required")
            if "method" in out.info:
                conflicts.append("method reserved for rank")
            proof.update(observed=observed, conflicts=conflicts,
                         removed_annotations=[k for k in ("groups", "cell_names") if k not in out.info])
            if negative:
                proof.update(conclusion="discrepancy", issue="source accepted " + case)
            elif case == "info":
                proof.update(conclusion="discrepancy" if conflicts else "matched")
                if conflicts:
                    proof["issue"] = ", ".join(conflicts)
            else:
                errors = _compare(name, proof["expected"], observed)
                outside = [e for e in errors if not e["within"]]
                proof.update(errors=errors, deviation=max(e["deviation"] for e in errors),
                             conclusion="discrepancy" if outside else "matched")
                if outside:
                    proof["issue"] = "outside tolerance at " + str([e["path"] for e in outside])
        assert _snap(form) == proof["inputs"][0] and params == ctx.step_params and not ctx.metadata
    except (Exception, pytest.fail.Exception) as err:
        proof.update(conclusion="failure", issue=str(err)[:900])
        raise
    finally:
        record_property("source_stratified_counts", json.dumps(_pack(proof), sort_keys=True, ensure_ascii=False,
                                                               allow_nan=False))
    _check(proof)
    if os.getenv("OPERONSI_COUNTS_STRICT") == "1":
        assert proof["conclusion"] == ("rejected" if negative else "matched"), proof.get("issue")
