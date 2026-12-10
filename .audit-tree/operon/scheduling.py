"""Executor ranking for the multi-tree model (design 7.4).

Selection order: environment readiness for the sandbox requirement, then the
momentary compute headroom, then the most recent successful run. Readiness is a
percentage, not a hard gate: a partially ready executor is still eligible because
its pool prepares exactly the missing bytes. The pool is admission-only.
"""

from datetime import datetime
from typing import Iterable


class Executor:
    def __init__(self, tree_fp, capabilities=None, headroom=None, last_success=None):
        self.tree_fp = tree_fp
        self.capabilities = dict(capabilities or {})
        self.headroom = list(headroom or [])
        self.last_success = last_success or ""

    @property
    def compute_score(self):
        value = float(min(self.headroom)) if self.headroom else 0.0
        return max(0.0, min(1.0, value))


def _components(requirement):
    return list((requirement or {}).get("components") or [])


def environment_score(executor, requirement):
    """Installed-bytes fraction of the requirement union, clamped to 0..1."""
    if not requirement:
        return 1.0
    platforms = requirement.get("platforms") or []
    if platforms and not set(platforms) & set(executor.capabilities.get("platforms") or []):
        return 0.0
    required = _components(requirement)
    total = sum(int(item.get("bytes", 0)) for item in required)
    if total <= 0:
        return 1.0
    installed = executor.capabilities.get("components") or {}
    available = 0
    for item in required:
        have = int(installed.get(item.get("id"), 0))
        available += min(int(item.get("bytes", 0)), max(0, have))
    return round(max(0.0, min(1.0, available / total)), 4)


def _recency(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def total_score(executor, requirement=None):
    """Combined score: environment readiness dominates, headroom breaks ties."""
    readiness = environment_score(executor, requirement)
    return round(readiness + 0.01 * executor.compute_score, 6)


def rank(executors, requirement=None):
    return sorted(
        executors,
        key=lambda item: (-environment_score(item, requirement), -item.compute_score,
                          -_recency(item.last_success), item.tree_fp),
    )


def choose_proxy(executors, requirement=None):
    """Highest readiness, then headroom, then recency; ties by tree_fp."""
    ranked = rank(executors, requirement)
    return ranked[0] if ranked else None


def missing_bytes(executor, requirement):
    """Bytes still missing per component id (the pool installs exactly these)."""
    installed = executor.capabilities.get("components") or {}
    missing = {}
    for item in _components(requirement):
        key = item.get("id")
        need = int(item.get("bytes", 0)) - int(installed.get(key, 0))
        if key and need > 0:
            missing[key] = need
    return missing


def missing_requirement(executor, requirement):
    """Legacy view: component ids the executor cannot serve yet, by kind."""
    installed = executor.capabilities.get("components") or {}
    missing = {}
    for item in _components(requirement):
        key = item.get("id")
        if key and int(item.get("bytes", 0)) > int(installed.get(key, 0)):
            missing.setdefault(item.get("kind", "components"), []).append(key)
    return missing


def env_score_query(trees: Iterable, requirement: dict | None = None) -> dict[str, dict]:
    """Answer "how complete is each tree for this environment requirement"."""
    components = (requirement or {}).get("components") or []
    total = sum(int(item.get("bytes", 0)) for item in components)
    result: dict[str, dict] = {}
    for tree in trees:
        installed = ((getattr(tree, "capabilities", {}) or {}).get("components")
                     or getattr(tree, "components", {}) or {})
        missing = {}
        satisfied = 0
        for item in components:
            name, need = item["id"], int(item.get("bytes", 0))
            have = int(installed.get(name, 0))
            if have < need:
                missing[name] = need - have
            satisfied += min(have, need)
        fraction = 1.0 if total <= 0 else round(satisfied / total, 4)
        result[getattr(tree, "tree_fp", "")] = {
            "tree_fp": getattr(tree, "tree_fp", ""),
            "env_score": round(100.0 * fraction, 2),
            "environment_score": fraction,
            "missing_bytes": missing,
        }
    return result
