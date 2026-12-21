"""Regression tests for the Python slot's legacy zero-input Step bridge."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SLOT_MAIN = ROOT / "slots" / "python" / "payload" / "slot_main.py"


def _slot_module():
    spec = importlib.util.spec_from_file_location("operon_slot_main_legacy_test", SLOT_MAIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _LegacyStep:
    def run(self, ctx, inputs):
        from src.task.context import Context

        assert isinstance(ctx, Context)
        assert inputs == []
        ctx.forms[self.name] = "synthetic-form"

    def export(self, ctx):
        return {"value": ctx.step_params["scale"], "name": self.name}


def test_callable_path_is_unchanged():
    slot_main = _slot_module()
    assert slot_main._call(lambda context, params: {"sum": sum(params.values())}, {}, {"a": 2, "b": 3}) == {"sum": 5}


def test_legacy_step_is_run_through_real_runtime_context(tmp_path):
    slot_main = _slot_module()
    context = {"env": {"tmp": str(tmp_path)}, "prior_outputs": {}}
    result = slot_main._call(_LegacyStep, context, {"scale": 7}, "fixture.legacy_step")
    assert result == {
        "outputs": {"value": 7, "name": "fixture.legacy_step"},
        "artifacts": [],
        "console": "",
    }
    # Reaching export proves run() accepted the runtime Context and assigned
    # through Context.forms / Context.__setitem__; the summary is top-level.


def test_legacy_step_refuses_nonempty_prior_outputs():
    slot_main = _slot_module()
    context = {"env": {"tmp": "/tmp"}, "prior_outputs": {"prior": {"value": 1}}}
    with pytest.raises(ValueError, match="prior outputs"):
        slot_main._call(_LegacyStep, context, {}, "fixture.legacy_step")


def test_legacy_step_requires_temporary_directory():
    slot_main = _slot_module()
    with pytest.raises(RuntimeError, match="temporary directory"):
        slot_main._call(_LegacyStep, {"prior_outputs": {}}, {}, "fixture.legacy_step")
