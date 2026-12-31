"""Reference checks with independent inputs and implementations per docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_calibration_library as library
from scripts.check_form_info import check_writes


CURVE, SLOPE, HL = "calibration_curve", "calibration_slope", "hosmer_lemeshow"
CASES = ("ordered", "transpose", "reverse", "missing", "ties", "complement", "shuffled", "boundary")
ATOL = 5e-10


def fixture(name, case, *, seed=None):
    cols = ["001", "旁列", "1"]
    params = dict(sample_key="sid", probability="001", outcome="1")
    count = 8 if case == "ties" else 4
    if name == CURVE:
        params.update(bins=count, strategy="quantile" if case in ("transpose", "ties", "missing") else "uniform")
    if name == HL:
        params.update(groups=count)
    if seed is None:
        i = np.arange(32)
        x = ((11 * i % 32) * 2 + 1) / 64
        y = ((i * 13 + 5) % 31 < 4 + 20 * x).astype(int)
        if case == "ties":
            x = np.repeat([.125, .375, .625, .875], 8)
        if case == "complement":
            y, x = 1-y, 1-x
        if case == "boundary":
            if name == SLOPE:
                x = .1 + .8*x
                y = 1-y
            else:
                x[x.argmin()], x[x.argmax()] = 0., 1.
    else:
        rng = np.random.default_rng(seed)
        i = np.arange(80 + seed % 37)
        x = rng.uniform(.02, .98, size=len(i))
        y = rng.binomial(1, .18 + x * .62)
        if name == CURVE:
            params.update(bins=3 + seed % 10, strategy="quantile" if seed % 2 else "uniform")
        if name == HL:
            params["groups"] = 3 + seed % 9
    ids = ["001", "1", "s,3", "甲"] + [f"s{j}" for j in i[4:]]
    data = [[float(a), int(j), int(b)] for a, j, b in zip(x, i, y, strict=True)]
    if case == "reverse":
        ids.reverse()
        data.reverse()
    if case == "missing":
        for k in [0, 9]:
            data[k][0] = None
        for k in [9, 13]:
            data[k][2] = None
        data[2][1] = None
    if case == "shuffled":
        cols.reverse()
        data = [row[::-1] for row in data]
    dims = ["sample", "feature"]
    if case == "transpose":
        data = [list(row) for row in zip(*data, strict=True)]
        dims.reverse()
    labels = dict(sample={str(j): j for j in range(len(ids))},
                  feature={k: j for j, k in reversed(list(enumerate(cols)))})
    form = dict(data=data, dims=dims, labels=labels,
                axis_info={"sample": ["sid", "site"], "feature": ["note"]},
                info=dict(missing_code=None, sid=ids, site=["a"]*len(ids), note=["text"]*len(cols),
                          encoders={"sample": {"site": {"a": 0}}}, extra="unrelated"))
    return {"form": form}, params


def _curve(x, y, params):
    from sklearn.calibration import calibration_curve

    k, rule = params["bins"], params["strategy"]
    fractions, means = calibration_curve(y, x, n_bins=k, strategy=rule, pos_label=1)
    limits = np.linspace(0, 1, k+1)
    if rule == "quantile":
        limits[1:-1] = x.quantile(limits[1:-1]).to_numpy()
    bins = np.digitize(x, limits[1:-1], right=True)
    rows, members = [], []
    for j, frac, mean in zip(np.unique(bins), fractions, means, strict=True):
        ids = x.index[bins == j].tolist()
        members.append(ids)
        rows.append(dict(bin_lower=float(limits[j]), bin_upper=float(limits[j+1]),
                         mean_predicted=float(mean), observed_fraction=float(frac), n=len(ids)))
    return "sklearn.calibration.calibration_curve and numpy.digitize", rows, dict(bin_ids=members)


def _slope(x, y):
    from scipy.special import logit
    from statsmodels.genmod.families import Binomial
    from statsmodels.genmod.generalized_linear_model import GLM

    v = logit(x.to_numpy())
    intercept = GLM(y.to_numpy(), np.ones((len(y), 1)), family=Binomial(), offset=v).fit(tol=1e-13)
    design = np.column_stack([np.ones(len(y)), v])
    fit = GLM(y.to_numpy(), design, family=Binomial()).fit(tol=1e-13)
    assert intercept.converged and fit.converged
    # Evaluate Fisher information at the solution, independent of the final IRLS step size.
    row = dict(calibration_intercept=float(intercept.params[0]),
               intercept_se=float(np.sqrt(-1 / intercept.model.hessian(intercept.params)[0, 0])),
               calibration_slope=float(fit.params[1]),
               slope_se=float(np.sqrt(np.linalg.inv(-fit.model.hessian(fit.params))[1, 1])),
               n=len(y), events=int(y.sum()))
    return "statsmodels.GLM Binomial logit offset and free slope, information at fitted coefficients", [row], {}


def _group_labels(x, count, rounding):
    from fractions import Fraction
    from statistics import quantiles

    import pandas as pd

    # For an integer order statistic the right endpoint must contain that exact
    # observation. Keep qcut differences visible even if only one float apart.
    cut, edges = pd.qcut(x, count, labels=False, duplicates="drop", retbins=True)
    q = quantiles([Fraction(float(v)) for v in x], n=count, method="inclusive")
    exact = sorted({x.min(), x.max(), *map(float, q)})
    matched = pd.cut(x, exact, labels=False, right=True, include_lowest=True)
    assert len(edges) == len(exact)
    if not cut.equals(matched):
        assert rounding is not None and len(exact) == count + 1
        order = x.sort_values()
        for sid in x.index[cut != matched]:
            j = int(matched[sid]) + 1
            rank = int(order.index.get_loc(sid))
            assert j * (len(x) - 1) == rank * count
            assert cut[sid] == j and edges[j] < x[sid] == exact[j]
            assert np.nextafter(edges[j], np.inf) == exact[j]
            rounding.append(dict(id=sid, rank=rank, n=len(x), groups=count, edge=j, raw=float(edges[j]),
                                 exact=float(exact[j]), raw_bin=int(cut[sid]), exact_bin=int(matched[sid])))
    return matched


def _goodness(x, y, count, rounding):
    import pandas as pd
    from scipy.stats import chisquare

    cut = _group_labels(x, count, rounding)
    groups = pd.DataFrame(dict(outcome=y, probability=x)).groupby(cut)
    sizes = groups.size().to_numpy()
    expected = groups.probability.sum().to_numpy()
    observed = groups.outcome.sum().to_numpy()
    k = len(sizes)
    assert k >= 3 and np.all((expected > 0) & (expected < sizes))
    test = chisquare(np.r_[observed, sizes-observed], np.r_[expected, sizes-expected], ddof=k+1)
    ids = [group.index.tolist() for _, group in groups]
    sparse = np.flatnonzero(np.minimum(expected, sizes-expected) < 5).tolist()
    row = dict(statistic=float(test.statistic), df=k-2, p=float(test.pvalue), n_bins=k, n=len(y))
    method = ("statistics.quantiles inclusive on rational inputs and pandas.cut" if rounding else "pandas.qcut")
    return (method + " and scipy.stats.chisquare, two classes and populated groups minus two df",
            [row], dict(bin_ids=ids, expected_below_five=sparse))


def verify(name, case, inputs, params, result, *, rounding=None):
    import pandas as pd

    form = inputs["form"]
    cols = form["labels"]["feature"]
    raw = np.asarray(form["data"], dtype=float)
    ids = form["info"][params["sample_key"]]
    df = pd.DataFrame(raw if form["dims"][0] == "sample" else raw.T, index=ids, columns=sorted(cols, key=cols.get))
    valid = df[[params["probability"], params["outcome"]]].notna().all(axis=1)
    x, y = df.loc[valid, params["probability"]], df.loc[valid, params["outcome"]]
    if name == CURVE:
        implementation, rows, details = _curve(x, y, params)
    elif name == SLOPE:
        implementation, rows, details = _slope(x, y)
    else:
        assert name == HL
        implementation, rows, details = _goodness(x, y, params["groups"], rounding)
    log = dict(parameters=params, n=len(y), events=int(y.sum()), included_ids=y.index.tolist(),
               excluded_ids=df.index[~valid].tolist(), **details)
    assert result.keys() == {"form", "summary"} and validation.canonical(result["summary"]) == validation.canonical(log)
    output = result["form"]
    labels = dict(feature={key: j for j, key in enumerate(rows[0])}, sample={str(i): i for i in range(len(rows))})
    actual = output["data"]
    assert output == dict(data=actual, dims=["sample", "feature"], labels=labels,
                          axis_info={}, info=dict(missing_code=None))
    check_writes(output)
    expected = [list(row.values()) for row in rows]
    for row, ref in zip(actual, expected, strict=True):
        for v, a in zip(row, ref, strict=True):
            assert type(v) is type(a) and (type(a) is float or v == a)
    error = validation._difference(actual, expected)
    assert error <= ATOL, (name, case, error, actual, expected)
    return dict(input=dict(source="Synthetic binary predictions, " + case, form=form, log=log,
                           output_labels=labels, output_info=output["info"], output_axes=output["axis_info"]),
                parameters=params, expected=expected, observed=actual,
                reference=dict(implementation=implementation, version=", ".join(
                    k + " " + version(k) for k in ("statsmodels", "scikit-learn", "numpy", "scipy", "pandas"))),
                metric="max_abs", tolerance=ATOL, deviation=error, conclusion="pass",
                scope="Paired binary outcomes and predicted probability of 1. Complete selected pairs only. "
                      "Numerical outputs, labels, properties, included and excluded IDs, groups and counts.",
                limitations="Small synthetic cases. No sample weights, repeated measures or assessment of "
                            "calibration for a specific population. Sparse groups may invalidate asymptotic inference.")


def measurement(name, source, run):
    cases = []
    for case in CASES:
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == before
        cases.append(verify(name, case, inputs, params, result))
    for index in (2, 6):
        assert cases[0]["observed"] == cases[index]["observed"]
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    failures = {}

    def reject(label, reason, change, case="ordered"):
        inputs, params = fixture(name, case)
        f = inputs["form"]
        change(f, f["info"], f["data"], params)
        with pytest.raises(ValueError, match=reason) as exc:
            run(inputs, params)
        failures[label] = str(exc.value).splitlines()[-1]

    reject("no_id", "unencoded sample", lambda f, i, d, p: p.update(sample_key="absent"))
    reject("empty_id", "unique nonempty", lambda f, i, d, p: i["sid"].__setitem__(0, " "))
    reject("duplicate", "unique nonempty", lambda f, i, d, p: i["sid"].__setitem__(0, "1"))
    reject("encoded_id", "unencoded sample", lambda f, i, d, p: i["encoders"]["sample"].update(sid={}))
    reject("encoded_p", "distinct unencoded", lambda f, i, d, p: i["encoders"].update(feature={"001": {}}))
    reject("same", "distinct unencoded", lambda f, i, d, p: p.update(outcome="001"))
    reject("unknown", "distinct unencoded", lambda f, i, d, p: p.update(outcome="unknown"))
    reject("shape", "rectangular", lambda f, i, d, p: d[0].pop())
    reject("short_axis", "annotations", lambda f, i, d, p: i["site"].pop())
    reject("no_marker", "missing_code", lambda f, i, d, p: i.pop("missing_code"))
    reject("bad_marker", "missing_code", lambda f, i, d, p: i.update(missing_code=-1))
    reject("wrong_axis", "sample and feature", lambda f, i, d, p: f["dims"].__setitem__(0, "unknown"))
    reject("labels", "Invalid labels", lambda f, i, d, p: f["labels"]["feature"].update({"001": 1}))
    for key in ("representation", "transform", "method", "normal_score", "lower", "upper", "alphabet", "ploidy"):
        reject(key, "Conflicting", lambda f, i, d, p: i.update({key: "unknown"}))
    reject("nonbinary", "binary", lambda f, i, d, p: d[0].__setitem__(2, 2))
    reject("negative", "probability", lambda f, i, d, p: d[0].__setitem__(0, -.01))
    reject("too_high", "probability", lambda f, i, d, p: d[0].__setitem__(0, 1.01))
    reject("malformed", "rectangular", lambda f, i, d, p: d[0].__setitem__(2, True))
    reject("one_class", "both outcome", lambda f, i, d, p: [r.__setitem__(2, 0) for r in d])
    reject("missing", "complete pairs", lambda f, i, d, p: [r.__setitem__(2, None) for r in d[3:]])
    if name == CURVE:
        reject("rule", "uniform or quantile", lambda f, i, d, p: p.update(strategy="arbitrary"))
        for n in (1, 51):
            reject(f"bins_{n}", "2 to 50", lambda f, i, d, p: p.update(bins=n))
    if name == SLOPE:
        reject("constant", "Constant", lambda f, i, d, p: [r.__setitem__(0, .5) for r in d])
        reject("endpoint", "strictly between", lambda f, i, d, p: d[2].__setitem__(0, 0))
        reject("separation", "separation", lambda f, i, d, p: [r.__setitem__(2, int(r[0] > .5)) for r in d])
        reject("quasi", "separation", lambda f, i, d, p: [r.__setitem__(0, .5 if j < 16 else .2+.6*r[2])
                                                         for j, r in enumerate(d)])
    if name == HL:
        reject("two_groups", "3 to 50", lambda f, i, d, p: p.update(groups=2))
        reject("too_many", "3 to 50", lambda f, i, d, p: p.update(groups=33))
        reject("no_spread", "variation", lambda f, i, d, p: [r.__setitem__(0, .1) for r in d])
        reject("two_populated", "three populated", lambda f, i, d, p: [r.__setitem__(0, .25+.5*(j % 2))
                                                                       for j, r in enumerate(d)])
        reject("zero_expected", "Zero expected", lambda f, i, d, p: [r.__setitem__(0, 0.) for r in d if r[0] <= .25])
    return failures


@pytest.fixture
def calibrated(name, tmp_path):
    with TemporaryDirectory(dir=tmp_path) as temp:
        root = Path(temp)
        stage, data = root / "stage", root / "data"
        stage.mkdir()
        data.mkdir()
        meta = operator_declaration(library.declaration(name, root, stage), library.LIBRARY)
        source = (stage / name / "operator.py").read_bytes()
        assert source == library.source(name)
        pair = meta, source.decode()
        interpreter.check_trusted({("operonsi-calibration", "1.0.0", "calibration." + name): pair})
        receipt = install(data)
        assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
        assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
        env = interpreter._prepare(root / "cache", meta, data)
        runtime = interpreter._verify_environment(env, meta, pair[1], 30)
        assert meta["python_runtime"]["version"] == ".".join(map(str, runtime))
        yield meta, source, lambda inputs, params: interpreter._run(env, pair, inputs, params)


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_calibration_reference(name, calibrated, record_property):
    pytest.importorskip("statsmodels.genmod.generalized_linear_model")
    pytest.importorskip("sklearn.calibration")
    meta, source, run = calibrated
    check = measurement(name, source, run)
    saved = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert check["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], check["cases"], strict=True):
        validation._case(new, meta)
        for k in ("input", "parameters", "metric", "tolerance", "scope", "limitations", "conclusion"):
            assert old[k] == new[k]
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        for k in ("expected", "observed"):
            assert validation._difference(old[k], new[k]) <= ATOL
    record_property("calibration", validation.canonical(dict(name=name, **check)).decode())


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_calibration_invalid(name, calibrated, record_property):
    _, _, run = calibrated
    rejected = invalid_inputs(name, run)
    record_property("calibration_rejections", json.dumps(dict(name=name, rejected=rejected)))


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_additional_observations(name, calibrated, record_property):
    pytest.importorskip("statsmodels.genmod.generalized_linear_model")
    pytest.importorskip("sklearn.calibration")
    _, source, run = calibrated
    checks, rounding = [], {}
    for seed in range(1720, 1740):
        case = ("missing", "shuffled", "transpose", "ordered")[seed % 4]
        inputs, params = fixture(name, case, seed=seed)
        result = run(inputs, params)
        differences = []
        checks.append(verify(name, f"{case} seed {seed}", inputs, params, result, rounding=differences))
        if differences:
            rounding[seed] = differences
    record_property("additional_calibration", validation.canonical(dict(
        name=name, source_sha256=sha256(source).hexdigest(), cases=checks, qcut_rounding=rounding, acceptance=False)).decode())
