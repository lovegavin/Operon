"""Vector autoregression comparisons and axis checks under docs/protocol/operator.md."""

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
from scripts import build_vector_autoregression_library as lib
from scripts.verify_operator_assets import operators

NAME = "var_model"
LIMIT = 2e-8
TAIL_LIMIT = 5e-11
METRICS = ("llf", "aic", "bic", "hqic")
SERIES = "3425104212dbccbd4e4a876c89252fbb8548f12459686bfe52147e3a64cb6d31"
REFERENCE = Path(__file__).with_name("var_reference.R")
BASE = [[k, v] for k, v in zip([3, 7, 1, 4, 6, 2, 0, 4, 1, -1, 2, 3],
                              [2, 3, 7, 2, 3, 0, 9, 4, -3, -5, 2, 7], strict=True)]


def fixture(rows, limit=2, *, trend="c", transpose=False, renamed=False, timed=False, names=None):
    row, field = ("时序", "指标") if renamed else ("sample", "feature")
    n = len(rows)
    if names is None:
        names = (["预测,值", '响应"列', "1", "01"] if renamed else ["x", "y", "v:3", "z"])[:len(rows[0])]
    ids = ["01", "1"] + [f"point:{i}" for i in range(2, n)]
    info = {"missing_code": None, "source": "first", "tags": [i % 3 for i in range(n)], "channel": list(names)}
    axes = {row: ["tags"], field: ["channel"]}
    opts = {}
    if limit is not None:
        opts["lags"] = limit
    if trend is not None:
        opts["trend"] = trend
    if renamed:
        opts.update(sample_dim=row, feature_dim=field)
    if timed:
        opts["time_annotation"] = "tick"
        axes[row].append("tick")
        info["tick"] = [100+i/4 for i in range(n)]
    values = [list(v) for v in rows]
    labels = {row: {v: i for i, v in reversed(list(enumerate(ids)))},
              field: {v: i for i, v in reversed(list(enumerate(names)))}}
    form = dict(labels=labels, dims=[field, row] if transpose else [row, field], info=info, axis_info=axes,
                data=[list(v) for v in zip(*values, strict=True)] if transpose else values)
    return {"form": form}, opts


def examples(name):
    assert name == NAME
    gen = random.Random(573370)
    for i in range(96):
        k, order = i % 3 + 2, i % 4 + 1
        n = k*(order+1)+order+gen.randrange(18, 72)
        state = [0.]*k
        data = []
        for _ in range(n):
            state = [round(.27*x-.15*state[j-1]+gen.uniform(-4, 4), 6) for j, x in enumerate(state)]
            data.append(state)
        trend = ["n", "c", "ct"][(i//4+i//12) % 3]
        a, p = fixture(data, None if i % 8 == 0 else order, transpose=i % 7 in (0, 1, 2),
                       trend=None if trend == "c" and i % 2 else trend, renamed=i % 5 == 0, timed=i % 4 == 1)
        if i % 6 == 0:
            a["form"]["info"].update(representation="table",
                                      encoders={p.get("sample_dim", "sample"): {"tags": {"a": 0, "b": 1, "c": 2}}})
        yield f"grid_{i}", a, p


def originals(name, raw):
    assert name == NAME and sha256(raw).hexdigest() == SERIES
    cases = {}
    for line in raw.decode().splitlines():
        key, *values = line.split("\t")
        cases.setdefault(key, []).append(list(map(float, values)))
    for key, rows in cases.items():
        lag, trend = {"markets": (1, "n"), "euro": (2, "ct"), "indices": (3, "c"),
                      "jobs": (1, "c"), "traffic": (3, "ct")}[key]
        labels = {"markets": ["DAX", "SMI"], "euro": ["DAX", "SMI", "CAC"],
                  "indices": ["DAX", "SMI", "CAC", "FTSE"], "jobs": ["Unemployed", "Employed"],
                  "traffic": ["DriversKilled", "front", "rear"]}[key]
        yield "source_" + key, *fixture(rows, lag, names=labels, trend=trend, timed=True, transpose=lag == 2)


def extract(args, opts):
    import pandas as pd

    f = args["form"]
    axes = [sorted(f["labels"][d], key=f["labels"][d].get) for d in f["dims"]]
    frame = pd.DataFrame(f["data"], index=axes[0], columns=axes[1])
    if f["dims"][0] == opts.get("feature_dim", "feature"):
        frame = frame.T
    return frame.astype(float)


def expected(args, opts, values, scores):
    frame = extract(args, opts)
    lag, trend = opts.get("lags", 1), opts.get("trend", "c")
    series, n, k = list(frame.columns), len(frame)-lag, len(frame.columns)
    terms = {"c": [["const", None]], "n": [], "ct": [["const", None], ["trend", None]]}[trend]
    terms.extend([j, v] for j in range(1, 1+lag) for v in series)
    labels = [json.dumps([eq, *term], separators=(",", ":"), ensure_ascii=False) for eq in series for term in terms]
    assert len(labels) == len(set(labels)) == len(values)
    assert all(len(row) == 4 and row[1] > 0 and 0 <= row[3] <= 1 and all(map(math.isfinite, row)) for row in values)
    assert all(map(math.isfinite, scores))
    form = dict(dims=["coefficient", "statistic"], labels={"coefficient": {v: i for i, v in enumerate(labels)},
                "statistic": {"coef": 0, "se": 1, "t": 2, "p": 3}}, data=values, axis_info={}, info={"missing_code": None})
    summary = dict(series=series, lags=lag, trend=trend, terms=terms, nobs=n, neqs=k, df_resid=n-len(terms),
                   time_annotation=opts.get("time_annotation"), ordered_ids=frame.index.tolist(),
                   probability="two-sided normal", probability_underflow=[a for a, v in zip(labels, values) if not v[3]],
                   **dict(zip(METRICS, scores, strict=True)))
    return {"form": form, "summary": summary}


def independent(name, args, opts):
    from statsmodels.tsa.api import VAR

    assert name == NAME
    frame = extract(args, opts)
    fit = VAR(frame.reset_index(drop=True)).fit(opts.get("lags", 1), trend=opts.get("trend", "c"))
    columns = [stat.to_numpy().T.flatten().tolist() for stat in (fit.params, fit.bse, fit.tvalues, fit.pvalues)]
    out = expected(args, opts, [list(row) for row in zip(*columns, strict=True)], [float(getattr(fit, k)) for k in METRICS])
    assert [fit.nobs, fit.neqs, fit.df_resid] == [out["summary"][k] for k in ("nobs", "neqs", "df_resid")]
    assert fit.names == out["summary"]["series"]
    return out


def direct(program, name, cases):
    assert name == NAME
    with tempfile.TemporaryDirectory() as root:
        for j, (key, (args, opts)) in enumerate(cases.items()):
            head = f"{key}\t{opts.get('lags', 1)}\t{opts.get('trend', 'c')}\n"
            tsv = extract(args, opts).to_csv(index=False, header=False, sep="\t", float_format="%.17g", lineterminator="\n")
            (Path(root) / f"table{j}.tsv").write_bytes((head+tsv).encode())
        raw = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", root])
    header, *data = raw.decode().splitlines()
    traces, outputs = {}, {}
    for line in data:
        key, m, k, q, df, *raw = line.split("\t")
        values = list(map(float, raw))
        assert key not in traces and len(values) == 4*(int(k)*int(q)+1)
        traces[key] = dict(nobs=int(m), neqs=int(k), rank=int(q), df_resid=int(df), values=values)
        rows = [values[i:i+4] for i in range(0, len(values)-4, 4)]
        outputs[key] = expected(*cases[key], rows, values[-4:])
        z = outputs[key]["summary"]
        assert [z["nobs"], z["neqs"], len(z["terms"]), z["df_resid"]] == [int(m), int(k), int(q), int(df)]
    assert outputs.keys() == cases.keys()
    return header.split("\t"), outputs, traces


def numbers(output):
    return [v for r in output["form"]["data"] for v in r]+[output["summary"][k] for k in METRICS]


def compare(name, args, opts, actual, reference):
    assert name == NAME
    for result in (actual, reference):
        scores = [result["summary"][k] for k in METRICS]
        assert result == expected(args, opts, result["form"]["data"], scores)
    errors = [abs(x-y) for x, y in zip(numbers(actual), numbers(reference), strict=True)]
    assert max(errors) <= LIMIT and max(errors[3:-4:4]) <= TAIL_LIMIT
    return dict(max_abs=max(errors), probability=max(errors[3:-4:4]), criteria=errors[-4:],
                columns=[max(errors[i:-4:4]) for i in range(4)])


def negatives(name):
    assert name == NAME
    args, opts = fixture(BASE)
    for j, trend in enumerate(("ctt", "C", "none", "x", "c ", 1, [], {}, None, True)):
        yield f"trend_{j}", args, dict(opts, trend=trend)
    for key in ("sample_dim", "feature_dim", "time_annotation"):
        for j, v in enumerate((None, "", " ", 1, False, [], "absent", "x\0y")):
            yield f"param_{key}_{j}", args, dict(opts, **{key: v})
    for j, v in enumerate((None, True, False, -1, 0, 4, 2., 1.5, "1", {}, [])):
        yield f"lag_{j}", args, dict(opts, lags=v)
    for j, p in enumerate(({"sample_dim": "other"}, {"sample_dim": "feature"}, {"feature_dim": "sample"},
                           {"output": "foo"}, {"missing": "omit"}, {"time_annotation": "channel"})):
        yield f"invalid_{j}", args, dict(opts, **p)
    for n in range(2, 9):
        yield f"short_{n}", *fixture(BASE[:n])
    for i in range(len(BASE)):
        for col in (0, 1):
            bad = deepcopy(args)
            bad["form"]["data"][i][col] = None
            yield f"gap_{i}_{col}", bad, opts
    for i, v in enumerate(([1, 2, 3], [], None, "12", [1])):
        bad = deepcopy(args)
        bad["form"]["data"][2] = v
        yield f"ragged_{i}", bad, opts
    yield "single", *fixture([[x] for x, y in BASE])
    yield "duplicate", *fixture(BASE, names=["series", "series"])
    yield "rank", *fixture([[x, 2*x] for x, y in BASE], trend="n")
    yield "df", *fixture(BASE[:9], 2, trend="ct")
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
    for k, v in [("missing_code", 0), ("transform", "log"), ("representation", "rank"), ("method", "VAR"),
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


def test_var_reference_outputs():
    pytest.importorskip("statsmodels")
    run = implementation()
    for key, args, opts in examples(NAME):
        before = deepcopy((args, opts))
        compare(NAME, args, opts, run(args, opts), independent(NAME, args, opts))
        assert before == (args, opts), key


def test_var_lm_and_original_series():
    if not (prog := os.environ.get("OPERONSI_VAR_R")):
        pytest.skip("Requires R stats")
    raw = subprocess.check_output([prog, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
    cases = {k: (f, opts) for k, f, opts in [*examples(NAME), *originals(NAME, raw)]}
    _, refs, _ = direct(prog, NAME, cases)
    run = implementation()
    assert len(refs) == 101
    for key, (args, opts) in cases.items():
        compare(NAME, args, opts, run(args, opts), refs[key])


def test_var_form_and_model_rejections():
    run = implementation()
    cases = list(negatives(NAME))
    assert len({k for k, a, o in cases}) == len(cases) >= 160
    for k, args, opts in cases:
        before = deepcopy((args, opts))
        with pytest.raises(ValueError, match="."):
            run(args, opts)
        assert before == (args, opts), k


def test_var_order_and_probability():
    run = implementation()
    base = run(*fixture(BASE))
    assert run(*fixture(BASE, transpose=True)) == base
    assert run(*fixture(list(reversed(BASE))))["form"]["data"] != base["form"]["data"]
    assert base["summary"]["ordered_ids"][:2] == ["01", "1"]
    for b, se, t, p in base["form"]["data"]:
        assert abs(b/se-t) < 1e-13 and abs(math.erfc(abs(t)/math.sqrt(2))-p) < 1e-14
    assert base["form"]["info"] == {"missing_code": None} and not base["form"]["axis_info"]
    assert run(*fixture(BASE, trend=None, limit=None)) == run(*fixture(BASE, 1, trend="c"))
    for names in (["01", "1"], ["const", "trend"], ["a:b", "b:c"], ["L1.b", "b"]):
        block = run(*fixture(BASE, names=names))
        labels = block["form"]["labels"]["coefficient"]
        assert [json.loads(s) for s in sorted(labels, key=labels.get)] == [
            [eq, *term] for eq in names for term in base["summary"]["terms"][:1]+[
                [lag, x] for lag in (1, 2) for x in names]]
        assert block["form"]["data"] == base["form"]["data"]


def test_var_wheel(tmp_path):
    (meta, files), = operators(lib.build(tmp_path))
    assert meta == lib.metadata(NAME) and files["operator.py"] == lib.source(NAME)
    key = meta["library_id"], meta["library_version"], meta["operator_id"]
    validation.check_files(key, (meta, files["operator.py"].decode()), files)
    cases = json.loads(files["validation.json"])["cases"]
    assert len(cases) == 202 and len({r["input"]["key"] for r in cases}) == 101
    assert all(r["conclusion"] == "pass" and r["input"]["comparison"]["probability"] <= TAIL_LIMIT for r in cases)
