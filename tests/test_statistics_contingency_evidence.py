"""Check independent 2-by-2 tests and Form bindings under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
from math import inf, nan
import runpy

import pytest

from operonsi.capsules.validation import canonical
from scripts import build_statistics_library as library
from scripts.check_form_info import check_output
from test_statistics_exact_evidence import ABS_TOL, TABLE, REL_TOL, _compare, _source, fixture


METHODS = {"chi_square": ("Pearson X2", "pearson"), "g_test": ("G2", "log-likelihood")}
ROWS = [[20, 10, 12, 18], [11, 7, 5, 13], [2, 3, 3, 4], [0, 10, 17, 14], [30, 20, 15, 10], [6, 12, 8, 30]]
TOLERANCE = 1e-12


def parameters(name, correction=False):
    p = dict(sample_key="test_id", design="independent")
    if name == "chi_square":
        p["correction"] = correction
    return p


def reference(name, rows, p):
    import scipy
    from scipy.stats import chi2_contingency

    options = dict(correction=p.get("correction", False), lambda_=METHODS[name][1])
    expected = []
    for a, b, c, d in rows:
        statistic, prob, df, cells = chi2_contingency([[a, b], [c, d]], **options)
        assert df == 1
        expected.append([float(statistic), float(prob), *cells.ravel().tolist()])
    return dict(implementation="scipy.stats.chi2_contingency", version=scipy.__version__), options, expected


def verify(name, result, source, p, expected):
    assert set(result) == {"form", "summary"}
    out, summary = result["form"], result["summary"]
    check_output(out)
    assert out["dims"] == source["dims"]
    column = name + "_p"
    assert out["labels"] == {"sample": source["labels"]["sample"], "feature": {column: 0}}
    assert out["axis_info"] == {"sample": ["test_id", "batch"]}
    info = source["info"]
    retained = dict(missing_code=None, representation="pvalue", test_id=info["test_id"], batch=info["batch"])
    if "encoders" in info:
        retained.update(encoders={"sample": info["encoders"]["sample"]})
    assert out["info"] == retained
    assert len(expected) == len(source["data"])
    sparse = [key for key, row in zip(info["test_id"], expected, strict=True) if min(row[2:]) < 5]
    assert summary == dict(test=name, parameters=p, tests=len(expected), count_columns=TABLE,
                           statistic=METHODS[name][0], values=summary["values"], degrees_of_freedom=1,
                           expected=[x[2:] for x in expected], expected_below_five=sparse, p_value_column=column)
    observed = [[value, prob, *cells] for value, (prob,), cells in
                zip(summary["values"], out["data"], summary["expected"], strict=True)]
    assert all(type(x) is float and x >= 0 and type(y) is float and 0 < y <= 1 for x, y, *_ in observed)
    _compare([r[1] for r in expected], [r[1] for r in observed])
    error = max(abs(x - y) for a, b in zip(expected, observed, strict=True) for x, y in zip(a, b, strict=True))
    assert error <= TOLERANCE
    return observed, error


def exercise(run, name, rows, p, reverse):
    data = fixture(name, rows, reverse=reverse)
    before = deepcopy((data, p))
    ref, options, expected = reference(name, rows, p)
    result = run(dict(form=data), p)
    assert before == (data, p)
    observed, error = verify(name, result, data, p, expected)
    return dict(input=dict(source="Synthetic independent 2 by 2 tables in n00, n01, n10, n11 order.",
                           form=data, reference_settings=options),
                parameters=p, reference=ref, expected=expected, observed=observed,
                metric="max_abs", tolerance=TOLERANCE, deviation=error, conclusion="pass",
                scope="Compare statistic, upper-tail p and four expected counts per ID. Check order, retained "
                      "sample metadata, lost features, degree of freedom and flags for expected cells below five.",
                limitations="Each test uses positive margins and at most 1000 observations. Agreement with an "
                            "asymptotic calculation cannot verify independence or accuracy for sparse tables."
                            + (" For G close to zero, cancellation in the binary64 reference can affect p-values. "
                               "Separate high-precision checks cover this limit." if name == "g_test" else ""))


def measurement(name, path):
    run = runpy.run_path(str(path))["run"]
    cases = [exercise(run, name, ROWS, parameters(name), True)]
    if name == "chi_square":
        cases.append(exercise(run, name, ROWS, parameters(name, True), False))
    return dict(source_sha256=sha256(path.read_bytes()).hexdigest(), cases=cases)


@pytest.mark.parametrize("name", sorted(METHODS))
def test_recorded_count_comparisons(name, tmp_path, record_property):
    from operonsi.libraries.manifest import operator_declaration
    from test_packaged_scientific_replay import _compare as compare_measurement

    measured = measurement(name, _source(name, tmp_path))
    saved = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    meta = operator_declaration(library.declaration(name, scratch, scratch), library.LIBRARY)
    assert measured["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], measured["cases"], strict=True):
        compare_measurement(meta, old, new)
    record_property("contingency_measurements", canonical(dict(operator=name, measurements=measured)).decode())


@pytest.mark.parametrize("name,correction", [("chi_square", False), ("chi_square", True), ("g_test", False)])
def test_small_and_extreme_count_tables(name, correction, tmp_path, record_property):
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    rows = [[a, b, c, d] for a, b, c, d in product(range(4), repeat=4) if min(a+b, a+c, c+d, b+d)]
    rows.extend([[0, 500, 500, 0], [500, 0, 0, 500], [250] * 4, [5] * 4])
    if name == "chi_square":
        rows.append([249, 250, 250, 251])
    p = parameters(name, correction)
    measured = exercise(run, name, rows, p, True)
    target = [row[1] for row in measured["expected"]]
    actual = [row[1] for row in measured["observed"]]
    assert 0 < min(actual) < 1e-210 and max(actual) == 1
    if name == "chi_square":
        assert (actual[-1] == 1) if correction else (actual[-1] < 1)
    assert actual[rows.index([0, 500, 500, 0])] == actual[rows.index([500, 0, 0, 500])]
    _, rel = _compare(target, actual)
    record_property("contingency_extremes", canonical(dict(operator=name, relative_tolerance=REL_TOL,
                    max_relative_p=rel, comparison=measured)).decode())


def test_g_test_near_independence(tmp_path, record_property):
    import mpmath as mp

    # When cells nearly equal their expectation, float64 G terms can cancel.
    rows = [[k - 1, k, k, k + 1] for k in range(2, 251)]
    data = fixture("g_test", rows, reverse=True)
    p = parameters("g_test")
    ref, options, direct = reference("g_test", rows, p)
    expected = []
    with mp.workdps(90):
        for a, b, c, d in rows:
            n = a + b + c + d
            cells = [mp.mpf(x) * y / n for x in (a+b, c+d) for y in (a+c, b+d)]
            terms = [x * mp.log1p((x - mu) / mu) for x, mu in zip((a, b, c, d), cells, strict=True)]
            value = 2 * mp.fsum(terms)
            expected.append([float(value), float(mp.erfc(mp.sqrt(value/2))), *map(float, cells)])
    run = runpy.run_path(str(_source("g_test", tmp_path)))["run"]
    actual, error = verify("g_test", run(dict(form=data), p), data, p, expected)
    abs_p, rel_p = _compare([r[1] for r in expected], [r[1] for r in actual])
    differences = []
    for i, (old, observed) in enumerate(zip(direct, actual, strict=True)):
        assert old[2:] == observed[2:] and abs(old[0] - observed[0]) <= TOLERANCE
        delta = abs(old[1] - observed[1])
        if delta > ABS_TOL or delta > REL_TOL * old[1]:
            differences.append(dict(index=i, counts=rows[i], absolute_p=delta))
    record_property("g_precision", canonical(dict(input=data, parameters=p, expected=expected, observed=actual,
                    precision=90, mpmath=mp.__version__, method="log1p and erfc", tolerance=TOLERANCE, error=error,
                    absolute_p=abs_p, relative_p=rel_p, abs_tol=ABS_TOL, rel_tol=REL_TOL, scipy=ref,
                    settings=options, scipy_values=direct, outside_scipy_tolerance=differences,
                    scipy_all_match=not differences, acceptance=False)).decode())


@pytest.mark.parametrize("name", sorted(METHODS))
def test_invalid_count_inputs(name, tmp_path, record_property):
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    rejected = {}

    def reject(label, mutate):
        data = fixture(name, ROWS)
        p = parameters(name)
        mutate(data, p)
        before = deepcopy((data, p))
        with pytest.raises(ValueError) as exc:
            run({"form": data}, p)
        assert before == (data, p)
        rejected[label] = str(exc.value)

    for x in (None, False, True, -1, 11.75, "1", nan, inf, 1000):
        reject(repr(x), lambda f, p: f["data"][1].__setitem__(0, x))
    for i, row in enumerate(([0, 0, 1, 1], [1, 1, 0, 0], [0, 1, 0, 1], [1, 0, 1, 0])):
        reject(f"margin_{i}", lambda f, p: f["data"].__setitem__(-1, row))
    for key in ("missing_code", "representation"):
        reject("absent_" + key, lambda f, p: f["info"].pop(key))
    for key, value in (("representation", "pvalue"), ("missing_code", -1), ("transform", "scaled"),
                       ("method", "dense"), ("normal_score", False), ("upper", 99), ("lower", 1),
                       ("alphabet", "binary"), ("ploidy", 2)):
        reject(key, lambda f, p: f["info"].update({key: value}))
    for key in parameters(name):
        reject("missing_" + key, lambda f, p: p.pop(key))
    reject("extra", lambda f, p: p.update(alternative="greater"))
    reject("correction", lambda f, p: p.update(correction=1))
    reject("design", lambda f, p: p.update(design="paired_binary"))
    reject("duplicate", lambda f, p: f["info"]["test_id"].__setitem__(1, "001"))
    reject("blank_id", lambda f, p: f["info"]["test_id"].__setitem__(1, " "))
    reject("wrong_axis", lambda f, p: p.update(sample_key="unit"))
    reject("short_axis", lambda f, p: f["info"]["batch"].pop())
    reject("encoded_id", lambda f, p: f["info"]["encoders"]["sample"].update(test_id={}))
    reject("encoded_count", lambda f, p: f["info"]["encoders"]["feature"].update(n00={}))
    reject("short_row", lambda f, p: f["data"][1].pop())
    reject("columns", lambda f, p: f["labels"]["feature"].update(other=f["labels"]["feature"].pop("n10")))
    reject("positions", lambda f, p: f["labels"]["feature"].update(n10=0))
    reject("axes", lambda f, p: f["dims"].reverse())
    record_property("contingency_rejections", canonical(dict(operator=name, rejected=rejected)).decode())
