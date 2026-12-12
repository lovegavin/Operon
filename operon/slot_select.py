"""Choose a *tree* by its reported slot inventory; trees own their slots.

The gateway holds no slot.  A tree reports what it can run through
``<tree>/ecosystem.json`` and through the directories it actually ships under
``<tree>/slots/<slot_abi>/<slot_version>/``; this module merges both views and
answers the only question routing is allowed to ask:

    which tree can serve this capsule, and which slot of that tree is newest?

Two answers exist because the two chains differ (see
``docs/design/protocols/INSTRUCTION-v1.zh.md``):

* :func:`select_for_capsule` — runtime.  The capsule carries its requirement, the
  caller never names a slot version; the newest satisfying slot wins.
* :func:`select_for_pack` — packaging.  The caller may pin *a slot version*, never
  a tree; an unknown version is an explicit ``no_capable_tree`` with the list of
  versions that do exist instead of a silent downgrade.

Trees are equal and stateless: no tree is "current", so candidates are ordered by
slot version, then tree version, then ``tree_fp`` for a stable tie-break.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping

SLOT_INVENTORY_SCHEMA = "tree/1"
NO_CAPABLE_TREE = "no_capable_tree"
INVENTORY_INVALID = "slot_inventory_invalid"

_VERSION_PATTERN = re.compile(r"\d+|[A-Za-z]+")
_TREE_NAME = re.compile(r"^(?P<version>.+)-(?P<tree_fp>tf-[0-9a-z]+)$")


class SlotSelectionError(RuntimeError):
    """A routing failure a client can act on, including what is available."""

    def __init__(self, code: str, message: str | None = None, **details: Any) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.details = details

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


def version_key(value: Any) -> tuple:
    """Digit-aware ordering: ``1.10.0`` outranks ``1.9.0``.

    Deliberately local: ``operon.dispatch._version_key`` has the same contract, and
    unifying them belongs to the dispatch owner (see the seam note in
    ``INSTRUCTION-v1``), not to this module.
    """
    parts: list[Any] = []
    for token in _VERSION_PATTERN.findall(str(value or "")):
        parts.append((0, int(token)) if token.isdigit() else (1, token))
    return tuple(parts) if parts else ((-1, 0),)


def _abi(value: Any) -> Any:
    text = str(value if value is not None else "").strip()
    if text.isdigit():
        return int(text)
    return text


def _abi_text(value: Any) -> str:
    return str(_abi(value))


def _platform_matches(required: Any) -> bool:
    """An empty platform matches; a declared one must match this host's family."""
    text = str(required or "").strip().lower()
    if not text:
        return True
    current = sys.platform
    families = {
        "linux": ("linux", "manylinux"),
        "win32": ("win32", "windows", "win"),
        "darwin": ("darwin", "macos", "osx"),
    }
    for family, aliases in families.items():
        if current.startswith(family) or (family == "win32" and current.startswith("cygwin")):
            return any(alias in text for alias in aliases) or text == current
    return text == current


def _version_matches(version: str, requirement: Mapping[str, Any]) -> bool:
    exact = requirement.get("slot_version")
    if exact not in (None, ""):
        return str(version) == str(exact)
    minimum = requirement.get("min_slot_version")
    if minimum in (None, ""):
        return True
    return version_key(version) >= version_key(minimum)


def _requirements(meta: Any) -> list[dict]:
    """Accept a manifest, a report, or a bare requirement list."""
    value = meta
    if isinstance(value, Mapping) and isinstance(value.get("manifest"), Mapping):
        value = value["manifest"]
    if isinstance(value, Mapping):
        rows = value.get("required_slots")
        if rows in (None, []):
            rows = value.get("slots")
        if isinstance(rows, Mapping):
            rows = [rows]
    else:
        rows = value
    if not isinstance(rows, Iterable) or isinstance(rows, (str, bytes)):
        raise SlotSelectionError(INVENTORY_INVALID,
                                 "capsule metadata carries no slot requirement list")
    result: list[dict] = []
    for row in rows:
        if not isinstance(row, Mapping) or row.get("slot_abi") in (None, ""):
            raise SlotSelectionError(INVENTORY_INVALID,
                                     "each slot requirement needs a slot_abi", row=dict(row or {}))
        result.append(dict(row))
    if not result:
        raise SlotSelectionError(INVENTORY_INVALID,
                                 "capsule declares no required slots; routing needs one")
    return result


def _tree_directories(root: Path) -> list[tuple[str, str, Path]]:
    """Registered trees first, then unregistered ``versions/*`` directories."""
    found: dict[str, tuple[str, str, Path]] = {}
    try:
        from .tree_registry import TreeRegistry

        for record in TreeRegistry(root).trees():
            tree_fp = str(record.get("tree_fp") or "")
            version = str(record.get("version") or "")
            if not tree_fp:
                continue
            path = Path(record.get("path") or (root / "versions" / f"{version}-{tree_fp}"))
            found[tree_fp] = (tree_fp, version, path)
    except Exception:  # noqa: BLE001 - an unreadable registry must not hide trees
        found = {}
    versions = root / "versions"
    if versions.is_dir():
        for path in sorted(versions.iterdir()):
            match = _TREE_NAME.match(path.name)
            if not path.is_dir() or not match:
                continue
            tree_fp = match.group("tree_fp")
            found.setdefault(tree_fp, (tree_fp, match.group("version"), path))
    return sorted(found.values(), key=lambda item: (version_key(item[1]), item[0]), reverse=True)


def _declared_slots(tree_path: Path) -> tuple[list[dict], list[str]]:
    """Read ``ecosystem.json``; a malformed report is surfaced, never ignored."""
    path = tree_path / "ecosystem.json"
    if not path.is_file():
        return [], []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [], [f"ecosystem.json is unreadable: {error}"]
    if not isinstance(document, Mapping):
        return [], ["ecosystem.json must contain an object"]
    rows = document.get("slots")
    if rows is None:
        return [], []
    if not isinstance(rows, list):
        return [], ["ecosystem.json slots must be a list"]
    declared: list[dict] = []
    warnings: list[str] = []
    for row in rows:
        if not isinstance(row, Mapping) or row.get("slot_abi") in (None, ""):
            warnings.append("ecosystem.json contains a slot entry without slot_abi")
            continue
        version = row.get("slot_version")
        if version in (None, ""):
            warnings.append(f"slot abi {row.get('slot_abi')} has no slot_version")
            continue
        declared.append({"slot_abi": _abi(row.get("slot_abi")),
                         "slot_version": str(version),
                         "sdk_sha256": row.get("sdk_sha256"),
                         "platform": row.get("platform"),
                         "path": row.get("path")})
    return declared, warnings


def _directory_slots(tree_path: Path) -> list[dict]:
    rows: list[dict] = []
    base = tree_path / "slots"
    if not base.is_dir():
        return rows
    for abi_dir in sorted(base.iterdir()):
        if not abi_dir.is_dir():
            continue
        for version_dir in sorted(abi_dir.iterdir()):
            if not version_dir.is_dir():
                continue
            rows.append({"slot_abi": _abi(abi_dir.name),
                         "slot_version": version_dir.name,
                         "slot_path": version_dir,
                         "source": "directory"})
    return rows


def tree_inventory(root: str | os.PathLike[str]) -> list[dict]:
    """Every tree with the union of its declared and on-disk slot versions."""
    base = Path(root).expanduser()
    trees: list[dict] = []
    for tree_fp, version, path in _tree_directories(base):
        if not path.is_dir():
            continue
        declared, warnings = _declared_slots(path)
        rows: dict[tuple, dict] = {}
        for row in declared:
            slot_path = path / str(row.get("path") or
                                   f"slots/{_abi_text(row['slot_abi'])}/{row['slot_version']}")
            key = (row["slot_abi"], row["slot_version"])
            rows[key] = {**row, "slot_path": slot_path, "source": "ecosystem",
                         "present": slot_path.is_dir()}
            if not slot_path.is_dir():
                warnings.append(f"declared slot path is missing: {slot_path}")
        for row in _directory_slots(path):
            key = (row["slot_abi"], row["slot_version"])
            if key in rows:
                continue
            rows[key] = {**row, "present": True}
        trees.append({"tree_fp": tree_fp, "tree_version": version, "tree_path": path,
                      "slots": sorted(rows.values(), key=lambda item: (
                          str(item["slot_abi"]), version_key(item["slot_version"])),
                          reverse=True),
                      "warnings": warnings,
                      "ecosystem": (path / "ecosystem.json").is_file()})
    return trees


def slot_inventory(root: str | os.PathLike[str]) -> list[dict]:
    """Flat rows, newest slot first; used by ``trees_with_slot`` and listings."""
    rows: list[dict] = []
    for tree in tree_inventory(root):
        for slot in tree["slots"]:
            rows.append({"tree_fp": tree["tree_fp"],
                         "tree_version": tree["tree_version"],
                         "tree_path": tree["tree_path"],
                         "slot_abi": slot["slot_abi"],
                         "slot_version": slot["slot_version"],
                         "slot_path": slot.get("slot_path"),
                         "sdk_sha256": slot.get("sdk_sha256"),
                         "platform": slot.get("platform"),
                         "source": slot.get("source", "directory"),
                         "present": bool(slot.get("present", True))})
    rows.sort(key=lambda item: (version_key(item["slot_abi"]), version_key(item["slot_version"]),
                                version_key(item["tree_version"]), item["tree_fp"]),
              reverse=True)
    return rows


def trees_with_slot(root: str | os.PathLike[str], abi: Any,
                    version: str | None = None) -> list[tuple[str, str, Path]]:
    """``(tree_fp, slot_version, tree_path)`` for every tree serving this ABI.

    ``version`` filters one exact slot version; ``None`` means any version.  The
    list is one row per tree, carrying that tree's newest matching slot.
    """
    wanted = _abi(abi)
    text = None if version in (None, "") else str(version)
    best: dict[str, dict] = {}
    for row in slot_inventory(root):
        if row["slot_abi"] != wanted:
            continue
        if text is not None and row["slot_version"] != text:
            continue
        current = best.get(row["tree_fp"])
        if current is None or version_key(row["slot_version"]) > version_key(current["slot_version"]):
            best[row["tree_fp"]] = row
    ordered = sorted(best.values(), key=lambda item: (version_key(item["slot_version"]),
                                                      version_key(item["tree_version"]),
                                                      item["tree_fp"]), reverse=True)
    return [(row["tree_fp"], row["slot_version"], row["tree_path"]) for row in ordered]


def available_versions(root: str | os.PathLike[str], abi: Any) -> list[str]:
    versions = {row["slot_version"] for row in slot_inventory(root)
                if row["slot_abi"] == _abi(abi)}
    return sorted(versions, key=version_key)


def _available_by_abi(root: str | os.PathLike[str]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for row in slot_inventory(root):
        result.setdefault(_abi_text(row["slot_abi"]), []).append(row["slot_version"])
    return {key: sorted(set(values), key=version_key) for key, values in sorted(result.items())}


def select_for_capsule(root: str | os.PathLike[str], capsule_meta: Any) -> dict:
    """Newest tree satisfying every slot requirement of a capsule; no version pin."""
    requirements = _requirements(capsule_meta)
    capable: list[dict] = []
    for tree in tree_inventory(root):
        chosen: list[dict] = []
        ok = True
        for requirement in requirements:
            abi = _abi(requirement["slot_abi"])
            if not _platform_matches(requirement.get("platform")):
                ok = False
                break
            matches = [slot for slot in tree["slots"]
                       if slot["slot_abi"] == abi and slot["present"]
                       and _version_matches(slot["slot_version"], requirement)]
            if not matches:
                ok = False
                break
            matches.sort(key=lambda item: version_key(item["slot_version"]), reverse=True)
            slot = matches[0]
            chosen.append({"slot_abi": abi, "slot_version": slot["slot_version"],
                           "slot_path": str(slot.get("slot_path") or "")})
        if ok and chosen:
            capable.append({"tree_fp": tree["tree_fp"],
                            "tree_version": tree["tree_version"],
                            "tree_path": str(tree["tree_path"]),
                            "slots": chosen,
                            "warnings": list(tree["warnings"])})
    if not capable:
        raise SlotSelectionError(
            NO_CAPABLE_TREE,
            "no tree provides the required slots; install more trees",
            required=requirements,
            available=_available_by_abi(root),
            trees=len(tree_inventory(root)),
            gateway="current")
    capable.sort(key=lambda item: (version_key(item["tree_version"]), item["tree_fp"]),
                 reverse=True)
    selected = capable[0]
    selected["candidates"] = len(capable)
    return selected


def select_for_pack(root: str | os.PathLike[str], slot_version: str | None = None, *,
                    abi: Any | None = None) -> dict:
    """A tree for packaging: an optional exact slot version, never a tree.

    ``slot_version=None`` picks the newest available slot (highest ABI first).  An
    unknown version fails with ``no_capable_tree`` and every version that exists.
    """
    rows = [row for row in slot_inventory(root)
            if row["present"] and (abi is None or row["slot_abi"] == _abi(abi))]
    if slot_version not in (None, ""):
        rows = [row for row in rows if row["slot_version"] == str(slot_version)]
    if not rows:
        raise SlotSelectionError(
            NO_CAPABLE_TREE,
            "no tree provides the requested slot version; install more trees",
            requested=(None if slot_version in (None, "") else str(slot_version)),
            slot_abi=(None if abi is None else _abi(abi)),
            available=_available_by_abi(root),
            trees=len(tree_inventory(root)),
            gateway="current")
    rows.sort(key=lambda item: (version_key(item["slot_abi"]), version_key(item["slot_version"]),
                                version_key(item["tree_version"]), item["tree_fp"]),
              reverse=True)
    best = rows[0]
    abi_of_best = best["slot_abi"]
    same_abi = [row for row in rows if row["slot_abi"] == abi_of_best]
    return {"tree_fp": best["tree_fp"],
            "tree_version": best["tree_version"],
            "tree_path": str(best["tree_path"]),
            "slot_abi": abi_of_best,
            "slot_version": best["slot_version"],
            "slot_path": str(best.get("slot_path") or ""),
            "available": [{"slot_abi": row["slot_abi"], "slot_version": row["slot_version"]}
                          for row in same_abi],
            "candidates": len(same_abi)}


def select_for_asset(root: str | os.PathLike[str]) -> dict:
    """Asset operations need a tree, not a slot: use the newest installed tree."""
    trees = tree_inventory(root)
    if not trees:
        raise SlotSelectionError(NO_CAPABLE_TREE,
                                 "no tree is installed; install more trees",
                                 available={}, trees=0, gateway="current")
    trees.sort(key=lambda item: (version_key(item["tree_version"]), item["tree_fp"]),
               reverse=True)
    tree = trees[0]
    return {"tree_fp": tree["tree_fp"], "tree_version": tree["tree_version"],
            "tree_path": str(tree["tree_path"]), "slots": []}


__all__ = [
    "INVENTORY_INVALID",
    "NO_CAPABLE_TREE",
    "SLOT_INVENTORY_SCHEMA",
    "SlotSelectionError",
    "available_versions",
    "select_for_asset",
    "select_for_capsule",
    "select_for_pack",
    "slot_inventory",
    "tree_inventory",
    "trees_with_slot",
    "version_key",
]


def available_by_abi(root: str | os.PathLike[str]) -> dict[str, list[str]]:
    """Public view of the version lists used in ``no_capable_tree`` details."""
    return _available_by_abi(root)
