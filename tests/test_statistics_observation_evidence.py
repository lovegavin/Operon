"""Independent column-wise reference checks under docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
import math
from random import Random
import runpy

import pytest

from operonsi.capsules.validation import canonical
from scripts import build_statistics_library as library
from scripts.check_form_info import check_writes


FEATURES = ["001", "1", "长度,mm"]
ARMS = ["乙", "A", "001", "1", "B", "G", "C"]
METHODS = {
    "ttest_one_sample": ("ttest_1samp", 1, "t"),
    "ttest_paired": ("ttest_rel", 2, "t"),
    "ttest_independent": ("ttest_ind", 2, "t"),
    "anova": ("f_oneway", 3, "F"),
    "welch_anova": ("f_oneway", 3, "F"),
    "levene": ("levene", 3, "W"),
    "bartlett": ("bartlett", 4, "T"),
    "var_test": ("f", 2, "F"),
    "kruskal": ("kruskal", 4, "H"),
    "friedman": ("friedmanchisquare", 7, "chi2"),
    "mann_whitney": ("mannwhitneyu", 2, "U"),
}
PAIRED = ("ttest_paired", "friedman")
SIDES = ("two-sided", "less", "greater")
ABS_TOL = 5e-12
REL_TOL = 2e-10


def settings(name):
    count = METHODS[name][1]
    params = dict(sample_key="row_id", output_key="test_id", design="paired" if name in PAIRED else
                  "one_sample" if count == 1 else "independent")
    if count > 1:
        params["group_key"] = "arm"
    if name in PAIRED:
        params["pair_key"] = "subject"
    if count == 2:
        params["first"] = ARMS[0]
    if count == 1:
        params["popmean"] = 0.875
    if count <= 2:
        for side in SIDES:
            if name == "ttest_independent":
                for pool in (False, True):
                    yield dict(params, alternative=side, equal_var=pool)
            else:
                yield dict(params, alternative=side)
    elif name == "levene":
        for center in ("median", "mean"):
            yield dict(params, center=center)
    else:
        yield params


def fixture(name, seed=113, count=12):
    rng = Random(seed)
    rows = []
    for g in range(METHODS[name][1]):
        n = count if name in PAIRED else count + g
        for i in range(n):
            values = [rng.randrange(-18, 20+g)/8, rng.randrange(6)+g/2,
                      (rng.randrange(-32, 48)-g*2)/16]
            rows.append((f"id-{g}-{i}", ARMS[g], f"s{i:03d}", values))
    rng.shuffle(rows)
    ids, arms, subjects, data = map(list, zip(*rows, strict=True))
    return dict(dims=["sample", "feature"], data=data,
                labels={"sample": {str(i): i for i in range(len(rows))},
                        "feature": {k: i for i, k in reversed(list(enumerate(FEATURES)))}},
                axis_info={"sample": ["row_id", "arm", "subject"], "feature": ["unit"]},
                info=dict(missing_code=None, row_id=ids, arm=arms, subject=subjects, unit=["mm"]*len(FEATURES),
                          encoders={"feature": {"unit": {"mm": 1}}}, note="original measurements"))


def reference(name, form, params):
    import numpy as np
    import pandas as pd
    import scipy
    from scipy import stats

    method, count, statistic = METHODS[name]
    data = pd.DataFrame(form["data"], columns=FEATURES)
    data["group"] = form["info"]["arm"]
    data["block"] = form["info"]["subject"]
    arms = [] if count == 1 else sorted(ARMS[:count])
    if "first" in params:
        arms.remove(params["first"])
        arms.insert(0, params["first"])
    options = {k: v for k, v in params.items() if k in ("center", "alternative", "equal_var", "popmean")}
    if name == "mann_whitney":
        options.update(method="asymptotic", use_continuity=True)
    if name in ("anova", "welch_anova"):
        options.update(equal_var=name == "anova")
    values = []
    for column in FEATURES:
        if name in PAIRED:
            blocks = data.pivot(index="block", columns="group", values=column)
            assert blocks.notna().all().all()
            groups = [blocks[k].to_numpy() for k in arms]
        elif count == 1:
            groups = [data[column].to_numpy()]
        else:
            groups = [data.loc[data.group == k, column].to_numpy() for k in arms]
        if name == "var_test":
            a, b = groups
            value = np.var(a, ddof=1)/np.var(b, ddof=1)
            dist = stats.f(len(a)-1, len(b)-1)
            left, right = dist.cdf(value), dist.sf(value)
            p = {"less": left, "greater": right, "two-sided": 2*min(left, right)}[params["alternative"]]
        else:
            result = getattr(stats, method)(*groups, **options)
            value, p = result.statistic, result.pvalue
        values.append([float(value), float(p)])
    refs = dict(implementation="scipy.stats." + method, version=scipy.__version__)
    return refs, options, arms, [len(x) for x in groups], values


def check_outputs(name, params, result, arms, sizes, *, statistic=None):
    assert set(result) == {"form", "summary"}
    out, summary = result["form"], result["summary"]
    check_writes(out, selected=[params["output_key"]])
    label = name + "_p"
    assert out["dims"] == ["sample", "feature"]
    assert out["labels"] == {"sample": {str(i): i for i in range(len(FEATURES))}, "feature": {label: 0}}
    assert out["info"] == dict(test_id=FEATURES, missing_code=None, representation="pvalue")
    assert out["axis_info"] == {"sample": ["test_id"]}
    assert summary == dict(test=name, parameters=params, groups=arms, sizes=sizes, features=FEATURES,
                           statistic=statistic or METHODS[name][2], values=summary["values"], p_value_column=label)
    assert len(out["data"]) == len(FEATURES)
    return [[v, p] for v, (p,) in zip(summary["values"], out["data"], strict=True)]


def compare(expected, observed):
    differences = []
    for (a, p), (b, q) in zip(expected, observed, strict=True):
        assert math.isfinite(b) and 0 < q <= 1
        assert abs(p-q) <= REL_TOL*p
        differences.extend((abs(a-b), abs(p-q)))
    assert max(differences) <= ABS_TOL, (expected, observed)
    return max(differences)


def measurement(name, path):
    run = runpy.run_path(str(path))["run"]
    cases = []
    for params in settings(name):
        form = fixture(name)
        ref, options, arms, sizes, expected = reference(name, form, params)
        original = deepcopy((form, params))
        result = run({"form": form}, params)
        assert original == (form, params)
        observed = check_outputs(name, params, result, arms, sizes)
        error = compare(expected, observed)
        cases.append(dict(input=dict(source="Synthetic shuffled observations with ties, seed 113.", form=form,
                                     reference_settings=options, groups=arms, sizes=sizes),
                          parameters=params, reference=ref, expected=expected, observed=observed,
                          metric="max_abs", tolerance=ABS_TOL, deviation=error, conclusion="pass",
                          scope=f"Each original feature maps to one test_id. Compare [{METHODS[name][2]}, raw p] "
                                "in column order. Check annotation removal and named pairing where applicable.",
                          limitations="Complete quantitative observations only. Does not verify sampling assumptions, "
                                      "extreme scales, underflow or suitability of asymptotic approximations."))
    return dict(source_sha256=sha256(path.read_bytes()).hexdigest(), cases=cases)


def _source(name, tmp_path):
    path = tmp_path / (name+".py")
    with path.open("xb") as f:
        f.write(library.source(name))
    return path


@pytest.mark.parametrize("name", sorted(METHODS))
def test_evidence_against_direct_calls(name, tmp_path, record_property):
    pytest.importorskip("scipy")
    pytest.importorskip("pandas")
    actual = measurement(name, _source(name, tmp_path))
    saved = json.loads((library.SOURCES / (name+".validation.json")).read_bytes())
    assert actual["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], actual["cases"], strict=True):
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        for key in ("parameters", "input", "metric", "scope", "limitations", "tolerance", "conclusion"):
            assert canonical(old[key]) == canonical(new[key])
        for key in ("expected", "observed"):
            compare(old[key], new[key])
    record_property("measurements", canonical(dict(operator=name, measurements=actual)).decode())


@pytest.mark.parametrize("name", sorted(METHODS))
def test_row_permutations_and_side_reversal(name, tmp_path, record_property):
    pytest.importorskip("scipy")
    pytest.importorskip("pandas")
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    checks = []
    for seed, options in product((2, 37, 129), settings(name)):
        data = fixture(name, seed=seed, count=seed+9)
        options = dict(options)
        if "first" in options:
            options["first"] = ARMS[1]
        result = run({"form": data}, options)
        _, _, arms, sizes, target = reference(name, data, options)
        observed = check_outputs(name, options, result, arms, sizes)
        error = compare(target, observed)
        for k in data["axis_info"]["sample"]:
            data["info"][k].reverse()
        data["data"].reverse()
        assert result == run({"form": data}, result["summary"]["parameters"])
        checks.append(dict(seed=seed, expected=target, observed=observed, deviation=error))
    record_property("permutations", canonical(checks).decode())


@pytest.mark.parametrize("name", sorted(METHODS))
def test_reject_malformed_or_inapplicable_measurements(name, tmp_path, record_property):
    run = runpy.run_path(str(_source(name, tmp_path)))["run"]
    rejected = {}

    def reject(key, change):
        data, params = fixture(name), next(settings(name))
        change(data, params)
        with pytest.raises(ValueError) as error:
            run({"form": data}, params)
        rejected[key] = str(error.value)

    for value in (None, True, "3", 2**57, math.nan, math.inf):
        reject(repr(value), lambda d, p: d["data"][0].__setitem__(1, value))
    for prop in ("representation", "alphabet", "transform", "method", "normal_score", "ploidy", "lower", "upper"):
        reject(prop, lambda d, p: d["info"].update({prop: "conflict"}))
    reject("design", lambda d, p: p.update(design="unknown"))
    for column in ("", " ", "ploidy", "spot", "total", "row", "encoders", name+"_p"):
        reject("output_"+column, lambda d, p: p.update(output_key=column))
    reject("missing", lambda d, p: d["info"].pop("missing_code"))
    reject("marker", lambda d, p: d["info"].update(missing_code=-1))
    reject("axes", lambda d, p: d["dims"].reverse())
    reject("shape", lambda d, p: d["data"][0].pop())
    reject("binding", lambda d, p: d["axis_info"]["sample"].remove("row_id"))
    reject("duplicate", lambda d, p: d["info"]["row_id"].__setitem__(1, d["info"]["row_id"][0]))
    reject("labels", lambda d, p: d["labels"]["feature"].update({"1": 0}))
    reject("blank", lambda d, p: d["info"]["row_id"].__setitem__(0, " "))
    reject("annotation", lambda d, p: d["info"]["unit"].pop())
    reject("encoded", lambda d, p: d["info"]["encoders"]["feature"].update({"1": {}}))
    reject("categorical", lambda d, p: d["info"]["encoders"].update(sample={"row_id": {}}))
    reject("constant", lambda d, p: d.update(data=[[1, 1, 1]] * len(d["data"])))
    for key in next(settings(name)):
        reject("missing_"+key, lambda d, p: p.pop(key))
    if METHODS[name][1] > 1:
        reject("single_group", lambda d, p: d["info"].update(arm=["a"]*len(d["data"])))
        reject("wrong_axis", lambda d, p: p.update(group_key="unit"))
    if name in PAIRED:
        reject("incomplete", lambda d, p: d["info"]["subject"].__setitem__(0, "unmatched"))
        reject("duplicate_block", lambda d, p: d["info"].update(subject=["a"]*len(d["data"])))
    if METHODS[name][1] == 2:
        reject("side", lambda d, p: p.update(alternative="no"))
        reject("group", lambda d, p: p.update(first="unknown"))
    record_property("rejections", canonical(rejected).decode())
