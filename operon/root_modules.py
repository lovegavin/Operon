"""Root module handlers - the plan dispatch table of the root interpreter.

A plan names one module and one kind.  :data:`MODULES` is the machine-readable
catalog the root advertises, and :func:`handle` is the only place that performs
the work.  The rule this module exists to keep is that nothing is ever reported
as succeeded because a later release is expected to implement it: an unknown
module, an unknown kind, or a kind 6.0.0 does not cover returns a ``failed``
result with a stable ``code``.

Every path a handler writes stays under the fixed root carried in ``ctx``.
Historical graphs, capsules and runs are read-only (docs/protocol/graph.md and capsule-run.md).

Result contract::

    {"status": "succeeded" | "failed", "module": ..., "kind": ..., **detail}

A failed result always carries ``code`` and ``message``.  ``handle`` never
raises for a bad plan; the root loop still guards against handler bugs so one
plan can never stop the mailbox drain.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping

from .assets import blob_store, saved as saved_assets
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
        "description": 'Read historical graph revisions. Use analysis.save for new graphs.',
        "kinds": ['list', 'show'],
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
    "graph-list": "list",
    "graph-show": "show",
    "capsule-query": "list",
    "run-status": "status",
    "run-journal": "journal",
    "library-build": "build",
    "env-status": "status",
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
    if module in HISTORY_MODULES:
        kind = _KIND_BY_PLAN_TYPE.get(kind, kind)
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


def _capsule_owner(ctx: Mapping[str, Any], capsule_id: str) -> str | None:
    try:
        document = capsule_build.load_capsule(ctx["data"], capsule_id)
    except (capsule_build.CapsuleError, OSError):
        return None
    # Every root holds its own native record.  Delegated work records the
    # initiating account (root-qualified) in created_by and the executor only
    # in its neutral delegation sidecar; no sidecar overrides pool ownership.
    return _owner_value(document.get("created_by"), ctx)


def _graph_failure(kind: str, error: Exception) -> dict:
    result = failure("graph", kind, error.code, error.message)
    result.update(getattr(error, "detail", {}) or {})
    return result


def _may_read_graph_history(ctx: Mapping[str, Any]) -> bool:
    if _ctx_admin(ctx):
        return True
    from .accounts import Accounts, AccountsError

    try:
        accounts = Accounts(ctx["data"], ctx["root"] / "secrets")
        return bool(ctx["account"]) and not accounts.name_reused(ctx["account"])
    except (AccountsError, OSError):
        return False


def _graph_list(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    if not _may_read_graph_history(ctx):
        return success("graph", "list", graphs=[], count=0)
    try:
        graphs = graph_store.list_graphs(ctx["data"])
    except graph_store.GraphError as error:
        return _graph_failure("list", error)
    visible = []
    for row in graphs:
        owner = _owner_value(row.get("created_by"), ctx)
        if _visible_owner(owner, ctx):
            visible.append({**row, "created_by": owner})
    return success("graph", "list", graphs=visible, count=len(visible))


def _graph_show(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    graph_id = payload.get("graph_id") or payload.get("graph")
    if not isinstance(graph_id, str) or not graph_id.strip():
        raise _Invalid("invalid_plan", "plan.graph_id must be a non-empty string")
    revision = payload.get("revision")
    if revision is not None:
        if type(revision) is not int or revision < 1:
            raise _Invalid("invalid_plan", "plan.revision must be a positive integer")
    try:
        document = graph_store.load_graph(ctx["data"], graph_id.strip(), revision)
    except graph_store.GraphError as error:
        return _graph_failure("show", error)
    owner = _owner_value(document.get("created_by"), ctx)
    if not _visible_owner(owner, ctx) or not _may_read_graph_history(ctx):
        return failure("graph", "show", "graph_not_found", "No such graph history")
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


def _asset_access(ctx, *, create=False):
    from .accounts import Accounts, AccountsError

    accounts = Accounts(ctx["data"], ctx["root"] / "secrets")
    try:
        rows = accounts.list(only=ctx["account"])
        if not rows or rows[0]["status"] != "active" or rows[0]["role"] != ctx["role"]:
            raise AssetError("permission_denied", "An active local account is required")
        root_id = (saved_assets.local_identity(ctx["root"], ctx["data"]) if create
                   else root_fingerprint(ctx["root"]) or "")
        return saved_assets.PlanAccess(accounts, rows[0], root_id)
    except AccountsError as error:
        raise AssetError(error.code, str(error)) from None


def _visible_plans(ctx):
    from .assets.inspection import saved_inventory

    documents, incomplete = saved_inventory(ctx["data"])
    if not documents:
        return [], incomplete
    access = None if _ctx_admin(ctx) else _asset_access(ctx)
    return [doc for doc in documents if access is None or access.allows(doc)], incomplete


def _materialized_asset_rows(data: Path) -> list[dict[str, Any]]:
    document = AssetIndex(data / "assets").load()
    return [dict(record, key=key) for key, record in sorted(document["entries"].items())]


def _asset_status(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    data = ctx["data"]
    assets = len(_entry_names(data / "assets"))
    try:
        documents, incomplete = _visible_plans(ctx)
        store = blob_store.summary(data)
        materialized = _materialized_asset_rows(data)
    except blob_store.BlobStoreError as error:
        return failure("asset", "status", error.code, error.message)
    except AssetError as error:
        return failure("asset", "status", getattr(error, "code", "asset_index_invalid"), str(error))
    return success(
        "asset", "status", plans=len(documents), assets=assets,
        **({"plans_incomplete": True} if incomplete else {}),
        **({"plans_root": str(data / "plans"), "assets_root": str(data / "assets")} if _ctx_admin(ctx) else {}),
        store_assets=store["assets"], blobs=store["blobs"], store_bytes=store["bytes"],
        materialized=len(materialized),
        materialized_bytes=sum(int(row.get("size") or 0) for row in materialized),
    )


def _library_plan_labels(data, documents):
    """Match visible selections to installed declarations. See docs/protocol/operator-library.md."""
    from .assets.inspection import _READ_ERRORS
    from .assets.library_files import check_provenance

    labels = []
    incomplete = False
    for doc in documents:
        source = doc.get("source")
        if (doc["plan_id"].startswith("asp1_") or not isinstance(source, Mapping)
                or source.get("type") != "library" or "files" not in source or "library_version" not in source):
            continue
        try:
            check_provenance(data, doc)
        except _READ_ERRORS:
            # Keep the saved reference usable by ID, without inferring a match from a partial catalog.
            incomplete = True
            continue
        labels.append({"plan_id": doc["plan_id"], "library": source["name"],
                       "library_version": source["library_version"], "operators": dict(source["implementations"])})
    return labels, incomplete


def _asset_list(payload: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict:
    data = ctx["data"]
    assets = _entry_names(data / "assets") if _ctx_admin(ctx) else []
    try:
        from .assets.inspection import reference

        documents, incomplete = _visible_plans(ctx)
        plans = [doc["plan_id"] + ".json" for doc in documents]
        refs = [reference(doc) for doc in documents if not doc["plan_id"].startswith("asp1_")]
        library_plans, unconfirmed = _library_plan_labels(data, documents)
        stored = blob_store.list_assets(data, include_references=_ctx_admin(ctx))
        materialized = _materialized_asset_rows(data)
        if not _ctx_admin(ctx):
            for row in stored:
                row.pop("origin_note", None)
            fields = ("key", "kind", "id", "version", "platform", "size", "sha256", "tree_sha256", "mode")
            materialized = [{key: row[key] for key in fields if key in row} for row in materialized]
    except blob_store.BlobStoreError as error:
        return failure("asset", "list", error.code, error.message)
    except AssetError as error:
        return failure("asset", "list", getattr(error, "code", "asset_index_invalid"), str(error))
    return success("asset", "list", plans=plans, verification_refs=refs, library_plans=library_plans,
                   assets=assets, store=stored, materialized=materialized,
                   **({"plans_incomplete": True} if incomplete or unconfirmed else {}))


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


def _table_asset_plan(ctx, payload, *, names=None, capsule=None):
    from .analysis import AnalysisError, Workspace
    from .assets.inspection import saved_match
    from .assets.plan import finalize_plan, publish_plan

    try:
        persist = payload.get("save", False)
        if type(persist) is not bool:
            raise AssetError("invalid_plan", "Expected a boolean save flag")
        access = _asset_access(ctx)
        workspace = Workspace(ctx["data"], {"username": access.username, "role": access.role,
                                            "created_at": access.created_at})
        document = workspace.asset_plan({"username": access.username}, capsule=capsule, names=names,
                                        version=payload.get("version"))
        detail = {}
        if persist:
            current = _asset_access(ctx, create=True)
            if current.created_at != access.created_at:
                raise AssetError("permission_denied", "Account changed during extraction")
            document = finalize_plan({**document, "created_by": current.creator()})
            origin = {"kind": "capsule", "name": capsule} if capsule else {"kind": "library", "name": "tables"}
            path = publish_plan(ctx["data"], document, origin=origin, publisher=access.username)
            record = saved_match(ctx["data"], document["plan_id"])
            if not record or record[0] != path:
                raise AssetError("asset_plan_changed", "Saved selection changed during extraction")
            document = record[1]
            if document.get("created_by") != current.creator():
                raise AssetError("permission_denied", "This selection belongs to another account")
            detail["plan_path"] = str(path)
        return success("asset", "resolve", plan=document, plan_id=document["plan_id"],
                       entries=document["entries"], unresolved=[], **detail)
    except (AssetError, AnalysisError) as error:
        return failure("asset", "resolve", error.code, "Cannot extract the selected file requirements")
    except OSError:
        return failure("asset", "resolve", "asset_plan_save_failed", "Cannot store the selected plan")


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
    capsule_id = payload.get("capsule")
    if (library_name is not None and capsule_id is not None
            or (library_name is not None or capsule_id is not None)
            and (payload.get("requirements") is not None or payload.get("schema") == requirement_lib.SCHEMA_ID)):
        return failure("asset", "resolve", "invalid_plan", "Select exactly one source")
    if isinstance(capsule_id, str) and capsule_id.startswith("cap_"):
        if payload.get("operators") is not None:
            return failure("asset", "resolve", "invalid_plan", "A frozen capsule selects its own operators")
        return _table_asset_plan(ctx, payload, capsule=capsule_id)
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
            if not all(isinstance(item, str) and item.strip() for item in requested_operators):
                raise _Invalid("invalid_plan", "Expected operator names")
            selected = [item.strip() for item in requested_operators]
        else:
            selected = []
        if not selected:
            return failure("asset", "resolve", "invalid_plan",
                           "library asset resolution needs at least one operator")
        if library_name == "tables":
            return _table_asset_plan(ctx, payload, names=selected)
        from .assets import library_files, plan as plan_lib
        from .assets.inspection import saved_match

        persist = payload.get("save", False)
        version = payload.get("version")
        if type(persist) is not bool or (version is not None and (not isinstance(version, str) or not version.strip())):
            return failure("asset", "resolve", "invalid_plan", "Expected a library version and boolean save flag")
        try:
            access = _asset_access(ctx)
            document = library_files.installed_selection(
                data, library_name, version.strip() if version else None, selected, {"username": access.username})
            detail = {}
            if persist:
                current = _asset_access(ctx, create=True)
                if current.created_at != access.created_at:
                    raise AssetError("permission_denied", "Account changed during extraction")
                document = plan_lib.finalize_plan({**document, "created_by": current.creator()})
                origin = {"kind": "library", "name": library_name,
                          "library_version": document["source"]["library_version"]}
                path = plan_lib.publish_plan(data, document, origin=origin, publisher=access.username)
                record = saved_match(data, document["plan_id"])
                if not record or record[0] != path:
                    raise AssetError("asset_plan_changed", "Saved selection changed during extraction")
                document = record[1]
                if document.get("created_by") != current.creator():
                    raise AssetError("permission_denied", "This selection belongs to another account")
                detail["plan_path"] = str(path)
            return success("asset", "resolve", plan=document, plan_id=document["plan_id"],
                           entries=document["entries"], unresolved=[], **detail)
        except AssetError as error:
            return failure("asset", "resolve", error.code, "Cannot extract the selected file requirements")
        except OSError:
            return failure("asset", "resolve", "asset_plan_save_failed", "Cannot store the selected plan")
    if capsule_id is not None and not isinstance(capsule_id, str):
        raise _Invalid("invalid_plan", "plan.capsule must be a capsule id")
    if not _ctx_admin(ctx):
        # An ordinary account may extract library plans (above) or its own
        # capsule's requirements (below).  Arbitrary raw requirements remain
        # an administrator operation.
        if (not capsule_id or payload.get("requirements") is not None
                or payload.get("schema") == requirement_lib.SCHEMA_ID or not _may_read_graph_history(ctx)):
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
        root_id = root_fingerprint(ctx["root"])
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
            plan = saved_assets.bind_resolved(plan, _asset_access(ctx, create=True).creator())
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


_HANDLERS: dict[tuple[str, str], Callable[[Mapping[str, Any], Mapping[str, Any]], dict]] = {
    ("library-installer", "install"): _library_install,
    ("library-installer", "uninstall"): _library_uninstall,
    ("asset", "status"): _asset_status,
    ("asset", "list"): _asset_list,
    ("asset", "add"): _asset_add,
    ("asset", "remove"): _asset_remove,
    ("asset", "resolve"): _asset_resolve,
    ("graph", "list"): _graph_list,
    ("graph", "show"): _graph_show,
    ("capsule", "list"): _capsule_list,
    ("run", "status"): lambda payload, ctx: _run_history(payload, ctx, "status"),
    ("run", "journal"): lambda payload, ctx: _run_history(payload, ctx, "journal"),
    ("env", "status"): _env_status,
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
            return failure(module, kind, "history_read_only", "Only historical reads and host status are supported here.")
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
