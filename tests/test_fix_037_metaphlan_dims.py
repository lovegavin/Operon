"""FIX-037: metaphlan_profile_merge hardcoded the ``taxon``/``sample`` dims.

The step declared ``taxon_dim``/``sample_dim`` parameters and its contract said
the two input forms use them, but ``run()`` read ``labels["taxon"]`` and
``labels["sample"]`` directly and ``matrix_form`` always produced a
``["taxon", "sample"]`` output.  With non-default dims the labels were silently
empty, so every taxon collapsed into "<no label>" rows.
"""
from __future__ import annotations

import numpy as np

from src.core import Form
from src.task.step.steps.metaphlan_profile_merge import MetaphlanProfileMergeStep


class Ctx(dict):
    def __init__(self, params=None):
        super().__init__()
        self.step_params = params or {}


TAXON = "species"
SAMPLE = "run"


def _profile(taxa, samples, values):
    return Form(
        data=np.asarray(values, dtype=float),
        dims=[TAXON, SAMPLE],
        labels={
            TAXON: {name: i for i, name in enumerate(taxa)},
            SAMPLE: {name: i for i, name in enumerate(samples)},
        },
        info={},
    )


A = _profile(["s__A", "s__B"], ["run1"], [[1.0], [2.0]])
B = _profile(["s__A", "s__B"], ["run1"], [[3.0], [4.0]])


def _merge(left, right, mode):
    ctx = Ctx({
        "output": "out",
        "duplicate": mode,
        "taxon_dim": TAXON,
        "sample_dim": SAMPLE,
    })
    MetaphlanProfileMergeStep().run(ctx, [left, right])
    return ctx["out"]


def test_output_uses_configured_dims():
    out = _merge(A, B, "sum")
    assert out.dims == [TAXON, SAMPLE]
    assert list(out.labels[TAXON].keys()) == ["s__A", "s__B"]
    assert list(out.labels[SAMPLE].keys()) == ["run1"]
    assert np.asarray(out.data).shape == (2, 1)


def test_non_default_dims_merge_values():
    out = _merge(A, B, "sum")
    rows = {name: np.asarray(out.data)[i] for name, i in out.labels[TAXON].items()}
    assert rows["s__A"][0] == 4.0
    assert rows["s__B"][0] == 6.0
    assert out.info["taxon_dim"] == TAXON
    assert out.info["sample_dim"] == SAMPLE
    assert out.info["n_shared_columns"] == 1


def test_default_dims_still_work():
    ctx = Ctx({"output": "out", "duplicate": "sum"})
    left = Form(data=np.asarray([[1.0], [2.0]]), dims=["taxon", "sample"],
                labels={"taxon": {"s__A": 0, "s__B": 1}, "sample": {"s1": 0}}, info={})
    right = Form(data=np.asarray([[3.0], [4.0]]), dims=["taxon", "sample"],
                 labels={"taxon": {"s__A": 0, "s__B": 1}, "sample": {"s1": 0}}, info={})
    MetaphlanProfileMergeStep().run(ctx, [left, right])
    assert ctx["out"].dims == ["taxon", "sample"]
    assert np.asarray(ctx["out"].data).ravel().tolist() == [4.0, 6.0]
