"""Stratified odds ratios under docs/protocol/operator.md and form-info.md."""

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
from scripts import build_stratified_library as lib
from scripts.verify_operator_assets import operators

WOOLF, MANTEL = "woolf_test", "mantel_haenszel"
COLUMNS = {WOOLF: list("abcd"), MANTEL: ["case_exposed", "case_unexposed", "control_exposed", "control_unexposed"]}
ROLES = {WOOLF: [x+"_label" for x in "abcd"], MANTEL: COLUMNS[MANTEL]}
FIELDS = {WOOLF: "statistic df p n_strata n_total pooled_or".split(),
          MANTEL: "mh_statistic p odds_ratio ci_low ci_high n_strata n_total".split()}
TAIL = {WOOLF: 2, MANTEL: 1}
LIMITS = {WOOLF: 2e-10, MANTEL: 2e-9}
TAIL_RTOL = 1e-9
SAMPLE = [[11, 5, 13, 9], [8, 3, 4, 7], [18, 17, 21, 15]]


def table(name, rows, transpose=False, axes=("stratum", "feature"), columns=None, strata=None):
    labels = columns or COLUMNS[name]
    ids = strata or [f"组{i+1}" for i in range(len(rows))]
    a, b = axes
    return dict(dims=list(axes[::-1] if transpose else axes),
                labels={a: {k: i for i, k in reversed(list(enumerate(ids)))},
                        b: {k: i for i, k in reversed(list(enumerate(labels)))}},
                data=[list(r) for r in zip(*rows, strict=True)] if transpose else deepcopy(rows),
                axis_info={a: ["panel"], b: ["caption"]},
                info={"missing_code": None, "panel": [i % 2 for i in range(len(rows))],
                      "encoders": {a: {"panel": {"east": 0, "west": 1}}}, "representation": "counts",
                      "caption": list(labels), "extra": "unrelated"})


def orient(name, f, params):
    a, b = params.get("stratum_dim", "stratum"), params.get("feature_dim", "feature")
    ids = sorted(f["labels"][a], key=f["labels"][a].get)
    cells = [params.get(k, x) for k, x in zip(ROLES[name], COLUMNS[name], strict=True)]
    rows = f["data"] if f["dims"][0] == a else zip(*f["data"], strict=True)
    return [[r[f["labels"][b][k]] for k in cells] for r in rows], ids, cells


def cases(name):
    x = SAMPLE
    yield "plain", table(name, x), {}
    yield "transpose", table(name, x, True), {}
    yield "homogeneous", table(name, [[2, 3, 4, 5], [4, 6, 8, 10]]), {}
    yield "independent", table(name, [[9, 9, 9, 9], [4, 2, 6, 3]]), {}
    yield "opposite", table(name, [[7, 1, 1, 7], [1, 7, 7, 1]]), {}
    yield "zero", table(name, [[0, 7, 2, 5], *x]), {}
    yield "zeros", table(name, [[3, 0, 0, 4], [0, 7, 4, 0]]), {}
    yield "sparse", table(name, [[1, 0, 0, 1], [1, 2, 1, 1]]), {}
    yield "reverse", table(name, x[::-1], strata=["组3", "组2", "组1"]), {}
    yield "flip", table(name, [[b, a, d, c] for a, b, c, d in x]), {}
    yield "permuted", table(name, [r[::-1] for r in x], columns=COLUMNS[name][::-1]), {}
    keys = ['A "组"', "X,2", "x\t3", "丁"]
    opts = dict(stratum_dim="sample", feature_dim="cell", **dict(zip(ROLES[name], keys, strict=True)))
    yield "custom", table(name, x, True, ("sample", "cell"), keys, ["é", "组,二", "003"]), opts
    yield "float", table(name, [[float(c) for c in r] for r in x]), {}
    yield "small_tail", table(name, [[99, 32, 10, 88], [11, 42, 32, 31]]), {}
    yield "large", table(name, [[61023, 63000, 60500, 62425], [61555, 62345, 60234, 61327]]), {}
    yield "unbalanced", table(name, [[1, 16, 6, 22], [87, 20, 15, 10], [4, 55, 2, 4]]), {}
    yield "exact_cancellation", table(name, [[1, 1, 1, 3], [1, 1, 1, 3], [1, 2, 4, 2]]), {}
    large = [[65536+i, 65536, 65536, 65536+i] for i in (4, 8)]
    yield "large_square", table(name, large, True), {}
    yield "last_zero", table(name, [*x, [1, 9, 4, 0]], True), {}
    yield "wide", table(name, [[3, 7, 12, 11], [8, 5, 9, 14]]), ({"confidence": 0.9999} if name == MANTEL else {})
    rng = random.Random(338721)
    for i in range(48):
        rows = [[rng.randint(2, 55) for _ in range(4)] for _ in range(2+i % 11)]
        if i % 3 == 0:
            rows[i % len(rows)][i % 4] = 0
        options = {}
        if name == MANTEL:
            options["confidence"] = (0.80, 0.875, 0.90, 0.95, 0.98, 0.99)[i % 6]
        yield f"trial_{i}", table(name, rows, bool(i % 2)), options


def negatives(name):
    f = table(name, SAMPLE)
    default = COLUMNS[name]
    for label, value in [("negative", -1), ("fraction", 0.5), ("close", 100000.1), ("null", None),
                         ("bool", True), ("text", "2"), ("huge", 2**53), ("total", 2**53-10)]:
        yield label, table(name, [[value, 1, 2, 3], *SAMPLE]), {}
    for label, row in [("empty_stratum", [0, 0, 0, 0]), ("singleton", [0, 1, 0, 0]),
                       ("zero_row", [0, 0, 2, 3]), ("zero_column", [2, 0, 4, 0])]:
        yield label, table(name, [row, *SAMPLE]), {}
    yield "one", table(name, SAMPLE[:1]), {}
    yield "absent", table(name, [r[:3] for r in SAMPLE], columns=default[:3]), {}
    yield "extra", table(name, [r+[3] for r in SAMPLE], columns=default+["unused"]), {}
    for k, change in [("empty", []), ("ragged", [*SAMPLE, [1, 2]]), ("zero_columns", [[]])]:
        yield k, {**f, "data": change}, {}
    for k, dims in [("same", ["stratum", "stratum"]), ("third", ["stratum", "feature", "x"]), ("short", ["feature"])]:
        yield k, {**f, "dims": dims}, {}
    for label, changes in [("absent_axis", {"stratum": ["gone"]}), ("overlap", {"stratum": ["panel", "panel"]}),
                           ("reserved", {"feature": ["representation"]}), ("unknown", {"site": []})]:
        yield label, {**f, "axis_info": changes}, {}
    for label, mapping in [("repeated", {"a": 0, "b": 0, "c": 1}), ("blank", {" ": 0, "b": 1, "c": 2}),
                           ("gap", {"a": 0, "b": 1, "c": 3}), ("boolean_index", {"a": False, "b": 1, "c": 2}),
                           ("too_few", {"a": 0, "b": 1})]:
        yield label, {**f, "labels": {**f["labels"], "stratum": mapping}}, {}
    for key in ("missing_code", "representation"):
        yield "no_"+key, {**f, "info": {k: v for k, v in f["info"].items() if k != key}}, {}
    for label, changes in [
        ("marker", dict(missing_code=0)), ("length", dict(panel=[0, 1])),
        ("encoded", dict(encoders={"feature": {default[0]: {"a": 0}}})),
        ("bad_encoder", dict(encoders={"stratum": {"panel": {"a": 0, "b": 0}}})),
        ("scaled", dict(representation="scaled")), ("transformed", dict(transform="rank")),
        ("stray", dict(normal_score=True)), ("percentile", dict(lower=0)), ("alphabet", dict(alphabet="ab")),
        ("ploidy", dict(ploidy=2)),
    ]:
        yield label, {**f, "info": {**f["info"], **changes}}, {}
    for label, opts in [("duplicate_cell", {ROLES[name][0]: default[1]}), ("misnamed", {ROLES[name][1]: "x"}),
                        ("blank_role", {ROLES[name][0]: " "}), ("same_axis", {"feature_dim": "stratum"}),
                        ("wrong_axis", {"stratum_dim": "sample"}), ("unexpected", {"output": "file"})]:
        yield label, f, opts
    yield "incomplete_last", table(name, [*SAMPLE, [2, 1, 4, None]], True), {}
    yield "wrong_key", {**f, "labels": {**f["labels"], "site": {}}}, {}
    yield "unbound_encoder", {**f, "info": {**f["info"], "encoders": {"other": {}}}}, {}
    yield "no_role", f, {ROLES[name][2]: ""}
    if name == MANTEL:
        for i, value in enumerate((0, 1, -0.05, 1.1, True, "0.95")):
            yield "confidence_"+str(i), f, dict(confidence=value)
        yield "zero_or", table(name, [[0, 3, 2, 1], [5, 6, 2, 0]]), {}
        yield "infinite_or", table(name, [[2, 0, 1, 3], [1, 3, 0, 5]]), {}


def target(name, f, opts, values):
    rows, ids, cells = orient(name, f, opts)
    fields = FIELDS[name]
    n = len(rows)
    total = sum(map(sum, rows))
    if name == WOOLF:
        assert len(values) == 7+2*n and values[1] == n-1 and values[3:5] == [n, total]
        corrected = any(0 in r for r in rows)
        assert values[-1] == total+(2*n if corrected else 0)
        details = dict(odds_ratios=values[6:6+n], weights=values[6+n:-1],
                       zero_correction=corrected, corrected_total=values[-1])
    else:
        assert len(values) == 7 and values[-2:] == [n, total] and 0 < values[3] <= values[2] <= values[4]
        details = dict(continuity_correction=False, confidence=opts.get("confidence", 0.95))
    values = values[:len(fields)]
    summary = dict(method=name, strata=ids, cells=cells, statistics=dict(zip(fields, values, strict=True)), **details)
    return dict(form=dict(labels={"statistic": {k: i for i, k in enumerate(fields)}, "value": {"value": 0}},
                          dims=["statistic", "value"], data=[[x] for x in values], info={"missing_code": None},
                          axis_info={}), summary=summary)


def numbers(name, result):
    values = [r[0] for r in result["form"]["data"]]
    if name == WOOLF:
        log = result["summary"]
        values.extend([*log["odds_ratios"], *log["weights"], log["corrected_total"]])
    return values


def compare(name, actual, expected, f, opts, upper=None):
    left, right = numbers(name, actual), numbers(name, expected)
    assert actual == target(name, f, opts, left)
    assert expected == target(name, f, opts, right)
    assert validation._difference(left, right) <= LIMITS[name], (left, right)
    i = TAIL[name]
    assert 0 <= left[i] <= 1 and 0 <= right[i] <= 1
    if upper is None:
        upper = right[i]
    assert abs(right[i]-upper) < 2e-16
    assert math.isclose(left[i], upper, abs_tol=0, rel_tol=TAIL_RTOL), (left[i], upper)


def independent(name, f, opts):
    import numpy as np
    from scipy.stats import chi2

    rows, _, _ = orient(name, f, opts)
    x = np.asarray(rows, dtype=np.float64)
    n = len(rows)
    total = int(x.sum())
    if name == WOOLF:
        if np.min(x) == 0:
            x += 0.5
        log_odds = np.log(x) @ np.array([1., -1., -1., 1.])
        weights = 1/np.sum(1/x, axis=1)
        center = np.average(log_odds, weights=weights)
        q = np.dot(weights, np.square(log_odds-center))
        values = [float(q), n-1, float(chi2.sf(q, n-1)), n, total, float(np.exp(center)),
                  *np.exp(log_odds).tolist(), *weights.tolist(), int(x.sum())]
    else:
        from statsmodels.stats.contingency_tables import StratifiedTable

        model = StratifiedTable(x.reshape(n, 2, 2).transpose(1, 2, 0), shift_zeros=False)
        test = model.test_null_odds(correction=False)
        q = float(test.statistic)
        bounds = model.oddsratio_pooled_confint(alpha=1-opts.get("confidence", 0.95))
        values = [q, float(chi2.sf(q, 1)), float(model.oddsratio_pooled), *map(float, bounds), n, total]
    return target(name, f, opts, values)


def direct(program, data):
    script = Path(__file__).with_name("stratified_reference.R")

    def call(args, text):
        proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script), "--args", *args],
                              input=text, capture_output=True, text=True, timeout=120)
        assert not proc.returncode and not proc.stderr, proc.stderr
        return proc.stdout.splitlines()

    panels = {}
    for line in call(["data"], ""):
        panel, stratum, *counts = line.split("\t")
        panels.setdefault(panel, {})[stratum] = list(map(int, counts))
    assert {k: len(v) for k, v in panels.items()} == dict(miners=9, admissions=6, titanic=4, hair=2, miners_old=4)
    lines = []
    for name, inputs in data.items():
        for label, rows in panels.items():
            inputs["source_"+label] = (table(name, list(rows.values()), strata=list(rows)), {})
        for key, (f, opts) in inputs.items():
            matrix, ids, cells = orient(name, f, opts)
            lines.append("\t".join([name, key, str(len(ids)), str(opts.get("confidence", 0.95)),
                                   *[str(v) for r in matrix for v in r]]))
    output = call([], "\n".join(lines)+"\n")
    version = output.pop(0).split("\t")
    results, upper = ({name: {} for name in data} for _ in range(2))
    for line in output:
        name, key, prob, *values = line.split("\t")
        assert key not in results[name]
        results[name][key] = target(name, *data[name][key], list(map(float, values)))
        upper[name][key] = float(prob)
    assert all(inputs.keys() == results[name].keys() for name, inputs in data.items())
    return version, results, upper


def implementation(name):
    ns = {}
    exec(compile(lib.source(name), name, "exec"), ns)
    return ns["run"]


@pytest.mark.parametrize("name", lib.METHODS)
def test_independent_cases_and_invalid_inputs(name):
    pytest.importorskip("scipy")
    if name == MANTEL:
        pytest.importorskip("statsmodels")
    run = implementation(name)
    for k, f, opts in cases(name):
        before = deepcopy([f, opts])
        interpreter._validate_form(f)
        result = run({"form": f}, opts)
        assert [f, opts] == before
        interpreter._validate_form(result["form"])
        compare(name, result, independent(name, f, opts), f, opts)
    for key, bad, opts in negatives(name):
        with pytest.raises(ValueError):
            run({"form": bad}, opts)


@pytest.mark.parametrize("name", lib.METHODS)
def test_symmetry_and_totals(name):
    run = implementation(name)
    results = {k: run({"form": f}, opts) for k, f, opts in cases(name) if not k.startswith("trial_")}
    base = results["plain"]
    assert results["transpose"] == results["permuted"] == base
    assert results["reverse"]["form"] == results["custom"]["form"] == base["form"]
    assert results["reverse"]["summary"]["strata"] == base["summary"]["strata"][::-1]
    assert results["independent"]["form"]["data"][0] == [0.0]
    assert results["independent"]["form"]["data"][TAIL[name]] == [1.0]
    flip = results["flip"]["summary"]["statistics"]
    original = base["summary"]["statistics"]
    field = "pooled_or" if name == WOOLF else "odds_ratio"
    assert flip[field]*original[field] == pytest.approx(1., abs=1e-14)
    assert flip["p"] == original["p"]
    if name == WOOLF:
        assert results["homogeneous"]["form"]["data"][0] == [0.]
        s = results["zero"]["summary"]
        assert s["zero_correction"] and s["statistics"]["n_total"] == 14+sum(map(sum, SAMPLE))
        assert s["corrected_total"] == s["statistics"]["n_total"]+8
        assert s["odds_ratios"][1] == 11.5*9.5/(5.5*13.5)
    else:
        assert flip["ci_low"]*original["ci_high"] == pytest.approx(1., abs=1e-14)
        assert flip["ci_high"]*original["ci_low"] == pytest.approx(1., abs=1e-14)


@pytest.mark.skipif(not os.getenv("OPERONSI_WOOLF_R"), reason="Requires R stats and vcd")
def test_direct_r():
    data = {name: {k: (f, opts) for k, f, opts in cases(name)} for name in lib.METHODS}
    versions, records, upper = direct(os.environ["OPERONSI_WOOLF_R"], data)
    assert versions == ["4.3.3", "4.3.3", "1.4.14"]
    for name in lib.METHODS:
        run = implementation(name)
        for k, (f, opts) in data[name].items():
            compare(name, run({"form": f}, opts), records[name][k], f, opts, upper[name][k])


def test_exact_cancellation_and_integer_products():
    from itertools import permutations

    run = implementation(MANTEL)
    rows = [[1, 1, 1, 3], [1, 1, 1, 3], [1, 2, 4, 2]]
    for permutation in permutations(rows):
        result = run({"form": table(MANTEL, list(permutation))}, {})
        assert numbers(MANTEL, result)[:3] == [0.0, 1.0, 1.0]
    for base in (2**16, 2**32, 2**48):
        rows = [[base+i, base, base, base+i] for i in (4, 8)]
        result = run({"form": table(MANTEL, rows)}, {})
        q, p, odds, lo, hi, k, n = numbers(MANTEL, result)
        assert 0 < q < 0.01 and 0.9 < p < 1 and lo < 1 < odds < hi
        assert k == 2 and n == 8*base+24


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
            compare(name, out, source["reference_outputs"], f, opts, source["upper_tail"])
            assert comparison["tolerance"] == LIMITS[name] and comparison["conclusion"] == "pass"
            assert source["tail_relative_limit"] == TAIL_RTOL
            assert comparison["expected"] == numbers(name, source["reference_outputs"])
            assert comparison["observed"] == numbers(name, out)
        assert not pending
    assert seen == lib.METHODS.keys()
