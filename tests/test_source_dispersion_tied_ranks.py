"""Separate reference outcomes for Mood's scale statistic. See docs/protocol/operator.md."""

import json
import os
from pathlib import Path

import numpy as np
import pytest
from scipy import stats

from test_seed_observation_statistics import _Context
from test_source_classical_tables import _mood_randomization, _r_mood
from test_source_file_measurements import _sha
from test_source_geometry_measurements import _data
from test_source_partition_measurements import _matrix, _snapshot
from test_source_scale_measurements import _proof


TOL = dict(atol=2e-13, rtol=7e-8)


def _pair(case):
    if case in ("historical", "untied"):
        a = np.arange(1., 7.)
        b = 2*a + (.25 if case == "untied" else 0.)
        path = Path(__file__).with_name("test_extension44.py")
        source = dict(control="test_mood_scale_matches_r", control_sha256=_sha(path),
                      added_to_second_sample=.25 if case == "untied" else 0.)
        return (a, b), [f"row-{n}" for n in range(12)], source
    table, g, _, source = _data(case.startswith("palmer"))
    feature = table.columns[1]
    pairs = [(key, values.dropna()) for key, values in table[feature].groupby(g, sort=True)][:2]
    groups = [s.iloc[:6] if case.endswith("_six") else s for key, s in pairs]
    source.update(feature=feature, groups=[key for key, s in pairs], grouping=g.name,
                  selection="first six observed in file order" if case.endswith("_six") else "all observed")
    return tuple(s.to_numpy() for s in groups), [k for s in groups for k in s.index], source


@pytest.mark.parametrize("case", ["historical", "untied", "iris_six", "iris", "palmer_six", "palmer"])
def test_mood_scale_variance_references(case, record_property):
    if not os.environ.get("OPERONSI_CLASSICAL_R"):
        pytest.skip("Requires R stats for the second independent comparison")
    samples, ids, source = _pair(case)
    sizes = list(map(len, samples))
    params = dict(group_label="arm", group_a="0", group_b="1", alternative="two-sided", output="test")
    values = np.concatenate(samples)
    arms = np.repeat([0, 1], sizes)
    forms = [_matrix(values[:, None], ids, "feature", ["measure"], True),
             _matrix(arms[::-1, None], ids[::-1], "field", ["arm"], False)]
    step, _, _, _, proof = _proof("mood_scale", case, (forms, params, samples))
    ref = stats.mood(*samples, alternative=params["alternative"])
    reference, target = _r_mood(samples, params)
    proof.update(test_sha256=_sha(Path(__file__)), provenance=source if "sha256" in source else None,
                 control=source if "sha256" not in source else None,
                 reference_samples=[s.tolist() for s in samples], tolerance=TOL,
                 metric="per-cell absolute plus relative; exact labels, metadata, sample sizes and tie flag",
                 driver_hashes={k: _sha(Path(__file__).with_name(k)) for k in
                                ("test_source_classical_tables.py", "test_source_scale_measurements.py")},
                 limitations="Historical source only. Exhaustive allocation moments for 6+6 observations only. "
                             "Tail probabilities are normal approximations, not exact permutation p-values.")
    if sizes == [6, 6]:
        control = _mood_randomization(*samples, params["alternative"])
        assert control["assignments"] == 924
        np.testing.assert_allclose(ref, [control["z"], control["normal_tail"]], rtol=1e-12, atol=1e-14)
        proof["enumeration"] = control
    ctx = _Context(**params)
    step.run(ctx, forms)
    assert list(ctx) == ["test"] and [_snapshot(f) for f in forms] == proof["inputs"]
    actual = _snapshot(ctx["test"])
    log = step.export(ctx)
    summary = dict(test="Mood scale", alternative="two-sided", n_features=1)
    assert actual["dims"] == ["feature", "statistic"] and actual["axis_info"] == {}
    assert actual["labels"] == dict(feature={"measure": 0}, statistic=dict(z=0, p=1, n_a=2, n_b=3, ties=4))
    assert actual["info"] == dict(summary, missing_code=None) and actual["dtype"] == "float32"
    assert log == summary and ctx.step_params == proof["parameters"]
    ties = int(len(set(values)) < len(values))
    row, = actual["data"]
    assert row[2:] == [*sizes, ties]
    proof.update(observed=actual, observed_log=log, reference_log=summary)
    for key, method, expected in (("scipy", "scipy.stats.mood", list(ref)), ("r", reference, target)):
        expected = [*expected, *sizes, ties]
        delta = np.abs(np.subtract(row, expected))
        matched = np.allclose(row, expected, **TOL)
        item = dict(proof, reference=method, expected=expected, errors=delta.tolist(),
                    deviation=float(delta.max()), conclusion="matched" if matched else "discrepancy",
                    issue=None if matched else "Tied-rank standardized statistic or normal tail differs")
        record_property("source_scale_"+key, json.dumps(item, sort_keys=True, allow_nan=False))
        if not matched:
            # A recorded discrepancy is not evidence of agreement with the other implementation.
            assert key == "r" and ties and not np.allclose(ref, target, **TOL)
