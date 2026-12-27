"""Check four original numerical entry points separately from docs/protocol/operator.md releases."""

from hashlib import sha256
import inspect
import json
from pathlib import Path

import pytest

from scripts.build_official_library import SEED
from test_seed_observation_statistics import _Context, _form
from test_statistics_validation_evidence import IDS, METHODS, VALUES, reference


def _method(name):
    from src.task.step.steps import bh_adjust, bonferroni, by_adjust, holm_adjust

    return {"bh_adjust": bh_adjust.BhAdjustStep, "bonferroni": bonferroni.BonferroniStep,
            "by_adjust": by_adjust.ByAdjustStep, "holm_adjust": holm_adjust.HolmAdjustStep}[name]


@pytest.mark.parametrize("name", sorted(METHODS))
@pytest.mark.parametrize("transposed", [False, True])
def test_historical_adjustment_values_and_labels(name, transposed, record_property):
    np = pytest.importorskip("numpy")
    pytest.importorskip("statsmodels")
    cls = _method(name)
    module = Path(inspect.getfile(cls)).resolve()
    directory = SEED / "src/task/step/steps"
    assert module == directory / (name + ".py")
    index, = [row for row in json.loads((SEED / "operator_index.json").read_bytes()) if row["id"] == name]
    assert index["entry_point"] == cls.__module__ + ":" + cls.__name__
    assert cls.definition["id"] == name and cls.definition["version"] == index["version"]
    paths = [module, directory / cls.parameters_file]
    if name in ("holm_adjust", "by_adjust"):
        assert Path(inspect.getfile(inspect.getmodule(cls).adjust)).resolve() == directory / "_p_adjust_common.py"
        paths.append(directory / "_p_adjust_common.py")
    pins = {p.relative_to(SEED).as_posix(): sha256(p.read_bytes()).hexdigest() for p in paths}
    column = "statistic" if name == "bonferroni" else "pvalue"
    positions = {column: ["pvalue"], "feature": IDS} if transposed else {"feature": IDS, column: ["pvalue"]}
    values = [VALUES] if transposed else [[v] for v in VALUES]
    source = _form(values, **positions)
    original = source.data.copy()
    config = _Context(output="out")
    ref, method, expected = reference(name, VALUES)
    step = cls()
    step.run(config, [source])
    data = config["out"]
    assert data.dims == ["feature", "statistic"] and data.labels["statistic"] == {"qvalue": 0}
    assert data.labels["feature"] == {key: i for i, key in enumerate(IDS)}
    assert data.data.dtype == np.float32 and data.data.shape == (len(VALUES), 1)
    assert np.array_equal(original, source.data)
    actual = data.data[:, 0].tolist()
    maximum = max(abs(v - w) for v, w in zip(expected, actual, strict=True))
    assert maximum <= 2 ** -25 and np.array_equal(np.array(expected, dtype=np.float32), data.data[:, 0])
    summary = step.export(config)
    assert summary["n_tests"] == len(VALUES)
    if "n_significant_0_05" in summary:
        assert summary["n_significant_0_05"] == sum(v < 0.05 for v in expected)
    assert all(sha256((SEED / path).read_bytes()).hexdigest() == digest for path, digest in pins.items())
    report = dict(acceptance=False, protocol_identity=None, historical_entry=index["entry_point"], pins=pins,
                  parameters=config.step_params, reference=ref, method=method, dimensions=list(positions),
                  labels=positions, values=values, expected=expected, observed=actual, summary=summary,
                  tolerance=2 ** -25, max_abs=maximum, exact_after_binary32=True, numpy=np.__version__,
                  scope="One complete family. Check both axis orders separately. No capsule or release evidence.")
    record_property("historical_adjustment", json.dumps(report, allow_nan=False))
