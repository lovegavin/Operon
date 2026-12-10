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
def _check_manifest_record(manifest: Any) -> None:
    if not isinstance(manifest, Mapping) or not isinstance(manifest.get("key_id"), str):
        raise _fail("plan must record manifest.key_id")
    if not isinstance(manifest.get("seq"), int) or manifest["seq"] < 1:
        raise _fail("plan must record a positive manifest.seq")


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


def build_operator_plan(operator: str, entries: Iterable[Mapping[str, Any]],
                        created_at: str | None = None) -> dict[str, Any]:
    """Author a per-operator plan (addresses allowed) and finalize it."""

    if not isinstance(operator, str) or not operator:
        raise _fail("operator plan needs an operator id")
    prepared = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise _fail("plan entry must be an object")
        missing = {"id", "version", "kind", "platform", "sha256", "size", "unpack"} - set(entry)
        if missing:
            raise _fail(f"plan entry is missing {sorted(missing)}")
        item = _selector(entry)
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


def operator_plan_files(capsule_dir: str | os.PathLike[str]) -> list[Path]:
    """Return the operator plan files carried inside a staged capsule."""

    operators = Path(capsule_dir) / "operators"
    if not operators.is_dir():
        raise _fail(f"no operators/ directory under {capsule_dir}", "asset_capsule_missing")
    return sorted(operators.glob("*/asset-plan.json"))


def import_operator_plans(assets_root: str | os.PathLike[str],
                          capsule_dir: str | os.PathLike[str]) -> list[dict[str, Any]]:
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
    for plan in plans:
        target = publish_plan(assets_root, plan)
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
    for path in sorted(root.rglob("*" + OPERATOR_PLAN_NAME)):
        parts = set(path.parts)
        if ".git" in parts or "dist" in parts or "build" in parts:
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


def build_library_plan(library_root, created_at=None):
    """Merge every operator plan in a library tree into one union plan."""

    if not isinstance(library_root, (str, Path)) or not str(library_root).strip():
        raise _fail("library root must be a non-empty path", "invalid_path")
    entries = {}
    operators = {}
    environments = {}
    for plan_path in library_operator_plans(library_root):
        plan = load_plan(plan_path)
        source = plan["source"]
        if source.get("type") != "operator":
            continue
        operator = source.get("operator") or plan_path.parent.name
        operators.setdefault(operator, [])
        environment = plan.get("environment")
        if isinstance(environment, Mapping) and environment.get("name"):
            environments[operator] = {
                "environment": environment.get("name"),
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
        "bytes_total": sum(entry["size"] for entry in merged),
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


def sync_operator_plans(library_root):
    """Create missing operator plans from the library index; never overwrite."""

    root = Path(library_root)
    seed = root / "seed" if (root / "seed").is_dir() else root
    index_path = seed / "operator_index.json"
    if not index_path.is_file():
        raise _fail(f"no operator index under {root}", "asset_library_missing")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    created = []
    for record in index:
        doc_path = record.get("doc")
        operator_id = record.get("id")
        if not isinstance(doc_path, str) or not isinstance(operator_id, str):
            continue
        path = scaffold_operator_plan(root, operator_id, record.get("version", "1.0.0"), doc_path)
        if path is not None:
            created.append(str(path))
    return {"created": created, "count": len(created)}


def verify_operator_plans(library_root):
    """Fail unless every indexed operator ships a valid plan declaring itself."""

    root = Path(library_root)
    seed = root / "seed" if (root / "seed").is_dir() else root
    index = json.loads((seed / "operator_index.json").read_text(encoding="utf-8"))
    missing = []
    invalid = []
    for record in index:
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
    if missing or invalid:
        raise _fail("library has operators without a valid asset plan: "
                    f"missing={len(missing)} invalid={len(invalid)} "
                    f"first={sorted(missing + invalid)[:5]}",
                    "asset_plan_incomplete")
    return {"operators": len(index), "missing": 0, "invalid": 0}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------# ---------------------------------------------------------------------------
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
        if not set(entry) <= required | {"sha256", "size", "urls"}:
            raise _fail("plan entry carries unknown fields")
        if not required <= set(entry):
            raise _fail("plan entry is missing selector fields")
        if not operator_plan and ("sha256" not in entry or "size" not in entry):
            raise _fail("lock and capsule plans must declare sha256 and size")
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
        key = (entry["id"], entry["platform"], entry["version"])
        if key in seen:
            raise _fail(f"duplicate plan entry {key}")
        seen.add(key)
        total += size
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
            from .store import AssetStore

            installed = AssetStore(store_root).entry_path(entry).exists()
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
    if action == "import":
        if getattr(args, "from_capsule", None) is not None:
            receipts = import_operator_plans(Path(args.store), Path(args.from_capsule))
        else:
            plan = load_plan(args.plan)
            path = publish_plan(Path(args.store), plan)
            receipts = [{"plan_id": plan["plan_id"], "path": str(path),
                         "operator": plan.get("source", {}).get("operator")}]
        print(json.dumps({"plans": receipts}, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if action == "publish":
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
    if action == "sync":
        result = sync_operator_plans(Path(args.library_root))
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return None
    if action == "union":
        result = write_library_plan(Path(args.library_root),
                                    Path(args.out) if args.out is not None else None)
        print(json.dumps({"path": result["path"], "plan_id": result["plan_id"],
                          "entries": len(result["plan"]["entries"]),
                          "operators": len(result["plan"]["operators"])},
                         ensure_ascii=False, indent=2, sort_keys=True))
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
        if args.manifest is None:
            if plan["source"]["type"] not in ("operator", "library"):
                raise _fail("a lock or capsule plan needs --manifest", "asset_manifest_required")
            result = prepare_authored_plan(plan, Path(args.store))
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            raise SystemExit(0 if result["status"] == STATUS_READY else 3)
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
