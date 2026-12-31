"""Column-wise normality comparisons per docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from hashlib import sha256
import json
import math
from random import Random
import runpy

import pytest

from operonsi.capsules.validation import canonical
from scripts import build_statistics_library as library
from test_statistics_observation_evidence import (
    ABS_TOL, FEATURES, REL_TOL, SIDES, _source, check_outputs, compare, fixture as observations,
)

METHODS = {
    "agostino_test": ("skewtest", 8, "z"),
    "anscombe_test": ("kurtosistest", 21, "z"),
    "normaltest": ("normaltest", 21, "K2"),
    "jarque_bera": ("jarque_bera", 2001, "JB"),
}


def settings(name):
    base = dict(sample_key="row_id", output_key="test_id", design="one_sample")
    if METHODS[name][2] == "z":
        for side in SIDES:
            yield dict(base, alternative=side)
    else:
        yield base


def fixture(name, seed=794, count=None):
    n = count if count is not None else max(48, METHODS[name][1])
    form = observations("ttest_one_sample", seed, n)
    rng = Random(seed)
    for i in range(n):
        x, y = [sum(rng.randrange(-8, 9) for _ in range(6))/8 for _ in range(2)]
        form["data"][i] = [x, -x, y + (7 if i == 2 else 0)]
    return form


def reference(name, form, params):
    import scipy
    from scipy import stats

    method = METHODS[name][0]
    options = {k: v for k, v in params.items() if k == "alternative"}
    expected = []
    for column in zip(*form["data"], strict=True):
        result = getattr(stats, method)(column, **options)
        expected.append([float(result.statistic), float(result.pvalue)])
    ref = dict(implementation="scipy.stats." + method, version=scipy.__version__)
    return ref, options, [], [len(form["data"])], expected


def check(name, params, result, arms, sizes):
    return check_outputs(name, params, result, arms, sizes, statistic=METHODS[name][2])


def measurement(name, path):
    run = runpy.run_path(str(path))["run"]
    cases = []
    for params in settings(name):
        form = fixture(name)
        ref, options, arms, sizes, expected = reference(name, form, params)
        original = deepcopy((form, params))
        result = run({"form": form}, params)
        assert original == (form, params)
        observed = check(name, params, result, arms, sizes)
        error = compare(expected, observed)
        cases.append(dict(input=dict(source="Synthetic tied observations with reflections and an outlier, seed 794.",
                                     form=form, reference_settings=options, sizes=sizes),
                          parameters=params, reference=ref, expected=expected, observed=observed,
                          metric="max_abs", tolerance=ABS_TOL, deviation=error, conclusion="pass",
                          scope=f"Compare [{METHODS[name][2]}, raw p] per feature in column order. "
                                "Check text identifiers, axis rebinding, representation and annotation removal.",
                          limitations="These finite samples exclude constant columns, invalid transforms, "
                                      "exact zero skewness and probability underflow. Zero skewness contributes "
                                      "zero in the skewness transform, which can differ from SciPy. "
                                      "Sampling assumptions, test power and calibration are unverified."))
    return dict(source_sha256=sha256(path.read_bytes()).hexdigest(), cases=cases)


@pytest.mark.parametrize("name", sorted(METHODS))
def test_direct_normality_measurements(name, tmp_path, record_property):
    from test_packaged_scientific_replay import _compare
    from operonsi.libraries.manifest import operator_declaration

    source = _source(name, tmp_path)
    actual = measurement(name, source)
    saved = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert actual["source_sha256"] == saved["source_sha256"]
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    item = library.declaration(name, scratch, scratch)
    meta = operator_declaration(item, library.LIBRARY)
    for old, live in zip(saved["cases"], actual["cases"], strict=True):
        _compare(meta, old, live)
        compare(old["expected"], live["expected"])
        compare(old["observed"], live["observed"])
    record_property("measurements", canonical(dict(operator=name, measurements=actual)).decode())


@pytest.mark.parametrize("name", sorted(METHODS))
def test_boundaries_and_affine_invariance(name, tmp_path, record_property):
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    minimum = METHODS[name][1]
    checks = []
    for size in (minimum, minimum+19, minimum+113):
        form = fixture(name, seed=size+35, count=size)
        for params in settings(name):
            ref, options, arms, sizes, target = reference(name, form, params)
            result = run({"form": form}, params)
            observed = check(name, params, result, arms, sizes)
            error = compare(target, observed)
            for power in (-1071, 1019):
                other = deepcopy(form)
                other["data"] = [[math.ldexp(v, power) for v in row] for row in form["data"][::-1]]
                for key in other["axis_info"]["sample"]:
                    other["info"][key].reverse()
                assert run({"form": other}, params) == result
            checks.append(dict(reference=ref, settings=options, n=size, seed=size+35, powers=[-1071, 1019],
                               expected=target, observed=observed, max_abs=error, tolerance=ABS_TOL,
                               relative_p_tolerance=REL_TOL))
    record_property("normality_boundaries", canonical(dict(operator=name, checks=checks)).decode())


@pytest.mark.parametrize("name", ["agostino_test", "anscombe_test"])
@pytest.mark.parametrize("case", ["transposed", "missing"])
def test_correct_one_sided_reference_on_original_finite_sample(name, case, tmp_path, record_property):
    from test_source_normality_measurements import _fixture, _reference

    _, arguments, values = _fixture(name, case)
    method, expected, _ = _reference(name, arguments, values)
    side = arguments["alternative"]
    opposite = "less" if side == "greater" else "greater"
    _, reversed_result, _ = _reference(name, dict(arguments, alternative=opposite), values)
    form = fixture(name, count=len(values))
    for row, x in zip(form["data"], values, strict=True):
        row[0] = x
    assert FEATURES[0] == arguments["value_label"] == "001"
    params = dict(next(settings(name)), alternative=side)
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    result = run({"form": form}, params)
    observed = check(name, params, result, [], [len(values)])[0]
    target = [float(expected["z"]), float(expected["p_value"])]
    error = compare([target], [observed])
    assert abs(observed[1]-reversed_result["p_value"]) > ABS_TOL
    proof = dict(operator=name, library=library.LIBRARY, original_case=case, finite_values=values,
                 source_arguments=arguments, params=params, reference=method, expected=target, observed=observed,
                 max_abs=error, tolerance=ABS_TOL, opposite_p=float(reversed_result["p_value"]),
                 scope="Same finite column and side. Missing cells excluded explicitly before conversion. "
                       "The new operator requires complete sample rows and rejects missing cells.")
    record_property("one_sided", canonical(proof).decode())


@pytest.mark.parametrize("name", ["agostino_test", "normaltest"])
def test_exact_symmetry_is_a_separate_comparison(name, tmp_path, record_property):
    import scipy
    from scipy import stats

    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    form = fixture(name)
    x = list(range(48))
    form["data"] = [[i, -i, i] for i in x]
    assert stats.skew(x) == 0
    checks = []
    for params in settings(name):
        ref, options, arms, sizes, direct = reference(name, form, params)
        if name == "agostino_test":
            z = 0.0
            p = {"less": stats.norm.cdf(z), "greater": stats.norm.sf(z),
                 "two-sided": 2*stats.norm.sf(abs(z))}[params["alternative"]]
            basis = "Odd skewness transform at zero and scipy.stats.norm"
        else:
            z = float(stats.kurtosistest(x).statistic)**2
            p = stats.chi2.sf(z, 2)
            basis = "Zero skewness contribution and scipy.stats.kurtosistest + chi2.sf"
        target = [[z, float(p)]] * len(FEATURES)
        values = check(name, params, run({"form": form}, params), arms, sizes)
        error = compare(target, values)
        gap = max(abs(a-b) for row, other in zip(direct, values, strict=True)
                  for a, b in zip(row, other, strict=True))
        checks.append(dict(params=params, reference=ref, scipy=scipy.__version__, direct=direct, observed=values,
                           direct_gap=gap, direct_match=gap <= ABS_TOL, separate_reference=basis, expected=target,
                           max_abs=error, tolerance=ABS_TOL, included_in_packaged_comparisons=False))
    record_property("symmetry", canonical(dict(name=name, form=form, checks=checks)).decode())


@pytest.mark.parametrize("name", sorted(METHODS))
def test_reject_inapplicable_samples(name, tmp_path, record_property):
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    rejected = {}

    def reject(fault, change, count=None):
        form, params = fixture(name, count=count), next(settings(name))
        change(form, params)
        before = deepcopy((form, params))
        with pytest.raises(ValueError) as exc:
            run({"form": form}, params)
        assert before == (form, params)
        rejected[fault] = str(exc.value)

    reject("minimum", lambda f, p: None, METHODS[name][1]-1)
    reject("missing", lambda f, p: f["data"][1].__setitem__(0, None))
    reject("duplicate", lambda f, p: f["info"]["row_id"].__setitem__(0, f["info"]["row_id"][1]))
    reject("missing_marker", lambda f, p: f["info"].pop("missing_code"))
    reject("inconsistent", lambda f, p: f["data"][1].pop())
    reject("axis", lambda f, p: f["dims"].reverse())
    reject("wrong_binding", lambda f, p: p.update(sample_key="unit"))
    reject("encoded", lambda f, p: f["info"]["encoders"]["feature"].update({"1": {}}))
    reject("conflict", lambda f, p: f["info"].update(representation="counts"))
    reject("constant", lambda f, p: f.update(data=[[1, 1, 1]] * len(f["data"])))
    reject("design", lambda f, p: p.update(design="paired"))
    reject("side", lambda f, p: p.update(alternative="invalid"))
    reject("reserved", lambda f, p: p.update(output_key="transform"))
    reject("underflow", lambda f, p: f.update(data=[[0, 0, 0]]*2999 + [[1, 1, 1]]), 3000)
    if name in ("anscombe_test", "normaltest"):
        reject("pole", lambda f, p: f.update(data=[[-1]*3, [1]*3]*24), 48)
        assert "monotone" in rejected["pole"]
    assert "at least" in rejected["minimum"] and "probability" in rejected["underflow"]
    record_property("rejections", canonical(dict(operator=name, rejected=rejected)).decode())


@pytest.mark.parametrize("name", ["agostino_test", "anscombe_test"])
def test_tiny_tail_remains_nonzero(name, tmp_path, record_property):
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    form = fixture(name, count=500)
    form["data"] = [[0, 0, 0] for _ in range(499)] + [[1, -1, 1]]
    checks = []
    for params in settings(name):
        ref, options, arms, sizes, expected = reference(name, form, params)
        observed = check(name, params, run({"form": form}, params), arms, sizes)
        error = compare(expected, observed)
        if params["alternative"] != "less":
            assert 0 < observed[0][1] < 1e-60
        checks.append(dict(reference=ref, options=options, observed=observed, expected=expected,
                           max_abs=error, tolerance=ABS_TOL, relative_p_tolerance=REL_TOL))
    record_property("extreme_tails", canonical(dict(name=name, form=form, checks=checks)).decode())
