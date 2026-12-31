"""Environment steps must register their declared output without an override."""

from __future__ import annotations

import numpy as np

from operonsi import environments
from src.core.forms import Form


class _Context(dict):
    def __init__(self, **values):
        super().__init__()
        self.step_params = values.get("step_params", {})
        self.task_dir = None
        self.out_dir = None
        self.artifacts = {}
        self.memory = None


def _descriptor():
    return {
        "id": "probe",
        "version": "1.0.0",
        "inputs_arity": 1,
        "outputs": [],
        "output_parameter": "output",
        "parameters_schema": None,
        "dependencies": None,
        "contracts": {"inputs": [], "output": {"mode": "form"}},
        "resources": {"environment": "core"},
    }


def _form():
    return Form(data=np.zeros((2,), dtype=np.float32), dims=["metric"],
                labels={"metric": {"a": 0, "b": 1}}, info={})


def test_declared_output_is_registered_without_an_override(monkeypatch):
    form = _form()
    monkeypatch.setattr(environments, "resolve", lambda name: "python")
    monkeypatch.setattr(environments, "run_step", lambda *a, **k: (form, {"ok": True}, ""))

    step = environments.proxy_step(_descriptor())()
    ctx = _Context(step_params={"dim": "species"})
    step.run(ctx, [object()])

    assert ctx["probe"] is form
    assert step.export(ctx) == {"ok": True}


def test_output_parameter_still_overrides_the_default(monkeypatch):
    form = _form()
    monkeypatch.setattr(environments, "resolve", lambda name: "python")
    monkeypatch.setattr(environments, "run_step", lambda *a, **k: (form, {}, ""))

    step = environments.proxy_step(_descriptor())()
    ctx = _Context(step_params={"output": "renamed"})
    step.run(ctx, [object()])

    assert ctx["renamed"] is form
    assert "probe" not in ctx
