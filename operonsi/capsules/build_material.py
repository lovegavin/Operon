"""Static package material for docs/protocol/{operator-library,capsule}.md."""
from __future__ import annotations

from base64 import b64decode, b64encode
from hashlib import sha256
import re

from .sources import SourceTree
from .validation import canonical, directory, source_digest
from ..graphs.bindings import operator_ref, _filename

# Companion subtrees are relative to a single validated operator entry.
_NOTICES = ("LICENSE", "LICENSE.txt", "NOTICE", "NOTICE.txt", "COPYING")
_DIRECTORIES = ("resources", "licenses", "build")


def _name(path):
    parts = path.split("/")
    if not (path == "operator.md" or path in _NOTICES or (len(parts) > 1 and parts[0] in _DIRECTORIES)):
        raise ValueError("Unexpected package material")
    for item in parts:
        _filename(item, "operator resource")
    if parts[-1].casefold().endswith(("asset-plan.json", ".opcapsule", ".opgraph", ".opmail", ".eml")):
        raise ValueError("Unexpected operator resource")


def snapshot(payload, entry):
    prefix = directory(entry) + "/"
    material = {name: payload[name] for name in _NOTICES if name in payload}
    for name, raw in payload.items():
        if not name.startswith(prefix):
            continue
        relative = name[len(prefix):]
        if relative in _NOTICES or relative.partition("/")[0] in _DIRECTORIES:
            _name(relative)
            material[relative] = raw
    return material


def manifest(key, pair, material):
    metadata, source = pair
    files = {}
    seen = set()
    for path, raw in sorted(material.items()):
        _name(path)
        if path.casefold() in seen or not isinstance(raw, bytes):
            raise ValueError("Ambiguous package material")
        seen.add(path.casefold())
        if path == "operator.md":
            from .documentation import check
            check(key, metadata, raw.decode("utf-8"), {})
        if b"asset-plan/" in raw or b'"asset-plan.json"' in raw or re.search(
                rb'"(?:url|urls|sources)"\s*:\s*(?:\[\s*)?"https?://', raw, re.I):
            raise ValueError("Acquisition instructions cannot accompany a capsule")
        files[path] = {"bytes": len(raw), "sha256": sha256(raw).hexdigest(), "base64": b64encode(raw).decode()}
    return {"operator": operator_ref(key), "entry": source.entry if isinstance(source, SourceTree) else "operator.py",
            "callable": "run", "declaration_sha256": sha256(canonical(metadata)).hexdigest(),
            "source_sha256": source_digest(source), "files": files}


def read(key, pair, document):
    try:
        material = {path: b64decode(value["base64"], validate=True) for path, value in document["files"].items()}
        if canonical(manifest(key, pair, material)) != canonical(document):
            raise ValueError("Mismatched operator build manifest")
        return material
    except (KeyError, TypeError, AttributeError, RecursionError) as error:
        raise ValueError("Invalid operator build manifest") from error
