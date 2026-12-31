"""Optional, process-local observations outside docs/protocol/capsule-run.md records."""

from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter_ns


_observer = ContextVar("operonsi_execution_samples", default=None)


@contextmanager
def capture_runs():
    """Collect only interpreter invocations in this execution context, never receipt reads."""
    samples = []
    token = _observer.set(samples)
    try:
        yield samples
    finally:
        _observer.reset(token)


@contextmanager
def execution(capsule, run):
    samples = _observer.get()
    if samples is None:
        yield None
        return
    sample = dict(capsule_id=capsule, run_id=run, assets_ns=0, compute_ns=0, cleanup_ns=0, attempts=[])
    start = sample["started_ns"] = perf_counter_ns()
    try:
        yield sample
    finally:
        sample["interpreter_ns"] = perf_counter_ns() - start
        samples.append(sample)


@contextmanager
def phase(sample, key, step=None):
    if sample is None:
        yield
        return
    start = perf_counter_ns()
    try:
        yield
    finally:
        elapsed = perf_counter_ns() - start
        sample[key] += elapsed
        if step is not None:
            sample["attempts"].append(dict(step=step, elapsed_ns=elapsed))
