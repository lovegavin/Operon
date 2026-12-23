"""Root module handlers - the plan dispatch table of the root interpreter.

A plan names one module and one kind.  :data:`MODULES` is the machine-readable
catalog the root advertises, and :func:`handle` is the only place that performs
the work.  The rule this module exists to keep is that nothing is ever reported
as succeeded because a later release is expected to implement it: an unknown
module, an unknown kind, or a kind 6.0.0 does not cover returns a ``failed``
result with a stable ``code``.

Every path a handler writes stays under the fixed root carried in ``ctx``.
Historical run and capsule records are read-only (docs/protocol/capsule-run.md).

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
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping

from .assets import blob_store
from .assets.errors import AssetError
from .assets.index import AssetIndex
from .authorization import HISTORY_MODULES, retired_history_request, retired_slot_request
from .capsules import build as capsule_build
from .graphs import store as graph_store
from .library_install import install_library, uninstall_library
from .paths import data_dir
from .plugins import PluginManager
from .root_state import root_fingerprint

MODULE_VERSION = "1"
SUCCEEDED = "succeeded"
FAILED = "failed"

#: Plan types or kinds that change the root itself; only an administrator may
#: run them.  The mailbox ``submit`` vocabulary does not offer these yet, so
#: this guards the day it does instead of being silently absent.
ROOT_LIFECYCLE = frozenset({"root-upgrade", "root-uninstall", "root-lifecycle"})

#: Modules that are declared for protocol completeness but have no 6.0.0
#: implementation.  Every plan for them is refused, never accepted quietly.
NOT_IMPLEMENTED = frozenset({"library-build"})

#: The advertised catalog is derived from the module manifests, not from
#: this file: adding a module or a version is a manifest edit, never a root
#: code change.  The literal table below is only a safety net for a build
#: that shipped without its manifest data files.
_MODULE_FALLBACK = (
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
        "description": 'List historical capsules.',
        "kinds": ['list'],
    },
    {
        "name": 'run',
        "version": MODULE_VERSION,
        "description": 'Read historical run records and journals.',
        "kinds": ['journal', 'status'],
    },
    {
        "name": 'env',
        "version": MODULE_VERSION,
        "description": 'Report host platform and root/data writability.',
        "kinds": ['status'],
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
    "capsule-query": "list",
    "graph-save": "save",
    "run-status": "status",
    "run-journal": "journal",
    "library-build": "build",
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
    data = Path(ctx["data"]).absolute() if ctx.get("data") else data_dir(root)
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
    return bool(ctx.get("account")) and ctx.get("role") in ("owner", "admin")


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
    if ctx.get("role") not in ("agent", "user", "admin", "owner"):
        return ""
    if isinstance(value, Mapping):
        account = value.get("account")
        root_id = value.get("root_id")
        if (isinstance(account, str) and account and account.lower() != "unknown" and isinstance(root_id, str)
                and root_id.strip() and root_id.lower() != "unknown"):
            return _ScopedAccount(account, root_id)
        if not _ctx_admin(ctx):
            return ""
    if _ctx_admin(ctx):
        return _effective_owner(value, ctx)
    return value if isinstance(value, str) and value.lower() != "unknown" else ""


def _visible_owner(owner: Any, ctx: Mapping[str, Any]) -> bool:
    """Admin sees every record; an account sees only its own qualified owner."""
    if _ctx_admin(ctx):
        return True
    account = _owner_of(owner) if isinstance(owner, Mapping) else str(owner or "")
    if not account or account != str(ctx.get("account") or ""):
        return False
    owner_root = owner.get("root_id") if isinstance(owner, Mapping) else getattr(owner, "root_id", "")
    ctx_root = str(ctx.get("root_id") or "")
    return not owner_root or owner_root == ctx_root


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
        from .libraries.installer import _parse_version, _scan_libraries
        from .libraries.package import WHEEL_DIST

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
                installed, key=lambda row: _parse_version(row["version"])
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
        if not _visible_owner(owner, ctx):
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


def _capsule_list(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    try:
        capsules, invalid = capsule_build.scan_capsules(ctx["data"])
    except capsule_build.CapsuleError as error:
        return failure("capsule", "list", error.code, error.message)
    visible = []
    invalid_visible = []
    from .capsules import provenance

    for row in capsules:
        capsule_id = str(row.get("capsule_id") or "")
        owner = _owner_value(row.get("created_by"), ctx)
        if _visible_owner(owner, ctx):
            item = {key: row.get(key) for key in ("capsule_id", "graph", "step_count", "created_at", "path")}
            item.update(created_by=owner, owner=owner)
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


def _run_history(payload: Mapping[str, Any], ctx: Mapping[str, Any], kind: str) -> dict:
    from . import run_service

    run_id = payload.get("run") or payload.get("run_id")
    try:
        record = run_service.read_history(
            ctx["data"], run_id, account=ctx["account"], role=ctx["role"], root_id=ctx["root_id"]
        )
        if kind == "journal":
            events = run_service.journal_events(ctx["data"], run_id)
            return success("run", kind, run_id=run_id, events=events)
        return success("run", kind, run=record)
    except run_service.RunError as error:
        return failure("run", kind, error.code, error.message)


# -- library-installer ----------------------------------------------------


def _plugins(ctx: Mapping[str, Any]) -> PluginManager:
    """The manager the CLI library install builds, with $DATA already resolved.

    ``operon.cli`` passes ``data_directory(...)`` to this same constructor; at
    the root there is no profile to resolve, so ``$DATA`` goes in directly.
    """

    return PluginManager(Path(ctx["data"]))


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


_HANDLERS: dict[tuple[str, str], Callable[[Mapping[str, Any], Mapping[str, Any]], dict]] = {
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
    ("capsule", "list"): _capsule_list,
    ("run", "status"): lambda payload, ctx: _run_history(payload, ctx, "status"),
    ("run", "journal"): lambda payload, ctx: _run_history(payload, ctx, "journal"),
    ("env", "status"): _env_status,
    ("env", "resolve"): _env_resolve,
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
        # Never pass retired actions to an extension when the built-in is absent.
        if retired_slot_request(module, ctx.get("plan_type"), payload) or (
            envelope and retired_slot_request(envelope.get("module"), envelope.get("plan_type"))
        ):
            return failure(module, kind, "slot_retired", "Slot operations are not supported on this root.")
        header = envelope or {}
        plan_type = ctx.get("plan_type") or header.get("plan_type")
        if retired_history_request(module, plan_type, payload) or (
            envelope and retired_history_request(str(header.get("module") or module), header.get("plan_type"), payload)
        ):
            return failure(module, kind, "history_read_only", "Historical capsules and runs are read-only.")
        if module in HISTORY_MODULES or (module, kind) == ("asset", "resolve"):
            context["root_id"] = ctx.get("root_id") or root_fingerprint(root) or ""
        if module in HISTORY_MODULES:
            handler = _HANDLERS.get((module, kind))
            if handler is None:
                return failure(module, kind, "unknown_plan", "Unknown history query.")
            return handler(payload, context)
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
