"""Project installed operators onto files under docs/protocol/{operator-library,asset-plan}.md."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from ..graphs.bindings import _identity, reference_key
from ..libraries.installer import _installed_manifest, resolve_library
from ..libraries.manifest import LibraryError, operator_declaration, validate_library_name, validate_library_version
from ..libraries.package import WHEEL_DIST
from . import local_files, official, plan
from .errors import AssetError
from .manifest import strict_loads
from .media import guess_media_type
from .sources import declared_size, entry_sources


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


def _project(declaration, entries, *, frozen=False):
    """A packaged plan can supply a location, never another requirement."""
    files = {item["id"]: item for item in declaration["assets"]}
    if {entry["id"] for entry in entries} != files.keys():
        raise _conflict()
    result = {}
    for name, item in files.items():
        matches = [entry for entry in entries if entry["id"] == name]
        if frozen:
            matches = [entry for entry in matches if entry["platform"] == "any"]
        elif any(entry["platform"] != "any" for entry in matches):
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
        if frozen and len(sources) != len(entry.get("sources") or ()) + len(entry.get("urls") or ()):
            raise _conflict()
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
            if frozen or checked not in normalized:
                normalized.append(checked)
        if frozen:
            validate_sources(item, {**local_files._entry(item, item["mount"]), "sources": normalized}, frozen=True)
        result[name] = size, normalized
    return result


def _projections(library, metadata, available, documents, *, frozen=False):
    release = library["name"], library["version"]
    for union, document in documents:
        origin = document["source"]
        if origin["type"] == "operator" and origin.keys() == {"type", "operator"}:
            mapping = {(*release, origin["operator"]): document["entries"]}
        elif (origin["type"] == "library" and union
              and origin.keys() <= {"type", "library_id", "library_version"}
              and origin.get("library_id", release[0]) == release[0]
              and origin.get("library_version", release[1]) == release[1]
              and isinstance(document.get("operators"), dict)):
            by_key = {"@".join([entry["id"], entry["platform"], entry["version"]]): entry
                      for entry in document["entries"]}
            mapping = {}
            for identifier, refs in document["operators"].items():
                if len(refs) != len(set(refs)):
                    raise _conflict()
                mapping[(*release, identifier)] = [by_key[key] for key in refs]
            if any(record["assets"] and full not in mapping for full, record in metadata.items()):
                raise _conflict()
        else:
            raise _conflict()
        if mapping.keys() - available:
            raise _conflict()
        for full in sorted(metadata.keys() & mapping.keys()):
            for identifier, (size, alternatives) in _project(metadata[full], mapping[full], frozen=frozen).items():
                yield full, identifier, size, alternatives


def _merge(sources, identifier, size, alternatives):
    values = sources.setdefault(identifier, {})
    if size is not None and values.setdefault("size", size) != size:
        raise _conflict()
    for source in alternatives:
        choices = values.setdefault("sources", [])
        if source not in choices:
            choices.append(source)


def _packaged_sources(root, library, selected, available):
    union = root / plan.OPERATOR_PLAN_NAME
    paths = plan.library_operator_plans(root)
    if union.is_file():
        paths.append(union)
    metadata = {key: record[0] for key, record in selected.items()}
    documents = ((path == union, plan.load_plan(path)) for path in paths)
    sources = {}
    for _, identifier, size, alternatives in _projections(library, metadata, available, documents):
        _merge(sources, identifier, size, alternatives)
    return sources


def snapshot_sources(payload, library, snapshot, requested):
    """Project the same verified wheel bytes as the selected source, without reopening the installation."""
    available = {_identity(item): item for item, _, _ in snapshot}
    metadata = {key: item for key, item in available.items() if requested is None or key in requested}
    if not metadata:
        return {}

    # Read each current operator's own instructions at its verified entry path.
    # The historical scan below also understands old library-wide plans.
    from ..capsules import validation

    if any(path.endswith("/validation.json") for path in payload):
        return {_identity(item): validation.asset_sources(item, validation.companions(payload, entry))
                for item, entry, _ in snapshot if _identity(item) in metadata}

    def documents():
        union = plan.OPERATOR_PLAN_NAME
        paths = sorted(path for path in payload if path.endswith(union) and path != union
                       and not {".git", "build", "dist"}.intersection(path.split("/")))
        if union in payload:
            paths.append(union)
        for path in paths:
            document = strict_loads(payload[path])
            origin = document.get("source") if isinstance(document, dict) else None
            if isinstance(origin, dict) and origin.get("type") == "operator":
                key = library["name"], library["version"], origin.get("operator")
                if not isinstance(key[2], str) or key not in available:
                    raise _conflict()
                if key not in metadata:
                    continue
            yield path == union, plan.validate_plan(document)

    result = {name: {} for name in metadata}
    for full, identifier, size, alternatives in _projections(library, metadata, available.keys(), documents(), frozen=True):
        _merge(result[full], identifier, size, alternatives)
    return result


def combine_sources(catalog, projections):
    """Preserve each operator's mirror priority in deterministic implementation order."""
    sources, declarations = {}, {}
    for key in sorted(projections):
        for item in catalog[key][0]["assets"]:
            identifier = item["id"]
            if declarations.setdefault(identifier, item) != item:
                raise _conflict()
            if identifier in projections[key]:
                entry = projections[key][identifier]
                _merge(sources, identifier, entry.get("size"), entry["sources"])
    for identifier, entry in sources.items():
        item = declarations[identifier]
        validate_sources(item, {**local_files._entry(item, item["mount"]), **entry}, frozen=True)
    return sources


def standalone_selection(operators, creator):
    from ..capsules import validation

    per_operator = {key: validation.asset_sources(pair[0], operators.companions[key])
                    for key, pair in operators.items()}
    sources = combine_sources(operators, per_operator)
    # Retain the local-only shape for historical workspace links. Downloads
    # need the same provenance check as any packaged asset plan.
    library = None
    if any(any(item["kind"] != "local" for item in spec["sources"]) for spec in sources.values()):
        name, version, _ = next(iter(operators))
        library = {"name": name, "version": version}
    return local_files.selection(operators, creator, library=library, sources=sources)


def selection(folder, manifest, names, creator, *, standalone=None):
    from ..graphs.bindings import validate_declaration

    library = manifest["library"]
    requested = list(names)
    catalog = {item["id"]: item for item in manifest["operators"]}
    supplemental = {key[2]: pair for key, pair in (standalone or {}).items()
                    if key[:2] == (library["name"], library["version"]) and key[2] not in catalog}
    if (not requested or not all(isinstance(name, str) for name in requested)
            or len(requested) != len(set(requested)) or set(requested) - catalog.keys() - supplemental.keys()
            or not catalog.keys() & set(requested)):
        raise AssetError("operator_not_found", "Select distinct installed operators from this library")
    selected = {}
    for name in sorted(catalog.keys() & set(requested)):
        record = operator_declaration(catalog[name], library)
        validate_declaration(record)
        selected[_identity(record)] = (record, None)
    available = {(library["name"], library["version"], identifier) for identifier in catalog}
    sources = _packaged_sources(Path(folder), library, selected, available)
    # The package may declare download sources only for its own operators.
    for name in sorted(supplemental.keys() & set(requested)):
        record, code = supplemental[name]
        validate_declaration(record)
        key = _identity(record)
        selected[key] = (record, code)
        if key in getattr(standalone, "companions", {}):
            from ..capsules import validation

            for identifier, spec in validation.asset_sources(record, standalone.companions[key]).items():
                _merge(sources, identifier, spec.get("size"), spec["sources"])
    return local_files.selection(selected, creator, library=library, sources=sources)


def installed_selection(data, name, version, names, creator):
    try:
        entry = resolve_library(data, name, version=version)
        folder = Path(entry["path"]) / WHEEL_DIST / name
        manifest = _installed_manifest(entry)
        if names is None:
            names = [operator["id"] for operator in manifest["operators"]]
        standalone = None
        if name == "tables" and set(names) - {item["id"] for item in manifest["operators"]}:
            from ..analysis import _catalog

            standalone = _catalog()
        document = selection(folder, manifest, names, creator, standalone=standalone)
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
        name = validate_library_name(source.get("library_id"))
        version = validate_library_version(source.get("library_version"))
        implementations = source["implementations"]
        if (source.get("packaged") is True and implementations
                and all(reference_key(ref)[:2] == (name, version) for ref in implementations.values())):
            return
    except (LibraryError, KeyError, ValueError, TypeError, AttributeError):
        pass
    raise AssetError("asset_plan_invalid", "Expected a concrete library selection")


def validate_sources(item, entry, *, frozen=False, allow_absolute=False):
    if frozen and (not isinstance(entry, dict) or ("size" in entry and type(entry["size"]) is not int)):
        raise _conflict()
    sources = entry.get("sources")
    if frozen:
        if not isinstance(sources, list) or not sources:
            raise _conflict()
        for index, source in enumerate(sources):
            if not isinstance(source, dict) or source in sources[:index]:
                raise _conflict()
            value = source.get("path") if source.get("kind") == "local" else source.get("url")
            if (not isinstance(value, str) or (source.get("kind") == "https" and (
                    not value.startswith("https://") or "?" in value or "#" in value))
                    or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)):
                raise _conflict()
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
        local_files.validate_path(source["path"], allow_absolute=allow_absolute)


def source_choices(document):
    """Local filenames can be edited. Every download must remain explicitly declared."""
    return {entry["id"]: (entry.get("size"), [s["url"] for s in entry["sources"] if s["kind"] == "https"])
            for entry in document["entries"]}


def check_provenance(data, document):
    source = document["source"]
    validate_origin(source)
    operators = [ref["operator_id"] for ref in source["implementations"].values()]
    approved = None
    if source["library_id"] == "tables":
        from ..analysis import _TABLE_VERSION, _available, _catalog

        if source["library_version"] == _TABLE_VERSION:
            requested = {("tables", _TABLE_VERSION, name) for name in operators}
            standalone = _catalog()
            _, installed, conflicts = _available(data, standalone, requested=requested)
            if requested & conflicts:
                raise _conflict()
            if requested <= standalone.keys() and not requested.intersection(installed):
                from ..capsules.frozen import Operators

                subset = Operators({key: standalone[key] for key in requested})
                subset.companions = {key: standalone.companions[key] for key in requested}
                approved = standalone_selection(subset, document.get("created_by"))
    if approved is None:
        approved = installed_selection(data, source["library_id"], source["library_version"],
                                       operators, document.get("created_by"))
    if (approved["source"] != source or approved["operators"] != document["operators"]
            or source_choices(approved) != source_choices(document)):
        raise _conflict()
    return approved


def _download(entry, addresses, target, limit):
    import os
    import ssl

    import httpx

    from .download import Downloader

    bundle = os.environ.get("OPERONSI_ASSET_CA_BUNDLE")
    verify = ssl.create_default_context(cafile=bundle) if bundle else True
    with httpx.Client(verify=verify, timeout=30, trust_env=False, follow_redirects=False) as client:
        def open_declared(url, headers=None):
            # The downloader calls this for each redirect, including same-host redirects.
            if url not in addresses:
                raise AssetError("asset_url_rejected", "Unapproved download location")
            return official.open_response(client, entry, url, {"Accept-Encoding": "identity", **(headers or {})})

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
                         "media_type": media_type, "path": str(path)})
    return rows
