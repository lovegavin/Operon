"""Paired measurements and controls under docs/protocol/{operator,form-info}.md."""

from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from field_observations import BASE, ID, MASS, PREDICTORS, observations
from field_reference import Case, declared, form
from operonsi.capsules import interpreter, validation
from operonsi.libraries.manifest import operator_declaration
from runtime_assets import install
from scripts import build_bivariate_library as library
from scripts.check_form_info import check_writes
from test_official_form_formats import official, workspace
from test_public_field_info import run_field_case, run_field_rejection


CASES = ("iris", "reversed", "penguins", "transposed", "swapped", "ties", "incomplete", "negative")
ATOL = 1e-10
REFERENCES = {
    "pearson_r": "scipy.stats.pearsonr statistic",
    "spearman_rho": "scipy.stats.spearmanr statistic",
    "kendall": "scipy.stats.kendalltau variant=b statistic",
    "ols": "scipy.stats.linregress slope and intercept",
    "theil_sen": "scipy.stats.theilslopes method=separate",
    "siegel": "scipy.stats.siegelslopes method=hierarchical",
}


def _reference(name, source, params):
    columns = source["labels"]["feature"]
    data = np.asarray(source["data"], dtype=float)
    if source["dims"][0] == "feature":
        data = data.T
    x, y = data[:, [columns[params[k]] for k in ("x_column", "y_column")]].T
    ids = np.asarray(source["info"][params["sample_key"]])
    valid = np.isfinite(x) & np.isfinite(y)
    assert valid.all() or params["missing"] == "omit"
    x, y = x[valid], y[valid]
    if name == "pearson_r":
        result = {name: float(stats.pearsonr(x, y).statistic)}
    elif name == "spearman_rho":
        result = {name: float(stats.spearmanr(x, y).statistic)}
    elif name == "kendall":
        result = {"kendall_tau_b": float(stats.kendalltau(x, y, variant="b").statistic)}
    else:
        if name == "ols":
            fit = stats.linregress(x, y)
        elif name == "theil_sen":
            fit = stats.theilslopes(y, x, method="separate")
        else:
            assert name == "siegel"
            fit = stats.siegelslopes(y, x, method="hierarchical")
        result = dict(slope=float(fit.slope), intercept=float(fit.intercept))
    values = dict(n=len(x), **result)
    expected = form(pd.DataFrame([values]), list(values), [])
    expected["data"] = [list(values.values())]
    log = dict(parameters=params, included_ids=ids[valid].tolist(), excluded_ids=ids[~valid].tolist())
    return expected, log


def _fixture(case):
    if case in ("iris", "reversed"):
        design = json.loads((BASE / "expected.json").read_bytes())["iris"]
        file = BASE / design["file"]
        assert sha256(file.read_bytes()).hexdigest() == design["sha256"]
        table = pd.read_csv(file, names=["sepal_cm", "width", "petal_cm", "pw", "species"])
        table[ID] = "iris-" + table.index.astype(str)
        table = table.iloc[::5]
        if case == "reversed":
            table = table.iloc[::-1]
        fields, extra = ["sepal_cm", "petal_cm"], [ID, "species"]
        provenance = dict(source="UCI Iris, Bezdek data, every fifth row from zero", doi=design["doi"],
                          sha256=design["sha256"], case=case, units="cm")
    elif case in ("penguins", "transposed", "swapped"):
        _, table, _, _, design = observations("penguins")
        table = table.iloc[:32]
        fields, extra = [PREDICTORS[2], MASS], [ID, "Island", "Individual ID"]
        provenance = dict(source="Palmer penguins, first 32 observations including missing pairs",
                          sha256=design["source"]["sha256"], doi=design["source"]["doi"], case=case,
                          key=design["key"], numeric_missing=design["numeric_na"])
    else:
        table = pd.DataFrame(dict(a=[1, 2, 2, 3, 5, 5, 5, 7], b=[2, 3, 3, -1, 2, 1, 4, 0]))
        table[ID] = ["001", "1", "一", "A,B", "xy", "s", "v", "０"]
        if case == "incomplete":
            table.loc[[0, 3], "a"] = np.nan
            table.loc[[3, 6], "b"] = np.nan
        if case == "negative":
            table["b"] = 5 - 2 * table.a
        fields, extra = ["a", "b"], [ID]
        provenance = dict(source="Synthetic tied measurements for boundary checks", case=case)
    source = form(table, fields, extra, transpose=case == "transposed")
    if case == "transposed":
        for dim, index in source["labels"].items():
            source["labels"][dim] = dict(reversed(list(index.items())))
    a, b = fields[::-1] if case == "swapped" else fields
    params = dict(sample_key=ID, x_column=a, y_column=b,
                  missing="omit" if table[fields].isna().any().any() else "reject")
    return {"form": source}, params, provenance


def measurement(name, source, run):
    rows = []
    for case in CASES:
        inputs, params, provenance = _fixture(case)
        before = deepcopy((inputs, params))
        ref, log = _reference(name, inputs["form"], params)
        reply = run(inputs, params)
        assert (inputs, params) == before
        actual = reply["form"]
        check_writes(actual)
        assert reply.keys() == {"form", "summary"} and reply["summary"] == log
        assert dict(actual, data=ref["data"]) == ref
        assert type(actual["data"][0][0]) is int and actual["data"][0][0] == ref["data"][0][0]
        delta = validation._difference(ref["data"], actual["data"])
        assert delta <= ATOL, (name, case, delta)
        rows.append(dict(reference=dict(implementation=REFERENCES[name], version=version("scipy")),
                         input=dict(**provenance, **inputs, expected_summary=log,
                                    output_layout={k: v for k, v in ref.items() if k != "data"}),
                         parameters=params, expected=ref["data"], observed=actual["data"], deviation=delta,
                         tolerance=ATOL, metric="max_abs", conclusion="pass",
                         scope="All result cells. Exact pair count, row IDs, exclusions, axes, labels and annotations.",
                         limitations="Point estimates only. No confidence intervals, study-design validation or "
                                     "guarantee for ill-conditioned data or extreme scales."))
    return dict(source_sha256=sha256(source).hexdigest(), cases=rows)


def _reject(run, name):
    base, params, _ = _fixture("penguins")
    cases = {
        "duplicate": ("unique", lambda f, p: f["info"][ID].__setitem__(3, f["info"][ID][0])),
        "missing": ("Incomplete pair", lambda f, p: p.update(missing="reject")),
        "policy": ("missing policy", lambda f, p: p.update(missing="ignore")),
        "absent": ("sample annotation", lambda f, p: p.update(sample_key="unknown")),
        "encoded": ("unencoded", lambda f, p: f["info"].update(encoders={"feature": {MASS: {}}})),
        "marker": ("missing_code", lambda f, p: f["info"].pop("missing_code")),
        "representation": ("Conflicting", lambda f, p: f["info"].update(representation="scaled")),
        "transform": ("Conflicting", lambda f, p: f["info"].update(transform="log")),
        "annotation": ("axis annotation", lambda f, p: f["info"]["Island"].pop()),
        "labels": ("Labels", lambda f, p: f["labels"]["feature"].update({MASS: 0})),
        "same": ("distinct", lambda f, p: p.update(y_column=p["x_column"])),
        "shape": ("rectangular", lambda f, p: f["data"][0].pop()),
        "constant": ("nonconstant", lambda f, p: [r.__setitem__(0, 1) for r in f["data"]]),
        "small": ("three complete", lambda f, p: [r.__setitem__(0, None) for r in f["data"][2:]]),
    }
    errors = {}
    for fault, (message, change) in cases.items():
        inputs, options = deepcopy((base, params))
        change(inputs["form"], options)
        with pytest.raises(ValueError, match=message) as exc:
            run(inputs, options)
        errors[fault] = dict(message=str(exc.value), expected=message, inputs=inputs, parameters=options)
    if name in {"kendall", "siegel", "theil_sen"}:
        table = pd.DataFrame({"a": range(513), "b": range(513), ID: list(map(str, range(513)))})
        options = dict(sample_key=ID, x_column="a", y_column="b", missing="reject")
        with pytest.raises(ValueError, match="512") as exc:
            run({"form": form(table, ["a", "b"], [ID])}, options)
        errors["size"] = dict(message=str(exc.value), expected="512", n=513, parameters=options)
    return errors


@pytest.mark.parametrize("name", sorted(library.METHODS))
def test_isolated_bivariate(name, tmp_path, record_property):
    stage = tmp_path / "stage"
    stage.mkdir()
    meta = operator_declaration(library.declaration(name, tmp_path, stage), library.LIBRARY)
    raw = (stage / name / "operator.py").read_bytes()
    key = (meta["library_id"], meta["library_version"], meta["operator_id"])
    pair = meta, raw.decode()
    interpreter.check_trusted({key: pair})
    data = tmp_path / "data"
    data.mkdir()
    receipt = install(data)
    assert meta["assets"][0]["selector"]["sha256"] == receipt["sha256"]
    env = interpreter._prepare(tmp_path / "cache", meta, data)
    assert interpreter._verify_environment(env, meta, pair[1], 30) == (3, 12, 16)

    def run(inputs, params):
        return interpreter._run(env, pair, inputs, params)

    from test_packaged_scientific_replay import _compare

    live = measurement(name, raw, run)
    saved = json.loads((library.SOURCES / (name + ".validation.json")).read_bytes())
    assert live["source_sha256"] == saved["source_sha256"]
    proof = [_compare(meta, old, new) for old, new in zip(saved["cases"], live["cases"], strict=True)]
    errors = _reject(run, name)
    record_property("bivariate", json.dumps(dict(identity=key, source_sha256=live["source_sha256"],
                    metadata_sha256=sha256(validation.canonical(meta)).hexdigest(),
                    comparisons=proof, rejections=errors), allow_nan=False))


def _field_case(strict=False):
    _, data, _, _, details = observations("penguins")
    fields, annotations = [PREDICTORS[2], MASS], [ID, "Species", "Island", "Individual ID"]
    case = Case("penguin_pair_rejection" if strict else "penguin_bivariate")
    case.details = dict(details, scope="Whole-table descriptive comparisons only. Species pooled. "
                                       "No independence, causal or predictive claim.")
    case.read("traits", data[fields + annotations], fields, annotations)
    params = dict(sample_key=ID, x_column=fields[0], y_column=fields[1], missing="reject" if strict else "omit")
    for name in sorted(library.METHODS):
        node = declared("bivariate." + name, {"form": "traits.form"}, **params)
        if strict:
            case.graph["nodes"].append(dict(node, id=name))
            case.write(name)
            return case, name, "Incomplete pair"
        ref, log = _reference(name, case.expected["traits"]["form"], params)
        case.add(name, node, REFERENCES[name], ref, log, atol=ATOL)
        case.write(name)
    return case


def test_penguin_bivariate_graph(workspace, tmp_path, record_property):
    run_field_case(_field_case(), workspace, tmp_path, record_property)


def test_missing_pair_rejected_before_export(workspace, tmp_path, record_property):
    run_field_rejection(*_field_case(True), workspace, tmp_path, record_property)
