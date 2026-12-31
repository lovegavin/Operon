"""Pairwise rank controls and exact object matching under docs/protocol/operator.md."""

from copy import deepcopy
import csv
from hashlib import sha256
from importlib.metadata import version
from io import StringIO
from itertools import combinations
import json
from math import isfinite

import pytest

from group_reference import FIXTURE, SCRIPT, inputs
from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_posthoc_library as library
from scripts.check_form_info import check_writes


ATOL = {"conover": 5e-12, "dunn": 5e-12}
RTOL = 5e-11
SIDES = ("two-sided", "less", "greater")
ADJUSTMENTS = ("holm", "bonferroni", "none")
CASES = [(case, side, rule) for case in ("ordered", "ties", "four") for side in SIDES for rule in ADJUSTMENTS]
CASES.extend((c, "less", "holm") for c in ("balanced", "two", "unequal", "reversed", "transposed",
                                            "permuted", "quoted", "equal_means", "shifted"))
CONTROL = json.loads(FIXTURE.read_bytes())
GROUPS = ["A", "B", "C", "D"]


def _list(values):
    stream = StringIO(newline="")
    csv.writer(stream).writerow(values)
    return stream.getvalue().strip()


def fixture(case, side="less", rule="holm"):
    source = case if case in CONTROL["cases"] else "ordered"
    blocks = inputs(source)
    groups = GROUPS[:len(blocks)]
    names = ["height", "weight"]
    fields = ["variable", "first", "second"]
    if case == "quoted":
        groups = ["001", "1", '乙,"三"']
        names = ["甲,乙", "001"]
        fields = ["测量", "先,组", "后组"]
    if case == "equal_means":
        blocks = [[[k, -k] for k in range(4)] for _ in groups]
    items = [(g, row) for g, block in zip(groups, blocks, strict=True) for row in block]
    ids = ["001", "1", "甲", "s,4"] + [f"s{i:02d}" for i in range(4, len(items))]
    order = list(range(len(items)))
    if case == "permuted":
        order = order[::2]+order[1::2]
    rows = [items[i][1] for i in order]
    if case == "shifted":
        rows = [[2**45+x for x in row] for row in rows]
    dims = ["sample", "feature"]
    if case == "transposed":
        dims.reverse()
        rows = [list(r) for r in zip(*rows, strict=True)]
    info = dict(missing_code=None, sid=[ids[i] for i in order], arm=[items[i][0] for i in order],
                unit=["cm", "kg"], batch=["xy"[i % 2] for i in order], unrelated="source",
                encoders=dict(sample={"batch": {"x": 1, "y": 2}}, feature={"unit": {"cm": 0, "kg": 1}}))
    labels = {"sample": {str(i): i for i in reversed(order)},
              "feature": {k: i for i, k in reversed(list(enumerate(names)))}}
    form = dict(dims=dims, data=rows, labels=labels, info=info,
                axis_info=dict(sample=["sid", "arm", "batch"], feature=["unit"]))
    params = dict(sample_key="sid", group_key="arm", confirm_independent=True,
                  group_order=_list(groups[::-1] if case == "reversed" else groups),
                  alternative=side, adjustment=rule, output_labels=_list(fields))
    return {"form": form}, params


def _reference(name, case, form, params, *, external=None):
    import numpy as np
    from scipy import stats
    from statsmodels.regression.linear_model import OLS
    from statsmodels.stats.multitest import multipletests

    assert CONTROL["source"] == sha256(SCRIPT.read_bytes()).hexdigest()
    values = np.array(form["data"], dtype=float)
    if form["dims"][0] == "feature":
        values = values.T
    labels = form["labels"]["feature"]
    features = sorted(labels, key=labels.get)
    annotations = form["info"][params["group_key"]]
    order = next(csv.reader([params["group_order"]], skipinitialspace=True))
    original = list(dict.fromkeys(annotations)) if external is None else order
    if case == "permuted":
        original = GROUPS[:len(order)]
    matrix = np.array([[int(g == k) for k in order] for g in annotations])
    sizes = matrix.sum(axis=0).tolist()
    pairs = list(combinations(range(len(order)), 2))
    names = next(csv.reader([params["output_labels"]], skipinitialspace=True))
    info = {n: [] for n in names}
    side, rule = params["alternative"], params["adjustment"]
    statistic = "t" if name == "conover" else "z"
    data = []
    source = case if case in CONTROL["cases"] else "ordered"
    for j, column in enumerate(values.T):
        control = CONTROL["cases"][source][j] if external is None else external[j]
        ranks = stats.rankdata(column, method="average")
        model = OLS(ranks, matrix, hasconst=True).fit()
        distribution = stats.t(model.df_resid) if name == "conover" else stats.norm
        rows = []
        for a, b in pairs:
            for n, text in zip(names, (features[j], order[a], order[b]), strict=True):
                info[n].append(text)
            test = model.t_test(np.eye(len(order))[a] - np.eye(len(order))[b])
            diff = test.effect.item()
            value = test.tvalue.item()
            if name == "dunn":
                value = diff / np.sqrt(ranks.var(ddof=1)*(1/sizes[a] + 1/sizes[b]))
            two = float(2*distribution.sf(abs(value)))
            if case != "equal_means":
                indices = sorted(original.index(order[k]) for k in (a, b))
                for k in indices:
                    observed = sorted(column[np.array(annotations) == original[k]])
                    target = sorted(x+(2**45 if case == "shifted" else 0) for x in control["inputs"][k])
                    assert observed == target
                direct = control["probabilities"][name][control["pairs"].index(indices)]
                assert abs(two-direct) <= ATOL[name]
                two = direct
            p = {"less": distribution.cdf(value), "greater": distribution.sf(value), "two-sided": two}[side]
            rows.append([sizes[a], sizes[b], *model.params[[a, b]].tolist(), diff, float(value), float(p)])
        probabilities = [row[-1] for row in rows]
        adjusted = probabilities if rule == "none" else multipletests(probabilities, method=rule)[1].tolist()
        data.extend([*row, q] for row, q in zip(rows, adjusted, strict=True))
    summary = dict(test=name, groups=order, sizes=sizes, features=features, alternative=side, adjustment=rule,
                   pairs_per_feature=len(pairs), statistic=statistic)
    if name == "conover":
        summary["df"] = len(annotations)-len(order)
    info.update(missing_code=None, representation="posthoc."+name)
    columns = ["n_a", "n_b", "mean_rank_a", "mean_rank_b", "rank_diff", statistic, "p", "adjusted_p"]
    return data, names, info, columns, summary


def verify(name, case, form, params, outputs):
    rows, fields, info, columns, summary = _reference(name, case, form, params)
    assert outputs.keys() == {"form", "summary"}
    assert validation.canonical(outputs["summary"]) == validation.canonical(summary)
    table = outputs["form"]
    indexes = dict(sample={str(i): i for i in range(len(rows))}, feature={k: i for i, k in enumerate(columns)})
    axes = {"sample": fields}
    assert table == dict(dims=["sample", "feature"], data=table["data"], labels=indexes, info=info, axis_info=axes)
    check_writes(table, selected=fields)
    for expected, observed in zip(rows, table["data"], strict=True):
        for j, (x, y) in enumerate(zip(expected, observed, strict=True)):
            if j < 2:
                assert type(y) is int and x == y
            else:
                assert type(y) is float and isfinite(y) and abs(x-y) <= ATOL[name]
                if abs(x) >= 1e-10:
                    assert abs(x-y)/abs(x) <= RTOL
        assert 0 < observed[6] <= observed[7] <= 1
        if case == "equal_means":
            assert observed[4:] == [0., 0., 0.5, 1.]
    left = [rows, summary["sizes"]+[summary["pairs_per_feature"]]]
    right = [table["data"], outputs["summary"]["sizes"]+[outputs["summary"]["pairs_per_feature"]]]
    if name == "conover":
        left[1].append(summary["df"])
        right[1].append(outputs["summary"]["df"])
    deviation = validation._difference(left, right)
    context = {k: summary[k] for k in ("test", "groups", "features", "alternative", "adjustment", "statistic")}
    metadata = dict(source="Synthetic independent groups, "+case, form=form, output_labels=indexes,
                    output_info=info, output_axis_info=axes, summary_context=context,
                    counts="Group sizes, pairs per feature, then residual df for Conover")
    implementation = ("statsmodels OLS t contrasts on scipy average ranks and scipy.stats.t tails"
                      if name == "conover" else
                      "statsmodels OLS mean rank contrasts with pooled numpy.var(ddof=1) and scipy.stats.norm tails")
    versions = ", ".join(k+" "+version(k) for k in ("statsmodels", "scipy", "numpy"))
    if case != "equal_means":
        implementation += f". Cross-check two-sided tails with scikit_posthocs.posthoc_{name} in group_controls.json"
        versions += ", scikit-posthocs "+CONTROL["versions"]["scikit_posthocs"]
    if params["adjustment"] != "none":
        implementation += ". Apply statsmodels multipletests separately per feature"
    ref = dict(implementation=implementation, version=versions)
    return dict(input=metadata, parameters=params, expected=left, observed=right, metric="max_abs",
                tolerance=ATOL[name], deviation=deviation, conclusion="pass", reference=ref,
                scope="Compare all columns in feature then ordered-pair sequence and all summary counts. "
                      "Match counts, labels and bindings exactly. Relative error at most 5e-11 for "
                      "reference magnitudes at least 1e-10. Direction is first minus second.",
                limitations="Synthetic complete independent groups. Asymptotic rank comparisons only. "
                            "No exact inference, paired data, cross-feature adjustment or omnibus decision.")


def measurement(name, source, run):
    cases = []
    for case, side, rule in CASES:
        values, params = fixture(case, side, rule)
        before = deepcopy((values, params))
        result = run(values, params)
        assert before == (values, params)
        cases.append(verify(name, case, values["form"], params, result))
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    reasons = {}

    def reject(key, message, change):
        values, params = fixture("ordered")
        f = values["form"]
        change(f, f["data"], f["info"], params)
        with pytest.raises(ValueError, match=message) as exc:
            run(values, params)
        reasons[key] = str(exc.value)

    reject("unconfirmed", "independent", lambda f, d, i, p: p.update(confirm_independent=False))
    reject("missing_order", "parameters", lambda f, d, i, p: p.pop("group_order"))
    reject("extra", "parameters", lambda f, d, i, p: p.update(missing="impute"))
    reject("side", "alternative", lambda f, d, i, p: p.update(alternative="left"))
    reject("rule", "adjustment", lambda f, d, i, p: p.update(adjustment="unknown"))
    reject("duplicate", "Duplicate sample", lambda f, d, i, p: i["sid"].__setitem__(0, "1"))
    reject("no_marker", "missing_code", lambda f, d, i, p: i.pop("missing_code"))
    reject("marker", "missing_code", lambda f, d, i, p: i.update(missing_code=-1))
    reject("axes", "axes", lambda f, d, i, p: f.update(dims=["feature", "feature"]))
    reject("width", "rectangular", lambda f, d, i, p: d[-1].pop())
    reject("position", "positions", lambda f, d, i, p: f["labels"]["sample"].update({"0": 1}))
    reject("missing_group", "annotation", lambda f, d, i, p: i["arm"].pop())
    reject("unbound_group", "unencoded", lambda f, d, i, p: f["axis_info"]["sample"].remove("arm"))
    reject("same_column", "unencoded", lambda f, d, i, p: p.update(group_key="sid"))
    reject("absent_key", "unencoded", lambda f, d, i, p: p.update(sample_key="absent"))
    reject("bad_unit", "annotation", lambda f, d, i, p: i["unit"].append("extra"))
    reject("alias", "annotation", lambda f, d, i, p: f["axis_info"]["feature"].append("sid"))
    reject("represented", "Conflicting", lambda f, d, i, p: i.update(representation="pvalue"))
    reject("transformed", "Conflicting", lambda f, d, i, p: i.update(transform="rank"))
    reject("encoded_value", "unencoded", lambda f, d, i, p: i["encoders"]["feature"].update(weight={}))
    reject("blank_id", "nonempty", lambda f, d, i, p: i["sid"].__setitem__(0, "  "))
    reject("empty_group", "nonempty", lambda f, d, i, p: i["arm"].__setitem__(0, None))
    reject("numeric_group", "nonempty", lambda f, d, i, p: i["arm"].__setitem__(0, 1))
    reject("singleton", "at least two", lambda f, d, i, p: i.update(arm=["A", "B"]+["C"]*(len(d)-3)+["B"]))
    reject("one_group", "every observed", lambda f, d, i, p: (i.update(arm=["A"]*len(d)), p.update(group_order="A")))
    reject("constant", "variation", lambda f, d, i, p: [row.__setitem__(1, 0) for row in d])
    if name == "conover":
        reject("zero_residual", "variation", lambda f, d, i, p: [
            row.__setitem__(1, GROUPS.index(g)) for row, g in zip(d, i["arm"], strict=True)])
    for k in ("sid", "arm"):
        reject("encoded_"+k, "unencoded", lambda f, d, i, p: i["encoders"]["sample"].update({k: {}}))
    for key, value in (("missing", None), ("boolean", False), ("text", "2"), ("large_integer", 2**53)):
        reject(key, "finite", lambda f, d, i, p: d[-1].__setitem__(0, value))
    for key, order, msg in (("unknown", "A,B,C,D", "every observed"), ("omitted", "A,B", "every observed"),
                            ("repeat", "A,B,B", "distinct"), ("quote", 'A,B,"C', "CSV")):
        reject("order_"+key, msg, lambda f, d, i, p: p.update(group_order=order))
    for key, labels, msg in (("reserved", "x,a,b", "non-reserved"), ("duplicate", "a,b,a", "distinct"),
                             ("conflict", "p,a,b", "non-reserved"), ("short", "a,b", "non-reserved")):
        reject("labels_"+key, msg, lambda f, d, i, p: p.update(output_labels=labels))
    for x in (-32, 64):
        def unmatched(f, d, i, p):
            f["labels"]["sample"]["extra"] = len(d)
            d.append([x, 10])
            i["sid"].append("no group")
            i["batch"].append("x")
        reject("unmatched_"+str(x), "annotation", unmatched)
        reject("unmatched_missing_"+str(x), "complete finite", lambda f, d, i, p: (
            unmatched(f, d, i, p), d[3].__setitem__(0, None)))
    return reasons


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_posthoc_evidence(name, tmp_path, record_property):
    stage, data = tmp_path / "stage", tmp_path / "data"
    stage.mkdir()
    data.mkdir()
    meta = operator_declaration(library.declaration(name, stage), library.LIBRARY)
    source = (stage / name / "operator.py").read_bytes()
    assert source == library.source(name)
    pair = meta, source.decode()
    interpreter.check_trusted({("operonsi-posthoc", "1.0.0", "posthoc."+name): pair})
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

    def by_pair(case, side="less"):
        obs = check["cases"][CASES.index((case, side, "holm"))]
        info = obs["input"]["output_info"]
        keys = zip(info["variable"], info["first"], info["second"], strict=True)
        return dict(zip(keys, obs["observed"][0], strict=True))

    base = by_pair("ordered")
    assert all(base == by_pair(key) for key in ("transposed", "permuted", "shifted"))
    reverse = by_pair("reversed")
    higher = by_pair("ordered", "greater")
    for key, row in base.items():
        feature, a, b = key
        opposite = reverse[feature, b, a]
        assert opposite[:6] == [row[1], row[0], row[3], row[2], -row[4], -row[5]]
        assert opposite[6:] == higher[key][6:] and row[6] + opposite[6] == 1.0
    record_property("posthoc", validation.canonical(dict(operator=name, measured=check,
                    rejected=invalid_inputs(name, run), reversal=True)).decode())
