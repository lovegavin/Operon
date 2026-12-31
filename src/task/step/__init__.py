"""Descriptor-backed lazy Step registry; provider code loads on first lookup."""
import os
from operonsi.lazy import LazyRegistry
from src.task.step.base import Step
STEPS = LazyRegistry()
if os.getenv("OPERONSI_REGISTRY_MAINTENANCE") != "1":
    from operonsi.packages import bundled_entries, load_entry
    from operonsi.environments import proxy_step

    def _load(descriptor):
        environment = (descriptor.get("resources") or {}).get("environment")
        if environment:
            # Never silently run a declared environment in the shared
            # interpreter. Missing environments fail inside proxy_step.
            return proxy_step(descriptor)
        return load_entry(descriptor)

    for _, descriptor in bundled_entries("operator"):
        STEPS.register(descriptor["id"], lambda d=descriptor: _load(d), descriptor)
__all__ = ["STEPS", "Step"]
