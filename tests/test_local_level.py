"""Scientific checks under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from hashlib import sha256
import math
import os
from pathlib import Path
import random
import subprocess
import tempfile

import pytest

from library.local_level import state
from scripts import build_local_level_library as lib


FILTER, SMOOTHER = lib.METHODS
LIMIT = 5e-10
STATE_LIMIT = 2e-11
SERIES = "d4fcafe79cddc9ef7dd4edeb637f9e18b58044db9e650d4ef9f5e67823aa97d9"
REFERENCE = Path(__file__).with_name("local_level_reference.R")


def keys(name):
    assert name in lib.METHODS
    return ("process_variance", "observation_variance") if name == FILTER else ("process_var", "obs_var")


def fixture(name, observations, *, q=None, r=None, start=None, transpose=False, custom=False, more=False,
            annotated=False, id_prefix="r"):
    rows, fields = ("sample", "feature") if custom else ("row", "field")
    p = dict(row_dim=rows, field_dim=fields) if custom else {}
    for k, value in zip(keys(name), (q, r), strict=True):
        if value is not None:
            p[k] = value
    if start:
        p.update(initial_mean=start[0], initial_variance=start[1])
    idx = {id_prefix + str(i): i for i in reversed(range(len(observations)))}
    names = {"signal": 0}
    values = [[v] for v in observations]
    if more:
        p["value_label"] = "signal"
        names["aux"] = 1
        for i, row in enumerate(values):
            row.append(i % 2)
    info, axis_info = {"missing_code": None}, {}
    if annotated:
        info.update(representation="table", site=[i % 2 for i in range(len(idx))],
                    tag=["节点 " + str(i) for i in range(len(idx))], unit=["m"] * len(names),
                    encoders={rows: {"site": {"north": 0, "south": 1}}}, other="input only")
        axis_info = {rows: ["site", "tag"], fields: ["unit"]}
        if more:
            info["encoders"][fields] = {"aux": {"one": 1, "zero": 0}}
    dims = [rows, fields]
    if transpose:
        dims.reverse()
        values = [list(c) for c in zip(*values, strict=True)]
    return {"form": dict(dims=dims, data=values, labels={rows: idx, fields: names}, info=info, axis_info=axis_info)}, p


def examples(name):
    for key, values, options in [
        ("one", [2], {}), ("constant", [-2.5] * 7, dict(annotated=True)),
        ("zero", [0, 0, 0], dict(start=(0, .25))), ("increasing", list(range(12)), dict(q=.125)),
        ("short", [7, -7], dict(q=.1, r=.45, annotated=True, more=True)),
        ("gaps", [1, None, None, -4, None, 4], dict(transpose=True, custom=True, annotated=True)),
        ("interior", [1, None, 2, None, -1.25, None], dict(more=True, q=2, r=.25)),
        ("trailing", [3] + [None] * 20, dict(r=.25, q=1.75)),
        ("missing_start", [None, 3, None, -.1], dict(start=(.5, .75), annotated=True)),
        ("selected", [3.25, 5, 9, 6, -1], dict(more=True, custom=True, transpose=True, annotated=True)),
        ("unicode", [4, -5.5, 1.5], dict(id_prefix="测量 β", annotated=True, custom=True)),
        ("quoted", [-4, 0, .125], dict(id_prefix='a,"X" ', transpose=True)),
        ("fractional", [.1, -.025, .00005, 2.75], dict(start=(1.0, 1.1), r=.09, q=.003)),
        ("almost_constant", [2 + k * 2**-45 for k in range(18)], dict(q=.02, r=.1)),
        ("known", [-1, 0, 2.5, 10], dict(q=2, r=3, start=(4, 5))),
        ("double", [1 / 3, -2 / 3, math.pi, math.e], dict(custom=True)),
    ]:
        yield key, *fixture(name, values, **options)
    rng = random.Random(730415)
    for i in range(80):
        n = rng.randrange(3, 36)
        start = (rng.uniform(-3, 3), rng.choice([.125, 2., 23.])) if i % 4 == 1 else None
        seq = [rng.uniform(-10, 10) if j == 0 or i % 3 == 0 or rng.random() > .28 else None for j in range(n)]
        if start and i % 8 == 1:
            seq[0], seq[1] = None, float(i % 7)
        yield f"grid_{i:03}", *fixture(name, seq, q=rng.choice([.04, .5, 1., 1.75, 4.]),
                                      r=rng.choice([.125, .3, 2., 9.]), start=start, transpose=bool(i % 2),
                                      more=i % 5 == 0, custom=i % 3 == 2, annotated=i % 7 < 3)


def originals(name, raw):
    assert sha256(raw).hexdigest() == SERIES
    for i, line in enumerate(raw.decode().splitlines()):
        label, *values = line.split("\t")
        y = [float(x) / 100 for x in values]
        yield "source_" + label, *fixture(name, y, q=.17, r=.43, transpose=bool(i % 2), id_prefix=label)


def extract(name, args, opts):
    f = args["form"]
    row = opts.get("row_dim", "row")
    col = opts.get("field_dim", "field")
    key = opts.get("value_label", next(iter(f["labels"][col])))
    j = f["labels"][col][key]
    y = [v[j] for v in f["data"]] if f["dims"][0] == row else f["data"][j]
    q, r = [opts.get(k, 1.) for k in keys(name)]
    m = opts.get("initial_mean", y[0])
    p = opts.get("initial_variance", r if name == SMOOTHER else q + 1)
    return y, q, r, m, p, key


def reference_output(name, args, opts, states, score):
    values, q, r, prior, variance, label = extract(name, args, opts)
    rows = opts.get("row_dim", "row")
    field = opts.get("field_dim", "field")
    source = args["form"]
    names = source["axis_info"].get(rows, [])
    retained = {"missing_code": None}
    for k in names:
        retained[k] = source["info"][k]
    codes = source["info"].get("encoders", {}).get(rows)
    if codes:
        retained["encoders"] = {rows: codes}
    labels = {rows: source["labels"][rows]}
    data = []
    if name == FILTER:
        labels[field] = dict(time=0, observed=1, filtered_mean=2, filtered_variance=3, innovation=4, gain=5)
        for i, (mean, cov, delta, gain, _, _) in enumerate(states):
            data.append([i, values[i], mean, cov, delta, gain])
    else:
        labels[field] = dict(observed=0, filtered_mean=1, filtered_var=2, smoothed_mean=3, smoothed_var=4)
        for i, (mean, cov, _, _, sm, sc) in enumerate(states):
            data.append([values[i], mean, cov, sm, sc])
    n = sum(v is not None for v in values)
    known = "initial_mean" in opts
    summary = dict(initial_mean=prior, initial_variance=variance, explicit_prior=known, observed=n,
                   missing=len(values) - n, scored=n if known else n - 1, value_label=label,
                   process_variance=q, observation_variance=r, log_likelihood=score)
    return dict(form=dict(data=data, dims=[rows, field], labels=labels, info=retained,
                          axis_info={rows: names} if names else {}), summary=summary)


def independent(name, args, opts):
    import numpy as np
    from statsmodels.tsa.statespace.structural import UnobservedComponents

    y, q, r, prior, variance, _ = extract(name, args, opts)
    model = UnobservedComponents(np.asarray(y, dtype=float), level="local level")
    assert model.param_names == ["sigma2.irregular", "sigma2.level"]
    model.initialize_known(np.array([prior], dtype=float), np.array([[variance]], dtype=float))
    model.ssm.tolerance = 0
    out = model.smooth([r, q], return_ssm=True)
    records = [(float(out.filtered_state[0, i]), float(out.filtered_state_cov[0, 0, i]),
                None if obs is None else float(out.forecasts_error[0, i]), float(out.kalman_gain[0, 0, i]),
                float(out.smoothed_state[0, i]), float(out.smoothed_state_cov[0, 0, i])) for i, obs in enumerate(y)]
    score = math.fsum(out.llf_obs[0 if "initial_mean" in opts else 1:])
    return reference_output(name, args, opts, records, score)


def direct(program, name, cases):
    lines = []
    for key, (a, o) in cases.items():
        y, q, r, m, p, _ = extract(name, a, o)
        lines.append("\t".join("NA" if x is None else str(x) for x in [key, q, r, m, p, *y]))
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "series.tsv"
        src.write_text("\n".join(lines) + "\n", encoding="utf-8")
        text = subprocess.check_output([program, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", str(src)])
    first, *raw = text.decode().splitlines()
    traces = {k: [] for k in cases}
    for line in raw:
        key, idx, *values = line.split("\t")
        assert len(values) == 6 and int(idx) == 1 + len(traces[key])
        traces[key].append([None if x == "NA" else float(x) for x in values])
    results = {}
    for key, (a, o) in cases.items():
        y, q, r, m, p, _ = extract(name, a, o)
        states, terms = [], []
        for i, (obs, trace) in enumerate(zip(y, traces[key], strict=True)):
            mf, pf, pred, ms, ps, residual = trace
            gain, delta = 0., None
            if obs is not None:
                gain = pf / r
                delta = residual * math.sqrt(pred + r)
                if i or "initial_mean" in o:
                    terms.append(-.5 * (math.log(2 * math.pi * (pred + r)) + residual**2))
            else:
                assert residual is None
            states.append((mf, pf, delta, gain, ms, ps))
        results[key] = reference_output(name, a, o, states, math.fsum(terms))
    return first.split("\t"), results, traces


def numbers(output):
    return [x for row in output["form"]["data"] for x in row if x is not None] + [output["summary"]["log_likelihood"]]


def compare(name, args, opts, actual, expected):
    assert actual.keys() == expected.keys() == {"form", "summary"}
    for obj in (actual, expected):
        assert obj["form"].keys() == {"dims", "labels", "data", "axis_info", "info"}
    f, g = actual["form"], expected["form"]
    for k in ("dims", "labels", "axis_info", "info"):
        assert f[k] == g[k]
    assert {k: v for k, v in actual["summary"].items() if k != "log_likelihood"} == {
        k: v for k, v in expected["summary"].items() if k != "log_likelihood"}
    errors = [0.]
    for a, b in zip(f["data"], g["data"], strict=True):
        for x, y in zip(a, b, strict=True):
            assert (x is None) == (y is None)
            if x is not None:
                assert math.isfinite(x) and math.isfinite(y)
                errors.append(abs(x - y))
        if name == FILTER:
            assert a[0:2] == b[0:2] and a[3] > 0 and 0 <= a[5] <= 1
        else:
            assert a[0] == b[0] and 0 < a[4] <= a[2] + STATE_LIMIT
    dev = abs(actual["summary"]["log_likelihood"] - expected["summary"]["log_likelihood"])
    assert dev <= LIMIT and max(errors) <= STATE_LIMIT, (dev, max(errors))
    return dict(max_abs=max(dev, max(errors)), cells=len(errors) - 1, state=max(errors), score=dev,
                identical_missingness=True, aligned_axes=True)


def negatives(name):
    a, o = fixture(name, [2, None, 4], more=True, annotated=True)
    for key in keys(name) + ("initial_variance",):
        for i, x in enumerate((False, 0, -.0001, None, "1", [], {}, 2**53 + 1)):
            params = dict(o, **{key: x})
            if key == "initial_variance":
                params["initial_mean"] = 1.
            yield f"bad_{key}_{i}", deepcopy(a), params
    for key in ("row_dim", "field_dim", "value_label"):
        for i, val in enumerate((None, True, "", " ", "absent", [], {}, "x\0")):
            yield f"wrong_{key}_{i}", deepcopy(a), dict(o, **{key: val})
    for key, changes in {
        "no_selection": {"value_label": None}, "ambiguous_axis": {"row_dim": "field"},
        "removed_binding": {"output": "other"}, "extra": {"unused": 3},
        "only_prior_mean": {"initial_mean": .1}, "only_prior_variance": {"initial_variance": 1.},
        "boolean_prior": {"initial_mean": False, "initial_variance": 1.}, "coded": {"value_label": "aux"},
        "prior_range": {"initial_mean": 1e308, "initial_variance": 1.},
        "variance_below_binary64": {keys(name)[1]: 5e-324, "initial_mean": 2., "initial_variance": 5e-324},
    }.items():
        params = {} if key == "no_selection" else dict(o, **changes)
        yield key, deepcopy(a), params
    for k in a["form"]:
        b = deepcopy(a)
        del b["form"][k]
        yield "missing_" + k, b, dict(o)
    for key, val in {"missing_code": -1, "transform": "zscore", "method": "dense", "normal_score": True,
                     "lower": 1, "upper": 99, "alphabet": "xyz", "ploidy": 2}.items():
        b = deepcopy(a)
        b["form"]["info"][key] = val
        yield "conflict_" + key, b, dict(o)
    for i, val in enumerate(("scaled", "impute", "rank", "log_transform", None, False, {}, [])):
        b = deepcopy(a)
        b["form"]["info"]["representation"] = val
        yield f"representation_{i}", b, dict(o)
    for k, path, val in [
        ("no_rows", "data", []), ("empty_row", "data", [[]]), ("non_list", "data", {}),
        ("ragged", "data/1", [3]), ("no_values", "data", [[None, 0], [None, 1], [None, 0]]),
        ("initial_missing", "data/0/0", None), ("logical", "data/1/0", True),
        ("rounded", "data/0/0", 2**53 + 1), ("nested", "data/0/0", [1]), ("string", "data/2/0", "7"),
        ("unknown_code", "data/0/1", 3), ("two_dimensions", "dims", ["row", "row"]),
        ("extra_axis", "dims", ["row", "field", "unit"]), ("wrong_dims", "dims", ["field", "row"]),
        ("no_headers", "labels", {}), ("reused_id", "labels/row/r1", 0),
        ("boolean_id", "labels/row/r1", True), ("out_of_bounds", "labels/field/aux", 2),
        ("blank_label", "labels/field", {"signal": 0, " ": 1}),
        ("annotation_twice", "axis_info/row", ["tag", "tag"]), ("no_binding", "axis_info/row", ["other"]),
        ("empty_property", "info/site", [0, 1]), ("nested_property", "info/tag", [0, {}, 2]),
        ("reserved", "axis_info/row", ["missing_code"]), ("cross_axis", "axis_info/field", ["site"]),
        ("bad_codec", "info/encoders/row/site", {"one": 1, "other": 1}),
        ("bad_level", "info/site", [0, 1, 3]), ("no_encoder", "info/encoders", None),
        ("stale", "info/encoders/row", {"lost": {"zero": 0}}),
        ("row_label", "info/encoders/row", {"r1": {"zero": 0}}),
        ("selected_encoder", "info/encoders/field", {"signal": {"one": 1}}),
        ("bad_code_axis", "info/encoders", {"extra": {}}), ("bad_names", "axis_info/row", ["tag", []]),
    ]:
        b = deepcopy(a)
        part = b["form"]
        *prefix, last = path.split("/")
        for sub in prefix:
            part = part[int(sub) if sub.isdecimal() else sub]
        part[int(last) if last.isdecimal() else last] = val
        yield k, b, dict(o)
    b = deepcopy(a)
    del b["form"]["info"]["missing_code"]
    yield "absent_marker", b, dict(o)


@pytest.mark.parametrize("name", lib.METHODS)
def test_direct_kalman_against_statsmodels(name):
    pytest.importorskip("statsmodels.tsa.statespace.structural")
    for _, a, o in examples(name):
        before = deepcopy((a, o))
        out = state._run(a, o, name == SMOOTHER)
        assert before == (a, o)
        compare(name, a, o, out, independent(name, a, o))


@pytest.mark.parametrize("name", lib.METHODS)
def test_kalman_run_and_smooth_against_r(name):
    r = os.environ.get("OPERONSI_LOCAL_LEVEL_R")
    if not r:
        pytest.skip("Requires R stats")
    raw = subprocess.check_output([r, "--vanilla", "--slave", "-f", str(REFERENCE), "--args", "data"])
    cases = {k: (a, o) for k, a, o in [*examples(name), *originals(name, raw)]}
    _, outputs, _ = direct(r, name, cases)
    for k, (a, o) in cases.items():
        compare(name, a, o, state._run(a, o, name == SMOOTHER), outputs[k])


@pytest.mark.parametrize("name", lib.METHODS)
def test_local_level_invalid_inputs(name):
    items = list(negatives(name))
    assert len({k for k, _, _ in items}) == len(items) > 100
    for key, a, o in items:
        with pytest.raises(ValueError, match="."):
            state._run(a, o, name == SMOOTHER)
    for value in (math.nan, -math.inf, math.inf):
        a, o = fixture(name, [1, value])
        with pytest.raises(ValueError):
            state._run(a, o, name == SMOOTHER)


def test_local_level_initialization_and_missingness():
    series = [2., None, 4., None]
    a, o = fixture(FILTER, series)
    assert state._run(a, o, False)["form"]["data"][0][3] == 2 / 3
    assert state._run(a, o, True)["form"]["data"][0][2] == .5
    o.update(initial_mean=2, initial_variance=1)
    forward = state._run(a, o, False)
    backward = state._run(a, o, True)
    assert forward["summary"] == backward["summary"]
    for f, s in zip(forward["form"]["data"], backward["form"]["data"], strict=True):
        assert f[1:4] == s[:3]
        if f[1] is None:
            assert f[4:] == [None, 0.]
    assert backward["form"]["data"][-1][1:3] == backward["form"]["data"][-1][3:]


def test_local_level_package(tmp_path):
    from scripts.verify_operator_assets import operators
    from operonsi.capsules import validation
    import json

    contents = list(operators(lib.build(tmp_path)))
    assert len(contents) == 2
    for meta, files in contents:
        name = meta["operator_id"].split(".")[-1]
        key = meta["library_id"], meta["library_version"], meta["operator_id"]
        assert meta == lib.metadata(name)
        assert files["operator.py"] == lib.source(name)
        validation.check_files(key, (meta, files["operator.py"].decode()), files)
        cases = json.loads(files["validation.json"])["cases"]
        assert len(cases) == 202 and len({x["input"]["key"] for x in cases}) == 101
        assert len({x["reference"]["implementation"] for x in cases}) == 2
        for item in cases:
            assert item["tolerance"] == LIMIT and item["conclusion"] == "pass"
            details = item["input"]
            a, o = {"form": details["form"]}, item["parameters"]
            out = state._run(a, o, name == SMOOTHER)
            assert out == details["observed_outputs"]
            assert details["comparison"] == compare(name, a, o, out, details["reference_outputs"])


@pytest.mark.parametrize("name", lib.METHODS)
def test_large_constant_and_small_update(name):
    from fractions import Fraction

    for base in (1.1e85, 1e100, 1e180, 1e300):
        for v in (base, -base):
            for values, opts in [
                ([v, v, v], {}), ([v, None, v, None, v], {}),
                ([v, 0, v], dict(start=(v, 1), q=1, r=base)),
                ([v, 0, None, v], dict(start=(v, 1), q=1, r=base)),
                ([0, v, v], dict(start=(0, base), q=base, r=1)),
            ]:
                a, o = fixture(name, values, **opts)
                actual = state._run(a, o, name == SMOOTHER)
                y, q, r, m, p, _ = extract(name, a, o)
                q, r, m, p = map(Fraction, (q, r, m, p))
                track, costs = [], []
                for i, obs in enumerate(y):
                    if i:
                        p += q
                    e, g = None, Fraction(0)
                    if obs is not None:
                        e, u = Fraction(obs)-m, p+r
                        if i or "initial_mean" in o:
                            costs.append(-.5*(math.log(2*math.pi) + math.log(float(u)) + float(e*e/u)))
                        g = p/u
                        m += g*e
                        p -= g*p
                    track.append((m, p, e, g))
                score = actual["summary"]["log_likelihood"]
                assert math.isclose(score, math.fsum(costs), rel_tol=3e-14)
                for i in reversed(range(len(y))):
                    m, p, e, g = track[i]
                    if i == len(y)-1:
                        level, var = m, p
                    else:
                        weight = p/(p+q)
                        level = m + weight*(level-m)
                        var = p + weight**2 * (var-p-q)
                    ref = [i, y[i], m, p, e, g] if name == FILTER else [y[i], m, p, level, var]
                    for got, target in zip(actual["form"]["data"][i], ref, strict=True):
                        if target is None:
                            assert got is None
                        else:
                            assert math.isclose(got, float(target), rel_tol=3e-14, abs_tol=0)
