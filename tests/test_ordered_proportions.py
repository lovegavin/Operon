"""Trend in proportions under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
import subprocess

import pytest

from operonsi.capsules import documentation, interpreter, validation
from scripts import build_ordered_proportions_library as lib
from scripts.verify_operator_assets import operators

TEST = "cochran_armitage"
FIELDS = ["statistic", "p", "z", "slope", "n_total", "n_groups"]
LIMITS = {TEST: 2e-10}
TAIL_RTOL = 1e-9
SAMPLE = [[2, 12], [5, 18], [6, 13], [14, 20]]


def table(rows, transpose=False, axes=("group", "feature"), columns=("cases", "total"), groups=None):
    a, b = axes
    ids = groups or [f"G{i+1}" for i in range(len(rows))]
    return dict(dims=list(axes[::-1] if transpose else axes),
                labels={a: {k: i for i, k in reversed(list(enumerate(ids)))},
                        b: {k: i for i, k in reversed(list(enumerate(columns)))}},
                data=[list(r) for r in zip(*rows, strict=True)] if transpose else deepcopy(rows),
                axis_info={a: ["panel"], b: ["caption"]},
                info={"missing_code": None, "panel": [i % 2 for i in range(len(rows))],
                      "encoders": {a: {"panel": {"east": 0, "west": 1}}}, "representation": "counts",
                      "caption": list(columns), "extra": "unrelated"})


def orient(f, params):
    a, b = params.get("group_dim", "group"), params.get("feature_dim", "feature")
    ids = sorted(f["labels"][a], key=f["labels"][a].get)
    cells = [params.get(k+"_column", k) for k in ("cases", "total")]
    rows = f["data"] if f["dims"][0] == a else zip(*f["data"], strict=True)
    scores = json.loads(params["group_scores"]) if "group_scores" in params else list(range(len(ids)))
    return [[r[f["labels"][b][k]] for k in cells] for r in rows], ids, cells, scores


def cases(name):
    x = SAMPLE
    yield "plain", table(x), {}
    yield "transpose", table(x, True), {}
    yield "small", table(x[:2]), {}
    yield "decreasing", table(x[::-1]), {}
    yield "reverse_score", table(x), dict(group_scores="[3,2,1,0]")
    yield "uneven", table(x), dict(group_scores="[-2, 1, 2.75, 33]")
    yield "ties", table(x), dict(group_scores="[0,0,1,1]")
    yield "permute", table(x[::-1]), dict(group_scores="[3,2,1,0]")
    yield "all_equal", table([[1, 2], [2, 4], [3, 6], [5, 10]]), {}
    yield "zero", table([[0, 3], [2, 7], [10, 10]]), {}
    yield "float", table([[float(k) for k in row] for row in x]), {}
    yield "large", table([[30119, 40002], [31000, 45001], [27788, 41550]]), {}
    yield "small_tail", table([[0, 500], [250, 500], [500, 500]]), {}
    yield "labels", table(x, True, ("sample", "var"), ("事件,1", "观测总数"), ["01", "1", " 二", "03"]), dict(
        group_dim="sample", feature_dim="var", cases_column="事件,1", total_column="观测总数")
    yield "columns", table([r[::-1] for r in x], columns=["total", "cases"]), {}
    yield "offset", table(x), dict(group_scores="[100,101,102,103]")
    yield "rare", table([[0, 301], [2, 362], [0, 418], [1, 390]]), {}
    yield "symmetric", table([[3, 8], [1, 7], [5, 7], [3, 8]]), dict(group_scores="[1,2,2,1]")
    yield "cancel", table([[3, 9], [4, 7], [3, 9]], True), {}
    yield "mixed", table(x, True), dict(group_scores="[-2.75,1e-1,0.1,3]")
    rng = random.Random(271849)
    for i in range(48):
        n = 3+i % 11
        rows = []
        for j in range(n):
            total = rng.randint(5, 90)
            rows.append([rng.randint(1, total-1), total])
        opts = {}
        if i % 3:
            scores = [rng.randint(-33, 37)/8 for _ in rows]
            opts["group_scores"] = json.dumps(scores)
        yield f"trial_{i}", table(rows, bool(i % 2)), opts


def negatives(name):
    f = table(SAMPLE)
    for label, value in [("negative", -1), ("fraction", 0.5), ("close", 1.0000001), ("null", None),
                         ("bool", True), ("text", "2"), ("huge", 2**53), ("above", 5)]:
        yield label, table([[value, 4], *SAMPLE]), {}
    for key, rows in [("one", SAMPLE[:1]), ("total", [[0, 0], *SAMPLE]), ("total_overflow", [[1, 2**53-1], *SAMPLE]),
                      ("no_events", [[0, 2], [0, 3]]), ("no_other", [[3, 3], [1, 1]]),
                      ("fraction_total", [[1, 2.1], *SAMPLE]), ("incomplete", [*SAMPLE, [1, None]])]:
        yield key, table(rows), {}
    yield "no_role", f, {"cases_column": ""}
    yield "missing_end", table([*SAMPLE, [None, 5]], True), {}
    yield "wrong_label_type", {**f, "labels": {**f["labels"], "group": ["a", "b", "c", "d"]}}, {}
    yield "wrong_info", {**f, "info": {**f["info"], "caption": ["x", ["y"]]}}, {}
    yield "wrong_encoder", {**f, "info": {**f["info"], "encoders": {"group": {"unknown": {"x": 0}}}}}, {}
    yield "absent", table([[3], [7]], columns=["cases"]), {}
    yield "extra", table([r+[2] for r in SAMPLE], columns=["cases", "total", "x"]), {}
    for k, change in [("empty", []), ("ragged", [*SAMPLE, [1]]), ("no_columns", [[]])]:
        yield k, {**f, "data": change}, {}
    for k, dims in [("same", ["group", "group"]), ("third", ["group", "feature", "x"]), ("short", ["feature"])]:
        yield k, {**f, "dims": dims}, {}
    for label, changes in [("absent_axis", {"group": ["gone"]}), ("overlap", {"group": ["panel", "panel"]}),
                           ("reserved", {"feature": ["representation"]}), ("unknown", {"site": []})]:
        yield label, {**f, "axis_info": changes}, {}
    for label, mapping in [("repeated", {"a": 0, "b": 0, "c": 1, "d": 2}),
                           ("blank", {"": 0, "b": 1, "c": 2, "d": 3}),
                           ("gap", {"a": 0, "b": 1, "c": 2, "d": 4}),
                           ("bool_index", {"a": False, "b": 1, "c": 2, "d": 3}), ("few", {"a": 0, "b": 1})]:
        yield label, {**f, "labels": {**f["labels"], "group": mapping}}, {}
    for key in ("missing_code", "representation"):
        yield "no_"+key, {**f, "info": {k: v for k, v in f["info"].items() if k != key}}, {}
    for label, change in [
        ("marker", dict(missing_code=0)), ("length", dict(panel=[0])),
        ("encoded", dict(encoders={"feature": {"cases": {"a": 0}}})),
        ("bad_encoder", dict(encoders={"group": {"panel": {"a": 0, "b": 0}}})),
        ("scaled", dict(representation="scaled")), ("transformed", dict(transform="rank")),
        ("stray", dict(normal_score=True)), ("percentile", dict(lower=0)), ("alphabet", dict(alphabet="ab")),
        ("ploidy", dict(ploidy=2)),
    ]:
        yield label, {**f, "info": {**f["info"], **change}}, {}
    for label, opts in [("duplicate", dict(cases_column="total")), ("no_cases", dict(cases_column="x")),
                        ("blank_role", dict(total_column=" ")), ("same_axis", dict(group_dim="feature")),
                        ("wrong_axis", dict(group_dim="sample")), ("unexpected", dict(output="other"))]:
        yield label, f, opts
    for i, raw in enumerate(("", "[]", "[1]", "[0,0,0,0]", "[0,1,2,3,4]", "[0,null,1,2]", "[true,2,3,4]",
                             '["5",3,0,6]', "{}", "4", "[0,1,2,1e999]", "[0,1,2,1e-999]", "[[0],1,2,3]",
                             "[0,1,2,1e-999999999999999999999]", "[0,1e-320,2e-320,3e-320]",
                             "[0,1,2,NaN]", "[0,1,2,Infinity]", "[0,1,2,3,]", [0, 1, 2, 3])):
        yield f"bad_scores_{i}", f, dict(group_scores=raw)


def target(f, opts, values):
    rows, ids, cells, scores = orient(f, opts)
    assert len(values) == 6 and values[-2:] == [sum(x[1] for x in rows), len(ids)]
    assert values[0] >= 0 and 0 <= values[1] <= 1
    assert math.isclose(values[2]**2, values[0], rel_tol=1e-12, abs_tol=1e-24)
    log = dict(method=TEST, groups=ids, columns=cells, scores=scores, statistics=dict(zip(FIELDS, values, strict=True)))
    return dict(form=dict(labels={"statistic": {k: i for i, k in enumerate(FIELDS)}, "value": {"value": 0}},
                          dims=["statistic", "value"], data=[[x] for x in values], info={"missing_code": None},
                          axis_info={}), summary=log)


def numbers(name, result):
    return [r[0] for r in result["form"]["data"]]


def compare(name, actual, expected, f, opts):
    left, right = numbers(name, actual), numbers(name, expected)
    assert actual == target(f, opts, left)
    assert expected == target(f, opts, right)
    assert validation._difference(left, right) <= LIMITS[name], (left, right)
    assert math.isclose(left[1], right[1], abs_tol=0, rel_tol=TAIL_RTOL), (left, right)


def independent(name, f, opts):
    import numpy as np
    from scipy.stats import norm

    rows, _, _, raw = orient(f, opts)
    x, n = np.asarray(rows, dtype=float).T
    scores = np.asarray(raw, dtype=float)
    centered = scores - np.average(scores, weights=n)
    variance = np.dot(n, centered**2)
    p = x.sum()/n.sum()
    z = np.dot(x-n*p, centered)/np.sqrt(p*(1-p)*variance)
    design = np.column_stack([np.ones(len(rows)), centered])
    beta = np.linalg.lstsq(design*np.sqrt(n)[:, None], x/np.sqrt(n), rcond=None)[0][1]
    data = [float(z*z), float(2*norm.sf(abs(z))), float(z), float(beta), int(n.sum()), len(rows)]
    return target(f, opts, data)


def field_cases():
    from field_observations import observations

    _, frame, _, _, _ = observations("huairou")
    assert not frame.WSPM.isna().any()
    source = frame.assign(hit=frame.WSPM >= 1.5).groupby("day", sort=True).hit.agg(["sum", "size"])
    assert source["size"].tolist() == [24]*7
    form = table(source.values.tolist(), groups=[str(day) for day in source.index])
    yield "source_huairou", form, {}
    yield "source_huairou_scores", form, {"group_scores": "[0,0.5,1,1,3,7,10]"}


def direct(program, data):
    script = Path(__file__).with_name("ordered_proportions_reference.R")

    def call(args, text):
        proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script), "--args", *args],
                              input=text, capture_output=True, text=True, timeout=120)
        assert not proc.returncode and not proc.stderr, proc.stderr
        return proc.stdout.splitlines()

    panels = {}
    for line in call(["data"], ""):
        panel, group, *counts = line.split("\t")
        panels.setdefault(panel, {})[group] = list(map(int, counts))
    assert {k: len(v) for k, v in panels.items()} == dict(status=8, admissions=6, admissions_m=6, admissions_f=6, titanic=4)
    inputs = data[TEST]
    for key, f, opts in field_cases():
        inputs[key] = (f, opts)
    for label, rows in panels.items():
        inputs["source_"+label] = (table(list(rows.values()), groups=list(rows)), {})
    lines = []
    for key, (f, opts) in inputs.items():
        rows, _, _, scores = orient(f, opts)
        lines.append("\t".join([key, *[str(x) for r, s in zip(rows, scores, strict=True) for x in (*r, s)]]))
    output = call([], "\n".join(lines)+"\n")
    version = output.pop(0).split("\t")
    results = {TEST: {}}
    warnings = {}
    for line in output:
        key, *values = line.split("\t")
        if key == "warning":
            case, message = values
            assert case in inputs and message.endswith(" | ANOVA F-tests on an essentially perfect fit are unreliable")
            warnings.setdefault(case, []).append(message)
            continue
        assert key not in results[TEST]
        results[TEST][key] = target(*inputs[key], list(map(float, values)))
    assert results[TEST].keys() == inputs.keys()
    return version, results, warnings


def implementation(name):
    ns = {}
    exec(compile(lib.source(name), name, "exec"), ns)
    return ns["run"]


def test_independent_cases_and_invalid_inputs():
    pytest.importorskip("scipy")
    run = implementation(TEST)
    for k, f, opts in (*cases(TEST), *field_cases()):
        before = deepcopy([f, opts])
        interpreter._validate_form(f)
        result = run({"form": f}, opts)
        assert [f, opts] == before
        interpreter._validate_form(result["form"])
        compare(TEST, result, independent(TEST, f, opts), f, opts)
    for key, bad, opts in negatives(TEST):
        with pytest.raises(ValueError):
            run({"form": bad}, opts)


def test_reordering_scores_and_exact_centering():
    run = implementation(TEST)
    values = {k: numbers(TEST, run({"form": f}, opts)) for k, f, opts in cases(TEST)}
    expected = values["plain"]
    for k in ("permute", "transpose", "columns", "labels", "offset", "float"):
        assert values[k] == expected
    assert values["decreasing"] == values["reverse_score"]
    assert values["reverse_score"][:2] == expected[:2]
    assert values["reverse_score"][2:4] == [-x for x in expected[2:4]]
    assert values["all_equal"][:4] == values["cancel"][:4] == [0, 1, 0, 0]
    large = json.dumps([2**100+i for i in range(len(SAMPLE))])
    assert numbers(TEST, run({"form": table(SAMPLE)}, dict(group_scores=large))) == expected
    assert numbers(TEST, run({"form": table(SAMPLE)}, dict(group_scores="[-0e3,1.0,2e0,3]"))) == expected


@pytest.mark.skipif(not os.getenv("OPERONSI_TREND_R"), reason="Requires R stats")
def test_direct_r():
    data = {TEST: {k: (f, opts) for k, f, opts in cases(TEST)}}
    versions, records, warnings = direct(os.environ["OPERONSI_TREND_R"], data)
    assert versions == ["4.3.3"]*3
    assert set(warnings) == {"small", "all_equal", "small_tail"}
    assert all(len(notes) == 1 and notes[0].startswith("anova.lm(") for notes in warnings.values())
    for key in warnings:
        f, opts = data[TEST][key]
        compare(TEST, records[TEST][key], independent(TEST, f, opts), f, opts)
    run = implementation(TEST)
    for k, (f, opts) in data[TEST].items():
        compare(TEST, run({"form": f}, opts), records[TEST][k], f, opts)


def conditional_check(f, opts, result):
    import numpy as np
    from scipy.stats import norm
    from statsmodels.stats.contingency_tables import Table

    rows, _, _, raw = orient(f, opts)
    x, n = np.asarray(rows, dtype=float).T
    table_fit = Table(np.column_stack((n-x, x)), shift_zeros=False)
    ref = table_fit.test_ordinal_association(row_scores=np.asarray(raw, dtype=float))
    # The fixed-margin variance has a finite population factor N/(N-1).
    corrected = float(ref.zscore) * math.sqrt(n.sum()/(n.sum()-1))
    pooled_p = float(2*norm.sf(abs(corrected)))
    v = numbers(TEST, result)
    assert math.isclose(v[2], corrected, rel_tol=0, abs_tol=LIMITS[TEST])
    assert math.isclose(v[1], pooled_p, rel_tol=TAIL_RTOL, abs_tol=0)
    return dict(fixed_z=float(ref.zscore), fixed_p=float(ref.pvalue), pooled_z=corrected, pooled_p=pooled_p)


def test_fixed_margins_against_pooled_variance():
    pytest.importorskip("statsmodels")
    run = implementation(TEST)
    for key, form, opts in (*cases(TEST), *field_cases()):
        result = run({"form": form}, opts)
        ref = conditional_check(form, opts, result)
        if key == "small":
            assert ref["fixed_p"] > ref["pooled_p"]


def test_wheel_integrity_and_reproducibility(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path / "other").read_bytes()
    seen = set()
    for meta, files in operators(wheel):
        name = meta["operator_id"].split(".")[-1]
        assert name not in seen
        seen.add(name)
        assert meta == lib.metadata(name) and files["operator.py"] == lib.source(name)
        assert sha256(files["validation.json"]).hexdigest() == lib.MEASUREMENTS[name]
        identity = meta["library_id"], meta["library_version"], meta["operator_id"]
        validation.check_files(identity, (meta, files["operator.py"].decode()), files)
        documentation.check(identity, meta, files["operator.md"].decode(), {})
        pending = {k: (f, p) for k, f, p in cases(name)}
        assert len(pending) == 68
        run = implementation(name)
        for comparison in json.loads(files["validation.json"])["cases"]:
            source = comparison["input"]
            f, opts = pending.pop(source["key"])
            assert f == source["form"] and opts == comparison["parameters"]
            out = run({"form": f}, opts)
            assert out == source["observed_outputs"]
            compare(name, out, source["reference_outputs"], f, opts)
            assert comparison["tolerance"] == LIMITS[name] and comparison["conclusion"] == "pass"
            assert source["tail_relative_limit"] == TAIL_RTOL
            assert bool(source["reference_warnings"]) == (source["key"] in {"small", "all_equal", "small_tail"})
            assert comparison["expected"] == numbers(name, source["reference_outputs"])
            assert comparison["observed"] == numbers(name, out)
        assert not pending
    assert seen == lib.METHODS.keys()
