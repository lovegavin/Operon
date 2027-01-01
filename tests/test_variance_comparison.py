"""Independent-sample variance comparisons under docs/protocol/operator.md and form-info.md."""

from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
import subprocess

import pytest

from operonsi.capsules import documentation, interpreter, validation
from scripts import build_variance_comparison_library as lib
from scripts.verify_operator_assets import operators


TEST = "variance_ratio"
FIELDS = "ratio df1 df2 p ci_lower ci_upper n1 n2".split()
LIMIT = 2e-8
RELATIVE = 1e-9
ALTERNATIVES = ("less", "greater", "two-sided")
A = [4, 1, -2, 1, 5, 6, 2, 7, 9, 14]
B = [7, 1, 2, 7, 11, 9, 3, 8, 17, 0, 1, -2]
DATASETS = dict(PlantGrowth=(10, 10), InsectSprays=(12, 12), warpbreaks=(27, 27), chickwts=(14, 11),
                iris=(50, 50), ToothGrowth=(30, 30), mtcars=(19, 13))


def table(values, transpose=False, axes=("sample", "value"), names=("x", "z"), ids=None, column=0):
    a, b = axes
    ids = ids or [f"S{i+1}" for i in range(len(values))]
    rows = []
    for i, value in enumerate(values):
        row = [None if i % 3 == 1 else i+2]
        row.insert(column, value)
        rows.append(row)
    return dict(dims=list(axes[::-1] if transpose else axes),
                labels={a: {k: i for i, k in reversed(list(enumerate(ids)))},
                        b: {k: i for i, k in reversed(list(enumerate(names)))}},
                data=[list(row) for row in zip(*rows, strict=True)] if transpose else rows,
                axis_info={a: ["panel"], b: ["caption"]},
                info={"missing_code": None, "panel": [i % 2 for i in range(len(rows))],
                      "encoders": {a: {"panel": {"east": 0, "west": 1}}},
                      "caption": list(names), "extra": "unrelated"})


def pair(x=A, y=B):
    return dict(first=table(x), second=table(y))


def cases():
    yield "plain", pair(), {}
    yield "transpose", dict(first=table(A, True), second=table(B, True)), {}
    yield "reverse", pair(A[::-1], B[::-1]), {}
    yield "swap", pair(B, A), {}
    yield "rescale", pair([i*8+73 for i in A], [i*8-42 for i in B]), {}
    yield "gap", pair([None, *A, None], B[:3]+[None]+B[3:]), {}
    yield "custom", dict(
        first=table(A, True, ("人", "量"), ("东,西", "北"), ["甲"+str(i) for i in range(len(A))], 1),
        second=table(B, False, ("人", "量"), ("南", "西"), ["乙"+str(i) for i in range(len(B))], 0)
    ), dict(sample_dim="人", value_dim="量", first_label="北", second_label="南")
    yield "columns", dict(first=table(A, column=1), second=table(B, column=1)), dict(first_label="z", second_label="z")
    yield "explicit", pair(), dict(sample_dim="sample", value_dim="value", first_label="x", second_label="x",
                                   confidence=0.95, alternative="two-sided")
    for alt in ALTERNATIVES:
        yield "odd_"+alt, pair(A[:7], B), dict(alternative=alt)
        yield "minimal_"+alt, pair([0, 1], [0, 2]), dict(confidence=0.9, alternative=alt)
        yield "equal_"+alt, pair(A, A), dict(alternative=alt)
        yield "low_"+alt, pair(A, B), dict(alternative=alt, confidence=0.125)
        yield "half_"+alt, pair(A, B), dict(alternative=alt, confidence=0.5)
    rng = random.Random(761923)
    for i in range(54):
        a = [rng.randrange(-220, 240)/8 for j in range(6+i % 23)]
        b = [rng.randrange(-250, 220)/8 for j in range(7+(7*i) % 36)]
        if i % 4 == 1:
            a[2] = None
        if i % 5 == 3:
            b[0] = b[-1] = None
        p = dict(alternative=ALTERNATIVES[i % 3], confidence=[0.6, 0.8, 0.9, 0.95, 0.99, 0.999][i//3 % 6])
        if i % 2:
            p["first_label"] = "z"
        if i % 3:
            p["second_label"] = "z"
        yield f"grid_{i}", dict(first=table(a, i % 3 == 2, column=int("first_label" in p)),
                                second=table(b, i % 4 == 1, column=int("second_label" in p))), p


def negatives():
    for field, values in (
        ("confidence", (0, -1, 1, 2, 0., 1., False, True, None, "0.8", {}, [])),
        ("alternative", ("", "two.sided", "lower", "Greater", 1, True, None, [])),
        ("first_label", ("", " ", "X", 1, False, None, [])), ("second_label", (" ", "absent", {}, None)),
        ("sample_dim", ("value", "", "rows", 0)), ("value_dim", ("sample", "", "feature", 2)),
        ("output", ("target",)), ("ratio", (2,)),
    ):
        for i, value in enumerate(values):
            yield field+"_"+str(i), pair(), {field: value}
    for key in ("first", "second"):
        for j, values in enumerate(([], [1], [1, None], [None, None], [0, 0], [3, 3, None], [True, 1], [2**53, 3],
                                    ["1", 2], [0., 2.**700], [0., 2.**-600])):
            data = pair()
            data[key] = table(values)
            yield key+"_data_"+str(j), data, {}
        for j, (path, value) in enumerate([
            (("info",), {}), (("info", "missing_code"), -1), (("info", "transform"), "rank"),
            (("info", "normal_score"), False), (("info", "method"), "average"), (("info", "lower"), 5),
            (("info", "representation"), "scaled"), (("info", "ploidy"), 3), (("info", "alphabet"), "other"),
            (("labels", "sample", "S1"), 1), (("labels", "value", "x"), True),
            (("labels", "value"), {"": 0, "z": 1}), (("dims",), ["sample", "sample"]),
            (("axis_info", "group"), []), (("axis_info", "value"), ["caption", "caption"]),
            (("axis_info", "value"), ["extra"]), (("axis_info", "value"), ["missing_code"]),
            (("axis_info", "value"), ["upper"]), (("info", "caption"), ["a"]),
            (("info", "caption"), ["a", {}]), (("info", "panel", 0), 2),
            (("info", "encoders"), {"value": {"x": {"a": 0}}}), (("info", "encoders"), {"absent": {}}),
            (("info", "encoders", "sample", "panel"), {"a": 0, "b": 0}),
            (("info", "encoders", "sample", "panel"), {}), (("data", 0), [1]), (("data", 2, 1), True),
        ]):
            data = pair()
            x = data[key]
            for part in path[:-1]:
                x = x[part]
            x[path[-1]] = value
            yield key+"_metadata_"+str(j), data, {}
    yield "overflow_ci", pair([0., 2.**510], [0., 1.]), {}
    yield "underflow_ci", pair([0., 2.**-536], [0., 1.]), {}


def select(inputs, params, key):
    f = inputs[key]
    a, b = params.get("sample_dim", "sample"), params.get("value_dim", "value")
    ids = sorted(f["labels"][a], key=f["labels"][a].get)
    columns = sorted(f["labels"][b], key=f["labels"][b].get)
    name = params.get(key+"_label", columns[0])
    data = f["data"] if f["dims"][0] == a else zip(*f["data"], strict=True)
    x = [row[columns.index(name)] for row in data]
    pairs = list(zip(ids, x, strict=True))
    return x, dict(label=name, retained_ids=[i for i, v in pairs if v is not None],
                   omitted_ids=[i for i, v in pairs if v is None])


def target(inputs, params, values):
    labels = dict(metric={TEST: 0}, statistic={k: i for i, k in enumerate(FIELDS)})
    a, b = [select(inputs, params, k)[1] for k in ("first", "second")]
    alt = params.get("alternative", "two-sided")
    assert (values[5] is None) == (alt == "greater")
    assert (values[4] == 0) == (alt == "less")
    assert values[1]+1 == values[6] == len(a["retained_ids"])
    assert values[2]+1 == values[7] == len(b["retained_ids"])
    assert 0 <= values[3] <= 1 and values[0] > 0
    assert all(x is None or math.isfinite(x) for x in values)
    return dict(summary=dict(method=TEST, first=a, second=b, alternative=alt, confidence=params.get("confidence", 0.95),
                             ci_upper_unbounded=alt == "greater", statistics=dict(zip(FIELDS, values, strict=True))),
                form=dict(dims=["metric", "statistic"], labels=labels, data=[values], info={"missing_code": None},
                          axis_info={}))


def direct(program, data):
    script = Path(__file__).with_name("variance_comparison_reference.R")

    def call(args, text):
        proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script), "--args", *args],
                              input=text, capture_output=True, text=True, timeout=120)
        assert not proc.returncode and not proc.stderr, proc.stderr
        return proc.stdout.splitlines()

    panels = {}
    for line in call(["data"], ""):
        name, side, *values = line.split("\t")
        assert int(side) == 1+len(panels.setdefault(name, []))
        panels[name].append(list(map(float, values)))
    assert {k: tuple(map(len, v)) for k, v in panels.items()} == DATASETS
    for key, rows in panels.items():
        data["source_"+key] = pair(*rows), {}
    lines = []
    for key, (inputs, opts) in data.items():
        x, y = [select(inputs, opts, k)[0] for k in ("first", "second")]
        values = [key, str(opts.get("confidence", 0.95)), opts.get("alternative", "two-sided"), str(len(x))]
        lines.append("\t".join(values+[json.dumps(v) for v in x+y]))
    raw = call([], "\n".join(lines)+"\n")
    version = raw.pop(0).split("\t")
    results = {}
    for line in raw:
        key, *tokens = line.split("\t")
        inputs, opts = data[key]
        cells = [None if v == "Inf" else int(v) if i in (1, 2, 6, 7) else float(v) for i, v in enumerate(tokens[:8])]
        idx = [j for k in ("first", "second") for j, v in enumerate(select(inputs, opts, k)[0], 1) if v is not None]
        assert idx == [int(v) for v in tokens[8:]]
        assert key not in results
        results[key] = target(inputs, opts, cells)
    assert results.keys() == data.keys()
    return version, results


def independent(inputs, opts):
    import numpy as np
    from scipy.stats import f

    samples = [np.asarray(select(inputs, opts, k)[0], dtype=float) for k in ("first", "second")]
    x, y = [z[np.isfinite(z)] for z in samples]
    ratio = float(x.var(ddof=1)/y.var(ddof=1))
    a, b = x.size-1, y.size-1
    level = opts.get("confidence", 0.95)
    alt = opts.get("alternative", "two-sided")
    left, right = float(f.cdf(ratio, a, b)), float(f.sf(ratio, a, b))
    if alt == "greater":
        prob, lo, hi = right, ratio*float(f.ppf(1-level, b, a)), None
    elif alt == "less":
        prob, lo, hi = left, 0., ratio*float(f.ppf(level, b, a))
    else:
        prob = min(1., 2*min(left, right))
        lo = ratio*float(f.ppf((1-level)/2, b, a))
        hi = ratio*float(f.isf((1-level)/2, b, a))
    return target(inputs, opts, [ratio, a, b, prob, lo, hi, len(x), len(y)])


def numbers(result):
    return [z for z in result["form"]["data"][0] if z is not None]


def compare(inputs, params, actual, expected):
    for item in (actual, expected):
        assert item == target(inputs, params, item["form"]["data"][0])
    a, b = numbers(actual), numbers(expected)
    assert a[1:3] == b[1:3] and a[-2:] == b[-2:]
    diff = validation._difference(a, b)
    rel = [abs(x-y)/abs(y) if y else (0 if not x else None) for x, y in zip(a, b, strict=True)]
    assert diff <= LIMIT and all(z is not None and z <= RELATIVE for z in rel), (a, b, diff, rel)
    return dict(max_abs=diff, probability_abs=abs(a[3]-b[3]), probability_relative=rel[3], max_relative=max(rel))


def implementation():
    ns = {}
    exec(compile(lib.source(TEST), TEST, "exec"), ns)
    return ns["run"]


def test_positions_independent_missingness_and_limits():
    run = implementation()
    results = {k: run(f, o) for k, f, o in cases()}
    for k in ("transpose", "reverse", "rescale", "gap", "custom", "columns", "explicit"):
        assert results[k]["form"] == results["plain"]["form"]
    assert results["gap"]["summary"]["first"]["omitted_ids"] == ["S1", "S12"]
    assert results["gap"]["summary"]["second"]["omitted_ids"] == ["S4"]
    assert results["odd_greater"]["form"]["data"][0][5] is None
    assert results["odd_greater"]["summary"]["ci_upper_unbounded"]
    assert results["odd_less"]["form"]["data"][0][4] == 0
    assert math.isclose(numbers(results["plain"])[0]*numbers(results["swap"])[0], 1)
    for k, f, opts in negatives():
        with pytest.raises(ValueError) as exc:
            run(f, opts)
        assert str(exc.value), k
    for data in ({}, dict(first=table(A)), dict(pair(), extra=table(A))):
        with pytest.raises(ValueError):
            run(data, {})


def test_exact_two_sided_extreme_variance_probabilities():
    from fractions import Fraction

    run = implementation()
    for df in (2, 4):
        a = list(range(-(df//2), df//2+1))
        for shift in (-502, -269, -268, -45, 0, 47, 268, 269, 502):
            f = pair([math.ldexp(i, shift) for i in a], a)
            ratio = Fraction(2)**(2*shift)
            x = ratio/(1+ratio)
            lower = x if df == 2 else x*x*(3-2*x)
            exact = 2*min(lower, 1-lower)
            values = numbers(run(f, {}))
            assert values[0] == float(ratio)
            assert values[3] == float(exact)
            if df == 4 and abs(shift) == 269:
                assert values[3] == math.ulp(0.)


def test_scipy_direct():
    pytest.importorskip("scipy")
    run = implementation()
    for k, f, opts in cases():
        before = validation.canonical([f, opts])
        actual = run(f, opts)
        interpreter._validate_form(actual["form"])
        assert validation.canonical([f, opts]) == before
        compare(f, opts, actual, independent(f, opts))


def test_r_variances_with_original_groups():
    if not (program := os.environ.get("OPERONSI_VARIANCE_R")):
        pytest.skip("Requires R stats")
    data = {k: (f, o) for k, f, o in cases()}
    version, refs = direct(program, data)
    assert version == ["4.3.3"]*3
    run = implementation()
    for k, (f, opts) in data.items():
        compare(f, opts, run(f, opts), refs[k])


def test_variance_comparison_wheel(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path/"other").read_bytes()
    (meta, files), = operators(wheel)
    key = lib.LIBRARY["name"], lib.LIBRARY["version"], "variance_comparison."+TEST
    assert meta == lib.metadata(TEST) and files["operator.py"] == lib.source(TEST)
    assert sha256(files["validation.json"]).hexdigest() == lib.MEASUREMENTS[TEST]
    validation.check_files(key, (meta, files["operator.py"].decode()), files)
    documentation.check(key, meta, files["operator.md"].decode(), {})
    rows = json.loads(files["validation.json"])["cases"]
    examples = {k: (f, opts) for k, f, opts in cases()}
    assert len(examples) == 78 and len(rows) == 2*len(examples)
    assert len({(r["input"]["key"], r["reference"]["implementation"]) for r in rows}) == len(rows)
    run = implementation()
    for record in rows:
        data = record["input"]
        f, opts = examples[data["key"]]
        assert {k: data[k] for k in f} == f and opts == record["parameters"]
        got = run(f, opts)
        expected = data["reference_outputs"]
        assert got == data["observed_outputs"] and numbers(got) == record["observed"]
        assert numbers(expected) == record["expected"]
        assert compare(f, opts, got, expected) == data["comparison"]
        for proof in data["platforms"].values():
            assert compare(f, opts, got, proof["output"]) == proof["comparison"]
        assert record["deviation"] == data["comparison"]["max_abs"] and record["conclusion"] == "pass"
