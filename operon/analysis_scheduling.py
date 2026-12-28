"""Batch placement before submission. Admission stays with each docs/protocol/capsule-run.md root."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math
from statistics import median

from .analysis import _CAPSULE, _REQUEST, _RUN, _id
from .root_state import read_data_root_id


@dataclass(frozen=True)
class RootSnapshot:
    root_id: str
    cpus: int
    busy: float
    memory_bytes: int
    available_bytes: int
    ready: tuple[str, ...]

    def __post_init__(self):
        if not isinstance(self.root_id, str) or not self.root_id.strip():
            raise ValueError("Missing execution root")
        if (type(self.cpus) is not int or not 1 <= self.cpus < 2**31
                or type(self.busy) not in (int, float) or not 0 <= self.busy <= 1
                or type(self.memory_bytes) is not int or type(self.available_bytes) is not int
                or not 0 <= self.available_bytes <= self.memory_bytes or not 0 < self.memory_bytes < 2**64):
            raise ValueError("Invalid root resources")
        if not isinstance(self.ready, (list, tuple)):
            raise ValueError("Expected the verified capsule identities")
        object.__setattr__(self, "ready", tuple(self.ready))
        for capsule in self.ready:
            _id(_CAPSULE, capsule)

    @property
    def idle_cpus(self):
        return self.cpus * (1 - self.busy)


def observe_root(workspace, capsules):
    """Only inspect pre-existing plans and verified files. Never acquire assets or start work."""
    import psutil

    identity = read_data_root_id(workspace.data, root=workspace.root)
    if not identity:
        raise ValueError("Initialize the execution root before scheduling")
    ready = []
    for capsule in dict.fromkeys(capsules):
        files = workspace.assets(capsule)["files"]
        if files and all(item["verified"] is True for item in files):
            ready.append(capsule)
    busy = psutil.cpu_percent(interval=0.2) / 100
    memory = psutil.virtual_memory()
    return RootSnapshot(identity, psutil.cpu_count(), busy, memory.total, memory.available, tuple(ready))


@dataclass(frozen=True)
class ServiceTime:
    root_id: str
    capsule_id: str
    run_id: str
    elapsed_ns: int

    @classmethod
    def from_run(cls, root_id, record, sample):
        """Use a verified, successful run of the same frozen input without audit or prefix reuse."""
        if (record["status"] != "succeeded" or record.get("retain_forms") or "resume_from" in record
                or record.get("reused_steps") or any(s["status"] != "succeeded" for s in record["steps"])
                or sample["run_id"] != record["run_id"] or sample["capsule_id"] != record["capsule_id"]
                or [a["step"] for a in sample["attempts"]] != [s["id"] for s in record["steps"]]):
            raise ValueError("Timing does not describe a complete run")
        return cls(root_id, record["capsule_id"], record["run_id"], sample["interpreter_ns"])


def assign_batch(requests, roots, *, policy, history=()):
    """Plan a FIFO batch for one serial queue per preselected root. No transport or submission."""
    if policy not in ("capacity", "adaptive"):
        raise ValueError("Unknown scheduling policy")
    roots = tuple(roots)
    if not roots or len({root.root_id for root in roots}) != len(roots):
        raise ValueError("Select distinct execution roots")
    measured = defaultdict(list)
    runs = set()
    for row in history:
        _id(_CAPSULE, row.capsule_id)
        _id(_RUN, row.run_id)
        if row.run_id in runs or type(row.elapsed_ns) is not int or not 0 < row.elapsed_ns < 2**63:
            raise ValueError("Invalid or duplicate service time")
        runs.add(row.run_id)
        measured[row.root_id, row.capsule_id].append(row.elapsed_ns)

    # A single observation cannot establish a speed advantage. For unseen work use
    # the typical duration of the batch and divide capacity in proportion to idle CPUs.
    expected = {key: median(values) for key, values in measured.items() if len(values) >= 2}
    estimates = defaultdict(list)
    for (root_id, capsule), duration in expected.items():
        if any(r.root_id == root_id and capsule in r.ready for r in roots):
            estimates[capsule].append(duration)
    typical = median([median(v) for v in estimates.values()]) if estimates else 1
    planned = defaultdict(float)
    seen = set()
    result = []
    for request, capsule in requests:
        _id(_REQUEST, request)
        _id(_CAPSULE, capsule)
        if request in seen:
            raise ValueError("Duplicate batch request")
        seen.add(request)
        eligible = [r for r in roots if capsule in r.ready and r.idle_cpus > 0 and r.available_bytes]
        if not eligible:
            raise ValueError("No available root with verified assets for " + capsule)
        mean_idle = sum(r.idle_cpus for r in eligible) / len(eligible)
        candidates = []
        for root in eligible:
            key = root.root_id, capsule
            if policy == "capacity":
                cost = 1 / root.idle_cpus
            else:
                # Compare projected completion including queued work. The load and
                # memory penalties each range from 1 to 2, even close to saturation.
                cost = expected.get(key)
                if cost is None:
                    base = median(estimates[capsule]) if estimates[capsule] else typical
                    cost = base * mean_idle / root.idle_cpus
                cost *= (1 + root.busy) * (2 - root.available_bytes / root.memory_bytes)
            finish = planned[root.root_id] + cost
            if not math.isfinite(finish):
                raise ValueError("Invalid predicted workload")
            candidates.append((finish, root.root_id))
        finish, selected = min(candidates)
        planned[selected] = finish
        result.append(dict(request_id=request, capsule_id=capsule, root_id=selected))
    return result
