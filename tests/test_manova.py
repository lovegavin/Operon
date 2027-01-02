"""Check one-way MANOVA per docs/protocol/operator.md."""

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
from scripts import build_manova_library as lib
from scripts.verify_operator_assets import operators

NAME = "manova"
LIMIT = 1e-8
P_LIMIT = 5e-11
FIELDS = ["statistic", "approx_f", "num_df", "den_df", "p_value"]
TESTS = ("pillai", "wilks", "hotelling_lawley", "roy")
REFERENCE = Path(__file__).with_name("manova_reference.R")
TABLES = "eac9cfd2b7983f1255da3f5727deaa0aa41c2c651b810304e2b85c77a95d1f61"


def program():
    scope = {}
    exec(lib.source(NAME), scope)
    return scope["run"]


def table(a, b, rows, columns, data, transpose, annotations, codes, extra):
    axes = {a: list(annotations)} if annotations else {}
    info = dict(annotations, missing_code=None)
    if codes:
        info["encoders"] = codes
    if extra:
        info.update(note=["measure" for _ in columns], representation="table", path="external")
        axes[b] = ["note"]

    def ordered(values):
        return dict(reversed(list(zip(values, range(len(values)), strict=True))))

    return dict(dims=[b, a] if transpose else [a, b], labels={a: ordered(rows), b: ordered(columns)},
                data=[list(r) for r in zip(*data, strict=True)] if transpose else data, info=info, axis_info=axes)


def fixture(x, groups, *, ids=None, variables=None, transpose=False, reverse=False, renamed=False,
            permute=True, annotation=False, encoded=True, by_id=False, extra=False, test=None):
    n = len(groups)
    names = list(dict.fromkeys(groups))
    a, b, c, key = ("place", "attribute", "class", "区域") if renamed else ("sample", "response", "feature", "group")
    opts = dict(group_label=key)
    if test is not None:
        opts["test"] = test
    if renamed:
        opts.update(sample_dim=a, response_dim=b, group_dim=c)
    ids = list(ids or [f"location-{i}" for i in range(n)])
    columns = list(variables or [f"feature-{j}" for j in range(len(x[0]))])
    order = list(range(n))
    if permute:
        random.Random(n*17+5).shuffle(order)
    metadata = [ids[i] for i in order]
    tags = [groups[i] for i in order]
    codes, features = {}, ["unit"]
    if encoded:
        mapping = {str(g): 3*j-3 for j, g in enumerate(names)}
        codes = {a if annotation else c: {key: mapping}}
        tags = [mapping[str(g)] for g in tags]
    data = [[j % 2] for j in order]
    m, u = {}, {}
    if annotation:
        opts["group_source"] = "annotation"
        u[key] = tags
    else:
        features.append(key)
        for row, val in zip(data, tags, strict=True):
            row.append(val)
    if by_id:
        opts["sample_id"] = "record"
        m["record"], u["record"] = ids, metadata
        ids = metadata = [str(i) for i in range(n)]
    if extra:
        m["batch"] = [i % 2 for i in range(n)]
    measurements = table(a, b, ids, columns, [list(row) for row in x], transpose, m, {}, extra)
    labels = table(a, c, metadata, features, data, reverse, u, codes, extra)
    return dict(measurements=measurements, groups=labels), opts


def examples(name):
    assert name == NAME
    rng = random.Random(621773)
    for i in range(96):
        p = 1+i//4 % 6
        k = 2+i//24
        labels = [1, 2, 3, 4, 5] if i//4 % 3 == 0 else ["West", "East", "A", "B", "C"]
        if i//4 % 3 == 2:
            labels = ["01", "1", "北,区", "南", "Été"]
        rows = []
        for j in range(k):
            for _ in range(5+rng.randrange(3, 10)):
                rows.append((labels[j], [(rng.randint(-180, 180)+25*j*(a % 3-1))/8 for a in range(p)]))
        rng.shuffle(rows)
        levels, x = zip(*rows, strict=True)
        annotation = i % 7 == 0
        encoded = not (annotation and i % 2 == 0 or labels[0] == 1 and i % 5 == 0)
        yield f"grid_{i}", *fixture(x, levels, transpose=i % 5 < 2, reverse=i % 9 < 3, renamed=i % 11 == 0,
                                    encoded=encoded, annotation=annotation, by_id=i % 13 == 0, extra=i % 3 == 0,
                                    test=None if i % 12 == 0 else TESTS[i % 4])


def originals(name, raw):
    assert name == NAME and sha256(raw).hexdigest() == TABLES
    tables = {}
    for line in raw.decode().splitlines():
        key, sample, group, fields, values = line.split("\t")
        tables.setdefault(key, []).append((sample, group, fields.split("|"), list(map(float, values.split("|")))))
    for i, (key, rows) in enumerate(tables.items()):
        ids, groups, fields, x = zip(*rows, strict=True)
        assert all(f == fields[0] for f in fields)
        yield "source_"+key, *fixture(x, groups, ids=ids, variables=fields[0], annotation=i == 2, by_id=i == 3, test=TESTS[i % 4],
                                      transpose=i % 2 == 1, reverse=i % 3 == 1, extra=True)


def extract(args, opts):
    import pandas as pd
    a = opts.get("sample_dim", "sample")

    def frame(f):
        i = f["dims"].index(a)
        c = f["dims"][1-i]
        rows, columns = [sorted(f["labels"][d], key=f["labels"][d].get) for d in (a, c)]
        if "sample_id" in opts:
            rows = f["info"][opts["sample_id"]]
        x = pd.DataFrame(f["data"])
        if i:
            x = x.T
        x.index, x.columns = rows, columns
        assert x.index.is_unique and x.columns.is_unique
        return x, c

    data, _ = frame(args["measurements"])
    groups, b = frame(args["groups"])
    assert set(data.index) == set(groups.index)
    key = opts["group_label"]
    info = args["groups"]["info"]
    if opts.get("group_source") == "annotation":
        values = pd.Series(info[key], index=groups.index)
        b = a
    else:
        values = groups[key]
    mapping = info.get("encoders", {}).get(b, {}).get(key, {})
    if mapping:
        values = values.map({v: k for k, v in mapping.items()})
    else:
        values = values.map(lambda x: x if isinstance(x, str) else str(int(x)))
    tags = values.reindex(data.index)
    assert tags.notna().all()
    used = {key: list(tags.index[tags == key]) for key in sorted(set(tags))}
    return data, tags, used


def result(args, opts, values):
    frame, _, used = extract(args, opts)
    table = dict(dims=["statistic", "value"], labels={"statistic": {s: i for i, s in enumerate(FIELDS)},
                 "value": {"value": 0}}, axis_info={}, info={"missing_code": None}, data=[[v] for v in values])
    log = dict(zip(FIELDS, values, strict=True))
    log.update(n_samples=len(frame), n_groups=len(used), n_responses=frame.shape[1], samples=used,
               responses=frame.columns.tolist(), groups=list(used), test=opts.get("test", "pillai"),
               probability_underflow=values[-1] == 0)
    return dict(form=table, summary=log)


def independent(name, args, opts):
    import numpy as np
    from scipy.linalg import eigvalsh
    from scipy.stats import f as fdist

    assert name == NAME
    frame, groups, used = extract(args, opts)
    y = frame.to_numpy(dtype=float)
    n, p = y.shape
    model = np.array([[float(g == tag) for tag in used] for g in groups])
    fitted = model @ np.linalg.lstsq(model, y, rcond=None)[0]
    errors = y-fitted
    centered = fitted-y.mean(axis=0)
    roots = eigvalsh(centered.T @ centered, errors.T @ errors)
    q, v = len(used)-1, n-len(used)
    s = min(p, q)
    r = roots[-s:]
    test = opts.get("test", "pillai")
    if test == "wilks":
        value = np.prod(1/(1+r))
        a = p*q
        power = math.sqrt((a*a-4)/(p*p+q*q-5)) if p*p+q*q > 5 else 1.
        b = (v-(p-q+1)/2)*power-(a-2)/2
        f = np.expm1(np.log1p(r).sum()/power)*b/a
    elif test == "roy":
        value = r.max()
        a = max(p, q)
        b = v-a+q
        f = value*b/a
    elif test == "pillai":
        value = sum(r/(1+r))
        a, b = s*max(p, q), s*(v-p+s)
        f = value*b/a/(s-value)
    else:
        assert test == "hotelling_lawley"
        value = r.sum()
        a, b = s*max(p, q), 2+s*(v-p-1)
        f = value*b/a/s
    return result(args, opts, [float(value), float(f), a, float(b), float(fdist.sf(f, a, b))])


def direct(r, name, cases):
    assert name == NAME
    lines = []
    for key, (args, opts) in cases.items():
        data, tags, used = extract(args, opts)
        fields = [key, opts.get("test", "pillai"), str(data.shape[1])]
        order = list(used)
        for g, row in zip(tags, data.to_numpy().tolist(), strict=True):
            fields.extend([str(order.index(g)), *(format(x, ".17g") for x in row)])
        lines.append(chr(9).join(fields)+chr(10))
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "values.tsv"
        path.write_bytes("".join(lines).encode())
        raw = subprocess.check_output([r, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", str(path)])
    header, *rows = raw.decode().splitlines()
    output, traces = {}, {}
    for line in rows:
        key, *values = line.split(chr(9))
        traces[key] = list(map(float, values))
        output[key] = result(*cases[key], traces[key])
    assert set(output) == cases.keys()
    return header.split(chr(9)), output, traces


def numbers(record):
    return [row[0] for row in record["form"]["data"]]


def compare(name, args, opts, actual, expected):
    assert name == NAME
    for record in (actual, expected):
        assert record == result(args, opts, numbers(record))
    error = [abs(x-y) for x, y in zip(numbers(actual), numbers(expected), strict=True)]
    assert max(error) <= LIMIT and error[4] <= P_LIMIT, (error, numbers(actual), numbers(expected))
    assert 0 <= actual["summary"]["p_value"] <= 1 and actual["summary"]["approx_f"] >= 0
    return dict(max_abs=max(error), probability=error[4], statistic=error[0], approx_f=error[1],
                sample_alignment=True, numeric_differences=error)


def baseline():
    return [[-1, 0], [1, 0], [0, -1], [0, 1]]


def negatives(name):
    assert name == NAME
    rows = baseline()*2
    tags = ["A"]*4+["B"]*4

    def fresh():
        return fixture(rows, tags, extra=True, permute=False)

    for k in ["group_label"]:
        args, opts = fresh()
        del opts[k]
        yield "missing_"+k, args, opts
    for k in lib.metadata(name)["parameters"]:
        for j, v in enumerate(["", " ", None, [], False, 1, "no_such_name", "a\0b"]):
            args, opts = fresh()
            opts[k] = v
            yield f"param_{k}_{j}", args, opts
    for k, v in [("sample_dim", "feature"), ("response_dim", "sample"), ("group_dim", "sample"),
                 ("group_source", "annotation"), ("unused", True)]:
        args, opts = fresh()
        opts[k] = v
        yield "invalid_"+k, args, opts
    for port in ("measurements", "groups"):
        for field in ["labels", "info", "axis_info", "dims", "data"]:
            args, opts = fresh()
            del args[port][field]
            yield f"missing_{port}_{field}", args, opts
            for j, val in enumerate([None, 1, [], "bad"]):
                args, opts = fresh()
                args[port][field] = val
                yield f"bad_{port}_{field}_{j}", args, opts
        for j, val in enumerate([None, False, [], {}, 2**53+1, "3"]):
            args, opts = fresh()
            args[port]["data"][0][1] = val
            yield f"cell_{port}_{j}", args, opts
        for j, val in enumerate([[1], None, 1, [], [0, 1, 2]]):
            args, opts = fresh()
            args[port]["data"][0] = val
            yield f"ragged_{port}_{j}", args, opts
        axis = "response" if port == "measurements" else "feature"
        for field in ("sample", axis):
            for j, v in enumerate([1, -1, None, 0., True, 8, []]):
                args, opts = fresh()
                idx = args[port]["labels"][field]
                idx[next(k for k in idx if idx[k] == 0)] = v
                yield f"position_{port}_{field}_{j}", args, opts
            for j, v in enumerate(["", " ", "a\0b", "duplicate"]):
                args, opts = fresh()
                idx = args[port]["labels"][field]
                first, second = list(idx)[:2]
                idx[second if v == "duplicate" else v] = idx.pop(first)
                yield f"label_{port}_{field}_{j}", args, opts
        for k, v in {"missing_code": 0, "representation": "rank", "transform": "log", "method": "dense",
                     "normal_score": True, "lower": 1, "upper": 90, "ploidy": 2, "alphabet": "text",
                     "encoders": {"other": {}}, "note": ["one"]}.items():
            args, opts = fresh()
            args[port]["info"][k] = v
            yield f"property_{port}_{k}", args, opts
        for j, v in enumerate([["note", "note"], ["missing_code"], None, {}, [None], ["bad"], [["note"]]]):
            args, opts = fresh()
            args[port]["axis_info"][axis] = v
            yield f"annotation_{port}_{j}", args, opts
        args, opts = fresh()
        idx = args[port]["labels"]["sample"]
        idx["unmatched"] = idx.pop("location-1")
        yield "mismatch_"+port, args, opts
        for j, x in enumerate(["location-1", True, 1, "", " ", None, "a\0b", {}, []]):
            args, opts = fixture(rows, tags, by_id=True, permute=False)
            args[port]["info"]["record"][0] = x
            yield f"id_{port}_{j}", args, opts
    for j, v in enumerate([None, [], {}, {"a": -3, "b": -3}, {"a": -3}, {"a": False}, {"a": -3, "b": 0.0}]):
        args, opts = fresh()
        args["groups"]["info"]["encoders"]["feature"]["group"] = v
        yield f"encoder_{j}", args, opts
    for j, v in enumerate([None, "", False, 1.5, 1, " ", [], "a\0b", 2**53]):
        args, opts = fixture(rows, tags, encoded=False, annotation=True)
        args["groups"]["info"]["group"][0] = v
        yield f"null_or_mixed_{j}", args, opts
    for j, v in enumerate([1, 2, -1, -2.75]):
        args, opts = fresh()
        args["groups"]["data"][0][1] = v
        yield f"unlisted_{j}", args, opts
    args, opts = fresh()
    args["measurements"]["info"]["encoders"] = {"response": {"feature-1": {"text": 0}}}
    yield "categorical_measurement", args, opts
    args, opts = fixture(rows, tags, by_id=True, annotation=True)
    opts["sample_id"] = opts["group_label"]
    yield "same_field", args, opts
    yield "too_few", *fixture(rows, ["A"]*7+["B"])
    yield "df_zero", *fixture([[1, 2, 3]]*4, ["A", "A", "B", "B"])
    yield "constant", *fixture([[x, 1] for x, y in rows], tags)
    yield "dependent", *fixture([[x, y, x-y] for x, y in rows], tags)
    yield "one_level", *fixture(rows, ["A"]*8)
    yield "undersampled", *fixture(rows[:-1], tags[:-1])
    data = [[int(i == j) for j in range(5)] for i in (0, 5, 1, 5, 2, 3, 4, 5)]
    yield "bad_denominator", *fixture(data, ["A", "A", "B", "B", "C", "C", "C", "C"], test="hotelling_lawley")
    for j, key in enumerate(("group_label", "test", "sample_id", "response_dim")):
        args, opts = fresh()
        opts[key] = ["missing", "Hotelling", "note", "feature"][j]
        yield "wrong_field_"+key, args, opts


def test_manova_rejections_and_no_input_changes():
    run = program()
    observed = set()
    for key, args, p in negatives(NAME):
        old = deepcopy((args, p))
        with pytest.raises(ValueError, match="."):
            run(args, p)
        assert (args, p) == old and key not in observed, key
        observed.add(key)
    assert len(observed) >= 245


def test_manova_generalized_roots():
    pytest.importorskip("scipy")
    run = program()
    for key, args, p in examples(NAME):
        old = deepcopy((args, p))
        compare(NAME, args, p, run(args, p), independent(NAME, args, p))
        assert (args, p) == old, key


def test_manova_r_stats():
    if not (r := os.getenv("OPERONSI_MANOVA_R")):
        pytest.skip("Needs R stats")
    raw = subprocess.check_output([r, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
    fixtures = {k: (f, o) for k, f, o in [*examples(NAME), *originals(NAME, raw)]}
    _, ref, _ = direct(r, NAME, fixtures)
    assert len(ref) == 101
    run = program()
    for key, (f, o) in fixtures.items():
        compare(NAME, f, o, run(f, o), ref[key])


def test_manova_coincident_roots_and_spelling():
    run = program()
    rows = [[a+x, b+y] for a, b in baseline() for x, y in baseline()]
    groups = ["01"]*4+["1"]*4+["03"]*4+["3"]*4
    for test, stat in zip(TESTS, (1, .25, 2, 1), strict=True):
        out = run(*fixture(rows, groups, test=test))
        assert out["summary"]["statistic"] == stat
        assert out["summary"]["groups"] == sorted(set(groups))
        assert run(*fixture(rows, groups, test=test, transpose=True, reverse=True)) == out
        repeated = run(*fixture(baseline()*4, groups, test=test, annotation=True))
        assert repeated["summary"]["approx_f"] == 0 and repeated["summary"]["p_value"] == 1


def test_manova_package(tmp_path):
    (meta, files), = operators(lib.build(tmp_path))
    assert files["operator.py"] == lib.source(NAME) and meta == lib.metadata(NAME)
    key = meta["library_id"], meta["library_version"], meta["operator_id"]
    validation.check_files(key, (meta, files["operator.py"].decode()), files)
    cases = json.loads(files["validation.json"])["cases"]
    assert len(cases) == 202 and len({r["input"]["key"] for r in cases}) == 101
    assert all(c["conclusion"] == "pass" and c["input"]["comparison"]["probability"] <= P_LIMIT for c in cases)
