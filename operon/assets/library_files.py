"""Project installed operators onto files under docs/protocol/{operator-library,asset-plan}.md."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from ..libraries.installer import _installed_manifest, resolve_library
from ..libraries.manifest import LibraryError, operator_declaration, validate_library_name, validate_library_version
from ..libraries.package import WHEEL_DIST
from . import local_files, plan
from .errors import AssetError
from .media import guess_media_type
from .sources import declared_size, entry_sources


def _operator(library, name):
    return name if "." in name else f"{library}.{name}"


def _conflict():
    return AssetError("asset_plan_conflict", "Packaged sources differ from the operator's file requirements")


def _url(address):
    try:
        parts = urlsplit(address)
        if (parts.scheme == "https" and parts.hostname and parts.username is None and parts.password is None
                and not parts.fragment and not any(c.isspace() for c in address)
                and "\\" not in address and parts.port != 0):
            return address
    except (ValueError, TypeError):
        pass
    raise AssetError("asset_url_rejected", "Expected a declared HTTPS file source")


def _check_size(item, size):
    selector = item["selector"]
    if size is not None and (type(size) is not int or size < selector.get("min_bytes", 0)
                             or size > selector.get("max_bytes", size)):
        raise _conflict()


def _source(item, raw):
    if raw.get("sha256") not in (None, item["selector"]["sha256"]) or raw.get("unpack", "none") != "none":
        raise _conflict()
    kind = plan.source_kind(raw)
    if kind == "local" and raw.get("mode", "link") in ("hardlink", "link") and "url" not in raw:
        return {"kind": "local", "mode": "hardlink", "path": raw["path"]}
    if kind in ("http", "https") and "path" not in raw and "mode" not in raw:
        return {"kind": "https", "url": _url(raw["url"])}
    raise _conflict()


def _project(declaration, entries):
    """A packaged plan can supply a location, never another requirement."""
    files = {item["id"]: item for item in declaration["assets"]}
    if {entry["id"] for entry in entries} != files.keys():
        raise _conflict()
    result = {}
    for name, item in files.items():
        matches = [entry for entry in entries if entry["id"] == name]
        if any(entry["platform"] != "any" for entry in matches):
            host = plan._host_platform()
            matches = [entry for entry in matches if entry["platform"] == host] or [
                entry for entry in matches if entry["platform"] == "any"]
        if len(matches) != 1:
            raise _conflict()
        entry, = matches
        if (entry["kind"] != "resource" or entry["unpack"] != "none" or entry.get("requires")
                or entry.get("sha256") not in (None, item["selector"]["sha256"])):
            raise _conflict()
        sources = entry_sources(entry)
        sizes = {source["size"] for source in sources if "size" in source}
        size = declared_size(entry)
        if size is not None:
            sizes.add(size)
        if len(sizes) > 1:
            raise _conflict()
        size = next(iter(sizes), None)
        _check_size(item, size)
        normalized = []
        for source in sources:
            checked = _source(item, source)
            if checked not in normalized:
                normalized.append(checked)
        result[name] = size, normalized
    return result


def _packaged_sources(root, library, selected):
    name = library["name"]
    union = root / plan.OPERATOR_PLAN_NAME
    paths = plan.library_operator_plans(root)
    if union.is_file():
        paths.append(union)
    metadata = {key[0]: record[0] for key, record in selected.items()}
    sources = {}
    for path in paths:
        document = plan.load_plan(path)
        origin = document["source"]
        if origin["type"] == "operator":
            mapping = {_operator(name, origin["operator"]): document["entries"]}
        elif (origin["type"] == "library" and path == union
              and origin.get("name", name) == name
              and origin.get("library_version", library["version"]) == library["version"]
              and isinstance(document.get("operators"), dict) and "files" not in origin):
            by_key = {"@".join([entry["id"], entry["platform"], entry["version"]]): entry
                      for entry in document["entries"]}
            mapping = {}
            for short, refs in document["operators"].items():
                full = _operator(name, short)
                if full in mapping or len(refs) != len(set(refs)):
                    raise _conflict()
                mapping[full] = [by_key[key] for key in refs]
            if any(record["assets"] and full not in mapping for full, record in metadata.items()):
                raise _conflict()
        else:
            raise _conflict()
        for full in sorted(metadata.keys() & mapping.keys()):
            for identifier, (size, alternatives) in _project(metadata[full], mapping[full]).items():
                values = sources.setdefault(identifier, {})
                if size is not None and values.setdefault("size", size) != size:
                    raise _conflict()
                for source in alternatives:
                    choices = values.setdefault("sources", [])
                    if source not in choices:
                        choices.append(source)
    return sources


def selection(folder, manifest, names, creator):
    from ..graphs.bindings import validate_declaration

    library = manifest["library"]
    requested = [_operator(library["name"], name) for name in names]
    catalog = {item["name"]: item for item in manifest["operators"]}
    if not requested or len(requested) != len(set(requested)) or set(requested) - catalog.keys():
        raise AssetError("operator_not_found", "Select distinct installed operators from this library")
    selected = {}
    for name in sorted(requested):
        record = operator_declaration(catalog[name])
        validate_declaration(record)
        selected[name, record["version"]] = (record, None)
    sources = _packaged_sources(Path(folder), library, selected)
    return local_files.selection(selected, creator, library=library, sources=sources)


def installed_selection(data, name, version, names, creator):
    try:
        entry = resolve_library(data, name, version=version)
        folder = Path(entry["path"]) / WHEEL_DIST / name
        manifest = _installed_manifest(entry)
        if names is None:
            names = [operator["name"] for operator in manifest["operators"]]
        document = selection(folder, manifest, names, creator)
        _installed_manifest(entry)  # Check the same payload after reading its source plans.
        return document
    except LibraryError as exc:
        code = exc.code
        if code == "library_version_unavailable" and exc.detail.get("available") == []:
            code = "library_not_installed"
        raise AssetError(code, "Selected operator library is unavailable") from exc
    except (OSError, ValueError, KeyError) as exc:
        raise AssetError("asset_plan_invalid", "Cannot read the selected library's file sources") from exc


def validate_origin(source):
    try:
        name = validate_library_name(source.get("name"))
        validate_library_version(source.get("library_version"))
        if name != "tables" and all(full.startswith(name + ".") for full in source["implementations"]):
            return
    except LibraryError:
        pass
    raise AssetError("asset_plan_invalid", "Expected a concrete library selection")


def validate_sources(item, entry):
    sources = entry.get("sources")
    expected = local_files._entry(item, item["mount"])
    if "size" in entry:
        _check_size(item, entry["size"])
        expected["size"] = entry["size"]
    if (not sources or entry != {**expected, "sources": sources}
            or any(source != _source(item, source) for source in sources)):
        raise _conflict()
    local = [source for source in sources if source.get("kind") == "local"]
    if len(local) > 1:
        raise _conflict()
    for source in local:
        local_files.validate_path(source["path"])


def source_choices(document):
    """Local filenames can be edited. Every download must remain explicitly declared."""
    return {entry["id"]: (entry.get("size"), [s.get("url") for s in entry["sources"]])
            for entry in document["entries"]}


def check_provenance(data, document):
    source = document["source"]
    approved = installed_selection(data, source["name"], source["library_version"],
                                   list(document["operators"]), document.get("created_by"))
    if (approved["source"] != source or approved["operators"] != document["operators"]
            or source_choices(approved) != source_choices(document)):
        raise _conflict()


def _download(entry, addresses, target, limit):
    import os
    import ssl

    import httpx

    from .download import Downloader

    bundle = os.environ.get("OPERON_ASSET_CA_BUNDLE")
    verify = ssl.create_default_context(cafile=bundle) if bundle else True
    with httpx.Client(verify=verify, timeout=30, trust_env=False, follow_redirects=False) as client:
        def open_declared(url, headers=None):
            # The downloader calls this for each redirect, including same-host redirects.
            if url not in addresses:
                raise AssetError("asset_url_rejected", "Unapproved download location")
            request = client.build_request("GET", url, headers={"Accept-Encoding": "identity", **(headers or {})})
            return client.send(request, stream=True)

        transfer = Downloader(opener=open_declared, retries=0, max_bytes=limit)
        try:
            transfer.download({**entry, "urls": [{"url": url} for url in addresses]}, target, resume=False)
        except AssetError as exc:
            raise AssetError(exc.code, "Cannot retrieve the selected file") from None
        except httpx.HTTPError:
            raise AssetError("asset_unreachable", "Cannot retrieve the selected file") from None


def stage_downloads(missing, folder, local, max_bytes, budget_bytes):
    """Prepare a batch for a single atomic registration in the local file library."""
    from . import blob_store
    from .download import MAX_DEFAULT_BYTES

    sizes = {digest: row["size"] for digest, row in local.items()}
    by_digest = {}
    for item, entry in missing:
        selector = item["selector"]
        digest = selector["sha256"]
        by_digest.setdefault(digest, []).append((item, entry))
        sizes[digest] = max(sizes.get(digest, 0), entry.get("size", selector.get("min_bytes", 0)))
    if ((max_bytes is not None and any(size > max_bytes for size in sizes.values()))
            or (budget_bytes is not None and sum(sizes.values()) > budget_bytes)):
        raise AssetError("asset_over_budget", "Selected files exceed the allowed bytes")
    rows = []
    for digest, group in by_digest.items():
        item, entry = group[0]
        caps = [MAX_DEFAULT_BYTES]
        if max_bytes is not None:
            caps.append(max_bytes)
        if budget_bytes is not None:
            caps.append(budget_bytes - sum(sizes.values()) + sizes[digest])
        urls = []
        for requirement, target in group:
            if "max_bytes" in requirement["selector"]:
                caps.append(requirement["selector"]["max_bytes"])
            for source in target["sources"]:
                if source["kind"] == "https" and source["url"] not in urls:
                    urls.append(source["url"])
        if digest in local:
            path = Path(local[digest]["path"])
            sizes[digest] = local[digest]["size"]
            media_type = local[digest]["media_type"]
        else:
            path = folder / digest if folder is not None else None
            if path is not None:
                _download(entry, urls, path, min(caps))
                sizes[digest] = path.stat().st_size
            media_type = guess_media_type(item["mount"]) or "application/octet-stream"
        for requirement, target in group:
            if path is not None:
                blob_store.check_selector(requirement["selector"], sizes[digest], media_type)
            rows.append({"requirement_id": target["id"], "sha256": digest, "size": sizes[digest],
                         "media_type": media_type, "path": str(path), "placement": target["placement"]})
    return rows
