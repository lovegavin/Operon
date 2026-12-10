"""Published state and task logs of the pool interpreter.

The pool is a service of one fixed root. It has no tree fingerprint and does not
execute sandbox tasks; it downloads and admits. Its runtime log and the live
install state of each environment are written under the fixed root so every tree
sharing that root can observe progress read-only.
"""

import json
import os
import time


def pool_root(fixed_root):
    return os.path.join(str(fixed_root), "pool")


def log_path(fixed_root, task_id):
    return os.path.join(pool_root(fixed_root), "logs", task_id + ".log")


def state_path(fixed_root, environment):
    return os.path.join(pool_root(fixed_root), "state", environment + ".json")


def append_task_log(fixed_root, task_id, line):
    path = log_path(fixed_root, task_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + line + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return path


def read_task_log(fixed_root, task_id):
    path = log_path(fixed_root, task_id)
    return open(path, encoding="utf-8").read() if os.path.isfile(path) else ""


def write_environment_state(fixed_root, environment, status, progress=0.0, detail=""):
    path = state_path(fixed_root, environment)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = {
        "schema": "pool-environment-state/1",
        "environment": environment,
        "status": status,
        "progress": float(progress),
        "detail": detail,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True)
        handle.write("\n")
    os.replace(temporary, path)
    return payload


def read_environment_states(fixed_root):
    directory = os.path.join(pool_root(fixed_root), "state")
    states = {}
    if not os.path.isdir(directory):
        return states
    for name in sorted(os.listdir(directory)):
        if name.endswith(".json"):
            try:
                payload = json.load(open(os.path.join(directory, name), encoding="utf-8"))
            except (OSError, ValueError):
                continue
            states[payload.get("environment") or name[:-5]] = payload
    return states
