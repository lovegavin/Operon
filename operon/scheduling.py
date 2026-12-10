"""Executor ranking for the multi-tree model.

`env_score` is computed from the sandbox's environment requirement when the owner
asks; `compute_score` is a momentary headroom sample published by the tree
(min of free cpu, free memory and allowed parallelism), never a static node
count. The pool is not an executor: it only admits and downloads.
"""


class Executor:
    def __init__(self, tree_fp, capabilities=None, headroom=None):
        self.tree_fp = tree_fp
        self.capabilities = dict(capabilities or {})
        self.headroom = list(headroom or [])

    @property
    def compute_score(self):
        return float(min(self.headroom)) if self.headroom else 0.0


def environment_score(executor, requirement):
    """0..1 coverage of a sandbox environment requirement."""
    if not requirement:
        return 1.0
    capabilities = executor.capabilities
    checks = []
    for key in ("platforms", "interpreters", "dependencies", "resources"):
        wanted = requirement.get(key) or []
        if not wanted:
            continue
        available = set(capabilities.get(key) or [])
        checks.append(len(set(wanted) & available) / len(set(wanted)))
    return round(sum(checks) / len(checks), 4) if checks else 1.0


def rank(executors, requirement=None):
    return sorted(
        executors,
        key=lambda item: (-environment_score(item, requirement), -item.compute_score, item.tree_fp),
    )


def choose_proxy(executors, requirement=None):
    for executor in rank(executors, requirement):
        if executor.compute_score > 0:
            return executor
    return None
