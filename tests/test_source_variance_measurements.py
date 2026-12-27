"""Source-only checks against SciPy for docs/protocol/operator.md."""

from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pytest

from src.core import StepError
from test_seed_observation_statistics import _Context
from test_source_file_measurements import _sha, _source
from test_source_partition_measurements import _matrix, _snapshot
from test_statistics_observation_evidence import ARMS, FEATURES, fixture


NAMES = {"levene_test": "Levene", "brown_forsythe": "Brown-Forsythe", "fligner_killeen": "Fligner-Killeen"}
ATOL = 1e-6


def _forms(case):
    table = fixture("levene")
    ids = table["info"]["row_id"]
    values = table["data"]
    arms = table["info"]["arm"]
    order = list(range(len(ids)))
    if case != "ordered":
        order = order[::2] + order[1::2]
    if case == "subset":
        order = order[:-3]
    if case == "missing":
        for i, arm in enumerate(arms):
            if arm == ARMS[0]:
                values[i][0] = np.nan
        values[3][1] = np.nan
        values[19][2] = np.nan
    rows = [ids[i] for i in order]
    groups = [ARMS.index(arms[i]) for i in order]
    if case == "subset":
        rows.append("outside")
        groups.append(4)
    data = _matrix(values, ids, "feature", FEATURES, case in ("transposed", "missing"))
    meta = _matrix([[k] for k in groups], rows, "column", ["arm"], case in ("transposed", "subset"))
    return [data, meta], table, dict(zip(rows, groups, strict=True))


def _reference(name, table, lookup, center):
    import scipy
    from scipy import stats

    method = stats.fligner if name == "fligner_killeen" else stats.levene
    ids = table["info"]["row_id"]
    keep = [i for i, label in enumerate(ids) if label in lookup]
    selected = sorted({lookup[ids[i]] for i in keep})
    assert selected == [0, 1, 2]
    result = {}
    for j, label in enumerate(FEATURES):
        groups = [[table["data"][i][j] for i in keep
                   if lookup[ids[i]] == k and np.isfinite(table["data"][i][j])] for k in selected]
        if min(map(len, groups)) < 2:
            continue
        direct = method(*groups, center=center)
        n = sum(map(len, groups))
        df = [2] if name == "fligner_killeen" else [2, n - 3]
        result[label] = [float(direct.statistic), float(direct.pvalue), *df, 3, n]
    reference = dict(implementation="scipy.stats." + method.__name__, version=scipy.__version__, center=center)
    return result, reference, [ids[i] for i in keep]


def _record(record_property, proof, **values):
    import scipy

    evidence = dict(proof, test_sha256=_sha(Path(__file__)), versions={
        "numpy": np.__version__, "scipy": scipy.__version__},
        limitations="Three independent groups, synthetic input from the Levene graph fixture.", **values)
    record_property("source_variance", json.dumps(evidence, sort_keys=True, allow_nan=False))


@pytest.mark.parametrize("case", ["ordered", "transposed", "subset", "missing"])
@pytest.mark.parametrize("name", NAMES)
def test_group_spread_by_sample_identifier(name, case, record_property):
    forms, table, lookup = _forms(case)
    step, proof = _source(name)
    params = dict(group_label="arm", output="statistics")
    center = "median"
    if name == "levene_test":
        center = params["center"] = "median" if case in ("transposed", "missing") else "mean"
    before = list(map(_snapshot, forms))
    expected, reference, ids = _reference(name, table, lookup, center)
    ctx = _Context(**params)
    step.run(ctx, forms)
    assert list(ctx) == ["statistics"] and before == list(map(_snapshot, forms))
    actual = _snapshot(ctx["statistics"])
    log = step.export(ctx)
    df = ["df"] if name == "fligner_killeen" else ["df1", "df2"]
    fields = ["statistic", "p", *df, "n_groups", "n"]
    assert list(expected) == (FEATURES[1:] if case == "missing" else FEATURES)
    assert actual["dims"] == ["feature", "statistic"]
    assert actual["labels"] == {"feature": {k: i for i, k in enumerate(expected)},
                                "statistic": {k: i for i, k in enumerate(fields)}}
    assert actual["axis_info"] == {} and actual["dtype"] == "float32"
    meta = dict(test=NAMES[name], center=center, n_features=len(expected), n_groups=3)
    assert actual["info"] == dict(meta, missing_code=None)
    del meta["center" if name == "fligner_killeen" else "test"]
    assert log == meta
    errors = np.abs(np.asarray(actual["data"]) - np.asarray(list(expected.values())))
    assert np.isfinite(errors).all() and errors.max() <= ATOL and not errors[:, 2:].any()
    _record(record_property, proof, case=case, parameters=params, inputs=before, aligned_ids=ids,
            expected=expected, reference=reference, output=actual, log=log, absolute_error=errors.tolist(),
            deviation=float(errors.max()), tolerance=ATOL, conclusion="matched")


@pytest.mark.parametrize("name", NAMES)
def test_invalid_groups_have_no_results(name, record_property):
    forms, _, _ = _forms("ordered")
    _, proof = _source(name)
    failures = {}
    for issue, reason in (("single", "need at least two groups"), ("small", "fewer than two"),
                          ("absent", "not found"), ("unaligned", "shared samples"), ("empty", "finite values")):
        data, meta = deepcopy(forms)
        params = dict(group_label="absent" if issue == "absent" else "arm", output="statistics")
        if issue in ("single", "small"):
            meta.data[:, 0] = 1
            meta.data[0, 0] = 0 if issue == "small" else 1
        if issue == "unaligned":
            meta.labels["sample"] = {"other-" + k: i for k, i in meta.labels["sample"].items()}
        if issue == "empty":
            data.data[meta.data[:, 0] == 0, :] = np.nan
        before = [_snapshot(data), _snapshot(meta)]
        ctx = _Context(**params)
        step, _ = _source(name)
        with pytest.raises(StepError, match=reason) as exc:
            step.run(ctx, [data, meta])
        assert not ctx and before == [_snapshot(data), _snapshot(meta)]
        failures[issue] = dict(inputs=before, parameters=params, reason=str(exc))
    _record(record_property, proof, case="invalid", rejected=failures, conclusion="rejected")
