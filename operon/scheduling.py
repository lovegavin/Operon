"""Executor ranking for the multi-tree model.

A proxy/executor is ranked by compute headroom only: the momentary sample of free
cpu, free memory and allowed parallelism (0..1). Environment readiness is *not* a
selection criterion: a tree whose dependencies or resources are incomplete can
still be the executor while its pool prepares exactly the missing bytes. Readiness
is only reported (`env_score`, 0-100 percentage, plus `missing_bytes`) so the owner
can ask the executor's pool to prepare. The pool is not an executor: it only
admits and downloads.
"""

from typing import Iterable


class Executor:
    def __init__(self, tree_fp, capabilities=None, headroom=None):
        self.tree_fp = tree_fp
        self.capabilities = dict(capabilities or {})
        self.headroom = list(headroom or [])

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


def total_score(executor, requirement=None):
    """Compute-headroom score (design 7.4): environment readiness is not scored."""
    return round(executor.compute_score, 4)


def rank(executors, requirement=None):
    return sorted(
        executors,
        key=lambda item: (-total_score(item, requirement), -item.compute_score, item.tree_fp),
    )


def choose_proxy(executors, requirement=None):
    """The busiest executor with any headroom; missing bytes are the pool's job."""
    for executor in rank(executors, requirement):
        if executor.compute_score > 0:
            return executor
    return None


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
    """Answer "how complete is each tree for this environment requirement".

    ``requirement`` is the sandbox's environment requirement (components with byte
    sizes).  Each tree reports the components it has installed.  The reply carries
    the frozen 0-100 ``env_score`` percentage, the 0..1 ``environment_score`` used
    by ranking, and the explicit ``missing_bytes`` map, all recomputed per query
    and never stored.
    """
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
