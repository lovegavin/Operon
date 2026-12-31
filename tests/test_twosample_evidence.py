"""Independent two-sample comparisons under docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from hashlib import sha256
import json
from random import Random

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_twosample_library as library
from scripts.check_form_info import check_writes
from test_statistics_observation_evidence import compare


CASES = ("ordered", "ties", "asymmetric", "swapped", "reordered", "outliers")
REFERENCES = {"ansari_bradley": ("ansari", "AB"), "mood_scale": ("mood", "z"),
              "mood_median_test": ("median_test", "chi2"), "yuen_test": ("ttest_ind", "t")}
FEATURES = ["measure", "001", "1"]
ATOL = 5e-12


def fixture(name, case):
    # The first column repeats the nonmissing inputs in test_source_scale_measurements.
    n = {"ties": 125, "asymmetric": 137, "outliers": 123}.get(case, 124)
    items = []
    for i in range(n):
        g = int(i % 3 != 0) if case == "asymmetric" else i % 2
        value = ((37*i + 19) % 127 - 63) / 8 + g * .03125
        if case == "ties":
            value = round(value)
        if case == "outliers" and i in (0, 9, 108):
            value = (1 if g else -1) * 1e7
        row = [value, ((i*11) % 19 - 7) * (1+g), ((i*29) % 139 - 64) / 32 + g / 2]
        items.append((f"id-{i}", ("01", "1")[g], row))
    if case in ("reordered", "asymmetric"):
        Random(887).shuffle(items)
    ids, groups, values = map(list, zip(*items, strict=True))
    form = dict(dims=["sample", "feature"], data=values,
                labels=dict(feature={v: i for i, v in reversed(list(enumerate(FEATURES)))},
                            sample={str(i): i for i in range(n)}),
                info=dict(missing_code=None, arm=groups, sid=ids, batch=["Q"]*n, unit=["mm"]*len(FEATURES),
                          encoders={"sample": {"batch": {"Q": 0}}}, note="unrelated"),
                axis_info={"sample": ["sid", "arm", "batch"], "feature": ["unit"]})
    params = dict(first="1" if case == "swapped" else "01", group_key="arm", sample_key="sid",
                  design="independent", output_key="test_id")
    if name == "mood_median_test":
        params.update(ties={"asymmetric": "ignore", "ties": "above"}.get(case, "below"),
                      correction=case not in ("swapped", "outliers"))
    else:
        params["alternative"] = {"asymmetric": "less", "swapped": "greater"}.get(case, "two-sided")
        if name == "yuen_test":
            params["trim"] = {"ordered": 0.0, "asymmetric": .125, "outliers": .1}.get(case, .2)
    return {"form": form}, params


def verify(name, case, inputs, params, result):
    import scipy
    from scipy import stats

    method, statistic = REFERENCES[name]
    options = {k: v for k, v in params.items() if k in ("alternative", "ties", "correction", "trim")}
    if name == "yuen_test":
        options["equal_var"] = False
    form = inputs["form"]
    groups = sorted(set(form["info"]["arm"]), key=lambda v: v != params["first"])
    assert len(groups) == 2
    samples = [[row for row, arm in zip(form["data"], form["info"]["arm"], strict=True) if arm == g] for g in groups]
    expected = []
    for j in range(len(FEATURES)):
        x, y = [[row[j] for row in sample] for sample in samples]
        ref = getattr(stats, method)(x, y, **options)
        expected.append([float(ref.statistic), float(ref.pvalue)])
    label = name + "_p"
    out, summary = result["form"], result["summary"]
    assert set(result) == {"form", "summary"}
    assert summary == dict(groups=groups, features=FEATURES, parameters=params, test=name, statistic=statistic,
                           sizes=list(map(len, samples)), values=summary["values"], p_value_column=label)
    assert out == dict(dims=["sample", "feature"], data=out["data"],
                       labels=dict(feature={label: 0}, sample={str(i): i for i in range(len(FEATURES))}),
                       info=dict(test_id=FEATURES, missing_code=None, representation="pvalue"),
                       axis_info={"sample": ["test_id"]})
    check_writes(out, selected=["test_id"])
    observed = [[v, p] for v, (p,) in zip(summary["values"], out["data"], strict=True)]
    error = compare(expected, observed)
    assert error <= ATOL
    return dict(input=dict(source="Fixed synthetic two-group observations, " + case, form=form,
                           reference_settings=options, groups=groups, sizes=summary["sizes"]),
                reference=dict(implementation="scipy.stats." + method, version=scipy.__version__),
                parameters=params, expected=expected, observed=observed, metric="max_abs",
                tolerance=ATOL, deviation=error, conclusion="pass",
                scope="Compare each [" + statistic + ", raw p] in feature order, group direction and annotation loss.",
                limitations="Complete independent quantitative samples only. No claim for exact small-sample inference, "
                            "dependence, extreme floating-point ranges or study design.")


def measurement(name, source, run):
    cases = []
    for case in CASES:
        inputs, params = fixture(name, case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == before
        cases.append(verify(name, case, inputs, params, result))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def prepare(name, root, *, reviewed=True):
    stage = root / "stage"
    stage.mkdir(parents=True)
    meta = operator_declaration(library.declaration(name, root, stage), library.LIBRARY)
    raw = (stage / name / "operator.py").read_bytes()
    assert raw == library.source(name)
    pair = meta, raw.decode()
    if reviewed:
        interpreter.check_trusted({("operonsi-twosample", "1.0.0", "twosample." + name): pair})
    data = root / "data"
    data.mkdir()
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(root / "cache", meta, data)
    runtime = interpreter._verify_environment(env, meta, pair[1], 30)
    assert meta["python_runtime"]["version"] == ".".join(map(str, runtime))
    return meta, raw, lambda inputs, params: interpreter._run(env, pair, inputs, params)


@pytest.mark.parametrize("name", sorted(REFERENCES))
def test_scientific_comparisons(name, tmp_path, record_property):
    pytest.importorskip("scipy.stats")
    meta, raw, run = prepare(name, tmp_path / name)
    measured = measurement(name, raw, run)
    saved = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert measured["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], measured["cases"], strict=True):
        validation._case(new, meta)
        for k in ("input", "parameters", "metric", "tolerance", "scope", "limitations", "conclusion"):
            assert old[k] == new[k]
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        for k in ("expected", "observed"):
            assert validation._difference(old[k], new[k]) <= ATOL
    record_property("twosample", validation.canonical(dict(operator=name, **measured)).decode())


@pytest.mark.parametrize("name", sorted(REFERENCES))
def test_invalid_observations_and_parameters(name, tmp_path, record_property):
    _, _, run = prepare(name, tmp_path / name)
    failures = {}

    def reject(label, modify, reason):
        inputs, params = fixture(name, "ties")
        f = inputs["form"]
        modify(f, f["info"], f["data"], params)
        with pytest.raises(ValueError, match=reason) as e:
            run(inputs, params)
        failures[label] = str(e.value)[-190:]

    reject("missing", lambda f, i, r, p: r[0].__setitem__(1, None), "complete finite")
    reject("duplicate", lambda f, i, r, p: i["sid"].__setitem__(0, i["sid"][1]), "Duplicate")
    reject("ragged", lambda f, i, r, p: r[1].pop(), "complete finite")
    reject("marker", lambda f, i, r, p: i.pop("missing_code"), "missing marker")
    reject("dimension", lambda f, i, r, p: f["dims"].reverse(), "nonempty sample")
    reject("positions", lambda f, i, r, p: f["labels"]["feature"].update(measure=1), "positions")
    reject("binding", lambda f, i, r, p: i["arm"].pop(), "annotation")
    reject("missing_group", lambda f, i, r, p: p.update(group_key="other"), "distinct sample")
    reject("group", lambda f, i, r, p: i["arm"].__setitem__(0, "3"), "exactly two")
    reject("encoded", lambda f, i, r, p: i["encoders"]["sample"].update(arm={}), "distinct sample")
    reject("categorical", lambda f, i, r, p: i.update(encoders={"feature": {"001": {}}}), "Encoded")
    reject("design", lambda f, i, r, p: p.update(design="paired"), "design")
    reject("output", lambda f, i, r, p: p.update(output_key="missing_code"), "non-reserved")
    reject("constant", lambda f, i, r, p: [row.__setitem__(2, 1) for row in r], "Cannot test '1'")
    for prop in ("transform", "representation", "method", "normal_score", "lower", "upper", "ploidy", "alphabet"):
        reject(prop, lambda f, i, r, p: i.update({prop: "unknown"}), "conflicting")
    if name == "mood_median_test":
        reject("ties", lambda f, i, r, p: p.update(ties="middle"), "Select below")
        reject("correction", lambda f, i, r, p: p.update(correction=1), "boolean")
    else:
        reject("alternative", lambda f, i, r, p: p.update(alternative="both"), "two-sided")
    if name == "yuen_test":
        for trim in (-.1, .5, True):
            reject("trim_" + str(trim), lambda f, i, r, p: p.update(trim=trim), "trimming")
        reject("retained", lambda f, i, r, p: p.update(trim=.4999), "Retain")
    if name == "ansari_bradley":
        def small(form, info, rows, params):
            del rows[100:]
            form["labels"]["sample"] = {str(i): i for i in range(100)}
            for k in form["axis_info"]["sample"]:
                del info[k][100:]

        reject("small", small, "more than 55")
    record_property("twosample_rejections", json.dumps(dict(name=name, rejected=failures)))
