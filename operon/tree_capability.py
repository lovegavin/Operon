"""Per-tree execution capability (design 2.5).

Trees are equal peers: a capability belongs to the payload a tree points at,
never to a ``current`` or ``active`` marker.  A gateway that dispatches a
capsule to itself ("target = self") picks an executor from its own root by
capability - the slot ABI the tree's own code implements, whether that code is
present at all - and records the chosen ``tree_fp`` in the receipt and in the
run record.

Nothing here sorts by installation order, name or a "current" pointer: the
ranking is capability first, then a stable tie-break so that a repeated
dispatch resolves to the same tree while every tree stays dispatchable.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ABI_RE = re.compile(r"^SLOT_ABI\s*=\s*(\d+)\s*$", re.MULTILINE)
TREE_REQUIRED = "tree_required"


def _version_module(record):
    text = str((record or {}).get("path") or "").strip()
    if not text:
        return None
    path = Path(text)
    if not path.is_dir():
        return None
    module = path / "operon" / "version.py"
    return module if module.is_file() else None


def read_version_module(module) -> dict:
    """Return ``{"slot_abi", "slot_minors"}`` declared by an installed tree."""
    text = Path(module).read_text(encoding="utf-8", errors="replace")
    match = ABI_RE.search(text)
    minors: dict[int, tuple[str, ...]] = {}
    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None
    for node in getattr(tree, "body", []) or []:
        if not isinstance(node, ast.Assign):
            continue
        if not any(getattr(target, "id", "") == "SLOT_MINORS" for target in node.targets):
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):
            value = {}
        if isinstance(value, dict):
            for key, item in value.items():
                try:
                    minors[int(key)] = tuple(str(entry) for entry in item)
                except (TypeError, ValueError):
                    continue
    return {"slot_abi": int(match.group(1)) if match else None, "slot_minors": minors}


def tree_capability(record) -> dict:
    """Describe what a tree can execute, read from its own payload."""
    record = record or {}
    capability = {
        "tree_fp": str(record.get("tree_fp") or ""),
        "version": str(record.get("version") or ""),
        "path": str(record.get("path") or ""),
        "slot_abi": None,
        "slot_minors": {},
        "ready": False,
        "reason": "",
    }
    module = _version_module(record)
    if module is None:
        capability["reason"] = "tree payload has no operon/version.py"
        return capability
    try:
        parsed = read_version_module(module)
    except OSError as error:
        capability["reason"] = f"cannot read the tree's version module: {error}"
        return capability
    capability.update(parsed)
    if parsed["slot_abi"] is None:
        capability["reason"] = "tree payload declares no SLOT_ABI"
    else:
        capability["ready"] = True
    return capability


def supports(capability, *, abi=None, minor_version=None) -> bool:
    """True when the tree can execute the requested slot ABI.

    ``abi`` is the required major; ``minor_version`` (for example
    ``"2.3.0"``) additionally requires the tree to list that minor.
    """
    if not capability.get("ready"):
        return False
    declared = int(capability.get("slot_abi") or 0)
    if abi is not None and declared < int(abi):
        return False
    if minor_version:
        text = str(minor_version)
        major_text = text.split(".", 1)[0]
        if not major_text.isdigit():
            return False
        major = int(major_text)
        if declared < major:
            return False
        if declared == major and text not in tuple(capability.get("slot_minors", {}).get(major, ())):
            return False
    return True


def capable_trees(registry, *, abi=None, minor_version=None) -> list[dict]:
    """Every installed tree of ``registry`` that satisfies the request."""
    return [capability for capability in (tree_capability(record) for record in registry.trees())
            if supports(capability, abi=abi, minor_version=minor_version)]


def _version_key(version) -> tuple:
    parts = []
    for piece in str(version or "").split("."):
        parts.append(int(piece) if piece.isdigit() else 0)
    return tuple(parts)


def select_executor(registry, *, abi=None, minor_version=None, prefer=None) -> dict | None:
    """Pick one runnable tree by capability (never by ``current``/state)."""
    candidates = capable_trees(registry, abi=abi, minor_version=minor_version)
    if not candidates:
        return None

    def rank(capability):
        preferred = 0 if prefer and capability["tree_fp"] == prefer else 1
        return (preferred, -int(capability["slot_abi"]), [-part for part in _version_key(capability["version"])],
                capability["tree_fp"])

    return sorted(candidates, key=rank)[0]
