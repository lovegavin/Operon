"""Regression: capsule runs compile through the execution preparation boundary."""

import json
from pathlib import Path
from types import SimpleNamespace

from operon.capsule.runner import application_runner


class _Receipt:
    status = "succeeded"
    job_id = "job_1"

    def to_json(self):
        return {"status": self.status, "job_id": self.job_id}


class _Application:
    def __init__(self):
        self.calls = []

    def compile_plan(self, graph, values=None, *, require_files=False):
        self.calls.append({"values": values, "require_files": require_files})
        return SimpleNamespace(plan_id="plan-1")

    def run_plan(self, plan, *, run_id=None, **kwargs):
        return _Receipt()


def test_application_runner_compiles_without_explicit_values(tmp_path: Path):
    plan_root = tmp_path / "plan"
    plan_root.mkdir()
    (plan_root / "graph.json").write_text(json.dumps({"graph": {"nodes": [], "edges": []}}), encoding="utf-8")
    application = _Application()
    runner = application_runner(application)
    result = runner({"plan_root": str(plan_root), "run_dir": str(tmp_path / "run"), "run_id": "run-1"})

    assert application.calls == [{"values": None, "require_files": True}]
    assert result["status"] == "completed"
    assert result["plan_id"] == "plan-1"
