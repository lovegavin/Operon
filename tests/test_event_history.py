"""Right-censored event histories checked under docs/protocol/operator.md."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
import subprocess

import pytest

from operonsi.capsules import documentation, interpreter, validation
from scripts import build_event_history_library as lib
from scripts.verify_operator_assets import operators

NAME = "nelson_aalen"
KEY = lib.LIBRARY["name"], lib.LIBRARY["version"], "event_history." + NAME
TOLERANCE = 1e-12
PARAMS = dict(time_label="duration", event_label="event")


def table(pairs, transpose=False, axes=("sample", "feature"), names=("duration", "event")):
    a, b = axes
    n = len(pairs)
    rows = [[e, i if i % 2 else None, t] for i, (t, e) in enumerate(pairs)]
    return dict(dims=list(axes[::-1] if transpose else axes),
                labels={a: {f"unit{i}": i for i in reversed(range(n))}, b: {names[0]: 2, "extra": 1, names[1]: 0}},
                data=[list(r) for r in zip(*rows, strict=True)] if transpose else rows,
                info={"missing_code": None, "unit": ["flag", "group", "days"], "lot": [i % 2 for i in range(n)],
                      "encoders": {a: {"lot": {"east": 0, "west": 1}}}, "auxiliary": "other"},
                axis_info={a: ["lot"], b: ["unit"]})


def extract(f, opts):
    a, b = opts.get("sample_dim", "sample"), opts.get("feature_dim", "feature")
    ids = sorted(f["labels"][a], key=f["labels"][a].get)
    i, j = [f["labels"][b][opts[k]] for k in ("time_label", "event_label")]
    rows = f["data"] if f["dims"][0] == a else list(zip(*f["data"], strict=True))
    return ids, [(r[i], r[j]) for r in rows]


def cases():
    ties = [(0, 1), (1, 1), (1, 0), (1, 1), (3, 0), (2, 1)]
    for label, pairs in [
        ("simultaneous", ties), ("reverse", ties[::-1]), ("one", [(1, 1)]),
        ("at_origin", [(0, 0), (0, 1), (0, 0), (1, 0)]), ("all_at_once", [(1, 1)] * 9),
        ("last_event", [(1, 0), (2, 0), (3, 1)]), ("early_event", [(1, 1), (2, 0), (3, 0)]),
        ("precise_times", [(1, 1), (1.000000000001, 0), (1.000000000002, 1), (2, 1)]),
        ("fractional", [(0.1, 1), (0.01, 0), (0.01, 1), (1.25, 1)]),
        ("missing", [(None, 0), (4, None), (None, None), (2, 1), (2, 1), (8, 0)]),
    ]:
        yield label, table(pairs), PARAMS.copy()
    yield "transpose", table(ties, transpose=True), PARAMS.copy()
    labels = ("时长,天", '事"件')
    yield "custom", table(ties, True, ("batch", "fields"), labels), dict(
        sample_dim="batch", feature_dim="fields", time_label=labels[0], event_label=labels[1])
    for j in range(4):
        n = (j+1)*22
        tied = [(1, int(i <= 2*j+3)) for i in range(n)] + [(2, 1)] * n
        yield f"ties_{j}", table(tied, transpose=bool(j % 2)), PARAMS.copy()
    for j in range(4):
        values = [(2**(-j-3)*i, int(i % 3 == 0)) for i in range(40+j*8)]
        yield f"scale_{j}", table(values[::-1], transpose=bool(j % 2)), PARAMS.copy()
    yield "tiny_times", table([(1e-18, 1), (1e-17, 0), (1e-16, 1)]), PARAMS.copy()
    yield "large_times", table([(1e16, 1), (2e16, 0), (3e16, 1)]), PARAMS.copy()
    yield "neighbors", table([(0, 0), (1, 0), (1+2**-52, 1), (2, 0)]), PARAMS.copy()
    unused = table(ties)
    unused["info"]["encoders"]["feature"] = {"extra": {"a": 1, "b": 3, "c": 5}}
    yield "unused_codes", unused, PARAMS.copy()
    rng = random.Random(20270103)
    for i in range(40):
        pairs = [(i % 5, 1)]
        for j in range(6+i):
            time = rng.randrange(i % 9 + 2) / (1 + i % 4)
            pairs.append((None if j % 17 == 3 else time, None if j % 15 == 4 else rng.randrange(2)))
        rng.shuffle(pairs)
        yield f"sim_{i}", table(pairs, i % 2 == 0), PARAMS.copy()


def negatives():
    f = table([(1, 0), (2, 1), (3, 0)])
    for key, x in [("negative", (-2, 1)), ("negative_dropped", (-1, None)), ("nonbinary", (1, 2)),
                   ("negative_status", (2, -1)), ("missing_invalid", (None, 3)), ("fraction", (2, 0.5)),
                   ("string", ("1", 0)), ("boolean", (3, False)), ("unsafe_integer", (2**53+1, 1))]:
        yield key, table([x, (3, 1), (5, 0)]), PARAMS.copy()
    yield "none", table([(1, 0), (2, 0)]), PARAMS.copy()
    yield "no_complete", table([(2, None), (None, 1)]), PARAMS.copy()
    for key, dims in [("short", ["sample"]), ("same", ["sample", "sample"]), ("extra", ["sample", "feature", "x"])]:
        yield key, {**f, "dims": dims}, PARAMS.copy()
    for key, labels in [("duplicate", {"a": 0, "b": 0, "c": 2}), ("gap", {"a": 0, "b": 1, "c": 3}),
                        ("bad", {"a": 0, "b": True, "c": 2}), ("blank", {"a": 0, "": 1, "c": 2})]:
        yield key, {**f, "labels": {**f["labels"], "sample": labels}}, PARAMS.copy()
    for key, data in [("empty", []), ("jagged", [*f["data"][:2], [1, 2]]), ("no_columns", [[]])]:
        yield key, {**f, "data": data}, PARAMS.copy()
    for key, axis in [("conflict", {"sample": ["method"]}), ("unknown", {"sample": ["x"]}),
                      ("axis", {"invalid": []}), ("twice", {"sample": ["lot", "lot"]})]:
        yield key, {**f, "axis_info": axis}, PARAMS.copy()
    yield "absent", {**f, "info": {}}, PARAMS.copy()
    for key, info in [
        ("marker", {"missing_code": -1}), ("misaligned", {"unit": ["x"]}), ("no_text", {"representation": ""}),
        ("encoded", {"encoders": {"feature": {"event": {"observed": 1}}}}), ("transform", {"transform": "zscore"}),
        ("extra_rank", {"normal_score": False}), ("stray_bound", {"upper": 42}), ("ploidy", {"ploidy": 2}),
    ]:
        yield key, {**f, "info": {**f["info"], **info}}, PARAMS.copy()
    for key, opts in [("same_column", {"time_label": "event"}), ("no_column", {"time_label": "unobserved"}),
                      ("same_dims", {"sample_dim": "feature"}), ("output", {"output": "name"}),
                      ("invalid", {"event_label": 5})]:
        yield key, f, {**PARAMS, **opts}
    yield "required", f, {"time_label": "duration"}
    for key, target in [("unknown_target", "missing"), ("time_encoder", "duration")]:
        bad = deepcopy(f)
        bad["info"]["encoders"]["feature"] = {target: {"a": 1}}
        yield key, bad, PARAMS.copy()
    yield "bad_marker", {**f, "info": {**f["info"], "missing_code": False}}, PARAMS.copy()
    yield "sequence", {**f, "info": {**f["info"], "alphabet": "other"}}, PARAMS.copy()


def target(f, opts, keep, times, values):
    ids, pairs = extract(f, opts)
    assert keep == [i for i, pair in enumerate(pairs) if None not in pair]
    assert times == sorted({pairs[i][0] for i in keep}) and len(times) == len(values)
    labels = {}
    for i, x in enumerate(times):
        s = repr(float(x))
        labels[s.removesuffix(".0") if abs(x) < 1e16 else s] = i
    assert len(labels) == len(times) and list(map(float, labels)) == times
    for t, row in zip(times, values, strict=True):
        assert row[0] == sum(pairs[i][0] >= t for i in keep)
        assert row[1] == sum(pairs[i] == (t, 1) for i in keep)
    return dict(form=dict(data=values, dims=["time", "statistic"], axis_info={}, info={"missing_code": None},
                     labels={"time": labels, "statistic": {"n_risk": 0, "n_event": 1, "cumhaz": 2, "se": 3}}),
                summary=dict(n=len(keep), n_events=sum(r[1] for r in values), n_times=len(times), times=times,
                             cumhaz=[r[2] for r in values], retained_ids=[ids[i] for i in keep],
                             dropped_ids=[item for i, item in enumerate(ids) if i not in keep],
                             time_label=opts["time_label"], event_label=opts["event_label"], ties="sequential"))


def direct(f, opts):
    import lifelines

    ids, pairs = extract(f, opts)
    keep = [i for i, p in enumerate(pairs) if None not in p]
    t, e = zip(*(pairs[i] for i in keep), strict=True)
    fit = lifelines.NelsonAalenFitter(nelson_aalen_smoothing=True).fit(t, event_observed=e)
    times = sorted(set(t))
    rows = []
    for x in times:
        rec = fit.event_table.loc[x]
        rows.append([int(rec["at_risk"]), int(rec["observed"]),
                     float(fit.cumulative_hazard_.loc[x].iloc[0]), math.sqrt(float(fit._cumulative_sq.loc[x]))])
    return target(f, opts, keep, list(map(float, times)), rows)


def rational(f, opts):
    _, pairs = extract(f, opts)
    keep = [i for i, p in enumerate(pairs) if None not in p]
    ordered = sorted((pairs[i][0], -pairs[i][1]) for i in keep)
    times = sorted({float(t) for t, _ in ordered})
    rows = []
    for t in times:
        risk = sum(x >= t for x, _ in ordered)
        count = ordered.count((t, -1))
        terms = [Fraction(1, len(ordered)-j) for j, (u, flag) in enumerate(ordered) if flag and u <= t]
        rows.append([risk, count, float(sum(terms)), math.sqrt(sum(y*y for y in terms))])
    return target(f, opts, keep, times, rows)


def survival(program, data):
    lines = []
    for name, (f, opts) in data.items():
        _, pairs = extract(f, opts)
        lines.append("\t".join([name, *["NA" if v is None else str(v) for r in pairs for v in r]]))
    script = Path(__file__).with_name("nelson_aalen_reference.R")
    proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script)], input="\n".join(lines)+"\n",
                          text=True, capture_output=True, timeout=90)
    assert not proc.returncode and not proc.stderr, proc.stderr
    records = proc.stdout.splitlines()
    version = records.pop(0).strip().split("\t")
    expected = {}
    for row in records:
        name, kept, *cells = row.split("\t")
        keep = [int(i)-1 for i in kept.split(",")]
        raw = list(map(float, cells))
        assert len(raw) % 5 == 0 and name not in expected
        values = [[int(raw[i+1]), int(raw[i+2]), raw[i+3], raw[i+4]] for i in range(0, len(raw), 5)]
        expected[name] = target(*data[name], keep, raw[::5], values)
    assert expected.keys() == data.keys()
    return version, expected


def compare(actual, expected):
    reference = deepcopy(expected)
    assert validation._difference(actual["form"]["data"], expected["form"]["data"]) <= TOLERANCE
    for i, (row, other) in enumerate(zip(actual["form"]["data"], reference["form"]["data"], strict=True)):
        assert row[:2] == other[:2] and type(row[0]) is type(row[1]) is int
        other[2:] = row[2:]
        reference["summary"]["cumhaz"][i] = row[2]
    assert reference == actual


def implementation():
    ns = {}
    exec(compile(lib.source(NAME), NAME, "exec"), ns)
    return ns["run"]


def test_event_risk_sets_and_rejections():
    run = implementation()
    for _, f, opts in cases():
        interpreter._validate_form(f)
        before = deepcopy([f, opts])
        result = run({"form": f}, opts)
        interpreter._validate_form(result["form"])
        compare(result, rational(f, opts))
        assert before == [f, opts]
    for _, f, opts in negatives():
        with pytest.raises(ValueError):
            run({"form": f}, opts)
    for bad in [math.inf, -math.inf, math.nan]:
        with pytest.raises(ValueError):
            run({"form": table([(1, 1), (bad, 0)])}, PARAMS)


def test_direct_lifelines():
    pytest.importorskip("lifelines")
    run = implementation()
    for _, f, opts in cases():
        compare(run({"form": f}, opts), direct(f, opts))


@pytest.mark.skipif(not os.getenv("OPERONSI_SURVIVAL_R"), reason="Requires R survival")
def test_direct_survival():
    data = {k: (f, o) for k, f, o in cases()}
    version, expected = survival(os.environ["OPERONSI_SURVIVAL_R"], data)
    assert len(version) == 2 and len(data) == 64
    run = implementation()
    for key, (f, o) in data.items():
        compare(run({"form": f}, o), expected[key])


def test_verified_event_history_material(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path / "again").read_bytes()
    entries = {m["operator_id"]: (m, files) for m, files in operators(wheel)}
    assert set(entries) == {"event_history." + name for name in lib.METHODS}
    meta, files = entries[KEY[-1]]
    assert files["operator.py"] == lib.source(NAME) and meta == lib.metadata(NAME)
    validation.check_files(KEY, (meta, lib.source(NAME).decode()), files)
    documentation.check(KEY, meta, files["operator.md"].decode(), {})
    assert sha256(files["validation.json"]).hexdigest() == lib.MEASUREMENTS[NAME]
    saved = json.loads(files["validation.json"])["cases"]
    assert len(saved) == 64
    active = {k: (f, o) for k, f, o in cases()}
    run = implementation()
    for row in saved:
        req = row["input"]
        f, opts = active.pop(req["key"])
        assert f == req["form"] and opts == row["parameters"]
        actual = run({"form": f}, opts)
        assert req["observed_outputs"] == actual and row["observed"] == actual["form"]["data"]
        assert row["expected"] == req["reference_outputs"]["form"]["data"]
        assert row["tolerance"] == TOLERANCE and row["conclusion"] == "pass"
        compare(actual, req["reference_outputs"])
        compare(actual, rational(f, opts))
    assert not active
