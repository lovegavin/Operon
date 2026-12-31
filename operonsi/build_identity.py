"""Deterministic identity for one OperonSI application plus its bundled library.

The desktop and a managed server derive the same identifier from identical
source trees.  It is deliberately *not* a version string: a source edit, a
library edit or a release bump changes the identifier even when the editable
version was not updated by hand.
"""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
import sys


SCHEMA_VERSION = 1


def application_version(root):
    root = Path(root)
    project = root / "pyproject.toml"
    if project.is_file():
        try:
            import tomllib
            value = tomllib.loads(project.read_text(encoding="utf-8"))
            version = value.get("project", {}).get("version")
            if isinstance(version, str) and version:
                return version
        except (OSError, ValueError):
            pass
    from operonsi import __version__
    return __version__


def source_digest(root):
    """Hash the deterministic tar inside the archive a managed server receives.

    The gzip container is not portable: zlib and the gzip OS byte differ between
    platforms, so two hosts would hash the same tree differently.  The tar bytes
    are canonical, so the digest is taken over them.
    """
    from operonsi.remote.provision import archive_digest, source_archive
    return archive_digest(source_archive(Path(root), include_library=False))


def _registry_candidates(root):
    """Installed registry in the stable root first, then the legacy code copy."""
    root = Path(root)
    seen = set()
    candidates = []
    try:
        from operonsi.installation import stable_root
        stable = stable_root(root)
        if stable is not None:
            candidates.append(Path(stable) / "library/registry.json")
    except (ImportError, OSError):  # source checkouts and partial trees keep working
        pass
    candidates.append(root / "library/registry.json")
    for path in candidates:
        if str(path) in seen:
            continue
        seen.add(str(path))
        yield path


def _read_registry(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _installed_library_document(root):
    """Read the installed library registry.

    A 5.x installation keeps its library under ``<root>/library``; a 1.0.0
    installation keeps it in the stable ``data/library`` root.  Both describe
    the same package/descriptor view as the legacy seed, so a managed server
    can still compute a transport-stable identity.
    """
    root = Path(root)
    state = {}
    for registry in _registry_candidates(root):
        candidate = _read_registry(registry)
        if candidate.get("descriptors") or candidate.get("packages") or candidate.get("libraries"):
            state = candidate
            break
    descriptors = [item for item in state.get("descriptors", []) if isinstance(item, dict)]
    packages = [item for item in state.get("packages", []) if isinstance(item, dict)]
    if state.get("libraries") and not packages:
        for record in state["libraries"].values():
            for name, version in (record.get("packages") or {}).items():
                packages.append({"name": name, "version": version})
    labels = sorted(state.get("libraries") or {})
    release = state.get("library_release") or {}
    version = release.get("library_version") or ""
    if labels:
        version = "+".join(labels) or version
    document = {"version": version, "packages": [
        {"name": package.get("name", ""), "version": package.get("version", ""),
         "descriptors": []} for package in packages]}
    return document, descriptors


def _library_identity_from(document, descriptors):
    """Compute identity fields from a package/descriptor view."""
    catalog = sorted((descriptor.get("kind"), descriptor.get("id"),
                      descriptor.get("code_sha"), descriptor.get("declaration_sha"))
                     for descriptor in descriptors)
    content = sorted((package.get("name"), package.get("version"), descriptor.get("kind"),
                      descriptor.get("id"), descriptor.get("code_sha"),
                      descriptor.get("declaration_sha"))
                     for package in document.get("packages", [])
                     for descriptor in (package.get("descriptors") or descriptors))
    bundle_sha256 = hashlib.sha256(
        json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "bundle_sha256": bundle_sha256,
        "library_version": str(document.get("version") or ""),
        "package_count": len(document.get("packages", [])),
        "descriptor_count": len(descriptors),
        "operator_count": sum(1 for descriptor in descriptors if descriptor.get("kind") == "operator"),
        "catalog_digest": hashlib.sha256(
            json.dumps(catalog, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
    }


def library_identity(root):
    from operonsi.library_location import source_root
    root = Path(root)
    # A 5.x installation publishes the authoritative installed library in
    # ``<root>/library/registry.json``.  It must win over the seed index: a
    # managed copy also ships the authoring seed, whose builtin index can still
    # carry placeholder content hashes, so preferring the seed made the desktop
    # and the server disagree even after the same library was installed on both.
    if os.environ.get('OPERONSI_PROVISION_SEED_IDENTITY') == '1':
        # Deployment identity must describe the archived seed the server builds,
        # not this desktop's live installed registry.
        installed_document, installed = {"version": "", "packages": []}, []
    else:
        installed_document, installed = _installed_library_document(root)
    if installed_document["packages"]:
        return _library_identity_from(installed_document, installed)
    seed = source_root(root)
    document = None
    if seed is not None:
        index = seed / "operonsi/builtin_packages.json"
        if index.is_file():
            try:
                document = json.loads(index.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                document = None
    if document is None:
        if not installed and not installed_document["packages"]:
            return {"bundle_sha256": "", "library_version": "",
                    "package_count": 0, "descriptor_count": 0, "catalog_digest": ""}
        return _library_identity_from(installed_document, installed)
    descriptors = [descriptor for package in document.get("packages", [])
                   for descriptor in package.get("descriptors", [])]
    release = {}
    for candidate in (Path(root) / "library/release.json", seed.parent / "release.json"):
        if candidate.is_file():
            try:
                release = json.loads(candidate.read_text(encoding="utf-8"))
            except ValueError:
                release = {}
            break
    catalog = sorted((descriptor.get("kind"), descriptor.get("id"),
                      descriptor.get("code_sha"), descriptor.get("declaration_sha"))
                     for descriptor in descriptors)
    # Identity must survive transport.  The source archive intentionally omits
    # route fixture data, so a raw tree hash differs between the desktop and an
    # extracted managed copy.  Hash the installed library definition instead.
    content = sorted((package.get("name"), package.get("version"), descriptor.get("kind"),
                      descriptor.get("id"), descriptor.get("code_sha"),
                      descriptor.get("declaration_sha"))
                     for package in document.get("packages", [])
                     for descriptor in package.get("descriptors", []))
    bundle_sha256 = hashlib.sha256(
        json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "bundle_sha256": bundle_sha256,
        "library_version": str(release.get("version") or document.get("version") or ""),
        "package_count": len(document.get("packages", [])),
        "descriptor_count": len(descriptors),
        "operator_count": sum(1 for descriptor in descriptors if descriptor.get("kind") == "operator"),
        "catalog_digest": hashlib.sha256(
            json.dumps(catalog, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
    }


def compose_identity(application, library, environment=None):
    """Combine an application identity with an installed library identity."""
    value = {
        "schema": SCHEMA_VERSION,
        "application": {"source_sha256": str(application.get("source_sha256") or ""),
                        "version": str(application.get("version") or "")},
        "library": {
            "bundle_sha256": str(library.get("bundle_sha256") or ""),
            "library_version": str(library.get("library_version") or ""),
            "package_count": int(library.get("package_count") or 0),
            "descriptor_count": int(library.get("descriptor_count") or 0),
        },
        "catalog": {
            "digest": str(library.get("catalog_digest") or ""),
            "operator_count": int(library.get("operator_count") or 0),
        },
        "environment": environment or {"python": f"{sys.version_info.major}.{sys.version_info.minor}",
                                       "platform": sys.platform},
    }
    material = {"schema": SCHEMA_VERSION, "application": value["application"],
                "library": value["library"], "catalog": {"digest": value["catalog"]["digest"]}}
    value["build_id"] = hashlib.sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return value


@lru_cache(maxsize=8)
def _identity(root, digest):
    root = Path(root)
    version = application_version(root)
    library = library_identity(root)
    return compose_identity({"source_sha256": digest, "version": version}, library)


def build_identity(root, *, source_sha256=None):
    root = Path(root).resolve()
    digest = source_sha256 or source_digest(root)
    return json.loads(json.dumps(_identity(root, digest)))


def matches(identity, other):
    """Compare only fields every build producer is required to publish."""
    if not isinstance(identity, dict) or not isinstance(other, dict):
        return False
    return (identity.get("build_id") == other.get("build_id")
            and identity.get("application", {}).get("source_sha256")
            == other.get("application", {}).get("source_sha256")
            and identity.get("library", {}).get("bundle_sha256")
            == other.get("library", {}).get("bundle_sha256"))
