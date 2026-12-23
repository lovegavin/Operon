"""Root module handlers - the plan dispatch table of the root interpreter.

A plan names one module and one kind.  :data:`MODULES` is the machine-readable
catalog the root advertises, and :func:`handle` is the only place that performs
the work.  The rule this module exists to keep is that nothing is ever reported
as succeeded because a later release is expected to implement it: an unknown
module, an unknown kind, or a kind 6.0.0 does not cover returns a ``failed``
result with a stable ``code``.

Every path a handler writes stays under the fixed root carried in ``ctx``:
graphs under ``$DATA/graphs``, capsules under ``$DATA/capsules``, trees under
the root that already owns ``trees.json``.  Payload files are only read.

Result contract::

    {"status": "succeeded" | "failed", "module": ..., "kind": ..., **detail}

A failed result always carries ``code`` and ``message``.  ``handle`` never
raises for a bad plan; the root loop still guards against handler bugs so one
plan can never stop the mailbox drain.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any, Callable, Mapping

from .assets import blob_store
from .assets.errors import AssetError
from .assets.index import AssetIndex
from .capsule import CapsuleError
from .capsule.service import CapsuleService
from .capsules import build as capsule_build
from .graphs import store as graph_store
from .library_install import install_library, uninstall_library
from .paths import data_dir
from .planning.graph_protocol import canonical_bytes
from .plugins import PluginManager
from .tree_registry import TreeRegistry, TreeRegistryError

MODULE_VERSION = "1"
SUCCEEDED = "succeeded"
FAILED = "failed"

#: Plan types or kinds that change the root itself; only an administrator may
#: run them.  The mailbox ``submit`` vocabulary does not offer these yet, so
#: this guards the day it does instead of being silently absent.
ROOT_LIFECYCLE = frozenset({"root-upgrade", "root-uninstall", "root-lifecycle"})

#: Modules that are declared for protocol completeness but have no 6.0.0
#: implementation.  Every plan for them is refused, never accepted quietly.
NOT_IMPLEMENTED = frozenset({"library-build", "slot-run"})

#: The advertised catalog is derived from the module manifests, not from
#: this file: adding a module or a version is a manifest edit, never a root
#: code change.  The literal table below is only a safety net for a build
#: that shipped without its manifest data files.
_MODULE_FALLBACK = (
    {
        "name": 'slot-installer',
        "version": MODULE_VERSION,
        "description": 'Install or forget an application tree under the fixed root; the tree itself carries the slot a capsule runs against.',
        "kinds": ['install', 'uninstall'],
    },
    {
        "name": 'library-installer',
        "version": MODULE_VERSION,
        "description": 'Install or remove one named operator library wheel.',
        "kinds": ['install', 'uninstall'],
    },
    {
        "name": 'asset',
        "version": MODULE_VERSION,
        "description": 'Report stored asset plans and asset entries.',
        "kinds": ['status', 'list'],
    },
    {
        "name": 'graph',
        "version": MODULE_VERSION,
        "description": 'Store, remove or list one plan graph document.',
        "kinds": ['save', 'delete', 'list'],
    },
    {
        "name": 'capsule',
        "version": MODULE_VERSION,
        "description": 'Freeze one stored graph into a capsule plan tree.',
        "kinds": ['build'],
    },
    {
        "name": 'run',
        "version": MODULE_VERSION,
        "description": 'Prepare a capsule run through its slot, optionally execute it on this host, and return the run receipt path.',
        "kinds": ['run'],
    },
    {
        "name": 'env',
        "version": MODULE_VERSION,
        "description": 'Report host readiness: platform, root/data writability, installed slot versions and tree count.',
        "kinds": ['status'],
    },
    {
        "name": 'slot-pack',
        "version": MODULE_VERSION,
        "description": 'Pack one application tree directory into a payload archive under the data area.',
        "kinds": ['pack'],
    },
    {
        "name": 'slot-run',
        "version": MODULE_VERSION,
        "description": 'Slot process supervision; 6.0.0 keeps slot processes behind the run module.',
        "kinds": ['start', 'stop', 'status'],
    },
)


def _modules_from_manifests():
    try:
        from .module_cli import builtin_catalog

        entries = builtin_catalog()
    except Exception:
        return []
    modules = []
    for entry in entries:
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            continue
        modules.append(
            {
                "name": name,
                "version": str(entry.get("version") or MODULE_VERSION),
                "description": str(entry.get("description") or ""),
                "kinds": list(entry.get("kinds") or []),
            }
        )
    return modules


MODULES = _modules_from_manifests() or [dict(entry) for entry in _MODULE_FALLBACK]

MODULE_INDEX = {entry["name"]: entry for entry in MODULES}

#: The same directory-name grammar the mailbox uses for module, version and
#: plan ids.  Kept local so this module does not import a private name.
_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

#: Typed mailbox plans may carry their own kind in ``plan_type``; inferring it
#: keeps a hand-written plan (``operon mailbox put``) usable without repeating
#: the kind.  An explicit ``kind`` or ``action`` always wins.
_KIND_BY_PLAN_TYPE = {
    "slot-install": "install",
    "slot-uninstall": "uninstall",
    "library-install": "install",
    "library-uninstall": "uninstall",
    "asset-query": "status",
    "asset-list": "list",
    "asset-add": "add",
    "asset-remove": "remove",
    "asset-resolve": "resolve",
    "graph": "save",
    "graph-delete": "delete",
    "graph-list": "list",
    "graph-show": "show",
    "capsule-build": "build",
    "capsule-remove": "remove",
    "capsule-export": "export",
    "capsule-import": "import",
    "capsule-query": "list",
    "capsule-verify": "verify",
    "capsule-list": "list",
    "graph-save": "save",
    "run": "run",
    "run-resume": "resume",
    "run-cancel": "cancel",
    "library-build": "build",
    "slot-build": "build",
    "slot-pack": "build",
    "env-status": "status",
    "env-resolve": "resolve",
    "asset-plan": "status",
    "asset-install": "install",
}


class _Invalid(Exception):
    """A plan that cannot be dispatched, carrying the receipt code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def success(module: str, kind: str, **detail: Any) -> dict:
    """Build the one succeeded result shape every handler returns."""

    result: dict[str, Any] = {"status": SUCCEEDED, "module": module, "kind": kind}
    result.update(detail)
    return result


def failure(module: str, kind: str, code: str, message: str = "", **detail: Any) -> dict:
    """Build the one failed result shape every handler returns."""

    result: dict[str, Any] = {
        "status": FAILED,
        "module": module,
        "kind": kind or "",
        "code": code,
        "message": message or code,
    }
    result.update(detail)
    return result


def requires_admin(plan_type: str | None, kind: str | None, module: str = "") -> bool:
    """True when this instruction needs an administrator.

    The vocabulary lives in the authorization module; this wrapper keeps the
    older (plan_type, kind) call shape working while the root loop uses the
    module-aware entry point directly.
    """

    from .authorization import plan_capability

    return plan_capability(plan_type=plan_type, module=module, kind=kind) is not None


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Invalid("invalid_plan", field + " must be a non-empty string")
    return value.strip()


def _name(value: Any, field: str) -> str:
    text = _text(value, field)
    if not _NAME_PATTERN.fullmatch(text) or text in (".", ".."):
        raise _Invalid(
            "invalid_plan",
            field + " must match " + _NAME_PATTERN.pattern + ", got " + repr(text),
        )
    return text


def _write_json(path: Path, document: Any) -> int:
    """Write one JSON document atomically; return the number of bytes stored."""

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    temporary.write_text(payload, encoding="utf-8")
    try:
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    return len(payload.encode("utf-8"))


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _count_files(directory: Path, pattern: str = "*.json") -> int:
    if not directory.is_dir():
        return 0
    return sum(1 for entry in directory.glob(pattern) if entry.is_file())


def _entry_names(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(entry.name for entry in directory.iterdir())


def _write_tree(root: Path, mapping: Any, field: str) -> None:
    """Write one ``{name: {relative path: content}}`` tree below ``root``."""

    if not isinstance(mapping, Mapping):
        raise _Invalid("invalid_plan", field + " must be an object")
    for raw_name, files in mapping.items():
        name = _name(raw_name, field + " name")
        if not isinstance(files, Mapping):
            raise _Invalid("invalid_plan", field + "." + name + " must be an object")
        base = root / name
        for raw_path, content in files.items():
            relative = str(raw_path).replace("\\", "/")
            parts = [part for part in relative.split("/") if part not in ("", ".")]
            if not parts or relative.startswith("/") or ".." in parts:
                raise _Invalid(
                    "invalid_plan",
                    field + "." + name + " path must be relative: " + repr(relative),
                )
            target = base.joinpath(*parts)
            _ensure_dir(target.parent)
            if isinstance(content, (Mapping, list)):
                _write_json(target, content)
            else:
                target.write_text(str(content), encoding="utf-8")


def _context(ctx: Mapping[str, Any]) -> tuple[Path, Path, str]:
    root = Path(ctx["root"]).resolve()
    data = Path(ctx["data"]).resolve() if ctx.get("data") else data_dir(root)
    account = str(ctx.get("account") or "")
    return root, data, account


def _payload_of(plan: Any) -> tuple[Mapping[str, Any], Mapping[str, Any] | None]:
    """Accept either the instruction itself or a full mailbox envelope."""

    if not isinstance(plan, Mapping):
        raise _Invalid("invalid_plan", "plan must be a JSON object")
    if "actor" in plan and isinstance(plan.get("payload"), Mapping):
        return plan["payload"], plan
    return plan, None


def _target(
    payload: Mapping[str, Any],
    ctx: Mapping[str, Any],
    envelope: Mapping[str, Any] | None,
) -> tuple[str, str]:
    header = envelope or {}
    module = str(
        ctx.get("module") or header.get("module") or payload.get("module") or ""
    ).strip()
    kind = str(payload.get("kind") or payload.get("action") or "").strip()
    if not kind:
        plan_type = str(ctx.get("plan_type") or header.get("plan_type") or "")
        kind = _KIND_BY_PLAN_TYPE.get(plan_type, "")
    return module, kind


# -- graph ----------------------------------------------------------------


def _ctx_admin(ctx: Mapping[str, Any]) -> bool:
    return str(ctx.get("role") or "") in ("owner", "admin")


def _owner_of(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        for key in ("account", "username", "name"):
            owner = value.get(key)
            if isinstance(owner, str) and owner.strip():
                return owner.strip()
    return ""


def _root_owner(ctx: Mapping[str, Any]) -> str:
    """Return the root's owner account; legacy unowned rows belong to it."""

    try:
        document = json.loads(
            (Path(ctx["data"]) / "accounts" / "accounts.json").read_text(encoding="utf-8")
        )
        accounts = document.get("accounts") if isinstance(document, Mapping) else None
        if isinstance(accounts, Mapping):
            for username in sorted(accounts):
                account = accounts[username]
                if (
                    isinstance(account, Mapping)
                    and str(account.get("role") or "").strip().lower() == "owner"
                ):
                    return str(account.get("username") or username)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    if str(ctx.get("role") or "").strip().lower() == "owner":
        return str(ctx.get("account") or "")
    return "owner"


def _effective_owner(value: Any, ctx: Mapping[str, Any]) -> str:
    return _owner_of(value) or _root_owner(ctx)


class _ScopedAccount(str):
    """Account text with the owning root kept out-of-band for JSON views."""

    root_id = ""

    def __new__(cls, account: str, root_id: str = ""):
        value = str.__new__(cls, account)
        value.root_id = str(root_id or "")
        return value


def _owner_value(value: Any, ctx: Mapping[str, Any]) -> Any:
    """Return a comparable owner, retaining root qualification when present."""
    if isinstance(value, Mapping):
        account = _owner_of(value) or _root_owner(ctx)
        return _ScopedAccount(account, str(value.get("root_id") or ""))
    return _effective_owner(value, ctx)


def _visible_owner(owner: Any, ctx: Mapping[str, Any]) -> bool:
    """Admin sees every record; an account sees only its own qualified owner."""
    if _ctx_admin(ctx):
        return True
    account = _owner_of(owner) if isinstance(owner, Mapping) else str(owner or "")
    if not account or account != str(ctx.get("account") or ""):
        return False
    owner_root = owner.get("root_id") if isinstance(owner, Mapping) else getattr(owner, "root_id", "")
    ctx_root = str(ctx.get("root_id") or "")
    if owner_root and ctx_root:
        return str(owner_root) == ctx_root
    return True


def _graph_owner(ctx: Mapping[str, Any], graph_id: str) -> tuple[str, Mapping[str, Any] | None]:
    try:
        document = graph_store.load_graph(ctx["data"], graph_id)
    except graph_store.GraphError:
        return "", None
    return _effective_owner(document.get("created_by"), ctx), document


def _capsule_owner(ctx: Mapping[str, Any], capsule_id: str) -> str | None:
    try:
        document = capsule_build.load_capsule(ctx["data"], capsule_id)
    except (capsule_build.CapsuleError, OSError):
        return None
    # Every root holds its own native record.  Delegated work records the
    # initiating account (root-qualified) in created_by and the executor only
    # in its neutral delegation sidecar; no sidecar overrides pool ownership.
    return _owner_value(document.get("created_by"), ctx)


def _asset_plan_owner(ctx: Mapping[str, Any], plan_id: str) -> str | None:
    """Recorded creator of a stored plan, or None when it cannot be read.

    Plans saved by the resolver live in ``plans/`` while extracted/published
    plans live in ``asset-plans/``; ownership checks must cover both stores.
    This predicate drives the per-account pool boundary for ordinary accounts.
    """
    candidate = str(plan_id or "")
    if not candidate or "/" in candidate or "\\" in candidate or candidate.startswith("."):
        return None
    for directory in (ctx["data"] / "asset-plans", ctx["data"] / "plans"):
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.json")):
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(document, Mapping) and document.get("plan_id") == candidate:
                return _effective_owner(document.get("created_by"), ctx)
    return None


def _graph_document(payload: Mapping[str, Any]) -> dict:
    """Return the graph document a plan carries: a file path or the inline body."""

    reference = payload.get("file")
    if isinstance(reference, str) and reference.strip():
        path = Path(reference).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise _Invalid("invalid_plan", "cannot read graph file: " + str(error)) from error
        except ValueError as error:
            raise _Invalid("invalid_plan", "graph file is not valid JSON: " + str(error)) from error
    inline = payload.get("graph")
    if isinstance(inline, Mapping):
        return dict(inline)
    if isinstance(payload.get("nodes"), list) and isinstance(payload.get("edges"), list):
        return dict(payload)
    raise _Invalid(
        "invalid_plan",
        "plan must carry a graph document (nodes/edges) or a readable plan.file",
    )


def _graph_failure(kind: str, error: Exception) -> dict:
    result = failure("graph", kind, error.code, error.message)
    result.update(getattr(error, "detail", {}) or {})
    return result


def _graph_save(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    document = _graph_document(payload)
    created_by = str(ctx["account"] or "")
    existing_owner, existing = _graph_owner(ctx, str(document.get("graph_id") or ""))
    if existing is not None and not _visible_owner(existing_owner, ctx):
        return failure("graph", "save", "forbidden", "graph belongs to another account")
    if existing_owner:
        created_by = existing_owner
    try:
        record = graph_store.save_graph(
            ctx["data"], document, created_by=created_by
        )
    except graph_store.GraphError as error:
        return _graph_failure("save", error)
    path = Path(record["path"])
    print("graph saved: " + str(path), file=ctx.get("console"))
    return success(
        "graph",
        "save",
        graph_id=record["graph_id"],
        revision=record["revision"],
        graph_sha256=record["graph_sha256"],
        revisions=record.get("revisions", []),
        path=str(path),
        bytes=path.stat().st_size,
    )


def _graph_delete(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    graph_id = payload.get("graph_id") or payload.get("graph")
    if not isinstance(graph_id, str) or not graph_id.strip():
        raise _Invalid("invalid_plan", "plan.graph_id must be a non-empty string")
    owner, existing = _graph_owner(ctx, graph_id.strip())
    if existing is not None and not _visible_owner(owner, ctx):
        return failure("graph", "delete", "forbidden", "graph belongs to another account", graph_id=graph_id.strip())
    try:
        record = graph_store.delete_graph(ctx["data"], graph_id.strip())
    except graph_store.GraphError as error:
        return _graph_failure("delete", error)
    print("graph deleted: " + record["graph_id"], file=ctx.get("console"))
    return success(
        "graph",
        "delete",
        graph_id=record["graph_id"],
        revisions=record.get("revisions", []),
        deleted=True,
    )


def _graph_list(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    try:
        graphs = graph_store.list_graphs(ctx["data"])
    except graph_store.GraphError as error:
        return _graph_failure("list", error)
    visible = []
    for row in graphs:
        owner, document = _graph_owner(ctx, row.get("graph_id", ""))
        if document is not None and _visible_owner(owner, ctx):
            visible.append({
                **row,
                "created_by": owner,
                "node_count": len(document.get("nodes") or []),
                "edge_count": len(document.get("edges") or []),
            })
    return success("graph", "list", graphs=visible, count=len(visible))


def _graph_show(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    graph_id = payload.get("graph_id") or payload.get("graph")
    if not isinstance(graph_id, str) or not graph_id.strip():
        raise _Invalid("invalid_plan", "plan.graph_id must be a non-empty string")
    revision = payload.get("revision")
    if revision is not None:
        try:
            revision = int(revision)
        except (TypeError, ValueError) as error:
            raise _Invalid("invalid_plan", "plan.revision must be an integer") from error
    try:
        document = graph_store.load_graph(ctx["data"], graph_id.strip(), revision)
    except graph_store.GraphError as error:
        return _graph_failure("show", error)
    owner = _effective_owner(document.get("created_by"), ctx)
    if not _visible_owner(owner, ctx):
        return failure("graph", "show", "forbidden", "graph belongs to another account", graph_id=graph_id.strip())
    print("graph " + graph_id.strip() + ": revision " + str(document.get("revision")), file=ctx.get("console"))
    return success(
        "graph",
        "show",
        graph=document,
        graph_id=document.get("graph_id"),
        revision=document.get("revision"),
        graph_sha256=document.get("graph_sha256"),
        created_by=owner,
        nodes=len(document.get("nodes") or []),
        edges=len(document.get("edges") or []),
    )


# -- asset ----------------------------------------------------------------


def _materialized_asset_rows(data: Path) -> list[dict[str, Any]]:
    document = AssetIndex(data / "assets").load()
    return [dict(record, key=key) for key, record in sorted(document["entries"].items())]


def _asset_status(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    data = ctx["data"]
    plans = _count_files(data / "plans")
    assets = len(_entry_names(data / "assets"))
    try:
        store = blob_store.summary(data)
        materialized = _materialized_asset_rows(data)
    except blob_store.BlobStoreError as error:
        return failure("asset", "status", error.code, error.message)
    except AssetError as error:
        return failure("asset", "status", getattr(error, "code", "asset_index_invalid"), str(error))
    return success(
        "asset", "status", plans=plans, assets=assets,
        plans_root=str(data / "plans"), assets_root=str(data / "assets"),
        store_assets=store["assets"], blobs=store["blobs"], store_bytes=store["bytes"],
        materialized=len(materialized),
        materialized_bytes=sum(int(row.get("size") or 0) for row in materialized),
    )


def _asset_list(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    data = ctx["data"]
    plans = [name for name in _entry_names(data / "plans") if name.endswith(".json")]
    assets = _entry_names(data / "assets")
    try:
        stored = blob_store.list_assets(data)
        if not _ctx_admin(ctx):
            for row in stored:
                row.pop("origin_note", None)
        materialized = _materialized_asset_rows(data)
    except blob_store.BlobStoreError as error:
        return failure("asset", "list", error.code, error.message)
    except AssetError as error:
        return failure("asset", "list", getattr(error, "code", "asset_index_invalid"), str(error))
    return success("asset", "list", plans=plans, assets=assets, store=stored, materialized=materialized)


def _asset_add(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    try:
        record = blob_store.add_asset(ctx["data"], payload.get("file"), payload.get("media_type"))
    except blob_store.BlobStoreError as error:
        return failure("asset", "add", error.code, error.message)
    return success(
        "asset", "add",
        asset=record,
        sha256=record["sha256"],
        size=record["size"],
        media_type=record["media_type"],
    )


def _asset_remove(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    try:
        removed = blob_store.remove_asset(ctx["data"], payload.get("sha256"), payload.get("force", False))
    except blob_store.BlobStoreError as error:
        return failure("asset", "remove", error.code, error.message)
    return success("asset", "remove", **removed)


def _asset_resolve(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    """Resolve an ``asset-requirements/1`` document into an ``asset-plan/1``."""
    from .assets import requirements as requirement_lib
    from .assets import resolver

    data = Path(ctx["data"])
    actor = str(ctx.get("account") or "").strip()
    if not actor:
        return failure("asset", "resolve", "not_logged_in",
                       "asset resolve needs a logged in account")
    library_name = payload.get("library")
    if library_name is not None:
        if not isinstance(library_name, str) or not library_name.strip():
            raise _Invalid("invalid_plan", "plan.library must be a library name")
        library_name = library_name.strip()
        requested_operators = payload.get("operators")
        if isinstance(requested_operators, str):
            selected = [
                item.strip()
                for item in requested_operators.split(",")
                if item.strip()
            ]
        elif isinstance(requested_operators, (list, tuple)):
            selected = [
                str(item).strip()
                for item in requested_operators
                if str(item).strip()
            ]
        else:
            selected = []
        if not selected:
            return failure("asset", "resolve", "invalid_plan",
                           "library asset resolution needs at least one operator")
        from .assets import plan as plan_lib
        from .libraries.installer import _scan_libraries
        from .libraries.package import WHEEL_DIST
        from .slots.installer import parse_version

        installed = _scan_libraries(data, name=library_name)
        if not installed:
            return failure("asset", "resolve", "library_not_installed",
                           f"library {library_name!r} is not installed")
        requested_version = payload.get("version")
        if isinstance(requested_version, str) and requested_version.strip():
            matching = [
                row for row in installed
                if row.get("version") == requested_version.strip()
            ]
            if not matching:
                return failure(
                    "asset", "resolve", "library_version_unavailable",
                    f"library {library_name} version {requested_version.strip()} is not installed",
                )
            chosen = matching[0]
        else:
            chosen = sorted(
                installed, key=lambda row: parse_version(row["version"])
            )[-1]
        library_root = Path(chosen["path"]) / WHEEL_DIST / library_name
        try:
            plan = plan_lib.build_library_plan(library_root, operators=selected)
            # Library extraction by any authenticated account creates a plan
            # owned by the extracting account on this root.  Include the
            # creator in the digest (finalize) before publishing so a reload
            # keeps the same owner and valid plan identity.
            plan["created_by"] = {"username": actor}
            plan = plan_lib.finalize_plan(plan)
        except AssetError as error:
            return failure("asset", "resolve", error.code, error.message)
        plan_path = None
        if payload.get("save"):
            try:
                plan_path = plan_lib.publish_plan(
                    data,
                    plan,
                    origin={
                        "kind": "library",
                        "name": library_name,
                        "library_version": str(chosen.get("version") or ""),
                    },
                )
            except AssetError as error:
                return failure("asset", "resolve", error.code, error.message)
        result = success(
            "asset", "resolve",
            plan=plan,
            plan_id=plan["plan_id"],
            unresolved=plan.get("unresolved", []),
            entries=plan["entries"],
        )
        if plan_path is not None:
            result["plan_path"] = str(plan_path)
        return result
    capsule_id = payload.get("capsule")
    if capsule_id is not None and not isinstance(capsule_id, str):
        raise _Invalid("invalid_plan", "plan.capsule must be a capsule id")
    if not _ctx_admin(ctx):
        # An ordinary account may extract library plans (above) or its own
        # capsule's requirements (below).  Arbitrary raw requirements remain
        # an administrator operation.
        if not capsule_id:
            return failure(
                "asset", "resolve", "permission_denied",
                "only an administrator may resolve requirements other than an owned capsule",
            )
        owner = _capsule_owner(ctx, capsule_id)
        if owner != actor:
            return failure(
                "asset", "resolve", "permission_denied",
                "an agent may only resolve assets for a capsule it owns",
            )
    requested = payload.get("requirements")
    if isinstance(requested, str):
        try:
            requirements = json.loads(Path(requested).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            return failure("asset", "resolve", "asset_requirements_invalid",
                           f"cannot read requirements file: {error}")
    elif isinstance(requested, Mapping):
        requirements = requested
    elif payload.get("schema") == requirement_lib.SCHEMA_ID:
        requirements = {
            key: value
            for key, value in payload.items()
            if key not in ("module", "kind", "version", "plan_type", "capsule", "save")
        }
    elif capsule_id:
        document = capsule_build.load_capsule(data, capsule_id)
        # ``load_capsule`` returns its storage index with the validated capsule
        # document nested under ``document``; asset requirements live in the
        # validated document (``requirements.assets``), never in the index.
        if isinstance(document.get("document"), Mapping):
            document = document["document"]
        block = document.get("requirements") or {}
        requirements = block.get("assets") if isinstance(block, Mapping) else None
        if requirements is None:
            requirements = block
    else:
        requirements = {
            key: value
            for key, value in payload.items()
            if key not in ("module", "kind", "version", "plan_type", "capsule", "save")
        }
    try:
        checked = requirement_lib.validate(requirements)
        root_id_file = data / "root_id"
        root_id = root_id_file.read_text(encoding="utf-8").strip() if root_id_file.exists() else None
        plan = resolver.resolve(
            data,
            checked,
            actor,
            capsule_id=capsule_id if isinstance(capsule_id, str) else None,
            root_id=root_id,
        )
    except AssetError as error:
        return failure("asset", "resolve", error.code, error.message)
    path = None
    if payload.get("save"):
        try:
            path = resolver.save_plan(data, plan)
        except AssetError as error:
            return failure("asset", "resolve", error.code, error.message)
    result = success("asset", "resolve", plan=plan, plan_id=plan["plan_id"],
                     unresolved=plan["unresolved"], entries=plan["entries"])
    if path is not None:
        result["plan_path"] = str(path)
    if plan["unresolved"]:
        return {
            "status": "failed",
            "module": "asset",
            "kind": "resolve",
            "code": "asset_unresolved",
            "message": "asset resolution left required requirements unmatched",
            "plan": plan,
            "plan_id": plan["plan_id"],
            "unresolved": plan["unresolved"],
            "entries": plan["entries"],
            **({"plan_path": str(path)} if path is not None else {}),
        }
    return result


# -- capsule --------------------------------------------------------------


def _capsule_lock(payload: Mapping[str, Any]) -> Any:
    lock = payload.get("lock") or payload.get("with_lock")
    if lock is not None and not isinstance(lock, (str, Mapping)):
        raise _Invalid("invalid_plan", "plan.lock must be a file path or a lock object")
    return lock


def _capsule_failure(kind: str, error: Exception) -> dict:
    result = failure("capsule", kind, error.code, error.message)
    result.update(getattr(error, "detail", {}) or {})
    return result


def _capsule_build(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    if "slot" in payload or "slots" in payload:
        raise _Invalid(
            "invalid_plan",
            "slot requirements are declared by operator manifests and cannot be supplied by a caller",
        )
    graph = payload.get("graph")
    if not isinstance(graph, (str, Mapping)) or (
        isinstance(graph, str) and not graph.strip()
    ):
        raise _Invalid(
            "invalid_plan", "plan.graph must be a graph reference or a saved revision"
        )
    graph_id = ""
    try:
        if isinstance(graph, str):
            graph_id = graph_store.parse_graph_ref(graph)[0]
        else:
            graph_id = str(graph.get("graph_id") or "")
    except (graph_store.GraphError, TypeError, ValueError):
        graph_id = ""
    if graph_id:
        owner, existing = _graph_owner(ctx, graph_id)
        if existing is not None and not _visible_owner(owner, ctx):
            return failure(
                "capsule", "build", "forbidden",
                "graph belongs to another account", graph_id=graph_id,
            )
    try:
        document = capsule_build.build_capsule(
            ctx["data"],
            graph,
            lock=_capsule_lock(payload),
            created_by=ctx["account"] or "",
            on_progress=lambda event: _report_capsule_progress(ctx, event),
        )
    except capsule_build.CapsuleError as error:
        return _capsule_failure("build", error)
    except graph_store.GraphError as error:
        return _capsule_failure("build", error)
    except OSError as error:
        return failure("capsule", "build", "io_error", str(error))
    path = capsule_build.capsule_path(ctx["data"], document["capsule_id"])
    print("capsule built: " + document["capsule_id"], file=ctx.get("console"))
    return success(
        "capsule",
        "build",
        capsule_id=document["capsule_id"],
        graph=dict(document["graph"]),
        step_count=len(document["steps"]),
        slot_protocols=document["slot_protocols"],
        environment=document["environment"],
        path=str(path),
        bytes=path.stat().st_size,
    )


def _report_capsule_progress(ctx: Mapping[str, Any], event: Mapping[str, Any]) -> None:
    """Connect the local command bridge to real capsule build boundaries."""

    from . import command_tasks

    command_tasks.progress_from_environment(ctx["data"], dict(event))


def _capsule_import(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    lock = _capsule_lock(payload)
    target = payload.get("file")
    document = {
        key: value
        for key, value in payload.items()
        if key not in ("file", "lock", "with_lock", "module", "kind", "plan_type")
    }
    if isinstance(target, str) and target.strip():
        source = target
    elif payload.get("schema") == capsule_build.SCHEMA_ID:
        source = document
    else:
        raise _Invalid(
            "invalid_plan", "capsule import needs a capsule document (or plan.file)"
        )
    try:
        actor = str(ctx.get("account") or "").strip() or _root_owner(ctx)
        record = capsule_build.import_capsule(
            ctx["data"], source, lock=lock, created_by=actor
        )
    except capsule_build.CapsuleError as error:
        return _capsule_failure("import", error)
    except OSError as error:
        return failure("capsule", "import", "io_error", str(error))
    stored = record["document"]
    return success(
        "capsule",
        "import",
        capsule_id=record["capsule_id"],
        graph=dict(stored["graph"]),
        step_count=len(stored["steps"]),
        source=record["source"],
        path=record["path"],
        lock_checked=record["lock_checked"],
    )


def _capsule_export(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    capsule_id = payload.get("id") or payload.get("capsule_id")
    if not isinstance(capsule_id, str) or not capsule_id.strip():
        raise _Invalid("invalid_plan", "plan.id must be a capsule id")
    capsule_id = capsule_id.strip()
    owner = _capsule_owner(ctx, capsule_id)
    if owner is not None and not _visible_owner(owner, ctx):
        return failure("capsule", "export", "forbidden", "capsule belongs to another account", capsule_id=capsule_id)
    out = payload.get("out")
    if not isinstance(out, str) or not out.strip():
        raise _Invalid("invalid_plan", "plan.out must be a target file path")
    target = Path(out).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    try:
        record = capsule_build.export_capsule(ctx["data"], capsule_id, target)
    except capsule_build.CapsuleError as error:
        return _capsule_failure("export", error)
    except OSError as error:
        return failure("capsule", "export", "io_error", str(error))
    return success(
        "capsule",
        "export",
        capsule_id=record["capsule_id"],
        path=record["path"],
        bytes=record["bytes"],
    )


def _capsule_context(
    ctx: Mapping[str, Any], document: Mapping[str, Any]
) -> dict:
    """Installed capability context for rules 5, 7, 8 and 10."""

    from .slots.installer import list_slots

    try:
        slots = list_slots(ctx["data"]) or []
    except Exception:  # noqa: BLE001 - an unreadable slot store is unknown
        slots = []
    resolve = capsule_build.installed_operator_resolver(ctx["data"])
    operators = []
    for step in document["steps"]:
        reference = step["operator"]
        declaration = resolve(
            reference["library"], reference["version"], reference["name"]
        )
        if declaration is not None:
            operators.append(
                {
                    "library": reference["library"],
                    "name": reference["name"],
                    "version": reference["version"],
                    **dict(declaration),
                }
            )
    return {"slots": slots, "operators": operators}


def _capsule_verify(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    capsule_id = payload.get("id") or payload.get("capsule_id")
    if capsule_id is not None and not isinstance(capsule_id, str):
        raise _Invalid("invalid_plan", "plan.id must be a capsule id")
    if capsule_id:
        owner = _capsule_owner(ctx, capsule_id)
        if owner is not None and not _visible_owner(owner, ctx):
            return failure("capsule", "verify", "forbidden", "capsule belongs to another account", capsule_id=capsule_id)
    lock = _capsule_lock(payload)
    file_arg = payload.get("file")
    document = None
    path = None
    if isinstance(file_arg, str) and file_arg.strip():
        path = file_arg
    elif not capsule_id:
        document = {
            key: value
            for key, value in payload.items()
            if key not in ("file", "lock", "with_lock", "module", "kind", "plan_type")
        }
        if document.get("schema") != capsule_build.SCHEMA_ID:
            raise _Invalid(
                "invalid_plan", "capsule verify needs an id or a capsule document"
            )
    try:
        # Resolve the target document for an id or file too, so capability
        # checks use this root's real installed slots/operators rather than
        # claiming a green verify from a missing context.
        if document is not None:
            checked = capsule_build.validate_capsule(document)
        elif capsule_id:
            checked = capsule_build.load_capsule(ctx["data"], capsule_id)["document"]
        else:
            checked = capsule_build.validate_capsule(
                capsule_build._read_json(Path(path))
            )
        context = _capsule_context(ctx, checked)
        record = capsule_build.verify_capsule(
            ctx["data"],
            capsule_id,
            path=path,
            document=document,
            lock=lock,
            context=context,
        )
    except capsule_build.CapsuleError as error:
        return _capsule_failure("verify", error)
    except OSError as error:
        return failure("capsule", "verify", "io_error", str(error))
    return success(
        "capsule",
        "verify",
        ok=record["ok"],
        capsule_id=record["capsule_id"],
        source=record["source"],
        graph=record["graph"],
        step_count=record["step_count"],
        slot_protocols=record["slot_protocols"],
        checks=record["checks"],
    )


def _capsule_remove(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    capsule_id = payload.get("id") or payload.get("capsule_id")
    if not isinstance(capsule_id, str) or not capsule_id.strip():
        raise _Invalid("invalid_plan", "plan.id must be a non-empty capsule id")
    capsule_id = capsule_id.strip()
    # Load and validate before checking visibility. A damaged capsule still has
    # a declared owner; treating unreadable records as ownerless would let any
    # ordinary account bypass the capsule pool boundary and delete them.
    try:
        loaded = capsule_build.load_capsule(ctx["data"], capsule_id)
    except capsule_build.CapsuleError as error:
        return _capsule_failure("remove", error)
    except OSError as error:
        return failure("capsule", "remove", "io_error", str(error))
    owner = _owner_value(loaded.get("created_by"), ctx)
    if not _visible_owner(owner, ctx):
        return failure(
            "capsule", "remove", "forbidden",
            "capsule belongs to another account", capsule_id=capsule_id,
        )
    try:
        record = capsule_build.remove_capsule(ctx["data"], loaded["capsule_id"])
    except capsule_build.CapsuleError as error:
        return _capsule_failure("remove", error)
    except OSError as error:
        return failure("capsule", "remove", "io_error", str(error))
    return success("capsule", "remove", **record)


def _capsule_list(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    try:
        capsules, invalid = capsule_build.scan_capsules(ctx["data"])
    except capsule_build.CapsuleError as error:
        return _capsule_failure("list", error)
    visible = []
    invalid_visible = []
    from .capsules import provenance

    for row in capsules:
        capsule_id = str(row.get("capsule_id") or "")
        owner = _capsule_owner(ctx, capsule_id)
        if _visible_owner(owner, ctx):
            item = {**row, "created_by": owner, "owner": owner}
            delegation = provenance.load_delegation(ctx["data"], "capsule", capsule_id)
            if delegation:
                item["delegation"] = delegation
            visible.append(item)
    for row in invalid:
        declared = _owner_value(row.get("created_by"), ctx)
        if not _visible_owner(declared, ctx):
            continue
        item = {
            key: row.get(key)
            for key in ("capsule_id", "path", "status", "code", "message")
        }
        item["created_by"] = declared
        item["owner"] = declared
        invalid_visible.append(item)
    return success(
        "capsule",
        "list",
        capsules=visible,
        count=len(visible),
        invalid_capsules=invalid_visible,
        invalid_count=len(invalid_visible),
    )


# -- run ------------------------------------------------------------------


def _run_failure(kind: str, error: Any, *, capsule_id: str = "", run_id: str = "") -> dict:
    detail: dict[str, Any] = {}
    if capsule_id:
        detail["capsule_id"] = capsule_id
    if run_id:
        detail["run_id"] = run_id
    if getattr(error, "detail", None):
        detail["detail"] = dict(error.detail)
    return failure("run", kind, error.code, error.message, **detail)


def _run_execute_flag(payload: Mapping[str, Any], *, default: bool) -> bool:
    execute = payload.get("execute", default)
    if not isinstance(execute, bool):
        raise _Invalid("invalid_plan", "plan.execute must be a boolean")
    return execute


def _run(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    capsule_id = _text(payload.get("capsule") or payload.get("capsule_id"), "plan.capsule_id")
    owner = _capsule_owner(ctx, capsule_id)
    if owner is not None and not _visible_owner(owner, ctx):
        return failure("run", "run", "forbidden", "capsule belongs to another account", capsule_id=capsule_id)
    requested_plan = payload.get("asset_plan")
    if isinstance(requested_plan, str) and requested_plan.strip():
        plan_owner = _asset_plan_owner(ctx, requested_plan.strip())
        if plan_owner is not None and not _visible_owner(plan_owner, ctx):
            return failure("run", "run", "forbidden", "asset plan belongs to another account")
    if capsule_id.startswith(capsule_build.CAPSULE_ID_PREFIX):
        if not _run_execute_flag(payload, default=True):
            raise _Invalid("invalid_plan", "cap1 capsule runs execute synchronously; plan.execute must be true")
        asset_plan = payload.get("asset_plan")
        if asset_plan is not None and (not isinstance(asset_plan, str) or not asset_plan.strip()):
            raise _Invalid("invalid_plan", "plan.asset_plan must be a non-empty string")
        target = _text(payload.get("target", "local"), "plan.target")
        compute_node = payload.get("compute_node")
        if compute_node is not None and not isinstance(compute_node, str):
            raise _Invalid("invalid_plan", "plan.compute_node must be a string")
        from . import run_service

        try:
            record = run_service.start(
                ctx["data"], capsule_id,
                asset_plan=asset_plan.strip() if asset_plan else None,
                target=target, actor=ctx["account"] or "unknown",
                compute_node=compute_node,
            )
        except run_service.RunError as error:
            return _run_failure("run", error, capsule_id=capsule_id)
        return success(
            "run", "run", capsule_id=capsule_id,
            run_id=str(record.get("run_id") or ""),
            run_status=str(record.get("status") or ""), executed=True,
        )
    execute = _run_execute_flag(payload, default=False)
    store = ctx["data"] / "capsules"
    service = CapsuleService(store, application=None, library_check=_library_check(ctx))
    try:
        record = service.run(
            capsule_id, execute=execute, requested_by=ctx["account"] or None
        )
    except CapsuleError as error:
        return failure("run", "run", error.code, str(error), capsule_id=capsule_id)
    run_id = str(record.get("run_id") or "")
    try:
        receipt_path = (
            str(service.run_receipt_path(capsule_id, run_id))
            if run_id
            else str(record.get("path") or "")
        )
    except CapsuleError as error:
        return failure("run", "run", error.code, str(error), capsule_id=capsule_id)
    print("run prepared: " + run_id + " -> " + receipt_path, file=ctx.get("console"))
    return success(
        "run", "run", capsule_id=capsule_id, run_id=run_id,
        run_status=str(record.get("status") or ""), executed=False,
    )


def _run_resume(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    run_id = _text(payload.get("run") or payload.get("run_id"), "plan.run")
    requested_capsule = payload.get("capsule") or payload.get("capsule_id")
    capsule_id = _text(requested_capsule, "plan.capsule") if requested_capsule else ""
    if not capsule_id or capsule_id.startswith(capsule_build.CAPSULE_ID_PREFIX):
        if not _run_execute_flag(payload, default=True):
            raise _Invalid("invalid_plan", "cap1 capsule resumes execute synchronously; plan.execute must be true")
        # Validate a caller-supplied capsule before looking up a run. A
        # cross-account run id must not reveal whether that run exists.
        if capsule_id:
            owner = _capsule_owner(ctx, capsule_id)
            if owner is not None and not _visible_owner(owner, ctx):
                return failure(
                    "run", "resume", "forbidden", "capsule belongs to another account",
                    capsule_id=capsule_id,
                )
        from . import run_service

        try:
            current = run_service.status(ctx["data"], run_id)
        except run_service.RunError as error:
            return _run_failure("resume", error, capsule_id=capsule_id, run_id=run_id)
        actual_capsule_id = str(current.get("capsule_id") or "")
        if capsule_id and capsule_id != actual_capsule_id:
            raise _Invalid("invalid_plan", "plan.capsule does not match the run record")
        owner = _capsule_owner(ctx, actual_capsule_id)
        if owner is not None and not _visible_owner(owner, ctx):
            return failure(
                "run", "resume", "forbidden", "capsule belongs to another account",
                capsule_id=actual_capsule_id,
            )
        try:
            record = run_service.resume(ctx["data"], run_id)
        except run_service.RunError as error:
            return _run_failure("resume", error, capsule_id=actual_capsule_id, run_id=run_id)
        return success(
            "run", "resume", capsule_id=actual_capsule_id, run_id=run_id,
            run_status=str(record.get("status") or ""), executed=True, resumed=True,
        )
    owner = _capsule_owner(ctx, capsule_id)
    if owner is not None and not _visible_owner(owner, ctx):
        return failure("run", "resume", "forbidden", "capsule belongs to another account", capsule_id=capsule_id)
    execute = _run_execute_flag(payload, default=True)
    store = ctx["data"] / "capsules"
    service = CapsuleService(store, application=None, library_check=_library_check(ctx))
    try:
        record = service.resume(capsule_id, run_id, execute=execute,
                                requested_by=ctx["account"] or None)
    except CapsuleError as error:
        return failure("run", "resume", error.code, str(error),
                       capsule_id=capsule_id, run_id=run_id)
    return success(
        "run", "resume", capsule_id=capsule_id, run_id=run_id,
        run_status=str(record.get("status") or ""),
        executed=bool(record.get("executed")),
        resumed=bool(record.get("resumed", True)),
    )


# -- slot-installer -------------------------------------------------------


def _zip_tree(source: Path, destination: Path) -> Path:
    """Pack a payload directory so ``TreeRegistry.install`` can hash one file.

    ``install`` accepts a staged directory only when it already has a tree
    receipt; a plain payload directory has none, so it is zipped here. Symlinks
    are skipped to keep every archived entry inside the payload directory.
    """

    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as bundle:
        for item in sorted(source.rglob("*")):
            if item.is_symlink() or not item.is_file():
                continue
            bundle.write(item, item.relative_to(source).as_posix())
    return destination


def _slot_install(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    version = _text(payload.get("version"), "plan.version")
    install_uuid = str(payload.get("install_uuid") or uuid.uuid4().hex).strip()
    target = payload.get("payload") or payload.get("path")
    if not target:
        return failure(
            "slot-installer", "install", "payload_missing",
            "plan.payload must name an installation directory or a zip archive",
        )
    source = Path(str(target)).expanduser()
    if not source.exists():
        return failure(
            "slot-installer", "install", "payload_missing",
            "payload does not exist: " + str(source),
        )
    root = Path(ctx["root"]).expanduser()
    registry = TreeRegistry(root)
    archive: Path | None = None
    try:
        if source.is_dir():
            archive = root / "staging" / "trees" / (uuid.uuid4().hex + ".zip")
            archive.parent.mkdir(parents=True, exist_ok=True)
            _zip_tree(source, archive)
            result = registry.install(
                version, install_uuid, payload=archive, app_root=root
            )
        else:
            result = registry.install(
                version, install_uuid, payload=source, app_root=root
            )
    except TreeRegistryError as error:
        return failure(
            "slot-installer", "install", error.code, str(error), version=version,
        )
    except OSError as error:
        return failure(
            "slot-installer", "install", "io_error", str(error), version=version,
        )
    finally:
        if archive is not None and archive.exists():
            try:
                archive.unlink()
            except OSError:
                pass
    print("tree installed: " + str(result.get("tree_fp")), file=ctx.get("console"))
    return success(
        "slot-installer", "install",
        tree_fp=result.get("tree_fp"), version=result.get("version"),
        path=result.get("path"), payload_sha256=result.get("payload_sha256"),
        installed_at=result.get("installed_at"),
    )


def _slot_uninstall(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    registry = TreeRegistry(Path(ctx["root"]))
    tree_fp = str(payload.get("tree_fp") or payload.get("tree") or "").strip()
    if not tree_fp:
        version = payload.get("version")
        if not version:
            raise _Invalid(
                "invalid_plan", "plan.tree_fp or plan.version is required"
            )
        matches = [
            record for record in registry.trees()
            if str(record.get("version") or "") == str(version)
        ]
        if len(matches) != 1:
            return failure(
                "slot-installer", "uninstall", "tree_unknown",
                "version " + str(version) + " matches "
                + str(len(matches)) + " installed trees; pass plan.tree_fp",
                version=str(version),
            )
        tree_fp = str(matches[0].get("tree_fp") or "")
    try:
        entry = registry.forget(tree_fp, delete=True)
    except TreeRegistryError as error:
        return failure(
            "slot-installer", "uninstall", error.code, str(error), tree_fp=tree_fp,
        )
    except OSError as error:
        return failure(
            "slot-installer", "uninstall", "io_error", str(error), tree_fp=tree_fp,
        )
    print("tree forgotten: " + tree_fp, file=ctx.get("console"))
    return success(
        "slot-installer", "uninstall", tree_fp=tree_fp, deleted=True,
        version=entry.get("version"),
    )


# -- library-installer ----------------------------------------------------


def _plugins(ctx: Mapping[str, Any]) -> PluginManager:
    """The manager the CLI library install builds, with $DATA already resolved.

    ``operon.cli`` passes ``data_directory(...)`` to this same constructor; at
    the root there is no profile to resolve, so ``$DATA`` goes in directly.
    """

    return PluginManager(Path(ctx["data"]))


def _library_check(ctx: Mapping[str, Any]) -> Any:
    """Mirror ``capsule.service.library_check_for`` without an Application.

    The root has no ``Application.service.plugins``; its installed library is
    the same registry the CLI library installs into, so the check is rebuilt
    from ``PluginManager.state()``. An unreadable state returns ``None`` and
    the capsule service then reports ``library_missing`` instead of pretending
    the operators are installed.
    """

    try:
        state = _plugins(ctx).state() or {}
    except Exception:  # noqa: BLE001 - unknown state is an unknown library
        return None
    names = set()
    for descriptor in state.get("descriptors") or []:
        if not isinstance(descriptor, Mapping):
            continue
        identifier = str(descriptor.get("id") or "")
        if identifier:
            names.add(identifier)
            names.add(identifier.split(".")[0])
        distribution = str(descriptor.get("distribution") or "")
        if distribution:
            names.add(distribution.replace("-", "_"))

    installed = {}
    libraries_root = ctx["data"] / "plugins" / "libraries"
    try:
        for entry in sorted(libraries_root.iterdir()):
            name, separator, version = entry.name.rpartition("-v")
            if separator and name and version:
                installed.setdefault(name, set()).add(version)
    except OSError:
        installed = {}

    def check(operators):
        missing = sorted(
            operator
            for operator in operators
            if operator not in names
            and not any(name.startswith(operator + ".") for name in names)
        )
        if missing:
            return {
                "ok": False,
                "code": "library_missing",
                "detail": "operators not installed: " + ", ".join(missing),
                "missing": missing,
            }
        return {
            "ok": True,
            "code": None,
            "detail": str(len(operators)) + " operator(s) installed",
            "missing": [],
        }

    packages = []
    try:
        for entry in sorted(libraries_root.iterdir()):
            name, separator, release = entry.name.rpartition("-v")
            if not separator:
                continue
            document = json.loads((entry / "library.json").read_text(encoding="utf-8"))
            library = str(document.get("library") or name)
            descriptors = []
            for package in document.get("packages") or []:
                for operator in (package.get("entry_points") or {}):
                    descriptors.append(
                        {
                            "kind": "operator",
                            "id": str(operator),
                            "distribution": library,
                            "package_version": release,
                        }
                    )
            packages.append({"name": library, "version": release, "descriptors": descriptors})
    except (OSError, ValueError):
        packages = []
    check.installed = {"packages": packages} if packages else installed
    return check


def _library_install(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    target = payload.get("payload") or payload.get("path")
    if not target:
        return failure(
            "library-installer", "install", "payload_missing",
            "plan.payload must name a library wheel",
        )
    path = Path(str(target)).expanduser()
    if not path.is_file():
        return failure(
            "library-installer", "install", "payload_missing",
            "payload is not a file: " + str(path),
        )
    try:
        result = install_library(
            _plugins(ctx), path,
            name=payload.get("name") or None,
            version=payload.get("version") or None,
        )
    except Exception as error:  # noqa: BLE001 - one plan must not stop the loop
        import traceback
        traceback.print_exc()
        return failure(
            "library-installer", "install",
            getattr(error, "code", None) or "library_install_failed", str(error),
        )
    print("library installed: " + str(result.get("name") or result.get("library")), file=ctx.get("console"))
    return success(
        "library-installer", "install",
        library=result.get("name") or result.get("library"),
        library_version=result.get("library_version") or result.get("version"),
        installed=True,
    )


def _library_uninstall(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    name = _text(payload.get("name") or payload.get("library"), "plan.name")
    try:
        result = uninstall_library(_plugins(ctx), name)
    except Exception as error:  # noqa: BLE001 - one plan must not stop the loop
        return failure(
            "library-installer", "uninstall",
            getattr(error, "code", None) or "library_uninstall_failed", str(error),
            library=name,
        )
    print("library removed: " + str(result.get("removed") or name), file=ctx.get("console"))
    return success(
        "library-installer", "uninstall", library=result.get("removed") or name,
        libraries=result.get("libraries") or [],
    )


# -- env ------------------------------------------------------------------


def _env_status(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    """Return a small, read-only host readiness document."""

    import platform
    import sys

    root = Path(ctx["root"]).expanduser()
    data = Path(ctx["data"]).expanduser()
    trees = []
    try:
        document = json.loads((root / "trees.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = {}
    entries = document.get("trees") if isinstance(document, dict) else None
    if isinstance(entries, dict):
        for fingerprint, record in entries.items():
            if not isinstance(record, dict):
                continue
            trees.append(
                {
                    "tree_fp": str(fingerprint),
                    "version": record.get("version"),
                    "path": record.get("path"),
                }
            )
    versions = sorted({str(item["version"]) for item in trees if item.get("version")})
    return success(
        "env",
        "status",
        platform=platform.system(),
        release=platform.release(),
        python=sys.version.split()[0],
        root=str(root),
        data=str(data),
        root_writable=os.access(str(root), os.W_OK),
        data_writable=os.access(str(data), os.W_OK),
        tree_count=len(trees),
        trees=trees,
        slot_versions=versions,
    )


def _env_resolve(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    """Validate an environment lock and derive its deterministic plan.

    This command does not install or probe an interpreter.  It proves that the
    supplied lock is internally consistent and returns a digest-bound plan.
    ``save`` persists that plan under the root data directory for later use.
    """
    from .assets.canonical import canonical_bytes
    from .assets.errors import AssetError
    from .assets.lock import validate_lock

    save = payload.get("save", False)
    if not isinstance(save, bool):
        raise _Invalid("invalid_plan", "plan.save must be a boolean")
    control = ("save", "module", "kind", "version", "plan_type", "action")
    lock = {key: value for key, value in payload.items() if key not in control}
    try:
        validate_lock(lock)
    except AssetError as error:
        return failure("env", "resolve", error.code, error.message)

    plan = {
        "schema": "environment-plan/1",
        "lock_id": lock["lock_id"],
        "fingerprint": lock.get("fingerprint"),
        "interpreter": dict(lock["interpreter"]),
        "dependencies": [dict(item) for item in lock["dependencies"]],
        "resources": [dict(item) for item in lock["resources"]],
        "platforms": list(lock.get("platforms") or []),
    }
    encoded = canonical_bytes(plan)
    plan["plan_id"] = hashlib.sha256(encoded).hexdigest()
    path = None
    if save:
        directory = Path(ctx["data"]) / "environment-plans"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            destination = directory / (plan["plan_id"] + ".json")
            temporary = directory / ("." + plan["plan_id"] + "." + uuid.uuid4().hex + ".tmp")
            temporary.write_bytes(canonical_bytes(plan) + b"\n")
            os.replace(temporary, destination)
            path = destination
        except OSError as error:
            return failure("env", "resolve", "io_error", str(error))
    result = success(
        "env",
        "resolve",
        plan=plan,
        plan_id=plan["plan_id"],
        lock_id=lock["lock_id"],
        fingerprint=lock.get("fingerprint"),
        validated=True,
        installed=False,
    )
    if path is not None:
        result["plan_path"] = str(path)
    return result


# -- slot-pack ------------------------------------------------------------


def _slot_pack(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    """Pack one tree directory into a payload zip under the data area."""

    version = _text(payload.get("version"), "plan.version")
    target = payload.get("path") or payload.get("directory")
    if not target:
        return failure(
            "slot-pack", "pack", "payload_missing",
            "plan.path must name the tree directory to pack",
        )
    source = Path(str(target)).expanduser()
    if not source.is_dir():
        return failure(
            "slot-pack", "pack", "payload_missing",
            "payload directory does not exist: " + str(source),
        )
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", version) or "slot"
    directory = Path(ctx["data"]) / "payloads"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / (safe + "-" + uuid.uuid4().hex[:8] + ".zip")
    try:
        _zip_tree(source, destination)
        digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    except OSError as error:
        return failure(
            "slot-pack", "pack", "io_error", str(error), version=version
        )
    return success(
        "slot-pack",
        "pack",
        version=version,
        path=str(destination),
        sha256=digest,
        bytes=destination.stat().st_size,
    )


_HANDLERS: dict[tuple[str, str], Callable[[Mapping[str, Any], Mapping[str, Any]], dict]] = {
    ("slot-installer", "install"): _slot_install,
    ("slot-installer", "uninstall"): _slot_uninstall,
    ("library-installer", "install"): _library_install,
    ("library-installer", "uninstall"): _library_uninstall,
    ("asset", "status"): _asset_status,
    ("asset", "list"): _asset_list,
    ("asset", "add"): _asset_add,
    ("asset", "remove"): _asset_remove,
    ("asset", "resolve"): _asset_resolve,
    ("graph", "save"): _graph_save,
    ("graph", "delete"): _graph_delete,
    ("graph", "list"): _graph_list,
    ("graph", "show"): _graph_show,
    ("capsule", "build"): _capsule_build,
    ("capsule", "import"): _capsule_import,
    ("capsule", "export"): _capsule_export,
    ("capsule", "verify"): _capsule_verify,
    ("capsule", "remove"): _capsule_remove,
    ("capsule", "list"): _capsule_list,
    ("run", "run"): _run,
    ("run", "resume"): _run_resume,
    ("env", "status"): _env_status,
    ("env", "resolve"): _env_resolve,
    ("slot-build", "build"): _slot_pack,
}


def handle(plan: Any, ctx: Mapping[str, Any]) -> dict:
    """Dispatch one plan to its module handler and return one result.

    ``ctx`` carries ``root``, ``data`` and ``account`` plus the mailbox
    headers (``module``, ``version``, ``plan_type``) when the caller has them.
    A bad plan is a failed result, never an exception.
    """

    module = ""
    kind = ""
    root, data, account = _context(ctx)
    context = {
        "root": root,
        "data": data,
        "account": account,
        "console": ctx.get("console"),
        "role": str(ctx.get("role") or ""),
        "version": str(ctx.get("version") or ""),
    }
    try:
        payload, envelope = _payload_of(plan)
        module, kind = _target(payload, ctx, envelope)
        if module in NOT_IMPLEMENTED:
            return failure(
                module, kind, "not_implemented",
                module + " is not implemented in 1.0.0; the plan was not executed",
            )
        if module not in MODULE_INDEX:
            from .module_runtime import ModuleRuntimeError, run_external
            try:
                detail = run_external(root, module, context["version"], kind, payload)
            except ModuleRuntimeError:
                return failure(
                    module, kind, "unknown_plan", "unknown module: " + (module or "<empty>")
                )
            return {"status": "succeeded", "module": module, "kind": kind, "result": detail}
        handler = _HANDLERS.get((module, kind))
        if handler is None:
            from .module_runtime import ModuleRuntimeError, run_external
            try:
                detail = run_external(root, module, context["version"], kind, payload)
            except ModuleRuntimeError:
                return failure(
                    module, kind, "unknown_plan",
                    "unknown kind for " + module + ": " + (kind or "<empty>"),
                )
            return {"status": "succeeded", "module": module, "kind": kind, "result": detail}
        return handler(payload, context)
    except _Invalid as error:
        return failure(module, kind, error.code, error.message)
