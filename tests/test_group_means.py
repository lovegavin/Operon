"""Two-sample comparisons against R stats, statsmodels and SciPy under docs/protocol/operator.md."""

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

from scripts import build_group_means_library as lib

NAME = "hotelling_t2"
LIMIT = 5e-10
P_LIMIT = 5e-12
REFERENCE = Path(__file__).with_name("hotelling_reference.R")
TABLES = "550d23407ad438f9a77a92cc48fb3db695adce180cef7277fa631bfc03672d0b"
FIELDS = ["T2", "F", "df1", "df2", "p", "n_a", "n_b", "n_features"]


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
            permute=True, annotation=False, encoded=True, by_id=False, extra=False, switch=False):
    n = len(groups)
    names = list(dict.fromkeys(groups))
    a, b, c, key = ("place", "attribute", "class", "区域") if renamed else ("sample", "feature", "feature", "group")
    opts = dict(group_a=str(names[int(switch)]), group_b=str(names[int(not switch)]), group_label=key)
    if renamed:
        opts.update(sample_dim=a, feature_dim=b, group_dim=c)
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
    rng = random.Random(74219)
    for k in range(96):
        p = 1 + k % 6
        levels = [[1, 2], ["west", "east"], ["01", "1"], ["North,川", "Été"]][(k//6) % 4]
        annotation = k % 5 == 0
        encoded = not (annotation and k % 2 == 0 or levels[0] == 1 and k % 3 == 0)
        rows = []
        for i, level in enumerate(levels):
            for j in range(5 + p + (k*3 + i*5) % 8):
                row = [(rng.randint(-300, 300) + 30*i - 5*a)/16 for a in range(p)]
                rows.append((level, row))
        if k % 3 == 1:
            rows.extend([(3 if levels[0] == 1 else "other", [50]*p)]*2)
        rng.shuffle(rows)
        groups, values = zip(*rows, strict=True)
        yield f"grid_{k}", *fixture(values, groups, annotation=annotation, encoded=encoded,
                                    transpose=k % 2 == 1, reverse=k % 4 >= 2, permute=k % 6 != 0,
                                    renamed=k % 7 == 1, by_id=k % 8 == 0, extra=k % 3 == 2, switch=k % 7 == 3)


def originals(name, raw):
    assert name == NAME and sha256(raw).hexdigest() == TABLES
    tables = {}
    for line in raw.decode().splitlines():
        key, sample, group, fields, values = line.split("\t")
        tables.setdefault(key, []).append((sample, group, fields.split("|"), list(map(float, values.split("|")))))
    for i, (key, rows) in enumerate(tables.items()):
        ids, groups, fields, x = zip(*rows, strict=True)
        assert all(f == fields[0] for f in fields)
        yield "source_"+key, *fixture(x, groups, ids=ids, variables=fields[0], annotation=i == 2, by_id=i == 3,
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
    selected = [opts["group_a"], opts["group_b"]]
    blocks = {key: data.loc[tags == key] for key in selected}
    used = {k: list(x.index) for k, x in blocks.items()}
    excluded = list(tags.index[~tags.isin(selected)])
    x, y = [blocks[k].to_numpy(dtype=float) for k in selected]
    return x, y, used, excluded, list(data.columns)


def result(used, excluded, features, values):
    t2, f, u, w, p, m, n, q = values
    assert [len(g) for g in used.values()] == [m, n] and len(features) == q
    assert u == q and w == m+n-q-1
    vector = [float(t2), float(f), int(u), int(w), float(p), int(m), int(n), int(q)]
    form = dict(dims=["statistic", "value"], labels={"statistic": {k: i for i, k in enumerate(FIELDS)}, "value": {"value": 0}},
                info={"missing_code": None}, data=[[v] for v in vector], axis_info={})
    a, b = used
    summary = dict(zip(FIELDS, vector, strict=True))
    summary.update(group_a=a, group_b=b, samples=used, excluded=excluded,
                   features=features, probability_underflow=bool(p == 0))
    return dict(form=form, summary=summary)


def independent(name, args, opts):
    assert name == NAME
    from statsmodels.stats.multivariate import test_mvmean_2indep
    from scipy.stats import ttest_ind
    x, y, used, excluded, features = extract(args, opts)
    if x.shape[1] == 1:
        q = ttest_ind(x[:, 0], y[:, 0], equal_var=True)
        values = [q.statistic*q.statistic, q.statistic*q.statistic, 1, q.df, q.pvalue]
    else:
        q = test_mvmean_2indep(x, y)
        values = [q.t2, q.statistic, *q.df, q.pvalue]
    return result(used, excluded, features, [*values, len(x), len(y), len(features)])


def direct(r, name, cases):
    assert name == NAME
    sources, lines = {}, []
    for k, (args, params) in cases.items():
        x, y, used, excluded, features = extract(args, params)
        lines.append("\t".join(map(str, [k, len(x), len(y), len(features), *x.ravel().tolist(), *y.ravel().tolist()]))+"\n")
        sources[k] = used, excluded, features
    with tempfile.TemporaryDirectory() as d:
        file = Path(d)/"samples.tsv"
        file.write_bytes("".join(lines).encode())
        raw = subprocess.check_output([r, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", str(file)])
    header, *rows = raw.decode().splitlines()
    output, trace = {}, {}
    for row in rows:
        key, *items = row.split("\t")
        z = list(map(float, items))
        assert len(z) == 9 and all(map(math.isfinite, z))
        output[key] = result(*sources[key], z[:8])
        trace[key] = z
    assert output.keys() == cases.keys()
    return header.split("\t"), output, trace


def numbers(record):
    return [row[0] for row in record["form"]["data"]]


def compare(name, args, opts, actual, expected):
    assert name == NAME and actual.keys() == expected.keys() == {"form", "summary"}
    f, g = actual["form"], expected["form"]
    assert f.keys() == g.keys()
    for prop in ("dims", "labels", "axis_info", "info"):
        assert f[prop] == g[prop]
    z, ref = actual["summary"], expected["summary"]
    assert z.keys() == ref.keys()
    for field in (*FIELDS[2:4], *FIELDS[5:], "group_a", "group_b", "features", "samples", "excluded", "probability_underflow"):
        assert z[field] == ref[field]
    for item in (actual, expected):
        assert item["form"]["data"] == [[item["summary"][k]] for k in FIELDS]
    assert z["T2"] >= 0 and z["F"] >= 0 and 0 <= z["p"] <= 1
    err = [abs(x-y) for x, y in zip(numbers(actual), numbers(expected), strict=True)]
    assert all(map(math.isfinite, err)) and max(err) <= LIMIT and err[4] <= P_LIMIT, err
    return dict(max_abs=max(err), probability=err[4], T2=err[0], F=err[1], aligned_ids=True, no_missing=True)


def baseline():
    return [[-1, 0], [1, 0], [0, -1], [0, 1]]


def negatives(name):
    assert name == NAME
    rows = baseline()*2
    tags = ["A"]*4+["B"]*4

    def fresh():
        return fixture(rows, tags, extra=True, permute=False)

    for k in ["group_label", "group_a", "group_b"]:
        args, opts = fresh()
        del opts[k]
        yield "missing_"+k, args, opts
    for k in lib.metadata(name)["parameters"]:
        for j, v in enumerate(["", " ", None, [], False, 1, "no_such_name", "a\0b"]):
            args, opts = fresh()
            opts[k] = v
            yield f"param_{k}_{j}", args, opts
    for k, v in [("sample_dim", "feature"), ("feature_dim", "sample"), ("group_a", "B"), ("group_b", "A"),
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
        for field in ("sample", "feature"):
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
            args[port]["axis_info"]["feature"] = v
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
    args["measurements"]["info"]["encoders"] = {"feature": {"feature-1": {"text": 0}}}
    yield "categorical_measurement", args, opts
    args, opts = fixture(rows, tags, by_id=True, annotation=True)
    opts["sample_id"] = opts["group_label"]
    yield "same_field", args, opts
    yield "too_few", *fixture(rows, ["A"]*7+["B"])
    yield "df_zero", *fixture([[1, 2, 3]]*4, ["A", "A", "B", "B"])
    yield "constant", *fixture([[x, 1] for x, y in rows], tags)
    yield "dependent", *fixture([[x, y, x-y] for x, y in rows], tags)
    yield "extreme_mean", *fixture([[1e250], [1e250], [1], [0]], ["A", "A", "B", "B"])
    yield "extreme_contrast", *fixture([[1], [-1], [0], [2.**-600]], ["A", "A", "B", "B"])


def test_hotelling_statsmodels_and_scipy():
    pytest.importorskip("statsmodels")
    run = program()
    cases = list(examples(NAME))
    assert len(cases) == 96
    for _, args, opts in cases:
        before = deepcopy((args, opts))
        compare(NAME, args, opts, run(args, opts), independent(NAME, args, opts))
        assert before == (args, opts)


def test_hotelling_r_stats():
    r = os.environ.get("OPERONSI_HOTELLING_R")
    if not r:
        pytest.skip("Requires R with stats")
    raw = subprocess.check_output([r, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
    cases = {k: (f, p) for k, f, p in [*examples(NAME), *originals(NAME, raw)]}
    versions, outputs, traces = direct(r, NAME, cases)
    assert len(traces) == len(outputs) == len(cases) == 101 and len(versions) == 2
    run = program()
    for k, (args, opts) in cases.items():
        compare(NAME, args, opts, run(args, opts), outputs[k])


def test_hotelling_rejections():
    run = program()
    cases = list(negatives(NAME))
    assert len({k for k, _, _ in cases}) == len(cases) == 273
    for k, args, opts in cases:
        before = deepcopy((args, opts))
        try:
            run(args, opts)
        except ValueError as error:
            assert str(error) and (args, opts) == before
        else:
            pytest.fail(k)
    for value in [math.nan, math.inf, -math.inf, 10**600]:
        args, opts = fixture(baseline()*2, [0]*4+[1]*4)
        args["measurements"]["data"][0][0] = value
        with pytest.raises(ValueError):
            run(args, opts)
    for missing in [{}, None, {"measurements": {}}, {"groups": None}]:
        with pytest.raises(ValueError):
            run(missing, {})


def test_hotelling_reorder_and_exact_names():
    run = program()
    levels = ["01"]*4 + ["1"]*4 + ["2"]*2
    data = baseline() + [[a+1, b+2] for a, b in baseline()] + [[1, 2], [4, 8]]
    for annotation in (False, True):
        for reverse in (False, True):
            for by_id in (False, True):
                args, opts = fixture(data, levels, reverse=reverse, by_id=by_id, annotation=annotation)
                z = run(args, opts)["summary"]
                assert z["group_a"] == "01" and z["group_b"] == "1" and z["T2"] == 15
                assert z["samples"]["1"] == [f"location-{i}" for i in range(4, 8)]
                assert z["excluded"] == ["location-8", "location-9"]
                assert math.isclose(z["p"], (6/21)**2.5, rel_tol=1e-14)


def test_hotelling_invariance_and_pooled_rank():
    run = program()
    levels = [0]*4 + [1]*4
    x = baseline() + [[a-2, b+1] for a, b in baseline()]
    expected = run(*fixture(x, levels))
    for p, q, o in [(-1074, -1074, 0), (900, -963, 0), (0, 0, 2**51)]:
        u = [[math.ldexp(a+o, p), math.ldexp(b-o, q)] for a, b in x]
        assert run(*fixture(u, levels, transpose=True, reverse=True)) == expected
    minimal = [[-1, 0], [1, 0], [2, 1], [2, -1]]
    z = run(*fixture(minimal, [0, 0, 1, 1]))["summary"]
    assert z["T2"] == 4 and z["df2"] == 1 and math.isclose(z["p"], 1/math.sqrt(3), rel_tol=1e-14)


def test_hotelling_package(tmp_path):
    from scripts.verify_operator_assets import operators
    from operonsi.capsules import validation
    wheel = lib.build(tmp_path)
    (meta, files), = operators(wheel)
    assert meta == lib.metadata(NAME) and files["operator.py"] == lib.source(NAME)
    key = meta["library_id"], meta["library_version"], meta["operator_id"]
    assert sha256(files["validation.json"]).hexdigest() == lib.MEASUREMENTS[NAME]
    validation.check_files(key, (meta, files["operator.py"].decode()), files)
    cases = json.loads(files["validation.json"])["cases"]
    assert len(cases) == 202 and len({x["input"]["key"] for x in cases}) == 101
    assert all(x["conclusion"] == "pass" for x in cases)
