"""File sources for docs/protocol/asset-plan.md."""

from __future__ import annotations

import urllib.parse
from typing import Any, Mapping

from . import official
from .errors import AssetError
from .plan import source_kind


def declared_size(entry: Mapping[str, Any]) -> int | None:
    """Old unresolved operator entries used the pair {sha256: null, size: 0}."""
    size = entry.get("size")
    if size == 0 and "sha256" in entry and entry["sha256"] is None:
        return None
    return size


def entry_sources(entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    sources = list(entry.get("sources") or ())
    for item in entry.get("urls") or ():
        source = {"kind": "http", **item}
        if source not in sources:
            sources.append(source)
    return sources


def _file_name(source):
    raw = source.get("path")
    if source_kind(source) == "local":
        return str(raw or "").replace(chr(92), "/").rstrip("/").rsplit("/", 1)[-1]
    if raw:
        return str(raw)
    path = urllib.parse.urlsplit(source.get("url") or "").path
    name = urllib.parse.unquote(path.rsplit("/", 1)[-1]) or "download.bin"
    return "".join(ch if ch.isalnum() or ch in "._-+~" else "_" for ch in name)


def file_groups(entry: Mapping[str, Any], *, single_file=False) -> dict[str, list[dict[str, Any]]]:
    """Mirrors of a file share its name. Each distinct file is required."""
    groups: dict[str, list[dict[str, Any]]] = {}
    sources = entry_sources(entry)
    if sources and (single_file or official.same_artifact(entry, sources)):
        # A single declared artifact may have differently named mirrors.
        first = next((s for s in sources if source_kind(s) == "https"), sources[0])
        return {_file_name(first): sources}
    for source in sources:
        name = _file_name(source)
        if not name:
            raise AssetError("asset_path_denied", "Missing asset filename")
        groups.setdefault(name, []).append(source)
    if len({key.casefold() for key in groups}) != len(groups):
        raise AssetError("asset_plan_conflict", "Multiple files share a transfer path")
    return groups


def supply_files(entry, *, layout=None, single_file=False):
    """Return downloads and local-only files without reading any local source."""
    downloads, links = [], []
    groups = file_groups(entry, single_file=single_file)
    for name, sources in groups.items():
        key = entry["id"], entry.get("platform", "any"), entry.get("version", "")
        item = {"entry": key[0], "path": name, "directory": key[0] if layout is None else layout[key],
                "platform": key[1], "version": key[2]}
        for field in ("sha256", "size"):
            values = [s[field] for s in sources if s.get(field) is not None]
            if len(set(values)) > 1:
                if field == "sha256":
                    raise AssetError("asset_plan_conflict", "Mirrors disagree on the file digest")
                item["mirror_size_mismatch"] = True
            declared = declared_size(entry) if field == "size" else entry.get(field)
            if len(groups) > 1:
                declared = None
            if declared is not None and values and declared != values[0]:
                raise AssetError("asset_plan_conflict", f"Source {field} differs from entry")
            item[field] = values[0] if values else declared
        urls = list(dict.fromkeys(s["url"] for s in sources
                                  if source_kind(s) != "local" and s.get("url")))
        if urls:
            item["url"] = urls[0]
            if len(urls) > 1:
                item["mirrors"] = urls[1:]
            downloads.append(item)
        elif local := [s for s in sources if source_kind(s) == "local"]:
            links.append({**item, "sources": local})
        else:
            raise AssetError("asset_source_missing", f"{entry['id']}: no usable source")
    return downloads, links
