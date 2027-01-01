"""Check pair classification, metadata and numeric ties under docs/protocol/operator.md."""

from collections import Counter
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from itertools import combinations, product
import json
import math
import os
from pathlib import Path
import random
import subprocess

import pytest

from operonsi.capsules import interpreter, validation
from scripts import build_concordance_library as lib
from scripts.verify_operator_assets import operators

LIMIT = 2e-15
NAME = "concordance_index"
PARAMS = dict(time_label="duration", event_label="event", risk_label="risk")
FIELDS = ("concordant", "discordant", "tied_risk", "tied_time", "tied_both")
DATASETS = ("cap_voltage", "cap_temperature", "motor", "fluid", "brake")
TIES = [(1, 1, 5), (1, 0, 5), (2, 1, 3), (2, 1, 3), (3, 0, 4), (4, 1, 1)]


def table(rows, transpose=False, axes=("sample", "feature"), names=("duration", "event", "risk")):
    a, b = axes
    n = len(rows)
    data = [[r, i % 2 if i % 3 else None, e, t] for i, (t, e, r) in enumerate(rows)]
    labels = {a: {("01" if i == 0 else "1" if i == 1 else f"u,{i}"): i for i in reversed(range(n))},
              b: {names[1]: 2, names[0]: 3, names[2]: 0, "extra": 1}}
    return {"form": dict(dims=[b, a] if transpose else [a, b], labels=labels,
                         data=[list(c) for c in zip(*data, strict=True)] if transpose else data,
                         info={"missing_code": None, "unit": ["index", "other", "flag", "time"],
                               "lot": [i % 2 for i in range(n)], "encoders": {a: {"lot": {"a": 0, "b": 1}}},
                               "other": "additional field"},
                         axis_info={a: ["lot"], b: ["unit"]})}


def cases():
    close = math.nextafter(1, 2)
    for name, points in [
        ("simultaneous", TIES), ("reversed", TIES[::-1]), ("opposite", [(t, e, -r) for t, e, r in TIES]),
        ("constant", [(t, e, 1) for t, e, r in TIES]), ("one_time", [(1, e, r) for t, e, r in TIES]),
        ("best", [(t, 1, -t) for t in range(1, 7)]), ("worst", [(t, 1, t) for t in range(1, 7)]),
        ("single_pair", [(1, 0, 1), (2, 0, 2), (3, 1, 1), (3, 0, 3)]),
        ("dropped", [*TIES, (None, 1, 0), (0.1, None, 4), (3, 1, None), (None, None, None)]),
        ("near_time", [(1, 1, 3), (close, 1, 2), (2, 1, 2), (2, 0, 3)]),
        ("near_risk", [(1, 1, close), (2, 1, 1), (2, 0, 1), (4, 1, math.nextafter(1, 0))]),
        ("exact_integers", [(2**53 + i, 1, 2**53 - i) for i in range(0, 10, 2)]),
        ("small_risks", [(i + 1, 1, x) for i, x in enumerate([5e-324, 0.0, -0.0, -5e-324, -1e-323])]),
        ("large_risks", [(i + 1, 1, x) for i, x in enumerate([1.79e308, 0.0, -1.79e308, 0.0])]),
        ("fractional", [(0.1, 1, 10), (0.3, 0, 2), (0.1+0.2, 1, 4), (4.1, 1, 1)]),
    ]:
        yield name, table(points), PARAMS.copy()
    yield "transpose", table(TIES, True), PARAMS.copy()
    names = ("时间,周", '事"件', "指标")
    yield "custom", table(TIES, True, ("item", "field"), names), dict(
        sample_dim="item", feature_dim="field", time_label=names[0], event_label=names[1], risk_label=names[2])
    extra = table(TIES)
    extra["form"]["info"]["encoders"]["feature"] = {"extra": {"yes": 1, "no": 0}}
    yield "unselected_encoding", extra, PARAMS.copy()
    rng = random.Random(20270102)
    for i in range(64):
        points = [(1, 1, i % 4), (1, 0, -2), (2, 0, 1), (3, 1, 0)]
        for j in range(5 + i):
            t = (1 + rng.randrange(2 + i % 14)) / 4
            score = rng.randrange(-4, 5) if i % 2 else rng.uniform(-2, 2)
            points.append((None if j % 17 == 3 else t, None if j % 13 == 5 else rng.randrange(2),
                           None if j % 11 == 1 else score))
        rng.shuffle(points)
        yield f"grid_{i}", table(points, i % 2 == 0), PARAMS.copy()


def negatives():
    for name, x in [
        ("zero", (0, 1, 1)), ("negative", (-1, 0, 1)), ("nonbinary", (1, 2, 0)), ("half", (2, 0.5, 3)),
        ("negative_event", (2, -1, 1)), ("invalid_incomplete", (None, 2, 0)), ("negative_missing", (-4, None, 3)),
        ("bad_risk", (2, 0, 2**53+1)), ("bad_time", (2**53+1, 1, 9)), ("string", (2, 1, "0")),
        ("boolean", (1, True, 1)), ("false_risk", (1, 0, False)), ("bad_dropped", (None, None, 2**53+1)),
    ]:
        yield name, table([*TIES, x]), PARAMS.copy()
    for name, x in [
        ("few", TIES[:3]), ("incomplete", [*TIES[:3], (5, 1, None)]), ("empty", [(None, None, None)]*5),
        ("censored", [(1, 0, 1)]*4), ("same_time_events", [(1, 1, i) for i in range(5)]),
        ("last", [(1, 0, 1)]*3 + [(2, 1, 3)]),
    ]:
        yield name, table(x), PARAMS.copy()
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
        *[{"feature": {k: {"no": 0, "yes": 1}}} for k in ("duration", "event", "risk", "absent")],
    ]):
        yield "encoder_"+str(i), {"form": {**f, "info": {**f["info"], "encoders": enc}}}, PARAMS.copy()
    for k in PARAMS:
        yield "absent_"+k, {"form": f}, {a: v for a, v in PARAMS.items() if a != k}
    for k in [*PARAMS, "sample_dim", "feature_dim"]:
        for i, option in enumerate(["", " ", 1, "bad", "risk" if k != "risk_label" else "event"]):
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
    return ids, [tuple(row[i] for i in picks) for row in rows]


def usable(inputs, opts):
    ids, triples = extract(inputs, opts)
    kept = [(k, x) for k, x in zip(ids, triples, strict=True) if None not in x]
    dropped = [k for k, x in zip(ids, triples, strict=True) if None in x]
    return [k for k, _ in kept], dropped, [x for _, x in kept]


def enumerate_pairs(rows):
    counts = Counter()
    for first, second in combinations(rows, 2):
        (t, e, r), (u, d, s) = sorted((first, second), key=lambda row: (row[0], -row[1]))
        if not e:
            continue
        if t == u and d:
            counts["tied_both" if r == s else "tied_time"] += 1
        else:
            counts["tied_risk" if r == s else "concordant" if r > s else "discordant"] += 1
    return [counts[k] for k in FIELDS]


def target(inputs, opts, score, counts):
    ids, lost, rows = usable(inputs, opts)
    assert len(ids) == len(rows) >= 4 and counts == enumerate_pairs(rows)
    den = sum(counts[:3])
    exact = float(Fraction(2*counts[0]+counts[2], 2*den))
    assert abs(score-exact) <= LIMIT
    ne = int(sum(x[1] for x in rows))
    return {"form": dict(data=[[score], [len(ids)], [ne]], dims=["metric", "value"],
                         labels={"metric": {"C-index": 0, "n": 1, "events": 2}, "value": {"value": 0}},
                         info={"missing_code": None}, axis_info={}),
            "summary": dict(c_index=score, n_samples=len(rows), n_events=ne, retained_ids=ids, dropped_ids=lost,
                            comparable=den, **dict(zip(FIELDS, counts, strict=True)))}


def independent(inputs, opts):
    from lifelines.utils import concordance_index

    _, _, rows = usable(inputs, opts)
    times, flags, risks = zip(*rows, strict=True)
    score = float(concordance_index(times, [-r for r in risks], flags))
    return target(inputs, opts, score, enumerate_pairs(rows))


def numbers(result):
    return [r[0] for r in result["form"]["data"]] + [result["summary"][k] for k in FIELDS]


def compare(inputs, opts, observed, expected):
    values = numbers(observed)
    assert observed == target(inputs, opts, values[0], values[3:])
    assert all(type(v) is int for v in values[1:])
    ref = deepcopy(expected)
    error = abs(values[0] - ref["summary"]["c_index"])
    ref["form"]["data"][0][0] = ref["summary"]["c_index"] = values[0]
    assert observed == ref
    return {"max_abs": error, "count_delta": [x-y for x, y in zip(values[1:], numbers(expected)[1:], strict=True)]}


def check(delta):
    assert delta["max_abs"] <= LIMIT and not any(delta["count_delta"])


def original(raw):
    for line in raw.decode().splitlines():
        k, *data = line.split("\t")
        values = iter(map(float.fromhex, data))
        rows = list(zip(values, values, values, strict=True))
        yield "source_"+k, table(rows, k == "motor"), PARAMS.copy()


def direct(program, fixtures):
    lines = []
    for key, (f, opts) in fixtures.items():
        _, rows = extract(f, opts)
        lines.append("\t".join([key, *["NA" if x is None else float(x).hex() for r in rows for x in r]]))
    script = Path(__file__).with_name("concordance_reference.R")
    proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script)],
                          text=True, input="\n".join(lines)+"\n", capture_output=True, timeout=120)
    assert not proc.returncode and not proc.stderr, proc.stderr
    stdout = proc.stdout.splitlines()
    version = stdout.pop(0).split("\t")
    output, formula = {}, {}
    for line in stdout:
        k, read, retained, computed, standard, nofix = line.split("\t")
        f, opts = fixtures[k]
        ids, obs = extract(f, opts)
        raw = [None if x == "NA" else float.fromhex(x) for x in read.split(",")]
        assert raw == [x for row in obs for x in row]
        assert [ids[int(i)-1] for i in retained.split(",")] == usable(f, opts)[0]
        value, *counts = computed.split(",")
        assert k not in output
        output[k] = target(f, opts, float.fromhex(value), list(map(int, counts)))
        formula[k] = {"timefix_true": standard, "timefix_false": nofix, "concordancefit": computed}
    assert output.keys() == fixtures.keys()
    return version, output, formula


def implementation():
    scope = {}
    exec(compile(lib.source(NAME), NAME, "exec"), scope)
    return scope["run"]


def test_all_four_observation_tie_patterns():
    run = implementation()
    alphabet = list(product([1, 2], [0, 1], [-1, 1]))
    totals = Counter()
    for rows in product(alphabet, repeat=4):
        counts = enumerate_pairs(rows)
        denominator = sum(counts[:3])
        inputs = table(rows)
        if not denominator:
            with pytest.raises(ValueError, match="No comparable"):
                run(inputs, PARAMS)
            totals["undefined"] += 1
            continue
        expected = float(Fraction(2*counts[0]+counts[2], 2*denominator))
        assert run(inputs, PARAMS) == target(inputs, PARAMS, expected, counts)
        totals["returned"] += 1
    assert totals == {"returned": 3584, "undefined": 512}


def test_direct_lifelines_and_exact_counts():
    pytest.importorskip("lifelines")
    run = implementation()
    assert len(list(cases())) == 82
    for key, f, opts in cases():
        interpreter._validate_values(f, lib.metadata(NAME)["inputs"])
        before = deepcopy([f, opts])
        actual = run(f, opts)
        interpreter._validate_values(actual, lib.metadata(NAME)["outputs"])
        assert before == [f, opts]
        delta = compare(f, opts, actual, independent(f, opts))
        check(delta)
        assert delta["max_abs"] == 0, key
        assert actual["form"]["info"] == {"missing_code": None} and not actual["form"]["axis_info"]


@pytest.mark.skipif(not os.getenv("OPERONSI_SURVIVAL_R"), reason="Requires R survival")
def test_direct_concordancefit_with_exact_times():
    program = os.environ["OPERONSI_SURVIVAL_R"]
    script = Path(__file__).with_name("concordance_reference.R")
    raw = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(script), "--args", "data"])
    fixtures = {k: (f, o) for k, f, o in [*cases(), *original(raw)]}
    version, results, formula = direct(program, fixtures)
    assert len(results) == 87
    run = implementation()
    for key, (f, o) in fixtures.items():
        check(compare(f, o, run(f, o), results[key]))
    if version == ["4.3.3", "3.8.3"]:
        for field in ("timefix_true", "timefix_false"):
            assert {k for k, x in formula.items() if x[field] != x["concordancefit"]} == {
                "near_time", "exact_integers", "fractional"}
        assert results["near_time"]["summary"]["c_index"] == 0.5


def test_invalid_concordance_inputs():
    run = implementation()
    rejected = set()
    for key, f, opts in negatives():
        before = deepcopy([f, opts])
        with pytest.raises(ValueError):
            run(f, opts)
        assert [f, opts] == before and key not in rejected
        rejected.add(key)
    assert len(rejected) == 123
    for col, value in product(range(4), [math.nan, math.inf, -math.inf]):
        f = table(TIES)
        f["form"]["data"][2][col] = value
        with pytest.raises(ValueError, match="finite"):
            run(f, PARAMS)


def test_concordance_wheel(tmp_path):
    wheel = lib.build(tmp_path)
    (meta, files), = operators(wheel)
    assert meta == lib.metadata(NAME)
    key = (lib.LIBRARY["name"], lib.LIBRARY["version"], "concordance."+NAME)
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
    assert len(seen) == 164 and set(seen.values()) == {1}
