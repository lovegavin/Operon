"""Install the bytes a plan names.

Sources are tried strictly in plan order.  local sources are attached with
the cheapest safe mode (symlink, then hardlink, then copy) unless the caller
pins ``link`` or ``copy``; the mode that was actually used is recorded in the
store index.  http sources are downloaded and checked against the entry
digest before materialize unpacks them.  rsync/scp/git cannot be executed
here: they surface as ``transport_unavailable`` instead of silently doing
nothing.

A successful install also records a small readiness cache under
``<store>/asset-plans/readiness/<plan_id>.json``.  The cache is keyed by the
plan's content id and never rewrites the plan itself, so ``plan_id`` stays
stable across installs.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .download import Downloader
from .errors import AssetError
from .integrity import verify_entry
from .materialize import _file_sha256, materialize, publish_staged, tree_sha256
from .plan import STATUS_READY, source_kind, validate_plan
from .store import AssetStore

TRANSPORT_TYPES = {"rsync", "scp", "git"}
MODES = ("auto", "link", "copy")
READINESS_SCHEMA = "asset-readiness/1"
READINESS_DIR = "readiness"


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fail(message: str, code: str = "asset_install_failed") -> AssetError:
    return AssetError(code, message)


def _hardlink_tree(source: Path, target: Path) -> None:
    target.mkdir(parents=True)
    for root, directories, files in os.walk(source):
        relative = Path(root).relative_to(source)
        (target / relative).mkdir(parents=True, exist_ok=True)
        for name in files:
            os.link(Path(root) / name, target / relative / name)


def _copy(source: Path, target: Path, *, directory: bool) -> None:
    if directory:
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)


def _link(source: Path, target: Path, *, directory: bool = False,
          mode: str = "auto") -> str:
    """Attach ``target`` to ``source`` with the requested fallback policy."""

    if mode not in MODES:
        raise _fail(f"unknown install mode {mode!r}", "asset_install_mode")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        raise _fail(f"install target already exists: {target}")
    if mode in ("auto", "link"):
        try:
            os.symlink(source, target, target_is_directory=directory)
            return "symlink"
        except (OSError, NotImplementedError):
            pass
        try:
            if directory:
                _hardlink_tree(source, target)
            else:
                os.link(source, target)
            return "hardlink"
        except OSError as error:
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            if mode == "link":
                raise _fail(f"cannot link {source} into the store: {error}",
                            "asset_link_unavailable") from error
    if mode == "link":
        raise _fail(f"cannot link {source} into the store", "asset_link_unavailable")
    try:
        _copy(source, target, directory=directory)
    except OSError as error:
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        raise _fail(f"cannot copy {source} into the store: {error}") from error
    return "copy"


def _same_tree(left: Path, right: Path) -> bool:
    """Return True when two directory trees contain the same hard-linked files."""

    try:
        left_files = sorted(item.relative_to(left) for item in left.rglob("*")
                            if item.is_file())
        right_files = sorted(item.relative_to(right) for item in right.rglob("*")
                             if item.is_file())
        if left_files != right_files:
            return False
        return all(os.path.samefile(left / item, right / item) for item in left_files)
    except OSError:
        return False


def _pinned_entry(entry, source):
    result = dict(entry)
    for field in ("sha256", "size"):
        value = source.get(field)
        if value:
            if entry.get(field) and entry[field] != value:
                raise _fail(f"{entry['id']}: source {field} differs from plan", "asset_signature_invalid")
            result[field] = value
    return result


def _install_local(entry: Mapping[str, Any], store: AssetStore,
                   source: Mapping[str, Any], base_dir: Path,
                   force: bool = False, mode: str = "auto") -> tuple[Path, str, str]:
    raw = Path(str(source["path"])).expanduser()
    origin = (raw if raw.is_absolute() else base_dir / raw).resolve()
    if not origin.exists():
        raise _fail(f"local source is missing: {origin}", "asset_source_missing")
    pinned = _pinned_entry(entry, source)
    target = store.entry_path(entry)
    if not origin.is_file() and not origin.is_dir():
        raise _fail("a regular file or directory is required", "asset_kind_mismatch")
    if origin.is_relative_to(target.absolute()) or target.absolute().is_relative_to(origin):
        raise _fail("the source and installation must be separate", "asset_link_invalid")
    if entry.get("unpack", "none") != "none":
        materialize(pinned, origin, store, index=store.index, force=force)
        return target, "materialize", str(origin)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".install-", dir=target.parent) as folder:
        staged = Path(folder) / "item"
        actual_mode = _link(origin, staged, directory=origin.is_dir(), mode=mode)
        if actual_mode in ("symlink", "hardlink"):
            matches = (_same_tree(staged, origin) if origin.is_dir() and actual_mode == "hardlink"
                       else os.path.samefile(staged, origin))
            if not matches:
                raise _fail(f"linked entry does not resolve to its source: {target}", "asset_link_mismatch")
        AssetStore.ensure_clean(staged)
        actual = tree_sha256(staged) if staged.is_dir() else _file_sha256(staged)
        size = _local_source_size(staged)
        if ((pinned.get("sha256") and actual != pinned["sha256"])
                or (pinned.get("size") and size != pinned["size"])):
            raise _fail(f"{entry['id']}: local source differs from plan", "asset_signature_invalid")
        with publish_staged(store, staged, target, force):
            if actual_mode == "copy":
                AssetStore.mark_readonly(target)
                AssetStore.assert_readonly(target)
            store.register({**entry, "sha256": actual, "size": size}, tree_sha256=actual,
                           metadata={"actual_mode": actual_mode, "link_target": str(origin),
                                     "source_type": "local", "content_sha256": actual})
    return target, actual_mode, str(origin)


def _install_http(entry: Mapping[str, Any], store: AssetStore, source: Mapping[str, Any],
                  *, manifest: Mapping[str, Any] | None,
                  downloader: Downloader,
                  force: bool = False,
                  digests: dict[str, str] | None = None) -> Path:
    download_entry = _pinned_entry(entry, source)
    declared = download_entry.get("sha256")
    # A plan may omit sha256 and size entirely: the stream is then capped only
    # by the downloader budget and the observed digest/size are recorded.
    store.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="asset-download-", dir=store.root) as temporary:
        archive = Path(temporary) / f"{entry['id']}-{entry['version']}"
        downloader.download(download_entry, archive, manifest=manifest, url=source["url"],
                            unverified=not declared)
        materialize(download_entry, archive, store, index=store.index, force=force)
        if not declared and digests is not None:
            digests[source["url"]] = _file_sha256(archive)
    return store.entry_path(entry)


def _rank_sources(entry: Mapping[str, Any], sources: list[dict[str, Any]],
                  base: Path, transport: Any,
                  manifest: Mapping[str, Any] | None) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Probe every source and put reachable ones first, fastest first."""

    import time

    if not hasattr(transport, "probe"):
        # Test doubles and legacy downloaders do not probe; keep declaration order.
        return [(source, {"reachable": True}) for source in sources]
    ranked: list[tuple[bool, float, int, dict[str, Any], dict[str, Any]]] = []
    for index, source in enumerate(sources):
        kind = source_kind(source)
        if kind not in ("local", "http", "https"):
            ranked.append((False, 0.0, index, source,
                           {"reachable": False, "code": "transport_unavailable"}))
            continue
        started = time.monotonic()
        record = _probe_source(source, base, transport, manifest)
        ranked.append((bool(record.get("reachable")), time.monotonic() - started,
                       index, source, record))
    ranked.sort(key=lambda item: (not item[0], item[1], item[2]))
    return [(item[3], item[4]) for item in ranked]


def _entry_sources(entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    sources = list(entry.get("sources") or ())
    if not sources and entry.get("urls"):
        sources = [{"kind": "http", "url": item["url"],
                    "sha256": item.get("sha256"), "size": item.get("size")}
                   for item in entry["urls"]]
    return sources


def _source_file_name(source: Mapping[str, Any]) -> str:
    """Return the flat file name a source occupies inside one entry directory."""

    raw = source.get("path")
    if source_kind(source) == "local":
        text = str(raw or "")
        return text.replace(chr(92), "/").rstrip("/").rsplit("/", 1)[-1]
    if raw:
        return str(raw)
    from .fetch import _basename

    return _basename(str(source.get("url") or ""))


def _file_set_sources(entry: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Group a library-plan entry's sources by file name.

    Library asset plans describe one entry as several required files, with
    several mirror sources per file. The ordinary install path treats sources
    as alternatives for one payload, so library deployments need this grouping.
    """

    groups: dict[str, list[dict[str, Any]]] = {}
    for source in _entry_sources(entry):
        if not isinstance(source, dict):
            continue
        name = _source_file_name(source)
        if name:
            groups.setdefault(name, []).append(source)
    return groups


def _file_set_declared_size(entry: Mapping[str, Any]) -> int | None:
    """Declared bytes for all required files of one library asset entry."""

    if entry.get("size") is not None:
        return int(entry["size"])
    total = 0
    seen = False
    for group in _file_set_sources(entry).values():
        sizes = [int(item["size"]) for item in group if item.get("size") is not None]
        if sizes:
            total += max(sizes)
            seen = True
    return total if seen else None


def _install_file_set(entry: Mapping[str, Any], store: AssetStore,
                      base: Path, transport: Any,
                      manifest: Mapping[str, Any] | None, *,
                      force: bool, mode: str) -> tuple[Path, str, str, int]:
    """Attach every distinct file named by a multi-file library entry."""

    groups = _file_set_sources(entry)
    if not groups:
        raise _fail(f"{entry['id']} declares no installable file", "asset_source_missing")
    target = store.entry_path(entry)
    chosen: dict[str, Path] = {}
    for name, sources in groups.items():
        if name in (".", "..") or Path(name).name != name or chr(92) in name:
            raise _fail("invalid file set name", "asset_schema_invalid")
        ranked = _rank_sources(entry, sources, base, transport, manifest)
        failure: dict[str, Any] | None = None
        for source, probed in ranked:
            kind = source_kind(source)
            if kind != "local":
                failure = {"type": kind or "unknown", "code": "asset_fetch_required",
                           "message": f"{entry['id']}/{name}: fetch this file first and pass --fetched-dir"}
                continue
            try:
                raw = Path(str(source.get("path", ""))).expanduser()
                origin = (raw if raw.is_absolute() else base / raw).resolve()
                if not origin.is_file():
                    raise _fail(f"local source is missing: {origin}", "asset_source_missing")
                digest = source.get("sha256")
                if digest is None and len(groups) == 1:
                    digest = entry.get("sha256")
                if ((digest and _file_sha256(origin) != digest)
                        or (source.get("size") and origin.stat().st_size != source["size"])):
                    raise AssetError("asset_signature_invalid",
                                     f"{entry['id']}/{name}: local source digest does not match the plan")
                chosen[name] = origin
                failure = None
                break
            except AssetError as error:
                failure = {"type": kind, "code": error.code, "message": str(error)}
        if name not in chosen:
            raise _fail(json.dumps({"id": entry["id"], "file": name,
                                    "error": failure}, ensure_ascii=False),
                        (failure or {}).get("code") or "asset_source_missing")

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".files-", dir=target.parent) as folder:
        staging = Path(folder) / "files"
        staging.mkdir()
        used_modes: set[str] = set()
        for name, origin in chosen.items():
            staged = staging / name
            used_modes.add(_link(origin, staged, directory=False, mode=mode))
        AssetStore.ensure_clean(staging)
        for name, alternatives in groups.items():
            member = staging / name
            digest, length = _file_sha256(member), member.stat().st_size
            if not any(s.get("sha256") in (None, digest) and s.get("size") in (None, 0, length)
                       for s in alternatives):
                raise _fail(f"{name} changed during installation", "asset_signature_invalid")
        digest = tree_sha256(staging)
        size = _local_source_size(staging)
        if ((entry.get("sha256") and digest != entry["sha256"])
                or (entry.get("size") and size != entry["size"])):
            raise _fail("file set differs from plan", "asset_signature_invalid")
        actual_mode = next(iter(used_modes)) if len(used_modes) == 1 else ",".join(sorted(used_modes))
        origin_summary = ",".join(str(path) for path in chosen.values())
        try:
            with publish_staged(store, staging, target, force):
                AssetStore.mark_readonly(target)
                store.register({**entry, "size": size}, tree_sha256=digest,
                               metadata={"actual_mode": actual_mode, "link_target": origin_summary,
                                         "source_type": "local", "content_sha256": digest, "layout": "files"})
        except OSError as error:
            raise _fail("Cannot publish the selected files", "asset_install_failed") from error
    return target, actual_mode, digest, size


def _local_source_size(path: Path) -> int:
    """Return the byte size of one local file or the files below a directory."""

    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def _probe_source(source: Mapping[str, Any], base: Path,
                  transport: Any, manifest: Mapping[str, Any] | None) -> dict[str, Any]:
    kind = source_kind(source)
    if kind == "local":
        raw = Path(str(source.get("path", ""))).expanduser()
        origin = (raw if raw.is_absolute() else base / raw).resolve()
        record: dict[str, Any] = {"kind": "local", "path": str(origin)}
        if not origin.exists():
            record.update(reachable=False, code="asset_source_missing")
            return record
        record.update(reachable=True, size=_local_source_size(origin))
        return record
    if kind in ("http", "https"):
        url = str(source.get("url") or "")
        record = {"kind": kind, "url": url}
        try:
            result = transport.probe(url, manifest)
        except AssetError as error:
            record.update(reachable=False, code=error.code)
            return record
        record.update(result)
        return record
    record = {"kind": kind or "unknown", "reachable": False,
              "code": "transport_unsupported"}
    locator = source.get("url") or source.get("path")
    if locator is not None:
        record["url"] = str(locator)
    return record


def probe_plan(plan: Mapping[str, Any], base_dir: str | os.PathLike[str] | None = None,
               transport: Any | None = None,
               manifest: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Probe every source of a validated plan without installing or downloading."""

    plan = validate_plan(plan)
    prober = Downloader() if transport is None else transport
    base = Path(base_dir) if base_dir is not None else Path.cwd()
    entries: list[dict[str, Any]] = []
    reachable = 0
    for entry in plan["entries"]:
        sources = [_probe_source(source, base, prober, manifest)
                   for source in _entry_sources(entry)]
        if any(source.get("reachable") for source in sources):
            reachable += 1
        entries.append({"id": entry["id"], "version": entry["version"],
                        "sources": sources})
    return {"plan_id": plan["plan_id"], "entries": entries,
            "summary": {"entries": len(entries), "reachable": reachable,
                        "missing": len(entries) - reachable}}


def _readiness_path(store_root: str | os.PathLike[str], plan_id: str) -> Path:
    return Path(store_root) / "asset-plans" / READINESS_DIR / f"{plan_id}.json"


def load_readiness(store_root: str | os.PathLike[str],
                   plan_id: str) -> dict[str, Any] | None:
    """Return the last successful install snapshot for ``plan_id``, if any."""

    path = _readiness_path(store_root, plan_id)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return document if isinstance(document, dict) else None


def forget_readiness(store_root: str | os.PathLike[str], plan_id: str) -> None:
    """Drop snapshots that describe superseded content under a stable id."""

    for suffix in ('.json', '.plan.json'):
        path = _readiness_path(store_root, plan_id).with_name(plan_id + suffix)
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            # Readiness is a cache; failure to remove it must not invalidate
            # an otherwise successful plan save.
            pass


def cache_plan(store_root: str | os.PathLike[str],
               plan: Mapping[str, Any]) -> Path:
    """Cache the installed plan so status works for file-only installs."""

    target = _readiness_path(store_root, plan["plan_id"]).with_name(
        f"{plan['plan_id']}.plan.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".plan-", dir=target.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(plan, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write(chr(10))
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def load_cached_plan(store_root: str | os.PathLike[str],
                     plan_id: str) -> dict[str, Any] | None:
    """Return the plan snapshot saved by the last successful install."""

    path = _readiness_path(store_root, plan_id).with_name(f"{plan_id}.plan.json")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return document if isinstance(document, dict) else None


def record_readiness(store_root: str | os.PathLike[str], plan: Mapping[str, Any],
                     result: Mapping[str, Any]) -> dict[str, Any]:
    """Persist the install outcome without touching the immutable plan."""

    entries = []
    skipped = [item for item in result.get("skipped") or ()
               if item.get("mode") == "existing"]
    for item in list(result.get("installed") or ()) + skipped:
        entries.append({"id": item.get("id"), "version": item.get("version"),
                        "path": item.get("path"), "mode": item.get("mode"),
                        "sha256": item.get("sha256")})
    document = {
        "schema": READINESS_SCHEMA,
        "plan_id": plan["plan_id"],
        "store": str(store_root),
        "checked_at": _timestamp(),
        "network_downloads": int(result.get("network_downloads") or 0),
        "entries": entries,
        "ready": len(entries) >= len(plan.get("entries") or ()),
    }
    cache_plan(store_root, plan)
    target = _readiness_path(store_root, plan["plan_id"])
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".readiness-", dir=target.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return document


def readiness_report(plan: Mapping[str, Any],
                     store_root: str | os.PathLike[str]) -> dict[str, Any]:
    """Combine the live store check with the cached install snapshot."""

    from .plan import prepare_store_plan

    prepared = prepare_store_plan(plan, store_root)
    return {
        "plan_id": plan["plan_id"],
        "status": prepared["status"],
        "store": str(store_root),
        "entries": prepared["entries"],
        "needs_assets": prepared["needs_assets"],
        "readiness": prepared.get("readiness"),
    }


def _strict_install_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Build a strict installable plan for a resolved capsule plan.

    Capsule plans name concrete runs, not installable store artifacts.  To use
    the same transactional installer we adapt each resolved requirement to a
    store entry.  The version is derived from the file/tree digest so two
    plans that use the same requirement id for different content never
    collide on one store target.
    """

    from .plan import finalize_plan

    entries: list[dict[str, Any]] = []
    for entry in plan["entries"]:
        target = Path(entry["path"])
        if not target.exists():
            raise AssetError("asset_source_missing", "resolved asset path is missing: " + str(target))
        digest = entry.get("sha256")
        if digest is None:
            try:
                digest = tree_sha256(target)
            except OSError as error:
                raise AssetError("asset_source_missing", "resolved asset path is unreadable: " + str(target)) from error
        source: dict[str, Any] = {
            "kind": "local",
            "path": str(target),
            "mode": "link",
            "size": entry["size"],
        }
        if entry.get("sha256"):
            source["sha256"] = entry["sha256"]
        item: dict[str, Any] = {
            "id": entry["requirement_id"],
            "version": "resolved-" + digest[:16],
            "kind": "resource",
            "platform": "any",
            "unpack": "none",
            "size": entry["size"],
            "sources": [source],
        }
        if entry.get("sha256"):
            item["sha256"] = entry["sha256"]
        entries.append(item)
    adapted = {
        "schema": "asset-plan/1",
        "source": {"type": "library", "name": "resolved-capsule"},
        "entries": entries,
    }
    return finalize_plan(adapted)


def _plan_with_fetched_sources(document: dict, destination: Path) -> dict:
    """Check every file against the original selection before publishing any entry."""
    from .fetch import _download_layout, _entry_files, _file_target
    from .plan import finalize_plan_edit

    destination = destination.resolve()
    entries = []
    layout = _download_layout(document["entries"])
    for entry in document["entries"]:
        files = _entry_files(entry, layout=layout)
        if not files:
            raise AssetError("asset_source_missing", f"{entry['id']}: no downloadable files")
        sources = []
        for item in files:
            target = _file_target(destination, item)
            if not target.is_file():
                raise AssetError("asset_source_missing", f"{entry['id']}/{item['path']}: missing file")
            size = target.stat().st_size
            if item.get("mirror_size_mismatch") or item.get("size") not in (None, size):
                raise AssetError("asset_size_mismatch", f"{entry['id']}/{item['path']}: unexpected size")
            digest = _file_sha256(target)
            if item.get("sha256") and digest != item["sha256"]:
                raise AssetError("asset_signature_invalid", f"{entry['id']}/{item['path']}: unexpected digest")
            sources.append({"kind": "local", "path": str(target), "size": size, "sha256": digest})
        size = sum(source["size"] for source in sources)
        if entry.get("size") and entry["size"] != size:
            raise AssetError("asset_size_mismatch", f"{entry['id']}: total size differs from the plan")
        entries.append({**entry, "size": size, "sources": sources})
    if not entries:
        raise AssetError("asset_plan_empty", "No files selected for deployment")
    return finalize_plan_edit({**document, "entries": entries}, document)


def install_plan(plan: Mapping[str, Any], store_root: str | os.PathLike[str], *,
                 manifest: Mapping[str, Any] | None = None,
                 downloader: Downloader | None = None,
                 base_dir: str | os.PathLike[str] | None = None,
                 force: bool = False, mode: str = "auto",
                 dry_run: bool = False,
                 max_bytes: int | None = None,
                 budget_bytes: int | None = None,
                 record_sha256: bool = False,
                 out_plan: str | os.PathLike[str] | None = None,
                 file_set: bool = False,
                 fetched_dir: str | os.PathLike[str] | None = None,
                 on_progress=None) -> dict[str, Any]:
    """Install every entry of a validated plan; never install without one.

    Entries that declare a size above *max_bytes* are recorded as skipped and
    are never downloaded.
    """

    original_plan: dict[str, Any] | None = None
    from .resolver import is_resolver_plan, validate_resolved
    if is_resolver_plan(plan):
        if fetched_dir is not None:
            raise AssetError("asset_plan_invalid", "Resolved requirements already identify local files")
        original_plan = validate_resolved(plan)
        unresolved = original_plan.get("unresolved") or ()
        if unresolved:
            identifiers = ", ".join(str(item.get("requirement_id", "?")) for item in unresolved)
            raise AssetError(
                "asset_unresolved",
                "capsule asset plan still has unresolved requirements: " + identifiers,
            )
        plan = _strict_install_plan(original_plan)
        file_set = False
    else:
        plan = validate_plan(plan)
        if "files" in plan["source"]:
            raise AssetError("permission_denied", "Deploy these files through the authenticated root")
        if fetched_dir is not None:
            original_plan = plan
            plan = _plan_with_fetched_sources(plan, Path(fetched_dir))

    def report(**event: Any) -> None:
        # Progress reporting is an observer. A broken observer must never turn
        # a successful installation into a failure or alter the asset store.
        if on_progress is not None:
            try:
                on_progress(event)
            except Exception:
                pass

    if mode not in MODES:
        raise _fail(f"unknown install mode {mode!r}", "asset_install_mode")
    store = AssetStore(store_root)
    transport = Downloader() if downloader is None else downloader
    base = Path(base_dir) if base_dir is not None else Path.cwd()
    installed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    planned: list[dict[str, Any]] = []
    recorded_digests: dict[str, str] = {}
    network_downloads = 0
    limit = None if max_bytes is None else int(max_bytes)
    budget = None if budget_bytes is None else int(budget_bytes)
    spent = 0
    selected: list[Mapping[str, Any]] = []
    for entry in plan["entries"]:
        if file_set:
            declared = _file_set_declared_size(entry)
        else:
            declared = entry.get("size")
            if declared is None:
                declared = max((s.get("size") or 0 for s in entry.get("sources", [])
                                if isinstance(s, dict)), default=0) or None
        if limit is not None and declared is not None and declared > limit:
            skipped.append({"id": entry["id"], "version": entry["version"],
                            "size": declared, "mode": "skipped",
                            "code": "asset_over_max_bytes"})
            continue
        if budget is not None and declared is not None and spent + declared > budget:
            skipped.append({"id": entry["id"], "version": entry["version"],
                            "size": declared, "mode": "skipped",
                            "code": "asset_over_budget"})
            continue
        if declared is not None:
            spent += declared
        selected.append(entry)
    if dry_run:
        for entry in selected:
            sources = _entry_sources(entry)
            usable = [item for item in sources
                      if source_kind(item) in ("local", "http", "https")]
            record: dict[str, Any] = {"id": entry["id"], "version": entry["version"],
                                      "platform": entry.get("platform")}
            if not usable:
                record["code"] = "transport_unavailable"
                record["available"] = False
            else:
                first = usable[0]
                if source_kind(first) in ("http", "https"):
                    network_downloads += 1
                    record.update(available=True, action="download", mode="materialize")
                else:
                    record.update(available=True, action="link", mode=mode)
            planned.append(record)
        return {"plan_id": original_plan["plan_id"] if original_plan is not None else plan["plan_id"],
                "store": str(store_root),
                "dry_run": True, "mode": mode, "entries": planned,
                "installed": [], "skipped": skipped,
                "network_downloads": network_downloads}
    for position, entry in enumerate(selected, start=1):
        report(phase="entry_start", index=position, total=len(selected),
               id=entry["id"], version=entry.get("version"))
        target = store.entry_path(entry)
        if not force and (target.exists() or target.is_symlink()):
            check = verify_entry(store, entry)
            if check["state"] == STATUS_READY:
                skipped.append({"id": entry["id"], "version": entry["version"],
                                "platform": entry["platform"], "path": str(target), "mode": "existing",
                                "sha256": check["content_sha256"]})
                status, detail = "skipped", "existing"
            else:
                status, detail = "failed", "asset_install_target_exists"
                failures.append({"id": entry["id"], "errors": [
                    {"type": "store", "code": detail, "message": check["reason"]}]})
            report(phase="entry_done", index=position, total=len(selected),
                   id=entry["id"], version=entry.get("version"), status=status, detail=detail)
            continue
        if file_set and len(_file_set_sources(entry)) > 1:
            try:
                path, actual_mode, digest, size = _install_file_set(
                    entry, store, base, transport, manifest, force=force, mode=mode)
            except AssetError as error:
                failures.append({"id": entry["id"],
                                 "errors": [{"type": "local", "code": error.code,
                                             "message": str(error)}]})
                report(phase="entry_done", index=position, total=len(selected),
                       id=entry["id"], version=entry.get("version"), status="failed",
                       detail=error.code)
                continue
            installed.append({"id": entry["id"], "version": entry["version"],
                              "platform": entry["platform"], "path": str(path), "mode": actual_mode,
                              "sha256": digest, "size": size})
            report(phase="entry_done", index=position, total=len(selected),
                   id=entry["id"], version=entry.get("version"), status="installed", detail=actual_mode)
            continue
        sources = _entry_sources(entry)
        if not sources:
            raise _fail(f"{entry['id']} declares no installable source", "asset_source_missing")
        ranked = _rank_sources(entry, sources, base, transport, manifest)
        errors: list[dict[str, Any]] = []
        placed = False
        for source, probed in ranked:
            kind = source_kind(source)
            if kind in TRANSPORT_TYPES:
                errors.append({"type": kind, "code": "transport_unavailable"})
                continue
            if not probed.get("reachable") and len(ranked) > 1:
                errors.append({"type": kind,
                               "code": probed.get("code") or "asset_unreachable"})
                continue
            try:
                if kind == "local":
                    path, actual_mode, _ = _install_local(
                        entry, store, source, base, force=force, mode=mode)
                elif kind in ("http", "https"):
                    path = _install_http(entry, store, source, manifest=manifest,
                                         downloader=transport, force=force, digests=recorded_digests)
                    actual_mode = "materialize"
                    network_downloads += 1
                else:
                    errors.append({"type": kind, "code": "transport_unavailable"})
                    continue
                check = verify_entry(store, entry)
                if check["state"] != STATUS_READY:
                    raise _fail(check["reason"], "asset_signature_invalid")
                installed.append({"id": entry["id"], "version": entry["version"],
                                  "platform": entry["platform"], "path": str(path), "mode": actual_mode,
                                  "sha256": check["content_sha256"], "size": _local_source_size(path)})
                placed = True
                break
            except AssetError as error:
                errors.append({"type": kind, "code": error.code, "message": str(error)})
            except OSError as error:
                errors.append({"type": kind, "code": "asset_install_failed",
                               "message": str(error)})
        if not placed:
            failures.append({"id": entry["id"], "errors": errors})
            report(phase="entry_done", index=position, total=len(selected),
                   id=entry["id"], version=entry.get("version"), status="failed",
                   detail=errors[0].get("code", "asset_install_failed") if errors else "asset_install_failed")
        else:
            report(phase="entry_done", index=position, total=len(selected),
                   id=entry["id"], version=entry.get("version"), status="installed", detail="installed")
    if failures:
        codes = {item["code"] for failure in failures for item in failure["errors"]}
        if codes == {"transport_unavailable"}:
            code = "transport_unavailable"
        elif len(codes) == 1:
            code = next(iter(codes))
        else:
            code = "asset_install_failed"
        raise AssetError(code, json.dumps(failures, ensure_ascii=False))
    result = {"plan_id": original_plan["plan_id"] if original_plan is not None else plan["plan_id"],
              "store": str(store_root), "mode": mode,
              "network_downloads": network_downloads,
              "installed": installed, "skipped": skipped}
    if recorded_digests:
        result["recorded_sha256"] = len(recorded_digests)
        if out_plan is not None:
            from .plan import finalize_plan

            updated = json.loads(json.dumps(dict(plan)))
            updated.pop("bytes_total", None)
            for item in updated.get("entries", ()):
                for source in item.get("sources") or ():
                    digest = recorded_digests.get(source.get("url"))
                    if digest and not source.get("sha256"):
                        source["sha256"] = digest
                for source in item.get("urls") or ():
                    digest = recorded_digests.get(source.get("url"))
                    if digest and not source.get("sha256"):
                        source["sha256"] = digest
            updated = finalize_plan(updated, require_complete=False)
            Path(out_plan).write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
            result["out_plan"] = str(out_plan)
            result["out_plan_id"] = updated["plan_id"]
    record_readiness(store_root, original_plan if original_plan is not None else plan, result)
    if result.get("out_plan_id"):
        result["plan_id"] = plan["plan_id"]
    return result
