"""Check the unweighted log-rank comparisons under docs/protocol/operator.md."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from itertools import combinations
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


NAME = "logrank_test"
KEY = lib.LIBRARY["name"], lib.LIBRARY["version"], "event_history." + NAME
TOLERANCE = 2e-10
TAIL = 1e-9
PARAMS = dict(time_label="duration", event_label="event", group_label="arm")
EXAMPLE = [(0, 1, 0), (1, 1, 0), (1, 1, 1), (2, 0, 1)]
THREE = [*EXAMPLE, (2, 1, 2), (2, 0, 2), (5, 0, 2), (6, 1, 0), (2, 0, 1)]


def table(triples, transpose=False, axes=("sample", "feature"), codes=None):
    a, b = axes
    rows = [[e, i if i % 2 else None, g, t] for i, (t, e, g) in enumerate(triples)]
    enc = {a: {"lot": {"east": 0, "west": 1}}}
    if codes is not None:
        enc[b] = {"arm": codes}
    return dict(dims=list(axes[::-1] if transpose else axes),
                labels={a: {f"id{i}": i for i in reversed(range(len(rows)))},
                        b: {"duration": 3, "event": 0, "arm": 2, "extra": 1}},
                data=[list(r) for r in zip(*rows, strict=True)] if transpose else rows,
                info={"missing_code": None, "unit": ["flag", "index", "class", "days"],
                      "lot": [i % 2 for i in range(len(rows))], "encoders": enc, "auxiliary": "other"},
                axis_info={a: ["lot"], b: ["unit"]})


def cases():
    for label, triples in [
        ("known", EXAMPLE), ("reverse", EXAMPLE[::-1]), ("three", THREE),
        ("tied_deaths", [(1, 1, 0), (1, 1, 1), (1, 0, 0), (1, 0, 1)]),
        ("one_censored_arm", [(0, 1, 0), (1, 0, 1), (1, 0, 0), (2, 0, 1)]),
        ("fractional_codes", [(0, 0, -2.25), (1, 1, -2.25), (1, 1, 1.125), (2, 0, 1.125)]),
        ("close_times", [(1, 1, 1), (1.000000000001, 1, 0), (1, 0, 0), (2, 1, 1)]),
        ("missing", [*THREE, (None, 1, 0), (1, None, 1), (5, 0, None), (None, None, None)]),
        ("far_tail", [(i, 1, int(i >= 45)) for i in range(90)]),
    ]:
        yield label, table(triples), PARAMS.copy()
    yield "two_pairwise", table(EXAMPLE), dict(PARAMS, pairwise=True)
    yield "pairs", table(THREE), dict(PARAMS, pairwise=True)
    yield "transpose", table(THREE, True), dict(PARAMS, pairwise=True)
    codes = {'东,区': 0, '西"区': 1, '第三组': 2}
    yield "custom", table(THREE, True, ("subject", "fields"), codes), dict(
        PARAMS, sample_dim="subject", feature_dim="fields", pairwise=True, groups=json.dumps(list(codes)[::-1]))
    yield "encoded", table(THREE, codes=codes), dict(PARAMS, pairwise=True)
    yield "selected", table(THREE), dict(PARAMS, groups='["2","0"]')
    yield "merged", table(THREE, codes=codes), dict(
        PARAMS, group_map=json.dumps({'东,区': 'region', '西"区': 'region'}), groups='["第三组","region"]')
    yield "order", table(THREE), dict(PARAMS, pairwise=True, groups='["2","1","0"]')
    near = [(1, 1, 1), (1.000000000001, 1, 0), (2, 0, 0), (3, 1, 1)]
    yield "timefix", table(near), PARAMS.copy()
    yield "timefix_reversed", table(near[::-1], True), PARAMS.copy()
    yield "delayed_difference", table([(2, 1, 0), (2, 1, 1), (3, 0, 0), (9, 1, 1)]), PARAMS.copy()
    yield "six_groups", table([(t, int(t == 1 or t == 3+g), g) for g in range(6)
                               for t in range(1, 11)]), dict(PARAMS, pairwise=True)
    yield "group_filter", table(THREE), dict(PARAMS, groups='["merged","1"]',
                                            group_map='{"0":"merged","2":"merged"}')
    yield "unicode_names", table(THREE, codes={"一 组": 0, "B,C": 1, "C/D": 2}), dict(PARAMS, pairwise=True)
    yield "sparse_codes", table([(t, e, 2*g-8) for t, e, g in THREE], codes={"A": -8, "B": -6, "C": -4}), dict(
        PARAMS, pairwise=True)
    rng = random.Random(60703)
    for i in range(40):
        m = 2 + i % 4
        triples = [(0, 1, 0)] + [(10, 0, j) for j in range(m)] + [(1, 1, j) for j in range(m)]
        for j in range(7+i):
            time = rng.randrange(i % 11+2) / (1+i % 4)
            triples.append((None if j % 17 == 3 else time, None if j % 13 == 4 else rng.randrange(2),
                            None if j % 19 == 6 else rng.randrange(m)))
        rng.shuffle(triples)
        params = dict(PARAMS, pairwise=(i % 3 != 0))
        if i % 5 == 0:
            order = [str(j) for j in range(m)]
            rng.shuffle(order)
            params["groups"] = json.dumps(order)
        yield f"sim_{i}", table(triples, i % 2 == 0), params


def negatives():
    f = table(THREE)
    for key, x in [("negative", (-2, 1, 0)), ("negative_dropped", (-1, None, 1)),
                   ("nonbinary", (1, 2, 1)), ("negative_status", (2, -1, 0)), ("missing_invalid", (None, 3, 0)),
                   ("fraction", (2, 0.5, 2)), ("string", ("1", 0, 1)), ("boolean", (3, False, 0)),
                   ("unsafe_integer", (2**53+1, 1, 0)), ("bool_group", (1, 1, True))]:
        yield key, table([x, *THREE]), PARAMS.copy()
    for key, rows in [("no_event", [(0, 0, 1), (1, 0, 0)]), ("one_arm", [(0, 1, 1), (1, 0, 1)]),
                      ("no_complete", [(0, 1, None), (1, None, 0)]), ("tied_all", [(1, 1, 0), (1, 1, 1)]),
                      ("disjoint", [(0, 0, 1), (1, 1, 0), (2, 1, 2)])]:
        yield key, table(rows), PARAMS.copy()
    yield "pair_singular", table([(0, 1, 0), (1, 0, 1), (2, 0, 2)]), dict(PARAMS, pairwise=True)
    for key, dims in [("short", ["sample"]), ("same", ["sample", "sample"]), ("extra", ["sample", "feature", "x"])]:
        yield key, {**f, "dims": dims}, PARAMS.copy()
    for key, labels in [("duplicate", {"a": 0, "b": 0, "c": 2, "d": 3}), ("gap", {"a": 0}),
                        ("bad", {**f["labels"]["feature"], "event": False}),
                        ("blank", {"": 1, "duration": 3, "event": 0, "arm": 2})]:
        yield key, {**f, "labels": {**f["labels"], "feature": labels}}, PARAMS.copy()
    for key, data in [("empty", []), ("jagged", [*f["data"][:2], [1, 2]]), ("no_columns", [[]])]:
        yield key, {**f, "data": data}, PARAMS.copy()
    for key, axis in [("conflict", {"sample": ["method"]}), ("unknown", {"sample": ["unknown"]}),
                      ("axis", {"invalid": []}), ("twice", {"sample": ["lot", "lot"]})]:
        yield key, {**f, "axis_info": axis}, PARAMS.copy()
    yield "absent", {**f, "info": {}}, PARAMS.copy()
    for key, info in [
        ("marker", {"missing_code": -1}), ("misaligned", {"unit": ["x"]}), ("no_text", {"representation": ""}),
        ("encoded_event", {"encoders": {"feature": {"event": {"observed": 1}}}}),
        ("encoded_time", {"encoders": {"feature": {"duration": {"today": 0}}}}),
        ("transform", {"transform": "zscore"}), ("extra_rank", {"normal_score": False}),
        ("stray_bound", {"upper": 42}), ("ploidy", {"ploidy": 2}), ("sequence", {"alphabet": "other"}),
    ]:
        yield key, {**f, "info": {**f["info"], **info}}, PARAMS.copy()
    for key, codes in [("unknown_code", {"a": 0, "b": 2}), ("duplicate_codes", {"a": 0, "b": 0, "c": 1}),
                       ("bad_code", {"a": False}), ("blank_code", {"": 0, "b": 1, "c": 2})]:
        yield key, table(THREE, codes=codes), PARAMS.copy()
    yield "noninteger_code", table([*THREE, (2, 1, 1.5)], codes={"a": 0, "b": 1, "c": 2}), PARAMS.copy()
    for key, opts in [
        ("same_column", dict(time_label="arm")), ("same_axis", dict(sample_dim="feature")),
        ("unknown_field", dict(group_label="stray")), ("missing_group", dict(groups='["0","7"]')),
        ("duplicate_group", dict(groups='["0","1","0"]')), ("blank_group", dict(groups='["0",""]')),
        ("only_group", dict(groups='["1"]')), ("empty_list", dict(groups="[]")),
        ("numeric_list", dict(groups="[0,1]")), ("wrong_groups", dict(groups="{}")),
        ("bad_json", dict(group_map="{")), ("not_mapping", dict(group_map="[]")),
        ("repeated_key", dict(group_map='{"1":"a","1":"b"}')), ("empty_name", dict(group_map='{"1":""}')),
        ("pair_type", dict(pairwise=1)), ("param", dict(output="x")),
    ]:
        yield key, f, dict(PARAMS, **opts)
    yield "required", f, {"time_label": "duration", "event_label": "event"}
    yield "empty_value", f, dict(PARAMS, group_map='{"1":" "}')
    yield "blank_label", f, dict(PARAMS, group_label=" ")
    yield "invalid_key", f, dict(PARAMS, group_map='{" ":"one"}')
    yield "null_groups", f, dict(PARAMS, groups="null")
    codes = {"a": 0, "a vs b": 1, "b vs c": 2, "c": 3}
    yield "collision", table([*THREE, (3, 1, 3)], codes=codes), dict(PARAMS, pairwise=True)


def extract(f, opts):
    a, b = opts.get("sample_dim", "sample"), opts.get("feature_dim", "feature")
    ids = sorted(f["labels"][a], key=f["labels"][a].get)
    indices = [f["labels"][b][opts[k]] for k in ("time_label", "event_label", "group_label")]
    rows = f["data"] if f["dims"][0] == a else list(zip(*f["data"], strict=True))
    codes = f["info"]["encoders"].get(b, {}).get(opts["group_label"], {})
    decoder = {v: k for k, v in codes.items()}
    rename = json.loads(opts.get("group_map", "{}"))
    records, missing = [], []
    for key, row in zip(ids, rows, strict=True):
        time, status, group = (row[j] for j in indices)
        if None in (time, status, group):
            missing.append(key)
            continue
        name = decoder[group] if codes else str(group)
        records.append((key, time, status, rename.get(name, name)))
    order = json.loads(opts["groups"]) if "groups" in opts else sorted({r[-1] for r in records})
    excluded = [r[0] for r in records if r[-1] not in order]
    kept = [r for r in records if r[-1] in order]
    comparisons = [order]
    if len(order) > 2 and opts.get("pairwise"):
        comparisons += [[g, h] for i, g in enumerate(order) for h in order[i+1:]]
    return kept, comparisons, missing, excluded


def target(f, opts, values):
    records, comparisons, missing, excluded = extract(f, opts)
    groups = comparisons[0]
    labels = ["overall", *[" vs ".join(r) for r in comparisons[1:]]]
    summary = {g: dict(n=sum(r[-1] == g for r in records),
                       n_events=sum(r[2] for r in records if r[-1] == g)) for g in groups}
    log = dict(groups=groups, groups_summary=summary, group_map=json.loads(opts.get("group_map", "null")),
               retained_ids=[r[0] for r in records], dropped_ids=missing, excluded_ids=excluded,
               n_total=len(records), n_events=sum(r[2] for r in records), adjustment="none",
               time_label=opts["time_label"], event_label=opts["event_label"], group_label=opts["group_label"],
               comparisons=[dict(name=k, groups=g, chi2=v[0], df=v[1], P=v[2])
                            for k, g, v in zip(labels, comparisons, values, strict=True)])
    form = dict(dims=["comparison", "statistic"], data=values,
                info={"missing_code": None, "representation": "logrank_test"}, axis_info={},
                labels={"comparison": {k: i for i, k in enumerate(labels)}, "statistic": {"chi2": 0, "df": 1, "P": 2}})
    return dict(form=form, summary=log)


def direct(f, opts):
    from lifelines.statistics import logrank_test, multivariate_logrank_test

    records, comparisons, _, _ = extract(f, opts)
    _, t, e, g = zip(*records, strict=True)
    test = multivariate_logrank_test(t, g, event_observed=e)
    rows = [[float(test.test_statistic), len(comparisons[0])-1, float(test.p_value)]]
    for left, right in comparisons[1:]:
        ta, ea = zip(*(r[1:3] for r in records if r[-1] == left), strict=True)
        tb, eb = zip(*(r[1:3] for r in records if r[-1] == right), strict=True)
        pair = logrank_test(ta, tb, event_observed_A=ea, event_observed_B=eb)
        rows.append([float(pair.test_statistic), 1, float(pair.p_value)])
    return target(f, opts, rows)


def rational(f, opts):
    import numpy as np
    from scipy.stats import chi2

    records, comparisons, _, _ = extract(f, opts)
    rows = []
    for groups in comparisons:
        selected = [r for r in records if r[-1] in groups]
        k = len(groups)
        score = np.zeros(k)
        cov = np.zeros((k, k))
        for time in sorted({r[1] for r in selected if r[2]}):
            at_risk = [groups.index(r[-1]) for r in selected if r[1] >= time]
            failed = [groups.index(r[-1]) for r in selected if r[1] == time and r[2]]
            n, d = len(at_risk), len(failed)
            if n == d:
                continue
            counts = np.bincount(at_risk, minlength=k)
            if math.comb(n, d) <= 200:
                # Enumerate every equally likely event subset under the null at this instant.
                draws = np.array([np.bincount(c, minlength=k) for c in combinations(at_risk, d)])
                expected = draws.mean(axis=0)
                deviations = draws - expected
                cov += deviations.T @ deviations / len(draws)
            else:
                p = counts / n
                expected = d*p
                cov += float(Fraction(d*(n-d), n-1)) * (np.diag(p) - np.outer(p, p))
            score += np.bincount(failed, minlength=k) - expected
        assert np.linalg.matrix_rank(cov) == k-1
        value = float(score @ np.linalg.pinv(cov, hermitian=True) @ score)
        rows.append([value, k-1, float(chi2.sf(value, k-1))])
    return target(f, opts, rows)


def survival(program, data):
    lines, order = [], {}
    for name, (f, opts) in data.items():
        records, comparisons, _, _ = extract(f, opts)
        for i, groups in enumerate(comparisons):
            key = f"{name}/{i}"
            active = [[t, e, groups.index(g)+1] for _, t, e, g in records if g in groups]
            order[key] = active
            lines.append("\t".join([key, *[str(v) for r in active for v in r]]))
    script = Path(__file__).with_name("logrank_reference.R")
    proc = subprocess.run([program, "--vanilla", "--slave", "-f", str(script)], input="\n".join(lines)+"\n",
                          text=True, capture_output=True, timeout=90)
    assert not proc.returncode and not proc.stderr, proc.stderr
    records = proc.stdout.splitlines()
    version = records.pop(0).strip().split("\t")
    results = {k: [] for k in data}
    for row in records:
        key, statistic, df, tail, *cells = row.split("\t")
        name, pos = key.split("/")
        active = order.pop(key)
        assert len(results[name]) == int(pos)
        groups = sorted({r[-1] for r in active})
        counts = [sum(r[-1] == g for r in active) for g in groups]
        events = [sum(r[1] for r in active if r[-1] == g) for g in groups]
        assert len(groups) == int(df)+1 and counts+events == list(map(float, cells))
        results[name].append([float(statistic), int(df), float(tail)])
    assert not order
    return version, {name: target(*data[name], rows) for name, rows in results.items()}


def compare(actual, expected):
    reference = deepcopy(expected)
    assert validation._difference(actual["form"]["data"], expected["form"]["data"]) <= TOLERANCE
    for i, (row, other) in enumerate(zip(actual["form"]["data"], reference["form"]["data"], strict=True)):
        assert row[0] >= 0 and row[1] == other[1] and type(row[1]) is int and 0 <= row[2] <= 1
        assert math.isclose(row[2], other[2], rel_tol=TAIL, abs_tol=0)
        entry = reference["summary"]["comparisons"][i]
        assert [entry[k] for k in ("chi2", "df", "P")] == other
        other[:] = row
        entry.update(chi2=row[0], P=row[2])
    assert reference == actual


def implementation():
    ns = {}
    exec(compile(lib.source(NAME), NAME, "exec"), ns)
    return ns["run"]


def test_risk_sets_and_rejections():
    pytest.importorskip("scipy")
    run = implementation()
    assert run({"form": table(EXAMPLE)}, PARAMS)["form"]["data"][0][0] == 25/17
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
            run({"form": table([*EXAMPLE, (bad, 0, 0)])}, PARAMS)


def test_distinct_near_ties_and_invalid_text():
    run = implementation()
    f, opts = next((f, p) for name, f, p in cases() if name == "timefix")
    assert run({"form": f}, opts)["form"]["data"][0][0] == 1/17
    with pytest.raises(ValueError):
        run({"form": f}, dict(opts, group_map=json.dumps({"0": chr(0xD800)})))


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


def test_verified_logrank_material(tmp_path):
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
    assert not active
