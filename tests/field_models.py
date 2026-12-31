"""Public measurement references for docs/protocol/operator.md."""

from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from field_observations import ID, MASS, PREDICTORS, observations, predictions
from field_reference import Case, declared, form


def penguin_calibration():
    from test_calibration_evidence import ATOL, CURVE, SLOPE, HL, _curve, _slope, _goodness

    case = Case("penguin_calibration")
    _, table, _, annotations, case.details = observations("penguins")
    data, case.details["split"] = predictions(table)
    case.details["scope"] = ("All rows outside the training set. Exclude unknown outcomes from each diagnostic. "
                             "Grouped results identify members in the log. Sparse bins limit interpretation.")
    case.read("predictions", data, ["probability_male", "male"], annotations)
    indexed = data.set_index(ID, verify_integrity=True)
    valid = indexed.male.notna()
    x, y = indexed.loc[valid, "probability_male"], indexed.loc[valid, "male"]
    assert len(y) == 168 and int(y.sum()) == 78 and len(indexed) == 177
    pairs = dict(sample_key=ID, outcome="male", probability="probability_male")
    curve = dict(bins=5, strategy="quantile")
    for name, params, (ref, rows, extra) in [
        (CURVE, curve, _curve(x, y, curve)),
        (SLOPE, {}, _slope(x, y)),
        (HL, dict(groups=5), _goodness(x, y, 5, None)),
    ]:
        options = dict(pairs, **params)
        summary = dict(parameters=options, n=len(y), events=int(y.sum()), included_ids=y.index.tolist(),
                       excluded_ids=indexed.index[~valid].tolist(), **extra)
        case.add(name, declared("calibration." + name, dict(form="predictions.form"), **options),
                 ref, form(pd.DataFrame(rows), list(rows[0]), []), summary, atol=ATOL)
        case.write(name)
    return case


def _models(case, data, response, predictor, sample_key, annotations, families, *, categorical=False):
    from test_glm_evidence import FIELDS, TOL, PROB_RTOL, _reference

    fields = [response, predictor]
    case.read("measurements", data, fields, annotations)
    valid = data[fields].notna().all(axis=1)
    keep = data.loc[valid]
    ids = keep[sample_key].tolist()
    omitted = data.loc[~valid, sample_key].tolist()
    levels = []
    params = dict(response=response, sample_key=sample_key, output_key="term")
    if categorical:
        params.update(categorical=predictor)
        levels = sorted(keep[predictor].unique().tolist())
        design = pd.get_dummies(keep[predictor], drop_first=True, dtype=float)
        assert design.columns.tolist() == levels[1:]
        terms = ["Intercept", *[f"{predictor}[{v}]" for v in levels[1:]]]
    else:
        design = keep[[predictor]]
        terms = ["Intercept", predictor]
    matrix = np.column_stack([np.ones(len(keep)), design])
    assert np.linalg.matrix_rank(matrix) == len(terms)
    for family in families:
        method, values, dispersion = _reference(family, matrix, keep[response].to_numpy(), .95)
        frame = pd.DataFrame(values, columns=FIELDS, index=terms)
        mask = frame.p == 0
        assert all(np.exp(frame.loc[mask, "log_p"]) == 0)
        frame.loc[mask, "p"] = np.nan
        frame["term"] = terms
        summary = dict(family=family, link="log", parameters=params, predictors=[predictor], terms=terms,
                       n=len(ids), included_ids=ids, excluded_ids=omitted, levels=levels, converged=True,
                       max_iter=200, confidence=.95, p_underflow=frame.index[mask].tolist(), dispersion=dispersion)
        case.add(family, declared("glm." + family, dict(form="measurements.form"), **params),
                 method, form(frame, FIELDS, ["term"]), summary, atol=TOL)
        # Independent solvers need not take the same number of iterations.
        case.expected[family]["solver"] = dict(iterations=[1, 200], positive_p_rtol=PROB_RTOL)
        case.write(family)
    return case


def penguin_mass():
    case = Case("penguin_mass")
    _, data, _, annotations, case.details = observations("penguins")
    case.details["scope"] = ("Mass in g against flipper length in mm, complete rows. "
                             "Check underflow by log probability and keep omitted observation IDs.")
    return _models(case, data, MASS, PREDICTORS[-1], ID, annotations, ["gamma", "inverse_gaussian"])


def spray_counts():
    from test_public_case_matrix import DATA_COMMIT, FILES

    if not (folder := os.environ.get("OPERONSI_PUBLIC_INPUTS")):
        pytest.skip("Set OPERONSI_PUBLIC_INPUTS to the pinned Rdatasets CSV directory for InsectSprays")
    case = Case("spray_counts")
    raw = (Path(folder) / "InsectSprays.csv").read_bytes()
    rows, digest = FILES["InsectSprays"]
    assert sha256(raw).hexdigest() == digest
    data = pd.read_csv(BytesIO(raw), dtype={"rownames": str})
    assert len(data) == rows and data.rownames.is_unique
    codes = {v: i for i, v in enumerate("ABCDEF")}
    assert data.spray.value_counts().to_dict() == dict.fromkeys(codes, 12)
    data["treatment"] = data.spray.map(codes)
    case.details = dict(source=dict(rows=rows, sha256=digest, file="InsectSprays.csv",
                        url=f"https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/{DATA_COMMIT}/csv/datasets/InsectSprays.csv"),
                        key="rownames", treatment_codes=codes, baseline="A",
                        scope="Software comparison of count regressions only. Retain original spray labels on input.")
    return _models(case, data, "count", "treatment", "rownames", ["rownames", "spray"],
                   ["poisson", "negative_binomial"], categorical=True)
