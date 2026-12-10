"""Capsule builder and verifier (M2).

Implements the plan tree, identity and path grammar of
``docs/design/protocols/CAPSULE-MANIFEST-v1.md``.  A capsule is one graph's frozen
execution unit: inputs, parameters, operator slice, environment lock and slot
requirements.  Identity is derived from the tree, never stored inside it.
"""

from .errors import CapsuleError
from .paths import normalize_component, validate_relative, CAPSULE_PATH_LIMITS
from .encoding import check_plan_encoding
from .digest import scan_plan_tree, plan_digest, subtree_digest
from .build import stage_capsule, build_manifest, capsule_id_for
from .verify import verify_capsule

__all__ = [
    "CapsuleError",
    "normalize_component",
    "validate_relative",
    "CAPSULE_PATH_LIMITS",
    "check_plan_encoding",
    "scan_plan_tree",
    "plan_digest",
    "subtree_digest",
    "stage_capsule",
    "build_manifest",
    "capsule_id_for",
    "verify_capsule",
]
