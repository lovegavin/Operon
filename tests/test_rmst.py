"""Check integrated survival and its uncertainty under docs/protocol/operator.md."""

from collections import Counter
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from itertools import product
import json
import math
import os
from pathlib import Path
import random
import subprocess

import pytest

from operonsi.capsules import validation
from scripts import build_restricted_mean_library as lib
from scripts.verify_operator_assets import operators

LIMIT = 2e-11
NAME = "rmst"
PARAMS = dict(time_label="duration", event_label="event")
FIELDS = ("rmst", "se", "ci_low", "ci_high", "n", "n_events")
DATASETS = ("cap_voltage", "cap_temperature", "motor", "fluid", "brake")
TIES = [(1, 1, 0), (1, 0, 1), (2, 1, 0), (2, 1, 1), (3, 0, 0), (4, 1, 1)]


def table(rows, transpose=False, axes=("sample", "feature"), names=("duration", "event", "arm")):
    a, b = axes
    n = len(rows)
    data = [[r, i % 2 if i % 3 else None, e, t] for i, (t, e, r) in enumerate(rows)]
    labels = {a: {("01" if i == 0 else "1" if i == 1 else f"u,{i}"): i for i in reversed(range(n))},
              b: {names[1]: 2, names[0]: 3, names[2]: 0, "extra": 1}}
    return {"form": dict(dims=[b, a] if transpose else [a, b], labels=labels,
                         data=[list(c) for c in zip(*data, strict=True)] if transpose else data,
                         info={"missing_code": None, "unit": ["code", "other", "flag", "time"],
                               "lot": [i % 2 for i in range(n)], "encoders": {a: {"lot": {"a": 0, "b": 1}}},
                               "other": "additional field"},
                         axis_info={a: ["lot"], b: ["unit"]})}


def cases():
    for name, rows, opts in [
        ("ties", TIES, {}), ("reverse", TIES[::-1], {}), ("all_events", [(t, 1, 1) for t in range(1, 11)], {}),
        ("all_censored", [(t, 0, 1) for t in range(1, 11)], {}),
        ("one", [(4, 1, 0)], {}), ("zero_time", [(0, 1, 0), (2, 1, 1), (2, 0, 1)], {}),
        ("ties_end", [(1, 1, 1), (5, 1, 0), (5, 1, 0)], {}),
        ("one_time", [(2, i % 2, 0) for i in range(7)], {}),
        ("censor_first", [(1, 0, 1), (2, 1, 1), (3, 0, 1)], {}),
        ("dropped", [*TIES, (None, 1, 1), (3, None, 0), (None, None, 0)], {}),
        ("unused_missing", [(t, e, None) for t, e, r in TIES], {}),
        ("near", [(1, 1, 1), (math.nextafter(1, 2), 0, 0), (2, 1, 1), (3, 1, 0)], {}),
        ("before", TIES, {"tau": 0.375}), ("equals", TIES, {"tau": 1}),
        ("between", TIES, {"tau": 2.25}), ("end", TIES, {"tau": 4}),
        ("groups", TIES, {"group_label": "arm"}), ("common", TIES, {"group_label": "arm", "tau": 2}),
        ("by_code", TIES, {"group_label": "lot"}), ("different_ci", TIES, {"confidence": 0.8}),
    ]:
        yield name, table(rows), {**PARAMS, **opts}
    yield "transpose", table(TIES, True), PARAMS.copy()
    names = ("时间,周", '事"件', "类别")
    yield "custom", table(TIES, True, ("item", "field"), names), dict(
        sample_dim="item", feature_dim="field", time_label=names[0], event_label=names[1], group_label=names[2])
    enc = table(TIES, True)
    enc["form"]["info"]["encoders"]["feature"] = {"arm": {"A,B": 0, "机组": 1}}
    yield "encoded", enc, dict(PARAMS, group_label="arm")
    text = table(TIES)
    text["form"]["info"]["lot"] = ["01", "1", "01", "1", "01", "1"]
    del text["form"]["info"]["encoders"]
    yield "text", text, dict(PARAMS, group_label="lot")
    rng = random.Random(202701021)
    for i in range(64):
        n = 1 + i % 4
        rows = [(j + 4, j % 2, j - 2) for j in range(n)]
        for j in range(i + 5):
            t = rng.randrange(0, 18) / 4 if i % 2 else rng.random() * 8
            rows.append((None if j % 13 == 2 else t, None if j % 17 == 4 else rng.randrange(2), rng.randrange(n) - 2))
        rng.shuffle(rows)
        params = dict(PARAMS, confidence=[0.9, 0.95, 0.99, 0.975, 0.5][i % 5])
        if i % 3:
            params["group_label"] = "arm"
        if i % 4:
            params["tau"] = [0, 0.5, 1.75, 3][i % 4]
        yield f"grid_{i}", table(rows, i % 2 == 0), params


def negatives():
    for name, x in [
        ("negative", (-1, 0, 1)), ("nonbinary", (1, 2, 0)), ("half", (2, 0.5, 3)),
        ("negative_event", (2, -1, 1)), ("invalid_incomplete", (None, 2, 0)), ("negative_missing", (-4, None, 3)),
        ("inexact", (2**53 + 1, 1, 1)), ("string", (2, "yes", 0)), ("boolean", (1, True, 1)),
        ("false_time", (False, 0, 1)), ("bad_unused", (None, None, 2**53+1)),
    ]:
        yield name, table([*TIES, x]), PARAMS.copy()
    for i, x in enumerate([0, -1, "1", True, None, 5, 2**53 + 1]):
        yield "bad_tau_"+str(i), table(TIES), dict(PARAMS, tau=x)
    for i, x in enumerate([0, 1, -1, 2, "0.95", False, None, 1e-22]):
        yield "bad_level_"+str(i), table(TIES), dict(PARAMS, confidence=x)
    for i, x in enumerate(["", " ", "not_here", 3, "duration", "event", None, "unit"]):
        yield "bad_group_"+str(i), table(TIES), dict(PARAMS, group_label=x)
    for i, x in enumerate([None, 0.5]):
        yield "group_cell_"+str(i), table([*TIES, (2, 1, x)]), dict(PARAMS, group_label="arm")
    yield "extrapolate", table(TIES), dict(PARAMS, group_label="arm", tau=3.5)
    yield "empty", table([(None, 1, 0)]*3), PARAMS.copy()
    yield "zero_end", table([(0, 1, 0)]*3), PARAMS.copy()
    yield "empty_group", table([*TIES, (None, 1, 3)]), dict(PARAMS, group_label="arm")
    for i, x in enumerate([None, True, "", 1]):
        obj = table(TIES)
        obj["form"]["info"].pop("encoders")
        obj["form"]["info"]["lot"] = [x] + ["y"]*5
        yield "group_ann_"+str(i), obj, dict(PARAMS, group_label="lot")
    for i, values in enumerate([{"x": 3}, {"x": 0, "y": 0}]):
        obj = table(TIES)
        obj["form"]["info"]["encoders"]["feature"] = {"arm": values}
        yield "group_mapping_"+str(i), obj, dict(PARAMS, group_label="arm")
    amb = table(TIES)
    amb["form"]["axis_info"]["sample"].append("arm")
    amb["form"]["info"]["arm"] = ["yes"]*6
    yield "ambiguous", amb, dict(PARAMS, group_label="arm")

    f = table(TIES)["form"]
    for k in f:
        yield "missing_"+k, {"form": {a: v for a, v in f.items() if a != k}}, PARAMS.copy()
    for k, v in [("extra_port", {"form": f, "second": f}), ("empty_port", {}), ("not_form", {"form": []})]:
        yield k, v, PARAMS.copy()
    for k, rows in enumerate([[], [[]], [[1, 2], [3]], [1], f["data"][:-1], f["data"] + [f["data"][0]]]):
        yield "shape_"+str(k), {"form": {**f, "data": rows}}, PARAMS.copy()
    for k, dims in enumerate([[], ["sample"], ["sample", "sample"], ["s", "d"], ["sample", "feature", "z"]]):
        yield "axes_"+str(k), {"form": {**f, "dims": dims}}, PARAMS.copy()
    for axis in f["dims"]:
        first, second, *_ = f["labels"][axis]
        for k, value in enumerate([0, True, -2, 42, 0.5, "0"]):
            obj = deepcopy(f)
            obj["labels"][axis][first] = value
            yield f"position_{axis}_{k}", {"form": obj}, PARAMS.copy()
        for k, value in enumerate(["", " ", "\0", second]):
            obj = deepcopy(f)
            labels = obj["labels"][axis]
            labels[value] = labels.pop(first)
            yield f"identifier_{axis}_{k}", {"form": obj}, PARAMS.copy()
    for k, x in enumerate([{}, {"sample": ["lot", "lot"]}, {"absent": []}, {"feature": ["unit", "bad"]},
                           {"sample": ["unit"]}, {"feature": ["missing_code"]}, {"sample": [12]}, {"sample": "lot"}]):
        yield "binding_"+str(k), {"form": {**f, "axis_info": x}}, PARAMS.copy()
    for k, v in [
        ("marker", {"missing_code": 0}), ("unit", {"unit": ["s"]}), ("lot", {"lot": [1]*5}),
        ("bad_code", {"lot": [2]*6}), ("nested", {"lot": [["a"]]*6}), ("blank", {"representation": ""}),
        ("descriptor", {"representation": 1}), ("alphabet", {"alphabet": "AC"}),
        ("ploidy", {"ploidy": 2}), ("transform", {"transform": "rank"}), ("method", {"method": "min"}),
        ("score", {"normal_score": False}), ("lower", {"lower": 0}), ("upper", {"upper": 99}),
    ]:
        yield k, {"form": {**f, "info": {**f["info"], **v}}}, PARAMS.copy()
    for i, enc in enumerate([
        [], {"s": {}}, {"sample": {"lot": {}}}, {"sample": {"lot": {"a": 0, "b": 0}}},
        {"sample": {"lot": {"a": 0, "b": True}}}, {"sample": {"lot": {"": 0, "b": 1}}},
        {"sample": {"01": {"a": 0}}}, {"feature": []},
        *[{"feature": {k: {"no": 0, "yes": 1}}} for k in ("duration", "event", "absent")],
    ]):
        yield "encoder_"+str(i), {"form": {**f, "info": {**f["info"], "encoders": enc}}}, PARAMS.copy()
    for k in PARAMS:
        yield "absent_"+k, {"form": f}, {a: v for a, v in PARAMS.items() if a != k}
    for k in [*PARAMS, "sample_dim", "feature_dim"]:
        for i, option in enumerate(["", " ", 1, "bad", "event" if k != "event_label" else "duration"]):
            yield f"option_{k}_{i}", {"form": f}, {**PARAMS, k: option}
    for k, opts in [("output", {"output": "target"}), ("axes_equal", {"sample_dim": "feature"}),
                    ("parameter", {"time": "risk"})]:
        yield k, {"form": f}, {**PARAMS, **opts}


def extract(inputs, opts):
    f = inputs["form"]
    a, b = opts.get("sample_dim", "sample"), opts.get("feature_dim", "feature")
    ids = sorted(f["labels"][a], key=f["labels"][a].get)
    picks = [f["labels"][b][opts[k]] for k in PARAMS]
    rows = f["data"] if f["dims"][0] == a else list(zip(*f["data"], strict=True))
    name = opts.get("group_label")
    if not name:
        groups = ["all"] * len(ids)
    else:
        if name in f["labels"][b]:
            groups = [row[f["labels"][b][name]] for row in rows]
            dim = b
        else:
            groups = f["info"][name]
            dim = a
        enc = f["info"].get("encoders", {}).get(dim, {}).get(name)
        if enc:
            groups = [next(label for label, code in enc.items() if code == x) for x in groups]
        elif dim == b:
            groups = [str(int(x)) for x in groups]
    return ids, [(row[picks[0]], row[picks[1]], g) for row, g in zip(rows, groups, strict=True)]


def partition(f, opts):
    ids, rows = extract(f, opts)
    labels = sorted({g for _, _, g in rows})
    good = [i for i, values in enumerate(rows) if None not in values]
    grouped = {g: [i for i in good if rows[i][2] == g] for g in labels}
    tau = opts.get("tau", min(max(rows[i][0] for i in indices) for indices in grouped.values()))
    return ids, rows, grouped, tau, opts.get("confidence", .95)


def target(f, opts, values):
    ids, rows, grouped, tau, level = partition(f, opts)
    valid = [k for k, row in zip(ids, rows, strict=True) if None not in row]
    lost = [k for k, row in zip(ids, rows, strict=True) if None in row]
    for row, indices in zip(values, grouped.values(), strict=True):
        assert row[4:] == [len(indices), sum(rows[i][1] for i in indices)]
    return dict(form=dict(dims=["group", "statistic"], axis_info={}, info={"missing_code": None}, data=values,
                          labels=dict(group={x: i for i, x in enumerate(grouped)},
                                      statistic={k: i for i, k in enumerate(FIELDS)})),
                summary=dict(tau=tau, confidence=level, groups=list(grouped), retained_ids=valid, dropped_ids=lost,
                             rmst={k: row[0] for k, row in zip(grouped, values, strict=True)}))


def exact(times, flags, tau):
    # Integrate the Kaplan-Meier covariance over pairs of intervals.
    cuts = sorted({Fraction(0), Fraction(tau), *(Fraction(t) for t in times if t < tau)})
    at, path = Fraction(1), []
    cov = Fraction(0)
    for a, b in zip(cuts, cuts[1:]):
        n = sum(t >= a for t in times)
        d = sum(int(e) for t, e in zip(times, flags, strict=True) if t == a)
        at *= Fraction(n-d, n)
        if d and n > d:
            cov += Fraction(d, n*(n-d))
        path.append(((b-a)*at, cov))
    mu = sum(x for x, _ in path)
    var = sum(x*y*min(h, k) for x, h in path for y, k in path)
    return mu, var


def independent(f, opts):
    from lifelines import KaplanMeierFitter
    from lifelines.utils import restricted_mean_survival_time
    from scipy.special import ndtri

    _, rows, grouped, tau, level = partition(f, opts)
    z = -float(ndtri((1-level)/2))
    values = []
    for ix in grouped.values():
        times = [rows[i][0] for i in ix]
        flags = [rows[i][1] for i in ix]
        km = KaplanMeierFitter().fit(times, event_observed=flags)
        mu = float(restricted_mean_survival_time(km, tau))
        area, var = exact(times, flags, tau)
        assert abs(mu-float(area)) <= LIMIT
        se = math.sqrt(float(var))
        values.append([mu, se, mu-z*se, mu+z*se, len(ix), int(sum(flags))])
    return target(f, opts, values)


def numbers(result):
    return [x for row in result["form"]["data"] for x in row]


def compare(f, opts, observed, expected):
    left, right = observed["form"]["data"], expected["form"]["data"]
    assert observed == target(f, opts, left) and expected == target(f, opts, right)
    assert all(type(v) is int for row in left for v in row[4:])
    diffs = [[abs(x-y) for x, y in zip(a, b, strict=True)] for a, b in zip(left, right, strict=True)]
    assert all(line[4:] == [0, 0] for line in diffs)
    return dict(max_abs=max(map(max, diffs)), by_group=diffs)


def check(delta):
    assert delta["max_abs"] <= LIMIT


def original(raw):
    for line in raw.decode().splitlines():
        k, *data = line.split("\t")
        values = iter(map(float.fromhex, data))
        rows = list(zip(values, values, values, strict=True))
        yield "source_"+k, table(rows, k == "motor"), dict(PARAMS, group_label="arm")


def direct(program, fixtures):
    lines = []
    expected = {}
    for k, (f, o) in fixtures.items():
        ids, rows, grouped, tau, level = partition(f, o)
        raw = [x for t, e, g in rows for x in (t, e, list(grouped).index(g))]
        sent = [o.get("tau"), level, *raw]
        lines.append("\t".join([k, *["NA" if x is None else float(x).hex() for x in sent]]))
        expected[k] = raw
    script = Path(__file__).with_name("rmst_reference.R")
    proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script)],
                          text=True, input="\n".join(lines)+"\n", capture_output=True, timeout=120)
    assert proc.returncode == 0, (proc.stderr, proc.stdout[-220:])
    version, *results = proc.stdout.splitlines()
    output, modes = {k: [] for k in fixtures}, {k: [] for k in fixtures}
    for line in results:
        k, cut, ci, group, mode, valid, echo, data = line.split("\t")
        ids, rows, grouped, tau, level = partition(*fixtures[k])
        assert float.fromhex(cut) == tau and float.fromhex(ci) == level
        assert int(group) == len(output[k])
        assert list(map(int, valid.split(","))) == [i+1 for i in list(grouped.values())[int(group)]]
        assert [None if x == "NA" else float.fromhex(x) for x in echo.split(",")] == expected[k]
        row = list(map(float.fromhex, data.split(",")))
        output[k].append(row[:4] + [int(x) for x in row[4:]])
        assert mode in ("summary", "before_first")
        modes[k].append(mode)
    return version.split("\t"), {k: target(*fixtures[k], v) for k, v in output.items()}, modes


def implementation():
    scope = {}
    exec(compile(lib.source(NAME), NAME, "exec"), scope)
    return scope["run"]


def test_reference_example_and_group_order():
    run = implementation()
    f = table([(1, 1, 0), (2, 1, 0), (3, 1, 0)])
    row, = run(f, PARAMS)["form"]["data"]
    assert row[0] == 2 and row[1] == pytest.approx(math.sqrt(2/9))
    text = next((inputs, opts) for key, inputs, opts in cases() if key == "text")
    obs = run(*text)
    assert obs["summary"]["groups"] == ["01", "1"] and obs["summary"]["tau"] == 3


def test_lifelines_and_exact_covariance():
    pytest.importorskip("lifelines")
    pytest.importorskip("scipy")
    run = implementation()
    for key, f, opts in cases():
        before = deepcopy([f, opts])
        out = run(f, opts)
        assert [f, opts] == before
        check(compare(f, opts, out, independent(f, opts)))


@pytest.mark.skipif(not os.getenv("OPERONSI_RMST_R"), reason="Requires R survival")
def test_survfit_restricted_means():
    program = os.environ["OPERONSI_RMST_R"]
    script = Path(__file__).with_name("rmst_reference.R")
    raw = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(script), "--args", "data"])
    fixtures = {k: (f, o) for k, f, o in [*cases(), *original(raw)]}
    version, results, modes = direct(program, fixtures)
    assert len(results) == 93 and "before_first" in modes["before"]
    run = implementation()
    for key, (f, o) in fixtures.items():
        check(compare(f, o, run(f, o), results[key]))



def test_invalid_rmst_inputs():
    run = implementation()
    rejected = set()
    for key, f, opts in negatives():
        before = deepcopy([f, opts])
        with pytest.raises(ValueError):
            run(f, opts)
        assert [f, opts] == before and key not in rejected
        rejected.add(key)
    assert len(rejected) == 144
    for col, value in product(range(4), [math.nan, math.inf, -math.inf]):
        f = table(TIES)
        f["form"]["data"][2][col] = value
        with pytest.raises(ValueError, match="finite"):
            run(f, PARAMS)


def test_subnormal_rounding_and_rescaled_intervals():
    from decimal import Decimal, localcontext

    run = implementation()
    for scale in (math.ulp(0.0), 1e-320):
        rows = [(t*scale, flag, 0) for t, flag, _ in TIES]
        times, flags, _ = zip(*rows, strict=True)
        area, variance = exact(times, flags, max(times))
        with localcontext() as ctx:
            ctx.prec = 110
            mu = Decimal(area.numerator) / area.denominator
            se = (Decimal(variance.numerator) / variance.denominator).sqrt()
            assert abs(Decimal(float(mu))-mu) > abs(mu)*Decimal("5e-13")
            assert abs(Decimal(float(se))-se) > abs(se)*Decimal("5e-13")
        for confidence in (0.5, 0.95, 0.99, math.nextafter(1, 0), 1e-12, 1e-15):
            opts = dict(PARAMS, confidence=confidence, tau=max(times))
            inputs = table(rows, transpose=True)
            before = deepcopy(inputs)
            with pytest.raises(ValueError, match="Insufficient binary64 precision"):
                run(inputs, opts)
            assert inputs == before
            scaled = table([(time/scale, flag, 0) for time, flag, _ in rows])
            ordinary = run(scaled, dict(opts, tau=opts["tau"]/scale))
            assert numbers(ordinary)[0] == float(area/Fraction(scale))
            assert numbers(ordinary)[1] == pytest.approx(math.sqrt(float(variance/Fraction(scale)**2)), rel=1e-14)
    # Exactly representable small durations with no events remain valid.
    unit = math.ulp(0.0)
    censored = table([(unit, 0, 0), (2*unit, 0, 0)])
    assert numbers(run(censored, PARAMS)) == [2*unit, 0, 2*unit, 2*unit, 2, 0]
    unresolved = table([(0, 1, 0), (unit, 1, 0)])
    with pytest.raises(ValueError, match="binary64"):
        run(unresolved, PARAMS)
    # Here the mean is representable and rounding the standard error loses precision.
    uncertain = table([(0, 1, 0), (2*unit, 1, 0)])
    with pytest.raises(ValueError, match="Insufficient binary64 precision"):
        run(uncertain, PARAMS)


def test_rmst_wheel(tmp_path):
    wheel = lib.build(tmp_path)
    (meta, files), = operators(wheel)
    assert meta == lib.metadata(NAME)
    key = (lib.LIBRARY["name"], lib.LIBRARY["version"], "restricted_mean."+NAME)
    validation.check_files(key, (meta, lib.source(NAME).decode()), files)
    assert sha256(files["validation.json"]).hexdigest() == lib.MEASUREMENTS[NAME]
    cases_by_name = {k: (f, o) for k, f, o in cases()}
    seen = Counter()
    run = implementation()
    for case in json.loads(files["validation.json"])["cases"]:
        req = case["input"]
        key = req["key"]
        f, opts = cases_by_name[key]
        assert f == {"form": req["form"]} and opts == case["parameters"]
        assert case["tolerance"] == LIMIT and case["conclusion"] == "pass"
        observed = run(f, opts)
        assert req["observed_outputs"] == observed and numbers(observed) == case["observed"]
        delta = compare(f, opts, observed, req["reference_outputs"])
        assert delta == req["comparison"] and case["deviation"] == delta["max_abs"]
        check(delta)
        seen[key, case["reference"]["implementation"]] += 1
    assert len(seen) == 176 and set(seen.values()) == {1}
