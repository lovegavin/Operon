"""Goldfeld-Quandt Form checks under docs/protocol/operator.md and form-info.md."""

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
from scripts import build_variance_stability_library as lib
from scripts.verify_operator_assets import operators


TEST = "goldfeld_quandt"
FIELDS = ["statistic", "df1", "df2", "p", "n", "segment1_n", "segment2_n"]
LIMITS = {TEST: 2e-9}
TAIL_RTOL = 1e-9
DEFAULT = dict(response="y", regressor="x")
SAMPLE = [[x, y] for x, y in enumerate((4, 1, 0, 1, 4, 6, 2, 7, 9, 14, 13, 19))]


def table(rows, transpose=False, axes=("sample", "variable"), columns=("x", "y"), ids=None):
    a, b = axes
    ids = ids or [f"S{i+1}" for i in range(len(rows))]
    return dict(dims=list(axes[::-1] if transpose else axes),
                labels={a: {k: i for i, k in reversed(list(enumerate(ids)))},
                        b: {k: i for i, k in reversed(list(enumerate(columns)))}},
                data=[list(row) for row in zip(*rows, strict=True)] if transpose else deepcopy(rows),
                axis_info={a: ["panel"], b: ["caption"]},
                info={"missing_code": None, "panel": [i % 2 for i in range(len(rows))],
                      "encoders": {a: {"panel": {"east": 0, "west": 1}}},
                      "caption": list(columns), "extra": "unrelated"})


def orient(form, opts):
    a, b = opts.get("sample_dim", "sample"), opts.get("variable_dim", "variable")
    ids = sorted(form["labels"][a], key=form["labels"][a].get)
    order = opts.get("order_by", opts["regressor"])
    names = [opts["regressor"], opts["response"], order]
    data = form["data"] if form["dims"][0] == a else zip(*form["data"], strict=True)
    return [[row[form["labels"][b][k]] for k in names] for row in data], ids, order


def cases(name):
    assert name == TEST
    rows = SAMPLE
    yield "plain", table(rows), DEFAULT.copy()
    yield "transpose", table(rows, True), DEFAULT.copy()
    yield "reverse", table(rows[::-1]), DEFAULT.copy()
    yield "permute", table(rows[::2]+rows[1::2]), DEFAULT.copy()
    yield "columns", table([r[::-1] for r in rows], columns=("y", "x")), DEFAULT.copy()
    yield "custom", table(rows, True, ("记录", "量"), ("东,西", "北"), ["条"+str(i) for i in range(12)]), dict(
        sample_dim="记录", variable_dim="量", regressor="东,西", response="北")
    yield "tied", table([[i//2, y] for i, y in rows]), DEFAULT.copy()
    yield "ordered", table([[x, y, x % 3] for x, y in rows], columns=["x", "y", "z"]), dict(DEFAULT, order_by="z")
    yield "extra", table([[x, y, None] for x, y in rows], columns=["x", "y", "z"]), DEFAULT.copy()
    yield "scaled", table([[x/32, 3*y+100] for x, y in rows]), DEFAULT.copy()
    yield "minimal", table(rows[:6]), DEFAULT.copy()
    yield "equal", table([[x, [1, -2, 1, 0][x % 4]] for x in range(8)]), dict(DEFAULT, alternative="two-sided")
    yield "omit_x", table([[None if x == 3 else x, y] for x, y in rows]), DEFAULT.copy()
    yield "omit_y", table([[x, None if x == 6 else y] for x, y in rows]), DEFAULT.copy()
    yield "omit_order", table([[x, y, None if x % 5 == 0 else -x] for x, y in rows], True,
                              columns=["x", "y", "z"]), dict(DEFAULT, order_by="z")
    for alt in ("greater", "less", "two-sided"):
        yield "odd_"+alt, table(rows[:9]), dict(DEFAULT, alternative=alt)
        yield "drop_"+alt, table(rows), dict(DEFAULT, alternative=alt, fraction=0.25)
        yield "large_"+alt, table(rows, True), dict(DEFAULT, alternative=alt, fraction=0.499)
    yield "order_reverse", table([[x, y, -x] for x, y in rows], True, columns=["x", "y", "z"]), dict(
        DEFAULT, order_by="z", alternative="less", fraction=0.25)
    yield "trim_edge", table(rows), dict(DEFAULT, fraction=0.166)
    yield "trim_before", table(rows), dict(DEFAULT, fraction=0.1649)
    yield "tie_after_missing", table([[x, y, x % 3 if x != 2 else None] for x, y in rows],
                                     columns=["x", "y", "z"]), dict(DEFAULT, order_by="z", alternative="two-sided")
    rng = random.Random(730029)
    for i in range(48):
        n = 14+i % 27
        data = []
        for j in range(n):
            x = (j-n//2)/4
            y = 2.5*x + (1 if j < n//2 else 1+i % 5)*rng.randint(-70, 69)/16
            data.append([x, y, rng.randrange(n//2)])
        rng.shuffle(data)
        opt = dict(DEFAULT, fraction=[0., 0.125, 0.21, 0.3, 0.375, 0.495][i % 6],
                   alternative=["less", "greater", "two-sided"][i//4 % 3])
        if i % 2:
            opt["order_by"] = "z"
        if i % 4 == 0:
            data[3][1] = None
        yield f"grid_{i}", table(data, i % 3 == 0, columns=["x", "y", "z"]), opt


def negatives(name):
    assert name == TEST
    for field, values in (
        ("fraction", (0.5, -0.5, 1, 1.1, 0.501, None, "0.5", False)),
        ("alternative", ("", "two.sided", "increasing", "Greater", 1, None, [], True)),
        ("response", ("", " ", "x", 1, "Z")), ("regressor", ("", "y", None, "W")),
        ("order_by", ("U", [], "")), ("sample_dim", ("variable", "", "obs")),
        ("variable_dim", ("sample", None, "other")), ("sort", (True,)),
    ):
        for i, value in enumerate(values):
            yield field+"_"+str(i), table(SAMPLE), dict(DEFAULT, **{field: value})
    for key in DEFAULT:
        yield "no_"+key, table(SAMPLE), {k: v for k, v in DEFAULT.items() if k != key}
    for key, rows in [
        ("short", SAMPLE[:5]), ("missing", [[None, 1]]*12), ("missing_y", [[i, None] for i in range(12)]),
        ("bool", [[False, 0]]+SAMPLE[1:]), ("mixed", [[1, "2"]]+SAMPLE[1:]),
        ("huge", [[2**53, 0]]+SAMPLE[1:]), ("flat", [[1, i] for i in range(12)]),
        ("first_flat", [[0 if i < 6 else i, y] for i, y in SAMPLE]),
        ("last_flat", [[i if i < 6 else 6, y] for i, y in SAMPLE]),
        ("fit", [[i, i*3] for i in range(12)]), ("flat_y", [[i, 5] for i in range(12)]),
        ("first_fit", [[i, i*3 if i < 6 else y] for i, y in SAMPLE]),
        ("overflow", [[x, y*1e200 if x >= 6 else y] for x, y in SAMPLE]),
        ("underflow", [[x, y*1e200 if x < 6 else y] for x, y in SAMPLE]),
        ("empty", []), ("ragged", [*SAMPLE[:-1], [0]]),
    ]:
        yield key, table(rows), DEFAULT.copy()
    yield "short_after_trim", table(SAMPLE[:8]), dict(DEFAULT, fraction=0.49)
    yield "no_order", table([r+[None] for r in SAMPLE], columns=["x", "y", "z"]), dict(DEFAULT, order_by="z")
    yield "short_after_omission", table([[x, None if x > 4 else y] for x, y in SAMPLE]), DEFAULT.copy()
    yield "short_after_order", table([[x, y, None if x > 4 else x] for x, y in SAMPLE],
                                     columns=["x", "y", "z"]), dict(DEFAULT, order_by="z")
    for key, path, value in [
        ("encoders", ["info", "encoders"], []), ("alphabet", ["info", "alphabet"], "A"),
        ("ploidy", ["info", "ploidy"], 2), ("rank_flag", ["info", "normal_score"], True),
        ("missing_code", ["info", "missing_code"], -1), ("no_marker", ["info"], {}),
        ("representation", ["info", "representation"], "counts"), ("transformed", ["info", "transform"], "scaled"),
        ("method", ["info", "method"], "average"), ("bad_dims", ["dims"], ["sample", "sample"]),
        ("missing_axis", ["labels"], {}), ("duplicate", ["labels", "sample", "S2"], 0),
        ("position", ["labels", "variable", "x"], False), ("missing_label", ["labels", "variable"], {"x": 0}),
        ("extra_axis", ["axis_info", "third"], []), ("short_axis", ["info", "caption"], ["one"]),
        ("overlap", ["axis_info", "variable"], ["panel"]), ("illegal", ["axis_info", "sample"], ["missing_code"]),
        ("bad_metadata", ["info", "panel"], [[1]]*12), ("codec", ["info", "encoders"], {"variable": {"x": {}}}),
        ("bad_codes", ["info", "encoders", "sample", "panel"], {"a": 1, "b": 1}),
        ("extra_top", ["unexpected"], 0), ("no_data", ["data"], None),
    ]:
        f = table(SAMPLE)
        dest = f
        for part in path[:-1]:
            dest = dest[part]
        dest[path[-1]] = value
        yield key, f, DEFAULT.copy()


def target(form, opts, values, positions):
    rows, ids, order = orient(form, opts)
    kept = [i for i, row in enumerate(rows) if None not in row]
    omitted = [ids[i] for i, row in enumerate(rows) if None in row]
    assert positions == sorted(kept, key=lambda i: rows[i][2])
    ordered = [ids[i] for i in positions]
    statistic, df1, df2, p, n, left, right = values
    assert n == len(ordered) and left+right <= n and (df1, df2) == (right-2, left-2)
    assert statistic >= 0 and 0 <= p <= 1 and min(left, right) >= 3
    fraction = opts.get("fraction", 0.)
    assert left == math.floor((0.5-fraction/2)*n)
    assert n-right+1 == math.ceil((0.5+fraction/2)*n + 0.01)
    log = dict(method=TEST, first_ids=ordered[:left], second_ids=ordered[-right:], middle_ids=ordered[left:n-right],
               omitted_ids=omitted, order_by=order, response=opts["response"], regressor=opts["regressor"],
               fraction=fraction, alternative=opts.get("alternative", "greater"),
               statistics=dict(zip(FIELDS, values, strict=True)))
    return dict(form=dict(labels={"statistic": dict(zip(FIELDS, range(7), strict=True)), "value": {"value": 0}},
                          dims=["statistic", "value"], data=[[x] for x in values], info={"missing_code": None},
                          axis_info={}), summary=log)


def numbers(name, result):
    return [r[0] for r in result["form"]["data"]]


def compare(name, actual, expected, f, opts):
    left, right = numbers(name, actual), numbers(name, expected)
    rows = orient(f, opts)[0]
    idx = sorted([i for i, row in enumerate(rows) if None not in row], key=lambda i: rows[i][2])
    assert actual == target(f, opts, left, idx)
    assert expected == target(f, opts, right, idx)
    assert validation._difference(left, right) <= LIMITS[name], (left, right)
    assert math.isclose(left[3], right[3], abs_tol=0, rel_tol=TAIL_RTOL), (left, right)


def independent(name, f, opts, raw=None):
    import numpy as np
    from scipy.stats import f as fisher
    from statsmodels.regression.linear_model import OLS
    from statsmodels.stats.diagnostic import het_goldfeldquandt

    rows, ids, _ = orient(f, opts)
    data = np.asarray(rows, dtype=float)
    valid = np.flatnonzero(np.isfinite(data).all(axis=1))
    order = valid[np.argsort(data[valid, 2], kind="stable")]
    x, y, z = data[order].T
    n = len(x)
    fraction = opts.get("fraction", 0.)
    alt = opts.get("alternative", "greater")
    a = int(np.floor((0.5-fraction/2)*n))
    b = int(np.ceil((0.5+fraction/2)*n + 0.01))-1
    design = np.column_stack([np.ones(n), x])
    left, right = OLS(y[:a], design[:a]).fit(), OLS(y[b:], design[b:]).fit()
    d1, d2 = int(right.df_resid), int(left.df_resid)
    stat = float(right.mse_resid / left.mse_resid)
    low, high = float(fisher.cdf(stat, d1, d2)), float(fisher.sf(stat, d1, d2))
    prob = {"less": low, "greater": high, "two-sided": min(1., 2*min(low, high))}[alt]
    arg = {"greater": "increasing", "less": "decreasing", "two-sided": "two-sided"}[alt]
    gq, p, mode = het_goldfeldquandt(y, design, split=a, drop=b-a, alternative=arg, result_object=False)
    assert math.isclose(stat, gq, rel_tol=1e-13) and 0 <= p <= 1
    if alt == "two-sided" or d1 == d2:
        assert math.isclose(p, prob, rel_tol=TAIL_RTOL)
    else:
        reversed_p = fisher.sf(stat, d2, d1) if alt == "greater" else fisher.cdf(stat, d2, d1)
        assert math.isclose(p, reversed_p, rel_tol=TAIL_RTOL) or math.isclose(p, prob, rel_tol=TAIL_RTOL)
    if raw is not None:
        raw.update(statistic=float(gq), p=float(p), df=[d1, d2], mode=mode, split=a, drop=b-a,
                   ordered_ids=[ids[i] for i in order], matched_p=prob)
    return target(f, opts, [stat, d1, d2, prob, n, a, n-b], order.tolist())


def direct(program, data):
    script = Path(__file__).with_name("variance_stability_reference.R")

    def call(args, text):
        proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script), "--args", *args],
                              input=text, capture_output=True, text=True, timeout=120)
        assert not proc.returncode and not proc.stderr, proc.stderr
        return proc.stdout.splitlines()

    panels = {}
    for line in call(["data"], ""):
        key, i, x, y = line.split("\t")
        rows = panels.setdefault(key, [])
        assert int(i) == len(rows)+1
        rows.append([float(x), float(y)])
    assert {k: len(v) for k, v in panels.items()} == dict(
        cars=50, women=15, trees=31, faithful=272, mtcars=32, pressure=19, stackloss=21)
    inputs = data[TEST]
    for label, rows in panels.items():
        inputs["source_"+label] = (table(rows), DEFAULT.copy())
    lines = []
    for key, (f, opts) in inputs.items():
        rows, _, _ = orient(f, opts)
        line = [key, str(opts.get("fraction", 0.)), opts.get("alternative", "greater")]
        lines.append("\t".join(line+[json.dumps(item) for row in rows for item in row]))
    output = call([], "\n".join(lines)+"\n")
    version = output.pop(0).split("\t")
    results = {TEST: {}}
    for line in output:
        key, *parts = line.split("\t")
        values = [float(v) if i in (0, 3) else int(v) for i, v in enumerate(parts[:7])]
        positions = [int(i)-1 for i in parts[7:]]
        assert key not in results[TEST]
        results[TEST][key] = target(*inputs[key], values, positions)
    assert results[TEST].keys() == inputs.keys()
    return version, results


def implementation(name):
    ns = {}
    exec(compile(lib.source(name), name, "exec"), ns)
    return ns["run"]


def test_segment_order_and_inputs():
    run = implementation(TEST)
    outputs = {k: run({"form": f}, opts) for k, f, opts in cases(TEST)}
    values = {k: numbers(TEST, result) for k, result in outputs.items()}
    for key in ("transpose", "columns", "custom", "extra", "reverse", "permute", "scaled"):
        assert values[key] == values["plain"]
    assert values["odd_greater"][-2:] == [4, 5]
    assert values["odd_greater"][1:3] == [3, 2]
    assert values["odd_greater"][3] == pytest.approx(0.27042409481584306, rel=1e-13)
    assert values["odd_less"][3]+values["odd_greater"][3] == 1
    assert values["odd_two-sided"][3] == 2*values["odd_greater"][3]
    assert outputs["omit_order"]["summary"]["omitted_ids"] == ["S1", "S6", "S11"]
    assert outputs["drop_greater"]["summary"]["middle_ids"] == ["S5", "S6", "S7"]
    exact = table([[x, y if x < 6 else x] for x, y in SAMPLE])
    for alt, p in (("greater", 1), ("less", 0), ("two-sided", 0)):
        outcome = run({"form": exact}, dict(DEFAULT, alternative=alt))
        assert numbers(TEST, outcome)[:4] == [0, 4, 4, p]
    for _, bad, opts in negatives(TEST):
        with pytest.raises(ValueError):
            run({"form": bad}, opts)


def test_small_two_sided_probabilities_against_exact_f44():
    from fractions import Fraction

    run = implementation(TEST)
    # With four residual degrees on each side, the smaller tail equals 3*z**2 - 2*z**3.
    base = Fraction(0)
    for start in (0, 6):
        segment = SAMPLE[start:start+6]
        xbar, ybar = (Fraction(sum(col), 6) for col in zip(*segment, strict=True))
        slope = sum((x-xbar)*(y-ybar) for x, y in segment)/sum((x-xbar)**2 for x, _ in segment)
        rss = sum((y-ybar-slope*(x-xbar))**2 for x, y in segment)
        base = rss/base if base else rss
    for exponent in (252, 259, 264, 267, 268, 269, 270, 280):
        for side in (0, 1):
            for factor in (1, 0.875, 0.75):
                scale = Fraction(factor)*2**exponent
                ratio = base * (scale**2 if side else scale**-2)
                z = min(1, ratio)/(1+ratio)
                expected = float(2*z*z*(3-2*z))
                rows = [[x, float(scale*y) if x//6 == side else y] for x, y in SAMPLE]
                out = run({"form": table(rows)}, dict(DEFAULT, alternative="two-sided"))
                assert numbers(TEST, out)[3] == expected


def test_ols_and_upper_tails():
    pytest.importorskip("statsmodels")
    run = implementation(TEST)
    for key, f, opts in cases(TEST):
        before = deepcopy([f, opts])
        interpreter._validate_form(f)
        result = run({"form": f}, opts)
        assert [f, opts] == before
        interpreter._validate_form(result["form"])
        compare(TEST, result, independent(TEST, f, opts), f, opts)


@pytest.mark.skipif(not os.getenv("OPERONSI_GQ_R"), reason="Requires R with lmtest")
def test_goldfeld_quandt_direct_r():
    data = {TEST: {k: (f, opts) for k, f, opts in cases(TEST)}}
    versions, records = direct(os.environ["OPERONSI_GQ_R"], data)
    assert versions == ["4.3.3", "4.3.3", "0.9.40"]
    run = implementation(TEST)
    for k, (f, opts) in data[TEST].items():
        compare(TEST, run({"form": f}, opts), records[TEST][k], f, opts)
        compare(TEST, independent(TEST, f, opts), records[TEST][k], f, opts)


def test_variance_stability_wheel(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path/"other").read_bytes()
    (meta, files), = operators(wheel)
    key = lib.LIBRARY["name"], lib.LIBRARY["version"], "variance_stability."+TEST
    assert meta == lib.metadata(TEST) and files["operator.py"] == lib.source(TEST)
    assert sha256(files["validation.json"]).hexdigest() == lib.MEASUREMENTS[TEST]
    validation.check_files(key, (meta, files["operator.py"].decode()), files)
    documentation.check(key, meta, files["operator.md"].decode(), {})
    run = implementation(TEST)
    for (name, form, opts), case in zip(cases(TEST), json.loads(files["validation.json"])["cases"], strict=True):
        assert name == case["input"]["key"] and case["input"]["form"] == form and case["parameters"] == opts
        observed = run({"form": form}, opts)
        assert observed == case["input"]["observed_outputs"]
        assert case["conclusion"] == "pass" and numbers(TEST, observed) == case["observed"]
        compare(TEST, observed, case["input"]["reference_outputs"], form, opts)
