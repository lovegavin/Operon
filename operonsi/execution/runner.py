"""File preparation for historical invocations. See docs/protocol/capsule-run.md."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from operonsi.contracts.base import ContractError
from operonsi.contracts.run_plan import RunPlan
from operonsi.planning.validation import validate_run_plan
from .adapters.native import NativeInvocationAdapter
from .invocation import InvocationContext


@dataclass(frozen=True)
class RunReceipt:
    run_id: str
    unit_id: str
    attempt_id: str
    status: str
    exit_code: int | None
    output_dir: str
    output_manifest: str | None
    receipt_path: str
    log_path: str
    error: str | None = None
    fence: int = 0
    job_id: str | None = None
    tree_exited: bool = False
    resources_released: bool = False

    def to_json(self):
        return self.__dict__.copy()


def safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,159}', value):
        raise ContractError('Run/attempt identifier must be a safe nonempty name', code='invalid_run_id')
    return value


class InvocationRunner:
    def __init__(self, root, *, application=None):
        self.root = Path(root).resolve()
        self.application = application

    def _unit(self, plan, unit_id=None):
        plan = RunPlan.model_validate(plan.model_dump(mode='json') if isinstance(plan, RunPlan) else plan)
        validate_run_plan(plan)
        if len(plan.units) != 1 or (unit_id is not None and plan.units[0].unit_id != unit_id):
            raise ContractError('K02 supports one native chain unit', code='unsupported_boundary')
        unit = plan.units[0]
        if unit.invocation.kind != 'native' or unit.placement.executor != 'local':
            raise ContractError('This adapter supports local native units only', code='unsupported_boundary')
        return plan, unit

    def prepare(self, plan, *, run_id, attempt_id='attempt-1', unit_id=None, fence=1, inputs=None):
        """File-only preparation for adapter verification; never grants resources."""
        plan, unit = self._unit(plan, unit_id)
        safe_id(run_id); safe_id(attempt_id); safe_id(unit.unit_id)
        if inputs:
            raise ContractError('Recompile changed input bindings before execution', code='recompile_required')
        attempt_root = self.root / 'runs' / run_id / 'nodes' / unit.unit_id / 'attempts' / attempt_id
        attempt_root.mkdir(parents=True, exist_ok=True)
        context = InvocationContext(attempt_root=attempt_root, run_id=run_id,
            attempt_id=attempt_id, unit_id=unit.unit_id, fence=fence,
            payload=unit.model_dump(mode='json')['payload'],
            memory_bytes=unit.resource_request.managed_budget_bytes,
            threads=unit.resource_request.cpu_threads)
        return unit, NativeInvocationAdapter().prepare(unit.invocation, context)

    def execute(self, plan, *, run_id=None, unit_id=None, inputs=None,
                timeout=1800.0, poll_seconds=0.1, stop_timeout=30.0):
        raise ContractError("Only a verified capsule can run. Use analysis.build and analysis.run.",
                            code="capsule_required")
