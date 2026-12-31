"""Independent OLS controls and object checks under docs/protocol/operator.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json

import numpy as np
import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_partial_library as library
from scripts.check_form_info import check_writes
from test_source_pairwise_measurements import DATA, IDS


NAME = "pearson"
PORTS = ("left", "right", "controls")
CASES = ("ordered", "transpose", "reverse", "missing", "subset", "redundant", "two_controls",
         "by_label", "complete", "axis_ids", "constant_control", "shifted", "short_duplicated",
         "large", "tiny", "negative", "mean_shared")
COUNTS = ["n", "features", "covariates", "design_rank", "df", "imputed"]
ATOL = 2e-11


def fixture(case, seed=None, *, csv=False):
    a = np.array(DATA, dtype=float)
    ids = IDS.copy()
    if seed is not None:
        rng = np.random.default_rng(seed)
        a = rng.integers(-18, 19, size=(18 + seed % 6, 5)).astype(float)
        ids += ["s" + str(i) for i in range(len(ids), len(a))]
    if case in ("missing", "complete", "mean_shared"):
        a[0, 1:4], a[3, 0], a[5, 2] = np.nan, np.nan, np.nan
    if case == "short_duplicated":
        a, ids = a[:5], ids[:5]
    if case == "reverse":
        a, ids = a[::-1, ::-1], ids[::-1]
    if case in ("large", "tiny"):
        a = np.ldexp(a, 960 if case == "large" else -980)
    if case == "negative":
        a[:, :2] *= -1
    left, right, c = a[:, :2], a[:, 2:4], a[:, 4]
    controls = [c]
    if case in ("redundant", "short_duplicated"):
        controls.append(2*c)
    if case == "short_duplicated":
        controls.extend([c+3, np.ones(len(ids))])
    if case == "constant_control":
        controls = [np.ones(len(ids))]
    if case == "two_controls":
        controls.append(np.arange(len(ids)))
    if case == "shifted":
        controls.extend([-2*c+1, np.ones(len(ids))])
    params = dict(id_column="sid", pairing="position", left_label="left_id", right_label="right_id")
    if case == "axis_ids":
        params.pop("id_column")
    if case in ("missing", "complete", "mean_shared"):
        params["missing"] = "complete" if case == "complete" else "mean"
    if case in ("subset", "mean_shared"):
        params["samples"] = "shared"
    ynames = ["y1", "y2"]
    if case == "by_label":
        params.pop("pairing")
        ynames, right = ["x2", "x1"], right[:, ::-1]
    forms = {}
    for port, matrix, names in (("left", left, ["x1", "x2"]), ("right", right, ynames),
                                 ("controls", np.column_stack(controls), ["c"+str(i+1) for i in range(len(controls))])):
        order = np.arange(len(ids))
        if seed is not None:
            order = rng.permutation(order)
        elif port == "right":
            order = order[::-1]
            if case in ("subset", "mean_shared"):
                order = order[2:]
        keys = [ids[i] for i in order]
        matrix = matrix[order]
        dims = ["sample", "feature"]
        transpose = case == "transpose" or (seed is not None and seed % 2 == 1)
        if not csv and transpose != (port == "right"):
            dims, matrix = dims[::-1], matrix.T
        samples = keys if case == "axis_ids" else list(map(str, range(len(keys))))
        labels = {"sample": {k: i for i, k in enumerate(samples)},
                  "feature": {k: i for i, k in reversed(list(enumerate(names)))}}
        info = dict(missing_code=None, sid=keys, group=["batch"]*len(keys), extra="irrelevant",
                    encoders={"sample": {"group": {"batch": 0}}})
        forms[port] = dict(dims=dims, data=np.where(np.isnan(matrix), None, matrix).tolist(),
                           labels=labels, info=info, axis_info={"sample": ["sid", "group"]})
    return forms, params


def _frames(inputs, params):
    import pandas as pd

    frames = {}
    for key, form in inputs.items():
        labels = form["labels"]
        ids = (form["info"][params["id_column"]] if "id_column" in params
               else sorted(labels["sample"], key=labels["sample"].get))
        values = np.array(form["data"], dtype=float)
        if form["dims"][0] != "sample":
            values = values.T
        frames[key] = pd.DataFrame(values, index=ids, columns=sorted(labels["feature"], key=labels["feature"].get))
    return frames


def _reference(case, inputs, params):
    from scipy.linalg import qr
    from statsmodels.regression.linear_model import OLS

    frames = _frames(inputs, params)
    x, y, c = (frames[k] for k in PORTS)
    ids = x.index.intersection(y.index, sort=False).intersection(c.index, sort=False)
    missing = params.get("missing", "reject")
    pairing = params.get("pairing", "label")
    if missing == "complete":
        keep = np.logical_and.reduce([~v.loc[ids].isna().any(axis=1).to_numpy() for v in frames.values()])
        ids = ids[keep]
    imputed = sum(int(v.loc[ids].isna().sum().sum()) for v in frames.values())
    if missing == "mean":
        x, y, c = [v.fillna(v.mean()) for v in (x, y, c)]
    if pairing == "label":
        y = y.loc[:, x.columns]
    expected = []
    for j in range(x.shape[1]):
        design = np.column_stack([np.ones(len(ids)), c.loc[ids], x.loc[ids].iloc[:, j]])
        response = y.loc[ids].iloc[:, j].to_numpy()
        if case in ("large", "tiny"):
            design = design / np.max(abs(design), axis=0)
            response = response / max(abs(response))
        fit = OLS(response, design).fit()
        t, df = float(fit.tvalues[-1]), int(fit.df_resid)
        # Check estimability with independent controls selected by pivoted QR.
        nuisance = design[:, :-1]
        rank = np.linalg.matrix_rank(nuisance)
        assert df == len(ids) - rank - 1
        _, _, pivot = qr(nuisance, mode="economic", pivoting=True)
        reduced = OLS(response, design[:, [*pivot[:rank], -1]]).fit()
        assert reduced.df_resid == df
        np.testing.assert_allclose([reduced.tvalues[-1], reduced.pvalues[-1]],
                                   [t, fit.pvalues[-1]], rtol=0, atol=ATOL)
        expected.append([float(t/np.hypot(t, np.sqrt(df))), t, float(fit.pvalues[-1]), df])
    assert len({r[3] for r in expected}) == 1
    n = len(ids)
    summary = dict(n=n, features=x.shape[1], covariates=c.shape[1], design_rank=n-df-1, df=df,
                   imputed=imputed, sample_ids=ids.tolist(), control_names=c.columns.tolist(),
                   excluded={k: v.index.difference(ids, sort=False).tolist() for k, v in frames.items()},
                   pairing=pairing, samples=params.get("samples", "strict"), missing=missing)
    fields = [params["left_label"], params["right_label"]]
    info = {fields[0]: list(x), fields[1]: list(y), "representation": "partial.pearson", "missing_code": None}
    labels = dict(sample={k: i for i, k in enumerate(x)}, feature=dict(r=0, t=1, p=2, df=3))
    return dict(dims=["sample", "feature"], axis_info={"sample": fields}, data=expected, info=info, labels=labels), summary


def verify(case, inputs, params, outputs):
    reference, summary = _reference(case, inputs, params)
    assert outputs.keys() == {"form", "summary"} and outputs["summary"] == summary
    f = outputs["form"]
    expected, df = reference["data"], summary["df"]
    fields, labels, info = reference["axis_info"]["sample"], reference["labels"], reference["info"]
    assert f == dict(reference, data=f["data"])
    check_writes(f, selected=fields)
    assert len(f["data"]) == len(expected)
    assert all(type(r[3]) is int and r[3] == df and -1 < r[0] < 1 and 0 <= r[2] <= 1 for r in f["data"])
    left = [expected, [summary[k] for k in COUNTS]]
    right = [f["data"], [outputs["summary"][k] for k in COUNTS]]
    delta = validation._difference(left, right)
    assert delta <= ATOL, (case, delta)
    return dict(input=dict(source="Synthetic paired quantitative matrices, " + case, **inputs,
                           output_labels=labels, output_info=info, summary_fields=COUNTS, alignment=summary),
                parameters=params, expected=left, observed=right, metric="max_abs", tolerance=ATOL,
                deviation=delta, conclusion="pass",
                reference=dict(implementation="statsmodels OLS of each right column on an intercept, controls "
                               "and paired left column. Partial r from the signed t statistic and residual df. "
                               "Check with scipy pivoted QR. Normalize extreme columns before fitting. Align using pandas.",
                               version=", ".join(k+" "+version(k) for k in ("statsmodels", "scipy", "numpy", "pandas"))),
                scope="Check r, t, two-sided unadjusted p and exact residual df per feature pair. Compare sample "
                      "alignment, dropped IDs, feature labels, output annotations and all summary counts exactly.",
                limitations="Synthetic linear models only. No claim about causation, missingness bias or multiple "
                            "testing. Mean replacement uses each original column before intersection. "
                            "Inference assumes independent observations and Gaussian homoscedastic errors.")


def measurement(name, source, run):
    assert name == NAME
    cases = []
    for case in CASES:
        inputs, params = fixture(case)
        before = deepcopy((inputs, params))
        result = run(inputs, params)
        assert (inputs, params) == before
        cases.append(verify(case, inputs, params, result))
    values = {case: row["observed"][0] for case, row in zip(CASES, cases, strict=True)}
    assert all(values[k] == values["ordered"] for k in ("by_label", "transpose", "redundant", "shifted",
                                                         "axis_ids", "tiny", "large"))
    assert [r[-1] for r in values["redundant"]] == [6, 6]
    assert [r[-1] for r in values["short_duplicated"]] == [2, 2]
    return dict(source_sha256=sha256(source).hexdigest(), cases=cases)


def invalid_inputs(name, run):
    assert name == NAME
    rejected = {}

    def reject(key, message, change, port="controls"):
        inputs, params = fixture("ordered", csv=True)
        f = inputs[port]
        change(f, f["info"], f["data"], params)
        with pytest.raises(ValueError, match=message) as exc:
            run(inputs, params)
        rejected[key] = str(exc.value)

    for port in PORTS:
        reject(port+"_duplicate", "distinct", lambda f, i, d, p: i["sid"].__setitem__(1, i["sid"][0]), port)
        reject(port+"_encoded", "unencoded", lambda f, i, d, p: i["encoders"]["sample"].update(sid={}), port)
        reject(port+"_marker", "missing_code", lambda f, i, d, p: i.pop("missing_code"), port)
        reject(port+"_ragged", "rectangular", lambda f, i, d, p: d[0].pop(), port)
        reject(port+"_missing", "Missing", lambda f, i, d, p: d[0].__setitem__(0, None), port)
        reject(port+"_conflict", "Conflicting", lambda f, i, d, p: i.update(transform="rank"), port)
    reject("bad_axis", "axes", lambda f, i, d, p: f.update(dims=["feature", "feature"]))
    reject("empty", "rectangular", lambda f, i, d, p: d.clear())
    reject("mismatch", "sets", lambda f, i, d, p: i["sid"].__setitem__(1, "absent"))
    reject("annotation", "annotation", lambda f, i, d, p: i["group"].pop())
    reject("unbound", "annotation", lambda f, i, d, p: p.update(id_column="not_present"))
    reject("empty_id", "distinct", lambda f, i, d, p: i["sid"].__setitem__(0, "  "))
    reject("numeric_id", "distinct", lambda f, i, d, p: i["sid"].__setitem__(0, 1))
    reject("bad_label", "positions", lambda f, i, d, p: f["labels"]["sample"].update({"1": 0}))
    reject("encoded_data", "unencoded", lambda f, i, d, p: i["encoders"].update(feature={"c1": {}}))
    reject("feature_order", "Feature mismatch", lambda f, i, d, p: p.pop("pairing"))
    reject("integer", "finite", lambda f, i, d, p: d[1].__setitem__(0, 2**53))
    reject("boolean", "finite", lambda f, i, d, p: d[1].__setitem__(0, False))
    reject("wrong_marker", "missing_code", lambda f, i, d, p: i.update(missing_code=0))
    reject("pairing", "Invalid pairing", lambda f, i, d, p: p.update(pairing="approximate"))
    reject("samples", "Invalid pairing", lambda f, i, d, p: p.update(samples="all"))
    reject("missing", "Invalid pairing", lambda f, i, d, p: p.update(missing="zero"))
    reject("same_header", "distinct", lambda f, i, d, p: p.update(right_label=p["left_label"]))
    reject("reserved", "non-reserved", lambda f, i, d, p: p.update(right_label="spot"))
    reject("collision", "non-reserved", lambda f, i, d, p: p.update(left_label="df"))
    reject("unknown", "parameters", lambda f, i, d, p: p.update(method="rank"))

    def edge(key, message, inputs, params):
        with pytest.raises(ValueError, match=message) as exc:
            run(inputs, params)
        rejected[key] = str(exc.value)

    inputs, p = fixture("ordered", csv=True)
    i = inputs["controls"]
    c = i["data"]
    i["data"] = [[None] for _ in c]
    edge("all_missing", "entirely missing", inputs, dict(p, missing="mean"))
    edge("no_complete", "Not enough", inputs, dict(p, missing="complete"))
    i["data"] = c
    i["info"]["sid"] = ["absent"+k for k in IDS]
    edge("disjoint", "Not enough", inputs, dict(p, samples="shared"))
    for key, factor in (("perfect", 1), ("negative", -1)):
        inputs, p = fixture("ordered", csv=True)
        inputs["right"]["data"] = [[v*factor for v in row] for row in inputs["left"]["data"][::-1]]
        edge(key, "near-perfect", inputs, p)
    for port in ("left", "right"):
        inputs, p = fixture("ordered", csv=True)
        for row, val in zip(inputs[port]["data"], c if port == "left" else c[::-1], strict=True):
            row[0] = val[0]
        edge(port+"_dependent", "No residual", inputs, p)
    inputs, p = fixture("redundant", csv=True)
    inputs["controls"]["data"][1][1] += 1e-12
    edge("almost_dependent", "Nearly dependent", inputs, p)
    inputs, p = fixture("ordered", csv=True)
    for f in inputs.values():
        if f is inputs["right"]:
            f["data"].reverse()
            f["info"]["sid"].reverse()
        f["labels"]["sample"] = {str(i): i for i in range(3)}
        f["data"] = f["data"][:3]
        for k in ("sid", "group"):
            f["info"][k] = f["info"][k][:3]
    edge("zero_df", "positive residual", inputs, p)
    inputs, p = fixture("ordered", csv=True)
    f = inputs["right"]
    f["labels"]["feature"].pop("y2")
    f["data"] = [r[:1] for r in f["data"]]
    edge("wrong_width", "Feature mismatch", inputs, p)
    return rejected


@pytest.fixture
def isolated(tmp_path):
    stage, data = tmp_path / "stage", tmp_path / "data"
    stage.mkdir()
    data.mkdir()
    meta = operator_declaration(library.declaration(NAME, stage), library.LIBRARY)
    source = (stage / NAME / "operator.py").read_bytes()
    assert source == library.source(NAME)
    pair = meta, source.decode()
    interpreter.check_trusted({("operonsi-partial", "1.0.0", "partial.pearson"): pair})
    receipt = install(data)
    assert meta["environment"] == [meta["python_runtime"]["asset"]] and len(meta["assets"]) == 1
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(tmp_path / "cache", meta, data)
    assert tuple(interpreter._verify_environment(env, meta, pair[1], 30)) == (3, 12, 16)
    return meta, source, lambda inputs, params: interpreter._run(env, pair, inputs, params)


def test_partial_reference(isolated, record_property):
    meta, source, run = isolated
    check = measurement(NAME, source, run)
    saved = json.loads((library.SOURCES / (NAME + ".validation.json")).read_bytes())
    assert check["source_sha256"] == saved["source_sha256"]
    for old, new in zip(saved["cases"], check["cases"], strict=True):
        validation._case(new, meta)
        for key in ("input", "parameters", "scope", "limitations", "metric", "tolerance", "conclusion"):
            assert old[key] == new[key]
        assert old["reference"]["implementation"] == new["reference"]["implementation"]
        assert validation._difference(old["expected"], new["expected"]) <= ATOL
        assert old["observed"] == new["observed"]
    record_property("partial", validation.canonical(check).decode())


def test_partial_rejections(isolated, record_property):
    _, _, run = isolated
    rejected = invalid_inputs(NAME, run)
    record_property("partial_rejections", json.dumps(rejected, sort_keys=True))


def test_partial_randomized(isolated, record_property):
    _, source, run = isolated
    checks = []
    kinds = ("redundant", "two_controls", "shifted", "negative", "constant_control", "by_label")
    for seed in range(2401, 2425):
        kind = kinds[seed % len(kinds)]
        inputs, params = fixture(kind, seed=seed)
        checks.append(verify(f"{kind} seed {seed}", inputs, params, run(inputs, params)))
    assert len({validation.canonical(c["input"]["left"]["data"]) for c in checks}) == len(checks) == 24
    record_property("partial_additional", validation.canonical(dict(
        source_sha256=sha256(source).hexdigest(), cases=checks, acceptance=False)).decode())
