"""Pool linking between connected trees (design 2.5, D20).

A pool belongs to one fixed root and is lazy: it downloads/admits exactly the
components a task needs. Connected trees may operate a peer's pool (prepare/
status) so a proxy with missing bytes still executes; the pool itself never
executes tasks.
"""

from __future__ import annotations

import json
import os
import time
import uuid


class PoolLinkError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def pool_root(fixed_root) -> str:
    return os.path.join(str(fixed_root), "pool")


def _state_path(fixed_root, task_id: str) -> str:
    return os.path.join(pool_root(fixed_root), "state", task_id + ".json")


def prepare(fixed_root, components: dict[str, int], *, owner_tree: str = "",
            task_id: str | None = None) -> dict:
    """Ask a peer's pool to make exactly ``components`` ready; returns the task."""
    components = {str(key): int(value) for key, value in (components or {}).items() if int(value) > 0}
    if not components:
        raise PoolLinkError("pool_nothing_missing", "no missing components")
    identifier = task_id or "pool-" + uuid.uuid4().hex[:12]
    state = {
        "schema": "pool-task/1",
        "task_id": identifier,
        "owner_tree_fp": owner_tree,
        "components": components,
        "state": "queued",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    directory = os.path.join(pool_root(fixed_root), "state")
    os.makedirs(directory, exist_ok=True)
    log_dir = os.path.join(pool_root(fixed_root), "logs")
    os.makedirs(log_dir, exist_ok=True)
    with open(os.path.join(log_dir, identifier + ".log"), "a", encoding="utf-8") as log:
        log.write("queued %s: %s\n" % (identifier, json.dumps(components, sort_keys=True)))
    with open(_state_path(fixed_root, identifier), "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return state


def status(fixed_root, task_id: str) -> dict:
    path = _state_path(fixed_root, task_id)
    if not os.path.isfile(path):
        raise PoolLinkError("pool_task_unknown", task_id)
    return json.load(open(path, encoding="utf-8"))


def missing_for(installed: dict[str, int], required: dict[str, int]) -> dict[str, int]:
    """Bytes a pool must prepare for one tree."""
    result = {}
    for name, need in (required or {}).items():
        have = int((installed or {}).get(name, 0))
        if have < int(need):
            result[name] = int(need) - have
    return result
