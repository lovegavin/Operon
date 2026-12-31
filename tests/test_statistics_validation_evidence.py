"""Checks for the statistical computations under docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from hashlib import sha256
import json
import runpy

import pytest

from operonsi.capsules.validation import canonical
from scripts import build_statistics_library as stats
from scripts.check_form_info import check_output

METHODS = {"bonferroni": "bonferroni", "holm_adjust": "holm", "bh_adjust": "fdr_bh", "by_adjust": "fdr_by"}
PARAMS = {"sample_key": "test_id", "confirm_raw": True}
VALUES = [0.033, 0.001, 1.0, 0.09, 0.0, 0.001, 0.5, 0.008, 0.02, 0.051]
IDS = ["001", "1", "Ａ", "A", "引号\"一", "q,2", "末", "NA", "0", "Ⅲ"]
LIMIT = 2e-15


def fixture(values=VALUES):
    rows = len(values)
    labels = {str(i): i for i in reversed(range(rows))}
    return dict(dims=["sample", "feature"], labels=dict(sample=labels, feature={"raw_p": 0}),
                data=[[v] for v in values], axis_info={"sample": ["test_id", "batch"], "feature": ["unit"]},
                info=dict(missing_code=None, test_id=IDS[:rows], batch=["B" if i % 2 else "A" for i in range(rows)],
                          unit=["probability"], note="old scope",
                          encoders={"sample": {"batch": {"A": 1, "B": 2}}, "feature": {"unit": {"probability": 1}}}))


def reference(name, values, implementation="statsmodels"):
    if implementation == "scipy":
        import scipy
        from scipy.stats import false_discovery_control
        method = {"bh_adjust": "bh", "by_adjust": "by"}[name]
        expected = false_discovery_control(values, method=method)
        return dict(implementation="scipy.stats.false_discovery_control", version=scipy.__version__), method, expected.tolist()
    import statsmodels
    from statsmodels.stats.multitest import multipletests
    method = METHODS[name]
    _, expected, _, _ = multipletests(values, method=method, is_sorted=False, returnsorted=False)
    return dict(implementation="statsmodels.stats.multitest.multipletests",
                version=statsmodels.__version__), method, expected.tolist()


def _observed(run, name, form):
    inputs, params = {"form": deepcopy(form)}, dict(PARAMS)
    result = run(inputs, params)
    assert inputs == {"form": form} and params == PARAMS
    assert set(result) == {"form", "summary"}
    out = result["form"]
    check_output(out)
    label = name + "_p"
    assert out["dims"] == form["dims"] and out["labels"] == dict(sample=form["labels"]["sample"], feature={label: 0})
    assert out["axis_info"] == {"sample": ["test_id", "batch"]}
    assert out["info"] == dict(missing_code=None, transform=name, test_id=form["info"]["test_id"],
                               batch=form["info"]["batch"], encoders={"sample": {"batch": {"A": 1, "B": 2}}})
    assert result["summary"] == dict(tests=len(form["data"]), adjustment=name,
                                     source_column="raw_p", adjusted_column=label)
    assert len(out["data"]) == len(form["data"]) and all(len(row) == 1 for row in out["data"])
    assert all(type(v) is float and 0 <= v <= 1 for v, in out["data"])
    return [v for v, in out["data"]]


def measurement(name, path):
    run = runpy.run_path(str(path))["run"]
    cases = []
    fixtures = [("statsmodels", VALUES), ("statsmodels", [0.07])]
    if name in ("bh_adjust", "by_adjust"):
        fixtures.append(("scipy", VALUES[::-1]))
    for implementation, values in fixtures:
        form = fixture(values)
        ref, method, expected = reference(name, values, implementation)
        observed = _observed(run, name, form)
        deviation = max(abs(a - b) for a, b in zip(expected, observed, strict=True))
        assert deviation <= LIMIT
        cases.append(dict(input=dict(source="Fixed synthetic p-values for one complete family of tests.",
                                     form=form, reference_method=method, reference_order="original"),
                          parameters=PARAMS, reference=ref, expected=expected, observed=observed,
                          metric="max_abs", tolerance=LIMIT, deviation=deviation, conclusion="pass",
                          scope="Adjusted p-values in input order. Separately check test IDs, row annotations, "
                                "the new feature label, removed feature properties and retained batch encoding.",
                          limitations="No missing tests, weights or multiple families. Does not establish valid input "
                                      "p-values, dependence assumptions or error control for a particular study."))
    return dict(source_sha256=sha256(path.read_bytes()).hexdigest(), cases=cases)


def _source(name, tmp_path):
    path = tmp_path / (name + ".py")
    with path.open("xb") as stream:
        stream.write(stats.source(name))
    return path


@pytest.mark.parametrize("name", sorted(METHODS))
def test_matching_measurements(name, tmp_path, record_property):
    pytest.importorskip("statsmodels")
    pytest.importorskip("scipy")
    assert set(stats.ADJUSTMENTS) == set(METHODS)
    measured = measurement(name, _source(name, tmp_path))
    saved = json.loads((stats.SOURCES / (name + ".validation.json")).read_bytes())
    assert saved["source_sha256"] == measured["source_sha256"]
    for old, new in zip(saved["cases"], measured["cases"], strict=True):
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        assert old["reference"]["version"] and new["reference"]["version"]
        for field in ("input", "parameters", "scope", "limitations", "metric", "tolerance", "conclusion"):
            assert canonical(old[field]) == canonical(new[field])
        for field in ("expected", "observed"):
            assert max(abs(x - y) for x, y in zip(old[field], new[field], strict=True)) <= LIMIT
    record_property("adjustments", canonical(dict(operator=name, measurements=measured)).decode())


@pytest.mark.parametrize("name", sorted(METHODS))
def test_invalid_family(name, tmp_path, record_property):
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    cases = {}

    def reject(label, update, params=PARAMS):
        form = fixture()
        update(form)
        with pytest.raises(ValueError) as caught:
            run({"form": form}, params)
        cases[label] = str(caught.value)

    for value in (None, False, True, "0.03", 1.01, -1e-15, float("inf"), float("nan")):
        reject(repr(value), lambda f: f["data"][1].__setitem__(0, value))
    for value in ("", " ", IDS[0], 12, None):
        reject(f"id={value!r}", lambda f: f["info"]["test_id"].__setitem__(1, value))
    for key, value in (("transform", "rank"), ("representation", "counts"), ("lower", 5), ("upper", 95),
                       ("method", "min"), ("normal_score", True), ("missing_code", -9), ("ploidy", 2), ("alphabet", "AB")):
        reject(key, lambda f: f["info"].update({key: value}))
    for value in (False, None, 1, "yes"):
        reject(f"confirm={value!r}", lambda f: None, dict(PARAMS, confirm_raw=value))
    reject("no_confirmation", lambda f: None, dict(sample_key="test_id"))
    reject("no_marker", lambda f: f["info"].pop("missing_code"))
    reject("empty", lambda f: f["data"].clear())
    reject("shape", lambda f: f["data"][1].append(0.09))
    reject("extra_feature", lambda f: f["labels"]["feature"].update(other=1))
    reject("label", lambda f: f["labels"]["sample"].update({"2": 1}))
    reject("unbound_id", lambda f: f["axis_info"]["sample"].remove("test_id"))
    reject("short_batch", lambda f: f["info"]["batch"].pop())
    reject("duplicate_binding", lambda f: f["axis_info"]["sample"].append("test_id"))
    reject("wrong_dimension", lambda f: f["dims"].reverse())
    reject("bad_encoder", lambda f: f["info"]["encoders"]["sample"].update(other={}))
    reject("encoded_input", lambda f: f["info"]["encoders"]["feature"].update(raw_p={"A": 1}))

    def conflict(f):
        f["axis_info"]["sample"].append(name + "_p")
        f["info"][name + "_p"] = list(IDS)

    reject("collision", conflict)
    current = run({"form": fixture()}, PARAMS)
    with pytest.raises(ValueError, match="unadjusted"):
        run({"form": current["form"]}, PARAMS)
    record_property("adjustment_rejections", canonical(dict(operator=name, reasons=cases, repeated=True)).decode())


@pytest.mark.parametrize("name", sorted(METHODS))
def test_permutations_and_extremes(name, tmp_path, record_property):
    pytest.importorskip("statsmodels")
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    values = [1e-270, 1e-120, 0.03125, 0.03125, 0.5, 0.99, 1.0, 1.0, 0.0, 0.0]
    _, _, expected = reference(name, values)
    maximum = 0
    for shift in range(len(values)):
        form = fixture(values[shift:] + values[:shift])
        form["info"]["representation"] = "pvalue"
        form["info"]["test_id"] = IDS[shift:] + IDS[:shift]
        actual = _observed(run, name, form)
        for v, w in zip(expected, actual[-shift:] + actual[:-shift], strict=True):
            assert (v == 0) == (w == 0)
            if v:
                maximum = max(maximum, abs(w - v) / v)
    assert maximum <= 3e-15
    record_property("adjustment_extremes", canonical(dict(operator=name, permutations=len(values),
                                                         max_relative=maximum, limit=3e-15)).decode())
