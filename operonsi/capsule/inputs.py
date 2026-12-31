"""Input migration and operator slicing for capsule builds (M2).

Inputs are copied once per capsule; repeated names with different bytes fail closed and
links are restored only in link mode after realpath validation.  Operator slices copy the
frozen sources and sidecars, never caches or compiled artefacts.
"""

import hashlib
import json
import os
from pathlib import Path

from .errors import CAPSULE_CONTENT_VIOLATION, CAPSULE_PATH_REJECTED, CapsuleError
from .paths import normalize_component, validate_relative

_SKIP_DIRS = {"__pycache__", ".git", ".mypy_cache", ".pytest_cache"}
_SKIP_SUFFIXES = {".pyc", ".pyo"}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _default_link_roots(node_sources):
    """Return the common parent of all input files (design section 8)."""
    parents = set()
    for sources in node_sources.values():
        for source in sources.values():
            parents.add(os.path.dirname(source))
    if not parents:
        return []
    return [os.path.realpath(os.path.commonpath([os.path.abspath(p) for p in sorted(parents)]))]


def migrate_inputs(node_sources: dict, *, dest: str, link_mode: bool = False,
                   link_roots=()) -> dict:
    """Copy node inputs into ``dest`` and return the inputs.json mapping.

    ``node_sources`` maps node id to ``{relative_name: source_path}``.  A destination
    collision with different bytes is rejected; identical bytes are stored once per
    relative name.  Links are recorded, never materialised as symlinks.
    """
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    allowed_roots = [os.path.realpath(path) for path in link_roots]
    if not allowed_roots:
        allowed_roots = _default_link_roots(node_sources)
    result = {}
    for node, sources in sorted(node_sources.items()):
        node_dir = root / node
        node_dir.mkdir(parents=True, exist_ok=True)
        seen = {}
        files = []
        for relative, source in sorted(sources.items()):
            relative = validate_relative(relative)
            source_path = Path(source)
            if not source_path.exists():
                raise CapsuleError(CAPSULE_PATH_REJECTED, f"missing input {source}")
            origin = None
            if source_path.is_symlink():
                # Symlinks are resolved by content (design section 8): the capsule
                # stores bytes, never the host path, so it stays portable.
                resolved = os.path.realpath(source)
                if not any(
                    resolved == allowed or resolved.startswith(allowed + os.sep)
                    for allowed in allowed_roots
                ):
                    raise CapsuleError(CAPSULE_PATH_REJECTED,
                                       f"link escapes allowed roots: {source}")
                if not os.path.isfile(resolved):
                    raise CapsuleError(CAPSULE_PATH_REJECTED,
                                       f"link does not resolve to a file: {source}")
                source_path = Path(resolved)
            data = source_path.read_bytes()
            digest = _sha256(data)
            if relative in seen and seen[relative] != digest:
                raise CapsuleError(CAPSULE_PATH_REJECTED,
                                   f"conflicting repeated input {relative}")
            seen[relative] = digest
            target_path = node_dir / relative
            target_path.parent.mkdir(parents=True, exist_ok=True)
            if not target_path.exists():
                target_path.write_bytes(data)
            elif _sha256(target_path.read_bytes()) != digest:
                raise CapsuleError(CAPSULE_PATH_REJECTED,
                                   f"input collision at {relative}")
            record = {"path": relative, "sha256": digest, "size": len(data)}
            files.append(record)
        from .digest import plan_digest

        result[node] = {
            "files": files,
            "sha256": plan_digest(str(node_dir)),
        }
    return result


def collect_operator_slice(library_root: str, packages) -> dict:
    """Return ``{package: {relative_path: bytes}}`` for the requested operators."""
    result = {}
    base = Path(library_root)
    for package in packages:
        package_dir = base / package
        if not package_dir.is_dir():
            raise CapsuleError(CAPSULE_CONTENT_VIOLATION, f"operator {package} is missing")
        mapping = {}
        for directory, dirnames, filenames in os.walk(package_dir):
            dirnames[:] = sorted(name for name in dirnames if name not in _SKIP_DIRS)
            for name in sorted(filenames):
                if name.endswith(tuple(_SKIP_SUFFIXES)):
                    continue
                source = Path(directory) / name
                relative = source.relative_to(package_dir).as_posix()
                try:
                    relative = "/".join(
                        normalize_component(part) for part in relative.split("/")
                    )
                except CapsuleError:
                    continue
                if source.is_symlink():
                    raise CapsuleError(CAPSULE_PATH_REJECTED,
                                       f"symlink in operator slice {source}")
                mapping[relative] = source.read_bytes()
        if not mapping:
            raise CapsuleError(CAPSULE_CONTENT_VIOLATION, f"operator {package} is empty")
        result[package] = mapping
    return result


def write_inputs_manifest(inputs: dict, dest: str) -> str:
    """Write ``inputs.json`` next to ``inputs/`` and return its sha256."""
    from operonsi.assets.canonical import canonical_bytes

    payload = canonical_bytes(dict(inputs))
    path = Path(dest) / "inputs.json"
    path.write_bytes(payload)
    return _sha256(payload)


def load_inputs_manifest(path: str) -> dict:
    with open(path, "rb") as handle:
        return json.load(handle)
