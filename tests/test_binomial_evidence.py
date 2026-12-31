"""Binomial interval controls under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
from math import isfinite, nextafter

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_binomial_library as library
from scripts.check_form_info import check_writes


ATOL = {"interval": 5e-12}
RTOL = 5e-10
METHODS = {"wilson": "wilson", "clopper_pearson": "beta", "agresti_coull": "agresti_coull",
           "jeffreys": "jeffreys", "wald": "normal"}
EXTREME = nextafter(1., 0.)
LEVELS = {"standard": .95, "extreme": EXTREME, "reversed": .95, "transposed": .95, "renamed": .9,
          "swapped": .95, "narrow": .5, "near_zero": 1e-16, "large": .99, "large_extreme": EXTREME, "single": .95}
CASES = [(case, method) for method in METHODS for case in LEVELS]


def fixture(case, method="wilson"):
    # Same seven count pairs as the archived extreme-level regression.
    rows = [[0, 7], [1, 7], [6, 7], [7, 7], [1, 1], [19, 50], [400, 1000]]
    if case.startswith("large"):
        rows = [[x, 1_000_000] for x in (0, 1, 23, 42000, 500000, 999977, 999999, 1000000)]
    if case == "near_zero":
        rows = [[x, n] for n in range(1, 11) for x in range(n+1)] + [[23, 1000000], [999977, 1000000]]
    if case == "single":
        rows = [[0, 1]]
    ids = (["001", "1", "甲", "s,4"] + [f"id{i}" for i in range(4, len(rows))])[:len(rows)]
    batch = ["ab"[i % 2] for i in range(len(rows))]
    names = ["命中,数", "试验次数"] if case == "renamed" else ["hits", "attempts"]
    params = dict(sample_key="sid", successes=names[0], trials=names[1], method=method,
                  confidence=LEVELS[case], confirm_binomial=True)
    dims = ["sample", "feature"]
    if case == "reversed":
        ids.reverse()
        rows.reverse()
        batch.reverse()
    if case == "swapped":
        names.reverse()
        rows = [row[::-1] for row in rows]
    labels = dict(sample={str(i): i for i in reversed(range(len(ids)))},
                  feature={k: j for j, k in reversed(list(enumerate(names)))})
    if case == "transposed":
        rows = [list(r) for r in zip(*rows, strict=True)]
        dims.reverse()
    info = dict(sid=ids, missing_code=None, representation="counts", batch=batch, unit=["counts"]*2,
                encoders={"sample": {"batch": {"a": 1, "b": 2}}, "feature": {"unit": {"counts": 1}}},
                unrelated="source")
    axes = dict(sample=["sid", "batch"], feature=["unit"])
    return {"form": dict(data=rows, labels=labels, dims=dims, info=info, axis_info=axes)}, params


def _reference(form, params):
    from scipy import special, stats
    from statsmodels.stats.proportion import proportion_confint

    data = form["data"]
    if form["dims"][0] == "feature":
        data = zip(*data, strict=True)
    labels = form["labels"]["feature"]
    method = params["method"]
    alpha = 1 - params["confidence"]
    rows = []
    for row in data:
        x, n = (int(row[labels[params[k]]]) for k in ("successes", "trials"))
        if method == "jeffreys":
            low = stats.beta.ppf(alpha/2, x+.5, n-x+.5)
            high = stats.beta.isf(alpha/2, x+.5, n-x+.5)
        else:
            low, high = proportion_confint(x, n, alpha=alpha, method=METHODS[method])
            if method == "clopper_pearson":
                a = special.betaincinv(x, n-x+1, alpha/2) if x else 0.
                b = special.betainccinv(x+1, n-x, alpha/2) if x < n else 1.
                assert max(abs(a-low), abs(b-high)) <= ATOL["interval"]
        rows.append([x, n, x/n, float(low), float(high)])
    return rows


def verify(case, form, params, outputs):
    rows = _reference(form, params)
    context = {k: params[k] for k in ("method", "confidence", "successes", "trials")}
    assert outputs.keys() == {"form", "summary"}
    assert validation.canonical(outputs["summary"]) == validation.canonical(dict(context, rows=len(rows)))
    table = outputs["form"]
    fields = ["successes", "trials", "p_hat", "ci_low", "ci_high"]
    indexes = dict(sample=form["labels"]["sample"], feature={v: j for j, v in enumerate(fields)})
    axes = {"sample": form["axis_info"]["sample"]}
    info = {k: form["info"][k] for k in axes["sample"]}
    if codes := form["info"].get("encoders", {}).get("sample"):
        info["encoders"] = {"sample": codes}
    info.update(representation="binomial.interval", missing_code=None)
    assert table == dict(dims=["sample", "feature"], labels=indexes, data=table["data"], info=info, axis_info=axes)
    check_writes(table, inherited=form["info"].keys() - {"representation", "missing_code"})
    for ref, live in zip(rows, table["data"], strict=True):
        assert len(live) == 5 and all(type(v) is int for v in live[:2]) and ref[:3] == live[:3]
        assert 0 <= live[3] <= live[4] <= 1
        for k in (2, 3, 4):
            x, y = ref[k], live[k]
            assert type(y) is float and isfinite(y) and abs(x-y) <= ATOL["interval"], (params, ref, live)
            if abs(x) >= 1e-8:
                assert abs(x-y)/abs(x) <= RTOL, (params, ref, live)
        if params["method"] in ("clopper_pearson", "jeffreys") and ref[3] > 0:
            assert live[3] > 0 and abs(1-live[3]/ref[3]) < RTOL
    left, right = [rows, [len(rows)]], [table["data"], [outputs["summary"]["rows"]]]
    method = params["method"]
    impl = "statsmodels.stats.proportion.proportion_confint with method=" + METHODS[method]
    versions = "statsmodels " + version("statsmodels") + ", scipy " + version("scipy")
    if method == "clopper_pearson":
        impl += " and scipy.special.betaincinv / betainccinv"
    if method == "jeffreys":
        impl = "scipy.stats.beta.ppf and beta.isf with shapes successes+0.5 and failures+0.5"
        versions = "scipy " + version("scipy")
    metadata = dict(source="Synthetic labeled count pairs, "+case, form=form, output_labels=indexes,
                    output_info=info, output_axis_info=axes, summary_context=context)
    return dict(input=metadata, parameters=params, expected=left, observed=right, metric="max_abs",
                tolerance=ATOL["interval"], deviation=validation._difference(left, right), conclusion="pass",
                reference=dict(implementation=impl, version=versions),
                scope="Compare counts, proportion and two limits per row, then row count. Exact counts, proportions, "
                      "labels, annotations and summary. Relative tolerance 5e-10 for magnitudes at least 1e-8 "
                      "and all positive beta lower limits.",
                limitations="Synthetic complete counts only. Two-sided intervals per row. No coverage study, "
                            "overdispersion, dependence or simultaneous inference. Jeffreys is an unmodified "
                            "equal-tail posterior interval. Wald may collapse at the boundaries.")


def measurement(name, source, run):
    assert name == "interval"
    cases = []
    for case, method in CASES:
        inputs, params = fixture(case, method)
        original = deepcopy((inputs, params))
        outputs = run(inputs, params)
        assert original == (inputs, params)
        cases.append(verify(case, inputs["form"], params, outputs))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    reasons = {}

    def reject(key, pattern, change):
        values, params = fixture("standard")
        f = values["form"]
        change(f, f["data"], f["info"], params)
        with pytest.raises(ValueError, match=pattern) as exc:
            run(values, params)
        reasons[key] = str(exc.value)

    reject("unconfirmed", "confirmation", lambda f, d, i, p: p.update(confirm_binomial=False))
    reject("incomplete", "parameters", lambda f, d, i, p: p.pop("method"))
    reject("extra", "parameters", lambda f, d, i, p: p.update(drop=True))
    reject("method", "Unknown", lambda f, d, i, p: p.update(method="other"))
    reject("same", "distinct", lambda f, d, i, p: p.update(successes="attempts"))
    reject("unknown", "distinct", lambda f, d, i, p: p.update(trials="none"))
    reject("missing_property", "representation", lambda f, d, i, p: i.pop("representation"))
    reject("wrong_property", "representation", lambda f, d, i, p: i.update(representation="scaled"))
    reject("transform", "conflicting", lambda f, d, i, p: i.update(transform="rank"))
    reject("no_marker", "missing_code", lambda f, d, i, p: i.pop("missing_code"))
    reject("marker", "missing_code", lambda f, d, i, p: i.update(missing_code=-1))
    reject("duplicate", "distinct", lambda f, d, i, p: i["sid"].__setitem__(0, "1"))
    reject("empty", "distinct", lambda f, d, i, p: i["sid"].__setitem__(0, " "))
    reject("no_id", "unencoded", lambda f, d, i, p: p.update(sample_key="absent"))
    reject("numeric_id", "distinct", lambda f, d, i, p: i["sid"].__setitem__(0, 2))
    reject("encoded_id", "unencoded", lambda f, d, i, p: i["encoders"]["sample"].update(sid={}))
    reject("encoded_column", "unencoded", lambda f, d, i, p: i["encoders"]["feature"].update(hits={}))
    reject("length", "annotation", lambda f, d, i, p: i["batch"].pop())
    reject("unit", "annotation", lambda f, d, i, p: i["unit"].pop())
    reject("position", "positions", lambda f, d, i, p: f["labels"]["sample"].update({"0": 1}))
    reject("name_collision", "conflicts", lambda f, d, i, p: (
        f["axis_info"]["sample"].append("p_hat"), i.update(p_hat=i["batch"])))
    reject("width", "rectangular", lambda f, d, i, p: d[0].pop())
    reject("dims", "axes", lambda f, d, i, p: f.update(dims=["sample", "sample"]))
    for v in (0, 1, -1, 1.1, True, "0.95", 1e-22):
        reject("level_"+str(v), "confidence", lambda f, d, i, p: p.update(confidence=v))
    for key, row in (("zero", [0, 0]), ("over", [6, 5]), ("negative", [-1, 6]), ("fraction", [.5, 8]),
                     ("trial_fraction", [1, 3.5]), ("missing", [None, 7]), ("missing_trials", [1, None]),
                     ("oversize", [1, 1000001])):
        reject(key, "integer counts", lambda f, d, i, p: d.__setitem__(1, row))
    for v in (False, "0", 2**53):
        reject("type_"+str(v), "finite", lambda f, d, i, p: d[0].__setitem__(0, v))
    reject("extra_fraction", "nonnegative", lambda f, d, i, p: (
        f["labels"]["feature"].update(other=2), i["unit"].append("counts"), [r.append(.5) for r in d]))
    return reasons


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_binomial_evidence(name, tmp_path, record_property):
    stage, data = tmp_path / "stage", tmp_path / "data"
    stage.mkdir()
    data.mkdir()
    meta = operator_declaration(library.declaration(name, stage), library.LIBRARY)
    source = (stage / name / "operator.py").read_bytes()
    assert source == library.source(name)
    pair = meta, source.decode()
    interpreter.check_trusted({("operonsi-binomial", "1.0.0", "binomial."+name): pair})
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(tmp_path / "cache", meta, data)
    assert tuple(interpreter._verify_environment(env, meta, pair[1], 30)) == (3, 12, 16)

    def run(values, params):
        return interpreter._run(env, pair, values, params)

    check = measurement(name, source, run)
    stored = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert check["source_sha256"] == stored["source_sha256"]
    for old, new in zip(stored["cases"], check["cases"], strict=True):
        validation._case(new, meta)
        for field in ("input", "parameters", "scope", "limitations", "metric", "tolerance", "conclusion"):
            assert old[field] == new[field]
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        assert validation._difference(old["expected"], new["expected"]) <= ATOL[name]
        assert old["observed"] == new["observed"]

    by_case = dict(zip(CASES, check["cases"], strict=True))
    for method in METHODS:
        base = by_case["standard", method]["observed"][0]
        for case in ("swapped", "transposed", "reversed"):
            rows = by_case[case, method]["observed"][0]
            assert (rows[::-1] if case == "reversed" else rows) == base
        far = by_case["extreme", method]["observed"][0]
        assert all(b[3] <= a[3] <= a[4] <= b[4] for a, b in zip(base, far, strict=True))
        assert far[-1][-1] < 1
    record_property("binomial", validation.canonical(dict(
        operator=name, measured=check, rejected=invalid_inputs(name, run), alignment=True)).decode())
