"""Check competing risks and time grids under docs/protocol/operator.md."""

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
from scripts import build_competing_risks_library as lib
from scripts.verify_operator_assets import operators

LIMIT = 5e-14
NAME = "cumulative_incidence"
PARAMS = dict(time_label="duration", event_label="event")
DATASETS = ("cap_voltage", "cap_temperature", "motor", "fan", "brake")
TIES = [(1, 1, 0), (1, 2, 1), (1, 0, 0), (2, 1, 1), (3, 0, 0), (4, 1, 1)]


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
        ("ties", TIES, {}), ("reverse", TIES[::-1], {}),
        ("all_target", [(t, 1, 0) for t in range(1, 11)], {}),
        ("all_competing", [(t, 2, 0) for t in range(1, 11)], {}),
        ("all_censored", [(t, 0, 1) for t in range(1, 11)], {}),
        ("single", [(1, 1, 0)], {}), ("only_censor", [(1, 0, 0)], {}),
        ("maximal", [(2, x, 0) for x in [1, 1, 1, 2, 2, 2, 2]], {}),
        ("censor_first", [(1, 0, 1), (2, 2, 1), (3, 1, 0)], {}),
        ("dropped", [*TIES, (None, 1, 1), (3, None, 0), (None, None, 0)], {}),
        ("unused_missing", [(t, e, None) for t, e, _ in TIES], {}),
        ("near", [(1, 1, 1), (math.nextafter(1, 2), 2, 0), (2, 1, 1), (3, 1, 0)], {}),
        ("before", TIES, {"horizon": 0.375}), ("equals", TIES, {"horizon": 1}),
        ("between", TIES, {"horizon": 2.25}), ("beyond", TIES, {"horizon": 5}),
        ("groups", TIES, {"group_label": "arm"}),
        ("subset", TIES, {"group_label": "arm", "groups": '["1"]'}),
        ("by_code", TIES, {"group_label": "lot"}),
        ("order", TIES, {"group_label": "arm", "groups": '["1","0"]'}),
        ("unobserved", [(1, 1, 0), (2, 0, 0), (3, 2, 1), (4, 1, 1)], {"group_label": "arm"}),
        ("completed", [(1, 1, 0), (2, 2, 0), (3, 2, 1), (4, 1, 1)], {"group_label": "arm"}),
        ("swapped", TIES, {"event_of_interest": 2, "competing_event": 1}),
        ("codes", [(1, 7, 0), (1, -3, 0), (2, 0, 0), (3, -3, 0)], {"event_of_interest": -3, "competing_event": 7}),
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
    for name, lo, hi in [
        ("tiny", math.ulp(0.0), math.ulp(0.0)*2),
        ("large", float(2**53), float(2**53+2)),
        ("near_ten", 1.23456789001, 1.23456789002),
        ("wide", 1e-250, 1e250),
    ]:
        yield name, table([(lo, 1, 0), (lo, 0, 0), (hi, 2, 0)]), PARAMS.copy()
    rng = random.Random(2027010247)
    for i in range(64):
        n = 1 + i % 4
        rows = [(j + 4, j % 3, j - 2) for j in range(n)]
        for j in range(i + 5):
            t = rng.randrange(1, 18) / 4 if i % 2 else rng.random() * 8
            rows.append((None if j % 13 == 2 else t, None if j % 17 == 4 else rng.randrange(3), rng.randrange(n) - 2))
        rng.shuffle(rows)
        params = PARAMS.copy()
        if i % 3:
            params["group_label"] = "arm"
        if i % 4:
            params["horizon"] = [0, 0.5, 1.75, 3][i % 4]
        yield f"grid_{i}", table(rows, i % 2 == 0), params


def negatives():
    for value in ("scaled", "impute", "log_transform", "rank", "counts", "zscore"):
        f = table(TIES)
        f["form"]["info"]["representation"] = value
        yield "representation_" + value, f, PARAMS.copy()
    for name, x in [
        ("negative", (-1, 0, 1)), ("third", (1, 3, 0)), ("half", (2, 0.5, 3)),
        ("negative_event", (2, -1, 1)), ("invalid_incomplete", (None, 3, 0)), ("negative_missing", (-4, None, 3)),
        ("inexact", (2**53 + 1, 1, 1)), ("string", (2, "yes", 0)), ("boolean", (1, True, 1)),
        ("false_time", (False, 0, 1)), ("bad_unused", (None, None, 2**53+1)),
    ]:
        yield name, table([*TIES, x]), PARAMS.copy()
    for i, x in enumerate([0, -1, "1", True, None, 2**53 + 1]):
        yield "bad_horizon_"+str(i), table(TIES), dict(PARAMS, horizon=x)
    for field in ("event_of_interest", "competing_event"):
        same = 2 if field == "event_of_interest" else 1
        for i, x in enumerate([0, same, "5", True, 1.0, 2.5, None, 2**53 + 1]):
            yield field+"_"+str(i), table(TIES), {**PARAMS, field: x}
    for i, x in enumerate(['["a"]', '["0","0"]', '[""]', "[0]", "[]", "{", "{}", "null", "true", '"0"', None, True, ["0"]]):
        yield "groups_"+str(i), table(TIES), dict(PARAMS, group_label="arm", groups=x)
    for i, row in enumerate([(0, 0, 0), (0, 1, 0), (1, 1.00000001, 0), (1, 1e-12, 1)]):
        yield "invalid_value_"+str(i), table([*TIES, row]), PARAMS.copy()
    for i, x in enumerate(["", " ", "not_here", 3, "duration", "event", None, "unit"]):
        yield "bad_group_"+str(i), table(TIES), dict(PARAMS, group_label=x)
    for i, x in enumerate([None, 0.5]):
        yield "group_cell_"+str(i), table([*TIES, (2, 1, x)]), dict(PARAMS, group_label="arm")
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
    labels = json.loads(opts["groups"]) if "groups" in opts else sorted({g for _, _, g in rows})
    complete = [i for i, (t, e, _) in enumerate(rows) if t is not None and e is not None]
    grouped = {g: [(float(rows[i][0]), int(rows[i][1])) for i in complete if rows[i][2] == g] for g in labels}
    statuses = {0: 0, opts.get("event_of_interest", 1): 1, opts.get("competing_event", 2): 2}
    selected = {g: [(t, statuses[e]) for t, e in data] for g, data in grouped.items()}
    return ids, rows, selected, complete


def exact(rows):
    # Independent inverse probability of censoring weights with events first at ties.
    probability = Fraction(1)
    total = [Fraction(0), Fraction(0)]
    curve = {}
    for t in sorted({time for time, _ in rows}):
        at = [event for time, event in rows if time == t]
        risk = sum(time >= t for time, _ in rows)
        for j in (1, 2):
            total[j-1] += Fraction(at.count(j), len(rows)) / probability
        curve[t] = [float(1-sum(total)), *map(float, total)]
        if at.count(0):
            probability *= 1-Fraction(at.count(0), risk-len(at)+at.count(0))
    return curve


def assemble(f, opts, curves):
    ids, rows, groups, complete = partition(f, opts)
    assert list(groups) == list(curves)
    times = sorted({0.0} | {t for obs in groups.values() for t, e in obs if e and t <= opts.get("horizon", math.inf)})
    limits = {g: max(t for t, _ in obs) for g, obs in groups.items()}
    data = [[] for _ in times]
    for g, obs in groups.items():
        values = curves[g]
        expected = exact(obs)
        assert values.keys() == expected.keys()
        for time, row in values.items():
            assert len(row) == 3 and abs(math.fsum(row)-1) <= LIMIT
            assert all(abs(x-y) <= LIMIT for x, y in zip(row, expected[time], strict=True))
        for i, t in enumerate(times):
            if t > limits[g] and expected[limits[g]][0] > 0:
                data[i].append(None)
            else:
                last = max((v for v in values if v <= t), default=None)
                data[i].append(values[last][1] if last is not None else 0.0)
    labels = [str(int(t)) if t <= 2**53 and t % 1 == 0 else str(t) for t in times]
    assert len(set(labels)) == len(labels) and list(map(float, labels)) == times
    form = dict(dims=["time", "group"], axis_info={}, info={"missing_code": None}, data=data,
                labels=dict(time={x: i for i, x in enumerate(labels)}, group={g: i for i, g in enumerate(groups)}))
    log = dict(groups=list(groups), times=times, horizon=opts.get("horizon"), n_samples=len(complete),
               n_times=len(times), followup=limits, event_of_interest=opts.get("event_of_interest", 1),
               competing_event=opts.get("competing_event", 2),
               retained_ids=[ids[i] for i in complete if rows[i][2] in groups],
               dropped_ids=[x for i, x in enumerate(ids) if i not in complete],
               unselected_ids=[ids[i] for i in complete if rows[i][2] not in groups])
    return dict(form=form, summary=log)


def independent(f, opts):
    import numpy as np
    from statsmodels.duration.survfunc import CumIncidenceRight

    curves = {}
    for g, rows in partition(f, opts)[2].items():
        t, e = zip(*rows, strict=True)
        fit = CumIncidenceRight(np.array(t), np.array(e), freq_weights=np.ones(len(t)))
        assert len(fit.cinc) == max(e)
        curves[g] = {}
        for i, time in enumerate(fit.times):
            probs = [float(values[i]) for values in fit.cinc]
            curves[g][float(time)] = [1-math.fsum(probs), *probs, *([0.0]*(2-len(probs)))]
    return assemble(f, opts, curves)


def numbers(result):
    return [x for row in result["form"]["data"] for x in row if x is not None]


def compare(f, opts, obs, expected):
    assert obs["summary"] == expected["summary"] and obs.keys() == expected.keys()
    got, target = obs["form"], expected["form"]
    assert {**got, "data": None} == {**target, "data": None}
    assert [[x is None for x in row] for row in got["data"]] == [[x is None for x in row] for row in target["data"]]
    assert len(got["data"]) == len(got["labels"]["time"])
    assert [float(k) for k in sorted(got["labels"]["time"], key=got["labels"]["time"].get)] == obs["summary"]["times"]
    for column in zip(*got["data"], strict=True):
        valid = [x for x in column if x is not None]
        assert valid and list(column) == valid + [None]*(len(column)-len(valid))
        assert valid[0] == 0 and all(0 <= a <= b+LIMIT <= 1+2*LIMIT for a, b in zip(valid, valid[1:]))
    errors = [abs(x-y) for x, y in zip(numbers(obs), numbers(expected), strict=True)]
    return dict(max_abs=max(errors), checked=len(errors), missing=sum(row.count(None) for row in got["data"]))


def check(delta):
    assert delta["max_abs"] <= LIMIT and delta["checked"] > 0


def original(raw):
    for line in raw.decode().splitlines():
        k, *data = line.split("\t")
        values = iter(map(float.fromhex, data))
        rows = list(zip(values, values, values, strict=True))
        yield "source_"+k, table(rows, k == "motor"), dict(PARAMS, group_label="arm")


def direct(program, fixtures):
    lines = []
    expected, groups = {}, {}
    for k, (f, o) in fixtures.items():
        groups[k] = list(partition(f, o)[2])
        for i, records in enumerate(partition(f, o)[2].values()):
            flat = [x for pair in records for x in pair]
            expected[k, i] = flat
            lines.append("\t".join([k, str(i), *(float(x).hex() for x in flat)]))
    script = Path(__file__).with_name("competing_risks_reference.R")
    proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script)],
                          text=True, input="\n".join(lines)+"\n", capture_output=True, timeout=120)
    assert proc.returncode == 0, (proc.stderr, proc.stdout[-220:])
    version, *results = proc.stdout.splitlines()
    assert len(results) == len(lines)
    output, modes = {k: {} for k in fixtures}, {k: [] for k in fixtures}
    for line in results:
        k, index, mode, echo, data = line.split("\t")
        i = int(index)
        assert i == len(output[k])
        values = expected[k, i]
        assert mode == ("AJ" if any(values[1::2]) else "no_events_KM")
        assert list(map(float.fromhex, echo.split(","))) == values
        records = iter(map(float.fromhex, data.split(",")))
        curve = {t: [s, a, b] for t, s, a, b in zip(records, records, records, records, strict=True)}
        output[k][groups[k][i]] = curve
        modes[k].append(mode)
    return version.split("\t"), {k: assemble(*fixtures[k], v) for k, v in output.items()}, modes


def implementation():
    scope = {}
    exec(compile(lib.source(NAME), NAME, "exec"), scope)
    return scope["run"]


def test_ties_followup_and_cause_switch():
    run = implementation()
    fixtures = {k: (f, o) for k, f, o in cases()}
    assert run(*fixtures["ties"])["form"]["data"] == [[0.0], [1/6], [7/18], [5/6]]
    for representation in ("raw", "table"):
        source = table(TIES)
        source["form"]["info"]["representation"] = representation
        assert run(source, PARAMS) == run(*fixtures["ties"])
    assert run(*fixtures["reverse"])["form"] == run(*fixtures["ties"])["form"]
    assert run(*fixtures["unobserved"])["form"]["data"][-1] == [None, 0.5]
    assert run(*fixtures["completed"])["form"]["data"][-1] == [0.5, 0.5]
    assert run(*fixtures["subset"])["summary"]["unselected_ids"] == ["01", "u,2", "u,4"]
    assert run(*fixtures["order"])["summary"]["groups"] == ["1", "0"]
    assert run(*fixtures["text"])["summary"]["groups"] == ["01", "1"]
    assert run(*fixtures["near"])["summary"]["times"][:3] == [0, 1, math.nextafter(1, 2)]
    assert run(*fixtures["before"])["form"]["data"] == [[0.0]]
    for f, o in fixtures.values():
        before = deepcopy([f, o])
        observed = run(f, o)
        assert before == [f, o]
        expected = assemble(f, o, {g: exact(rows) for g, rows in partition(f, o)[2].items()})
        check(compare(f, o, observed, expected))


def test_statsmodels_incidence_and_censoring_weights():
    pytest.importorskip("statsmodels")
    run = implementation()
    for k, f, o in cases():
        check(compare(f, o, run(f, o), independent(f, o)))


@pytest.mark.skipif(not os.getenv("OPERONSI_AJ_R"), reason="Requires R survival")
def test_survfit_competing_risks():
    program = os.environ["OPERONSI_AJ_R"]
    script = Path(__file__).with_name("competing_risks_reference.R")
    raw = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(script), "--args", "data"])
    fixtures = {k: (f, o) for k, f, o in [*cases(), *original(raw)]}
    version, results, modes = direct(program, fixtures)
    assert len(results) == 101 and modes["all_censored"] == ["no_events_KM"]
    run = implementation()
    for key, (f, o) in fixtures.items():
        check(compare(f, o, run(f, o), results[key]))


def test_invalid_incidence_inputs():
    run = implementation()
    rejected = set()
    for key, f, opts in negatives():
        before = deepcopy([f, opts])
        with pytest.raises(ValueError):
            run(f, opts)
        assert [f, opts] == before and key not in rejected
        rejected.add(key)
    assert len(rejected) == 173
    for col, value in product(range(4), [math.nan, math.inf, -math.inf]):
        f = table(TIES)
        f["form"]["data"][2][col] = value
        with pytest.raises(ValueError, match="finite"):
            run(f, PARAMS)


def test_incidence_wheel(tmp_path):
    wheel = lib.build(tmp_path)
    (meta, files), = operators(wheel)
    assert meta == lib.metadata(NAME)
    key = (lib.LIBRARY["name"], lib.LIBRARY["version"], "competing_risks."+NAME)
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
    assert len(seen) == 192 and set(seen.values()) == {1}
