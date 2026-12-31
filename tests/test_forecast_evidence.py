"""Independent prediction and sequence comparisons under docs/protocol/operator.md."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations, product
import json
import math
from pathlib import Path
from random import Random
from statistics import mean
from tempfile import TemporaryDirectory

import numpy as np
import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_forecast_library as library
from scripts.check_form_info import check_writes


SPLIT = {"binary_set", "interval"}
FIELDS = {
    "interval": "observed prediction lower_limit upper_limit width covered",
    "binary_set": "observed probability threshold include_0 include_1 set_size covered",
    "viterbi": "index symbol state log_emission",
    "local_level": "index observed filtered_mean filtered_variance innovation gain",
    "changepoints": "start_index end_index length mean std",
}
DISCRETE = set("index state symbol start_index end_index length covered include_0 include_1 set_size rank".split())
COMMON = ["original", "transposed", "reversed", "nonstandard_labels", "renamed_key"]
EXTRA = {
    "interval": ["median", "ties", "missing_truth", "exact_rank", "zero", "interleaved", "negative"],
    "binary_set": ["median", "ties", "missing_truth", "exact_rank", "zero", "interleaved", "both"],
    "viterbi": ["three", "tie", "rare", "zero", "single", "aligned", "subnormal"],
    "local_level": ["gap", "multiple", "one", "custom", "leading", "small", "unequal"],
    "changepoints": ["three", "huge_offset", "constant", "singleton", "tail", "negative", "fractional"],
}
ATOL = 1e-9


def _index(names):
    return {k: i for i, k in reversed(list(enumerate(names)))}


def _table(fields, rows, ids, case, key):
    names = [str(j) for j in range(len(rows))]
    if case == "nonstandard_labels":
        names = ["obs-" + k for k in ids]
    dims = ["sample", "feature"]
    if case == "transposed":
        dims.reverse()
        rows = [list(r) for r in zip(*rows, strict=True)]
    return dict(dims=dims, data=rows, labels=dict(sample=_index(names), feature=_index(fields)),
                axis_info={"sample": [key, "batch"]}, info={
                    key: ids, "missing_code": None, "batch": ["b"] * len(ids),
                    "encoders": {"sample": {"batch": {"b": 0}}}, "comment": "unrelated"})


def fixture(name, case):
    key = "记录编号" if case == "renamed_key" else "sid"
    p = dict(sample_key=key)
    inputs = {}
    if name in SPLIT:
        p.update(response="y", prediction="estimate", phase="phase", alpha=.25)
        fields = ["y", "estimate", "phase"]
        if name == "interval":
            rows = [[1, 0, 0], [6, 8, 0], [-4, -1, 0], [0, 4, 0], [9, 5, 1], [0, 3, 1]]
        else:
            rows = [[0, .125, 0], [1, .75, 0], [0, .375, 0], [1, .5, 0], [0, .5, 1], [1, .625, 1]]
        if case in ("median", "ties"):
            p["alpha"] = .5
            if case == "ties":
                rows[3] = rows[2].copy()
        elif case == "exact_rank":
            rows.pop(0)
        elif case == "zero":
            for r in rows[:-2]:
                r[1] = r[0]
        elif case == "missing_truth":
            rows[-1][0] = None
        elif case == "negative":
            rows[-1][:2] = [-10, -6]
        elif case == "both":
            rows[0][1] = .875
        elif case == "interleaved":
            rows = rows[::2] + rows[1::2]
    elif name == "local_level":
        fields = ["measurement"]
        p.update(value=fields[0], process_variance=.125, observation_variance=.25)
        x = [2., 5., -1., .25, 6., 1., -3.]
        if case == "gap":
            x[2] = None
        elif case == "multiple":
            x[1] = x[2] = x[-1] = None
        elif case == "one":
            x = [1.25]
        elif case in ("custom", "leading"):
            p.update(initial_mean=-2., initial_variance=.75)
            if case == "leading":
                x[0] = None
        elif case == "small":
            p.update(process_variance=1e-5, observation_variance=.001)
        elif case == "unequal":
            p.update(process_variance=.015625, observation_variance=12.)
        rows = [[v] for v in x]
    elif name == "changepoints":
        fields = ["signal"]
        p.update(value=fields[0], min_size=2, penalty=2.25)
        x = [1, 1, 2, 1, 6, 6, 7, 6]
        if case == "three":
            x = [3, 2, 7, 8, 7, -1, -2, -2]
        elif case == "huge_offset":
            x = [10**12 + v for v in x]
        elif case == "constant":
            x = [3] * 8
        elif case == "singleton":
            p["min_size"] = 1
            x = [0, 0, 9, 0, 0]
        elif case == "tail":
            p["min_size"] = 3
            x = [1, 1, 1, 1, 1, 1, 5, 5]
        elif case == "negative":
            x = [-v for v in x]
        elif case == "fractional":
            x = [v / 4 for v in x]
        rows = [[v] for v in x]
    else:
        assert name == "viterbi"
        p.update(symbol="symbol")
        fields = [p["symbol"]]
        seq = [0, 0, 1, 1, 1, 0]
        a, b = [[.875, .125], [.25, .75]], [[.875, .125], [.125, .875]]
        if case in ("three", "tie"):
            a = [[.5, .375, .125], [.125, .75, .125], [.125, .375, .5]]
            b = [[.75, .125, .125], [.125, .75, .125], [.125, .125, .75]]
            seq = [2, 2, 1, 1, 0] if case == "tie" else [2, 2, 1, 1, 0, 0]
        elif case == "single":
            seq = [1]
        elif case in ("rare", "subnormal"):
            seq = [1]
            u, v = (2**-50, 2**-45) if case == "rare" else (5e-324, 1e-320)
            b = [[1-u, u], [1-v, v]]
        elif case == "zero":
            b = [[1., 0.], [0., 1.]]
        states = ["cold", "warm", "中"][:len(a)]
        codes = [str(i) for i in range(len(b[0]))]
        if case == "aligned":
            a.reverse()
            codes.reverse()
            b = [r[::-1] for r in b]
        inputs["transition"] = _table(states, a, states[::-1] if case == "aligned" else states[:], case, key)
        inputs["emission"] = _table(codes, b[::-1], states[::-1], case, key)
        rows = [[v] for v in seq]
    ids = ["001", "1", "甲", "x,y", "005", "6", "Z", "A", "B", "C"][:len(rows)]
    if case == "reversed":
        rows.reverse()
        ids.reverse()
    return {"form": _table(fields, rows, ids, case, key), **inputs}, p


def _frame(form, key):
    import pandas as pd

    labels = form["labels"]["feature"]
    data = np.asarray(form["data"], dtype=float)
    return pd.DataFrame(data if form["dims"][0] == "sample" else data.T,
                        columns=sorted(labels, key=labels.get), index=form["info"][key])


def _split(name, f, p):
    from crepes import ConformalClassifier, ConformalRegressor

    train, test = f[f[p["phase"]] == 0], f[f[p["phase"]] == 1]
    a = p["alpha"]
    residuals = (train[p["response"]] - train[p["prediction"]]).to_numpy()
    scores = np.abs(residuals)
    n = len(scores)
    rank = n + 1 - math.floor(Fraction(str(a)) * (n + 1))
    q = float(np.partition(scores, rank-1)[rank-1])
    y, pred = (test[p[k]].to_numpy() for k in ("response", "prediction"))
    rows = []
    if name == "interval":
        ref = ConformalRegressor().fit(residuals)
        limits = ref.predict_int(pred, confidence=1-a)
        assert np.array_equal(limits, np.column_stack([pred-q, pred+q]))
        for truth, x, (lo, hi) in zip(y, pred, limits, strict=True):
            rows.append([None if np.isnan(truth) else float(truth), float(x), float(lo), float(hi), float(hi-lo),
                         None if np.isnan(truth) else int(lo <= truth <= hi)])
        method = "crepes.ConformalRegressor.predict_int, absolute residuals"
    else:
        ref = ConformalClassifier().fit(scores)
        probabilities = ref.predict_p(np.column_stack([pred, 1-pred]), smoothing=False)
        # Unsmoothed split conformal sets use a strict p > alpha, including score ties.
        sets = (probabilities > a).astype(int)
        assert np.array_equal(sets, np.column_stack([pred, 1-pred]) <= q)
        for truth, x, membership in zip(y, pred, sets.tolist(), strict=True):
            rows.append([None if np.isnan(truth) else float(truth), float(x), 1-q, *membership, sum(membership),
                         None if np.isnan(truth) else membership[int(truth)]])
        method = "crepes.ConformalClassifier.predict_p, unsmoothed p > alpha, binary inverse probability"
    return (test.index.tolist(), rows, {"calibration_ids": train.index.tolist()},
            dict(rank=rank, cutoff=q), method + " and numpy.partition", ["crepes"])


def _filter(f, p):
    from statsmodels.tsa.statespace.kalman_filter import KalmanFilter

    y = f[p["value"]].to_numpy()
    model = KalmanFilter(k_endog=1, k_states=1)
    model.bind(y.copy().reshape(-1, 1))
    for key, value in dict(design=1., transition=1., selection=1., obs_cov=p["observation_variance"],
                           state_cov=p["process_variance"]).items():
        model[key] = np.array([[value]])
    m = p.get("initial_mean", y[0])
    v = p.get("initial_variance", 1.) + p["process_variance"]
    model.initialize_known(np.array([m]), np.array([[v]]))
    ref = model.filter()
    rows = [[i, None if np.isnan(x) else float(x), float(ref.filtered_state[0, i]),
             float(ref.filtered_state_cov[0, 0, i]), None if np.isnan(x) else float(ref.forecasts_error[0, i]),
             float(ref.kalman_gain[0, 0, i])] for i, x in enumerate(y)]
    return (f.index.tolist(), rows, dict(prediction_only_ids=f.index[np.isnan(y)].tolist()), {},
            "statsmodels.tsa.statespace.kalman_filter.KalmanFilter, known prior before first update", ["statsmodels"])

def _segments(f, p):
    import ruptures as rpt

    x = f[p["value"]].to_numpy()
    n, minimum, penalty = len(x), p["min_size"], p["penalty"]
    centered = x - x[0]
    model = rpt.Dynp(model="l2", min_size=minimum, jump=1).fit(centered)
    candidates = []
    for k in range(n // minimum):
        ends = model.predict(n_bkps=k)
        candidates.append((model.cost.sum_of_costs(ends) + k * penalty, ends))
    loss, cuts = min(candidates)
    exact = list(map(Fraction, x))

    def objective(ends):
        sse = Fraction()
        for i, j in zip([0] + ends[:-1], ends, strict=True):
            mu = mean(exact[i:j])
            sse += sum((v - mu)**2 for v in exact[i:j])
        return sse + (len(ends)-1) * Fraction(penalty)

    options = []
    for k in range(n // minimum):
        for inner in combinations(range(minimum, n-minimum+1), k):
            ends = [*inner, n]
            if all(j-i >= minimum for i, j in zip([0] + ends[:-1], ends, strict=True)):
                options.append((objective(ends), len(ends), ends[::-1]))
    best, _, reverse = min(options)
    assert math.isclose(float(best), loss, abs_tol=ATOL) and objective(cuts) == best
    bounds = list(zip([0] + reverse[:0:-1], reverse[::-1], strict=True))
    groups = [f.index[i:j].tolist() for i, j in bounds]
    rows = [[i, j, j-i, float(np.mean(centered[i:j]) + x[0]), float(np.std(centered[i:j]))] for i, j in bounds]
    return ([g[0] for g in groups], rows, dict(segment_ids=groups), {},
            "ruptures.Dynp L2 centered at first value, jump 1, all eligible counts and exact partition enumeration",
            ["ruptures"])


def _path(f, inputs, p):
    from hmmlearn.hmm import CategoricalHMM

    seq = f[p["symbol"]].to_numpy(dtype=int)
    a, b = [_frame(inputs[k], p["sample_key"]) for k in ("transition", "emission")]
    states = a.columns.tolist()
    a = a.loc[states, states].to_numpy()
    b = b.loc[states, [str(i) for i in range(len(b.columns))]].to_numpy()
    k = len(a)
    model = CategoricalHMM(n_components=k, n_features=b.shape[1], init_params="", params="")
    model.startprob_ = np.full(k, 1 / k)
    model.transmat_, model.emissionprob_ = a, b
    log_prob, decoded = model.decode(seq[:, None], algorithm="viterbi")

    def probability(path):
        weight = Fraction(1, k)
        for t, j in enumerate(path):
            weight *= Fraction(b[j, seq[t]])
            if t:
                weight *= Fraction(a[path[t-1], j])
        return weight

    weights = {path: probability(path) for path in product(range(k), repeat=len(seq))}
    best = max(weights.values())
    assert best > 0 and weights[tuple(decoded)] == best
    assert abs(log_prob - (math.log(best.numerator) - math.log(best.denominator))) <= ATOL
    path = min((path for path, weight in weights.items() if weight == best), key=lambda key: key[::-1])
    rows = [[i, int(seq[i]), j, math.log(b[j, seq[i]])] for i, j in enumerate(path)]
    return (f.index.tolist(), rows, dict(states=states), dict(log_probability=float(log_prob)),
            "hmmlearn.CategoricalHMM.decode Viterbi with uniform prior and exhaustive rational paths, "
            "ties by lowest state in reverse time order", ["hmmlearn"])


def verify(name, case, inputs, params, observed):
    original, key = inputs["form"], params["sample_key"]
    f = _frame(original, key)
    if name in SPLIT:
        ref = _split(name, f, params)
    elif name == "changepoints":
        ref = _segments(f, params)
    elif name == "viterbi":
        ref = _path(f, inputs, params)
    else:
        ref = _filter(f, params)
    ids, data, categories, numbers, method, packages = ref
    fields = FIELDS[name].split()
    labels = original["labels"]["sample"]
    axis = sorted(labels, key=labels.get)
    expected_labels = dict(sample=_index([axis[f.index.get_loc(k)] for k in ids]), feature=_index(fields))
    assert observed.keys() == {"summary", "form"}
    out, summary = observed["form"], observed["summary"]
    assert out == dict(dims=["sample", "feature"], data=out["data"], labels=expected_labels,
                       axis_info={"sample": [key]}, info={"missing_code": None, key: ids})
    check_writes(out, selected=[key])
    assert summary == dict(parameters=params, output_ids=ids, **categories, **{k: summary[k] for k in numbers})
    actual, expected, counts, nulls = [], [], [], []

    def compare(field, target, value):
        if field in DISCRETE:
            assert type(value) is int and value == target
            counts.append(len(expected))
        assert type(value) in (int, float) and math.isfinite(value) and math.isfinite(target)
        expected.append(target)
        actual.append(value)

    for i, (ref_row, row) in enumerate(zip(data, out["data"], strict=True)):
        for j, (target, value) in enumerate(zip(ref_row, row, strict=True)):
            if target is None:
                assert value is None
                nulls.append([i, j])
            else:
                compare(fields[j], target, value)
    for field, target in numbers.items():
        compare(field, target, summary[field])
    error = validation._difference(expected, actual)
    assert error <= ATOL, (name, case, error, expected, actual)
    layout = dict(labels=expected_labels, axes=out["axis_info"], info=out["info"], nulls=nulls,
                  summary=categories, numeric_summary=list(numbers), discrete=counts)
    return dict(input=dict(source="Deterministic synthetic table, " + case, **inputs, layout=layout),
                parameters=params, reference=dict(implementation=method, version=", ".join(
                    k + " " + version(k) for k in [*packages, "numpy", "pandas"])),
                expected=expected, observed=actual, metric="max_abs", tolerance=ATOL,
                deviation=error, conclusion="pass",
                scope="Numeric cells in row order excluding nulls, then numeric log fields. Exact checks of discrete "
                      "values, IDs, axes, missingness, labels and annotations.",
                limitations="Small synthetic inputs. No guarantee of empirical coverage, model fit, independent "
                            "observations, appropriate penalties or accuracy on arbitrary scales.")


def measurement(name, source, run):
    results = []
    for case in COMMON + EXTRA[name]:
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == before
        results.append(verify(name, case, inputs, params, result))
    return dict(source_sha256=sha256(source).hexdigest(), cases=results)


def varied(name, run, count=16):
    results = []
    for trial in range(count):
        seed = 60211 + trial
        rng = Random(seed)
        inputs, params = fixture(name, "original")
        rows = inputs["form"]["data"]
        if name in SPLIT:
            params.update(alpha=rng.choice([.25, .375, .5, .75]))
            for row in rows:
                row[0] = rng.randrange(2) if name == "binary_set" else rng.randint(-4, 8)
                row[1] = rng.randrange(33) / 32 if name == "binary_set" else rng.randint(-20, 20) / 4
        elif name == "local_level":
            params.update(initial_mean=rng.random(), process_variance=2**rng.randint(-6, 3))
            for row in rows:
                row[0] = rng.random() * 10 if rng.randrange(4) else None
        elif name == "changepoints":
            params.update(min_size=rng.randint(1, 4), penalty=rng.randint(1, 16) / 2)
            for row in rows:
                row[0] = rng.randint(-9, 6) / 2
        else:
            for row in rows:
                row[0] = rng.randrange(2)
            for port in ("emission", "transition"):
                for row in inputs[port]["data"]:
                    v = rng.randint(1, 15) / 16
                    row[:] = [v, 1-v]
        results.append(verify(name, f"seed_{seed}", inputs, params, run(inputs, params)))
    return results


def invalid_inputs(name, run):
    failures = {}

    def reject(label, reason, change, port="form"):
        inputs, params = fixture(name, "original")
        f = inputs[port]
        change(f, f["info"], f["data"], params)
        before = deepcopy((inputs, params))
        with pytest.raises(ValueError, match=reason) as exc:
            run(inputs, params)
        assert before == (inputs, params)
        failures[label] = str(exc.value).splitlines()[-1]

    reject("missing_key", "Supply", lambda f, i, d, p: p.pop("sample_key"))
    reject("reserved", "reserved", lambda f, i, d, p: p.update(sample_key="spot"))
    reject("blank", "Invalid parameter", lambda f, i, d, p: p.update(sample_key=" "))
    reject("extra", "Supply", lambda f, i, d, p: p.update(extra="x"))
    reject("ragged", "rectangular", lambda f, i, d, p: d[-1].pop())
    reject("duplicate_id", "unique", lambda f, i, d, p: i["sid"].__setitem__(0, "1"))
    reject("blank_id", "unique", lambda f, i, d, p: i["sid"].__setitem__(0, " "))
    reject("encoded", "unencoded", lambda f, i, d, p: i["encoders"]["sample"].update(sid={}))
    reject("coded", "unencoded", lambda f, i, d, p: i["encoders"].update(
        feature={next(iter(f["labels"]["feature"])): {}}))
    reject("positions", "Invalid labels", lambda f, i, d, p: f["labels"]["sample"].update({"1": 0}))
    reject("axis", "axis annotations", lambda f, i, d, p: i["batch"].pop())
    reject("missing_marker", "marker", lambda f, i, d, p: i.pop("missing_code"))
    reject("wrong_marker", "marker", lambda f, i, d, p: i.update(missing_code=-1))
    for key in ("representation", "transform", "method", "normal_score", "upper", "lower", "alphabet", "ploidy"):
        reject(key, "Conflicting", lambda f, i, d, p: i.update({key: "unknown"}))
    if name in SPLIT:
        reject("alpha", "alpha", lambda f, i, d, p: p.update(alpha=1))
        reject("no_cutoff", "No finite", lambda f, i, d, p: p.update(alpha=.1))
        reject("alias", "distinct existing", lambda f, i, d, p: p.update(phase="y"))
        reject("short", "two calibration", lambda f, i, d, p: [r.__setitem__(2, 1) for r in d[1:]])
        reject("no_test", "one test", lambda f, i, d, p: [r.__setitem__(2, 0) for r in d])
        for j, value in enumerate([None, 2, -.25]):
            reject(f"phase_{j}", "phase 0", lambda f, i, d, p: d[-1].__setitem__(2, value))
        for row, col in [(0, 0), (0, 1), (-1, 1)]:
            reject(f"missing_{row}_{col}", "predictions", lambda f, i, d, p: d[row].__setitem__(col, None))
        if name == "binary_set":
            for j, value in enumerate([-1, 1.25, 2]):
                reject(f"score_{j}", "probabilities", lambda f, i, d, p: d[-1].__setitem__(1, value))
                reject(f"label_{j}", "binary", lambda f, i, d, p: d[0].__setitem__(0, value))
        else:
            reject("overflow", "numeric range", lambda f, i, d, p: d[0].__setitem__(1, 1e308))
    elif name == "local_level":
        for key in ("process_variance", "observation_variance", "initial_variance"):
            for v in (0, -.1):
                reject(f"{key}_{v}", "positive", lambda f, i, d, p: p.update({key: v}))
        reject("missing_prior", "initial_mean", lambda f, i, d, p: d[0].__setitem__(0, None))
        reject("unknown", "distinct existing", lambda f, i, d, p: p.update(value="other"))
    elif name == "changepoints":
        reject("short", "minimum-length", lambda f, i, d, p: p.update(min_size=5))
        reject("minimum", "positive", lambda f, i, d, p: p.update(min_size=0))
        reject("penalty", "positive", lambda f, i, d, p: p.update(penalty=0))
        reject("fraction", "Invalid parameter", lambda f, i, d, p: p.update(min_size=1.25))
        reject("missing", "complete series", lambda f, i, d, p: d[1].__setitem__(0, None))
    else:
        for j, value in enumerate([-.5, -1, .5, 2, None]):
            reject(f"symbol_{j}", "integer symbols", lambda f, i, d, p: d[0].__setitem__(0, value))
        for port in ("transition", "emission"):
            reject(port + "_labels", "Match state", lambda f, i, d, p: i["sid"].__setitem__(0, "unknown"), port)
            reject(port + "_shape", "Match state", lambda f, i, d, p: (
                d.pop(), i["sid"].pop(), i["batch"].pop(), f["labels"]["sample"].pop("1")), port)
            reject(port + "_duplicate", "unique", lambda f, i, d, p: i["sid"].__setitem__(0, i["sid"][1]), port)
            for j, row in enumerate([[1.25, -.25], [.8, .8], [None, 1.]]):
                reject(f"{port}_prob_{j}", "probabilities", lambda f, i, d, p: d.__setitem__(0, row), port)
        reject("alphabet", "integer symbols", lambda f, i, d, p: (
            [r.pop() for r in d], f["labels"]["feature"].pop("1")), "emission")
        reject("impossible", "No positive-probability",
               lambda f, i, d, p: d.__setitem__(slice(None), [[1, 0], [1, 0]]), "emission")
    return failures


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_forecast(name, tmp_path, record_property):
    for package in ("statsmodels", "crepes", "ruptures", "hmmlearn.hmm"):
        pytest.importorskip(package)
    with TemporaryDirectory(dir=tmp_path) as temp:
        root = Path(temp)
        stage, data = root / "stage", root / "data"
        stage.mkdir()
        data.mkdir()
        meta = operator_declaration(library.declaration(name, root, stage), library.LIBRARY)
        raw = (stage / name / "operator.py").read_bytes()
        assert raw == library.source(name)
        pair = meta, raw.decode()
        key = ("operonsi-forecast", "1.0.0", "forecast." + name)
        interpreter.check_trusted({key: pair})
        receipt = install(data)
        assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
        assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
        env = interpreter._prepare(root / "cache", meta, data)
        assert interpreter._verify_environment(env, meta, pair[1], 30) == (3, 12, 16)

        def run(inputs, params):
            return interpreter._run(env, pair, inputs, params)

        live = measurement(name, raw, run)
        saved = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
        assert live["source_sha256"] == saved["source_sha256"]
        for old, new in zip(saved["cases"], live["cases"], strict=True):
            validation._case(new, meta)
            for field in ("input", "parameters", "metric", "tolerance", "scope", "limitations", "conclusion"):
                assert old[field] == new[field]
            assert old["reference"]["implementation"] == new["reference"]["implementation"]
            for field in ("expected", "observed"):
                assert validation._difference(old[field], new[field]) <= ATOL
        record_property("forecast", validation.canonical(dict(name=name, measured=live, runtime=receipt["sha256"],
                        rejected=invalid_inputs(name, run), varied=varied(name, run), acceptance=False)).decode())
    assert not Path(temp).exists()
