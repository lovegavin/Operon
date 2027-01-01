"""Rainbow Form checks under docs/protocol/operator.md and form-info.md."""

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
from scripts import build_linearity_library as lib
from scripts.verify_operator_assets import operators


TEST = "rainbow_test"
FIELDS = ["statistic", "df1", "df2", "p", "n", "subset_n", "from", "to"]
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
    yield "early", table(rows), dict(DEFAULT, center=0.25, fraction=0.5)
    yield "late", table(rows), dict(DEFAULT, center=0.75, fraction=0.5)
    yield "wide", table(rows), dict(DEFAULT, fraction=0.875)
    yield "minimal", table(rows[:4]), dict(DEFAULT, fraction=0.75, center=0.375)
    yield "odd", table(rows[:9]), DEFAULT.copy()
    yield "tied", table([[i//2, y] for i, y in rows]), DEFAULT.copy()
    yield "ordered", table([[x, y, x % 3] for x, y in rows], columns=["x", "y", "z"]), dict(DEFAULT, order_by="z")
    yield "extra", table([[x, y, None] for x, y in rows], columns=["x", "y", "z"]), DEFAULT.copy()
    yield "scaled", table([[x/32, 3*y+100] for x, y in rows]), DEFAULT.copy()
    yield "equal", table([[x, [0, 0, 1, -1, -1, 1, 0, 0][x]] for x in range(8)]), DEFAULT.copy()
    yield "odd_boundary", table(rows[:9]), dict(DEFAULT, center=0.375, fraction=0.75)
    yield "one_out", table(rows), dict(DEFAULT, fraction=0.9375)
    yield "ties_across", table([[x, y, x % 2] for x, y in rows[::-1]], True, columns=["x", "y", "z"]), dict(
        DEFAULT, order_by="z", fraction=0.625)
    yield "reverse_ties", table([[x//2, y] for x, y in rows[::-1]]), DEFAULT.copy()
    rng = random.Random(726132)
    for i in range(48):
        n = 13+i % 23
        data = []
        for j in range(n):
            x = (j-n//2)/4
            y = 7*x - (x*x if i % 3 else 0) + rng.randint(-60, 65)/8
            data.append([x, y, rng.randrange(n//2)])
        rng.shuffle(data)
        opt = dict(DEFAULT, fraction=[0.5, 0.625, 0.75, 0.375][i % 4], center=[0.5, 0.375, 0.625][i % 3])
        if i % 5 < 2:
            opt["order_by"] = "z"
        yield f"trial_{i}", table(data, bool(i % 2), columns=["x", "y", "z"]), opt


def negatives(name):
    assert name == TEST
    for field, values in (
        ("fraction", (0, -0.5, 1, 1.1, 0.125, None, "0.5", False)),
        ("center", (0, 1, -1, 1.2, 0.125, 0.99, [], True)),
        ("response", ("", " ", "x", 1, "Z")), ("regressor", ("", "y", None, "W")),
        ("order_by", ("U", [], "")), ("sample_dim", ("variable", "", "obs")),
        ("variable_dim", ("sample", None, "other")), ("sort", (True,)),
    ):
        for i, value in enumerate(values):
            yield field+"_"+str(i), table(SAMPLE), dict(DEFAULT, **{field: value})
    for key in DEFAULT:
        yield "no_"+key, table(SAMPLE), {k: v for k, v in DEFAULT.items() if k != key}
    for key, rows in [
        ("short", SAMPLE[:5]), ("missing", [[None, 1]]+SAMPLE[1:]), ("missing_y", [[0, None]]+SAMPLE[1:]),
        ("bool", [[False, 0]]+SAMPLE[1:]), ("mixed", [[1, "2"]]+SAMPLE[1:]),
        ("huge", [[2**54, 1]]+SAMPLE[1:]), ("flat", [[0, i] for i in range(12)]),
        ("central_flat", [[0 if 3 <= i <= 8 else i, y] for i, y in SAMPLE]),
        ("fit", [[i, i*3] for i in range(12)]), ("flat_y", [[i, 5] for i in range(12)]),
        ("central_fit", [[i, i*3 if 3 <= i <= 8 else i] for i in range(12)]),
        ("empty", []), ("ragged", [*SAMPLE[:-1], [0]]),
    ]:
        if key == "central_flat":
            yield key, table([r+[i] for i, r in enumerate(rows)], columns=["x", "y", "z"]), dict(DEFAULT, order_by="z")
        else:
            yield key, table(rows), DEFAULT.copy()
    yield "no_order", table([r+[None] for r in SAMPLE], columns=["x", "y", "z"]), dict(DEFAULT, order_by="z")
    yield "overflow", table([[x, 1e200 if x == 0 else y] for x, y in SAMPLE]), DEFAULT.copy()
    yield "order_axis", table([[x, y, None if x == 0 else 1] for x, y in SAMPLE],
                              columns=["x", "y", "z"]), dict(DEFAULT, order_by="z")
    for key, path, value in [
        ("alphabet", ["info", "alphabet"], "unconfirmed"), ("ploidy", ["info", "ploidy"], 1),
        ("invalid_info", ["info", "panel"], None), ("encoders", ["info", "encoders"], []),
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
    ordered = [ids[i] for i in positions]
    _, df1, df2, p, n, size, start, end = values
    assert n == len(rows) and size == end-start+1 and (df1, df2) == (n-size, size-2)
    assert values[0] >= 0 and 0 <= p <= 1 and 1 <= start <= end <= n and df2 > 0
    assert positions == sorted(range(n), key=lambda i: rows[i][2])
    log = dict(method=TEST, ordered_ids=ordered, subset_ids=ordered[start-1:end], order_by=order,
               response=opts["response"], regressor=opts["regressor"], center=opts.get("center", 0.5),
               fraction=opts.get("fraction", 0.5), statistics=dict(zip(FIELDS, values, strict=True)))
    return dict(form=dict(labels={"statistic": dict(zip(FIELDS, range(8), strict=True)), "value": {"value": 0}},
                          dims=["statistic", "value"], data=[[x] for x in values], info={"missing_code": None},
                          axis_info={}), summary=log)


def numbers(name, result):
    return [r[0] for r in result["form"]["data"]]


def compare(name, actual, expected, f, opts):
    left, right = numbers(name, actual), numbers(name, expected)
    rows = orient(f, opts)[0]
    idx = sorted(range(len(rows)), key=lambda i: rows[i][2])
    assert actual == target(f, opts, left, idx)
    assert expected == target(f, opts, right, idx)
    assert validation._difference(left, right) <= LIMITS[name], (left, right)
    assert math.isclose(left[3], right[3], abs_tol=0, rel_tol=TAIL_RTOL), (left, right)


def independent(name, f, opts):
    import numpy as np
    from scipy.stats import f as fisher
    from statsmodels.regression.linear_model import OLS

    rows, _, _ = orient(f, opts)
    x, y, z = np.asarray(rows, dtype=float).T
    order = np.argsort(z, kind="stable")
    n = len(rows)
    fraction, center = opts.get("fraction", 0.5), opts.get("center", 0.5)
    low = math.ceil(np.quantile(np.arange(1, n+1), center-fraction/2, method="linear"))
    size = int(n*fraction)
    sub = order[low-1:low-1+size]
    design = np.column_stack([np.ones(n), x])
    inner = OLS(y[sub], design[sub]).fit()
    outer = OLS(y, design).fit()
    extra = n-size
    stat = (outer.ssr-inner.ssr)/extra/inner.mse_resid
    assert stat >= -1e-13
    stat = max(float(stat), 0.)
    values = [stat, extra, size-2, float(fisher.sf(stat, extra, size-2)), n, size, low, low+size-1]
    return target(f, opts, values, order.tolist())


def direct(program, data):
    script = Path(__file__).with_name("linearity_reference.R")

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
        line = [key, str(opts.get("fraction", 0.5)), str(opts.get("center", 0.5))]
        lines.append("\t".join(line+[str(item) for row in rows for item in row]))
    output = call([], "\n".join(lines)+"\n")
    version = output.pop(0).split("\t")
    results = {TEST: {}}
    for line in output:
        key, *parts = line.split("\t")
        values = [float(v) if i in (0, 3) else int(v) for i, v in enumerate(parts[:8])]
        positions = [int(i)-1 for i in parts[8:]]
        assert key not in results[TEST]
        results[TEST][key] = target(*inputs[key], values, positions)
    assert results[TEST].keys() == inputs.keys()
    return version, results


def implementation(name):
    ns = {}
    exec(compile(lib.source(name), name, "exec"), ns)
    return ns["run"]


def test_interval_and_inputs():
    run = implementation(TEST)
    values = {k: numbers(TEST, run({"form": f}, opts)) for k, f, opts in cases(TEST)}
    for key in ("transpose", "columns", "permute", "reverse", "custom", "scaled", "extra"):
        assert values[key] == values["plain"]
    assert values["early"][-2:] == [1, 6] and values["late"][-2:] == [7, 12]
    assert values["equal"] == [0, 4, 2, 1, 8, 4, 3, 6]
    for _, bad, opts in negatives(TEST):
        with pytest.raises(ValueError):
            run({"form": bad}, opts)


def test_centered_intervals_match_when_membership_matches():
    pytest.importorskip("statsmodels")
    import numpy as np
    from statsmodels.regression.linear_model import OLS
    from statsmodels.stats.diagnostic import linear_rainbow

    run = implementation(TEST)
    checked = set()
    changed = set()
    for key, form, opts in cases(TEST):
        if opts.get("center", 0.5) != 0.5:
            continue
        rows, labels, _ = orient(form, opts)
        ids = sorted(range(len(rows)), key=lambda i: rows[i][2])
        x, y, _ = np.asarray([rows[i] for i in ids]).T
        n, fraction = len(y), opts.get("fraction", 0.5)
        outer = OLS(y, np.column_stack([np.ones(n), x])).fit()
        statistic, tail = linear_rainbow(outer, frac=fraction)
        start = math.ceil(0.5*(1-fraction)*n)
        end = math.floor(start+fraction*n)
        chosen = [labels[i] for i in ids[start:end]]
        actual = run({"form": form}, opts)
        if chosen == actual["summary"]["subset_ids"]:
            z = numbers(TEST, actual)
            assert abs(statistic-z[0]) <= LIMITS[TEST]
            assert math.isclose(tail, z[3], abs_tol=0, rel_tol=TAIL_RTOL)
            checked.add(key)
        else:
            changed.add(key)
            compare(TEST, actual, independent(TEST, form, opts), form, opts)
    assert "odd" in changed and "plain" in checked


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


@pytest.mark.skipif(not os.getenv("OPERONSI_RAINBOW_R"), reason="Requires R with lmtest")
def test_rainbow_direct_r():
    data = {TEST: {k: (f, opts) for k, f, opts in cases(TEST)}}
    versions, records = direct(os.environ["OPERONSI_RAINBOW_R"], data)
    assert versions == ["4.3.3", "4.3.3", "0.9.40"]
    run = implementation(TEST)
    for k, (f, opts) in data[TEST].items():
        compare(TEST, run({"form": f}, opts), records[TEST][k], f, opts)
        compare(TEST, independent(TEST, f, opts), records[TEST][k], f, opts)


def test_linearity_wheel(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path/"other").read_bytes()
    (meta, files), = operators(wheel)
    key = lib.LIBRARY["name"], lib.LIBRARY["version"], "linearity."+TEST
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
