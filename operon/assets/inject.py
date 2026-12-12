"""Import asset plans from outside this installation.

A library bundle and a capsule both describe what a host must install; this
module publishes those descriptions into the assets root so ``assets install``
can consume them without a signed lock in hand.  Nothing here trusts the
bundle: plans pass the ordinary schema validation and are written with the
same atomic, read-only, flock-guarded path as signed plans.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .plan import (
    AssetError,
    _fail,
    build_library_plan,
    import_operator_plans,
    _plan_files,
    load_plan,
    publish_plan,
    validate_plan,
)

__all__ = [
    "inject_from_capsule",
    "inject_from_library",
    "inject_shared_assets",
]

_LIBRARY_MARKERS = ("operator_index.json", "operon/environments.json", "operators")


def _library_metadata(library_root: Path) -> dict[str, str]:
    """Read the library's self-description, falling back to its directory name."""

    for name in ("library.json", "release.json"):
        candidate = library_root / name
        if not candidate.is_file():
            continue
        try:
            document = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(document, Mapping):
            version = document.get("library_version")
            label = document.get("name") or (f"v{version}" if version else None)
            if isinstance(label, str) and label:
                return {"name": label,
                        "library_version": str(version) if version else "unknown"}
    return {"name": library_root.name, "library_version": "unknown"}


def _looks_like_library(root: Path) -> bool:
    return any((root / marker).exists() for marker in _LIBRARY_MARKERS)


def _find_library_root(extracted: Path) -> Path:
    """Locate the library root inside an unpacked archive."""

    candidates = [extracted]
    children = [item for item in extracted.iterdir() if item.is_dir()]
    candidates.extend(children)
    for candidate in candidates:
        if _looks_like_library(candidate):
            return candidate
    raise _fail(f"no library tree under {extracted}", "asset_library_missing")


@contextmanager
def _library_source(source: str | Path) -> Iterator[Path]:
    path = Path(source)
    if path.is_dir():
        yield path
        return
    if not path.is_file():
        raise _fail(f"library source {source} does not exist", "asset_library_missing")
    if not zipfile.is_zipfile(path):
        raise _fail(f"library source {source} is not a directory or zip", "asset_library_missing")
    with tempfile.TemporaryDirectory(prefix="operon-library-") as temporary:
        target = Path(temporary)
        try:
            with zipfile.ZipFile(path) as archive:
                archive.extractall(target)
        except (OSError, zipfile.BadZipFile) as error:
            raise _fail(f"cannot unpack library {source}: {error}",
                        "asset_library_missing") from error
        yield _find_library_root(target)


def _bundle_plan(library_root: Path) -> dict[str, Any]:
    """Return the union plan a bundle ships, or build it from its operator plans."""

    candidate = library_root / "asset-plan.json"
    if candidate.is_file():
        plan = load_plan(candidate)
        validate_plan(plan)
        return plan
    plan = build_library_plan(library_root)
    validate_plan(plan)
    return plan


def _plan_matches_installed(plan: Mapping[str, Any], library_root: Path) -> None:
    """Reject a bundle whose plan names operators it does not actually ship."""

    operators = plan.get("operators")
    if not isinstance(operators, Mapping) or not operators:
        return
    installed = {path.stem for path in (library_root / "operators").glob("*.py")}
    if not installed:
        installed = {path.stem for path in library_root.rglob("*.py")
                     if path.parent.name == "operators"}
    missing = sorted(name for name in operators if name not in installed)
    if missing:
        raise _fail(f"library plan names uninstalled operators: {missing[:5]}",
                    "asset_plan_mismatch")


def _already_published(assets_root: Path, plan: Mapping[str, Any]) -> Path | None:
    plan_id = plan.get("plan_id")
    for path in _plan_files(assets_root):
        try:
            existing = load_plan(path)
        except AssetError:
            continue
        if existing.get("plan_id") == plan_id:
            return path
    return None


def inject_from_library(assets_root: str | Path, source: str | Path) -> dict[str, Any]:
    """Publish the union plan carried by a library bundle (zip or directory)."""

    assets_root = Path(assets_root)
    with _library_source(source) as library_root:
        plan = _bundle_plan(library_root)
        _plan_matches_installed(plan, library_root)
        metadata = _library_metadata(library_root)
        existing = _already_published(assets_root, plan)
        if existing is not None:
            return {"injected": False, "plan_id": plan["plan_id"],
                    "path": str(existing), "entries": len(plan.get("entries") or ()),
                    "operators": len(plan.get("operators") or {})}
        origin = {"kind": "library", "name": metadata["name"],
                  "library_version": metadata["library_version"]}
        target = publish_plan(assets_root, plan, origin=origin)
        return {"injected": True, "plan_id": plan["plan_id"], "path": str(target),
                "entries": len(plan.get("entries") or ()),
                "operators": len(plan.get("operators") or {})}


def inject_from_capsule(assets_root: str | Path, capsule_dir: str | Path) -> dict[str, Any]:
    """Publish the plans a staged capsule carries (union plan or operator plans)."""

    assets_root = Path(assets_root)
    capsule = Path(capsule_dir)
    if not capsule.is_dir():
        raise _fail(f"capsule {capsule_dir} is not a directory", "asset_capsule_missing")
    candidates = [capsule / "asset-plan.json", capsule / "operators" / "asset-plan.json"]
    union = next((path for path in candidates if path.is_file()), None)
    origin = {"kind": "capsule", "name": capsule.name}
    if union is not None:
        plan = load_plan(union)
        existing = _already_published(assets_root, plan)
        if existing is not None:
            return {"injected": False, "plans": [{"plan_id": plan["plan_id"],
                                                  "path": str(existing)}]}
        target = publish_plan(assets_root, plan, origin=origin)
        return {"injected": True, "plans": [{"plan_id": plan["plan_id"], "path": str(target)}]}
    receipts = import_operator_plans(assets_root, capsule, origin=origin)
    return {"injected": bool(receipts), "plans": receipts}


def inject_shared_assets(assets_root: str | Path,
                         library_root: str | Path) -> dict[str, Any]:
    """Best-effort injection used right after a library install succeeds."""

    try:
        return inject_from_library(assets_root, library_root)
    except Exception as error:  # noqa: BLE001 - a warning must not fail the install
        return {"injected": False, "error": str(error)}
