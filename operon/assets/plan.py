"""Deterministic asset plans: what a host must install before it runs work.

A plan is metadata, not a trust root: it lists selectors (id, version, kind,
platform, sha256, size, unpack) and the signed manifest key id + sequence it
was derived from. Addresses and checksums are re-read from the verified
manifest at preparation time, never copied into the plan.

Normative design: docs/OPERON_TECH_REPORT.md sections 2.9.5 and 27 (D50).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import stat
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
PLAN_DIR = "plans"
STATUS_READY = "plan_ready"
STATUS_MISSING = "plan_missing"
STATUS_MISMATCH = "plan_entry_mismatch"
STATUS_STALE = "plan_stale"
STATUSES = (STATUS_READY, STATUS_MISSING, STATUS_MISMATCH, STATUS_STALE)
_HEX = set("0123456789abcdef")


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
    return Path(assets_root) / PLAN_DIR / f"{plan_id}.json"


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
def _selector(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": entry["id"],
        "version": entry["version"],
        "kind": entry["kind"],
        "platform": entry["platform"],
        "sha256": entry["sha256"],
        "size": int(entry["size"]),
        "unpack": entry["unpack"],
    }


def _host_platform() -> str:
    """Return the manifest platform tag for the machine running the plan."""
    import platform as _platform
    import sys
    machine = _platform.machine().lower()
    arm = machine in {"arm64", "aarch64"}
    if sys.platform == "win32":
        return "win-arm64" if arm else "win-x64"
    if sys.platform == "darwin":
        return "darwin-arm64" if arm else "darwin-x64"
    return "linux-arm64" if arm else "linux-x64"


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


def finalize_plan(document: Mapping[str, Any], created_at: str | None = None) -> dict[str, Any]:
    """Fill plan_id and created_at; the id ignores both fields."""

    body = {key: value for key, value in document.items() if key not in ("plan_id", "created_at")}
    body["plan_id"] = _digest(body)
    body["created_at"] = created_at or _timestamp()
    return validate_plan(body)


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


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def validate_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(plan, Mapping) or plan.get("schema") != SCHEMA_ID:
        raise _fail(f"plan schema must be {SCHEMA_ID}")
    _hex(plan.get("plan_id"), "plan_id")
    created = plan.get("created_at")
    if not isinstance(created, str) or not created:
        raise _fail("plan has no created_at")
    source = plan.get("source")
    if not isinstance(source, Mapping) or source.get("type") not in ("lock", "capsule"):
        raise _fail("plan source must be a lock or capsule record")
    manifest = plan.get("manifest")
    if not isinstance(manifest, Mapping) or not isinstance(manifest.get("key_id"), str):
        raise _fail("plan must record manifest.key_id")
    if not isinstance(manifest.get("seq"), int) or manifest["seq"] < 1:
        raise _fail("plan must record a positive manifest.seq")
    entries = plan.get("entries")
    if not isinstance(entries, list) or not entries:
        raise _fail("plan entries must be a non-empty list")
    seen: set[tuple[str, str, str]] = set()
    total = 0
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise _fail("plan entry must be an object")
        if set(entry) != {"id", "version", "kind", "platform", "sha256", "size", "unpack"}:
            raise _fail("plan entries carry selectors only (no urls, no links)")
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
        _hex(entry["sha256"], "entry sha256")
        if not isinstance(entry["size"], int) or entry["size"] < 0:
            raise _fail("entry size must be a non-negative integer")
        key = (entry["id"], entry["platform"], entry["version"])
        if key in seen:
            raise _fail(f"duplicate plan entry {key}")
        seen.add(key)
        total += entry["size"]
    if plan.get("bytes_total") != total:
        raise _fail("bytes_total does not match the entries")
    expected = _digest({key: value for key, value in plan.items()
                        if key not in ("plan_id", "created_at")})
    if plan["plan_id"] != expected:
        raise _fail("plan_id does not match its content", "asset_plan_id_mismatch")
    return dict(plan)


def load_plan(path: str | os.PathLike[str]) -> dict[str, Any]:
    return validate_plan(strict_loads(Path(path).read_text(encoding="utf-8")))


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
def publish_plan(assets_root: str | os.PathLike[str], plan: Mapping[str, Any]) -> Path:
    plan = validate_plan(plan)
    root = Path(assets_root)
    directory = root / PLAN_DIR
    with _exclusive(root):
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{plan['plan_id']}.json"
        payload = json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        handle, temporary = tempfile.mkstemp(dir=directory, prefix=".plan-", suffix=".json")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, stat.S_IREAD)
            os.replace(temporary, target)
            os.chmod(target, stat.S_IREAD)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise
        return target


def list_plans(assets_root: str | os.PathLike[str]) -> list[dict[str, Any]]:
    directory = Path(assets_root) / PLAN_DIR
    if not directory.is_dir():
        return []
    plans = []
    for path in sorted(directory.glob("*.json")):
        try:
            plans.append(load_plan(path))
        except AssetError:
            continue
    return plans


def remove_plan(assets_root: str | os.PathLike[str], plan_id: str) -> bool:
    _hex(plan_id, "plan_id")
    root = Path(assets_root)
    target = root / PLAN_DIR / f"{plan_id}.json"
    with _exclusive(root):
        if not target.exists():
            return False
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        target.unlink()
        return True


# ---------------------------------------------------------------------------
# Preparation (read-only check; never downloads)
# ---------------------------------------------------------------------------
def prepare_plan(plan: Mapping[str, Any], manifest: AssetManifest,
                 store_root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    plan = validate_plan(plan)
    document = _document_of(manifest)
    recorded = plan["manifest"]
    if recorded["key_id"] != document.get("key_id"):
        return {"status": STATUS_STALE, "reason": "manifest key changed",
                "needs_assets": [entry["id"] for entry in plan["entries"]]}
    if _seq_of(manifest) < recorded["seq"]:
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
        if expected != entry:
            fields = sorted(key for key in entry if expected.get(key) != entry[key])
            checks.append({"id": entry["id"], "state": STATUS_MISMATCH, "fields": fields})
            mismatched.append(entry["id"])
            continue
        if store_root is not None:
            from .store import AssetStore

            if not AssetStore(store_root).entry_path(current).exists():
                checks.append({"id": entry["id"], "state": STATUS_MISSING,
                               "path": str(AssetStore(store_root).entry_path(current))})
                missing.append(entry["id"])
                continue
        checks.append({"id": entry["id"], "state": STATUS_READY})
    if mismatched:
        status = STATUS_MISMATCH
    elif missing:
        status = STATUS_MISSING
    else:
        status = STATUS_READY
    return {"status": status, "manifest": {"key_id": document.get("key_id"),
                                           "seq": _seq_of(manifest)},
            "entries": checks, "needs_assets": mismatched + missing}


# ---------------------------------------------------------------------------
# Legacy catalog consistency (resources.json versus the signed manifest)
# ---------------------------------------------------------------------------
def check_legacy_catalog(manifest: AssetManifest | Mapping[str, Any],
                         catalog: Mapping[str, Any]) -> dict[str, Any]:
    """Compare the library resource catalog with the signed manifest.

    Resource ids must exist in the manifest. When both sides publish a sha256
    for the same URL they must agree; entries without checksums are reported
    as undigested drift, never silently trusted.
    """

    resources = catalog.get("resources") if isinstance(catalog, Mapping) else None
    if not isinstance(resources, list):
        raise _fail("resource catalog must carry a resources list")
    indexed: dict[str, dict[str, Any]] = {}
    for entry in _document_of(manifest).get("entries", ()):
        for url in entry.get("urls", ()):
            indexed.setdefault(url.get("url"), entry)
    missing: list[str] = []
    url_mismatches: list[dict[str, Any]] = []
    sha_mismatches: list[dict[str, Any]] = []
    undigested = 0
    for resource in resources:
        asset_id = resource.get("id")
        if not isinstance(asset_id, str) or not asset_id:
            continue
        try:
            select_entry(manifest, asset_id, "any")
        except AssetError:
            missing.append(asset_id)
            continue
        for download in resource.get("downloads") or ():
            urls = [url for url in (download.get("url") or ()) if isinstance(url, str)]
            if not download.get("sha256"):
                undigested += 1
            matches = [indexed[url] for url in urls if url in indexed]
            if not matches:
                url_mismatches.append({"id": asset_id, "path": download.get("path"),
                                       "urls": urls})
                continue
            if not any(url.get("sha256") == download.get("sha256") for url in matches[0].get("urls", ())
                       if url.get("url") in urls):
                if download.get("sha256"):
                    sha_mismatches.append({"id": asset_id, "path": download.get("path")})
    return {
        "checked": len(resources),
        "missing": missing,
        "url_mismatches": url_mismatches,
        "sha256_mismatches": sha_mismatches,
        "undigested_downloads": undigested,
        "ok": not missing and not url_mismatches and not sha_mismatches,
    }


# ---------------------------------------------------------------------------
# Command line adapter (local, before any profile or application starts)
# ---------------------------------------------------------------------------
def execute_assets(args) -> int:
    """Run the local assets command group and print JSON receipts."""

    from .manifest import load_keyring, load_manifest

    if getattr(args, "assets_action", None) != "plan":
        raise _fail("only the plan group is implemented in this release",
                    "asset_command_unavailable")

    def sources():
        keyring = load_keyring(Path(args.keyring).read_text(encoding="utf-8"))
        return load_manifest(Path(args.manifest).read_text(encoding="utf-8"), keyring)

    action = args.plan_action
    if action == "build":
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
    if action in ("publish", "import"):
        plan = load_plan(args.plan)
        path = publish_plan(Path(args.store), plan)
        print(json.dumps({"plan_id": plan["plan_id"], "path": str(path)}, indent=2))
        return None
    if action == "list":
        plans = list_plans(Path(args.store))
        print(json.dumps({"count": len(plans),
                          "plans": [{"plan_id": p["plan_id"], "created_at": p["created_at"],
                                     "entries": len(p["entries"])} for p in plans]},
                         ensure_ascii=False, indent=2))
        return None
    if action == "show":
        plan = load_plan(plan_path(args.store, args.plan_id))
        print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if action == "remove":
        removed = remove_plan(args.store, args.plan_id)
        print(json.dumps({"plan_id": args.plan_id, "removed": removed}, indent=2))
        return None
    if action == "verify-catalog":
        manifest = sources()
        catalog_root = Path(args.catalog)
        if catalog_root.is_file():
            resources = catalog_root
        else:
            candidates = (catalog_root / "resources.json",
                          catalog_root / "src" / "task" / "step" / "steps" / "resources.json",
                          catalog_root / "library" / "seed" / "src" / "task" / "step" / "steps" / "resources.json")
            resources = next((candidate for candidate in candidates if candidate.is_file()), candidates[0])
        if not resources.is_file():
            raise _fail(f"no resources.json under {catalog_root}", "asset_catalog_missing")
        result = check_legacy_catalog(manifest, strict_loads(resources.read_text(encoding="utf-8")))
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        raise SystemExit(0 if result["ok"] else 1)
    if action == "prepare":
        plan = load_plan(plan_path(args.store, args.plan_id))
        manifest = sources()
        recorded = plan["manifest"]
        if args.lock is not None:
            lock = strict_loads(Path(args.lock).read_text(encoding="utf-8"))
            expected = build_plan_from_lock(lock, manifest, plan["platform"])
            if expected["plan_id"] != plan["plan_id"]:
                print(json.dumps({"status": STATUS_MISMATCH, "reason": "lock resolves to another plan",
                                  "expected_plan_id": expected["plan_id"],
                                  "plan_id": plan["plan_id"]}, indent=2))
                raise SystemExit(3)
        elif args.from_capsule is not None:
            capsule = strict_loads(Path(args.from_capsule).read_text(encoding="utf-8"))
            expected = build_plan_from_capsule(capsule, manifest, plan["platform"])
            if expected["plan_id"] != plan["plan_id"]:
                print(json.dumps({"status": STATUS_MISMATCH, "reason": "capsule resolves to another plan",
                                  "expected_plan_id": expected["plan_id"],
                                  "plan_id": plan["plan_id"]}, indent=2))
                raise SystemExit(3)
        result = prepare_plan(plan, manifest, Path(args.store))
        result["manifest_recorded"] = dict(recorded)
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        raise SystemExit(0 if result["status"] == STATUS_READY else 3)
    raise _fail(f"unknown plan action {action!r}", "asset_command_unavailable")
