"""Exact tests of count tables per docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
import math
import runpy

import pytest

from operonsi.capsules.validation import canonical
from scripts import build_statistics_library as stats
from scripts.check_form_info import check_output


DESIGN = {"sign_test": "paired_signs", "fisher_exact": "independent", "mcnemar": "paired_binary"}
TABLE = ["n00", "n01", "n10", "n11"]
SIGNS = ["positive", "negative", "ties"]
ROWS = [[6, 2, 1, 4], [1, 9, 11, 3], [0, 7, 5, 2], [8, 2, 2, 8], [2, 0, 5, 3], [4, 2, 3, 0]]
PAIRS = [[5, 7, 0], [0, 11, 3], [7, 0, 2], [8, 8, 8], [1, 5, 3], [33, 2, 4]]
IDS = ["001", "1", "a,b", "NA", "甲", "Ａ"]
SIDES = ("two-sided", "less", "greater")
ABS_TOL = 2e-14
REL_TOL = 5e-12


def reference(name, counts, side):
    if name == "mcnemar":
        import statsmodels
        from statsmodels.stats.contingency_tables import mcnemar
        ref = dict(implementation="statsmodels.stats.contingency_tables.mcnemar", version=statsmodels.__version__)
        p = mcnemar([counts[:2], counts[2:]], exact=True, correction=False).pvalue
    else:
        import scipy
        from scipy import stats as external
        if name == "sign_test":
            positive, negative, _ = counts
            p = external.binomtest(positive, positive + negative, p=0.5, alternative=side).pvalue
            method = "scipy.stats.binomtest"
        else:
            assert name == "fisher_exact"
            p = external.fisher_exact([counts[:2], counts[2:]], alternative=side).pvalue
            method = "scipy.stats.fisher_exact"
        ref = dict(implementation=method, version=scipy.__version__)
    return ref, float(p)


def params(name, side):
    p = dict(design=DESIGN[name], sample_key="test_id")
    if name != "mcnemar":
        p.update(alternative=side)
    return p


def fixture(name, rows=None, reverse=False):
    columns = SIGNS if name == "sign_test" else TABLE
    if rows is None:
        rows = PAIRS if name == "sign_test" else ROWS
    n = len(rows)
    order = list(reversed(range(len(columns)))) if reverse else list(range(len(columns)))
    data = [[row[i] for i in order] for row in rows]
    labels = {"sample": {str(i): i for i in reversed(range(n))},
              "feature": {columns[i]: j for j, i in enumerate(order)}}
    keys = [IDS[i] if i < len(IDS) else "test-" + str(i) for i in range(n)]
    return dict(dims=["sample", "feature"], data=data, labels=labels,
                info=dict(missing_code=None, representation="counts", test_id=keys, batch=["A", "B"] * (n//2) + ["A"]*(n%2),
                          unit=["count"] * len(columns), note="input only",
                          encoders={"sample": {"batch": {"A": 1, "B": 2}}, "feature": {"unit": {"count": 1}}}),
                axis_info={"sample": ["test_id", "batch"], "feature": ["unit"]})


def _observed(run, name, form, parameters):
    original = deepcopy(form), deepcopy(parameters)
    result = run(dict(form=form), parameters)
    assert (form, parameters) == original
    assert result.keys() == {"form", "summary"}
    out = result["form"]
    check_output(out)
    column = name + "_p"
    assert out["dims"] == form["dims"]
    assert out["labels"] == {"sample": form["labels"]["sample"], "feature": {column: 0}}
    assert out["axis_info"] == {"sample": ["test_id", "batch"]}
    assert out["info"] == dict(missing_code=None, representation="pvalue", test_id=form["info"]["test_id"],
                               batch=form["info"]["batch"], encoders={"sample": {"batch": {"A": 1, "B": 2}}})
    assert result["summary"] == dict(test=name, design=DESIGN[name], alternative=parameters.get("alternative", "two-sided"),
                                     tests=len(form["data"]), count_columns=SIGNS if name == "sign_test" else TABLE,
                                     p_value_column=column)
    assert len(out["data"]) == len(form["data"])
    assert all(type(p) is float and 0 < p <= 1 for p, in out["data"])
    return [p for p, in out["data"]]


def _compare(target, values):
    errors = [abs(a-b) for a, b in zip(target, values, strict=True)]
    relative = [d / x for d, x in zip(errors, target, strict=True)]
    assert max(errors) <= ABS_TOL and max(relative) <= REL_TOL
    return max(errors), max(relative)


def measurement(name, path):
    run = runpy.run_path(str(path))["run"]
    rows = PAIRS if name == "sign_test" else ROWS
    cases = []
    for side in SIDES[:1] if name == "mcnemar" else SIDES:
        form = fixture(name, reverse=side != "less")
        options = params(name, side)
        references = [reference(name, counts, side) for counts in rows]
        target = [p for ref, p in references]
        values = _observed(run, name, form, options)
        error, _ = _compare(target, values)
        settings = {"fisher_exact": "Fixed margins. Compare n00 under odds ratio one. Two-sided by probability mass.",
                    "sign_test": "Exclude ties. Count positives with null probability 0.5.",
                    "mcnemar": "Exact two-sided, no correction. Use discordant pairs in row-major order."}
        cases.append(dict(input=dict(source="Synthetic test frequencies, one table per row.", form=form,
                                     reference_settings=settings[name]), parameters=options, reference=references[0][0],
                          expected=target, observed=values, metric="max_abs", tolerance=ABS_TOL,
                          deviation=error, conclusion="pass",
                          scope="Raw p-values by test ID. Check feature order, preserved annotations and removed units.",
                          limitations="Integer frequencies only. At most 1000 observations per test. Does not verify "
                                      "pairing, independence or sampling design from the counts."))
    return dict(source_sha256=sha256(path.read_bytes()).hexdigest(), cases=cases)


def _source(name, tmp_path):
    path = tmp_path / (name + ".py")
    with path.open("xb") as handle:
        handle.write(stats.source(name))
    return path


@pytest.mark.parametrize("name", sorted(DESIGN))
def test_exact_evidence(name, tmp_path, record_property):
    pytest.importorskip("statsmodels" if name == "mcnemar" else "scipy")
    actual = measurement(name, _source(name, tmp_path))
    saved = json.loads((stats.SOURCES / (name + ".validation.json")).read_bytes())
    assert actual["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], actual["cases"], strict=True):
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        for key in ("input", "parameters", "scope", "limitations", "metric", "tolerance", "conclusion"):
            assert canonical(old[key]) == canonical(new[key])
        for key in ("expected", "observed"):
            _compare(old[key], new[key])
    record_property("exact_measurements", canonical(dict(operator=name, measurements=actual)).decode())

def _tables(name):
    if name == "sign_test":
        return [[x, n-x, 2] for n in range(1, 19) for x in range(n+1)] + [[1000, 0, 0], [0, 1000, 0], [499, 501, 0]]
    if name == "mcnemar":
        return [[4, x, n-x, 3] for n in range(1, 19) for x in range(n+1)] + [[0, 1000, 0, 0], [0, 0, 1000, 0]]
    rows = [[a, b, c, d] for a, b, c, d in product(range(4), repeat=4) if min(a+b, c+d, a+c, b+d)]
    return rows + [[0, 500, 500, 0], [500, 0, 0, 500], [1, 498, 499, 2], [250, 250, 250, 250]]


@pytest.mark.parametrize("name", sorted(DESIGN))
def test_small_tables_and_extremes(name, tmp_path, record_property):
    pytest.importorskip("statsmodels" if name == "mcnemar" else "scipy")
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    rows = _tables(name)
    data = fixture(name, rows, reverse=True)
    measured = {}
    for side in SIDES[:1] if name == "mcnemar" else SIDES:
        expected = [reference(name, row, side)[1] for row in rows]
        values = _observed(run, name, data, params(name, side))
        error, relative = _compare(expected, values)
        assert min(values) < 1e-290
        measured[side] = dict(expected=expected, observed=values, max_abs=error, max_relative=relative)
    record_property("exact_extremes", canonical(dict(operator=name, cases=measured, input=data,
                    abs_tol=ABS_TOL, rel_tol=REL_TOL, reference=reference(name, rows[0], "two-sided")[0])).decode())


@pytest.mark.parametrize("name", sorted(DESIGN))
def test_reject_unsuitable_inputs(name, tmp_path, record_property):
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    rejected = {}

    def reject(label, change):
        f = fixture(name)
        p = params(name, "two-sided")
        change(f, p)
        with pytest.raises(ValueError) as exc:
            run({"form": f}, p)
        rejected[label] = str(exc.value)

    for value in (False, True, -1, 1.5, 1001, "1", None, math.inf, math.nan):
        reject(repr(value), lambda f, p: f["data"][0].__setitem__(0, value))
    for key, value in (("representation", "pvalue"), ("transform", "scaled"), ("missing_code", -9),
                       ("method", "min"), ("normal_score", False), ("upper", 90), ("lower", 5),
                       ("alphabet", "binary"), ("ploidy", 2)):
        reject(key, lambda f, p: f["info"].update({key: value}))
    for key in ("representation", "missing_code"):
        reject("missing_" + key, lambda f, p: f["info"].pop(key))
    for key in params(name, "two-sided"):
        reject("no_" + key, lambda f, p: p.pop(key))
    for design in set(DESIGN.values()) - {DESIGN[name]}:
        reject(design, lambda f, p: p.update(design=design))
    if name != "mcnemar":
        reject("side", lambda f, p: p.update(alternative="both"))
    reject("columns", lambda f, p: f["labels"]["feature"].pop(next(iter(f["labels"]["feature"]))))
    reject("short_row", lambda f, p: f["data"][0].pop())
    reject("short_axis", lambda f, p: f["info"]["batch"].pop())
    reject("duplicate_id", lambda f, p: f["info"]["test_id"].__setitem__(0, IDS[1]))
    reject("blank", lambda f, p: f["info"]["test_id"].__setitem__(0, " "))
    reject("integer_id", lambda f, p: f["info"]["test_id"].__setitem__(0, 1))
    reject("id_axis", lambda f, p: f["axis_info"]["sample"].remove("test_id"))
    reject("dimensions", lambda f, p: f["dims"].reverse())
    reject("same_position", lambda f, p: f["labels"]["sample"].update({"1": 0}))
    reject("duplicate_binding", lambda f, p: f["axis_info"]["sample"].append("batch"))
    reject("missing_encoder", lambda f, p: f["info"]["encoders"]["sample"].update(bogus={}))
    reject("encoded", lambda f, p: f["info"]["encoders"]["feature"].update({next(iter(f["labels"]["feature"])): {}}))
    reject("too_many", lambda f, p: f["data"][0].__setitem__(0, 1000))
    bad = {"fisher_exact": [0, 0, 2, 1], "mcnemar": [3, 0, 0, 2], "sign_test": [0, 0, 4]}
    reject("uninformative", lambda f, p: f["data"].__setitem__(1, bad[name]))

    def collision(f, p):
        f["axis_info"]["sample"].append(name + "_p")
        f["info"][name + "_p"] = list(IDS)

    reject("column_conflict", collision)
    record_property("exact_rejections", canonical(dict(operator=name, rejected=rejected)).decode())
