"""Public table comparisons of source classes, separate from docs/protocol/operator.md deliveries."""

from copy import deepcopy
import csv
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations
import json
import os
from pathlib import Path

import numpy as np
import pytest

from field_observations import BASE, ID, MASS, observations
from public_table_pins import DATA_COMMIT, FILES
from test_seed_observation_statistics import _Context
from test_source_count_table_measurements import TABLES, _compare_counts, _fixture as counts
from test_source_file_measurements import _sha, _source
from test_source_group_contrasts import METHODS, PERM, REFERENCE, TOL, _compare, _reference
from test_source_normality_measurements import NAMES, _compare_normality, _fixture as normality
from test_source_partition_measurements import _matrix, _snapshot
from test_source_scale_measurements import NAMES as SCALE, _compare_scale, _fixture as scale


def _source_data(name):
    _, frame, _, _, details = observations(name)
    return frame, dict(details["source"], driver_sha256=_sha(Path(__file__)), key=details["key"])


@pytest.mark.parametrize("name", TABLES)
def test_public_count_tables(name, record_property):
    frame, provenance = _source_data("penguins")
    ids, fields = ["Adelie", "Gentoo"], ["FEMALE", "MALE"]
    species = frame.Species.str.split().str[0]
    cells = [[int(((species == s) & (frame.Sex == k)).sum()) for k in fields] for s in ids]
    provenance.update(selection="Adelie and Gentoo by recorded sex. Omit unknown sex.",
                      included=frame.loc[species.isin(ids) & frame.Sex.isin(fields), ID].tolist())
    assert sum(map(sum, cells)) == len(provenance["included"]) == 265
    form = _matrix(cells, ids, "feature", fields, False)
    params = counts(name, "ordered")[1]
    _compare_counts(name, "penguins", (form, params, np.array(cells, float), ids, fields), record_property, provenance)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("tail", ["less", "greater"])
def test_public_distribution_statistics(name, tail, record_property):
    spec = json.loads((BASE / "expected.json").read_bytes())["iris"]
    path = BASE / spec["file"]
    assert _sha(path) == spec["sha256"]
    with path.open(encoding="ascii", newline="") as stream:
        data = [row for row in csv.reader(stream) if row]
    index = 0 if tail == "less" else 2
    field = spec["fields"][index]
    values = [float(row[index]) for row in data]
    ids = [f"iris-{i}" for i in range(len(data))]
    assert len(ids) == 150
    form = _matrix([[v] for v in values], ids, "feature", [field], tail == "greater")
    params = normality(name, "ordered")[1]
    params["value_label"] = field
    if "alternative" in params:
        params["alternative"] = ({"less": "negative", "greater": "positive"}[tail]
                                 if name == "agostino_skewness" else tail)
    provenance = dict(source="UCI Iris, Bezdek", doi=spec["doi"], sha256=spec["sha256"], field=field,
                      units=spec["units"], rows=len(ids), driver_sha256=_sha(Path(__file__)))
    _compare_normality(name, "iris_" + field, (form, params, values), record_property, provenance)


@pytest.mark.parametrize("name", SCALE)
def test_public_two_group_statistics(name, record_property):
    frame, provenance = _source_data("penguins")
    subset = frame.loc[frame.Sex.isin(["FEMALE", "MALE"]) & frame[MASS].notna()].copy()
    ids, values = subset[ID].tolist(), subset[MASS].to_numpy() / 1000
    groups = (subset.Sex == "MALE").to_numpy(dtype=int)
    samples = [values[groups == g] for g in (0, 1)]
    assert len(ids) == 333 and min(map(len, samples)) > 55
    params = scale(name, "ties")[1]
    if name == "mood_median_test":
        forms = [_matrix(np.column_stack([values, groups]), ids, "feature", ["measure", "arm"], True)]
    else:
        forms = [_matrix(values[:, None], ids, "feature", ["measure"], False),
                 _matrix(groups[::-1, None], ids[::-1], "column", ["arm"], True)]
    provenance.update(selection="All species pooled, known sex and measured body mass in kg",
                      group_codes=["FEMALE", "MALE"], field=MASS, included=ids)
    _compare_scale(name, "penguins", record_property, (forms, params, samples), provenance)


@pytest.mark.skipif(not os.getenv("OPERONSI_PUBLIC_INPUTS"), reason="Requires pinned PlantGrowth")
@pytest.mark.parametrize("name", METHODS)
def test_public_group_contrasts(name, record_property):
    sp = pytest.importorskip("scikit_posthocs")
    path = Path(os.environ["OPERONSI_PUBLIC_INPUTS"]) / "PlantGrowth.csv"
    size, pin = FILES["PlantGrowth"]
    assert sha256(path.read_bytes()).hexdigest() == pin
    with path.open(encoding="utf8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == size
    groups = ["ctrl", "trt1"] if name == PERM else ["ctrl", "trt1", "trt2"]
    selected = [r for r in rows if r["group"] in groups]
    ids = [r["rownames"] for r in selected]
    data = [float(r["weight"]) for r in selected]
    codes = [groups.index(r["group"]) for r in selected]
    blocks = [[v for v, code in zip(data, codes, strict=True) if code == j] for j in range(len(groups))]
    forms = [_matrix([[x] for x in data], ids, "feature", ["weight"], True),
             _matrix([[x] for x in codes], ids, "field", ["group"], False)]
    before = list(map(_snapshot, forms))
    params = dict(group_label="group", output="result")
    if name == PERM:
        params.update(n_perm=199, random_state=41)
    pairs = list(combinations(range(len(groups)), 2))
    direct = {}
    for method in ("dunn", "conover", "nemenyi", "scheffe", "tamhane", "tukey"):
        options = {"dist": "tukey"} if method == "nemenyi" else {}
        table = getattr(sp, "posthoc_" + method)(blocks, **options)
        assert list(table.index) == list(table) == list(range(1, len(groups) + 1))
        direct[method] = [float(table.iloc[a, b]) for a, b in pairs]
    control = dict(pairs=[list(p) for p in pairs], probabilities=direct)
    expected, details = _reference(name, None, params, ["weight"], [blocks],
                                   dict(control_order=list(range(len(groups)))), controls_by_feature=[control])
    step, proof = _source(name)
    ctx = _Context(**deepcopy(params))
    step.run(ctx, forms)
    assert list(ctx) == ["result"] and before == list(map(_snapshot, forms))
    actual = dict(form=_snapshot(ctx["result"]), log=step.export(ctx))
    errors = _compare(name, expected, actual)
    proof.update(case="PlantGrowth", inputs=before, parameters=params, test_sha256=_sha(Path(__file__)),
                 reference=REFERENCE[name], reference_details=details, control=control,
                 versions={k: version(k) for k in ("scipy", "numpy", "statsmodels", "pandas", "scikit-posthocs")},
                 expected=expected, observed=actual, errors=errors, tolerance=TOL,
                 provenance=dict(source="R datasets PlantGrowth", sha256=pin, commit=DATA_COMMIT,
                                 groups=groups, field="weight", multiplier=1, included=ids),
                 conclusion="pass" if all(e["within"] for e in errors) else "discrepancy",
                 limitations="Computational comparison only. No claim about the treatment effects.")
    record_property("source_groups", json.dumps(proof, sort_keys=True, ensure_ascii=False, allow_nan=False))
    assert proof["conclusion"] == "pass", [e for e in errors if not e["within"]]
