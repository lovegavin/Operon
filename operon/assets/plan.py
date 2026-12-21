"""Deterministic asset plans: what a host must install before it runs work.

A plan lists selectors (id, version, kind, platform, sha256, size, unpack).
Plans derived from a lock or a capsule also record the signed manifest key id
and sequence they were derived from; their addresses are re-read from the
verified manifest at preparation time. An operator plan is authored next to
the operator (``asset-plan.json``) and may carry download addresses as hints:
bytes are still checked against the entry sha256, and when a signed manifest
entry exists the two checksums must agree.

Normative design: docs/OPERON_TECH_REPORT.md sections 2.9.5 and 27 (D50).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import re
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .canonical import canonical_bytes
from .errors import AssetError
from .lock import SCHEMA_ID as LOCK_SCHEMA, validate_lock
from .manifest import (
    AssetManifest,
    strict_loads,
    select_entry,
    resolve_requires,
)

SCHEMA_ID = "asset-plan/1"
PLAN_DIR = "plans"                 # legacy location, still read for compatibility
ASSET_PLAN_DIR = "asset-plans"     # canonical location for published plans
STATUS_READY = "plan_ready"
STATUS_MISSING = "plan_missing"
STATUS_MISMATCH = "plan_entry_mismatch"
STATUS_STALE = "plan_stale"
STATUS_TRANSPORT = "transport_unavailable"
STATUSES = (STATUS_READY, STATUS_MISSING, STATUS_MISMATCH, STATUS_STALE, STATUS_TRANSPORT)
_HEX = set("0123456789abcdef")
_PLAN_NAME = re.compile(r"(?:[a-z0-9][a-z0-9._-]*-)?[0-9a-f]{12,64}\.json")
ORIGIN_KINDS = ("capsule", "library", "external", "manual")
_SOURCE_KINDS = ("local", "http", "https", "rsync", "scp", "git")
_LOCAL_MODES = ("link", "hardlink", "copy")
MANIFEST_PLATFORMS = ("win-x64", "linux-x64", "darwin-arm64")


def _fail(message: str, code: str = "asset_schema_invalid") -> AssetError:
    return AssetError(code, message)


def _hex(value: Any, field: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(ch not in _HEX for ch in value):
        raise _fail(f"{field} must be 64 lowercase hex characters")
    return value


def _document_of(manifest: AssetManifest | Mapping[str, Any]) -> Mapping[str, Any]:
    return manifest.document if isinstance(manifest, AssetManifest) else manifest


def _seq_of(manifest: AssetManifest | Mapping[str, Any]) -> int:
    return int(_document_of(manifest)["seq"])


def _digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _timestamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def plan_path(assets_root: str | os.PathLike[str], plan_id: str) -> Path:
    """Resolve a published plan, preferring the canonical directory.

    plans/ keeps working for stores published before the asset-plans
    directory existed; new writes never use it.
    """

    ident = _hex(plan_id, "plan_id")
    root = Path(assets_root)
    for directory in (ASSET_PLAN_DIR, PLAN_DIR):
        folder = root / directory
        candidate = folder / f"{ident}.json"
        if candidate.is_file():
            return candidate
        if not folder.is_dir():
            continue
        # Published files carry an origin prefix; accept both the current
        # 16-hex form and the earlier 12-hex form so stores stay readable.
        for width in (16, 12):
            prefixed = sorted(folder.glob(f"*-{ident[:width]}.json"))
            if prefixed:
                return prefixed[0]
    return root / ASSET_PLAN_DIR / f"{ident}.json"


def _slug(value: Any, fallback: str = "plan") -> str:
    text = re.sub(r"[^a-z0-9._-]+", "-", str(value or "").strip().lower()).strip("-._")
    return (text[:64] or fallback)


def plan_origin(plan: Mapping[str, Any], origin: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Describe who published a plan, for the file name and the plan body."""

    if origin is not None:
        if not isinstance(origin, Mapping):
            raise _fail("plan origin must be an object")
        kind = origin.get("kind")
        if kind not in ORIGIN_KINDS:
            raise _fail(f"unknown plan origin kind {kind!r}")
        name = _slug(origin.get("name"), "plan")
        record: dict[str, Any] = {"kind": kind, "name": name}
        if origin.get("capsule_id") is not None:
            record["capsule_id"] = _hex(origin["capsule_id"], "origin capsule_id")
        elif origin.get("library_version") is not None:
            record["library_version"] = str(origin["library_version"])
        record["published_at"] = str(origin.get("published_at") or _timestamp())
        record["publisher"] = str(origin.get("publisher") or os.environ.get("OPERON_ASSET_PUBLISHER")
                             or os.environ.get("USER") or "local")
        return record
    source = plan.get("source") or {}
    if source.get("type") == "library":
        kind = "library"
        name = _slug(source.get("library_name") or "library")
        version = source.get("library_version")
    elif source.get("type") == "capsule":
        kind = "capsule"
        name = _slug(source.get("capsule_name") or "capsule")
        version = source.get("capsule_id")
    else:
        kind = "manual"
        name = _slug(source.get("operator") or "plan")
        version = None
    record = {"kind": kind, "name": name,
              "published_at": _timestamp(),
              "publisher": os.environ.get("OPERON_ASSET_PUBLISHER") or os.environ.get("USER")
              or "local"}
    if kind == "library" and isinstance(version, str) and version:
        record["library_version"] = version
    elif (kind == "capsule" and isinstance(version, str) and len(version) == 64
          and set(version) <= _HEX):
        record["capsule_id"] = version
    return record


def _published_name(plan: Mapping[str, Any], origin: Mapping[str, Any]) -> str:
    return f"{origin['kind']}-{origin['name']}-{plan['plan_id'][:16]}.json"


@contextlib.contextmanager
def _exclusive(assets_root: str | os.PathLike[str]):
    """Serialize plan writers through one lock file in the asset store."""

    root = Path(assets_root)
    root.mkdir(parents=True, exist_ok=True)
    lock_file = root / ".assets.lock"
    handle = open(lock_file, "a+b")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            yield
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------
def _check_manifest_record(manifest: Any) -> None:
    if not isinstance(manifest, Mapping) or not isinstance(manifest.get("key_id"), str):
        raise _fail("plan must record manifest.key_id")
    if not isinstance(manifest.get("seq"), int) or manifest["seq"] < 1:
        raise _fail("plan must record a positive manifest.seq")


def _selector(entry: Mapping[str, Any]) -> dict[str, Any]:
    selected = {
        "id": entry["id"],
        "version": entry["version"],
        "kind": entry["kind"],
        "platform": entry["platform"],
        "sha256": entry.get("sha256"),
        "size": int(entry.get("size") or 0),
        "unpack": entry["unpack"],
    }
    if entry.get("sources") is not None:
        selected["sources"] = _validate_sources(entry["sources"])
    return selected


def _host_platform() -> str:
    machine = platform.machine().lower()
    if sys.platform.startswith("win"):
        tag = "win-arm64" if machine in {"arm64", "aarch64"} else "win-x64"
    elif sys.platform == "darwin":
        tag = "darwin-arm64" if machine in {"arm64", "aarch64"} else "darwin-x64"
    else:
        tag = "linux-arm64" if machine in {"arm64", "aarch64"} else "linux-x64"
    if tag not in MANIFEST_PLATFORMS:
        raise _fail(f"host platform {tag!r} has no signed manifest build",
                    "asset_platform_unsupported")
    return tag


def _entries(manifest: AssetManifest, ids: Iterable[str], platform: str) -> list[dict[str, Any]]:
    collected: dict[tuple[str, str], dict[str, Any]] = {}
    for asset_id in ids:
        for entry in resolve_requires(manifest, asset_id, platform):
            key = (entry["id"], entry["platform"])
            collected[key] = _selector(entry)
    return sorted(collected.values(), key=lambda item: (item["kind"], item["id"], item["platform"], item["version"]))


def _document(manifest: AssetManifest, entries: list[dict[str, Any]], platform: str,
              source: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema": SCHEMA_ID,
        "source": dict(source),
        "platform": platform,
        "manifest": {"key_id": _document_of(manifest)["key_id"], "seq": _seq_of(manifest)},
        "entries": entries,
        "bytes_total": sum(item["size"] for item in entries),
    }


def finalize_plan(document: Mapping[str, Any], created_at: str | None = None, *,
                  require_complete: bool = True,
                  data_root: str | os.PathLike[str] | None = None,
                  actor: str | None = None) -> dict[str, Any]:
    """Fill plan_id and created_at; the id ignores identity and timestamp.

    ``content_sha256`` is the content digest pinned by a saved plan's stable
    ``plan_id``. It is derived, never caller-authoritative, and is not part
    of the digest input.
    """

    identifier = document.get("plan_id")
    if (document.get("schema") == SCHEMA_ID
            and ((isinstance(identifier, str) and identifier.startswith("asp1_"))
                 or "requirements_sha256" in document)):
        # Capsule plans use the resolved-plan dialect produced by resolver.py.
        # Their digest covers requirements_sha256 rather than bytes_total.
        from . import resolver
        return resolver.finalize_plan(
            document,
            created_at=created_at,
            data_root=data_root,
            actor=actor,
        )
    body = {key: value for key, value in document.items()
            if key not in ("plan_id", "created_at", "origin", "content_sha256")}
    sizes = [int(entry.get("size") or 0)
             for entry in body.get("entries") or ()
             if isinstance(entry, Mapping)]
    if "bytes_total" not in body:
        body["bytes_total"] = sum(sizes)
    body["plan_id"] = _digest(body)
    body["created_at"] = created_at or _timestamp()
    return validate_plan(body, require_complete=require_complete)


def finalize_plan_edit(document: Mapping[str, Any], existing: Mapping[str, Any], *,
                       require_complete: bool = True,
                       data_root: str | os.PathLike[str] | None = None,
                       actor: str | None = None) -> dict[str, Any]:
    """Finalize an edit without changing a saved plan's stable identity.

    Both resolver and other plans keep the original ``plan_id`` across edits.
    The new content digest is recorded in ``content_sha256`` so the plan stays
    content-verifiable even though its identifier is stable. The caller must
    already have restored server-owned metadata on ``document``.
    """

    from . import resolver
    if resolver.is_resolver_plan(existing):
        return resolver.finalize_plan_edit(
            document, existing, data_root=data_root, actor=actor
        )
    saved_id = existing.get("plan_id")
    _hex(saved_id, "plan_id")
    if document.get("plan_id") != saved_id:
        raise _fail("plan_id cannot be changed while editing a saved plan",
                    "asset_plan_id_mismatch")
    candidate = dict(document)
    entries = candidate.get("entries") if isinstance(candidate.get("entries"), list) else []
    candidate["bytes_total"] = sum(
        int(entry.get("size") or 0) for entry in entries if isinstance(entry, dict)
    )
    checked = finalize_plan(candidate, created_at=existing.get("created_at"),
                            require_complete=require_complete)
    checked["content_sha256"] = checked["plan_id"]
    checked["plan_id"] = saved_id
    return validate_plan(checked, require_complete=require_complete)


def build_plan_from_lock(lock: Mapping[str, Any], manifest: AssetManifest | Mapping[str, Any],
                         platform: str | None = None) -> dict[str, Any]:
    validate_lock(lock)
    if platform is None:
        platforms = lock.get("platforms") or []
        platform = platforms[0] if len(platforms) == 1 else "any"
    ids = [lock["interpreter"]["id"]]
    ids.extend(item["id"] for item in lock.get("dependencies", ()))
    ids.extend(item["id"] for item in lock.get("resources", ()))
    source = {"type": "lock", "lock_id": lock["lock_id"], "fingerprint": lock.get("fingerprint")}
    document = _document(manifest, _entries(manifest, ids, platform), platform, source)
    return finalize_plan(document)


def build_plan_from_capsule(capsule_manifest: Mapping[str, Any],
                            manifest: AssetManifest | Mapping[str, Any],
                            platform: str | None = None) -> dict[str, Any]:
    if not isinstance(capsule_manifest, Mapping):
        raise _fail("capsule manifest must be an object")
    if platform is None:
        platform = _host_platform()
    ids: list[str] = []
    ids.extend(capsule_manifest.get("required_dependencies") or ())
    ids.extend(capsule_manifest.get("required_resources") or ())
    if not ids:
        raise _fail("capsule manifest declares no required dependencies or resources",
                    "asset_plan_empty")
    source = {
        "type": "capsule",
        "capsule_sha256": _digest(capsule_manifest),
        "plan_sha256": capsule_manifest.get("plan_sha256"),
        "environment_lock_sha256": capsule_manifest.get("environment_lock_sha256"),
    }
    document = _document(manifest, _entries(manifest, ids, platform), platform, source)
    return finalize_plan(document)


def build_operator_plan(operator: str, entries: Iterable[Mapping[str, Any]],
                        created_at: str | None = None) -> dict[str, Any]:
    """Author a per-operator plan (addresses allowed) and finalize it.

    An operator may not know an asset's digest or size before the first
    download: ``sha256`` may be ``None`` and ``size`` may be ``0``.  Both are
    records of an unresolved asset; the download receipt fills them in and
    verification reports the entry as ``unverified`` until it does.  Lock and
    capsule plans still require complete selectors.
    """

    if not isinstance(operator, str) or not operator:
        raise _fail("operator plan needs an operator id")
    prepared = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise _fail("plan entry must be an object")
        missing = {"id", "version", "kind", "platform", "unpack"} - set(entry)
        if missing:
            raise _fail(f"plan entry is missing {sorted(missing)}")
        item = _selector(entry)
        item.setdefault("sha256", None)
        item.setdefault("size", 0)
        if entry.get("urls") is not None:
            item["urls"] = _validate_urls(entry["urls"], item)
        prepared.append(item)
    document = {
        "schema": SCHEMA_ID,
        "source": {"type": "operator", "operator": operator},
        "platform": prepared[0]["platform"] if prepared else "any",
        "manifest": None,
        "entries": prepared,
        "bytes_total": sum(item["size"] for item in prepared),
    }
    return finalize_plan(document, created_at)


def _validate_urls(urls: Any, entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(urls, list) or not urls:
        raise _fail("entry urls must be a non-empty list")
    checked = []
    for url in urls:
        if not isinstance(url, Mapping):
            raise _fail("each entry url must be an object")
        if not set(url) <= {"url", "sha256", "size"}:
            raise _fail("entry url carries unknown fields")
        address = url.get("url")
        if not isinstance(address, str) or not address.startswith(("https://", "http://")):
            raise _fail("entry url must be an http(s) address")
        record = {"url": address}
        if "sha256" in url:
            record["sha256"] = _hex(url["sha256"], "url sha256")
        if "size" in url:
            if not isinstance(url["size"], int) or url["size"] < 0:
                raise _fail("url size must be a non-negative integer")
            record["size"] = url["size"]
        checked.append(record)
    return checked


def source_kind(source: Mapping[str, Any]) -> str | None:
    """Return a source's canonical kind, accepting the legacy ``type`` alias.

    Plans written before the kind/mode alignment carry ``sources[].type``; reads
    accept it, writes are normalized to ``kind`` (PATCH §2.1). A source that
    carries both spellings must agree.
    """

    if not isinstance(source, Mapping):
        return None
    kind = source.get("kind")
    legacy = source.get("type")
    if kind is None:
        return legacy
    if legacy is not None and legacy != kind:
        raise _fail("entry source kind conflicts with its type alias")
    return kind


def _validate_source(item: Any) -> dict[str, Any]:
    if not isinstance(item, Mapping):
        raise _fail("each entry source must be an object")
    if not set(item) <= {"kind", "type", "path", "url", "sha256", "size", "unpack", "mode"}:
        raise _fail("entry source carries unknown fields")
    kind = source_kind(item)
    if kind not in _SOURCE_KINDS:
        raise _fail(f"unknown entry source kind {kind!r}")
    record: dict[str, Any] = {"kind": kind}
    if kind == "local":
        path = item.get("path")
        if not isinstance(path, str) or not path.strip():
            raise _fail("local entry source needs a path")
        record["path"] = path
        mode = item.get("mode", "link")
        if mode not in _LOCAL_MODES:
            raise _fail(f"local entry source mode must be one of {list(_LOCAL_MODES)}")
        record["mode"] = mode
    elif kind in ("http", "https"):
        address = item.get("url")
        if not isinstance(address, str) or not address.startswith(("https://", "http://")):
            raise _fail("http entry source needs an http(s) url")
        record["url"] = address
    else:
        address = item.get("url") or item.get("path")
        if not isinstance(address, str) or not address.strip():
            raise _fail(f"{kind} entry source needs an address")
        record["url"] = address
    if "sha256" in item:
        record["sha256"] = _hex(item["sha256"], "source sha256")
    if "size" in item:
        if not isinstance(item["size"], int) or item["size"] < 0:
            raise _fail("source size must be a non-negative integer")
        record["size"] = item["size"]
    if "unpack" in item:
        if item["unpack"] not in ("zip", "tar.gz", "none"):
            raise _fail("unknown source unpack")
        record["unpack"] = item["unpack"]
    return record


def _validate_sources(sources: Any) -> list[dict[str, Any]]:
    if not isinstance(sources, list) or not sources:
        raise _fail("entry sources must be a non-empty list")
    return [_validate_source(item) for item in sources]


def _validate_origin(origin: Any) -> dict[str, Any]:
    if not isinstance(origin, Mapping):
        raise _fail("plan origin must be an object")
    if not set(origin) <= {"kind", "name", "capsule_id", "library_version",
                           "published_at", "publisher"}:
        raise _fail("plan origin carries unknown fields")
    if origin.get("kind") not in ORIGIN_KINDS:
        raise _fail("plan origin kind is unknown")
    if not isinstance(origin.get("name"), str) or not origin["name"]:
        raise _fail("plan origin must name its publisher kind")
    for field in ("published_at", "publisher"):
        if not isinstance(origin.get(field), str) or not origin[field]:
            raise _fail(f"plan origin needs {field}")
    if "capsule_id" in origin:
        _hex(origin["capsule_id"], "origin capsule_id")
    if "library_version" in origin and not isinstance(origin["library_version"], str):
        raise _fail("origin library_version must be a string")
    return dict(origin)


def operator_plan_files(capsule_dir: str | os.PathLike[str]) -> list[Path]:
    """Return the operator plan files carried inside a staged capsule."""

    operators = Path(capsule_dir) / "operators"
    if not operators.is_dir():
        raise _fail(f"no operators/ directory under {capsule_dir}", "asset_capsule_missing")
    return sorted(operators.glob("*/asset-plan.json"))


def import_operator_plans(assets_root: str | os.PathLike[str],
                          capsule_dir: str | os.PathLike[str], *,
                          origin: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Publish every operator plan a capsule carries; reject silent conflicts."""

    by_entry: dict[tuple[str, str, str], str] = {}
    plans: list[dict[str, Any]] = []
    for path in operator_plan_files(capsule_dir):
        plan = load_plan(path)
        for entry in plan["entries"]:
            key = (entry["id"], entry["platform"], entry["version"])
            digest = entry["sha256"]
            if key in by_entry and by_entry[key] != digest:
                raise _fail(f"operator plans disagree on {key}", "asset_plan_conflict")
            by_entry[key] = digest
        plans.append(plan)
    receipts = []
    record = dict(origin) if origin is not None else {"kind": "capsule",
                                                      "name": Path(capsule_dir).name}
    for plan in plans:
        target = publish_plan(assets_root, plan, origin=record)
        receipts.append({"plan_id": plan["plan_id"], "path": str(target),
                         "operator": plan["source"].get("operator")})
    return receipts


# ---------------------------------------------------------------------------
# Library union plan
# ---------------------------------------------------------------------------
OPERATOR_PLAN_NAME = "asset-plan.json"


def library_operator_plans(library_root):
    """Return every operator plan an installed library tree carries."""

    root = Path(library_root)
    if not root.is_dir():
        raise _fail(f"library root {library_root} is not a directory", "asset_library_missing")
    found = []
    union_plan = (root / "asset-plan.json").resolve()
    for path in sorted(root.rglob("*" + OPERATOR_PLAN_NAME)):
        parts = set(path.parts)
        if ".git" in parts or "dist" in parts or "build" in parts:
            continue
        if path.resolve() == union_plan:
            continue
        found.append(path)
    return found


def _merge_entry(current, incoming):
    for field in ("sha256", "size"):
        known, declared = current.get(field), incoming.get(field)
        if known is not None and declared is not None and known != declared:
            raise _fail(f"operator plans disagree on {current['id']}", "asset_plan_conflict")
        if known is None and declared is not None:
            current[field] = declared
    if current["kind"] != incoming["kind"] or current["unpack"] != incoming["unpack"]:
        raise _fail(f"operator plans disagree on {current['id']}", "asset_plan_conflict")
    merged = list(current.get("urls") or [])
    for url in incoming.get("urls") or ():
        if url not in merged:
            merged.append(url)
    if merged:
        current["urls"] = merged


def build_library_plan(library_root, created_at=None, operators=None):
    """Merge every operator plan in a library tree into one union plan.

    ``operators`` optionally restricts the merge to a set of operator ids
    (short names such as ``pca`` or namespaced ids such as ``operon-seed.pca``).
    """

    if not isinstance(library_root, (str, Path)) or not str(library_root).strip():
        raise _fail("library root must be a non-empty path", "invalid_path")
    selected = None
    if operators is not None:
        selected = {
            str(item).strip().rsplit(".", 1)[-1]
            for item in operators
            if str(item).strip()
        }
        if not selected:
            raise _fail("operator selection must not be empty", "asset_selection_empty")
    entries = {}
    operators = {}
    environments = {}
    for plan_path in library_operator_plans(library_root):
        plan = load_plan(plan_path)
        if plan.get("requires"):
            # A library build is a publish boundary: a plan that declares assets
            # but carries no entry for them is incomplete, not empty.
            validate_plan(plan)
        source = plan["source"]
        if source.get("type") != "operator":
            continue
        operator = source.get("operator") or plan_path.parent.name
        if selected is not None and operator not in selected:
            continue
        operators.setdefault(operator, [])
        environment = plan.get("environment")
        if isinstance(environment, Mapping) and environment.get("name"):
            environments[operator] = {
                "name": environment.get("name"),
                "python": environment.get("python"),
                "requirements": list(environment.get("requirements") or ()),
                "weights": list(environment.get("weights") or ()),
            }
        for entry in plan["entries"]:
            key = (entry["id"], entry["platform"], entry["version"])
            current = entries.get(key)
            if current is None:
                entries[key] = dict(entry)
            else:
                _merge_entry(current, entry)
            operators.setdefault(operator, []).append("{}@{}@{}".format(*key))
    merged = [entries[key] for key in sorted(entries)]
    document = {
        "schema": SCHEMA_ID,
        "source": {"type": "library"},
        "platform": "any",
        "manifest": None,
        "entries": merged,
        "bytes_total": sum(int(entry.get("size") or 0) for entry in merged),
        "operators": {name: sorted(set(keys)) for name, keys in sorted(operators.items())},
    }
    if environments:
        document["environments"] = dict(sorted(environments.items()))
    return finalize_plan(document, created_at)


def write_library_plan(library_root, output=None, created_at=None):
    """Write the union plan to the library root (default) and return it."""

    root = Path(library_root)
    target = Path(output) if output else root / "asset-plan.json"
    plan = build_library_plan(root, created_at)
    payload = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(payload, encoding="utf-8")
    os.replace(temporary, target)
    return {"plan": plan, "path": str(target), "plan_id": plan["plan_id"]}


# ---------------------------------------------------------------------------
# Operator plan scaffolding
# ---------------------------------------------------------------------------
def operator_plan_path(library_root, doc_path):
    """Map an operator index doc path to its sibling asset plan."""

    source = Path(library_root) / doc_path
    stem = source.name.split(".", 1)[0]
    return source.parent / f"{stem}.asset-plan.json"


def _operator_environment(library_root, operator_id):
    root = Path(library_root)
    seed = root / "seed" if (root / "seed").is_dir() else root
    assignments_path = seed / "operon" / "environment_assignments.json"
    environments_path = seed / "operon" / "environments.json"
    if not assignments_path.is_file() or not environments_path.is_file():
        return None
    assignments = json.loads(assignments_path.read_text(encoding="utf-8"))
    environments = json.loads(environments_path.read_text(encoding="utf-8")).get("environments", {})
    name = (assignments.get("operators") or {}).get(operator_id)
    if not name:
        return None
    record = environments.get(name)
    if not isinstance(record, Mapping):
        return None
    weights = []
    for weight in record.get("weights") or ():
        if isinstance(weight, Mapping) and weight.get("url"):
            weights.append({"path": weight.get("path"), "url": weight.get("url")})
    return {
        "name": name,
        "python": record.get("python"),
        "requirements": list(record.get("requirements") or ()),
        "weights": weights,
    }


def scaffold_operator_plan(library_root, operator_id, version="1.0.0", doc_path=None):
    """Create a declaration plan for an operator that has none yet."""

    root = Path(library_root)
    base = root / "seed" if (root / "seed").is_dir() else root
    target = operator_plan_path(base, doc_path) if doc_path else None
    if target is None:
        raise _fail("scaffolding needs the operator's doc path", "asset_plan_scaffold")
    if target.exists():
        return None
    document = {
        "schema": SCHEMA_ID,
        "source": {"type": "operator", "operator": operator_id, "version": version},
        "platform": "any",
        "manifest": None,
        "entries": [],
        "bytes_total": 0,
    }
    environment = _operator_environment(library_root, operator_id)
    if environment is not None:
        document["environment"] = environment
    plan = finalize_plan(document)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def _seed_root(root: Path) -> Path:
    return root / "seed" if (root / "seed").is_dir() else root


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _resource_catalog(seed: Path) -> dict[str, Mapping[str, Any]]:
    candidates = [seed / "src" / "task" / "step" / "steps" / "resources.json"]
    candidates.extend(sorted(seed.rglob("resources.json")))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            document = _read_json(candidate)
        except (OSError, json.JSONDecodeError):
            continue
        resources = document.get("resources") if isinstance(document, Mapping) else None
        if isinstance(resources, list):
            return {str(item["id"]): item for item in resources
                    if isinstance(item, Mapping) and isinstance(item.get("id"), str)}
    return {}


def _operator_source(seed: Path, doc_path: str) -> str:
    stem = Path(doc_path).name.split(".", 1)[0]
    sources = [seed / Path(doc_path).parent / f"{stem}.py"]
    sources.extend((seed / "src" / "task" / "step" / "steps").glob(f"{stem}.py"))
    for candidate in sources:
        if candidate.is_file():
            try:
                return candidate.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                return ""
    return ""


_DECLARED_ASSETS = re.compile(r"required_assets\s*[=:]\s*\[([^\]]*)\]")


def _declared_assets(text: str) -> list[str]:
    declared: list[str] = []
    for body in _DECLARED_ASSETS.findall(text):
        for item in re.findall(r"['\"]([^'\"]+)['\"]", body):
            if item not in declared:
                declared.append(item)
    return declared


def _resource_entry(resource: Mapping[str, Any]) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []
    requires: list[dict[str, Any]] = []
    for download in resource.get("downloads") or ():
        if not isinstance(download, Mapping):
            continue
        urls = download.get("url") or ()
        if isinstance(urls, str):
            urls = [urls]
        if isinstance(urls, (list, tuple)):
            for url in urls:
                if isinstance(url, str) and url.startswith(("https://", "http://")):
                    record: dict[str, Any] = {"kind": "http", "url": url}
                    if isinstance(download.get("bytes"), int) and download["bytes"] >= 0:
                        record["size"] = download["bytes"]
                    if isinstance(download.get("sha256"), str):
                        record["sha256"] = download["sha256"]
                    if record not in sources:
                        sources.append(record)
        git = download.get("git")
        if isinstance(git, Mapping) and isinstance(git.get("url"), str):
            item = {"kind": "git", "url": git["url"]}
            if item not in requires:
                requires.append(item)
    page = resource.get("url")
    page_fallback = False
    if not sources and isinstance(page, str) and page.startswith(("https://", "http://")):
        sources.append({"kind": "http", "url": page})
        page_fallback = True
    version = _digest(resource)[:12]
    entry: dict[str, Any] = {"id": str(resource["id"]), "version": version,
                             "kind": "resource", "platform": "any", "unpack": "none"}
    if "entry_file_pin" in resource:
        # Seed-only opt-in for a proven single-file HTTP artifact. The flag is
        # consumed here and is never part of the generated asset-plan entry.
        if resource["entry_file_pin"] is not True:
            raise _fail("entry_file_pin must be true")
        if page_fallback or len(sources) != 1 or sources[0].get("kind") != "http" or requires:
            raise _fail("entry_file_pin requires exactly one download source and no git requirement")
        pinned = sources[0]
        size = pinned.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise _fail("entry_file_pin requires a non-negative integer download bytes")
        digest = _hex(pinned.get("sha256"), "entry_file_pin.sha256")
        entry["size"] = size
        entry["sha256"] = digest
    if sources:
        entry["sources"] = sources
    if requires:
        entry["requires"] = requires
    return entry


def _weight_entry(weight: Mapping[str, Any]) -> dict[str, Any] | None:
    url = weight.get("url")
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        return None
    path = str(weight.get("path") or "weights")
    identifier = "weights-" + _slug(Path(path).stem, "file") + "-" + _digest(url)[:8]
    return {"id": identifier, "version": "1.0.0", "kind": "resource",
            "platform": "any", "unpack": "none",
            "sources": [{"type": "http", "url": url}]}


def _derived_entries(library_root: Path, operator_id: str, doc_path: str,
                     plan: Mapping[str, Any] | None) -> tuple[list[dict[str, Any]], list[str]]:
    """Derive entries from the operator's resource references and environment."""

    seed = _seed_root(library_root)

    catalog = _resource_catalog(seed)
    text = _operator_source(seed, doc_path)
    tokens = list(catalog)
    tokens.extend(str(resource.get("env")) for resource in catalog.values()
                  if isinstance(resource.get("env"), str) and resource.get("env"))
    entries: list[dict[str, Any]] = []
    matched: set[str] = set()
    for resource_id, resource in sorted(catalog.items()):
        needles = [resource_id]
        if isinstance(resource.get("env"), str) and resource["env"]:
            needles.append(resource["env"])
        if any(needle in text for needle in needles):
            matched.add(resource_id)
            entries.append(_resource_entry(resource))
    declared = _declared_assets(text)
    environment = (plan or {}).get("environment") if isinstance(plan, Mapping) else None
    if not isinstance(environment, Mapping):
        environment = _operator_environment(str(library_root), operator_id)
    if isinstance(environment, Mapping):
        for weight in environment.get("weights") or ():
            if isinstance(weight, Mapping):
                entry = _weight_entry(weight)
                if entry is not None:
                    entries.append(entry)
    return entries, declared


def _write_plan_file(path: Path, plan: Mapping[str, Any]) -> None:
    payload = json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(payload, encoding="utf-8")
    os.replace(temporary, path)


def sync_operator_plans(library_root):
    """Derive every operator plan from its resource declarations.

    Existing entries are merged, not blindly overwritten: a derived entry wins
    on its selector, while entries an author added by hand survive.  The
    manifest record is preserved; entries are clamped to what the library
    actually declares, so a second run is a no-op.
    """

    root = Path(library_root)
    seed = _seed_root(root)
    index_path = seed / "operator_index.json"
    if not index_path.is_file():
        raise _fail(f"no operator index under {root}", "asset_library_missing")
    index = _read_json(index_path)
    resources_present = bool(_resource_catalog(seed))
    created: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []
    entries_total = 0
    records = index.values() if isinstance(index, Mapping) else index
    for record in records:
        doc_path = record.get("doc")
        operator_id = record.get("id")
        if not isinstance(doc_path, str) or not isinstance(operator_id, str):
            continue
        path = operator_plan_path(seed, doc_path)
        # Read the authored document without the publish gate: a plan that
        # currently declares an unmatched asset must still be syncable again.
        existing = _read_json(path) if path.is_file() else None
        derived, declared = _derived_entries(root, operator_id, doc_path, existing)
        if existing is None:
            document: dict[str, Any] = {
                "schema": SCHEMA_ID,
                "source": {"type": "operator", "operator": operator_id,
                           "version": record.get("version", "1.0.0")},
                "platform": "any",
                "manifest": None,
                "entries": [],
                "bytes_total": 0,
            }
            environment = _operator_environment(str(root), operator_id)
            if environment is not None:
                document["environment"] = environment
        else:
            document = {key: value for key, value in existing.items()
                        if key not in ("plan_id", "created_at", "origin")}
        merged: dict[tuple[str, str, str], dict[str, Any]] = {}
        for entry in document.get("entries") or ():
            merged[(entry["id"], entry["platform"], entry["version"])] = dict(entry)
        for entry in derived:
            key = (entry["id"], entry["platform"], entry["version"])
            merged[key] = entry
        entries = [merged[key] for key in sorted(merged)]
        if not entries and not declared and resources_present:
            # Nothing derivable: keep an empty declaration rather than inventing
            # bytes; the completeness gate only fires when assets are declared.
            entries = []
        document["entries"] = entries
        document["bytes_total"] = sum(int(entry.get("size", 0)) for entry in entries)
        present = {entry["id"] for entry in entries}
        requires = sorted({asset for asset in declared if asset not in present})
        if requires:
            document["requires"] = requires
        else:
            document.pop("requires", None)
        candidate = finalize_plan(document,
                                  created_at=existing.get("created_at") if existing else None,
                                  require_complete=False)
        key_text = str(path)
        if existing is not None and (
                {k: v for k, v in existing.items() if k not in ("plan_id", "created_at")}
                == {k: v for k, v in candidate.items() if k not in ("plan_id", "created_at")}):
            unchanged.append(key_text)
            entries_total += len(entries)
            continue
        _write_plan_file(path, candidate)
        (created if existing is None else updated).append(key_text)
        entries_total += len(entries)
    return {"created": created, "updated": updated, "unchanged": unchanged,
            "count": len(created) + len(updated), "entries": entries_total,
            "operators": len(index)}


def verify_operator_plans(library_root):
    """Fail unless every indexed operator ships a valid plan declaring itself."""

    root = Path(library_root)
    seed = _seed_root(root)
    index = _read_json(seed / "operator_index.json")
    missing = []
    invalid = []
    records = index.values() if isinstance(index, Mapping) else index
    for record in records:
        operator_id = record.get("id")
        doc_path = record.get("doc")
        if not isinstance(doc_path, str):
            continue
        path = operator_plan_path(seed, doc_path)
        if not path.is_file():
            missing.append(operator_id)
            continue
        try:
            plan = load_plan(path)
        except Exception:
            invalid.append(operator_id)
            continue
        source = plan["source"]
        if source.get("type") != "operator" or source.get("operator") != operator_id:
            invalid.append(operator_id)
            continue
        if plan.get("requires") and not plan["entries"]:
            invalid.append(operator_id)
    if missing or invalid:
        raise _fail("library has operators without a valid asset plan: "
                    f"missing={len(missing)} invalid={len(invalid)} "
                    f"first={sorted(missing + invalid)[:5]}",
                    "asset_plan_incomplete")
    return {"operators": len(index), "missing": 0, "invalid": 0}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def validate_plan(plan: Mapping[str, Any], *, require_complete: bool = True) -> dict[str, Any]:
    if not isinstance(plan, Mapping) or plan.get("schema") != SCHEMA_ID:
        raise _fail(f"plan schema must be {SCHEMA_ID}")
    _hex(plan.get("plan_id"), "plan_id")
    created = plan.get("created_at")
    if not isinstance(created, str) or not created:
        raise _fail("plan has no created_at")
    source = plan.get("source")
    if not isinstance(source, Mapping) or source.get("type") not in ("lock", "capsule", "operator", "library"):
        raise _fail("plan source must be a lock, capsule, operator or library record")
    operator_plan = source["type"] == "operator"
    library_plan = source["type"] == "library"
    if operator_plan and (not isinstance(source.get("operator"), str) or not source["operator"]):
        raise _fail("operator plan must name its operator")
    manifest = plan.get("manifest")
    if manifest is not None:
        _check_manifest_record(manifest)
    elif not (operator_plan or library_plan):
        raise _fail("plan must record manifest.key_id and manifest.seq")
    entries = plan.get("entries")
    if not isinstance(entries, list) or (not entries and not (library_plan or operator_plan)):
        raise _fail("plan entries must be a non-empty list")
    operators = plan.get("operators")
    if operators is not None:
        if not library_plan or not isinstance(operators, Mapping):
            raise _fail("only a library plan records operators")
        for name, keys in operators.items():
            if not isinstance(name, str) or not name:
                raise _fail("operator names must be non-empty strings")
            if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
                raise _fail("operator entry lists must be strings")
    environments = plan.get("environments")
    if environments is not None:
        if not library_plan or not isinstance(environments, Mapping):
            raise _fail("only a library plan records environments")
        for name, record in environments.items():
            if not isinstance(name, str) or not isinstance(record, Mapping):
                raise _fail("library environments must map operator names to records")
    seen: set[tuple[str, str, str]] = set()
    total = 0
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise _fail("plan entry must be an object")
        required = {"id", "version", "kind", "platform", "unpack"}
        if not set(entry) <= required | {"sha256", "size", "urls", "sources", "requires"}:
            raise _fail("plan entry carries unknown fields")
        if not required <= set(entry):
            raise _fail("plan entry is missing selector fields")
        if not isinstance(entry["id"], str) or not entry["id"]:
            raise _fail("entry id must be a non-empty string")
        if not isinstance(entry["version"], str) or not entry["version"]:
            raise _fail("entry version must be a non-empty string")
        if entry["kind"] not in ("interpreter", "dependency-set", "resource"):
            raise _fail("unknown entry kind")
        if entry["platform"] not in ("win-x64", "linux-x64", "darwin-arm64", "any"):
            raise _fail("unknown entry platform")
        if entry["unpack"] not in ("zip", "tar.gz", "none"):
            raise _fail("unknown entry unpack")
        if entry.get("sha256") is not None:
            _hex(entry["sha256"], "entry sha256")
        size = entry.get("size", 0)
        if not isinstance(size, int) or size < 0:
            raise _fail("entry size must be a non-negative integer")
        if entry.get("urls") is not None:
            _validate_urls(entry["urls"], entry)
        if entry.get("sources") is not None:
            _validate_sources(entry["sources"])
        if entry.get("requires") is not None:
            requires = entry["requires"]
            if not isinstance(requires, list):
                raise _fail("entry requires must be a list")
            for item in requires:
                _validate_source(item)
        key = (entry["id"], entry["platform"], entry["version"])
        if key in seen:
            raise _fail(f"duplicate plan entry {key}")
        seen.add(key)
        total += size
    declared_total = plan.get("bytes_total")
    if declared_total is not None and declared_total != total:
        raise _fail("bytes_total does not match the entries")
    requires = plan.get("requires")
    if requires is not None:
        if not isinstance(requires, list) or not all(isinstance(item, str) and item for item in requires):
            raise _fail("plan requires must be a list of asset ids")
        declared = set(requires) if require_complete else set()
        present = {entry["id"] for entry in entries}
        absent = declared - present
        if absent or (declared and not entries):
            raise _fail(
                "operator declared assets but the plan has no entry for them: "
                + ", ".join(sorted(absent)[:5]),
                "asset_plan_incomplete",
            )
    origin = plan.get("origin")
    if origin is not None:
        _validate_origin(origin)
    expected = _digest({key: value for key, value in plan.items()
                        if key not in ("plan_id", "created_at", "origin", "content_sha256")})
    content_digest = plan.get("content_sha256")
    if content_digest is not None:
        _hex(content_digest, "content_sha256")
        if content_digest != expected:
            raise _fail("content_sha256 does not match its content", "asset_plan_id_mismatch")
    elif plan["plan_id"] != expected:
        # Purely content-addressed plans (including resolver plans validated by
        # their own dialect) retain the original strict identity check.
        raise _fail("plan_id does not match its content", "asset_plan_id_mismatch")
    return dict(plan)


def verification_report(plan, registry=None):
    """Classify each entry for the U042 pre-run confirmation gate.

    An entry without a recorded hash is never ``ready``: it degrades to
    ``unverified`` so callers must ask the user to confirm before running. When
    ``registry`` (``{entry_id: sha256}``) is supplied, a hash absent from it is
    ``unregistered`` for the same reason (``docs/design/USER-ACTION-MATRIX``
    U042).
    """

    entries = []
    counts = {"ready": 0, "unverified": 0, "unregistered": 0}
    for entry in plan.get("entries") or ():
        entry_id = entry.get("id")
        digest = entry.get("sha256")
        if not digest:
            state = "unverified"
        elif registry is not None and registry.get(entry_id) != digest:
            state = "unregistered"
        else:
            state = "ready"
        counts[state] += 1
        entries.append({"id": entry_id, "state": state, "sha256": digest or None})
    status = "unverified" if counts["unverified"] else "unregistered" if counts["unregistered"] else "ready"
    return {"plan_id": plan.get("plan_id"), "status": status,
            "requires_confirmation": status != "ready",
            "counts": counts, "entries": entries}


def load_plan(path: str | os.PathLike[str]) -> dict[str, Any]:
    return validate_plan(strict_loads(Path(path).read_text(encoding="utf-8")))


def load_any_plan(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Load either a strict plan or a resolved capsule plan.

    This is for listing/display only.  Deploying and publishing strict plans
    keep using :func:`load_plan` / :func:`validate_plan`.
    """

    document = strict_loads(Path(path).read_text(encoding="utf-8"))
    from . import resolver
    if resolver.is_resolver_plan(document):
        return resolver.validate_resolved(document)
    return validate_plan(document)


def resolve_plan(assets_root: str | os.PathLike[str], reference: str) -> dict[str, Any]:
    """Load a published plan by file path, file name, or plan id."""

    candidate = Path(reference)
    if candidate.is_file():
        return load_plan(candidate)
    for path in _plan_files(assets_root):
        if path.name == reference or path.stem == reference:
            return load_plan(path)
        try:
            plan = load_plan(path)
        except AssetError:
            continue
        if plan.get("plan_id") == reference:
            return plan
    raise _fail(f"no published plan matches {reference}", "asset_plan_missing")


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
def publish_plan(assets_root: str | os.PathLike[str], plan: Mapping[str, Any], *,
                 origin: Mapping[str, Any] | None = None,
                 publisher: str | None = None) -> Path:
    """Atomically publish one plan under asset-plans/ with an origin prefix."""

    plan = validate_plan(plan)
    root = Path(assets_root)
    provided = dict(origin) if isinstance(origin, Mapping) else {}
    if publisher:
        provided["publisher"] = publisher
    record = plan_origin(plan, provided or None)
    directory = root / ASSET_PLAN_DIR
    with _exclusive(root):
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / _published_name(plan, record)
        if target.is_file():
            try:
                existing = load_plan(target)
            except AssetError:
                existing = None
            if existing is not None and existing.get("plan_id") == plan["plan_id"]:
                return target
        document = dict(plan)
        document["origin"] = record
        payload = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        handle, temporary = tempfile.mkstemp(dir=directory, prefix=".plan-", suffix=".json")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, 0o444)
            if target.exists():
                # Windows refuses to replace a read-only file; POSIX does not
                # care, so clearing the bits first is safe on both platforms.
                with contextlib.suppress(OSError):
                    os.chmod(target, 0o666)
            os.replace(temporary, target)
            os.chmod(target, 0o444)
        except BaseException:
            with contextlib.suppress(OSError):
                os.chmod(temporary, 0o666)
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise
        return target


_RESOLVED_PLAN_NAME = re.compile(r"asp1_[0-9a-f]{32}\.json")


def _plan_files(assets_root: str | os.PathLike[str]) -> list[Path]:
    root = Path(assets_root)
    files: list[Path] = []
    for directory in (ASSET_PLAN_DIR, PLAN_DIR):
        folder = root / directory
        if folder.is_dir():
            files.extend(path for path in sorted(folder.glob("*.json"))
                         if _PLAN_NAME.fullmatch(path.name) is not None
                         or _RESOLVED_PLAN_NAME.fullmatch(path.name) is not None)
    return files


def list_plans(assets_root: str | os.PathLike[str]) -> list[dict[str, Any]]:
    plans: dict[str, dict[str, Any]] = {}
    for path in _plan_files(assets_root):
        try:
            plan = load_any_plan(path)
        except AssetError:
            continue
        plans.setdefault(plan["plan_id"], plan)
    return [plans[key] for key in sorted(plans, key=lambda key: (plans[key]["created_at"], key))]


def completeness(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Return non-persistent completeness fields for a saved asset plan."""

    entries = plan.get("entries")
    unresolved = plan.get("unresolved")
    entry_count = len(entries) if isinstance(entries, list) else 0
    unresolved_count = len(unresolved) if isinstance(unresolved, list) else 0
    return {
        "complete": unresolved_count == 0,
        "entry_count": entry_count,
        "unresolved_count": unresolved_count,
    }


def remove_plan(assets_root: str | os.PathLike[str], plan_id: str) -> bool:
    _hex(plan_id, "plan_id")
    root = Path(assets_root)
    removed = False
    with _exclusive(root):
        for target in _plan_files(root):
            try:
                document = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if document.get("plan_id") != plan_id:
                continue
            os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
            target.unlink()
            removed = True
    return removed


# ---------------------------------------------------------------------------
# Preparation (read-only check; never downloads)
# ---------------------------------------------------------------------------
def _installed_path(store_root: str | os.PathLike[str],
                    entry: Mapping[str, Any]) -> tuple[bool, Path]:
    """Return whether an entry is installed and the path that proves it."""

    from .store import AssetStore

    path = AssetStore(store_root).entry_path(entry)
    if not path.is_dir():
        return False, path
    try:
        for child in path.rglob("*"):
            if child.is_file():
                return True, path
    except OSError:
        return False, path
    return False, path


def prepare_plan(plan: Mapping[str, Any], manifest: AssetManifest,
                 store_root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    plan = validate_plan(plan)
    document = _document_of(manifest)
    recorded = plan.get("manifest")
    if isinstance(recorded, Mapping):
        if recorded.get("key_id") != document.get("key_id"):
            return {"status": STATUS_STALE, "reason": "manifest key changed",
                    "needs_assets": [entry["id"] for entry in plan["entries"]]}
        if _seq_of(manifest) < recorded.get("seq", 0):
            return {"status": STATUS_STALE, "reason": "manifest sequence moved backwards",
                    "needs_assets": [entry["id"] for entry in plan["entries"]]}
    checks = []
    mismatched = []
    missing = []
    for entry in plan["entries"]:
        try:
            current = select_entry(manifest, entry["id"], entry["platform"])
        except AssetError as exc:
            checks.append({"id": entry["id"], "state": STATUS_MISMATCH, "reason": str(exc)})
            mismatched.append(entry["id"])
            continue
        expected = _selector(current)
        selector = {key: entry[key] for key in expected}
        if expected != selector:
            fields = sorted(key for key in selector if expected.get(key) != selector[key])
            checks.append({"id": entry["id"], "state": STATUS_MISMATCH, "fields": fields})
            mismatched.append(entry["id"])
            continue
        if store_root is not None:
            installed, path = _installed_path(store_root, current)
            if not installed:
                checks.append({"id": entry["id"], "state": STATUS_MISSING,
                               "path": str(path)})
                missing.append(entry["id"])
                continue
        checks.append({"id": entry["id"], "state": STATUS_READY})
    if mismatched:
        status = STATUS_MISMATCH
    elif missing:
        status = STATUS_MISSING
    else:
        status = STATUS_READY
    result = {"status": status, "manifest": {"key_id": document.get("key_id"),
                                             "seq": _seq_of(manifest)},
              "entries": checks, "needs_assets": mismatched + missing}
    if status != STATUS_READY:
        result["hint"] = ("upload the capsule's operator plans: "
                          "operon assets plan import --from-capsule <capsule_dir> --store <assets_root>")
    return result


def prepare_authored_plan(plan: Mapping[str, Any],
                          store_root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Check an operator-authored plan without a signed manifest.

    Addresses are hints supplied by the operator library; bytes are still
    checked against the entry sha256 when they are downloaded.
    """

    plan = validate_plan(plan)
    if plan["source"]["type"] not in ("operator", "library"):
        raise _fail("authored preparation requires an operator or library plan", "asset_plan_authored")
    checks = []
    missing = []
    unaddressed = []
    for entry in plan["entries"]:
        urls = entry.get("urls") or []
        record: dict[str, Any] = {"id": entry["id"], "platform": entry["platform"],
                                  "sha256": entry["sha256"],
                                  "urls": [url["url"] for url in urls]}
        if not urls:
            unaddressed.append(entry["id"])
            record["state"] = "no_urls"
        if store_root is not None:
            installed, _ = _installed_path(store_root, entry)
            record["installed"] = installed
            if not installed:
                missing.append(entry["id"])
        checks.append(record)
    status = STATUS_MISSING if missing else STATUS_READY
    result: dict[str, Any] = {"status": status, "source": plan["source"]["type"],
                              "entries": checks, "needs_assets": missing,
                              "unaddressed": unaddressed}
    if status != STATUS_READY:
        result["hint"] = ("upload the capsule's operator plans: "
                          "operon assets plan import --from-capsule <capsule_dir> --store <assets_root>")
    return result



def prepare_store_plan(plan: Mapping[str, Any],
                       store_root: str | os.PathLike[str]) -> dict[str, Any]:
    """Check a plan against the bytes the store actually holds.

    Unlike the legacy directory probe this verifies the index record, the
    on-disk path, file digests and tree digests; a plan whose only addresses
    are rsync/scp/git is reported as transport_unavailable instead of
    pretending it could be installed here.
    """

    plan = validate_plan(plan)
    from .materialize import tree_sha256
    from .store import AssetStore

    store = AssetStore(store_root)
    records = store.load_index()["entries"]
    checks: list[dict[str, Any]] = []
    missing: list[str] = []
    mismatch: list[str] = []
    stale: list[str] = []
    transport: list[str] = []
    for entry in plan["entries"]:
        key = "{}:{}:{}:{}".format(entry["kind"], entry["id"], entry["version"],
                                    entry.get("platform", "any"))
        record = records.get(key)
        sources = entry.get("sources") or []
        if not sources and entry.get("urls"):
            sources = [{"kind": "http", "url": item["url"]} for item in entry["urls"]]
        usable = [item for item in sources if source_kind(item) in ("local", "http", "https")]
        if entry.get("sources") is not None and not usable:
            transport.append(entry["id"])
            checks.append({"id": entry["id"], "state": STATUS_TRANSPORT})
            continue
        if record is None:
            missing.append(entry["id"])
            checks.append({"id": entry["id"], "state": STATUS_MISSING})
            continue
        path = Path(record.get("path") or "")
        expected = entry.get("sha256")
        recorded = record.get("sha256")
        if (expected and recorded and expected != recorded) or (
                entry.get("unpack") == "none" and path.is_dir()
                and record.get("layout") != "files"):
            mismatch.append(entry["id"])
            checks.append({"id": entry["id"], "state": STATUS_MISMATCH,
                           "reason": "store record does not match the plan entry",
                           "path": str(path)})
            continue
        if not path.exists():
            stale.append(entry["id"])
            checks.append({"id": entry["id"], "state": STATUS_STALE,
                           "reason": "indexed path is gone", "path": str(path)})
            continue
        if entry.get("sha256") and path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != entry["sha256"]:
                stale.append(entry["id"])
                checks.append({"id": entry["id"], "state": STATUS_STALE,
                               "reason": "file digest changed", "path": str(path)})
                continue
        if path.is_dir():
            recorded = record.get("tree_sha256")
            if recorded:
                digest = tree_sha256(path)
                if digest != recorded:
                    stale.append(entry["id"])
                    checks.append({"id": entry["id"], "state": STATUS_STALE,
                                   "reason": "tree digest changed", "path": str(path)})
                    continue
        checks.append({"id": entry["id"], "state": STATUS_READY, "path": str(path)})
    if stale:
        status = STATUS_STALE
    elif mismatch:
        status = STATUS_MISMATCH
    elif transport:
        status = STATUS_TRANSPORT
    elif missing:
        status = STATUS_MISSING
    else:
        status = STATUS_READY
    result = {"status": status, "source": plan["source"].get("type"),
              "store": str(store_root), "entries": checks,
              "needs_assets": stale + mismatch + missing + transport}
    if status != STATUS_READY:
        result["hint"] = "install the missing bytes with: operon assets install <plan_id> --store <root>"
    try:
        from .install import load_readiness
        readiness = load_readiness(store_root, plan["plan_id"])
    except Exception:
        readiness = None
    if readiness is not None:
        result["readiness"] = readiness
    return result



# ---------------------------------------------------------------------------
# Legacy catalog consistency (legacy catalogs versus the signed manifest)
# ---------------------------------------------------------------------------
def _legacy_urls(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [item for item in value if isinstance(item, str)]
    return []


def _legacy_downloads(value: Any) -> list[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        return [value]
    if isinstance(value, (list, tuple)):
        return [item for item in value if isinstance(item, Mapping)]
    return []


def _manifest_entries(manifest: AssetManifest | Mapping[str, Any]) -> list[Mapping[str, Any]]:
    document = _document_of(manifest)
    return [entry for entry in document.get("entries", ()) if isinstance(entry, Mapping)]


def _catalog_entry(entries: list[Mapping[str, Any]], asset_id: str,
                   platform: str | None = None) -> Mapping[str, Any] | None:
    """Pick the manifest entry a legacy record names, honouring its platform.

    A legacy catalog usually records no platform, and a plan that names one
    platform must not be reported missing just because ``select_entry`` with
    ``"any"`` cannot see a platform-specific entry.
    """

    matches = [entry for entry in entries if entry.get("id") == asset_id]
    if not matches:
        return None
    for candidate in (platform, "any"):
        if not candidate:
            continue
        for entry in matches:
            if entry.get("platform") == candidate:
                return entry
    if len({entry.get("platform") for entry in matches}) == 1:
        return matches[0]
    try:
        host = _host_platform()
    except AssetError:
        host = None
    if host is not None:
        for entry in matches:
            if entry.get("platform") == host:
                return entry
    return matches[0]


def check_legacy_catalog(manifest: AssetManifest | Mapping[str, Any],
                         catalog: Mapping[str, Any] | None = None,
                         environments: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Compare the legacy resource and environment catalogs with the manifest.

    Every id named by either legacy document must exist in the signed manifest,
    and every declared download hash or byte count must agree with it. A
    download that declares neither a digest nor a size is undigested drift,
    never silently trusted, and ``ok`` requires all categories to be empty.
    """

    resources: Any = None
    if catalog is not None:
        if not isinstance(catalog, Mapping):
            raise _fail("resource catalog must carry a resources list")
        resources = catalog.get("resources")
        if not isinstance(resources, list):
            raise _fail("resource catalog must carry a resources list")
    records: Mapping[str, Any] | None = None
    if environments is not None:
        if not isinstance(environments, Mapping):
            raise _fail("environment catalog must carry an environments mapping")
        candidate = environments.get("environments")
        if not isinstance(candidate, Mapping):
            raise _fail("environment catalog must carry an environments mapping")
        records = candidate
    if resources is None and records is None:
        raise _fail("resource catalog must carry a resources list")

    entries = _manifest_entries(manifest)
    by_url: dict[str, Mapping[str, Any]] = {}
    for entry in entries:
        for url in entry.get("urls", ()):
            if isinstance(url, Mapping) and isinstance(url.get("url"), str):
                by_url.setdefault(url["url"], entry)

    missing: list[str] = []
    seen_missing: set[str] = set()
    url_mismatches: list[dict[str, Any]] = []
    sha_mismatches: list[dict[str, Any]] = []
    size_mismatches: list[dict[str, Any]] = []
    undigested = 0

    def mark_missing(asset_id: str) -> None:
        if asset_id not in seen_missing:
            seen_missing.add(asset_id)
            missing.append(asset_id)

    def compare(asset_id: str, download: Mapping[str, Any]) -> None:
        nonlocal undigested
        urls = _legacy_urls(download.get("url"))
        entry = next((by_url[url] for url in urls if url in by_url), None)
        if entry is None:
            entry = _catalog_entry(entries, asset_id, download.get("platform"))
        if entry is None:
            if urls:
                url_mismatches.append({"id": asset_id, "path": download.get("path"),
                                       "urls": urls})
            else:
                mark_missing(asset_id)
            return
        published = {item.get("url") for item in entry.get("urls", ())
                     if isinstance(item, Mapping)}
        if urls and not published.intersection(urls):
            url_mismatches.append({"id": asset_id, "path": download.get("path"),
                                   "urls": urls})
        declared_sha = download.get("sha256")
        declared_size = download.get("bytes")
        if declared_size is None:
            declared_size = download.get("size")
        if not declared_sha and not isinstance(declared_size, int):
            undigested += 1
            return
        if declared_sha:
            expected = None
            for item in entry.get("urls", ()):
                if (isinstance(item, Mapping) and item.get("url") in urls
                        and item.get("sha256")):
                    expected = item["sha256"]
                    break
            expected = expected or entry.get("sha256")
            if expected is not None and declared_sha != expected:
                sha_mismatches.append({"id": asset_id, "path": download.get("path"),
                                       "declared": declared_sha,
                                       "manifest": expected})
        if isinstance(declared_size, int) and entry.get("size") != declared_size:
            size_mismatches.append({"id": asset_id, "path": download.get("path"),
                                    "declared": declared_size,
                                    "manifest": entry.get("size")})

    checked = 0
    for resource in resources or ():
        if not isinstance(resource, Mapping):
            continue
        asset_id = resource.get("id")
        if not isinstance(asset_id, str) or not asset_id:
            continue
        checked += 1
        if _catalog_entry(entries, asset_id, resource.get("platform")) is None:
            mark_missing(asset_id)
        for download in _legacy_downloads(resource.get("downloads")):
            compare(asset_id, download)
    for name, record in sorted((records or {}).items()):
        if not isinstance(name, str) or not name or not isinstance(record, Mapping):
            continue
        checked += 1
        for download in _legacy_downloads(record.get("weights")):
            compare(name, download)
        references = record.get("resources")
        if isinstance(references, str):
            references = [references]
        elif not isinstance(references, (list, tuple)):
            references = ()
        for resource_id in references:
            if (isinstance(resource_id, str) and resource_id
                    and _catalog_entry(entries, resource_id) is None):
                mark_missing(resource_id)
    return {
        "checked": checked,
        "resources_checked": len(resources or ()),
        "environments_checked": len(records or {}),
        "missing": missing,
        "url_mismatches": url_mismatches,
        "sha256_mismatches": sha_mismatches,
        "size_mismatches": size_mismatches,
        "undigested_downloads": undigested,
        "ok": not missing and not url_mismatches and not sha_mismatches
              and not size_mismatches and undigested == 0,
    }

# ---------------------------------------------------------------------------
# Command line adapter (local, before any profile or application starts)
_CATALOG_SUBDIRS = (
    Path(),
    Path("src") / "task" / "step" / "steps",
    Path("library") / "seed" / "src" / "task" / "step" / "steps",
    Path("operon"),
    Path("seed") / "operon",
    Path("library") / "seed" / "operon",
)


def _catalog_documents(root: Path) -> tuple[Path | None, Path | None]:
    """Locate the legacy resources and environments catalogs under ``root``."""

    if root.is_file():
        sibling_name = ("resources.json" if root.name == "environments.json"
                        else "environments.json")
        sibling = root.parent / sibling_name
        found = sibling if sibling.is_file() and sibling != root else None
        if root.name == "environments.json":
            return found, root
        return root, found

    def find(name: str) -> Path | None:
        for part in _CATALOG_SUBDIRS:
            candidate = root / part / name
            if candidate.is_file():
                return candidate
        return None

    return find("resources.json"), find("environments.json")


def _selection_changes(expected: Mapping[str, Any], plan: Mapping[str, Any]) -> list[str]:
    """Compare a lock or capsule selection with a plan, ignoring identity.

    A plan id legitimately moves when a key rotates or a manifest advances, so
    only the selector fields are compared here; identity drift is reported by
    ``prepare_plan`` as ``plan_stale``.
    """

    changed: list[str] = []
    if expected.get("platform") != plan.get("platform"):
        changed.append("platform")
    if expected.get("bytes_total") != plan.get("bytes_total"):
        changed.append("bytes_total")
    wanted = {(entry["id"], entry["platform"], entry["version"]): entry
              for entry in expected["entries"]}
    current = {(entry["id"], entry["platform"], entry["version"]): entry
               for entry in plan["entries"]}
    for key in sorted(set(wanted) - set(current)):
        changed.append("missing:" + "@".join(key))
    for key in sorted(set(current) - set(wanted)):
        changed.append("extra:" + "@".join(key))
    for key in sorted(set(wanted) & set(current)):
        left, right = wanted[key], current[key]
        for field in ("kind", "sha256", "size", "unpack"):
            if left.get(field) != right.get(field):
                changed.append("%s@%s:%s" % (key[0], key[2], field))
    return changed


def _store_root(args) -> Path:
    if getattr(args, "store", None) is not None:
        return Path(args.store)
    from ..client import data_directory
    return Path(data_directory())


def _plan_reference(args) -> str:
    reference = (getattr(args, "plan_id", None)
                 or getattr(args, "plan_file", None)
                 or getattr(args, "plan", None))
    if reference is None:
        raise _fail("a plan id or plan JSON file is required", "asset_plan_required")
    return str(reference)


def _load_plan_for_store(store: Path, reference: str) -> dict[str, Any]:
    """Resolve a published plan, falling back to an installed snapshot."""

    try:
        return resolve_plan(store, reference)
    except AssetError as error:
        if error.code != "asset_plan_missing":
            raise
        from .install import load_cached_plan
        cached = load_cached_plan(store, Path(reference).name)
        if cached is None:
            raise
        return validate_plan(cached)


def _prepare_assets(args) -> dict[str, Any]:
    from .manifest import load_keyring, load_manifest

    store = _store_root(args)
    plan = _load_plan_for_store(store, _plan_reference(args))
    manifest = None
    if getattr(args, "manifest", None) is not None:
        keyring = load_keyring(Path(args.keyring).read_text(encoding="utf-8"))
        manifest = load_manifest(Path(args.manifest).read_text(encoding="utf-8"), keyring)
    applied = None
    if getattr(args, "apply", False):
        from .install import install_plan
        applied = install_plan(plan, store, manifest=manifest, base_dir=Path.cwd())
    if getattr(args, "manifest", None) is None:
        if plan["source"]["type"] not in ("operator", "library"):
            raise _fail("a lock or capsule plan needs --manifest", "asset_manifest_required")
        result = prepare_store_plan(plan, store)
        result["check"] = bool(getattr(args, "check", False))
        if applied is not None:
            result["applied"] = applied
        return result
    recorded = plan["manifest"]
    expected = None
    reason: str | None = None
    if getattr(args, "lock", None) is not None:
        lock = strict_loads(Path(args.lock).read_text(encoding="utf-8"))
        expected = build_plan_from_lock(lock, manifest, plan["platform"])
        reason = "lock resolves to another selection"
    elif getattr(args, "from_capsule", None) is not None:
        capsule = strict_loads(Path(args.from_capsule).read_text(encoding="utf-8"))
        expected = build_plan_from_capsule(capsule, manifest, plan["platform"])
        reason = "capsule resolves to another selection"
    if expected is not None:
        changed = _selection_changes(expected, plan)
        if changed:
            result = {"status": STATUS_MISMATCH, "reason": reason,
                      "changed": changed, "plan_id": plan["plan_id"]}
            result["check"] = bool(getattr(args, "check", False))
            return result
    result = prepare_plan(plan, manifest, store)
    result["manifest_recorded"] = dict(recorded)
    result["check"] = bool(getattr(args, "check", False))
    if applied is not None:
        result["applied"] = applied
    return result


def execute_assets(args) -> int:
    """Run the local assets command group and print JSON receipts."""

    from .inject import inject_from_capsule, inject_from_library
    from .install import install_plan, probe_plan
    from .manifest import load_keyring, load_manifest

    action = getattr(args, "assets_action", None)
    if action == "probe":
        store = _store_root(args)
        reference = _plan_reference(args)
        plan = resolve_plan(store, reference)
        manifest = None
        if getattr(args, "manifest", None) is not None:
            keyring = load_keyring(Path(args.keyring).read_text(encoding="utf-8"))
            manifest = load_manifest(Path(args.manifest).read_text(encoding="utf-8"), keyring)
        reference_path = Path(reference)
        base_dir = reference_path.parent if reference_path.is_file() else Path.cwd()
        result = probe_plan(plan, base_dir=base_dir, manifest=manifest)
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        raise SystemExit(3 if result["summary"]["missing"] else 0)
    if action == "install":
        store = _store_root(args)
        reference = (getattr(args, "plan_id", None)
                     or getattr(args, "plan_file", None)
                     or getattr(args, "plan", None))
        if reference is None:
            raise _fail("a plan id or plan JSON file is required", "asset_plan_required")
        plan = resolve_plan(store, str(reference))
        manifest = None
        if getattr(args, "manifest", None) is not None:
            keyring = load_keyring(Path(args.keyring).read_text(encoding="utf-8"))
            manifest = load_manifest(Path(args.manifest).read_text(encoding="utf-8"), keyring)
        reference_path = Path(str(reference))
        base_dir = reference_path.parent if reference_path.is_file() else Path.cwd()
        result = install_plan(plan, store, manifest=manifest,
                              mode=getattr(args, "mode", "auto"),
                              dry_run=bool(getattr(args, "dry_run", False)),
                              force=bool(getattr(args, "force", False)),
                              base_dir=base_dir,
                              max_bytes=getattr(args, "max_bytes", None),
                              record_sha256=bool(getattr(args, "record_sha256", False)),
                              out_plan=getattr(args, "out_plan", None))
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if action == "prepare":
        result = _prepare_assets(args)
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        raise SystemExit(0 if result["status"] == STATUS_READY else 3)
    if action == "status":
        from .install import readiness_report
        store = _store_root(args)
        plan = _load_plan_for_store(store, args.plan_id)
        print(json.dumps(readiness_report(plan, store), ensure_ascii=False, indent=2,
                         sort_keys=True))
        return None
    if action != "plan":
        raise _fail("only plan, probe, install, prepare and status are implemented in this release",
                    "asset_command_unavailable")

    def sources():
        keyring = load_keyring(Path(args.keyring).read_text(encoding="utf-8"))
        return load_manifest(Path(args.manifest).read_text(encoding="utf-8"), keyring)

    plan_action = args.plan_action
    if plan_action == "build":
        manifest = sources()
        if args.lock is not None:
            plan = build_plan_from_lock(strict_loads(Path(args.lock).read_text(encoding="utf-8")),
                                        manifest, args.platform)
        else:
            plan = build_plan_from_capsule(strict_loads(Path(args.from_capsule).read_text(encoding="utf-8")),
                                           manifest, args.platform)
        receipt = {"plan": plan}
        if args.out is not None:
            target = Path(args.out)
            target.write_text(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                              encoding="utf-8")
            receipt["out"] = str(target)
        if args.publish:
            if args.store is None:
                raise _fail("--publish requires --store", "asset_store_required")
            receipt["published"] = str(publish_plan(Path(args.store), plan))
        print(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if plan_action == "import":
        if getattr(args, "from_library", None) is not None:
            print(json.dumps(inject_from_library(_store_root(args), Path(args.from_library)),
                             ensure_ascii=False, indent=2, sort_keys=True))
            return None
        if getattr(args, "from_capsule", None) is not None:
            receipts = import_operator_plans(_store_root(args), Path(args.from_capsule))
            print(json.dumps({"plans": receipts}, ensure_ascii=False, indent=2, sort_keys=True))
            return None
        references = list(getattr(args, "plans", None) or ())
        if not references:
            raise _fail("nothing to import: pass plan files, --from-library or --from-capsule",
                        "asset_plan_required")
        receipts = []
        for reference in references:
            plan = resolve_plan(_store_root(args), str(reference))
            target = publish_plan(_store_root(args), plan,
                                  origin={"kind": "external", "name": Path(reference).stem})
            receipts.append({"plan_id": plan["plan_id"], "path": str(target),
                             "operator": plan.get("source", {}).get("operator")})
        print(json.dumps({"plans": receipts}, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if plan_action == "inject":
        if args.from_library is not None:
            result = inject_from_library(_store_root(args), Path(args.from_library))
        else:
            result = inject_from_capsule(_store_root(args), Path(args.from_capsule))
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if plan_action == "publish":
        from .plan import finalize_plan as _finalize_plan
        document = strict_loads(Path(args.plan).read_text(encoding="utf-8"))
        plan = finalize_plan(document)
        path = publish_plan(Path(args.store), plan)
        print(json.dumps({"plan_id": plan["plan_id"], "path": str(path)}, indent=2))
        return None
    if plan_action == "list":
        plans = list_plans(_store_root(args))
        print(json.dumps({"count": len(plans),
                          "plans": [{"plan_id": p["plan_id"], "created_at": p["created_at"],
                                     "entries": len(p["entries"])} for p in plans]},
                         ensure_ascii=False, indent=2))
        return None
    if plan_action == "show":
        plan = resolve_plan(_store_root(args), args.plan_id)
        print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if plan_action == "remove":
        removed = remove_plan(_store_root(args), args.plan_id)
        print(json.dumps({"plan_id": args.plan_id, "removed": removed}, indent=2))
        return None
    if plan_action == "sync":
        result = sync_operator_plans(Path(args.library_root))
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if plan_action == "union":
        result = write_library_plan(Path(args.library_root),
                                    Path(args.out) if args.out is not None else None)
        print(json.dumps({"path": result["path"], "plan_id": result["plan_id"],
                          "entries": len(result["plan"]["entries"]),
                          "operators": len(result["plan"]["operators"])},
                         ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if plan_action == "verify-catalog":
        manifest = sources()
        catalog_root = Path(args.catalog)
        resources_doc, environments_doc = _catalog_documents(catalog_root)
        if resources_doc is None and environments_doc is None:
            raise _fail(f"no resources.json or environments.json under {catalog_root}",
                        "asset_catalog_missing")
        result = check_legacy_catalog(
            manifest,
            strict_loads(resources_doc.read_text(encoding="utf-8"))
            if resources_doc is not None else None,
            strict_loads(environments_doc.read_text(encoding="utf-8"))
            if environments_doc is not None else None,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        raise SystemExit(0 if result["ok"] else 1)
    if plan_action == "prepare":
        result = _prepare_assets(args)
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        raise SystemExit(0 if result["status"] == STATUS_READY else 3)
    raise _fail(f"unknown plan action {plan_action!r}", "asset_command_unavailable")
