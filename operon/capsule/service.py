"""Capsule service: build, inspect/open, export, import, accept, repack and run.

One implementation shared by the CLI, the HTTP routes and the MCP tools
(``AGENTS.md`` rule 3: adapters are not separate engines).

Store layout under ``<store>`` (normally ``<operon data dir>/capsules``)::

    <store>/<capsule_id>/plan/...            immutable plan tree, manifest at its root
    <store>/<capsule_id>/results/...         optional produced results (opaque bytes)
    <store>/<capsule_id>/results.json        declared result inventory (sha256 chain)
    <store>/<capsule_id>/identity.json       derived identity record (SHA-256 chain)
    <store>/<capsule_id>/source.json         provenance of an imported capsule
    <store>/<capsule_id>/acceptance.json     consumer decision plus verification result
    <store>/<capsule_id>/runs/<run_id>/run.json

``runs/<run_id>/receipt.json`` travels back inside a result capsule and
summarises that run (schema ``capsule-run-receipt/1``); it lives in the
mutable run tree, never in ``plan/``.

The identity record deliberately lives *outside* ``plan/``: it can never change
the plan digest it claims to describe.  Results live outside ``plan/`` too, so a
capsule can carry them without forging a different plan identity; ``results.json``
names every result file with its SHA-256, and ``provenance.results`` in the
manifest records the packaging policy so a repack (kept or stripped) is always a
new digest.  ``.staging``/``.tmp`` are scratch areas on the same filesystem so
publication is a rename, never a partial tree.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from ..assets.canonical import canonical_bytes
from .build import capsule_id_for, stage_capsule
from . import receipt as receipt_events
from .digest import file_mode, plan_digest, run_tree_digest
from .encoding import check_plan_encoding
from .errors import (
    CAPSULE_MANIFEST_PATH_TRAVERSAL,
    CAPSULE_RETURN_INVALID,
    CAPSULE_ACCEPTED,
    CAPSULE_ARCHIVE_INVALID,
    CAPSULE_ARCHIVE_TOO_LARGE,
    CAPSULE_CONTENT_VIOLATION,
    CAPSULE_EXISTS,
    CAPSULE_HAS_RESULTS,
    CAPSULE_IDENTITY_MISMATCH,
    CAPSULE_ID_INVALID,
    CAPSULE_MANIFEST_INVALID,
    CAPSULE_NOT_ACCEPTED,
    CAPSULE_NOT_FOUND,
    CAPSULE_OPERATOR_MISSING,
    CAPSULE_PATH_REJECTED,
    CAPSULE_RUN_FAILED,
    CAPSULE_STEP_INVALID,
    CAPSULE_ASSET_PLAN_INVALID,
    GRAPH_BINDING_REQUIRED,
    GRAPH_SHA256_MISMATCH,
    LIBRARY_MISSING,
    LIBRARY_VERSION_MISMATCH,
    OPERATOR_AMBIGUOUS,
    OPERATOR_UNKNOWN,
    LIBRARY_NOT_INSTALLED,
    PLAN_NOT_READY,
    VERSION_MISMATCH,
    CapsuleError,
)
from .identity import TRUST_LEVELS, load_identity, make_identity, write_identity
from .paths import check_collisions, reject_link, validate_relative
from .verify import verify_capsule, verify_step

SERVICE_SCHEMA = "capsule-service/1"
PREVIEW_SCHEMA = "capsule-preview/1"
ACCEPTANCE_SCHEMA = "capsule-acceptance/1"
SOURCE_SCHEMA = "capsule-source/1"
RESULTS_SCHEMA = "capsule-results/1"
RUN_SCHEMA = "capsule.run/1"
RUN_RECEIPT_SCHEMA = "capsule-run-receipt/1"
RETURN_SCHEMA = "capsule-return/1"
RUN_RECEIPT_NAME = "receipt.json"

# Node-binding validation statuses map to the protocol error tokens.
_BINDING_STATUS_CODE = {
    "missing": GRAPH_BINDING_REQUIRED,
    "library_not_installed": LIBRARY_NOT_INSTALLED,
    "version_mismatch": LIBRARY_VERSION_MISMATCH,
    "operator_unknown": OPERATOR_UNKNOWN,
    "operator_ambiguous": OPERATOR_AMBIGUOUS,
}
_BINDING_CODES = {GRAPH_BINDING_REQUIRED, LIBRARY_NOT_INSTALLED, LIBRARY_VERSION_MISMATCH, OPERATOR_UNKNOWN, OPERATOR_AMBIGUOUS}

# Archive limits mirror CAPSULE-IMPLEMENTATION-2026-12-11.md "Import".
DEFAULT_MAX_ARCHIVE_BYTES = 2 * 1024**3
MAX_UNCOMPRESSED_BYTES = 8 * 1024**3
MAX_MEMBER_BYTES = 1024**3
MAX_ENTRIES = 100_000
CHUNK_BYTES = 1024**2

CAPSULE_ID_PATTERN = re.compile(r"^(?:cap1|sbx1)_[0-9a-f]{64}$")
_CACHE_DIRS = {"__pycache__"}
_CACHE_SUFFIXES = (".pyc", ".pyo")

Runner = Callable[[dict], Mapping[str, Any] | None]
LibraryCheck = Callable[[list[str]], Mapping[str, Any]]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _tool_version() -> str:
    try:  # pragma: no cover - informational only, never a build dependency
        from .. import __version__

        return str(__version__)
    except Exception:  # noqa: BLE001 - a missing version must not break a build
        return "unknown"


def _sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise CapsuleError(CAPSULE_NOT_FOUND, f"missing {path.name}") from error
    except (OSError, ValueError) as error:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"unreadable {path.name}: {error}") from error


def _write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name("." + path.name + ".tmp")
    temporary.write_bytes(payload)
    os.replace(temporary, path)


def _write_json(path: Path, value: Any) -> None:
    _write_bytes(path, canonical_bytes(value))


def _tree_stats(root: Path) -> tuple[int, int, int]:
    files = 0
    directories = 0
    size = 0
    for directory, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in dirnames:
            link = Path(directory) / name
            if link.is_symlink():
                raise CapsuleError(CAPSULE_PATH_REJECTED, f"symlink in plan tree: {link}")
            directories += 1
        for name in filenames:
            path = Path(directory) / name
            if path.is_symlink():
                raise CapsuleError(CAPSULE_PATH_REJECTED, f"symlink in plan tree: {path}")
            files += 1
            size += path.stat().st_size
    return files, directories, size


def _check_asset_plan_payload(plan: Mapping[str, Any]) -> None:
    """Refuse plans that smuggle asset bytes instead of asset references."""

    for entry in plan.get("entries", []) or []:
        if not isinstance(entry, Mapping):
            continue
        for key, value in entry.items():
            if key in {"data", "content", "bytes", "blob"} and isinstance(value, str) and len(value) > 4096:
                raise CapsuleError(
                    CAPSULE_CONTENT_VIOLATION,
                    "asset plan embeds file content; capsules carry asset references only",
                )


# ---------------------------------------------------------------------------
# Trees and results


def _read_tree(base: Path) -> dict[str, bytes]:
    if not base.exists():
        return {}
    if not base.is_dir():
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"{base.name} is not a directory")
    files: dict[str, bytes] = {}
    for directory, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(name for name in dirnames if name not in _CACHE_DIRS)
        for name in sorted(filenames):
            if name.endswith(_CACHE_SUFFIXES):
                continue
            path = Path(directory) / name
            relative = path.relative_to(base).as_posix()
            reject_link(str(path))
            try:
                validate_relative(relative)
            except CapsuleError as error:
                raise CapsuleError(CAPSULE_PATH_REJECTED, f"{relative}: {error.message}") from error
            files[relative] = path.read_bytes()
    return files


def _declared_results(payload: Any) -> list[dict]:
    if payload is None:
        return []
    if not isinstance(payload, Mapping):
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "results.json must be an object")
    raw = payload.get("entries")
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "results.json entries must be a list")
    entries = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, "result entries must be objects")
        relative = str(item.get("path") or "")
        validate_relative(relative)
        if relative in seen:
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"duplicate result path {relative}")
        seen.add(relative)
        digest = str(item.get("sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"result {relative} has no sha256")
        entries.append(
            {
                "path": relative,
                "sha256": digest,
                "size": int(item.get("size") or 0),
                "kind": str(item.get("kind") or "artifact"),
                "label": str(item.get("label") or relative),
            }
        )
    return sorted(entries, key=lambda entry: entry["path"])


def _results_record(files: Mapping[str, bytes], declared: Any = None) -> dict:
    entries = _declared_results(declared)
    by_path = {entry["path"]: entry for entry in entries}
    for relative, payload in files.items():
        computed = _sha256_bytes(payload)
        entry = by_path.get(relative)
        if entry is None:
            entries.append(
                {
                    "path": relative,
                    "sha256": computed,
                    "size": len(payload),
                    "kind": "artifact",
                    "label": relative,
                }
            )
            continue
        if entry["sha256"] != computed or entry["size"] != len(payload):
            raise CapsuleError(
                CAPSULE_MANIFEST_INVALID,
                f"result {relative} does not match its declared sha256/size",
            )
    declared_paths = {entry["path"] for entry in _declared_results(declared)}
    missing = sorted(declared_paths - set(files))
    if missing:
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "results.json names missing files: " + ", ".join(missing))
    entries.sort(key=lambda entry: entry["path"])
    return {"schema": RESULTS_SCHEMA, "entries": entries}


def _read_results(base: Path) -> dict:
    files = _read_tree(base / "results") if (base / "results").is_dir() else {}
    declared = None
    path = base / "results.json"
    if path.is_file():
        declared = _read_json(path)
    record = _results_record(files, declared)
    return {"files": files, "record": record}


# ---------------------------------------------------------------------------
# Source tree reading (local graph directory -> stage_capsule arguments)


def _resolve_package(operator: str, packages: Mapping[str, Any]) -> str:
    candidates = [
        name
        for name in packages
        if operator == name
        or operator.startswith(name + ".")
        or operator.startswith(name + "::")
        or operator.startswith(name + "/")
        or operator.split("/", 1)[0] == name
    ]
    if not candidates:
        raise CapsuleError(
            CAPSULE_OPERATOR_MISSING,
            f"operator {operator!r} has no slice under operators/; add operators/{operator.split('.')[0]}/",
        )
    return max(candidates, key=len)


def _derive_steps(graph: Mapping[str, Any], packages: Mapping[str, Any], explicit: list | None) -> list[dict]:
    if explicit is not None:
        steps = []
        for item in explicit:
            if not isinstance(item, Mapping):
                raise CapsuleError(CAPSULE_STEP_INVALID, "steps.json entries must be objects")
            step_id = str(item.get("step_id") or item.get("node") or "")
            operator = str(item.get("operator") or "")
            if not operator:
                raise CapsuleError(CAPSULE_STEP_INVALID, f"step {step_id} has no operator")
            node = str(item.get("node") or step_id)
            if node != step_id:
                raise CapsuleError(
                    CAPSULE_STEP_INVALID,
                    "step node and step_id must match: capsule inputs are addressed by step id",
                )
            steps.append(
                {
                    "step_id": step_id,
                    "operator": _resolve_package(operator, packages),
                    "effects": item.get("effects", "pure"),
                }
            )
        return steps
    steps = []
    for node in graph.get("nodes") or []:
        if not isinstance(node, Mapping):
            continue
        source = node.get("source") if isinstance(node.get("source"), Mapping) else {}
        operator = str(node.get("operator") or source.get("operator") or "").strip()
        if not operator:
            continue
        node_id = str(node.get("id") or node.get("node_id") or "")
        if not node_id:
            raise CapsuleError(CAPSULE_STEP_INVALID, f"operator node without id: {operator}")
        steps.append(
            {
                "step_id": node_id,
                "operator": _resolve_package(operator, packages),
                "effects": node.get("effects") or source.get("effects") or "pure",
            }
        )
    return steps


def _normalise_steps(steps: list[dict]) -> tuple[list[dict], dict[str, dict[str, bytes]]]:
    for step in steps:
        validate_relative(step["step_id"])
        validate_relative(step["operator"])
    params = {step["step_id"]: {} for step in steps}
    return steps, params


def _load_source(source: Path, *, results: bool = True) -> dict[str, Any]:
    if not source.is_dir():
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"graph directory not found: {source}")
    raw_graph = _read_json(source / "graph.json")
    if not isinstance(raw_graph, Mapping):
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, "graph.json must be an object")
    # ``operon.graph/1`` files are envelopes (format/graph/graph_sha256); the
    # capsule stores the document verbatim and derives steps from the inner graph.
    graph_inner = raw_graph.get("graph") if isinstance(raw_graph.get("graph"), Mapping) else raw_graph

    operators: dict[str, dict[str, bytes]] = {}
    root = source / "operators"
    if root.is_dir():
        for package in sorted(root.iterdir()):
            if not package.is_dir() or package.name in _CACHE_DIRS:
                continue
            validate_relative(package.name)
            operators[package.name] = _read_tree(package)

    explicit_steps = None
    steps_path = source / "steps.json"
    if steps_path.is_file():
        payload = _read_json(steps_path)
        if not isinstance(payload, list):
            raise CapsuleError(CAPSULE_STEP_INVALID, "steps.json must be a list")
        explicit_steps = payload
    steps = _derive_steps(graph_inner, operators, explicit_steps)
    if not steps:
        raise CapsuleError(
            CAPSULE_MANIFEST_INVALID,
            "graph has no operator nodes and no steps.json; nothing to freeze",
        )
    steps, params = _normalise_steps(steps)

    parameters = None
    parameters_path = source / "parameters.json"
    if parameters_path.is_file():
        parameters = _read_json(parameters_path)
        if not isinstance(parameters, Mapping):
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, "parameters.json must be an object")

    for step in steps:
        step_id = step["step_id"]
        tree = _read_tree(source / "params" / step_id)
        if not tree and isinstance(parameters, Mapping) and isinstance(parameters.get(step_id), Mapping):
            tree = {"parameters.json": canonical_bytes(dict(parameters[step_id]))}
        params[step_id] = tree

    inputs: dict[str, dict[str, bytes]] = {}
    inputs_root = source / "inputs"
    legacy_inputs: Mapping[str, Any] | None = None
    legacy_path = source / "inputs.json"
    if not inputs_root.is_dir() and legacy_path.is_file():
        loaded = _read_json(legacy_path)
        legacy_inputs = loaded if isinstance(loaded, Mapping) else {}
    if inputs_root.is_dir():
        for node in sorted(inputs_root.iterdir()):
            if not node.is_dir() or node.name in _CACHE_DIRS:
                continue
            validate_relative(node.name)
            inputs[node.name] = _read_tree(node)
    elif legacy_inputs is not None:
        for node in sorted(legacy_inputs):
            validate_relative(str(node))
            inputs[str(node)] = {}

    environment_lock = {}
    lock_path = source / "environment.lock.json"
    if lock_path.is_file():
        environment_lock = _read_json(lock_path)
        if not isinstance(environment_lock, Mapping):
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, "environment.lock.json must be an object")

    slots: list = []
    slots_path = source / "slots.json"
    if slots_path.is_file():
        slots = _read_json(slots_path)
        if not isinstance(slots, list):
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, "slots.json must be a list")

    asset_plan = None
    asset_path = source / "asset-plan.json"
    if asset_path.is_file():
        asset_plan = _read_json(asset_path)
        if not isinstance(asset_plan, Mapping):
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, "asset-plan.json must be an object")
        _check_asset_plan_payload(asset_plan)

    sdk_sha256 = ""
    sdk_path = source / "sdk.json"
    if sdk_path.is_file():
        payload = _read_json(sdk_path)
        if isinstance(payload, Mapping):
            sdk_sha256 = str(payload.get("sha256") or "")

    results = _read_results(source) if results else {"record": {"schema": RESULTS_SCHEMA, "entries": []}, "files": {}}

    return {
        "graph": dict(raw_graph),
        "steps": steps,
        "operators": operators,
        "params": params,
        "inputs": inputs,
        "environment_lock": dict(environment_lock),
        "slots": slots,
        "asset_plan": dict(asset_plan) if asset_plan is not None else None,
        "sdk_sha256": sdk_sha256,
        "results": results["record"],
        "results_files": results["files"],
    }


# ---------------------------------------------------------------------------
# Deterministic archive helpers


def _deterministic_zip(root: Path, destination: Path) -> None:
    """Zip a capsule tree with directory entries, so empty directories survive.

    The plan digest covers directory records; a zip that only stores files would
    change the digest on import.  Timestamps and modes are fixed for determinism.
    """

    entries: list[tuple[str, Path | None]] = []
    for directory, dirnames, filenames in os.walk(root):
        dirnames.sort()
        base = Path(directory)
        for name in dirnames:
            child = base / name
            if child.is_symlink():
                raise CapsuleError(CAPSULE_PATH_REJECTED, f"symlink in plan tree: {child}")
            entries.append((child.relative_to(root).as_posix() + "/", None))
        for name in filenames:
            path = base / name
            reject_link(str(path))
            entries.append((path.relative_to(root).as_posix(), path))
    entries.sort(key=lambda item: item[0])
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for relative, path in entries:
            info = zipfile.ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            if path is None:
                info.external_attr = (0o755 & 0xFFFF) << 16 | 0x10
                info.compress_type = zipfile.ZIP_STORED
                archive.writestr(info, b"")
                continue
            info.external_attr = (file_mode(str(path)) & 0xFFFF) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())


def _run_tree(name: str, runs: list[str]) -> tuple[str, str]:
    """Map a ``runs/<run_id>/...`` member to its scratch placement.

    Runs are only accepted in the ``plan/``-prefixed layout a result capsule
    uses, and only one level below ``runs/``: the run id is a single path
    segment, so a crafted archive cannot nest runs inside runs.
    """

    remainder = name[len("runs/"):]
    run_id, _, inner = remainder.partition("/")
    if not run_id:
        raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"run member {name!r} carries no run id")
    try:
        validate_relative(run_id)
    except CapsuleError as error:
        raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"run member {name!r}: {error.message}") from None
    if run_id not in runs:
        runs.append(run_id)
    if not inner:
        return "runs", run_id
    return f"runs/{run_id}", inner


def _extract_archive(data: bytes, scratch: Path) -> dict:
    """Extract one capsule archive into ``scratch/plan``, ``scratch/results``, ``scratch/runs``.

    Refuses links, traversal, duplicate/case-colliding members and oversize
    entries.  Returns the embedded identity *claim* (never trusted), whether
    the archive carries results, and which run trees travelled back with it.
    """

    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError) as error:
        raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"not a readable capsule archive: {error}") from error

    with archive:
        infos = archive.infolist()
        if not infos:
            raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "archive is empty")
        if len(infos) > MAX_ENTRIES:
            raise CapsuleError(CAPSULE_ARCHIVE_TOO_LARGE, f"archive has more than {MAX_ENTRIES} entries")

        raw_names = [info.filename.replace("\\", "/") for info in infos]
        flat = [name.rstrip("/") for name in raw_names if name.rstrip("/")]
        plan_prefix = "plan/" if "plan/manifest.json" in flat and "manifest.json" not in flat else ""

        claim: dict | None = None
        results_json: bytes | None = None
        names: list[str] = []
        runs: list[str] = []
        planned: list[tuple[str, str, zipfile.ZipInfo]] = []
        total_declared = 0
        for info, raw in zip(infos, raw_names):
            directory_entry = raw.endswith("/") or info.is_dir()
            name = raw.rstrip("/")
            if not name:
                continue
            try:
                validate_relative(name)
            except CapsuleError as error:
                traversal = any(part in {"..", "."} for part in name.split("/")) or name.startswith("/")
                raise CapsuleError(
                    CAPSULE_MANIFEST_PATH_TRAVERSAL if traversal else CAPSULE_ARCHIVE_INVALID,
                    f"member {raw!r} is not a valid capsule path: {error.message}",
                ) from error
            mode = info.external_attr >> 16
            if mode and stat.S_ISLNK(mode):
                raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"member {name!r} is a symlink")
            if directory_entry:
                if plan_prefix:
                    if name in {"plan", "results", "runs"}:
                        continue
                    if name.startswith("plan/"):
                        tree, relative = "plan", name[len("plan/"):]
                    elif name.startswith("results/"):
                        tree, relative = "results", name[len("results/"):]
                    elif name.startswith("runs/"):
                        tree, relative = _run_tree(name, runs)
                    else:
                        raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"unexpected directory member {name!r}")
                elif name == "results" or name.startswith("results/"):
                    tree, relative = "results", name[len("results/"):]
                elif name == "runs" or name.startswith("runs/"):
                    raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "run trees need the plan/ prefixed archive layout")
                else:
                    tree, relative = "plan", name
                if relative:
                    directory = scratch / tree / relative
                    directory.mkdir(parents=True, exist_ok=True)
                    if os.name == "posix":
                        os.chmod(directory, 0o755)
                    names.append(f"{tree}/{relative}/")
                continue
            if name == "identity.json":
                payload = archive.read(info)
                if len(payload) > 65536:
                    raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "identity.json claim is too large")
                try:
                    decoded = json.loads(payload.decode("utf-8"))
                except (UnicodeDecodeError, ValueError) as error:
                    raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"identity.json claim is not JSON: {error}") from error
                if not isinstance(decoded, Mapping):
                    raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "identity.json claim must be an object")
                claim = dict(decoded)
                continue
            if name == "results.json":
                results_json = archive.read(info)
                continue
            if plan_prefix:
                if name.startswith("plan/"):
                    tree, relative = "plan", name[len(plan_prefix):]
                elif name.startswith("results/"):
                    tree, relative = "results", name[len("results/"):]
                elif name.startswith("runs/"):
                    tree, relative = _run_tree(name, runs)
                else:
                    raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"unexpected member {name!r} beside plan/")
            elif name.startswith("results/"):
                tree, relative = "results", name[len("results/"):]
            elif name == "runs" or name.startswith("runs/"):
                raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "run trees need the plan/ prefixed archive layout")
            else:
                tree, relative = "plan", name
            if not relative:
                continue
            try:
                validate_relative(relative)
            except CapsuleError as error:
                raise CapsuleError(
                    CAPSULE_ARCHIVE_INVALID,
                    f"member {name!r} is not a valid capsule path: {error.message}",
                ) from error
            if tree == "plan" and relative == "results.json":
                results_json = archive.read(info)
                continue
            size = int(info.file_size)
            if size > MAX_MEMBER_BYTES:
                raise CapsuleError(CAPSULE_ARCHIVE_TOO_LARGE, f"member {name!r} exceeds the single-file limit")
            total_declared += size
            if total_declared > MAX_UNCOMPRESSED_BYTES:
                raise CapsuleError(CAPSULE_ARCHIVE_TOO_LARGE, "archive exceeds the uncompressed size limit")
            names.append(f"{tree}/{relative}")
            planned.append((tree, relative, info))

        if not planned:
            raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "archive has no plan files")
        try:
            check_collisions(names)
        except CapsuleError as error:
            raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"archive paths collide: {error.message}") from error

        written = 0
        for tree, relative, info in sorted(planned, key=lambda item: (item[0], item[1])):
            target = scratch / tree / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"member {relative!r} collides with an earlier member")
            with archive.open(info) as handle, target.open("wb") as out:
                size = 0
                while True:
                    chunk = handle.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    size += len(chunk)
                    written += len(chunk)
                    if size > MAX_MEMBER_BYTES or written > MAX_UNCOMPRESSED_BYTES:
                        raise CapsuleError(CAPSULE_ARCHIVE_TOO_LARGE, "archive exceeds the declared size limit")
                    out.write(chunk)
            if info.file_size and size != info.file_size:
                raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"member {relative!r} is truncated")
            if os.name == "posix" and tree == "plan":
                os.chmod(target, 0o755 if (info.external_attr >> 16) & 0o100 else 0o644)

    if not (scratch / "plan" / "manifest.json").is_file():
        raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "archive has no plan manifest")
    has_results = (scratch / "results").is_dir() or results_json is not None
    if has_results:
        if results_json is None:
            raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "archive carries results without results.json")
        try:
            decoded = json.loads(results_json.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"results.json is not JSON: {error}") from error
        files = _read_tree(scratch / "results") if (scratch / "results").is_dir() else {}
        record = _results_record(files, decoded)
        _write_json(scratch / "results.json", record)
    elif (scratch / "results").is_dir():
        raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "archive carries an empty results tree without results.json")
    return {"claim": claim, "has_results": has_results, "runs": sorted(runs)}


def _verify_returned_runs(root: Path, capsule_id: str, plan_sha256: str, run_ids: list[str]) -> list[dict]:
    """Fail closed unless every returned run agrees with its own receipt.

    The executor's signed ledger stays in its ``jobs`` directory; this receipt
    is the copy that travels back inside the capsule.  Both describe the same
    ``runs/<run_id>`` tree, so the builder verifies the archive against itself
    and never has to trust an out-of-band claim.
    """

    verified: list[dict] = []
    for run_id in sorted(run_ids):
        directory = root / run_id
        receipt_path = directory / RUN_RECEIPT_NAME
        if not directory.is_dir():
            raise CapsuleError(CAPSULE_RETURN_INVALID, f"returned run {run_id} is not a directory")
        if not receipt_path.is_file():
            raise CapsuleError(CAPSULE_RETURN_INVALID, f"returned run {run_id} has no {RUN_RECEIPT_NAME}")
        try:
            payload = json.loads(receipt_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise CapsuleError(CAPSULE_RETURN_INVALID, f"returned run {run_id} has an unreadable receipt: {error}") from error
        if not isinstance(payload, Mapping) or payload.get("schema") != RUN_RECEIPT_SCHEMA:
            raise CapsuleError(CAPSULE_RETURN_INVALID, f"returned run {run_id} receipt schema is not {RUN_RECEIPT_SCHEMA}")
        for key, expected in (("capsule_id", capsule_id), ("plan_sha256", plan_sha256), ("run_id", run_id)):
            if str(payload.get(key) or "") != expected:
                raise CapsuleError(CAPSULE_RETURN_INVALID,
                                    f"returned run {run_id} receipt {key} does not match the capsule")
        outputs = payload.get("outputs")
        if not isinstance(outputs, list):
            raise CapsuleError(CAPSULE_RETURN_INVALID, f"returned run {run_id} receipt has no outputs list")
        for entry in outputs:
            if not isinstance(entry, Mapping):
                raise CapsuleError(CAPSULE_RETURN_INVALID, f"returned run {run_id} has a malformed output entry")
            relative = str(entry.get("path") or "")
            try:
                validate_relative(relative)
            except CapsuleError as error:
                raise CapsuleError(CAPSULE_RETURN_INVALID,
                                    f"returned run {run_id} output {relative!r}: {error.message}") from None
            target = directory / relative
            if not target.is_file():
                raise CapsuleError(CAPSULE_RETURN_INVALID, f"returned run {run_id} is missing output {relative!r}")
            size = entry.get("size")
            if not isinstance(size, int) or target.stat().st_size != size or _sha256_file(target) != str(entry.get("sha256") or ""):
                raise CapsuleError(CAPSULE_RETURN_INVALID,
                                    f"returned run {run_id} output {relative!r} does not match its receipt")
        tree_sha256 = run_tree_digest(str(directory))
        recorded = str(payload.get("tree_sha256") or "")
        if recorded != tree_sha256:
            raise CapsuleError(CAPSULE_RETURN_INVALID,
                                f"returned run {run_id} tree digest does not match its receipt",
                                {"recorded": recorded, "computed": tree_sha256})
        verified.append(
            {
                "run_id": run_id,
                "status": str(payload.get("status") or ""),
                "tree_sha256": tree_sha256,
                "outputs": [str(entry.get("path") or "") for entry in outputs],
                "receipt": RUN_RECEIPT_NAME,
            }
        )
    return verified


# ---------------------------------------------------------------------------
# Overlay (repack) helpers


def _overlay_dir(path: str | os.PathLike[str]) -> dict:
    root = Path(path)
    if not root.is_dir():
        raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"overlay directory not found: {root}")
    files = _read_tree(root)
    overlay: dict[str, Any] = {"files": dict(files)}
    if "remove.json" in files:
        payload = json.loads(files.pop("remove.json").decode("utf-8"))
        if not isinstance(payload, list):
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, "remove.json must be a list of paths")
        overlay["remove"] = [str(item) for item in payload]
    return overlay


def _apply_overlay(spec: dict, overlay: Mapping[str, Any] | None) -> dict:
    """Apply graph/parameter/plan/input edits without touching the exported plan.

    ``overlay`` accepts ``graph``, ``parameters``, ``steps``, ``environment_lock``,
    ``slots``, ``asset_plan``, ``files`` (relative plan paths) and ``remove``.
    """

    if not overlay:
        return spec
    spec = {
        **spec,
        "graph": dict(spec["graph"]),
        "steps": [dict(step) for step in spec["steps"]],
        "operators": {name: dict(tree) for name, tree in spec["operators"].items()},
        "params": {name: dict(tree) for name, tree in spec["params"].items()},
        "inputs": {name: dict(tree) for name, tree in spec["inputs"].items()},
    }
    for key in ("graph", "steps", "environment_lock", "slots", "asset_plan"):
        if key in overlay:
            spec[key] = overlay[key]
    parameters = overlay.get("parameters")
    if isinstance(parameters, Mapping):
        for step_id, values in parameters.items():
            if not isinstance(values, Mapping):
                raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"parameters for {step_id} must be an object")
            spec["params"][str(step_id)] = {"parameters.json": canonical_bytes(dict(values))}

    files = overlay.get("files") or {}
    if files:
        # Map source-layout paths onto the spec dictionaries.
        for relative, payload in files.items():
            if isinstance(payload, str):
                payload = payload.encode("utf-8")
            relative = str(relative).replace("\\", "/")
            validate_relative(relative)
            if relative in {"graph.json", "steps.json", "parameters.json", "environment.lock.json", "slots.json", "asset-plan.json"}:
                if relative == "parameters.json" and not isinstance(payload, bytes):
                    continue
                parsed = json.loads(payload.decode("utf-8"))
                if relative == "graph.json":
                    spec["graph"] = parsed
                elif relative == "steps.json":
                    spec["steps"] = parsed
                    spec["params"] = {step["step_id"]: spec["params"].get(step["step_id"], {}) for step in parsed}
                elif relative == "parameters.json":
                    for step_id, values in parsed.items():
                        spec["params"][str(step_id)] = {"parameters.json": canonical_bytes(dict(values))}
                elif relative == "environment.lock.json":
                    spec["environment_lock"] = parsed
                elif relative == "slots.json":
                    spec["slots"] = parsed
                else:
                    _check_asset_plan_payload(parsed)
                    spec["asset_plan"] = parsed
                continue
            parts = relative.split("/")
            if parts[0] == "operators" and len(parts) >= 3:
                spec["operators"].setdefault(parts[1], {})["/".join(parts[2:])] = payload
            elif parts[0] == "params" and len(parts) >= 3:
                spec["params"].setdefault(parts[1], {})["/".join(parts[2:])] = payload
            elif parts[0] == "inputs" and len(parts) >= 3:
                spec["inputs"].setdefault(parts[1], {})["/".join(parts[2:])] = payload
            else:
                raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"overlay path is not editable: {relative}")

    for relative in overlay.get("remove") or []:
        relative = str(relative).replace("\\", "/")
        parts = relative.split("/")
        bucket = {"operators": "operators", "params": "params", "inputs": "inputs"}.get(parts[0])
        if bucket is None or len(parts) < 3:
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"cannot remove {relative}")
        spec[bucket].get(parts[1], {}).pop("/".join(parts[2:]), None)
    return spec


# ---------------------------------------------------------------------------
# Graph bindings (owned by operon/libraries/binding.py; never re-implemented here)


def _binding_module() -> Any | None:
    """Return the node-binding module when the host has it.

    Capsule code must not resolve bindings itself: it preserves the fields a
    graph already carries and asks the library layer to validate them.  The
    module is imported lazily (and through importlib so a test can inject it)
    because node-binding lands separately.
    """

    import importlib

    try:
        return importlib.import_module("operon.libraries.binding")
    except Exception:  # noqa: BLE001 - a missing optional layer is reported, not raised
        return None


def _graph_nodes(graph: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    nodes = graph.get("nodes") if isinstance(graph, Mapping) else None
    if not isinstance(nodes, list):
        return []
    return [node for node in nodes if isinstance(node, Mapping)]


def _node_binding(node: Mapping[str, Any]) -> dict:
    source = node.get("source") if isinstance(node.get("source"), Mapping) else {}

    def field(name: str) -> str:
        value = node.get(name)
        if value in (None, ""):
            value = source.get(name)
        return str(value) if value not in (None, "") else ""

    return {
        "node": str(node.get("id") or node.get("node_id") or ""),
        "operator": field("operator"),
        "library": field("library"),
        "library_version": field("library_version"),
    }


def graph_payload(graph: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the internal graph of a ``operon.graph/1`` envelope or the graph itself."""

    if isinstance(graph.get("graph"), Mapping):
        return graph["graph"]  # type: ignore[return-value]
    return graph


def binding_table(graph: Mapping[str, Any]) -> list[dict]:
    """Return the explicit node-binding table the UI shows for a capsule graph."""

    table = []
    for node in _graph_nodes(graph_payload(graph)):
        binding = _node_binding(node)
        if not binding["operator"] and not binding["library"]:
            continue
        binding["bound"] = bool(binding["library"] and binding["library_version"] and binding["operator"])
        table.append(binding)
    return sorted(table, key=lambda item: item["node"] or item["operator"])


GRAPH_FORMAT = "operon.graph/1"


def graph_sha_of(graph: Mapping[str, Any]) -> str:
    """The identity digest of a capsule graph.

    A ``operon.graph/1`` envelope declares ``graph_sha256``; the capsule pins that
    declared value so a capsule's graph and the manifest cannot drift.  Older
    capsule graph files are raw objects and pin the canonical file digest.
    """

    if isinstance(graph.get("graph"), Mapping) and graph.get("format") == GRAPH_FORMAT:
        declared = str(graph.get("graph_sha256") or "")
        if declared:
            return declared
    return hashlib.sha256(canonical_bytes(graph)).hexdigest()


def graph_check(root: Path, manifest: Mapping[str, Any]) -> dict:
    """The capsule stores its graph verbatim; the manifest pins its identity hash."""

    graph_path = root / "graph.json"
    expected = str(manifest.get("graph_sha256") or "")
    if not graph_path.is_file():
        return {"name": "graph", "code": GRAPH_SHA256_MISMATCH, "ok": False,
                "detail": "graph.json is missing", "graph_sha256": "", "graph_schema": ""}
    data = graph_path.read_bytes()
    file_sha = hashlib.sha256(data).hexdigest()
    payload: Mapping[str, Any] | None = None
    schema = ""
    try:
        loaded = json.loads(data.decode("utf-8"))
        if isinstance(loaded, Mapping):
            payload = loaded
            internal = graph_payload(loaded)
            schema = str(internal.get("format") or internal.get("schema") or loaded.get("format") or "")
    except (ValueError, UnicodeDecodeError):
        payload = None
    declared = ""
    if payload is not None and isinstance(payload.get("graph"), Mapping):
        declared = str(payload.get("graph_sha256") or "")

    candidates = {value for value in (file_sha, declared) if value}
    detail = "graph bytes match manifest graph_sha256"
    ok = bool(expected) and expected in candidates
    if payload is not None and declared:
        # Recompute the protocol digest when the graph layer is present: a
        # capsule must not carry a stale envelope digest.
        try:
            from operon.planning.graph_protocol import graph_sha256 as protocol_digest
            from operon.planning.graph_protocol import validate_graph_document

            recomputed = protocol_digest(validate_graph_document(payload))
        except Exception as error:  # noqa: BLE001 - missing/broken graph layer is reported, not raised
            detail = f"graph envelope present but not recomputable: {error}"
            ok = ok and expected == declared
        else:
            ok = bool(expected) and expected == recomputed == declared
            detail = ("graph envelope and protocol digest match manifest graph_sha256" if ok
                      else "graph envelope digest does not match the manifest")
    elif not ok:
        detail = "graph.json bytes do not match manifest graph_sha256"
    return {
        "name": "graph",
        "code": GRAPH_SHA256_MISMATCH,
        "ok": ok,
        "detail": detail,
        "graph_sha256": declared or file_sha,
        "expected_graph_sha256": expected,
        "graph_schema": schema,
    }


def _declares_bindings(payload: Mapping[str, Any], table: list[dict]) -> bool:
    """True when the graph asserts library bindings (graph v1 or legacy nodes)."""

    if any(item.get("library") or item.get("library_version") for item in table):
        return True
    graph = payload.get("graph") if isinstance(payload.get("graph"), Mapping) else payload
    if isinstance(graph, Mapping):
        if graph.get("operon.libraries.binding") or graph.get("bindings"):
            return True
        libraries = graph.get("libraries")
        if isinstance(libraries, Mapping) and libraries:
            return True
        for node in graph.get("nodes") or []:
            if isinstance(node, Mapping) and (
                    node.get("operator_binding") or node.get("library_binding")
                    or node.get("library") or node.get("library_version")):
                return True
    return False


def manifest_inputs(manifest: Mapping[str, Any]) -> dict[str, list[dict]]:
    """Group a v1 manifest's step input lists by input node (``inputs/<node>``)."""

    grouped: dict[str, list[dict]] = {}
    for step in manifest.get("steps") or []:
        if not isinstance(step, Mapping):
            continue
        for item in step.get("inputs") or []:
            if not isinstance(item, Mapping):
                continue
            parts = str(item.get("path") or "").split("/")
            if len(parts) < 3 or parts[0] != "inputs":
                continue
            grouped.setdefault(parts[1], []).append(dict(item))
    return {node: sorted(items, key=lambda entry: entry.get("path", ""))
            for node, items in sorted(grouped.items())}


def legacy_inputs(payload: Any) -> dict[str, list[dict]]:
    """Convert a pre-freeze ``inputs.json`` index into the manifest input shape.

    The frozen layout keeps only real files under ``inputs/``; the index existed
    only in capsules built before the protocol audit. Reading one is tolerated so
    old local stores keep running, but new builds never write it.
    """

    if not isinstance(payload, Mapping):
        return {}
    converted: dict[str, list[dict]] = {}
    for node, value in payload.items():
        entries: list[dict] = []
        if isinstance(value, list):
            entries = [dict(item) for item in value if isinstance(item, Mapping)]
        elif isinstance(value, Mapping):
            files = value.get("files")
            if isinstance(files, list):
                entries = [dict(item) for item in files if isinstance(item, Mapping)]
            else:
                for relative, item in value.items():
                    if isinstance(item, Mapping):
                        entry = {"path": f"inputs/{node}/{relative}"}
                        if "sha256" in item:
                            entry["sha256"] = item["sha256"]
                        if "size" in item:
                            entry["size"] = item["size"]
                        entries.append(entry)
        if entries:
            converted[str(node)] = sorted(entries, key=lambda entry: entry.get("path", ""))
    return converted


def run_inputs(plan: Path, manifest: Mapping[str, Any]) -> dict[str, list[dict]]:
    """The inputs a run records: the manifest first, a legacy index only as fallback."""

    inputs = manifest_inputs(manifest)
    if inputs:
        return inputs
    legacy = plan / "inputs.json"
    if legacy.is_file():
        try:
            payload = json.loads(legacy.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return legacy_inputs(payload)
    return {}


def _binding_graph_view(graph):
    if not isinstance(graph, Mapping):
        return graph
    nodes = []
    for index, item in enumerate(graph.get("nodes") or []):
        if not isinstance(item, Mapping):
            continue
        node = dict(item)
        node.pop("slot", None)
        node.setdefault("kind", "operator" if node.get("operator") else "source")
        node.setdefault("position", {"x": float(index * 200), "y": 0.0})
        nodes.append(node)
    edges = []
    for index, item in enumerate(graph.get("edges") or []):
        if not isinstance(item, Mapping):
            continue
        edge = dict(item)
        if "source" not in edge and "from" in edge:
            edge["source"] = edge.get("from")
        if "target" not in edge and "to" in edge:
            edge["target"] = edge.get("to")
        edge.pop("from", None)
        edge.pop("to", None)
        edge.setdefault("id", "e" + str(index + 1))
        edges.append(edge)
    view = {
        "schema_version": 2,
        "name": str(graph.get("name") or "graph"),
        "base_dir": ".",
        "nodes": nodes,
        "edges": edges,
    }
    for key in ("memory", "params", "runtime", "manifest_extra", "plugin_lock", "interface"):
        if key in graph:
            view[key] = graph[key]
    return view


def validate_bindings(graph: Mapping[str, Any], *, installed: Any = None) -> dict:
    """Ask the library layer to validate graph bindings, mapping failures to codes."""

    payload = _binding_graph_view(graph_payload(graph))
    table = binding_table(payload)
    module = _binding_module()
    graph = _binding_graph_view(graph)
    validator = getattr(module, "validate_graph_bindings", None) if module is not None else None
    declared = _declares_bindings(payload, table)
    if validator is None or not declared:
        # Fail closed: a graph that declares bindings cannot be accepted when the
        # validator is unavailable.  Only legacy graphs with no binding
        # declarations may skip validation (a graph without ``library`` /
        # ``library_version`` on its operator nodes is legacy, even when the
        # validator module happens to be importable).
        if declared:
            return {
                "ok": False,
                "skipped": False,
                "code": GRAPH_BINDING_REQUIRED,
                "detail": "binding validator missing",
                "table": table,
                "problems": [{"code": GRAPH_BINDING_REQUIRED,
                              "message": "binding validator missing"}],
            }
        return {
            "ok": True,
            "skipped": True,
            "code": None,
            "detail": "legacy graph without binding declarations",
            "table": table,
        }
    try:
        outcome = validator(dict(payload), installed=installed)
    except Exception as error:  # noqa: BLE001 - a broken validator must refuse, not crash
        return {
            "ok": False,
            "skipped": False,
            "code": GRAPH_BINDING_REQUIRED,
            "detail": f"binding validation failed: {error}",
            "table": table,
            "problems": [{"code": GRAPH_BINDING_REQUIRED, "message": str(error)}],
        }

    if isinstance(outcome, (list, tuple)):
        reports = [dict(item) for item in outcome if isinstance(item, Mapping)]
        failing = [item for item in reports if str(item.get("status") or "") != "bound"]
        table = [
            {
                "node": str(item.get("node_id") or ""),
                "operator": str(item.get("operator") or ""),
                "library": str(item.get("library") or ""),
                "library_version": str(item.get("library_version") or ""),
                "status": str(item.get("status") or ""),
                "bound": str(item.get("status") or "") == "bound",
            }
            for item in reports
        ]
        if not failing:
            return {"ok": True, "skipped": False, "code": None,
                    "detail": "graph bindings verified", "table": table, "problems": [], "reports": reports}
        problems = [
            {
                "code": _BINDING_STATUS_CODE.get(str(item.get("status") or ""), GRAPH_BINDING_REQUIRED),
                "message": "; ".join(str(reason) for reason in item.get("reasons") or []) or str(item.get("status") or ""),
                "node": str(item.get("node_id") or ""),
            }
            for item in failing
        ]
        first = problems[0]
        return {"ok": False, "skipped": False, "code": first["code"],
                "detail": first["message"] or "graph bindings are incomplete",
                "problems": problems, "table": table, "reports": reports}

    problems: list[dict] = []
    if isinstance(outcome, Mapping):
        raw = outcome.get("errors") or outcome.get("problems") or []
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, Mapping):
                    problems.append({"code": str(item.get("code") or GRAPH_BINDING_REQUIRED), "message": str(item.get("message") or item.get("detail") or "")})
                else:
                    problems.append({"code": GRAPH_BINDING_REQUIRED, "message": str(item)})
        if outcome.get("ok") is False and not problems:
            problems.append({"code": GRAPH_BINDING_REQUIRED, "message": "graph bindings are incomplete"})
    elif outcome is False:
        problems.append({"code": GRAPH_BINDING_REQUIRED, "message": "graph bindings are incomplete"})
    if problems:
        first = problems[0]
        code = first["code"]
        if code not in _BINDING_CODES:
            code = GRAPH_BINDING_REQUIRED
        return {"ok": False, "skipped": False, "code": code,
                "detail": first["message"] or "graph bindings are incomplete",
                "problems": problems, "table": table}
    return {"ok": True, "skipped": False, "code": None, "detail": "graph bindings verified", "table": table}


# ---------------------------------------------------------------------------
# Service


class CapsuleService:
    """Local capsule store shared by every adapter."""

    def __init__(
        self,
        root: str | os.PathLike[str],
        *,
        created_by: str = "local",
        tool_version: str | None = None,
        max_archive_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
        library_check: LibraryCheck | None = None,
        application: Any = None,
    ) -> None:
        self.application = application
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.created_by = created_by
        self.tool_version = tool_version or _tool_version()
        self.max_archive_bytes = int(max_archive_bytes)
        self.library_check = library_check

    # -- paths ------------------------------------------------------------
    def capsule_dir(self, capsule_id: str) -> Path:
        return self.root / capsule_id

    def plan_root(self, capsule_id: str) -> Path:
        return self.capsule_dir(capsule_id) / "plan"

    def results_root(self, capsule_id: str) -> Path:
        return self.capsule_dir(capsule_id) / "results"

    def results_file(self, capsule_id: str) -> Path:
        return self.capsule_dir(capsule_id) / "results.json"

    def identity_file(self, capsule_id: str) -> Path:
        return self.capsule_dir(capsule_id) / "identity.json"

    def source_file(self, capsule_id: str) -> Path:
        return self.capsule_dir(capsule_id) / "source.json"

    def acceptance_file(self, capsule_id: str) -> Path:
        return self.capsule_dir(capsule_id) / "acceptance.json"

    def runs_dir(self, capsule_id: str) -> Path:
        return self.capsule_dir(capsule_id) / "runs"

    def export_dir(self) -> Path:
        return self.root / "exports"

    def receipt_dir(self, capsule_id: str, run_id: str) -> Path:
        return self.runs_dir(capsule_id) / run_id / "receipt"

    def history_dir(self) -> Path:
        """The executing tree's authoritative receipt history (RECEIPT-STATE-v1 s1).

        ``data/history/runs/<run_id>/`` sits beside the capsule store, so the
        anchor never travels inside a capsule; only the delivery copy does.
        """
        return self.root.parent / "history" / "runs"

    def history_events(self, run_id: str) -> Path:
        return self.history_dir() / run_id / "events.log"

    def run_receipt_path(self, capsule_id: str, run_id: str) -> Path:
        return self.runs_dir(capsule_id) / run_id / RUN_RECEIPT_NAME

    def _executor_key(self) -> bytes:
        """The store's executor key: one Ed25519 key, created on first write."""
        path = self.root / "keys" / "executor.key"
        if not path.is_file():
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            from cryptography.hazmat.primitives import serialization

            key = Ed25519PrivateKey.generate().private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption(),
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(key)
            try:
                path.chmod(0o600)
            except OSError:
                pass
        return path.read_bytes()

    def _append_run_event(self, capsule_id: str, run_id: str, event: dict) -> dict:
        """Append one signed v1 ledger line to the anchor and the delivery ledger.

        The anchor (``data/history/runs/<run_id>/``) is authoritative; the copy
        under ``runs/<run_id>/receipt/`` travels with a returned capsule so the
        building side can audit the run offline (CAPSULE-MANIFEST-v1 7.4).
        """
        signed = receipt_events.append_event(
            self.history_events(run_id), event, self._executor_key(), capsule_id=capsule_id)
        delivery = self.receipt_dir(capsule_id, run_id) / "events.log"
        try:
            delivery.parent.mkdir(parents=True, exist_ok=True)
            with open(delivery, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(signed, ensure_ascii=False, sort_keys=True) + "\n")
        except OSError:
            pass  # the anchor is authoritative; a lost copy never fails a run
        _write_json(
            self.history_dir() / run_id / "anchor.json",
            {
                "capsule_id": capsule_id,
                "epoch": int(signed.get("epoch") or 1),
                "head_seq": int(signed.get("seq") or 0),
                "head_sha256": str(signed.get("sha256") or ""),
                "holder": str(signed.get("executed_by") or self.created_by or ""),
                "updated_at": _now(),
            },
        )
        return signed

    @staticmethod
    def _require_id(capsule_id: Any) -> str:
        value = str(capsule_id or "")
        if not CAPSULE_ID_PATTERN.match(value):
            raise CapsuleError(CAPSULE_ID_INVALID, f"not a capsule id: {value!r}")
        return value

    # -- records ----------------------------------------------------------
    def _identity(self, capsule_id: str) -> dict:
        capsule_id = self._require_id(capsule_id)
        path = self.identity_file(capsule_id)
        if not path.is_file():
            raise CapsuleError(CAPSULE_NOT_FOUND, f"no capsule {capsule_id} in {self.root}")
        try:
            return load_identity(path)
        except CapsuleError as error:
            raise CapsuleError(CAPSULE_IDENTITY_MISMATCH, f"{capsule_id}: {error.message}") from error

    def _acceptance(self, capsule_id: str) -> dict | None:
        path = self.acceptance_file(capsule_id)
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return dict(payload) if isinstance(payload, Mapping) else None

    def _source(self, capsule_id: str) -> dict | None:
        path = self.source_file(capsule_id)
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return dict(payload) if isinstance(payload, Mapping) else None

    def _results_record(self, capsule_id: str) -> dict:
        path = self.results_file(capsule_id)
        if not path.is_file():
            return {"schema": RESULTS_SCHEMA, "entries": []}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise CapsuleError(CAPSULE_MANIFEST_INVALID, f"unreadable results.json: {error}") from error
        return {"schema": RESULTS_SCHEMA, "entries": _declared_results(payload)}

    def _has_results(self, capsule_id: str) -> bool:
        return bool(self._results_record(capsule_id)["entries"])

    def _verified(self, capsule_id: str) -> dict:
        identity = self._identity(capsule_id)
        plan = self.plan_root(capsule_id)
        if not plan.is_dir():
            raise CapsuleError(CAPSULE_NOT_FOUND, f"capsule {capsule_id} has no plan tree")
        result = verify_capsule(
            str(plan),
            expected_plan_sha256=str(identity.get("plan_sha256") or ""),
            trust=str(identity.get("trust") or "built-local"),
            identity_path=str(self.identity_file(capsule_id)),
        )
        if result.get("identity") is None:
            raise CapsuleError(CAPSULE_IDENTITY_MISMATCH, f"{capsule_id}: plan tree has no matching identity")
        return result

    def _write_acceptance(self, capsule_id: str, record: dict) -> dict:
        _write_json(self.acceptance_file(capsule_id), record)
        return record

    def _operators(self, manifest: Mapping[str, Any]) -> list[str]:
        return sorted({str(step.get("operator") or "") for step in manifest.get("steps", []) if step.get("operator")})

    def _installed_payload(self) -> Any:
        """Installed-library registry when the host exposes one (None = seed root)."""
        application = self.application
        if application is None:
            check = getattr(self, "library_check", None)
            return getattr(check, "installed", None) if check is not None else None
        for name in ("libraries", "library", "installed_libraries"):
            payload = getattr(application, name, None)
            if payload is not None:
                return payload
        return None

    def _library(self, manifest: Mapping[str, Any]) -> dict:
        operators = self._operators(manifest)
        if self.library_check is None:
            return {
                "ok": False,
                "code": LIBRARY_MISSING,
                "detail": "library state is not available in this context",
                "missing": operators,
            }
        try:
            report = dict(self.library_check(operators) or {})
        except Exception as error:  # noqa: BLE001 - a broken check must refuse, not crash
            return {"ok": False, "code": LIBRARY_MISSING, "detail": f"library check failed: {error}", "missing": operators}
        report.setdefault("ok", False)
        report.setdefault("code", None if report["ok"] else LIBRARY_MISSING)
        report.setdefault("detail", "library check")
        report.setdefault("missing", [])
        return report

    def _checks(
        self,
        capsule_id: str,
        *,
        verified: dict | None = None,
        failure: CapsuleError | None = None,
        graph: Mapping[str, Any] | None = None,
        plan: Path | None = None,
    ) -> dict:
        has_results = self._has_results(capsule_id)
        checks = [
            {
                "name": "results",
                "code": CAPSULE_HAS_RESULTS,
                "ok": not has_results,
                "detail": "capsule carries results; repack with --strip-results before running" if has_results else "no results attached",
            },
            {
                "name": "plan",
                "code": PLAN_NOT_READY,
                "ok": verified is not None,
                "detail": failure.message if failure is not None else "manifest, encoding, digests and identity verified",
            },
        ]
        manifest: Mapping[str, Any] = (verified or {}).get("manifest") or {}
        if not manifest:
            path = self.plan_root(capsule_id) / "manifest.json"
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                manifest = payload if isinstance(payload, Mapping) else {}
            except (OSError, ValueError):
                manifest = {}
        if plan is not None and manifest:
            checks.append(graph_check(plan, manifest))
        if graph is not None:
            _inst = self._installed_payload()
            binding = validate_bindings(graph, installed=_inst)
            checks.append(
                {
                    "name": "bindings",
                    "code": binding.get("code") or GRAPH_BINDING_REQUIRED,
                    "ok": bool(binding.get("ok")),
                    "detail": binding.get("detail"),
                    "skipped": bool(binding.get("skipped")),
                    "bindings": binding.get("table") or [],
                    "problems": binding.get("problems") or [],
                }
            )
        library = self._library(manifest)
        checks.append({"name": "library", "code": LIBRARY_MISSING, "ok": bool(library.get("ok")), "detail": library.get("detail"), "missing": library.get("missing", [])})
        refusals = [check["code"] for check in checks if not check["ok"]]
        return {"runnable": not refusals, "checks": checks, "refusals": refusals}

    def _report(self, capsule_id: str) -> dict:
        capsule_id = self._require_id(capsule_id)
        identity = self._identity(capsule_id)
        plan = self.plan_root(capsule_id)
        if not plan.is_dir():
            raise CapsuleError(CAPSULE_NOT_FOUND, f"capsule {capsule_id} has no plan tree")
        manifest: dict | None = None
        manifest_sha256: str | None = None
        failure: CapsuleError | None = None
        try:
            result = self._verified(capsule_id)
            manifest = result["manifest"]
            manifest_sha256 = result.get("manifest_sha256")
        except CapsuleError as error:
            failure = error
            path = plan / "manifest.json"
            if path.is_file():
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(payload, dict):
                        manifest = payload
                except (OSError, ValueError):
                    manifest = None
        try:
            files, directories, size = _tree_stats(plan)
        except CapsuleError as error:
            files, directories, size = 0, 0, 0
            failure = failure or error
        try:
            results = self._results_record(capsule_id)
        except CapsuleError:
            results = {"schema": RESULTS_SCHEMA, "entries": []}
        graph: dict | None = None
        graph_path = plan / "graph.json"
        if graph_path.is_file():
            try:
                payload = json.loads(graph_path.read_text(encoding="utf-8"))
                if isinstance(payload, Mapping):
                    graph = dict(payload.get("graph") if isinstance(payload.get("graph"), Mapping) else payload)
            except (OSError, ValueError):
                graph = None
        bindings = binding_table(graph or {})
        checks = self._checks(
            capsule_id,
            verified={"manifest": manifest} if (manifest and failure is None) else None,
            failure=failure,
            graph=graph,
            plan=plan,
        )
        graph_detail = next((check for check in checks["checks"] if check.get("name") == "graph"), {})
        acceptance = self._acceptance(capsule_id)
        decision = acceptance.get("decision") if acceptance else None
        return {
            "schema": SERVICE_SCHEMA,
            "capsule_id": capsule_id,
            "plan_sha256": identity.get("plan_sha256"),
            "verified": failure is None,
            "ok": failure is None,
            "error": {"code": failure.code, "message": failure.message} if failure else None,
            "identity": identity,
            "manifest": manifest,
            "manifest_sha256": manifest_sha256,
            "status": decision or "pending",
            "acceptance": acceptance,
            "source": self._source(capsule_id),
            "has_results": bool(results["entries"]),
            "results": results,
            "runnable": checks["runnable"],
            "checks": checks["checks"],
            "refusals": checks["refusals"],
            "bindings": bindings,
            "graph_sha256": graph_detail.get("graph_sha256") or "",
            "graph_schema": graph_detail.get("graph_schema") or "",
            "path": str(plan),
            "files": files,
            "directories": directories,
            "size_bytes": size,
        }

    # -- commands ---------------------------------------------------------
    def _publish(self, staging_plan: Path, staging_results: Path | None, results_record: dict | None) -> str:
        plan_sha256 = plan_digest(str(staging_plan))
        capsule_id = capsule_id_for(plan_sha256)
        target = self.plan_root(capsule_id)
        if target.exists():
            shutil.rmtree(staging_plan.parent, ignore_errors=True)
            return capsule_id
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staging_plan, target)
        try:
            if results_record and results_record.get("entries"):
                source_results = staging_results if staging_results is not None else staging_plan.parent / "results"
                if source_results.is_dir():
                    shutil.copytree(source_results, self.results_root(capsule_id))
                _write_json(self.results_file(capsule_id), results_record)
        except BaseException:
            shutil.rmtree(self.capsule_dir(capsule_id), ignore_errors=True)
            raise
        return capsule_id

    def build(
        self,
        source: str | os.PathLike[str],
        *,
        created_at: str | None = None,
        created_by: str | None = None,
        trust: str = "built-local",
        sdk_sha256: str | None = None,
        results: bool = True,
        overlay: Mapping[str, Any] | None = None,
        overlay_dir: str | os.PathLike[str] | None = None,
    ) -> dict:
        if trust not in TRUST_LEVELS:
            raise CapsuleError(CAPSULE_IDENTITY_MISMATCH, f"unknown trust level: {trust!r}")
        spec = _load_source(Path(source), results=results)
        if overlay_dir is not None:
            overlay = {**(overlay or {}), **_overlay_dir(overlay_dir)}
        spec = _apply_overlay(spec, overlay)
        staging = self.root / ".staging" / uuid.uuid4().hex
        plan = staging / "plan"
        try:
            staged = stage_capsule(
                str(plan),
                graph=spec["graph"],
                steps=spec["steps"],
                operators=spec["operators"],
                params=spec["params"],
                inputs=spec["inputs"],
                environment_lock=spec["environment_lock"],
                slots=spec["slots"],
                sdk_sha256=sdk_sha256 if sdk_sha256 is not None else spec["sdk_sha256"],
                created_by=created_by or self.created_by,
                tool_version=self.tool_version,
                created_at=created_at,
                capsules_root=str(staging / ".studio"),
                trust=trust,
                asset_plan=spec["asset_plan"],
            )
            capsule_id = str(staged["capsule_id"])
            plan_sha256 = str(staged["plan_sha256"])
            target_plan = self.plan_root(capsule_id)
            if target_plan.exists():
                if plan_digest(str(target_plan)) != plan_sha256:
                    raise CapsuleError(CAPSULE_EXISTS, f"{capsule_id} already exists with different content; remove it first")
                return {**self.inspect(capsule_id), "built": False}
            if spec["results"]["entries"]:
                for relative, payload in spec["results_files"].items():
                    _write_bytes(staging / "results" / relative, payload)
            published = self._publish(
                plan,
                staging / "results" if (staging / "results").is_dir() else None,
                spec["results"],
            )
            identity = make_identity(
                published,
                plan_sha256,
                created_at=created_at or _now(),
                created_by=created_by or self.created_by,
                size=sum(entry["size"] for entry in spec["results"]["entries"]),
                trust=trust,
            )
            write_identity(self.root, identity)
            if spec["results"]["entries"]:
                _write_json(self.results_file(published), spec["results"])
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return {**self.inspect(published), "built": True}

    def inspect(self, capsule_id: str) -> dict:
        return self._report(capsule_id)

    def asset_plan(self, capsule_id: str) -> dict:
        capsule_id = self._require_id(capsule_id)
        path = self.plan_root(capsule_id) / "asset-plan.json"
        if not path.is_file():
            raise CapsuleError(CAPSULE_ASSET_PLAN_INVALID, "capsule stores no asset plan")
        payload = _read_json(path)
        return payload if isinstance(payload, Mapping) else {}  # type: ignore[return-value]

    def open_preview(self, capsule_id_or_archive: Any) -> dict:
        """Open a capsule for viewing only: no run, no accept, no library install."""
        opened = False
        if hasattr(capsule_id_or_archive, "read") or isinstance(capsule_id_or_archive, (bytes, bytearray)):
            report = self.import_archive(capsule_id_or_archive)
            opened = True
        else:
            value = str(capsule_id_or_archive)
            path = Path(value)
            if path.suffix in {".capsule", ".zip"} or (path.exists() and path.is_file()):
                report = self.import_archive(path)
                opened = True
            elif path.is_dir():
                identity_file = path / "identity.json"
                if not identity_file.is_file() and (path.parent / "identity.json").is_file():
                    # ``<root>/<capsule_id>/plan`` opens the capsule that owns it.
                    identity_file = path.parent / "identity.json"
                if not identity_file.is_file():
                    raise CapsuleError(CAPSULE_ID_INVALID, f"not a capsule directory: {value}")
                try:
                    record = json.loads(identity_file.read_text(encoding="utf-8"))
                except (OSError, ValueError) as error:
                    raise CapsuleError(CAPSULE_ID_INVALID, f"capsule directory has no readable identity: {error}") from None
                if not isinstance(record, Mapping):
                    raise CapsuleError(CAPSULE_ID_INVALID, "capsule identity is not an object")
                report = self._report(self._require_id(record.get("capsule_id")))
            else:
                report = self._report(self._require_id(value))
        capsule_id = report["capsule_id"]
        plan = self.plan_root(capsule_id)
        graph = {}
        graph_path = plan / "graph.json"
        if graph_path.is_file():
            try:
                graph = json.loads(graph_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                graph = {}
        environment_lock = {}
        lock_path = plan / "environment.lock.json"
        if lock_path.is_file():
            try:
                environment_lock = json.loads(lock_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                environment_lock = {}
        steps = []
        for step in (report.get("manifest") or {}).get("steps", []) or []:
            step_id = str(step.get("step_id") or "")
            parameters = {}
            params_dir = plan / "params" / step_id
            if params_dir.is_dir():
                for item in sorted(params_dir.iterdir()):
                    if item.is_file() and item.suffix == ".json":
                        try:
                            parameters[item.name] = json.loads(item.read_text(encoding="utf-8"))
                        except (OSError, ValueError):
                            parameters[item.name] = item.read_text(encoding="utf-8", errors="replace")
                    elif item.is_file():
                        parameters[item.name] = f"<{item.stat().st_size} bytes>"
            files = [item for item in (step.get("inputs") or [])
                     if isinstance(item, Mapping) and str(item.get("path") or "").startswith("inputs/")]
            node = (str(files[0].get("path") or "").split("/") + ["", ""])[1] if files else step_id
            inputs_dir = plan / "inputs" / node
            inputs = []
            if inputs_dir.is_dir():
                for item in sorted(inputs_dir.iterdir()):
                    if item.is_file():
                        inputs.append(
                            {
                                "path": item.relative_to(plan / "inputs").as_posix(),
                                "size": item.stat().st_size,
                                "sha256": _sha256_file(item),
                            }
                        )
            steps.append(
                {
                    "step_id": step_id,
                    "operator": step.get("operator"),
                    "effects": step.get("effects"),
                    "parameters": parameters,
                    "inputs": inputs,
                    "digests": {
                        "operator_sha256": step.get("operator_sha256"),
                        "params_sha256": step.get("params_sha256"),
                        "inputs_sha256": step.get("inputs_sha256"),
                    },
                }
            )
        return {
            "schema": PREVIEW_SCHEMA,
            "opened": opened,
            "capsule_id": capsule_id,
            "has_results": report["has_results"],
            "runnable": report["runnable"],
            "checks": report["checks"],
            "refusals": report["refusals"],
            "identity": report["identity"],
            "manifest": report.get("manifest"),
            "graph": graph,
            "environment_lock": environment_lock,
            "slots": (report.get("manifest") or {}).get("required_slots") or [],
            "steps": steps,
            "results": report["results"],
            "bindings": report.get("bindings") or [],
            "asset_plan": self._asset_plan(capsule_id),
            "source": report.get("source"),
            "acceptance": report.get("acceptance"),
            "path": str(plan),
        }

    def _asset_plan(self, capsule_id: str) -> dict | None:
        path = self.plan_root(capsule_id) / "asset-plan.json"
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return dict(payload) if isinstance(payload, Mapping) else None

    def list(self) -> list[dict]:
        items: list[dict] = []
        if not self.root.is_dir():
            return items
        for entry in sorted(self.root.iterdir(), key=lambda path: path.name):
            if not entry.is_dir() or entry.name.startswith(".") or not CAPSULE_ID_PATTERN.match(entry.name):
                continue
            try:
                identity = self._identity(entry.name)
            except CapsuleError:
                continue
            acceptance = self._acceptance(entry.name)
            decision = acceptance.get("decision") if acceptance else None
            try:
                results = self._results_record(entry.name)
            except CapsuleError:
                results = {"entries": []}
            manifest_path = entry / "plan" / "manifest.json"
            steps = 0
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(manifest, Mapping):
                    steps = len(manifest.get("steps") or [])
            except (OSError, ValueError):
                steps = 0
            items.append(
                {
                    "schema": SERVICE_SCHEMA,
                    "capsule_id": entry.name,
                    "plan_sha256": identity.get("plan_sha256"),
                    "trust": identity.get("trust"),
                    "created_at": identity.get("created_at"),
                    "created_by": identity.get("created_by"),
                    "slot_abi": identity.get("slot_abi"),
                    "status": decision or "pending",
                    "has_results": bool(results.get("entries")),
                    "results": len(results.get("entries") or []),
                    "steps": steps,
                    "size_bytes": identity.get("size") or 0,
                    "path": str(entry / "plan"),
                }
            )
        return items

    def remove(self, capsule_id: str, *, force: bool = False) -> dict:
        capsule_id = self._require_id(capsule_id)
        self._identity(capsule_id)
        acceptance = self._acceptance(capsule_id)
        if acceptance and acceptance.get("decision") == "accepted" and not force:
            raise CapsuleError(CAPSULE_ACCEPTED, f"{capsule_id} is accepted; reject it before removing, or pass force")
        shutil.rmtree(self.capsule_dir(capsule_id))
        return {"capsule_id": capsule_id, "removed": True, "force": bool(force)}

    def export(self, capsule_id: str, destination: str | os.PathLike[str] | None = None) -> dict:
        capsule_id = self._require_id(capsule_id)
        result = self._verified(capsule_id)
        identity = dict(result["identity"])
        scratch = self.root / ".staging" / uuid.uuid4().hex
        export_root = scratch / "export"
        try:
            shutil.copytree(self.plan_root(capsule_id), export_root / "plan", symlinks=False)
            record = self._results_record(capsule_id)
            if record["entries"]:
                results = self.results_root(capsule_id)
                if results.is_dir():
                    shutil.copytree(results, export_root / "results")
                _write_json(export_root / "results.json", record)
            _write_json(export_root / "identity.json", identity)
            if destination is None:
                target = self.export_dir() / f"{capsule_id}.zip"
            else:
                target = Path(destination)
                if target.is_dir() or str(destination).endswith(os.sep):
                    target = target / f"{capsule_id}.zip"
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name("." + target.name + ".tmp")
            try:
                _deterministic_zip(export_root, temporary)
                os.replace(temporary, target)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        archive_sha256 = _sha256_file(target)
        size = target.stat().st_size
        identity["archive_sha256"] = archive_sha256
        identity["size"] = size
        write_identity(self.root, identity)
        return {
            "capsule_id": capsule_id,
            "plan_sha256": identity.get("plan_sha256"),
            "has_results": bool(record["entries"]),
            "results": len(record["entries"]),
            "archive": str(target),
            "sha256": archive_sha256,
            "size": size,
            "identity": identity,
        }

    # -- runs and the returned capsule ------------------------------------
    def runs(self, capsule_id: str) -> list[str]:
        """Run ids present in the mutable run tree, sorted by name."""
        capsule_id = self._require_id(capsule_id)
        directory = self.runs_dir(capsule_id)
        if not directory.is_dir():
            return []
        return sorted(path.name for path in directory.iterdir() if path.is_dir())

    def _resolve_run_id(self, capsule_id: str, run_id: str | None = None) -> str:
        available = self.runs(capsule_id)
        if run_id:
            try:
                run_id = validate_relative(str(run_id))
            except CapsuleError as error:
                raise CapsuleError(CAPSULE_NOT_FOUND, f"not a run id: {run_id!r}") from error
            if run_id not in available:
                raise CapsuleError(CAPSULE_NOT_FOUND, f"{capsule_id} has no run {run_id!r}", {"runs": available})
            return run_id
        if len(available) == 1:
            return available[0]
        raise CapsuleError(CAPSULE_NOT_FOUND, f"{capsule_id} has {len(available)} runs; name the run to use", {"runs": available})

    @staticmethod
    def _run_outputs(run_dir: Path) -> list[dict]:
        """Every file below ``runs/<run_id>/results`` with its digest and size."""
        root = run_dir / "results"
        if not root.is_dir():
            return []
        entries = []
        for directory, dirnames, filenames in os.walk(root):
            dirnames.sort()
            filenames.sort()
            for name in filenames:
                path = Path(directory) / name
                entries.append(
                    {
                        "path": path.relative_to(run_dir).as_posix(),
                        "sha256": _sha256_file(path),
                        "size": path.stat().st_size,
                    }
                )
        return entries

    def _run_records(self, capsule_id: str, run_id: str) -> dict:
        """Summary of the signed run ledger that stays in the control area."""
        ledger = self.receipt_dir(capsule_id, run_id) / "events.log"
        if not ledger.is_file():
            return {"events": 0, "ledger_sha256": ""}
        events = sum(1 for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
        return {"events": events, "ledger_sha256": _sha256_file(ledger)}

    def write_run_receipt(self, capsule_id: str, run_id: str | None = None) -> dict:
        """Write ``runs/<run_id>/receipt.json`` (schema ``capsule-run-receipt/1``).

        The run tree is mutable, so this receipt is what makes a returned run
        checkable: outputs with digests, a ledger summary and the digest of the
        rest of the tree.  It is written inside ``runs/`` and never in ``plan/``.
        """
        capsule_id = self._require_id(capsule_id)
        identity = self._identity(capsule_id)
        run_id = self._resolve_run_id(capsule_id, run_id)
        run_dir = self.runs_dir(capsule_id) / run_id
        record: dict = {}
        try:
            record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = {}
        payload = {
            "schema": RUN_RECEIPT_SCHEMA,
            "capsule_id": capsule_id,
            "plan_sha256": str(identity.get("plan_sha256") or ""),
            "run_id": run_id,
            "status": str(record.get("status") or ""),
            "created_at": _now(),
            "outputs": self._run_outputs(run_dir),
            "records": self._run_records(capsule_id, run_id),
            "tree_sha256": run_tree_digest(str(run_dir)),
        }
        _write_json(run_dir / RUN_RECEIPT_NAME, payload)
        # The anchor side keeps the same delivery record next to events.log.
        _write_json(self.history_dir() / run_id / RUN_RECEIPT_NAME, payload)
        return payload

    def export_result(
        self,
        capsule_id: str,
        run_id: str | None = None,
        destination: str | os.PathLike[str] | None = None,
    ) -> dict:
        """Export the plan tree plus one (or every) run tree as a result capsule.

        The plan tree is only ever copied, so the archive keeps the original
        ``capsule_id``.  Each selected run gets a fresh receipt before the copy,
        so the archive describes itself; the zip itself is the deterministic
        one :meth:`export` uses.
        """
        capsule_id = self._require_id(capsule_id)
        result = self._verified(capsule_id)
        identity = dict(result["identity"])
        selected = [self._resolve_run_id(capsule_id, run_id)] if run_id else self.runs(capsule_id)
        if not selected:
            raise CapsuleError(CAPSULE_NOT_FOUND, f"{capsule_id} has no run tree to return")
        receipts = {rid: self.write_run_receipt(capsule_id, rid) for rid in selected}
        scratch = self.root / ".staging" / uuid.uuid4().hex
        export_root = scratch / "export"
        try:
            shutil.copytree(self.plan_root(capsule_id), export_root / "plan", symlinks=False)
            record = self._results_record(capsule_id)
            if record["entries"]:
                results = self.results_root(capsule_id)
                if results.is_dir():
                    shutil.copytree(results, export_root / "results")
                _write_json(export_root / "results.json", record)
            for rid in selected:
                shutil.copytree(self.runs_dir(capsule_id) / rid, export_root / "runs" / rid, symlinks=False)
            claim = dict(identity)
            claim["archive_sha256"] = ""
            claim["size"] = 0
            _write_json(export_root / "identity.json", claim)
            name = f"{capsule_id}-{selected[0]}.zip" if len(selected) == 1 else f"{capsule_id}.zip"
            if destination is None:
                target = self.export_dir() / name
            else:
                target = Path(destination)
                if target.is_dir() or str(destination).endswith(os.sep):
                    target = target / name
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name("." + target.name + ".tmp")
            try:
                _deterministic_zip(export_root, temporary)
                os.replace(temporary, target)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return {
            "capsule_id": capsule_id,
            "plan_sha256": str(identity.get("plan_sha256") or ""),
            "runs": selected,
            "run_id": selected[0] if len(selected) == 1 else "",
            "run_receipts": {
                rid: {"tree_sha256": receipts[rid]["tree_sha256"], "outputs": len(receipts[rid]["outputs"])}
                for rid in selected
            },
            "has_results": bool(record["entries"]),
            "archive": str(target),
            "sha256": _sha256_file(target),
            "size": target.stat().st_size,
        }

    def _install_runs(self, capsule_id: str, staging: Path, run_ids: list[str]) -> list[str]:
        """Move verified run trees into ``runs/``; never overwrite a run id."""
        target_root = self.runs_dir(capsule_id)
        target_root.mkdir(parents=True, exist_ok=True)
        installed = []
        for run_id in run_ids:
            source = staging / run_id
            destination = target_root / run_id
            if destination.exists():
                if run_tree_digest(str(destination)) != run_tree_digest(str(source)):
                    raise CapsuleError(CAPSULE_RETURN_INVALID, f"run {run_id} already exists with different content")
                continue
            os.replace(source, destination)
            installed.append(run_id)
        return installed

    def _materialise(self, archive: Any) -> tuple[bytes, str]:
        if isinstance(archive, (bytes, bytearray)):
            data = bytes(archive)
            name = "capsule.zip"
        elif hasattr(archive, "read"):
            data = archive.read()
            if not isinstance(data, (bytes, bytearray)):
                raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "archive stream must be binary")
            data = bytes(data)
            name = str(getattr(archive, "name", "capsule.zip"))
        else:
            try:
                path = Path(archive)
            except (TypeError, ValueError) as error:
                raise CapsuleError(CAPSULE_ARCHIVE_INVALID, str(error)) from error
            if not path.is_file():
                raise CapsuleError(CAPSULE_ARCHIVE_INVALID, f"archive not found: {path}")
            size = path.stat().st_size
            if size > self.max_archive_bytes:
                raise CapsuleError(CAPSULE_ARCHIVE_TOO_LARGE, f"archive exceeds {self.max_archive_bytes} bytes")
            data = path.read_bytes()
            name = path.name
        if len(data) > self.max_archive_bytes:
            raise CapsuleError(CAPSULE_ARCHIVE_TOO_LARGE, f"archive exceeds {self.max_archive_bytes} bytes")
        if not data:
            raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "archive is empty")
        return data, name

    def import_(self, archive: Any, **options: Any) -> dict:
        """Compatibility alias for peers that call the verb ``import``."""

        return self.import_archive(archive, **options)

    def import_archive(
        self,
        archive: Any,
        *,
        trust: str = "imported",
        created_by: str | None = None,
        source_name: str | None = None,
        expected_plan_sha256: str | None = None,
        expected_run_id: str | None = None,
        require_runs: bool = False,
        source_meta: Mapping[str, Any] | None = None,
    ) -> dict:
        """Import one archive; a ``returned`` archive also installs its runs.

        The builder passes ``expected_plan_sha256`` from its own identity, so a
        returned capsule can only ever add runs to the capsule it answers.  Any
        disagreement — plan digest, run tree, output digest — is refused with
        ``capsule_return_invalid`` *before* anything is installed.
        """

        if trust not in TRUST_LEVELS:
            raise CapsuleError(CAPSULE_IDENTITY_MISMATCH, f"unknown trust level: {trust!r}")
        data, name = self._materialise(archive)
        if source_name:
            name = source_name
        archive_sha256 = _sha256_bytes(data)
        scratch = self.root / ".tmp" / uuid.uuid4().hex
        scratch.mkdir(parents=True, exist_ok=True)
        published = False
        try:
            extracted = _extract_archive(data, scratch)
            claim = extracted["claim"]
            run_ids = list(extracted.get("runs") or [])
            if require_runs and not run_ids:
                raise CapsuleError(CAPSULE_RETURN_INVALID, "returned capsule carries no run tree")
            if expected_run_id:
                if expected_run_id not in run_ids:
                    raise CapsuleError(
                        CAPSULE_RETURN_INVALID,
                        f"returned capsule does not carry run {expected_run_id!r}",
                        {"runs": run_ids},
                    )
                run_ids = [expected_run_id]
            expected = ""
            claim_plan = str((claim or {}).get("plan_sha256") or "")
            if expected_plan_sha256:
                if claim_plan and claim_plan != expected_plan_sha256:
                    raise CapsuleError(
                        CAPSULE_RETURN_INVALID,
                        "returned capsule claims a different plan than the local capsule",
                        {"expected": expected_plan_sha256, "claimed": claim_plan},
                    )
                expected = expected_plan_sha256
            elif claim is not None:
                expected = claim_plan
                if not expected:
                    raise CapsuleError(CAPSULE_IDENTITY_MISMATCH, "identity claim carries no plan_sha256")
            check_plan_encoding(scratch / "plan")
            try:
                verified = verify_capsule(str(scratch / "plan"), expected_plan_sha256=expected or None, trust=trust)
            except CapsuleError as error:
                if expected_plan_sha256:
                    raise CapsuleError(
                        CAPSULE_RETURN_INVALID,
                        f"returned plan does not match the local capsule: {error.message}",
                        {"expected": expected_plan_sha256},
                    ) from None
                raise
            capsule_id = str(verified["capsule_id"])
            plan_sha256 = str(verified["plan_sha256"])
            runs = _verify_returned_runs(scratch / "runs", capsule_id, plan_sha256, run_ids) if run_ids else []
            returned = (
                {
                    "schema": RETURN_SCHEMA,
                    "capsule_id": capsule_id,
                    "plan_sha256": plan_sha256,
                    "run_id": runs[0]["run_id"] if len(runs) == 1 else "",
                    "runs": runs,
                    "outputs": sum(len(item["outputs"]) for item in runs),
                    "executor": str((source_meta or {}).get("executor") or ""),
                    "job_id": str((source_meta or {}).get("job_id") or ""),
                }
                if runs
                else None
            )
            target = self.plan_root(capsule_id)
            if target.exists():
                if plan_digest(str(target)) != plan_sha256:
                    raise CapsuleError(CAPSULE_EXISTS, f"{capsule_id} already exists with different content; remove it first")
                installed = self._install_runs(capsule_id, scratch / "runs", run_ids) if run_ids else []
                if returned is not None:
                    # A builder already owns the capsule; the returned archive is
                    # what makes this copy carry executor results, so its trust
                    # level is upgraded instead of creating a second capsule.
                    current = self._identity(capsule_id)
                    write_identity(
                        self.root,
                        make_identity(
                            capsule_id,
                            plan_sha256,
                            created_at=str(current.get("created_at") or _now()),
                            created_by=str(current.get("created_by") or self.created_by),
                            archive_sha256=archive_sha256,
                            size=len(data),
                            trust="returned",
                            slot_abi=int(current.get("slot_abi") or 1),
                        ),
                    )
                return {
                    **self.inspect(capsule_id),
                    "imported": False,
                    "already_present": True,
                    "runs": run_ids,
                    "installed_runs": installed,
                    "returned": returned,
                }
            record = None
            if extracted["has_results"]:
                record = json.loads((scratch / "results.json").read_text(encoding="utf-8"))
                files = _read_tree(scratch / "results") if (scratch / "results").is_dir() else {}
                if {entry["path"] for entry in _declared_results(record)} != set(files):
                    raise CapsuleError(CAPSULE_ARCHIVE_INVALID, "results.json does not match the results tree")
            published_id = self._publish(scratch / "plan", scratch / "results" if (scratch / "results").is_dir() else None, record)
            if published_id != capsule_id:
                raise CapsuleError(CAPSULE_IDENTITY_MISMATCH, "published plan changed identity")
            published = True
            installed = self._install_runs(capsule_id, scratch / "runs", run_ids) if run_ids else []
        finally:
            if not published:
                shutil.rmtree(scratch, ignore_errors=True)

        identity = make_identity(
            capsule_id,
            plan_sha256,
            created_at=_now(),
            created_by=created_by or self.created_by,
            archive_sha256=archive_sha256,
            size=len(data),
            trust=trust,
        )
        write_identity(self.root, identity)
        source = {
            "schema": SOURCE_SCHEMA,
            "kind": "archive",
            "name": name,
            "archive_sha256": archive_sha256,
            "size": len(data),
            "imported_at": identity["created_at"],
            "claimed_identity": claim,
            "has_results": bool(record and record.get("entries")),
            "runs": run_ids,
            "returned": bool(returned),
        }
        if source_meta:
            source["executor"] = str(source_meta.get("executor") or "")
            source["job_id"] = str(source_meta.get("job_id") or "")
        _write_json(self.source_file(capsule_id), source)
        return {
            **self.inspect(capsule_id),
            "imported": True,
            "already_present": False,
            "runs": run_ids,
            "installed_runs": installed,
            "returned": returned,
        }

    def _spec_from_capsule(self, capsule_id: str) -> dict:
        plan = self.plan_root(capsule_id)
        report = self._report(capsule_id)
        manifest = report.get("manifest") or {}
        graph = json.loads((plan / "graph.json").read_text(encoding="utf-8"))
        steps = [
            {"step_id": step["step_id"], "operator": step["operator"], "effects": step.get("effects", "pure")}
            for step in manifest.get("steps", [])
        ]
        operators: dict[str, dict[str, bytes]] = {}
        operators_root = plan / "operators"
        if operators_root.is_dir():
            for package in sorted(operators_root.iterdir()):
                if package.is_dir() and package.name not in _CACHE_DIRS:
                    operators[package.name] = _read_tree(package)
        params = {step["step_id"]: _read_tree(plan / "params" / step["step_id"]) for step in steps}
        inputs = {step["step_id"]: _read_tree(plan / "inputs" / step["step_id"]) for step in steps}
        environment_lock = {}
        lock_path = plan / "environment.lock.json"
        if lock_path.is_file():
            environment_lock = json.loads(lock_path.read_text(encoding="utf-8"))
        record = self._results_record(capsule_id)
        results_files = _read_tree(self.results_root(capsule_id)) if self.results_root(capsule_id).is_dir() else {}
        if not record["entries"] and results_files:
            record = _results_record(results_files)
        return {
            "graph": graph,
            "steps": steps,
            "operators": operators,
            "params": params,
            "inputs": inputs,
            "environment_lock": environment_lock,
            "slots": manifest.get("required_slots") or [],
            "asset_plan": self._asset_plan(capsule_id),
            "sdk_sha256": str((manifest.get("sdk") or {}).get("required_sdk_sha256") or ""),
            "results": record,
            "results_files": results_files,
        }

    def repack(
        self,
        capsule_id: str,
        *,
        keep_results: bool = False,
        overlay: Mapping[str, Any] | None = None,
        overlay_dir: str | os.PathLike[str] | None = None,
        created_by: str | None = None,
        trust: str = "built-local",
    ) -> dict:
        capsule_id = self._require_id(capsule_id)
        spec = self._spec_from_capsule(capsule_id)
        if overlay_dir is not None:
            overlay = {**(overlay or {}), **_overlay_dir(overlay_dir)}
        spec = _apply_overlay(spec, overlay)
        has_results = bool(spec["results"]["entries"])
        policy = "kept" if (keep_results and has_results) else "stripped"
        if policy == "stripped":
            spec["results"] = {"schema": RESULTS_SCHEMA, "entries": []}
            spec["results_files"] = {}

        staging = self.root / ".staging" / uuid.uuid4().hex
        plan = staging / "plan"
        try:
            stage_capsule(
                str(plan),
                graph=spec["graph"],
                steps=spec["steps"],
                operators=spec["operators"],
                params=spec["params"],
                inputs=spec["inputs"],
                environment_lock=spec["environment_lock"],
                slots=spec["slots"],
                sdk_sha256=spec["sdk_sha256"],
                created_by=created_by or self.created_by,
                tool_version=self.tool_version,
                capsules_root=str(staging / ".studio"),
                trust=trust,
                asset_plan=spec["asset_plan"],
            )
            manifest_path = plan / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["provenance"] = {"repacked_from": capsule_id, "results": policy}
            _write_json(manifest_path, manifest)
            check_plan_encoding(plan)
            new_sha = plan_digest(plan)
            new_id = capsule_id_for(new_sha)
            if self.plan_root(new_id).exists():
                return {**self.inspect(new_id), "repacked": False, "unchanged": True}
            if policy == "kept":
                record = spec["results"]
            else:
                record = {"schema": RESULTS_SCHEMA, "entries": []}
            if policy == "kept":
                declared = {entry["path"] for entry in record["entries"]}
                present = set(spec["results_files"])
                if declared != present:
                    raise CapsuleError(
                        CAPSULE_CONTENT_VIOLATION,
                        "results inventory does not match the results tree: "
                        + ", ".join(sorted(declared ^ present)),
                    )
                for relative, payload in spec["results_files"].items():
                    _write_bytes(staging / "results" / relative, payload)
            published = self._publish(plan, staging / "results" if (staging / "results").is_dir() else None, record)
            identity = make_identity(
                published,
                new_sha,
                created_at=_now(),
                created_by=created_by or self.created_by,
                size=sum(entry["size"] for entry in record["entries"]),
                trust=trust,
            )
            write_identity(self.root, identity)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return {**self.inspect(published), "repacked": True, "unchanged": False, "results_policy": policy}

    def accept(self, capsule_id: str, *, accepted_by: str | None = None, note: str | None = None) -> dict:
        capsule_id = self._require_id(capsule_id)
        identity = self._identity(capsule_id)
        base = {
            "schema": ACCEPTANCE_SCHEMA,
            "capsule_id": capsule_id,
            "plan_sha256": identity.get("plan_sha256"),
            "trust": identity.get("trust"),
            "source": self._source(capsule_id),
            "decided_by": accepted_by or self.created_by,
            "note": note,
        }
        graph: Mapping[str, Any] = {}
        graph_path = self.plan_root(capsule_id) / "graph.json"
        try:
            payload = json.loads(graph_path.read_text(encoding="utf-8"))
            if isinstance(payload, Mapping):
                graph = dict(payload.get("graph") if isinstance(payload.get("graph"), Mapping) else payload)
        except (OSError, ValueError):
            graph = {}
        _inst = self._installed_payload()
        binding = validate_bindings(graph, installed=_inst)
        if not binding.get("ok"):
            code = str(binding.get("code") or GRAPH_BINDING_REQUIRED)
            detail = str(binding.get("detail") or "graph bindings could not be validated")
            self._write_acceptance(
                capsule_id,
                {
                    **base,
                    "decision": "rejected",
                    "decided_at": _now(),
                    "verification": {"ok": False, "code": code, "message": detail},
                },
            )
            raise CapsuleError(code, detail)
        try:
            result = self._verified(capsule_id)
        except CapsuleError as error:
            self._write_acceptance(
                capsule_id,
                {
                    **base,
                    "decision": "rejected",
                    "decided_at": _now(),
                    "verification": {"ok": False, "code": error.code, "message": error.message},
                },
            )
            raise
        record = {
            **base,
            "decision": "accepted",
            "decided_at": _now(),
            "verification": {
                "ok": True,
                "manifest_sha256": result.get("manifest_sha256"),
                "plan_sha256": result.get("plan_sha256"),
                "checks": ["manifest", "encoding", "plan_digest", "identity"],
            },
        }
        self._write_acceptance(capsule_id, record)
        return self.inspect(capsule_id)

    def reject(self, capsule_id: str, *, rejected_by: str | None = None, reason: str = "") -> dict:
        capsule_id = self._require_id(capsule_id)
        identity = self._identity(capsule_id)
        record = {
            "schema": ACCEPTANCE_SCHEMA,
            "capsule_id": capsule_id,
            "plan_sha256": identity.get("plan_sha256"),
            "trust": identity.get("trust"),
            "source": self._source(capsule_id),
            "decision": "rejected",
            "decided_at": _now(),
            "decided_by": rejected_by or self.created_by,
            "reason": str(reason or ""),
        }
        self._write_acceptance(capsule_id, record)
        return self.inspect(capsule_id)

    def _tree_root(self, explicit=None):
        """Return the fixed root whose trees this gateway dispatches to."""
        if explicit is not None:
            root = Path(explicit)
            return root.parent if root.name == "data" else root
        application = getattr(self, "application", None)
        settings = getattr(getattr(application, "service", None), "settings", None)
        value = getattr(settings, "root", None)
        if value:
            root = Path(value)
            return root.parent if root.name == "data" else root
        from ..installation import stable_root

        stable = stable_root()
        if stable is None:
            raise CapsuleError(TREE_REQUIRED, "cannot locate this gateway's tree root")
        root = Path(stable)
        return root.parent if root.name == "data" else root

    def _executor_tree(self, *, target: str, tree_fp, tree_root, need_slot_abi, need_slot_minor):
        """Bind a gateway dispatch to one tree of this root by capability.

        A plain local run keeps its legacy behaviour and carries no tree
        binding.  A dispatch the gateway sends to itself must name an executor:
        an explicit ``tree_fp`` wins, otherwise the most capable tree of the
        root is chosen and recorded.  ``current``/``active`` is never consulted.
        """
        if target not in ("local", "self"):
            raise CapsuleError(CAPSULE_RUN_FAILED, f"unknown dispatch target: {target!r}")
        from ..tree_capability import TREE_REQUIRED, select_executor, tree_capability
        from ..tree_registry import TreeRegistry, TreeRegistryError

        if tree_fp:
            if target == "self":
                try:
                    TreeRegistry(self._tree_root(tree_root)).require(str(tree_fp))
                except TreeRegistryError as error:
                    raise CapsuleError(error.code or TREE_REQUIRED, str(error), error.details) from error
            return str(tree_fp)
        if need_slot_abi is None and not need_slot_minor:
            if target == "local":
                return None
            raise CapsuleError(TREE_REQUIRED,
                               "dispatching to this gateway needs a tree_fp or a slot requirement")
        registry = TreeRegistry(self._tree_root(tree_root))
        chosen = select_executor(registry, abi=need_slot_abi, minor_version=need_slot_minor)
        if chosen is None:
            raise CapsuleError(
                TREE_REQUIRED,
                "no tree in this root can execute the capsule; pass tree_fp explicitly",
                {"trees": [{key: capability[key] for key in ("tree_fp", "version", "slot_abi", "ready", "reason")}
                           for capability in (tree_capability(record) for record in registry.trees())]})
        return chosen["tree_fp"]

    def run(
        self,
        capsule_id: str,
        *,
        mode: str = "local",
        execute: bool = False,
        runner: Runner | None = None,
        run_id: str | None = None,
        requested_by: str | None = None,
        target: str = "local",
        tree_fp: str | None = None,
        tree_root: str | Path | None = None,
        need_slot_abi: int | None = None,
        need_slot_minor: str | None = None,
    ) -> dict:
        capsule_id = self._require_id(capsule_id)
        identity = self._identity(capsule_id)
        executor_tree = self._executor_tree(target=target, tree_fp=tree_fp, tree_root=tree_root,
                                            need_slot_abi=need_slot_abi, need_slot_minor=need_slot_minor)
        if mode != "local":
            raise CapsuleError(CAPSULE_RUN_FAILED, f"unknown run mode: {mode!r}; submit to a peer through /api/v1/remote/capsules")

        report = self._report(capsule_id)
        if not report["runnable"]:
            failure = next((check for check in report["checks"] if not check["ok"]), None)
            code = (failure or {}).get("code") or PLAN_NOT_READY
            message = (failure or {}).get("detail") or "capsule is not runnable"
            raise CapsuleError(code, message)
        plan = self.plan_root(capsule_id)
        manifest = report["manifest"]
        steps = []
        for step in manifest.get("steps", []):
            step_id = str(step.get("step_id") or "")
            digests = verify_step(str(plan), manifest, step_id)
            steps.append({"step_id": step_id, "operator": step.get("operator"), "digests": digests})
        # v1: inputs are exactly the manifest-listed files under ``inputs/``.
        # Legacy trees that still carry a sibling ``inputs.json`` fall back to it.
        inputs = run_inputs(plan, manifest)

        run_id = str(run_id or f"run-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}")
        validate_relative(run_id)
        run_dir = self.runs_dir(capsule_id) / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        record: dict[str, Any] = {
            "schema": RUN_SCHEMA,
            "run_id": run_id,
            "capsule_id": capsule_id,
            "plan_sha256": identity.get("plan_sha256"),
            "manifest_sha256": report.get("manifest_sha256"),
            "has_results": report["has_results"],
            "status": "prepared",
            "executed": False,
            "requested_at": _now(),
            "requested_by": requested_by or self.created_by,
            "tree_fp": executor_tree,
            "acceptance": (report.get("acceptance") or {}).get("decision"),
            "checks": report["checks"],
            "steps": steps,
            "inputs": inputs,
        }
        _write_json(run_dir / "run.json", record)
        try:
            self._append_run_event(capsule_id, run_id, receipt_events.run_started(
                origin=capsule_id, executor=executor_tree or capsule_id,
                executed_by=str(record.get("requested_by") or self.created_by),
                capsule_id=capsule_id, run_id=run_id))
        except receipt_events.ReceiptError:
            raise
        except Exception as error:  # noqa: BLE001 - a ledger failure is a run failure
            raise CapsuleError(CAPSULE_RUN_FAILED, f"{run_id}: cannot open receipt: {error}") from error

        if execute and runner is None and self.application is not None:
            from .runner import application_runner

            runner = application_runner(self.application)
        if execute and runner is None:
            raise CapsuleError(CAPSULE_RUN_FAILED, "capsule execution needs an application or an explicit runner")
        if execute and runner is not None:
            try:
                outcome = runner(
                    {
                        "capsule_id": capsule_id,
                        "plan_root": str(plan),
                        "manifest": manifest,
                        "run_id": run_id,
                        "run_dir": str(run_dir),
                    }
                )
            except Exception as error:  # noqa: BLE001 - surface the failure as a receipt
                code = getattr(error, "code", CAPSULE_RUN_FAILED)
                record["status"] = "failed"
                record["executed"] = True
                record["error"] = {"code": str(code), "message": str(error)}
                record["finished_at"] = _now()
                _write_json(run_dir / "run.json", record)
                try:
                    self._append_run_event(capsule_id, run_id, receipt_events.failed(
                        origin=capsule_id, executor=executor_tree or capsule_id,
                        executed_by=str(record.get("requested_by") or self.created_by),
                        capsule_id=capsule_id, run_id=run_id))
                except receipt_events.ReceiptError:
                    pass
                try:
                    self.write_run_receipt(capsule_id, run_id)
                except OSError:
                    pass  # the anchor is authoritative; the copy is best effort
                raise CapsuleError(CAPSULE_RUN_FAILED, f"{run_id}: {error}") from error
            record["executed"] = True
            record["status"] = str((outcome or {}).get("status") or "submitted")
            record["outcome"] = dict(outcome or {})
            record["finished_at"] = _now()
            _write_json(run_dir / "run.json", record)
            try:
                self._append_run_event(capsule_id, run_id, receipt_events.succeeded(
                    origin=capsule_id, executor=executor_tree or capsule_id,
                    executed_by=str(record.get("requested_by") or self.created_by),
                    capsule_id=capsule_id, run_id=run_id))
            except receipt_events.ReceiptError as error:
                raise CapsuleError(CAPSULE_RUN_FAILED, f"{run_id}: {error}") from error
        self.write_run_receipt(capsule_id, run_id)
        return {**record, "path": str(run_dir), "plan_root": str(plan)}

    # -- resume ---------------------------------------------------------

    def _run_record(self, capsule_id: str, run_id: str) -> tuple[Path, dict[str, Any]]:
        capsule_id = self._require_id(capsule_id)
        validate_relative(str(run_id))
        run_dir = self.runs_dir(capsule_id) / str(run_id)
        path = run_dir / "run.json"
        if not path.is_file():
            raise CapsuleError(CAPSULE_RUN_FAILED, f"no run record: {run_id}")
        record = _read_json(path)
        if not isinstance(record, dict):
            raise CapsuleError(CAPSULE_RUN_FAILED, f"run record is not an object: {run_id}")
        return run_dir, record

    def mark_interrupted(self, capsule_id: str, run_id: str) -> dict:
        run_dir, record = self._run_record(capsule_id, run_id)
        status = str(record.get("status") or "")
        if status not in {"prepared", "running"}:
            return {**record, "path": str(run_dir)}
        record["status"] = "interrupted"
        record["interrupted_at"] = _now()
        _write_json(run_dir / "run.json", record)
        try:
            self._append_run_event(capsule_id, str(run_id), receipt_events.interrupted(
                origin=capsule_id, executor=str(record.get("tree_fp") or capsule_id),
                executed_by=str(record.get("requested_by") or self.created_by),
                capsule_id=capsule_id, run_id=str(run_id),
                attempt=int(record.get("attempts") or 1)))
        except receipt_events.ReceiptError:
            pass
        try:
            self.write_run_receipt(capsule_id, str(run_id))
        except OSError:
            pass
        return {**record, "path": str(run_dir)}

    def mark_runs_interrupted(self) -> list[dict]:
        marked: list[dict] = []
        for capsule in self.list():
            capsule_id = str(capsule.get("capsule_id") or "")
            for run_id in self.runs(capsule_id):
                _run_dir, record = self._run_record(capsule_id, run_id)
                if str(record.get("status") or "") in {"prepared", "running"}:
                    marked.append(self.mark_interrupted(capsule_id, run_id))
        return marked

    def resume(self, capsule_id: str, run_id: str, *, execute: bool = True,
               runner: Runner | None = None, requested_by: str | None = None) -> dict:
        capsule_id = self._require_id(capsule_id)
        run_dir, record = self._run_record(capsule_id, run_id)
        status = str(record.get("status") or "")
        if status == "succeeded" or (
            record.get("executed")
            and str((record.get("outcome") or {}).get("status") or "") == "succeeded"
        ):
            return {**record, "path": str(run_dir), "resumed": False}
        if status == "running":
            raise CapsuleError(CAPSULE_RUN_FAILED, f"{run_id}: run is still running")
        if status not in {"prepared", "interrupted", "failed"}:
            raise CapsuleError(CAPSULE_RUN_FAILED, f"{run_id}: run status {status!r} is not resumable")
        identity = self._identity(capsule_id)
        if str(record.get("plan_sha256") or "") != str(identity.get("plan_sha256") or ""):
            raise CapsuleError("resume_identity_mismatch", f"{run_id}: plan identity changed")
        if not execute:
            raise CapsuleError(CAPSULE_RUN_FAILED, "resume requires execute=True")
        report = self._report(capsule_id)
        if not report["runnable"]:
            failure = next((check for check in report["checks"] if not check["ok"]), None)
            raise CapsuleError((failure or {}).get("code") or PLAN_NOT_READY,
                               (failure or {}).get("detail") or "capsule is not runnable")
        if runner is None and self.application is not None:
            from .runner import application_runner
            runner = application_runner(self.application)
        if runner is None:
            raise CapsuleError(CAPSULE_RUN_FAILED,
                               "capsule execution needs an application or an explicit runner")
        attempts = int(record.get("attempts") or 1) + 1
        record.update({
            "status": "running", "executed": False, "attempts": attempts,
            "resumed_at": _now(),
            "requested_by": requested_by or record.get("requested_by") or self.created_by,
        })
        _write_json(run_dir / "run.json", record)
        self._append_run_event(capsule_id, str(run_id), receipt_events.run_started(
            origin=capsule_id, executor=str(record.get("tree_fp") or capsule_id),
            executed_by=str(record.get("requested_by") or self.created_by),
            capsule_id=capsule_id, run_id=str(run_id), attempt=attempts))
        plan = self.plan_root(capsule_id)
        manifest = report["manifest"]
        try:
            outcome = runner({
                "capsule_id": capsule_id, "plan_root": str(plan),
                "manifest": manifest, "run_id": str(run_id), "run_dir": str(run_dir),
            })
        except Exception as error:
            code = getattr(error, "code", CAPSULE_RUN_FAILED)
            record["status"] = "failed"
            record["executed"] = True
            record["error"] = {"code": str(code), "message": str(error)}
            record["finished_at"] = _now()
            _write_json(run_dir / "run.json", record)
            try:
                self._append_run_event(capsule_id, str(run_id), receipt_events.failed(
                    origin=capsule_id, executor=str(record.get("tree_fp") or capsule_id),
                    executed_by=str(record.get("requested_by") or self.created_by),
                    capsule_id=capsule_id, run_id=str(run_id), attempt=attempts))
            except receipt_events.ReceiptError:
                pass
            try:
                self.write_run_receipt(capsule_id, str(run_id))
            except OSError:
                pass
            raise CapsuleError(CAPSULE_RUN_FAILED, f"{run_id}: {error}") from error
        record["executed"] = True
        record["status"] = str((outcome or {}).get("status") or "submitted")
        record["outcome"] = dict(outcome or {})
        record["finished_at"] = _now()
        _write_json(run_dir / "run.json", record)
        self._append_run_event(capsule_id, str(run_id), receipt_events.succeeded(
            origin=capsule_id, executor=str(record.get("tree_fp") or capsule_id),
            executed_by=str(record.get("requested_by") or self.created_by),
            capsule_id=capsule_id, run_id=str(run_id), attempt=attempts))
        self.write_run_receipt(capsule_id, str(run_id))
        return {**record, "path": str(run_dir), "plan_root": str(plan), "resumed": True}


# ---------------------------------------------------------------------------
# Application wiring and module-level helpers


def _installed_operators(application: Any) -> set[str] | None:
    plugins = getattr(getattr(application, "service", None), "plugins", None)
    if plugins is None:
        return None
    try:
        state = plugins.state() or {}
    except Exception:  # noqa: BLE001 - unknown state is reported as a failed check
        return None
    descriptors = state.get("descriptors") or []
    names: set[str] = set()
    for descriptor in descriptors:
        if not isinstance(descriptor, Mapping):
            continue
        identifier = str(descriptor.get("id") or "")
        if identifier:
            names.add(identifier)
            names.add(identifier.split(".")[0])
        distribution = str(descriptor.get("distribution") or "")
        if distribution:
            names.add(distribution.replace("-", "_"))
    return names


def library_check_for(application: Any) -> LibraryCheck | None:
    installed = _installed_operators(application)
    if installed is None:
        return None

    def check(operators: list[str]) -> dict:
        missing = sorted(
            operator
            for operator in operators
            if operator not in installed and not any(name.startswith(operator + ".") for name in installed)
        )
        if missing:
            return {
                "ok": False,
                "code": LIBRARY_MISSING,
                "detail": "operators not installed: " + ", ".join(missing),
                "missing": missing,
            }
        return {"ok": True, "code": None, "detail": f"{len(operators)} operator(s) installed", "missing": []}

    return check


def _store_directory(application: Any = None, directory: Any = None) -> Path:
    if directory is not None:
        return Path(directory)
    if application is not None:
        service = getattr(application, "service", None)
        target = getattr(service, "directory", None)
        if target is not None:
            return Path(target) / "capsules"
    raise CapsuleError(CAPSULE_MANIFEST_INVALID, "capsule store directory is not configured")


def service_for(
    application: Any = None,
    *,
    directory: Any = None,
    created_by: str = "local",
    max_archive_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
) -> CapsuleService:
    return CapsuleService(
        _store_directory(application, directory),
        created_by=created_by,
        max_archive_bytes=max_archive_bytes,
        library_check=library_check_for(application) if application is not None else None,
        application=application,
    )


def build_capsule(source: Any, *, store: Any = None, application: Any = None, **options: Any) -> dict:
    return service_for(application, directory=store).build(source, **options)


def inspect_capsule(capsule_id: str, *, store: Any = None, application: Any = None) -> dict:
    return service_for(application, directory=store).inspect(capsule_id)


def open_capsule(capsule_id_or_archive: Any, *, store: Any = None, application: Any = None) -> dict:
    return service_for(application, directory=store).open_preview(capsule_id_or_archive)


def list_capsules(*, store: Any = None, application: Any = None) -> list[dict]:
    return service_for(application, directory=store).list()


def remove_capsule(capsule_id: str, *, store: Any = None, application: Any = None, force: bool = False) -> dict:
    return service_for(application, directory=store).remove(capsule_id, force=force)


def export_capsule(capsule_id: str, *, destination: Any = None, store: Any = None, application: Any = None) -> dict:
    return service_for(application, directory=store).export(capsule_id, destination)


def import_capsule(
    archive: Any,
    *,
    store: Any = None,
    application: Any = None,
    trust: str = "imported",
    created_by: str | None = None,
) -> dict:
    return service_for(application, directory=store).import_archive(archive, trust=trust, created_by=created_by)


def accept_capsule(
    capsule_id: str,
    *,
    store: Any = None,
    application: Any = None,
    accepted_by: str | None = None,
    note: str | None = None,
) -> dict:
    return service_for(application, directory=store).accept(capsule_id, accepted_by=accepted_by, note=note)


def reject_capsule(
    capsule_id: str,
    *,
    store: Any = None,
    application: Any = None,
    rejected_by: str | None = None,
    reason: str = "",
) -> dict:
    return service_for(application, directory=store).reject(capsule_id, rejected_by=rejected_by, reason=reason)


def repack_capsule(
    capsule_id: str,
    *,
    store: Any = None,
    application: Any = None,
    keep_results: bool = False,
    overlay: Mapping[str, Any] | None = None,
    overlay_dir: Any = None,
    created_by: str | None = None,
) -> dict:
    return service_for(application, directory=store).repack(
        capsule_id,
        keep_results=keep_results,
        overlay=overlay,
        overlay_dir=overlay_dir,
        created_by=created_by,
    )


def run_capsule(
    capsule_id: str,
    *,
    store: Any = None,
    application: Any = None,
    mode: str = "local",
    execute: bool = False,
    runner: Runner | None = None,
    run_id: str | None = None,
    requested_by: str | None = None,
    remote: Any = None,
    remote_key: str | None = None,
) -> dict:
    if mode != "local" or remote is not None or remote_key is not None:
        raise ValueError(
            "remote capsule execution is not performed by CapsuleService.run; "
            "submit through POST /api/v1/remote/capsules (operon remote submit). "
            "See docs/design/CAPSULE-RUN-MODES-2026-12-11.md"
        )
    return service_for(application, directory=store).run(
        capsule_id,
        execute=execute,
        runner=runner,
        run_id=run_id,
        requested_by=requested_by,
    )
