"""Ordered lag comparisons and Form checks under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
import subprocess
import tempfile

import pytest

from operonsi.capsules import validation
from scripts import build_granger_library as lib
from scripts.verify_operator_assets import operators

NAME = "granger_causality"
LIMIT = 1e-8
TAIL_LIMIT = 5e-11
SERIES = "097901a83bc215d5f5fb0f33ba2e0835fe1a6d28fd4e3a78bac01bc54953eff1"
REFERENCE = Path(__file__).with_name("granger_reference.R")
BASE = [[k, v] for k, v in zip([3, 7, 1, 4, 6, 2, 0, 4, 1, -1, 2, 3],
                              [2, 3, 7, 2, 3, 0, 9, 4, -3, -5, 2, 7], strict=True)]


def fixture(rows, limit=2, *, transpose=False, renamed=False, timed=False, swap=False, extra=False):
    row, field, cause, effect = ("时序", "指标", "预测,值", "响应") if renamed else ("sample", "feature", "x", "y")
    n = len(rows)
    names = [cause, effect]
    ids = ["01", "1"] + [f"point:{i}" for i in range(2, n)]
    info = {"missing_code": None, "source": "first", "tags": [i % 3 for i in range(n)]}
    axes = {row: ["tags"], field: ["channel"]}
    opts = {"cause_label": effect if swap else cause, "effect_label": cause if swap else effect}
    if limit is not None:
        opts["max_lag"] = limit
    if renamed:
        opts.update(time_dim=row, feature_dim=field)
    if timed:
        opts["time_annotation"] = "tick"
        axes[row].append("tick")
        info["tick"] = [100 + i/4 for i in range(n)]
    values = [list(v) for v in rows]
    if extra:
        info.update(representation="table", encoders={field: {"ignore": {"A": 0, "B": 1}}})
        names.append("ignore")
        for i, v in enumerate(values):
            v.append(i % 2 if i % 3 else None)
    info["channel"] = list(names)
    labels = {row: {v: i for i, v in reversed(list(enumerate(ids)))},
              field: {v: i for i, v in reversed(list(enumerate(names)))}}
    form = dict(labels=labels, dims=[field, row] if transpose else [row, field], info=info, axis_info=axes,
                data=[list(v) for v in zip(*values, strict=True)] if transpose else values)
    return {"form": form}, opts


def examples(name):
    assert name == NAME
    gen = random.Random(527301)
    for i in range(96):
        order = i % 6 + 1
        n = 3*order + 4 + gen.randrange(6, 67)
        x, y = 0., 0.
        rows = []
        for j in range(n):
            x, y = (.25*x + gen.randint(-32, 32)/4, .125*y + (i % 5 - 2)*.17*x + gen.randint(-32, 32)/4)
            rows.append([round(x, 6), round(y, 6)])
        yield f"grid_{i}", *fixture(rows, None if i % 12 == 1 else order, transpose=i % 4 >= 2, renamed=i % 7 == 0,
                                     timed=i % 5 == 0, swap=i % 3 == 1, extra=i % 3 == 2)


def originals(name, raw):
    assert name == NAME and sha256(raw).hexdigest() == SERIES
    cases = {}
    for line in raw.decode().splitlines():
        key, x, y = line.split("\t")
        cases.setdefault(key, []).append([float(x), float(y)])
    for i, (k, data) in enumerate(cases.items()):
        yield "source_" + k, *fixture(data, i + 1, timed=i % 2 == 0, transpose=i % 2 == 1)


def extract(args, opts):
    import pandas as pd

    f = args["form"]
    labels = [sorted(f["labels"][d], key=f["labels"][d].get) for d in f["dims"]]
    frame = pd.DataFrame(f["data"], index=labels[0], columns=labels[1])
    if f["dims"][0] == opts.get("feature_dim", "feature"):
        frame = frame.T
    return frame[[opts["effect_label"], opts["cause_label"]]].astype(float)


def expected(args, opts, values):
    frame = extract(args, opts)
    n, q = len(frame), opts.get("max_lag", 2)
    assert len(values) == q and frame.index.is_unique
    for k, (stat, prob, df, terms) in enumerate(values, 1):
        assert math.isfinite(stat) and math.isfinite(prob) and 0 <= prob <= 1 and df == n-3*k-1 and terms == k
    f = dict(dims=["lag", "statistic"], labels={"lag": {str(i): i-1 for i in range(1, q+1)},
             "statistic": {"F": 0, "p": 1, "df_denom": 2, "df_num": 3}},
             axis_info={}, info={"missing_code": None}, data=values)
    z = dict(cause=frame.columns[1], effect=frame.columns[0], n=n, max_lag=q, F=[r[0] for r in values],
             p=[r[1] for r in values], ordered_ids=frame.index.tolist(), time_annotation=opts.get("time_annotation"),
             observations=list(range(n-1, n-q-1, -1)), probability_underflow=[r[3] for r in values if not r[1]])
    return dict(form=f, summary=z)


def independent(name, args, opts):
    from statsmodels.tsa.stattools import grangercausalitytests

    assert name == NAME
    fits = grangercausalitytests(extract(args, opts).to_numpy(), maxlag=opts.get("max_lag", 2))
    rows = []
    for q in sorted(fits):
        f, p, df, k = fits[q][0]["ssr_ftest"]
        rows.append([float(f), float(p), int(df), int(k)])
    return expected(args, opts, rows)


def direct(program, name, cases):
    assert name == NAME
    lines = []
    for key, (args, opts) in cases.items():
        for y, x in extract(args, opts).to_numpy().tolist():
            lines.append(f"{key}\t{opts.get('max_lag', 2)}\t{x:.17g}\t{y:.17g}\n")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "values.tsv"
        path.write_bytes("".join(lines).encode())
        raw = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", str(path)])
    header, *data = raw.decode().splitlines()
    traces = {}
    for line in data:
        key, stat, prob, df, k = line.split("\t")
        traces.setdefault(key, []).append([float(stat), float(prob), int(df), int(k)])
    return header.split("\t"), {k: expected(*cases[k], traces[k]) for k in cases}, traces


def numbers(output):
    return [x for row in output["form"]["data"] for x in row]


def compare(name, args, opts, actual, reference):
    assert name == NAME and actual.keys() == reference.keys() == {"form", "summary"}
    assert dict(actual["form"], data=[]) == dict(reference["form"], data=[])
    assert dict(actual["summary"], F=[], p=[]) == dict(reference["summary"], F=[], p=[])
    for result in (actual, reference):
        rows = result["form"]["data"]
        assert result["summary"]["F"] == [r[0] for r in rows]
        assert result["summary"]["p"] == [r[1] for r in rows]
        assert all(r[2:] == [result["summary"]["n"]-3*j-1, j] for j, r in enumerate(rows, 1))
    errors = [abs(a-b) for a, b in zip(numbers(actual), numbers(reference), strict=True)]
    assert max(errors) <= LIMIT and max(errors[1::4]) <= TAIL_LIMIT
    return dict(max_abs=max(errors), probability=max(errors[1::4]), per_lag=[errors[i:i+4] for i in range(0, len(errors), 4)])


def negatives(name):
    assert name == NAME
    args, opts = fixture(BASE)
    for key in ("cause_label", "effect_label"):
        p = dict(opts)
        p.pop(key)
        yield "missing_" + key, args, p
    for key in ("cause_label", "effect_label", "time_dim", "feature_dim", "time_annotation"):
        for j, v in enumerate((None, "", " ", 1, False, [], "absent", "x\0y")):
            yield f"param_{key}_{j}", args, dict(opts, **{key: v})
    for j, v in enumerate((None, True, False, -1, 0, 4, 2., 1.5, "1", {}, [])):
        yield f"lag_{j}", args, dict(opts, max_lag=v)
    for j, p in enumerate(({"cause_label": "y"}, {"time_dim": "feature"}, {"feature_dim": "sample"},
                           {"output": "foo"}, {"missing": "omit"}, {"time_annotation": "channel"})):
        yield f"invalid_{j}", args, dict(opts, **p)
    for n in range(2, 8):
        yield f"short_{n}", *fixture(BASE[:n])
    for i in range(len(BASE)):
        for col in (0, 1):
            bad = deepcopy(args)
            bad["form"]["data"][i][col] = None
            yield f"gap_{i}_{col}", bad, opts
    for pos, val in enumerate((False, [], "2", {}, 2**53+1)):
        bad = deepcopy(args)
        bad["form"]["data"][3][0] = val
        yield f"bad_cell_{pos}", bad, opts
    for k in ["labels", "dims", "axis_info", "data", "info"]:
        for j, val in enumerate((None, [], False, "x", {})):
            if k == "axis_info" and val == {}:
                continue
            bad = deepcopy(args)
            bad["form"][k] = val
            yield f"form_{k}_{j}", bad, opts
        bad = deepcopy(args)
        del bad["form"][k]
        yield "no_" + k, bad, opts
    for axis in ["sample", "feature"]:
        for j, val in enumerate((-1, False, 2., [], None, 1, 20)):
            bad = deepcopy(args)
            bad["form"]["labels"][axis]["01" if axis == "sample" else "x"] = val
            yield f"label_{axis}_{j}", bad, opts
        for j, val in enumerate((None, "tag", [1], ["missing"], ["missing_code"], ["channel", "channel"])):
            bad = deepcopy(args)
            bad["form"]["axis_info"][axis] = val
            yield f"binding_{axis}_{j}", bad, opts
    for k, v in [("missing_code", 0), ("transform", "log"), ("representation", "rank"), ("method", "granger"),
                 ("channel", ["x"]), ("encoders", {"feature": {"x": {"one": 1}}}), ("encoders", {"bad": {}}),
                 ("encoders", {"sample": {"tags": {"a": 0}}}), ("tags", [1, 2])]:
        bad = deepcopy(args)
        bad["form"]["info"][k] = v
        yield "bad_info_" + k + str(v), bad, opts
    for j, values in enumerate(([i for i in reversed(range(12))], [i+(i >= 3) for i in range(12)], [1]*12,
                                [None]*12, ["1"]*12, list(range(13)), [0, 1]*6, [False]*12)):
        a, p = fixture(BASE, timed=True)
        a["form"]["info"]["tick"] = values
        yield f"time_{j}", a, p
    for j, rows in enumerate([
        [[1, y] for x, y in BASE], [[x, 1] for x, y in BASE],
        [[x, 7*x+2] for x, y in BASE], [[i, y] for i, (_, y) in enumerate(BASE)],
        [[x, i] for i, (x, _) in enumerate(BASE)], [[x, BASE[j-1][0]] for j, (x, y) in enumerate(BASE)],
    ]):
        yield f"singular_{j}", *fixture(rows)


def implementation():
    env = {}
    exec(lib.source(NAME), env)
    return env["run"]


def test_lag_reference_outputs():
    pytest.importorskip("statsmodels")
    run = implementation()
    for key, args, opts in examples(NAME):
        before = deepcopy((args, opts))
        compare(NAME, args, opts, run(args, opts), independent(NAME, args, opts))
        assert before == (args, opts), key


def test_lag_lmtest_and_original_series():
    if not (prog := os.environ.get("OPERONSI_GRANGER_R")):
        pytest.skip("Requires R lmtest")
    raw = subprocess.check_output([prog, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
    cases = {k: (f, opts) for k, f, opts in [*examples(NAME), *originals(NAME, raw)]}
    _, refs, _ = direct(prog, NAME, cases)
    run = implementation()
    assert len(refs) == 101
    for key, (args, opts) in cases.items():
        compare(NAME, args, opts, run(args, opts), refs[key])


def test_lag_form_and_model_rejections():
    run = implementation()
    cases = list(negatives(NAME))
    assert len({k for k, a, o in cases}) == len(cases) >= 160
    for k, args, opts in cases:
        before = deepcopy((args, opts))
        with pytest.raises(ValueError, match="."):
            run(args, opts)
        assert before == (args, opts), k


def test_lag_direction_and_invariance():
    run = implementation()
    base = run(*fixture(BASE))
    data, opts = fixture(BASE)
    data["form"]["axis_info"] = {}
    assert run(data, opts) == base
    assert run(*fixture(BASE, transpose=True)) == base
    assert run(*fixture([[16*x+1024, -2*y-64] for x, y in BASE])) == base
    assert run(*fixture(BASE, swap=True))["form"]["data"] != base["form"]["data"]
    assert base["summary"]["ordered_ids"][:2] == ["01", "1"]
    assert base["form"]["info"] == {"missing_code": None} and not base["form"]["axis_info"]


def test_lag_wheel(tmp_path):
    (meta, files), = operators(lib.build(tmp_path))
    assert meta == lib.metadata(NAME) and files["operator.py"] == lib.source(NAME)
    key = meta["library_id"], meta["library_version"], meta["operator_id"]
    validation.check_files(key, (meta, files["operator.py"].decode()), files)
    cases = json.loads(files["validation.json"])["cases"]
    assert len(cases) == 202 and len({r["input"]["key"] for r in cases}) == 101
    assert all(r["conclusion"] == "pass" and r["input"]["comparison"]["probability"] <= TAIL_LIMIT for r in cases)
