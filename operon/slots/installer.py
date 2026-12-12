"""Slot installation, listing and resolution (model section 3)."""

from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from pathlib import Path

from .manifest import (
    LIMIT_DEFAULTS,
    SLOT_MANIFEST_FILE,
    SlotError,
    canonical_manifest,
    validate_manifest,
)
from .package import (
    DIGEST_FILE,
    PAYLOAD_DIR,
    canonical_json_bytes,
    payload_digest,
    payload_files,
    read_slot_package,
)

INDEX_FILE = "index.json"
INDEX_SCHEMA = "slot-index/1"
STAGING_DIR = ".staging"
TRASH_DIR = ".trash"

INTERPRETERS = frozenset({"python", "python3", "py", "bash", "sh", "node"})

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
PARTIAL_RE = re.compile(r"^(0|[1-9]\d*)(?:\.(0|[1-9]\d*))?(?:\.(0|[1-9]\d*))?$")


class _Version:
    __slots__ = ("major", "minor", "patch", "pre")

    def __init__(self, major: int, minor: int, patch: int, pre: tuple = ()):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.pre = pre

    @property
    def key(self):
        return (self.major, self.minor, self.patch)

    def __eq__(self, other):
        return isinstance(other, _Version) and compare_versions(self, other) == 0

    def __lt__(self, other):
        return compare_versions(self, other) < 0

    def __le__(self, other):
        return compare_versions(self, other) <= 0

    def __gt__(self, other):
        return compare_versions(self, other) > 0

    def __ge__(self, other):
        return compare_versions(self, other) >= 0


def parse_version(version: str) -> _Version:
    match = SEMVER_RE.match(version)
    if not match:
        raise SlotError("slot_version_invalid", f"invalid semantic version: {version!r}", "version")
    pre = tuple(match.group(4).split(".")) if match.group(4) else ()
    return _Version(int(match.group(1)), int(match.group(2)), int(match.group(3)), pre)


def _prerelease_key(pre: tuple):
    return tuple((0, int(item)) if item.isdigit() else (1, item) for item in pre)


def compare_versions(left: _Version, right: _Version) -> int:
    if left.key != right.key:
        return -1 if left.key < right.key else 1
    if not left.pre and not right.pre:
        return 0
    if not left.pre:
        return 1
    if not right.pre:
        return -1
    left_key, right_key = _prerelease_key(left.pre), _prerelease_key(right.pre)
    if left_key == right_key:
        return 0
    return -1 if left_key < right_key else 1


def slots_root(root) -> Path:
    """Return ``<root>/slots``; ``root`` is the data root that owns the slots."""
    return Path(root) / "slots"


def slot_path(root, name: str, version: str) -> Path:
    return slots_root(root) / name / version


def _validate_name(name: str) -> str:
    if not isinstance(name, str) or not re.match(r"^[a-z][a-z0-9_-]{0,63}$", name or ""):
        raise SlotError("slot_name_invalid", f"invalid slot name: {name!r}", "name")
    return name


def _entry_files_ok(manifest: dict, files: dict[str, bytes]) -> None:
    """Check that ``entry.command`` resolves inside ``payload/``."""
    argv = list(manifest["entry"]["command"])
    head = argv[0]
    if head in INTERPRETERS:
        if len(argv) >= 3 and argv[1] == "-m":
            module = argv[2]
            module_path = module.replace(".", "/")
            candidates = (f"{module_path}.py", f"{module_path}/__init__.py", f"{module_path}/__main__.py")
            if not any(candidate in files for candidate in candidates):
                raise SlotError(
                    "slot_manifest_invalid",
                    f"entry module not found in payload: {module}",
                    "entry.command",
                )
        return
    relative = head.lstrip("./")
    if relative not in files:
        raise SlotError(
            "slot_manifest_invalid",
            f"entry.command[0] not found in payload: {head}",
            "entry.command",
        )


def _limits_within(manifest: dict, ceilings: dict | None) -> None:
    if not ceilings:
        return
    for key, ceiling in ceilings.items():
        value = manifest["limits"].get(key)
        if value is not None and ceiling is not None and value > ceiling:
            raise SlotError(
                "slot_manifest_invalid",
                f"limits.{key} ({value}) exceeds the root ceiling ({ceiling})",
                f"limits.{key}",
            )


def _load_source(source) -> tuple[dict, dict[str, bytes], str]:
    """Return ``(manifest, payload files, digest)`` for a zip or directory source."""
    path = Path(source)
    if path.is_file():
        package = read_slot_package(path)
        manifest = package["manifest"]
        files = package["files"]
        return manifest, files, payload_digest(files)
    if path.is_dir():
        manifest_path = path / SLOT_MANIFEST_FILE
        if not manifest_path.is_file():
            raise SlotError(
                "slot_package_invalid",
                f"{SLOT_MANIFEST_FILE} missing in {path}",
                str(path),
            )
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SlotError("slot_package_invalid", f"slot manifest unreadable: {exc}") from None
        payload_dir = path / PAYLOAD_DIR
        manifest = validate_manifest(raw, payload_dir, where=str(manifest_path))
        files = payload_files(payload_dir)
        return manifest, files, payload_digest(files)
    raise SlotError("slot_package_invalid", f"source not found: {path}", str(path))


def _scan_slots(root) -> list[dict]:
    base = slots_root(root)
    entries: list[dict] = []
    if not base.is_dir():
        return entries
    for name_dir in sorted(base.iterdir()):
        if not name_dir.is_dir() or name_dir.name.startswith("."):
            continue
        for version_dir in sorted(name_dir.iterdir()):
            if not version_dir.is_dir():
                continue
            manifest_path = version_dir / SLOT_MANIFEST_FILE
            if not manifest_path.is_file():
                continue
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest = validate_manifest(raw, where=str(manifest_path))
            except (UnicodeDecodeError, json.JSONDecodeError, SlotError):
                continue
            digest = ""
            digest_path = version_dir / DIGEST_FILE
            if digest_path.is_file():
                digest = digest_path.read_text(encoding="ascii").strip()
            entries.append(
                {
                    "name": manifest["name"],
                    "version": manifest["version"],
                    "protocol": manifest["protocol"],
                    "sdk": manifest["sdk"]["required"],
                    "stateful": manifest["stateful"],
                    "capabilities": manifest["capabilities"],
                    "digest": digest,
                    "path": str(version_dir),
                }
            )
    entries.sort(key=lambda item: (item["name"], parse_version(item["version"]), item["version"]))
    return entries


def _write_index(root) -> None:
    base = slots_root(root)
    base.mkdir(parents=True, exist_ok=True)
    document = {"schema": INDEX_SCHEMA, "slots": _scan_slots(root)}
    (base / INDEX_FILE).write_bytes(canonical_json_bytes(document))


def list_slots(root, *, name: str | None = None) -> list[dict]:
    """List installed slots, optionally filtered by ``name``."""
    entries = _scan_slots(root)
    if name is not None:
        entries = [entry for entry in entries if entry["name"] == name]
    return entries


def _write_payload(staging: Path, manifest: dict, files: dict[str, bytes], digest: str) -> None:
    staging.mkdir(parents=True, exist_ok=False)
    (staging / SLOT_MANIFEST_FILE).write_bytes(
        canonical_json_bytes(canonical_manifest(manifest))
    )
    payload_root = staging / PAYLOAD_DIR
    for relative in sorted(files):
        target = payload_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(files[relative])
    (staging / DIGEST_FILE).write_bytes((digest + "\n").encode("ascii"))


def _journal_references(root, name: str, version: str) -> bool:
    runs_dir = Path(root) / "runs"
    if not runs_dir.is_dir():
        return False
    for journal in runs_dir.glob("*/journal.json"):
        try:
            document = json.loads(journal.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue

        def walk(node) -> bool:
            if isinstance(node, dict):
                if node.get("name") == name and node.get("version") == version:
                    return True
                return any(walk(value) for value in node.values())
            if isinstance(node, list):
                return any(walk(value) for value in node)
            return False

        if walk(document):
            return True
    return False


def install_slot(
    root,
    source,
    *,
    replace: bool = False,
    expected_sha256: str | None = None,
    ceilings: dict | None = None,
) -> dict:
    """Install a slot package (``.opslot`` zip or source directory)."""
    manifest, files, digest = _load_source(source)
    _validate_name(manifest["name"])
    _entry_files_ok(manifest, files)
    _limits_within(manifest, ceilings)
    if expected_sha256 is not None and expected_sha256 != digest:
        raise SlotError(
            "slot_package_invalid",
            f"payload digest mismatch: expected {expected_sha256}, computed {digest}",
            "sha256",
        )

    base = slots_root(root)
    final = base / manifest["name"] / manifest["version"]
    staging = base / STAGING_DIR / uuid.uuid4().hex
    trash = base / TRASH_DIR / uuid.uuid4().hex
    _write_payload(staging, manifest, files, digest)
    replaced = False
    try:
        if final.exists():
            if not replace:
                raise SlotError(
                    "slot_exists",
                    f"slot {manifest['name']} {manifest['version']} is already installed",
                    str(final),
                )
            trash.parent.mkdir(parents=True, exist_ok=True)
            os.replace(final, trash)
            replaced = True
        final.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(staging, final)
        except OSError:
            if replaced and trash.exists():
                os.replace(trash, final)
            raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    if trash.exists():
        shutil.rmtree(trash, ignore_errors=True)
    _write_index(root)
    return {
        "name": manifest["name"],
        "version": manifest["version"],
        "protocol": manifest["protocol"],
        "sdk": manifest["sdk"]["required"],
        "digest": digest,
        "path": str(final),
        "replaced": replaced,
    }


def uninstall_slot(root, name: str, version: str, *, force: bool = False) -> dict:
    """Remove one installed ``(name, version)``; refuses when a run uses it."""
    _validate_name(name)
    target = slot_path(root, name, version)
    if not target.is_dir():
        raise SlotError(
            "slot_not_installed",
            f"slot {name} {version} is not installed",
            str(target),
        )
    if not force and _journal_references(root, name, version):
        raise SlotError(
            "slot_in_use",
            f"slot {name} {version} is referenced by a run journal",
            str(target),
        )
    shutil.rmtree(target)
    parent = target.parent
    if parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
    _write_index(root)
    return {"name": name, "version": version, "path": str(target)}


def _expand(token: str) -> list:
    """Expand one constraint token into ``(operator, version)`` predicates."""
    token = token.strip()
    if not token or token == "*":
        return []
    operator = "="
    for prefix in (">=", "<=", "==", ">", "<", "="):
        if token.startswith(prefix):
            operator = prefix
            token = token[len(prefix):].strip()
            break
    if token.endswith(".*"):
        token = token[:-2]
        match = PARTIAL_RE.match(token)
        if not match:
            raise SlotError("slot_constraint_invalid", f"invalid constraint: {token!r}", "constraint")
        major = int(match.group(1))
        if match.group(2) is None:
            return [(">=", _Version(major, 0, 0)), ("<", _Version(major + 1, 0, 0))]
        minor = int(match.group(2))
        return [(">=", _Version(major, minor, 0)), ("<", _Version(major, minor + 1, 0))]
    match = PARTIAL_RE.match(token)
    if match:
        major = int(match.group(1))
        if match.group(2) is None:
            lower = _Version(major, 0, 0)
            upper = _Version(major + 1, 0, 0)
            if operator in ("=", "=="):
                return [(">=", lower), ("<", upper)]
            return [(operator, lower)]
        if match.group(3) is None:
            minor = int(match.group(2))
            lower = _Version(major, minor, 0)
            upper = _Version(major, minor + 1, 0)
            if operator in ("=", "=="):
                return [(">=", lower), ("<", upper)]
            return [(operator, lower)]
    return [(operator, parse_version(token))]


def _satisfies(version: _Version, predicates: list) -> bool:
    table = {">=": version.__ge__, "<=": version.__le__, ">": version.__gt__, "<": version.__lt__}
    for operator, bound in predicates:
        if operator in table:
            if not table[operator](bound):
                return False
        elif version != bound:
            return False
    return True


def parse_constraint(constraint: str) -> list:
    predicates: list = []
    for token in re.split(r"[,\s]+", constraint or ""):
        predicates.extend(_expand(token))
    return predicates


def resolve_slot(root, name: str, *, protocol: int | None = None, constraint: str | None = None) -> dict:
    """Pick one installed slot by ``name``, optional protocol pin or semver range."""
    _validate_name(name)
    candidates = list_slots(root, name=name)
    if not candidates:
        raise SlotError("slot_not_installed", f"slot {name} is not installed", name)
    if protocol is not None:
        matching = [entry for entry in candidates if entry["protocol"] == protocol]
        if not matching:
            alternatives = sorted({entry["protocol"] for entry in candidates})
            raise SlotError(
                "slot_protocol_unavailable",
                f"no installed slot {name} declares protocol {protocol}",
                name,
                {"alternatives": alternatives},
            )
        candidates = matching
    if constraint:
        predicates = parse_constraint(constraint)
        candidates = [
            entry for entry in candidates if _satisfies(parse_version(entry["version"]), predicates)
        ]
        if not candidates:
            available = sorted(entry["version"] for entry in list_slots(root, name=name))
            raise SlotError(
                "slot_version_unavailable",
                f"no installed slot {name} satisfies {constraint!r}",
                name,
                {"available": available},
            )
    best = max(candidates, key=lambda entry: parse_version(entry["version"]))
    return dict(best)
