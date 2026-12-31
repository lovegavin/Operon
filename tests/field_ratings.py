"""Public multi-rater observations and expected Forms under docs/protocol/operator.md."""

from hashlib import sha256
from math import comb
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import field_controls as controls
from field_reference import Case, declared, form
from test_agreement_evidence import ATOL, COHEN, FLEISS, Q, SQUARE, _reference
from test_association_evidence import ATOL as ASSOCIATION_ATOL, NOMINAL


def public_controls():
    if not (folder := os.environ.get("OPERONSI_PUBLIC_INPUTS")):
        pytest.skip("Set OPERONSI_PUBLIC_INPUTS to a folder prepared with tests/field_controls.py")
    root = Path(folder)
    path = root / "controls" / "references.json"
    if not path.is_file() and not (root / controls.PACKAGE).exists():
        pytest.skip("Requires the kappaGold, InsectSprays and ToothGrowth external controls")
    raw = path.read_bytes()
    data = json.loads(raw)
    # The reviewed controls predate the R executable environment variable rename.
    # Authenticate every other byte of the generator and the original reference data.
    source = Path(controls.__file__).read_bytes()
    assert source.count(b'"OPERONSI_QVALUE_R"') == 1
    old = sha256(source.replace(b'"OPERONSI_QVALUE_R"', b'"OPERON_QVALUE_R"')).hexdigest()
    assert data["generator"] in (old, sha256(source).hexdigest())
    prior = raw.replace(data["generator"].encode(), old.encode(), 1)
    assert sha256(prior).hexdigest() == "e359d4ec3cb43e2283d8fb80bb4599702ba3ddec188f0511d8c719975dd5c3b1"
    assert data["inputs"] == controls.PINS == {k: controls.digest(root / k) for k in controls.PINS}
    assert data["r_script"] == controls.digest(controls.R_SCRIPT)
    for name, pin in data["exports"].items():
        assert controls.digest(path.parent / name) == pin
    return root, data


def _ratings(case, name):
    root, data = public_controls()
    filename = name + ".csv"
    table = pd.read_csv(root / "controls" / filename, index_col="id", na_filter=False)
    assert table.index.is_unique
    case.details = dict(source=dict(file=controls.PACKAGE, sha256=controls.PINS[controls.PACKAGE],
                        url="https://cran.r-project.org/src/contrib/" + controls.PACKAGE,
                        license="MIT + file LICENSE", copyright="2023 kappaGold authors",
                        member=f"kappaGold/data/{name}.rda", documentation=f"kappaGold/man/{name}.Rd",
                        csv_sha256=data["exports"][filename], conversion=data["r_script"], R=data["versions"]["R"]),
                        ids=table.index.tolist(), columns=list(table.columns))
    return table


def _agreement(case, key, name, frame, **options):
    params = dict(row_key="id", **options)
    ids = frame.index.tolist()
    columns = list(frame)
    ordered = frame.loc[columns] if name in SQUARE else frame
    method, values = _reference(name, params, ordered)
    summary = dict(parameters=params, input_rows=ids, rows=ordered.index.tolist(), columns=columns,
                   row_totals=ordered.sum(axis=1).tolist(), column_totals=ordered.sum(axis=0).tolist())
    out = form(pd.DataFrame([values], index=["summary"]), list(values), [])
    out["data"] = [list(values.values())]
    case.add(name, declared("agreement." + name, dict(form=key + ".form"), **params), method, out, summary, atol=ATOL)
    case.write(name)


def pooled_ratings():
    from test_annotation_evidence import _reference as expansion

    case = Case("pooled_ratings")
    table = _ratings(case, "diagnoses")
    assert table.shape == (30, 6)
    categories = ["Depression", "PD", "Schizophrenia", "Neurosis", "Other"]
    assert set(table.to_numpy().ravel()) == set(categories)
    case.details.update(study="Sandifer et al. (1968), six judgments per subject selected by Fleiss",
                        scope="Varying raters. Pool within subject only. Preserve duplicate responses and order.")
    counts = pd.DataFrame({k: table.eq(k).sum(axis=1) for k in categories})
    assert counts.sum(axis=1).eq(6).all()
    source = counts.assign(responses=table.agg("|".join, axis=1)).reset_index()
    case.read("ratings", source, categories, ["id", "responses"], counts=True)
    _agreement(case, "ratings", FLEISS, counts, method="fleiss")
    params = dict(axis="sample", field="responses", separator="|", empty="keep")
    expected = expansion(dict(form=case.expected["ratings"]["form"]), params)
    assert expected["form"]["info"]["responses"] == table.to_numpy().ravel().tolist()
    assert expected["form"]["info"]["id"] == table.index.repeat(6).tolist()
    case.add("expanded", declared("annotation.expand", dict(form="ratings.form"), **params),
             "pandas.Series.str.split and explode with unmodified rating order", expected["form"], expected["summary"])
    case.write("expanded")
    return case


def _associations(case, counts, directions):
    from scipy.stats import contingency, kendalltau, somersd

    a, b = directions.T
    for name in [*NOMINAL, "kendall_tau_b", "somers_d"]:
        params = dict(row_key="id")
        if name in NOMINAL:
            method = "contingency.association(method=" + NOMINAL[name] + ", correction=False)"
            value = contingency.association(counts.to_numpy(), method=NOMINAL[name], correction=False)
        else:
            params.update(order="as_supplied")
            if name == "somers_d":
                params["dependent"] = "column"
                method, value = "somersd(E1, E2)", somersd(a, b).statistic
            else:
                method, value = "kendalltau(E1, E2, variant=b)", kendalltau(a, b, variant="b").statistic
        summary = dict(method=name, parameters=params, rows=counts.index.tolist(), columns=list(counts),
                       row_totals=counts.sum(axis=1).tolist(), column_totals=counts.sum(axis=0).tolist(),
                       value=float(value), n=len(a))
        expected = form(pd.DataFrame({name: [value]}), [name], [])
        case.add(name, declared("association." + name, dict(form="paired.form"), **params),
                 "scipy.stats." + method, expected, summary, atol=ASSOCIATION_ATOL)
        case.write(name)


def _similarity(case, ratings):
    from scipy.stats import spearmanr
    from test_similarity_evidence import ATOL as tolerance

    ids = ratings.index.tolist()
    params = dict(metric="spearman", min_valid=3, id_column="id")
    case.read("profiles", ratings.reset_index(), list(ratings), ["id"])
    rho = spearmanr(ratings.to_numpy(), axis=1).statistic
    assert rho.shape == (len(ids), len(ids)) and np.isfinite(rho).all()
    out = form(pd.DataFrame(rho, index=ids, columns=ids).assign(id=ids), ids, ["id"],
               representation="similarity.spearman")
    summary = dict(samples=len(ids), features=len(ratings.columns), metric="spearman", min_valid=3,
                   valid_pairs=comb(len(ids), 2), undefined_pairs=0)
    case.add("profiles_rho", declared("similarity.sample_matrix", dict(form="profiles.form"), **params),
             "scipy.stats.spearmanr(axis=1) across the same 50 raters for every pair of items",
             out, summary, atol=tolerance)
    case.write("profiles_rho")


def paired_ratings():
    case = Case("paired_ratings")
    table = _ratings(case, "SC_test")
    assert table.shape == (34, 50)
    assert set(table.to_numpy().ravel()) == set(range(-2, 3))
    experts = [f"E{k}" for k in range(1, 12)]
    assert list(table)[39:] == experts
    order = ["less", "unchanged", "more"]
    directions = np.sign(table[["E1", "E2"]].to_numpy())
    values = np.array(order)[directions+1]
    counts = pd.crosstab(values[:, 0], values[:, 1]).loc[order, order].rename_axis("id")
    assert counts.to_numpy().sum() == len(table)
    case.details.update(study="Vanbelle and Albert (2009), doi:10.1007/s11336-009-9116-1",
                        id_source="One-based item position. Original column names.",
                        scope="Compare software on 34 fixed items. No inference on rating quality or validity.",
                        paired=dict(raters=["E1", "E2"], direction=order, signs=directions.tolist()),
                        binary=dict(raters=experts, rule="1 when rating > 0, 0 otherwise"))
    case.read("paired", counts.reset_index(), order, ["id"], counts=True)
    for name in SQUARE:
        _agreement(case, "paired", name, counts, **(dict(weights="linear") if name == COHEN else {}))
    _associations(case, counts, directions)
    binary = table[experts].gt(0).astype(int)
    case.read("binary", binary.reset_index(), experts, ["id"], counts=True)
    _agreement(case, "binary", Q, binary)
    _similarity(case, table)
    return case
