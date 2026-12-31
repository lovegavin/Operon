"""Independent controls for labeled probability tables under docs/protocol/operator.md."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
import json
from math import isfinite, nextafter
import os
from pathlib import Path
import subprocess

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_probability_library as library
from scripts.check_form_info import check_writes


CORRECTION = "correction"
STOREY = "storey_qvalue"
FISHER = "fisher_combined"
METHODS = {"bh": "fdr_bh", "by": "fdr_by", "bonferroni": "bonferroni", "holm": "holm"}
IDS = ["001", "1", "甲", "s,4", "b", "a", "last", "8"]
P = [0.5, 0.003, 1.0, 0.003, 0.0, 0.25, 0.015, 0.77]
CASES = {
    CORRECTION: [(m, c) for m in METHODS for c in
                 ("regular", "reversed", "transposed", "boundary", "missing", "singleton", "renamed", "tiny")]
                + [("bh", "tied_threshold")],
    STOREY: [(lam, c) for lam in (0.25, 0.5, 0.75) for c in
             ("regular", "reversed", "transposed", "all_tail", "multicolumn")] +
            [(None, "default"), (None, "singleton"), (0.0, "tiny"), (0.3, "regular")],
    FISHER: [(None, c) for c in ("regular", "transposed", "reversed", "three", "singleton",
                                "renamed", "ones", "tiny", "quoted")],
}
ATOL = {CORRECTION: 2e-15, STOREY: 2e-15, FISHER: 5e-13}
R_SCRIPT = Path(__file__).with_name("probability_reference.R")
CONTROL = R_SCRIPT.parent / "fixtures" / "probability_qvalue.json"


def fixture(name, setting, case):
    ids, p = IDS.copy(), P.copy()
    if case == "singleton":
        ids, p = ids[:1], p[:1]
    if case == "tied_threshold":
        ids, p = [f"id{i}" for i in range(43)], [0.05]*43
    if case == "boundary":
        p = [1.0]*len(p)
        p[2] = 0.125 / len(p)
    if case in ("all_tail", "ones"):
        p = [1.0]*len(p)
    if case == "tiny":
        p[0] = 1e-250
    if case == "missing":
        p[1] = None
    params = dict(sample_key="test_id", confirm_raw=True)
    if name == FISHER:
        ids2 = [1.0 if case == "ones" else (i+1)/9 for i in range(len(p))]
        columns = ["first", "score", "second"]
        if case == "quoted":
            columns[0] = "一,二"
        if case == "renamed":
            columns[2] = "概率"
        rows = [[v if v else 1e-9, 15, z] for v, z in zip(p, ids2, strict=True)]
        if case == "three":
            columns.append("third")
            for row in rows:
                row.append(1-row[2])
        requested = columns[2] + ', "' + columns[0] + '"' + (", third" if case == "three" else "")
        params = dict(sample_key="test_id", confirm_independent=True, columns=requested)
    elif name == CORRECTION or case == "multicolumn":
        columns = ["score", "概率" if case == "renamed" else "P"]
        rows = [[i-3, v] for i, v in enumerate(p)]
        params["column"] = columns[-1]
    else:
        columns, rows = ["pvalue"], [[v] for v in p]
    if name == CORRECTION:
        params.update(method=setting, alpha=0.125)
        if case == "missing":
            params["missing"] = "omit"
        if case in ("singleton", "tied_threshold"):
            del params["alpha"]
    elif name == STOREY and setting is not None:
        params["lambda"] = setting
    if case == "reversed":
        ids.reverse()
        rows.reverse()
    dims = ["sample", "feature"]
    if case == "transposed":
        dims.reverse()
        rows = [list(r) for r in zip(*rows, strict=True)]
    labels = {"sample": {str(i): i for i in reversed(range(len(ids)))},
              "feature": {k: i for i, k in reversed(list(enumerate(columns)))}}
    info = dict(missing_code=None, test_id=ids, batch=["AB"[i % 2] for i in range(len(ids))],
                units=["original"]*len(columns), unrelated="previous scope",
                encoders={"sample": {"batch": {"A": 1, "B": 2}}, "feature": {"units": {"original": 1}}})
    if len(columns) == 1:
        info["representation"] = "pvalue"
    form = dict(dims=dims, data=rows, labels=labels, info=info,
                axis_info={"sample": ["test_id", "batch"], "feature": ["units"]})
    return {"form": form}, params


def _order(form):
    rows = form["data"]
    if form["dims"][0] != "sample":
        rows = [list(r) for r in zip(*rows, strict=True)]
    names = form["labels"]["feature"]
    return rows, sorted(names, key=names.get)


def r_controls():
    requests = []
    for setting, case in CASES[STOREY]:
        inputs, params = fixture(STOREY, setting, case)
        rows, _ = _order(inputs["form"])
        requests.append([params.get("lambda", 0.5), *(row[-1] for row in rows)])
    requests.extend([[lam] + [0.01]*8 for lam in (0.25, 0.5, 0.75)])
    result = subprocess.run([os.environ["OPERONSI_QVALUE_R"], "--vanilla", "--slave", "-f", str(R_SCRIPT)],
                            input="".join(",".join(map(str, values))+"\n" for values in requests),
                            capture_output=True, check=True, text=True, timeout=60)
    first, *answers = result.stdout.splitlines()
    r, qvalue = first.split()
    records = []
    for req, answer in zip(requests, answers, strict=True):
        values = list(map(float, answer.split(","))) if answer != "no_positive_pi0" else None
        assert len(req) == len(values) if values else max(req[1:]) < req[0]
        records.append(dict(inputs=req, outputs=values))
    assert all(record["outputs"] is None for record in records[-3:])
    return dict(R=r, qvalue=qvalue, script=sha256(R_SCRIPT.read_bytes()).hexdigest(), records=records)


def _control(p, threshold, index):
    from scipy.stats import false_discovery_control

    table = json.loads(CONTROL.read_bytes())
    assert table["script"] == sha256(R_SCRIPT.read_bytes()).hexdigest()
    item = table["records"][index]
    assert item["inputs"] == [threshold, *p]
    pi0, *q = item["outputs"]
    tail = sum(v >= threshold for v in p)
    weight = min(Fraction(1), Fraction(tail, len(p)) / (1-Fraction(threshold)))
    check = false_discovery_control(p, method="bh").reshape(-1)*float(weight)
    assert abs(pi0-float(weight)) <= ATOL[STOREY]
    assert all(abs(x-y) <= ATOL[STOREY] for x, y in zip(q, check, strict=True))
    return pi0, q, tail, f"R {table['R']}, qvalue {table['qvalue']}, scipy {version('scipy')}"


def _reference(name, inputs, params, index):
    rows, labels = _order(inputs["form"])
    tests = len(rows)
    if name == FISHER:
        import csv
        from scipy.stats import combine_pvalues

        names = next(csv.reader([params["columns"]], skipinitialspace=True))
        selected = [[row[labels.index(k)] for k in names] for row in rows]
        result = [list(map(float, combine_pvalues(line, method="fisher"))) for line in selected]
        ref = dict(implementation="scipy.stats.combine_pvalues(method='fisher') per row on selected columns",
                   version=version("scipy"))
        summary = dict(columns=names, tests=tests, df=2*len(names))
        return result, ["chi2", "p"], summary, ["tests", "df"], ref
    column = params.get("column", labels[0])
    raw = [r[labels.index(column)] for r in rows]
    if name == STOREY:
        threshold = params.get("lambda", 0.5)
        pi0, q, tail, versions = _control(raw, threshold, index)
        summary = {"column": column, "tests": tests, "lambda": threshold, "tail": tail, "pi0": pi0}
        ref = dict(implementation="Bioconductor qvalue::qvalue(p, lambda, lfdr.out=FALSE) with a single lambda. "
                   "Replay pinned R outputs and independently compare scipy.stats.false_discovery_control "
                   "times the capped fixed-lambda tail estimate using fractions.Fraction.", version=versions)
        return [[v] for v in q], ["qvalue"], summary, ["tests", "tail"], ref
    from statsmodels.stats.multitest import multipletests

    alpha = params.get("alpha", 0.05)
    method = params["method"]
    selected = [v for v in raw if v is not None]
    adjusted = multipletests(selected, alpha=alpha, method=METHODS[method])[1].tolist()
    it = iter(adjusted)
    pairs = [[None, None] if x is None else [next(it)] for x in raw]
    for row in pairs:
        if row[0] is not None:
            row.append(int(row[0] < alpha))
    summary = dict(column=column, method=method, alpha=alpha, tests=len(selected), omitted=tests-len(selected),
                   significant=sum(v < alpha for v in adjusted))
    ref = dict(implementation="statsmodels.stats.multitest.multipletests, method=" + METHODS[method] +
               " on observed probabilities, then strict adjusted p < alpha", version=version("statsmodels"))
    return pairs, ["adjusted_p", "significant"], summary, ["tests", "omitted", "significant"], ref


def verify(name, inputs, params, outputs, index):
    reference, columns, summary, counts, ref = _reference(name, inputs, params, index)
    assert outputs.keys() == {"form", "summary"}
    observed, table = outputs["summary"], outputs["form"]
    assert observed.keys() == summary.keys()
    for k, value in summary.items():
        if k == "pi0":
            assert abs(value-observed[k]) <= ATOL[name]
        else:
            assert value == observed[k] and type(value) is type(observed[k])
    original = inputs["form"]
    rows, labels = _order(original)
    width = 0 if name == FISHER else len(labels)
    expected_fields = labels[:width] + columns
    axes = {k: v for k, v in original["axis_info"].items() if width or k == "sample"}
    info = {k: original["info"][k] for k in axes["sample"]}
    for k in axes.get("feature", []):
        info[k] = original["info"][k] + [None]*len(columns)
    encoders = {k: v for k, v in original["info"].get("encoders", {}).items() if k in axes and v}
    if encoders:
        info["encoders"] = encoders
    info.update(missing_code=None, representation="probability."+name)
    indexes = dict(sample=original["labels"]["sample"], feature={k: i for i, k in enumerate(expected_fields)})
    assert table == dict(dims=["sample", "feature"], data=table["data"], info=info, axis_info=axes, labels=indexes)
    check_writes(table, inherited=original["info"].keys() - {"representation", "missing_code"})
    wanted, actual, mask, exact = [], [], [], []
    for i, (a, b, row) in enumerate(zip(reference, table["data"], rows, strict=True)):
        assert b[:width] == row[:width]
        for j, (x, y) in enumerate(zip(a, b[width:], strict=True)):
            if x is None:
                assert y is None
                mask.append([i, j])
                continue
            if columns[j] == "significant":
                assert type(y) is int and y == x
                exact.append(len(wanted))
            else:
                assert type(y) is float and isfinite(y) and (x == 0) == (y == 0)
                assert abs(y-x) <= ATOL[name] and (not x or abs(y-x)/x <= 5e-13)
            wanted.append(x)
            actual.append(y)
    fields = counts + (["pi0"] if name == STOREY else [])
    left = [wanted, [summary[k] for k in fields]]
    right = [actual, [observed[k] for k in fields]]
    deviation = validation._difference(left, right)
    assert deviation <= ATOL[name]
    case = CASES[name][index][1]
    metadata = dict(source="Synthetic labeled test family, "+case, form=original, output_labels=indexes,
                    output_info=info, output_axis_info=axes, numeric_columns=columns, null_positions=mask,
                    summary_fields=fields, counts=counts, decisions=exact,
                    summary_context={k: v for k, v in summary.items() if k not in fields})
    return dict(input=metadata, parameters=params, expected=left, observed=right, metric="max_abs",
                tolerance=ATOL[name], deviation=deviation, conclusion="pass", reference=ref,
                scope="Compare new values in row order excluding null positions, then numeric summary fields. "
                      "Check retained data, labels, annotations, summary context, nulls, zeros, decisions and "
                      "counts exactly. Nonzero new values must also have relative error at most 5e-13.",
                limitations="Synthetic probabilities only. The test cannot establish calibration, independence "
                            "or the validity of a testing family. " + {
                    CORRECTION: "One family, strict threshold, omission applies only to missing selected values.",
                    STOREY: "One fixed lambda with a positive estimated null proportion. No smoothing or local FDR.",
                    FISHER: "Independent continuous tests with positive inputs and representable combined probability.",
                }[name])


def measurement(name, source, run):
    cases = []
    for i, (setting, case) in enumerate(CASES[name]):
        inputs, params = fixture(name, setting, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert before == (inputs, params)
        cases.append(verify(name, inputs, params, result, i))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    reasons = {}

    def reject(key, message, mutate):
        values, params = fixture(name, *CASES[name][0])
        f = values["form"]
        mutate(f, f["data"], f["info"], params)
        with pytest.raises(ValueError, match=message) as exc:
            run(values, params)
        reasons[key] = str(exc.value)

    j = int(name == CORRECTION)
    for key, x in (("negative", -0.1), ("above_one", 1.1), ("before_zero", nextafter(0., -1.)),
                   ("after_one", nextafter(1., 2.)), ("missing", None)):
        reject(key, "p-value", lambda f, d, i, p: d[1].__setitem__(j, x))
    confirm = "confirm_independent" if name == FISHER else "confirm_raw"
    reject("unconfirmed", "confirmation", lambda f, d, i, p: p.update({confirm: False}))
    reject("missing_confirmation", "parameters", lambda f, d, i, p: p.pop(confirm))
    reject("unknown_parameter", "parameters", lambda f, d, i, p: p.update(scale=12))
    reject("boolean", "finite", lambda f, d, i, p: d[0].__setitem__(j, True))
    reject("non_numeric", "finite", lambda f, d, i, p: d[0].__setitem__(j, "0.2"))
    reject("axes", "axes", lambda f, d, i, p: f.update(dims=["sample", "sample"]))
    reject("width", "rectangular", lambda f, d, i, p: d[0].append(1))
    reject("label_position", "positions", lambda f, d, i, p: f["labels"]["sample"].update({"0": 1}))
    reject("duplicate", "distinct", lambda f, d, i, p: i["test_id"].__setitem__(0, "1"))
    reject("blank_id", "distinct", lambda f, d, i, p: i["test_id"].__setitem__(0, " "))
    reject("encoded_id", "unencoded", lambda f, d, i, p: i["encoders"]["sample"].update(test_id={}))
    reject("encoded_p", "unencoded", lambda f, d, i, p: i["encoders"]["feature"].update(f["labels"]["feature"]))
    reject("wrong_id", "annotation", lambda f, d, i, p: p.update(sample_key="unknown"))
    reject("bad_annotation", "annotation", lambda f, d, i, p: i["units"].pop())
    reject("no_marker", "missing_code", lambda f, d, i, p: i.pop("missing_code"))
    reject("bad_marker", "missing_code", lambda f, d, i, p: i.update(missing_code=-9))
    reject("transformed", "Conflicting", lambda f, d, i, p: i.update(transform="rank"))
    reject("wrong_type", "Conflicting", lambda f, d, i, p: i.update(representation="counts"))
    reject("adjusted", "Conflicting", lambda f, d, i, p: i.update(representation="probability.correction"))

    def collide(f, d, i, p):
        field = {CORRECTION: "significant", STOREY: "qvalue", FISHER: "p"}[name]
        f["axis_info"]["sample"].append(field)
        i[field] = IDS.copy()

    reject("collision", "conflicts", collide)
    if name == FISHER:
        reject("zero", "p-value", lambda f, d, i, p: d[0].__setitem__(0, 0.0))
        reject("second_invalid", "p-value", lambda f, d, i, p: d[-1].__setitem__(2, 1.1))
        reject("underflow", "underflows", lambda f, d, i, p: d[0].__setitem__(slice(None), [1e-290, 1, 1e-190]))
        for key, text in (("one", "first"), ("twice", "first,first"), ("absent", "first,absent"),
                          ("malformed", '"one,two')):
            reject(key, "columns", lambda f, d, i, p: p.update(columns=text))
    else:
        def collide_encoder(f, d, i, p):
            target = "adjusted_p" if name == CORRECTION else "qvalue"
            f["axis_info"]["feature"] = [target]
            i[target] = i.pop("units")
            i["encoders"]["feature"] = {target: {"original": 1}}

        reject("encoder_collision", "conflicts", collide_encoder)
        reject("absent", "column", lambda f, d, i, p: p.update(column="absent"))
        reject("wrong_statistic", "representation", lambda f, d, i, p: i.update(representation="partial.pearson"))
        if name == STOREY:
            def tiny_tail(f, d, i, p):
                d[:] = [[nextafter(0., 1.)] for _ in range(7)] + [[1.0]]
                p["lambda"] = 0.25

            reject("underflow", "underflows", tiny_tail)
            for threshold in (-0.01, 1.0, True):
                reject("lambda_"+str(threshold), "lambda", lambda f, d, i, p: p.update({"lambda": threshold}))
            for threshold in (0.25, 0.5, 0.75):
                def empty_tail(f, d, i, p):
                    p["lambda"] = threshold
                    d[:] = [[0.01] for _ in d]
                reject("empty_tail_"+str(threshold), "positive null proportion", empty_tail)
        else:
            reject("unnamed_column", "column", lambda f, d, i, p: p.pop("column"))
            reject("alpha", "alpha", lambda f, d, i, p: p.update(alpha=0.0))
            reject("invalid_method", "Choose", lambda f, d, i, p: p.update(method="unadjusted"))
            reject("missing_rule", "Choose", lambda f, d, i, p: p.update(missing="keep"))

            def omit_all(f, d, i, p):
                p.update(missing="omit")
                for row in d:
                    row[1] = None

            reject("all_missing", "No observed", omit_all)
            reject("omit_still_rejects", "p-value", lambda f, d, i, p: (
                p.update(missing="omit"), d[1].__setitem__(1, -0.1)))
    return reasons


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_probability_evidence(name, tmp_path, record_property):
    stage, data = tmp_path / "stage", tmp_path / "data"
    stage.mkdir()
    data.mkdir()
    meta = operator_declaration(library.declaration(name, stage), library.LIBRARY)
    source = (stage / name / "operator.py").read_bytes()
    assert source == library.source(name)
    pair = meta, source.decode()
    interpreter.check_trusted({("operonsi-probability", "1.0.0", "probability." + name): pair})
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(tmp_path / "cache", meta, data)
    assert tuple(interpreter._verify_environment(env, meta, pair[1], 30)) == (3, 12, 16)

    def run(inputs, params):
        return interpreter._run(env, pair, inputs, params)

    check = measurement(name, source, run)
    stored = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert check["source_sha256"] == stored["source_sha256"]
    for old, new in zip(stored["cases"], check["cases"], strict=True):
        validation._case(new, meta)
        for field in ("input", "parameters", "scope", "limitations", "metric", "tolerance", "conclusion"):
            assert old[field] == new[field]
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        assert validation._difference(old["expected"], new["expected"]) <= ATOL[name]
        assert old["observed"] == new["observed"]
    relative = [max((abs(x-y)/abs(x) for a, b in zip(c["expected"], c["observed"], strict=True)
                     for x, y in zip(a, b, strict=True) if x), default=0.) for c in check["cases"]]
    assert max(relative) <= 5e-13
    record_property("probability", validation.canonical(dict(operator=name, measured=check, max_relative=relative,
                    rejected=invalid_inputs(name, run))).decode())


def test_storey_control_inputs(record_property):
    controls = json.loads(CONTROL.read_bytes())
    assert controls["script"] == sha256(R_SCRIPT.read_bytes()).hexdigest()
    assert controls["records"][-3:] == [dict(inputs=[lam]+[0.01]*8, outputs=None) for lam in (0.25, 0.5, 0.75)]
    live = bool(os.environ.get("OPERONSI_QVALUE_R"))
    if live:
        assert r_controls() == controls
    record_property("qvalue", json.dumps(dict(live_R=live, sha256=sha256(CONTROL.read_bytes()).hexdigest(),
                                             version=controls["qvalue"], sample_cases=len(controls["records"]))))
