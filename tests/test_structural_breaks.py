"""Chow Form checks under docs/protocol/operator.md and form-info.md."""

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
from scripts import build_structural_breaks_library as lib
from scripts.verify_operator_assets import operators


TEST = "chow_test"
FIELDS = ["F", "df1", "df2", "p", "rss_pooled", "rss1", "rss2", "n", "break_index"]
LIMITS = {TEST: 2e-8}
TAIL_RTOL = 1e-9
DEFAULT = dict(response_label="y", predictors='["x"]')
SAMPLE = [[x, y] for x, y in enumerate((4, 1, 0, 1, 4, 6, 2, 7, 9, 14, 13, 19))]


def table(rows, transpose=False, axes=("sample", "feature"), columns=("x", "y"), ids=None):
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
    a, b = opts.get("sample_dim", "sample"), opts.get("feature_dim", "feature")
    ids = sorted(form["labels"][a], key=form["labels"][a].get)
    names = json.loads(opts["predictors"])+[opts["response_label"]]
    data = form["data"] if form["dims"][0] == a else zip(*form["data"], strict=True)
    return [[row[form["labels"][b][k]] for k in names] for row in data], ids, names


def cases(name):
    assert name == TEST
    rows = SAMPLE
    yield "plain", table(rows), DEFAULT.copy()
    yield "transpose", table(rows, True), DEFAULT.copy()
    yield "reverse", table(rows[::-1]), DEFAULT.copy()
    yield "permute", table(rows[::2]+rows[1::2]), DEFAULT.copy()
    yield "columns", table([r[::-1] for r in rows], columns=("y", "x")), DEFAULT.copy()
    yield "custom", table(rows, True, ("记录", "量"), ("东,西", "北"), ["条"+str(i) for i in range(12)]), dict(
        sample_dim="记录", feature_dim="量", predictors='["东,西"]', response_label="北")
    yield "early", table(rows), dict(DEFAULT, break_fraction=0.25)
    yield "late", table(rows), dict(DEFAULT, break_fraction=0.75)
    yield "minimal", table(rows[:6]), DEFAULT.copy()
    yield "round_down", table(rows[:9]), DEFAULT.copy()
    yield "round_up", table(rows[:11]), DEFAULT.copy()
    yield "tied", table([[i//2, y] for i, y in rows]), DEFAULT.copy()
    yield "extra", table([[x, y, None] for x, y in rows], columns=["x", "y", "z"]), DEFAULT.copy()
    yield "scaled", table([[x/32, 3*y+100] for x, y in rows]), DEFAULT.copy()
    yield "equal", table([[x, [1, -2, 1, 0, 1, -2, 1, 0][x]] for x in range(8)]), DEFAULT.copy()
    yield "one_fit", table([[x, x if x < 6 else y] for x, y in rows]), DEFAULT.copy()
    missing = [[None if x == 1 else x, None if x in (5, 10) else y] for x, y in rows]
    yield "missing", table(missing, True), DEFAULT.copy()
    multi = [r+[r[0] % 3] for r in rows]
    for key, names in [("multi", '["z","x"]'), ("reordered", '["x", "z"]')]:
        yield key, table(multi, columns=["x", "y", "z"]), dict(DEFAULT, predictors=names)
    extended = [[i, rows[i % 12][1]+i//12] for i in range(36)]
    yield "lower", table(extended), dict(DEFAULT, break_fraction=0.1)
    yield "upper", table(extended), dict(DEFAULT, break_fraction=0.9)
    yield "small_tail", table([[x, y+95*(x >= 18)] for x, y in extended]), DEFAULT.copy()
    yield "missing_x", table([[None if x in (2, 3) else x, y] for x, y in rows]), DEFAULT.copy()
    yield "missing_y", table([[x, None if x == 3 else y] for x, y in rows]), DEFAULT.copy()
    yield "punctuation", table(multi, True, columns=["x,1", "out", 'x"2']), dict(
        response_label="out", predictors=json.dumps(['x"2', "x,1"]))
    yield "many_missing", table([[None if i in (0, 5, 10) else x, y, z] for i, (x, y, z) in enumerate(multi)],
                                columns=["x", "y", "z"]), dict(DEFAULT, predictors='["x","z"]')
    yield "one_fit_second", table([[x, x if x >= 6 else y] for x, y in rows]), DEFAULT.copy()
    yield "tie_with_fraction", table(rows[:10]), dict(DEFAULT, break_fraction=0.45)
    rng = random.Random(290031)
    for i in range(48):
        count = 1+i % 4
        columns = [f"x{j}" for j in range(count)]
        data = []
        for j in range(24+i % 19):
            xs = [rng.randint(-32, 32)/8 for _ in columns]
            y = sum((h+1)*x for h, x in enumerate(xs)) + rng.randint(-46, 59)/4 + (j > 12)*(i % 9)
            if j in (4, 16) and i % 3 == 1:
                xs[-1] = None
            data.append(xs+[y])
        fraction = (0.5, 0.375, 0.625, 0.4375, 0.5625)[i % 5]
        yield f"grid_{i}", table(data, bool(i % 2), columns=columns+["y"]), dict(
            DEFAULT, predictors=json.dumps(columns), break_fraction=fraction)


def negatives(name):
    assert name == TEST
    for field, values in [
        ("predictors", [None, 0, ["x"], "", "?", "null", "{}", "[]", '["x", "x"]', '["y"]',
                        '["x", "a"]', '[""]', "[null]", "[1]", "[true]", "[{}]", '[["x"]]']),
        ("response_label", ["x", "z", "", 1, None]),
        ("break_fraction", [-1, 0, 0.09, 0.91, 1, 0.1, 0.9, True, "0.5", None]),
        ("sample_dim", ["feature", 2, "other"]), ("feature_dim", ["sample", 0, ""]),
        ("output", ["target"]),
    ]:
        for i, value in enumerate(values):
            yield f"{field}_{i}", table(SAMPLE), dict(DEFAULT, **{field: value})
    for field in DEFAULT:
        yield "no_"+field, table(SAMPLE), {k: v for k, v in DEFAULT.items() if k != field}
    for key, rows in [
        ("empty", []), ("short", SAMPLE[:5]), ("constant_x", [[1, y] for x, y in SAMPLE]),
        ("flat_left", [[0 if x < 6 else x, y] for x, y in SAMPLE]),
        ("flat_right", [[x if x < 6 else 5, y] for x, y in SAMPLE]),
        ("fit", [[x, 4*x+1] for x, _ in SAMPLE]), ("both_fit", [[x, x % 6] for x, _ in SAMPLE]),
        ("constant_y", [[x, 4] for x, _ in SAMPLE]), ("no_complete", [[x, None] for x, _ in SAMPLE]),
        ("too_few", [[x, y if x < 5 else None] for x, y in SAMPLE]),
        ("bool", [*SAMPLE[:-1], [True, 1]]), ("mixed", [*SAMPLE[:-1], ["1", 1]]),
        ("huge", [*SAMPLE[:-1], [2**53, 1]]), ("ragged", [*SAMPLE[:-1], [0]]),
        ("overflow", [[x, y*1e200] for x, y in SAMPLE]), ("underflow", [[x, y*1e-200] for x, y in SAMPLE]),
    ]:
        yield key, table(rows), DEFAULT.copy()
    for key, z in [("dependent", [2*i for i in range(12)]), ("segment_rank", [i % 2 if i > 5 else i for i in range(12)])]:
        yield key, table([r+[v] for r, v in zip(SAMPLE, z, strict=True)], columns=["x", "y", "z"]), dict(
            DEFAULT, predictors='["x", "z"]')
    yield "null_only_predictor", table([r+[None] for r in SAMPLE], columns=["x", "y", "z"]), dict(
        DEFAULT, predictors='["x","z"]')
    yield "bad_parameter", table(SAMPLE), dict(DEFAULT, categorical="x")
    for key, path, value in [
        ("encoders", ["info", "encoders"], []), ("alphabet", ["info", "alphabet"], "A"),
        ("ploidy", ["info", "ploidy"], 2), ("rank_flag", ["info", "normal_score"], True),
        ("missing_code", ["info", "missing_code"], -1), ("no_marker", ["info"], {}),
        ("representation", ["info", "representation"], "counts"), ("transformed", ["info", "transform"], "scaled"),
        ("method", ["info", "method"], "average"), ("bad_dims", ["dims"], ["sample", "sample"]),
        ("missing_axis", ["labels"], {}), ("duplicate", ["labels", "sample", "S2"], 0),
        ("position", ["labels", "feature", "x"], False), ("missing_label", ["labels", "feature"], {"x": 0}),
        ("extra_axis", ["axis_info", "third"], []), ("short_axis", ["info", "caption"], ["one"]),
        ("overlap", ["axis_info", "feature"], ["panel"]), ("illegal", ["axis_info", "sample"], ["missing_code"]),
        ("bad_metadata", ["info", "panel"], [[1]]*12), ("codec", ["info", "encoders"], {"feature": {"x": {}}}),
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
    rows, ids, names = orient(form, opts)
    selected = [ids[i] for i in positions]
    omitted = [ids[i] for i, r in enumerate(rows) if None in r]
    assert positions == [i for i, r in enumerate(rows) if None not in r]
    stat, df1, df2, p, pooled, left, right, n, cut = values
    assert n == len(positions) and df1 == len(names) and df2 == n-2*df1
    fraction = opts.get("break_fraction", 0.5)
    assert cut == round(n*fraction) and min(n-cut, cut) > df1
    assert stat >= 0 and 0 <= p <= 1 and left >= 0 and right >= 0 and left+right > 0
    assert all(math.isfinite(v) for v in values) and pooled+LIMITS[TEST] >= left+right
    log = dict(method=TEST, first_ids=selected[:cut], second_ids=selected[cut:], omitted_ids=omitted,
               response_label=names[-1], predictors=names[:-1], break_fraction=fraction,
               statistics=dict(zip(FIELDS, values, strict=True)))
    return dict(form=dict(labels={"statistic": dict(zip(FIELDS, range(9), strict=True)), "value": {"value": 0}},
                          dims=["statistic", "value"], data=[[x] for x in values], info={"missing_code": None},
                          axis_info={}), summary=log)


def numbers(name, result):
    assert name == TEST
    return [r[0] for r in result["form"]["data"]]


def compare(name, actual, expected, f, opts):
    left, right = numbers(name, actual), numbers(name, expected)
    idx = [i for i, row in enumerate(orient(f, opts)[0]) if None not in row]
    assert actual == target(f, opts, left, idx)
    assert expected == target(f, opts, right, idx)
    assert validation._difference(left, right) <= LIMITS[name], (left, right)
    assert math.isclose(left[3], right[3], abs_tol=0, rel_tol=TAIL_RTOL), (left, right)


def independent(name, f, opts):
    import numpy as np
    from scipy.stats import f as fisher
    from statsmodels.regression.linear_model import OLS

    raw = np.asarray(orient(f, opts)[0], dtype=float)
    positions = np.flatnonzero(np.isfinite(raw).all(axis=1))
    matrix = raw[positions]
    n, k = matrix.shape
    cut = int(np.rint(n*opts.get("break_fraction", 0.5)))
    x = np.column_stack([np.ones(n), matrix[:, :-1]])
    y = matrix[:, -1]
    design = np.column_stack([x, x*(np.arange(n) >= cut)[:, None]])
    one = OLS(y, x).fit()
    two = OLS(y, design).fit()
    stat, tail, df = two.compare_f_test(one)
    assert df == k and two.df_resid == n-2*k and stat >= -1e-12
    stat = max(float(stat), 0.)
    rss1 = float(np.square(two.resid[:cut]).sum())
    rss2 = float(np.square(two.resid[cut:]).sum())
    assert math.isclose(float(tail), fisher.sf(stat, k, n-2*k), rel_tol=1e-12)
    return target(f, opts, [stat, k, n-2*k, float(tail), float(one.ssr), rss1, rss2, n, cut], positions.tolist())


def direct(program, data, raw=None):
    script = Path(__file__).with_name("structural_breaks_reference.R")

    def call(args, text):
        proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script), "--args", *args],
                              input=text, capture_output=True, text=True, timeout=120)
        assert not proc.returncode and not proc.stderr, proc.stderr
        return proc.stdout.splitlines()

    panels = {}
    for line in call(["data"], ""):
        key, i, *values = line.split("\t")
        rows = panels.setdefault(key, [])
        assert int(i) == len(rows)+1
        rows.append([float(x) for x in values])
    assert {k: len(v) for k, v in panels.items()} == dict(
        cars=50, women=15, trees=31, faithful=272, mtcars=32, pressure=19, stackloss=21)
    inputs = data[TEST]
    for label, rows in panels.items():
        columns = [f"x{j}" for j in range(len(rows[0])-1)]
        inputs["source_"+label] = (table(rows, columns=columns+["y"]), dict(DEFAULT, predictors=json.dumps(columns)))
    lines = []
    for key, (f, opts) in inputs.items():
        rows, _, names = orient(f, opts)
        line = [key, str(opts.get("break_fraction", 0.5)), str(len(names))]
        lines.append("\t".join(line+[json.dumps(item) for row in rows for item in row]))
    output = call([], "\n".join(lines)+"\n")
    version = output.pop(0).split("\t")
    results = {TEST: {}}
    for line in output:
        key, *parts = line.split("\t")
        values = [int(v) if i in (1, 2, 7, 8) else float(v) for i, v in enumerate(parts[:9])]
        stat, prob, delta = map(float, parts[9:12])
        assert abs(stat-values[0]) <= 1e-12 and abs(prob-values[3]) <= 2e-15
        if parts[12:14] == ["NA", "NA"]:
            assert key == "equal" and -1e-12 <= delta < 0 and stat == 0 and prob == 1
            nested = upper = None
        else:
            nested, upper = map(float, parts[12:14])
            assert abs(nested-values[0]) <= LIMITS[TEST] and math.isclose(upper, values[3], rel_tol=TAIL_RTOL)
        if raw is not None:
            raw[key] = dict(chow_f=stat, chow_p=prob, rss_change=delta, anova_f=nested, anova_p=upper, pf_upper=values[3])
        positions = [int(i)-1 for i in parts[14:]]
        assert key not in results[TEST]
        results[TEST][key] = target(*inputs[key], values, positions)
    assert results[TEST].keys() == inputs.keys()
    return version, results


def implementation(name):
    ns = {}
    exec(compile(lib.source(name), name, "exec"), ns)
    return ns["run"]


def test_break_and_inputs():
    run = implementation(TEST)
    results = {k: run({"form": f}, opts) for k, f, opts in cases(TEST)}
    values = {k: numbers(TEST, result) for k, result in results.items()}
    for key in ("transpose", "columns", "custom", "extra"):
        assert values[key] == values["plain"]
    assert values["early"][-1] == 3 and values["late"][-1] == 9
    assert values["round_down"][-1] == 4 and values["round_up"][-1] == 6
    assert values["multi"] == values["reordered"] and values["equal"][:4] == [0, 2, 4, 1]
    assert values["reverse"][5:7] == values["plain"][6:4:-1]
    assert values["one_fit"][5] == 0 and 0 < values["small_tail"][3] < 1e-16
    assert values["missing"][-2:] == [9, 4]
    assert results["missing"]["summary"]["omitted_ids"] == ["S2", "S6", "S11"]
    assert results["missing"]["summary"]["first_ids"] == ["S1", "S3", "S4", "S5"]
    for _, bad, opts in negatives(TEST):
        with pytest.raises(ValueError):
            run({"form": bad}, opts)


def test_exact_rank_and_rescaling():
    run = implementation(TEST)
    full = [r+[r[0] % 3] for r in SAMPLE]
    opts = dict(DEFAULT, predictors='["x","z"]')

    def apply(rows):
        return numbers(TEST, run({"form": table(rows, columns=["x", "y", "z"])}, opts))

    expected = apply(full)
    for power in (10, 20, 30, 48, 49):
        assert apply([[x, y, x + z*2.**-power] for x, y, z in full]) == expected
        assert apply([[x-2**power, y+2**power, z] for x, y, z in full]) == expected
    # At 10 a 2**-50 perturbation rounds to zero in binary64.
    perturbed = [[x, y, x+z*2.**-50] for x, y, z in full]
    assert perturbed[10][2] == 10
    rounded = [[x, y, z if x != 10 else 0] for x, y, z in full]
    assert apply(perturbed) == apply(rounded) != expected
    for power in (51, 52, 53, 54):
        with pytest.raises(ValueError, match="full-rank"):
            apply([[x, y, x+z*2.**-power] for x, y, z in full])
    with pytest.raises(ValueError, match="full-rank"):
        apply([[x, y, 2*x-1] for x, y, _ in full])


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


@pytest.mark.skipif(not os.getenv("OPERONSI_CHOW_R"), reason="Requires R with strucchange")
def test_chow_direct_r():
    data = {TEST: {k: (f, opts) for k, f, opts in cases(TEST)}}
    raw = {}
    versions, records = direct(os.environ["OPERONSI_CHOW_R"], data, raw)
    assert raw["small_tail"]["chow_p"] == 0 < raw["small_tail"]["pf_upper"]
    assert versions == ["4.3.3", "4.3.3", "1.6.0", "3.1.3"]
    run = implementation(TEST)
    for k, (f, opts) in data[TEST].items():
        compare(TEST, run({"form": f}, opts), records[TEST][k], f, opts)
        compare(TEST, independent(TEST, f, opts), records[TEST][k], f, opts)


def test_structural_breaks_wheel(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path/"other").read_bytes()
    (meta, files), = operators(wheel)
    key = lib.LIBRARY["name"], lib.LIBRARY["version"], "structural_breaks."+TEST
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
