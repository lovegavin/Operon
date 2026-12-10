"""FIX-034/035/036: generations fallback, outlier flag semantics, missing_code info.

FIX-035 — ``esm_embedding_isolation_forest`` summed sklearn ``predict`` labels
(+1 inlier, -1 outlier), so the reported outlier count was wrong (T68: 9 instead
of 1 for an 11x320 embedding) and the ``outlier`` column exposed -1/1.

FIX-036 — ``esm_embedding`` did not publish ``missing_code`` in its output info,
although the linear/MLP probes declare that field as a required input.

FIX-034 — ``effective_population_size`` declared a ``generations`` parameter but
only ever read the ``generations`` data column, so single-generation tables could
not be analysed.
"""
from __future__ import annotations

import numpy as np
import pytest

import src.task.step.steps.esm_embedding as esm_embedding_module
from src.core import Form
from src.task.step.steps.effective_population_size import EffectivePopulationSizeStep
from src.task.step.steps.esm_embedding import EsmEmbeddingStep
from src.task.step.steps.esm_embedding_isolation_forest import (
    EsmEmbeddingIsolationForestStep,
)


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


def _table(rows, cols, values, labels_rows, labels_cols):
    return Form(
        data=np.asarray(values, dtype=float),
        dims=[rows, cols],
        labels={rows: labels_rows, cols: labels_cols},
        info={"missing_code": np.nan},
    )


# ---------------------------------------------------------------- FIX-035


def test_outlier_flag_is_one_for_outliers_and_count_matches():
    rng = np.random.default_rng(0)
    cluster = rng.normal(size=(30, 8))
    values = np.vstack([cluster, np.full((1, 8), 25.0)])  # one planted outlier
    form = Form(
        data=values,
        dims=["sample", "embedding"],
        labels={
            "sample": {f"s{i}": i for i in range(len(values))},
            "embedding": {str(j): j for j in range(8)},
        },
        info={"missing_code": np.nan},
    )
    ctx = Ctx(
        {
            "sample_dim": "sample",
            "feature_dim": "embedding",
            "n_estimators": 200,
            "contamination": 0.05,
            "random_state": 0,
            "output": "novelty",
        }
    )
    step = EsmEmbeddingIsolationForestStep()
    step.run(ctx, [form])
    out = ctx["novelty"]
    flags = np.asarray(out.data[:, 1], dtype=float)
    assert set(np.unique(flags)) <= {0.0, 1.0}, flags
    assert flags[-1] == 1.0, "planted far point must be flagged as outlier"
    expected = int((flags == 1.0).sum())
    assert out.info["n_outliers"] == expected, (out.info, flags)
    assert 1 <= expected <= 3, expected
    assert out.info["outlier_semantics"] == "1=outlier, 0=inlier"
    exported = step.export(ctx)
    assert exported["n_outliers"] == expected


# ---------------------------------------------------------------- FIX-036


def test_esm_embedding_publishes_missing_code(monkeypatch):
    class FakeTorch:
        float32 = "float32"

    monkeypatch.setattr(esm_embedding_module, "decode_sequences", lambda form, *a: ["MKV"])
    monkeypatch.setattr(
        esm_embedding_module, "load_esm", lambda *a, **k: (object(), object(), FakeTorch, "cpu")
    )
    monkeypatch.setattr(
        esm_embedding_module,
        "sequence_embeddings",
        lambda *a, **k: np.zeros((1, 4), dtype=np.float32),
    )
    form = _table(
        "sequence", "position", [[0.0]], {"seq1": 0}, {"p1": 0}
    )
    ctx = Ctx({"sequence_dim": "sequence", "position_dim": "position", "output": "emb"})
    EsmEmbeddingStep().run(ctx, [form])
    out = ctx["emb"]
    assert "missing_code" in out.info
    assert np.isnan(out.info["missing_code"])
    assert out.data.shape == (1, 4)


# ---------------------------------------------------------------- FIX-034


def test_generations_parameter_used_when_column_absent():
    form = _table(
        "variant", "field", [[0.1, 0.3], [0.2, 0.5]], {"v1": 0, "v2": 1}, {"p0": 0, "p1": 1}
    )
    ctx = Ctx({"output": "out", "generations": 4.0})
    EffectivePopulationSizeStep().run(ctx, [form])
    out = ctx["out"]
    assert out.info["generations_source"] == "parameter"
    gens = np.asarray(out.data[:, 2], dtype=float)
    assert np.allclose(gens, 4.0)
    fc = np.asarray(out.data[:, 0], dtype=float)
    ne = np.asarray(out.data[:, 1], dtype=float)
    assert np.allclose(ne, 4.0 / (2.0 * fc))


def test_generations_column_wins_over_parameter():
    form = _table(
        "variant",
        "field",
        [[0.1, 0.3, 10.0], [0.2, 0.5, 20.0]],
        {"v1": 0, "v2": 1},
        {"p0": 0, "p1": 1, "generations": 2},
    )
    ctx = Ctx({"output": "out", "generations": 1.0})
    EffectivePopulationSizeStep().run(ctx, [form])
    out = ctx["out"]
    assert out.info["generations_source"] == "column"
    assert np.allclose(np.asarray(out.data[:, 2], dtype=float), [10.0, 20.0])
