"""Studio console HTTP surface.

The studio UI needs object-centric read models plus a small writable asset-plan
editor. Every write here goes through :mod:`operon.assets.plan`; nothing in this
module re-implements installation, publishing or validation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse

from operon.assets.manifest import strict_loads
from operon.assets.plan import (
    ASSET_PLAN_DIR,
    SCHEMA_ID,
    AssetError,
    build_library_plan,
    finalize_plan,
    load_plan,
    prepare_store_plan,
    publish_plan,
    resolve_plan,
    validate_plan,
)
from operon.assets.store import AssetStore

UPLOAD_LIMIT = 1024 * 1024 * 1024
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")
_ENTRY_FIELDS = {"id", "version", "kind", "platform", "sha256", "size", "unpack",
                 "urls", "sources", "requires"}
# Older library-union exports used this schema for the same asset-plan body.
_UNION_SCHEMA_ALIAS = "operon.asset-plan/1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _plugins_root(service) -> Path:
    return Path(service.plugins.directory)


def _drafts_root(service) -> Path:
    root = Path(service.directory) / "asset-plan-drafts"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _uploads_root(service) -> Path:
    root = Path(service.directory) / "studio-uploads"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _actor(request: Request, capability: str = "edit") -> str:
    bridge = getattr(request.app.state, "bridge", None)
    if bridge is None:
        raise HTTPException(503, "Studio bridge is not ready")
    return bridge.actor(request, capability)


def _actor_or_none(request: Request) -> str | None:
    bridge = getattr(request.app.state, "bridge", None)
    if bridge is None:
        return None
    try:
        return bridge.actor(request, "edit")
    except HTTPException:
        return None


def _draft_path(service, draft_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", draft_id or ""):
        raise HTTPException(404, "草稿不存在。")
    path = _drafts_root(service) / f"{draft_id}.json"
    if not path.is_file():
        raise HTTPException(404, "草稿不存在。")
    return path


def _read_draft(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise HTTPException(500, f"草稿无法读取：{error}") from error
    if not isinstance(value, dict) or value.get("schema") != "operon.asset-plan-draft/1":
        raise HTTPException(500, "草稿格式不受支持。")
    return value


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    os.replace(temporary, path)


def _normalize_entry(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise HTTPException(422, "资源条目必须是对象。")
    unknown = set(raw) - _ENTRY_FIELDS
    if unknown:
        raise HTTPException(422, f"资源条目包含未知字段：{', '.join(sorted(unknown))}")
    entry = {key: raw[key] for key in _ENTRY_FIELDS if key in raw}
    for key in ("id", "version", "kind", "platform", "unpack"):
        if not isinstance(entry.get(key), str) or not entry[key]:
            raise HTTPException(422, f"资源条目缺少 {key}。")
    if entry["kind"] not in ("interpreter", "dependency-set", "resource"):
        raise HTTPException(422, "资源条目 kind 只能是 interpreter/dependency-set/resource。")
    if entry["platform"] not in ("win-x64", "linux-x64", "darwin-arm64", "any"):
        raise HTTPException(422, "资源条目 platform 未知。")
    if entry["unpack"] not in ("zip", "tar.gz", "none"):
        raise HTTPException(422, "资源条目 unpack 未知。")
    size = entry.get("size", 0)
    if not isinstance(size, int) or size < 0:
        raise HTTPException(422, "资源条目 size 必须是非负整数。")
    entry["size"] = size
    # A draft may start from a bare entry: sha256 and mirrors may be filled in
    # later from the link editor. Keep only fields that were sent so an empty
    # draft stays savable while publish still re-validates completeness.
    if not entry.get("sha256"):
        entry.pop("sha256", None)
    if not entry.get("urls"):
        entry.pop("urls", None)
    if not entry.get("sources"):
        entry.pop("sources", None)
    return entry


def _is_union_plan(document: dict) -> bool:
    """Whether a plan document is a library union instead of a studio plan.

    Library unions are ``asset-plan/1`` documents whose ``source.type`` is
    ``library``; older exports used ``operon.asset-plan/1`` for the same body.
    """

    schema = document.get("schema")
    if schema == _UNION_SCHEMA_ALIAS:
        return True
    if schema != SCHEMA_ID:
        return False
    source = document.get("source")
    return isinstance(source, dict) and source.get("type") == "library"


def _union_entry(raw: object, default_platform: str) -> dict:
    """Map one library-union entry onto the editable studio entry shape.

    Union entries carry transport ``sources`` (local/http/https/rsync/scp/git)
    where studio drafts use ``urls``, and they omit fields only lock/capsule
    plans pin, so the required studio fields are defaulted. Source items are
    copied verbatim: every mirror keeps the exact fields the union shipped with
    and plan validation re-checks them, so nothing meaningful is dropped.
    """

    if not isinstance(raw, dict):
        raise HTTPException(422, "资源条目必须是对象。")
    unknown = set(raw) - _ENTRY_FIELDS
    if unknown:
        raise HTTPException(422, f"资源条目包含未知字段：{', '.join(sorted(unknown))}")
    mapped = {
        "id": raw.get("id"),
        "version": raw.get("version") or "1.0.0",
        "kind": raw.get("kind") or "resource",
        "platform": raw.get("platform") or default_platform or "any",
        "unpack": raw.get("unpack") or "none",
    }
    if raw.get("sha256") is not None:
        mapped["sha256"] = raw["sha256"]
    if raw.get("size") is not None:
        mapped["size"] = raw["size"]
    for key in ("urls", "sources", "requires"):
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, list):
            raise HTTPException(422, f"资源条目 {key} 必须是数组。")
        mapped[key] = [dict(item) if isinstance(item, dict) else item for item in value]
    return _normalize_entry(mapped)


def _union_entries(document: dict) -> list[dict]:
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list):
        raise HTTPException(422, "资产计划 entries 必须是数组。")
    default_platform = str(document.get("platform") or "any")
    return [_union_entry(item, default_platform) for item in raw_entries]


def _import_plan(document: dict) -> dict:
    """Return an importable view of a plan document without mutating it."""

    if _is_union_plan(document):
        return {**document, "entries": _union_entries(document)}
    return validate_plan(document)


def _read_plan_document(path: Path) -> dict:
    """Read a plan file for import; studio plans are validated afterwards."""

    try:
        document = strict_loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise AssetError(f"asset plan could not be read: {path}: {error}") from error
    if not isinstance(document, dict):
        raise AssetError("asset plan must be a JSON object: " + str(path))
    return document


def _build_plan(title: str, entries: list[dict]) -> dict:
    document = {
        "schema": SCHEMA_ID,
        "source": {"type": "operator", "operator": "studio-manual"},
        "platform": entries[0]["platform"] if entries else "any",
        "manifest": None,
        "entries": entries,
        "bytes_total": sum(int(entry.get("size") or 0) for entry in entries),
    }
    try:
        # Drafts may be incomplete; publish_plan re-validates strictly.
        return finalize_plan(document, require_complete=False)
    except AssetError as error:
        raise HTTPException(422, str(error)) from error


def _readiness(service, plan: dict) -> dict:
    store_root = AssetStore.default_root(service.root)
    try:
        return prepare_store_plan(plan, store_root)
    except Exception as error:  # transport/backend specific, surfaced as data
        return {"status": "plan_unavailable", "store": str(store_root),
                "entries": [], "needs_assets": [], "message": str(error)}


def _summary(draft: dict) -> dict:
    plan = draft.get("plan") or {}
    readiness = draft.get("readiness") or {}
    origin = plan.get("origin") if isinstance(plan.get("origin"), dict) else {}
    return {
        "draft_id": draft.get("draft_id"),
        "title": draft.get("title"),
        "plan_id": plan.get("plan_id"),
        "kind": "manual",
        "source": (plan.get("source") or {}).get("type"),
        "entries": len(plan.get("entries") or ()),
        "bytes_total": plan.get("bytes_total"),
        "status": readiness.get("status") or "draft",
        "updated_at": draft.get("updated_at"),
        "published": draft.get("published"),
        "name": draft.get("title") or origin.get("name"),
    }


def _published_plans(service):
    root = _plugins_root(service) / ASSET_PLAN_DIR
    for path in sorted(root.glob("*.json")):
        try:
            yield load_plan(path), path
        except AssetError:
            continue


def _published_summary(plan: dict, path: Path) -> dict:
    origin = plan.get("origin") if isinstance(plan.get("origin"), dict) else {}
    source = plan.get("source") if isinstance(plan.get("source"), dict) else {}
    return {
        "plan_id": plan.get("plan_id"),
        "path": str(path),
        "title": origin.get("name") or source.get("operator") or source.get("type"),
        "kind": origin.get("kind") or source.get("type"),
        "source": source.get("type"),
        "entries": len(plan.get("entries") or ()),
        "operators": len(plan.get("operators") or ()),
        "bytes_total": plan.get("bytes_total"),
        "created_at": plan.get("created_at"),
        "origin": origin or None,
    }


def _detail(draft: dict, service, *, actor: str | None = None,
            readiness: dict | None = None) -> dict:
    plan = draft.get("plan") or {}
    return {
        "draft": draft,
        "plan": plan,
        "summary": _summary(draft),
        "readiness": readiness if readiness is not None else (draft.get("readiness") or {}),
        "capabilities": {"write": actor is not None, "actor": actor},
    }


def mount_studio(app, service):
    @app.get("/api/studio/catalog")
    async def studio_catalog(request: Request):
        published = []
        for plan, path in _published_plans(service):
            published.append(_published_summary(plan, path))
        drafts = [_summary(_read_draft(path)) for path in sorted(_drafts_root(service).glob("*.json"))]
        actor = await asyncio.to_thread(_actor_or_none, request)
        return {
            "actor": actor,
            "capabilities": {"write": actor is not None},
            "plans": {"drafts": drafts, "published": published},
            "counts": {"drafts": len(drafts), "published": len(published)},
        }

    @app.get("/api/studio/plans")
    async def studio_plans(request: Request):
        drafts = [_summary(_read_draft(path)) for path in sorted(_drafts_root(service).glob("*.json"))]
        published = []
        for plan, path in _published_plans(service):
            published.append(_published_summary(plan, path))
        return {"drafts": drafts, "published": published,
                "plans": drafts + published,
                "count": len(drafts) + len(published),
                "actor": await asyncio.to_thread(_actor_or_none, request)}

    @app.post("/api/studio/plans")
    async def studio_plan_create(request: Request, payload: dict):
        actor = await asyncio.to_thread(_actor, request)
        title = str(payload.get("title") or "").strip() or "未命名资产计划"
        entries = [_normalize_entry(item) for item in (payload.get("entries") or [])]
        plan = _build_plan(title, entries)
        draft = {
            "schema": "operon.asset-plan-draft/1",
            "draft_id": uuid.uuid4().hex[:12],
            "title": title,
            "plan": plan,
            "created_at": _now(),
            "updated_at": _now(),
            "updated_by": actor,
            "readiness": {},
            "published": None,
        }
        _write_json(_drafts_root(service) / f"{draft['draft_id']}.json", draft)
        return _detail(draft, service, actor=actor)

    @app.post("/api/studio/plans/import")
    async def studio_plan_import(request: Request, payload: dict):
        """Create an editable draft from a plan file or a library union.

        Editing a library union is an explicit copy: the published plan and the
        library install are never touched by later draft saves.
        """
        actor = await asyncio.to_thread(_actor, request)
        try:
            if payload.get("plan") is not None:
                document = payload["plan"]
                if not isinstance(document, dict):
                    raise AssetError("asset plan must be a JSON object")
                source_plan = _import_plan(document)
            elif payload.get("path"):
                candidate = Path(str(payload["path"])).expanduser().resolve()
                if not candidate.is_file():
                    raise AssetError("asset plan file not found: " + str(candidate))
                document = await asyncio.to_thread(_read_plan_document, candidate)
                source_plan = _import_plan(document)
            elif payload.get("library_root"):
                root = Path(str(payload["library_root"])).expanduser().resolve()
                if not root.is_dir():
                    raise AssetError("library root not found: " + str(root))
                union = await asyncio.to_thread(build_library_plan, root)
                source_plan = _import_plan(union)
            else:
                raise HTTPException(422, "需要 plan、path 或 library_root 之一。")
        except AssetError as error:
            raise HTTPException(422, str(error)) from error
        entries = [_normalize_entry(dict(item)) for item in source_plan.get("entries") or ()]
        origin = source_plan.get("origin") if isinstance(source_plan.get("origin"), dict) else {}
        source = source_plan.get("source") if isinstance(source_plan.get("source"), dict) else {}
        default_title = origin.get("name") or source.get("operator") or source.get("type") or "资产计划"
        title = str(payload.get("title") or "").strip() or default_title + "（并集副本）"
        plan = _build_plan(title, entries)
        draft = {
            "schema": "operon.asset-plan-draft/1",
            "draft_id": uuid.uuid4().hex[:12],
            "title": title,
            "plan": plan,
            "imported_from": {
                "path": str(payload.get("path") or ""),
                "library_root": str(payload.get("library_root") or ""),
                "plan_id": source_plan.get("plan_id"),
                "schema": source_plan.get("schema"),
                "source": source.get("type"),
            },
            "created_at": _now(),
            "updated_at": _now(),
            "updated_by": actor,
            "readiness": {},
            "published": None,
        }
        _write_json(_drafts_root(service) / (draft["draft_id"] + ".json"), draft)
        return _detail(draft, service, actor=actor)

    @app.get("/api/studio/plans/{draft_id}")
    async def studio_plan_show(request: Request, draft_id: str):
        actor = await asyncio.to_thread(_actor_or_none, request)
        draft = _read_draft(_draft_path(service, draft_id))
        readiness = await asyncio.to_thread(_readiness, service, draft["plan"])
        return _detail(draft, service, actor=actor, readiness=readiness)

    @app.put("/api/studio/plans/{draft_id}")
    @app.patch("/api/studio/plans/{draft_id}")
    async def studio_plan_save(request: Request, draft_id: str, payload: dict):
        actor = await asyncio.to_thread(_actor, request)
        path = _draft_path(service, draft_id)
        draft = _read_draft(path)
        title = str(payload.get("title") or draft.get("title") or "").strip()
        if not title:
            raise HTTPException(422, "资产计划需要名称。")
        raw_entries = payload.get("entries")
        if raw_entries is None:
            raw_entries = (draft.get("plan") or {}).get("entries") or []
        entries = [_normalize_entry(item) for item in raw_entries]
        plan = _build_plan(title, entries)
        draft.update({"title": title, "plan": plan, "updated_at": _now(),
                      "updated_by": actor, "published": draft.get("published")})
        draft["readiness"] = await asyncio.to_thread(_readiness, service, plan)
        _write_json(path, draft)
        return _detail(draft, service, actor=actor)

    @app.post("/api/studio/plans/{draft_id}/validate")
    async def studio_plan_validate(request: Request, draft_id: str):
        await asyncio.to_thread(_actor, request)
        path = _draft_path(service, draft_id)
        draft = _read_draft(path)
        readiness = await asyncio.to_thread(_readiness, service, draft["plan"])
        draft["readiness"] = readiness
        draft["updated_at"] = _now()
        _write_json(path, draft)
        return {"draft_id": draft_id, "readiness": readiness,
                "plan": draft["plan"], "summary": _summary(draft)}

    @app.post("/api/studio/plans/{draft_id}/publish")
    async def studio_plan_publish(request: Request, draft_id: str):
        actor = await asyncio.to_thread(_actor, request)
        path = _draft_path(service, draft_id)
        draft = _read_draft(path)
        plan = validate_plan(draft["plan"])
        try:
            published = await asyncio.to_thread(
                publish_plan, _plugins_root(service), plan,
                origin={"kind": "manual", "name": draft["title"]},
                publisher=actor,
            )
        except AssetError as error:
            raise HTTPException(422, str(error)) from error
        record = {
            "path": str(published),
            "plan_id": plan["plan_id"],
            "published_at": _now(),
            "publisher": actor,
        }
        draft["published"] = record
        draft["updated_at"] = _now()
        _write_json(path, draft)
        return {"draft": draft, "published": record, "plan": plan,
                "summary": _published_summary(plan, published)}

    @app.get("/api/studio/plans/{draft_id}/readiness")
    async def studio_plan_readiness(draft_id: str):
        draft = _read_draft(_draft_path(service, draft_id))
        return {"draft_id": draft_id,
                "readiness": await asyncio.to_thread(_readiness, service, draft["plan"])}

    @app.get("/api/studio/published/{identifier:path}")
    async def studio_published_show(identifier: str):
        try:
            path = await asyncio.to_thread(resolve_plan, _plugins_root(service), identifier)
        except AssetError as error:
            raise HTTPException(404, str(error)) from error
        plan = await asyncio.to_thread(load_plan, path)
        return {"plan": plan, "path": str(path), "summary": _published_summary(plan, path),
                "readiness": await asyncio.to_thread(_readiness, service, plan)}

    @app.post("/api/studio/uploads")
    async def studio_upload(request: Request):
        await asyncio.to_thread(_actor, request)
        filename = Path(unquote(request.headers.get("x-filename", "upload.bin"))).name
        filename = _SAFE_NAME.sub("_", filename).strip() or "upload.bin"
        folder = _uploads_root(service) / uuid.uuid4().hex[:12]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / filename
        digest = hashlib.sha256()
        total = 0
        with target.open("wb") as handle:
            async for chunk in request.stream():
                total += len(chunk)
                if total > UPLOAD_LIMIT:
                    handle.close()
                    target.unlink(missing_ok=True)
                    raise HTTPException(413, "本地资源文件超过 1 GiB 上限。")
                digest.update(chunk)
                handle.write(chunk)
        if total == 0:
            target.unlink(missing_ok=True)
            raise HTTPException(422, "上传内容为空。")
        return {"path": str(target), "name": filename, "size": total,
                "sha256": digest.hexdigest(), "url": None}

    # -- capsules (shared CapsuleService, no second implementation) --------
    def _capsule_service():
        from operon.capsule.service import CapsuleService
        return CapsuleService(Path(service.directory) / "capsules")

    def _capsule_error(error: Exception):
        from operon.capsule.errors import CAPSULE_NOT_FOUND, CapsuleError
        if isinstance(error, CapsuleError):
            status = 404 if error.code == CAPSULE_NOT_FOUND else 422
            raise HTTPException(status, error.message) from error
        raise error

    @app.get("/api/studio/capsules")
    async def studio_capsules():
        return {"capsules": await asyncio.to_thread(_capsule_service().list)}

    @app.get("/api/studio/capsules/{capsule_id}")
    async def studio_capsule_show(capsule_id: str):
        try:
            return await asyncio.to_thread(_capsule_service().inspect, capsule_id)
        except Exception as error:  # noqa: BLE001 - mapped to a stable HTTP code
            _capsule_error(error)

    @app.get("/api/studio/capsules/{capsule_id}/asset-plan")
    async def studio_capsule_asset_plan(capsule_id: str):
        try:
            service_value = _capsule_service()
            summary = await asyncio.to_thread(service_value.inspect, capsule_id)
            plan = await asyncio.to_thread(service_value.asset_plan, capsule_id)
        except Exception as error:  # noqa: BLE001 - mapped to a stable HTTP code
            _capsule_error(error)
        return {"capsule_id": capsule_id, "asset_plan": plan, "checks": summary.get("checks") or [],
                "bindings": summary.get("bindings") or [], "manifest": summary.get("manifest") or {}}

    @app.post("/api/studio/capsules/{capsule_id}/accept")
    async def studio_capsule_accept(request: Request, capsule_id: str, payload: dict):
        actor = await asyncio.to_thread(_actor, request)
        try:
            return await asyncio.to_thread(_capsule_service().accept, capsule_id,
                                           accepted_by=actor, note=payload.get("note"))
        except Exception as error:  # noqa: BLE001
            _capsule_error(error)

    @app.post("/api/studio/capsules/{capsule_id}/reject")
    async def studio_capsule_reject(request: Request, capsule_id: str, payload: dict):
        actor = await asyncio.to_thread(_actor, request)
        try:
            return await asyncio.to_thread(_capsule_service().reject, capsule_id,
                                           rejected_by=actor, reason=str(payload.get("reason") or ""))
        except Exception as error:  # noqa: BLE001
            _capsule_error(error)

    @app.get("/api/studio/capsules/{capsule_id}/export")
    async def studio_capsule_export(capsule_id: str):
        try:
            result = await asyncio.to_thread(_capsule_service().export, capsule_id)
        except Exception as error:  # noqa: BLE001
            _capsule_error(error)
        return FileResponse(result["archive"], filename=f"{capsule_id}.zip",
                            media_type="application/zip")

    @app.post("/api/studio/capsules/compose")
    async def studio_capsule_compose(request: Request, payload: dict):
        """Freeze the current canvas graph (+ parameters + asset plan) into a capsule.

        The shared CapsuleService only accepts a source directory; this adapter writes
        the documents into a managed staging directory and lets the service do identity,
        staging and publication. No second capsule engine.
        """
        actor = await asyncio.to_thread(_actor, request)
        graph = payload.get("graph")
        if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
            raise HTTPException(422, "需要当前图（graph.nodes）才能封装胶囊。")
        if not graph["nodes"]:
            raise HTTPException(422, "当前图还没有节点，无法封装胶囊。")
        parameters = payload.get("parameters") or {}
        if not isinstance(parameters, dict):
            raise HTTPException(422, "参数集必须是 JSON 对象。")
        asset_plan = payload.get("asset_plan")
        if asset_plan is not None and not isinstance(asset_plan, dict):
            raise HTTPException(422, "资产计划必须是 JSON 对象。")
        folder = _uploads_root(service) / ("capsule-" + uuid.uuid4().hex[:12])
        folder.mkdir(parents=True, exist_ok=True)
        document = graph if graph.get("format") == "operon.graph/1" else {
            "format": "operon.graph/1", "graph": graph,
        }
        (folder / "graph.json").write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / "parameters.json").write_text(json.dumps(parameters, ensure_ascii=False, indent=2), encoding="utf-8")
        if asset_plan is not None:
            (folder / "asset-plan.json").write_text(json.dumps(asset_plan, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            result = await asyncio.to_thread(_capsule_service().build, folder,
                                             created_by=actor, trust="built-local")
        except Exception as error:  # noqa: BLE001 - mapped to a stable HTTP code
            _capsule_error(error)
        return {**result, "source": str(folder)}

    @app.post("/api/studio/capsules/{capsule_id}/run")
    async def studio_capsule_run(request: Request, capsule_id: str, payload: dict):
        actor = await asyncio.to_thread(_actor, request)
        try:
            return await asyncio.to_thread(_capsule_service().run, capsule_id,
                                           mode="local", execute=bool(payload.get("execute")),
                                           requested_by=actor)
        except Exception as error:  # noqa: BLE001
            _capsule_error(error)

    @app.post("/api/studio/capsules/import")
    async def studio_capsule_import(request: Request):
        await asyncio.to_thread(_actor, request)
        data = await request.body()
        if not data:
            raise HTTPException(422, "胶囊归档为空。")
        try:
            return await asyncio.to_thread(_capsule_service().import_archive, data,
                                           created_by="studio")
        except Exception as error:  # noqa: BLE001
            _capsule_error(error)

    @app.post("/api/studio/capsules/build")
    async def studio_capsule_build(request: Request, payload: dict):
        actor = await asyncio.to_thread(_actor, request)
        source = Path(str(payload.get("source") or "")).expanduser()
        if not source.is_dir():
            raise HTTPException(422, "请选择包含 graph.json 的胶囊源码目录。")
        try:
            return await asyncio.to_thread(_capsule_service().build, source,
                                           created_by=actor)
        except Exception as error:  # noqa: BLE001
            _capsule_error(error)

    # -- library build jobs (cancel queued, resume failed/cancelled) --------
    def _library_jobs(request: Request) -> dict:
        jobs = getattr(request.app.state, "studio_library_jobs", None)
        if jobs is None:
            jobs = {}
            request.app.state.studio_library_jobs = jobs
        return jobs

    def _library_job_view(job: dict) -> dict:
        return {key: value for key, value in job.items() if key != "payload"}

    async def _library_job_worker(app, job_id: str, payload: dict) -> None:
        from operon.library_wheel import LibraryWheelError, build_library_wheel
        job = _library_jobs_for(app)[job_id]
        if job["status"] == "cancelled":
            return
        job["status"] = "running"
        job["started_at"] = _now()
        output = Path(payload["output"]).expanduser()
        try:
            output.mkdir(parents=True, exist_ok=True)
            result = await asyncio.to_thread(
                build_library_wheel, Path(payload["path"]).expanduser(), output,
                name=payload["name"], version=payload["version"],
                operator=payload.get("operator"), created_by=payload.get("created_by") or "studio",
            )
        except LibraryWheelError as error:
            job.update(status="failed", error=str(error), finished_at=_now())
        except Exception as error:  # noqa: BLE001 - surfaced in the job record
            job.update(status="failed", error=str(error), finished_at=_now())
        else:
            wheel_path = result.get("path") or result.get("wheel") or output
            job.update(status="complete", output=str(wheel_path),
                       wheel=result.get("path") or result.get("wheel"),
                       sha256=result.get("sha256"), size=result.get("size"),
                       files=result.get("files"), scope=result.get("scope"),
                       operators=result.get("operators"), readers=result.get("readers"),
                       finished_at=_now())

    def _library_jobs_for(app) -> dict:
        jobs = getattr(app.state, "studio_library_jobs", None)
        if jobs is None:
            jobs = {}
            app.state.studio_library_jobs = jobs
        return jobs

    def _schedule_library_job(app, job: dict, payload: dict) -> None:
        job["status"] = "queued"
        job["cancelable"] = True
        asyncio.create_task(_library_job_worker(app, job["id"], payload))

    @app.get("/api/studio/library")
    async def studio_library_state():
        state = service.plugins.state()
        return {"library": state.get("library"), "library_release": state.get("library_release"),
                "packages": state.get("packages") or [], "wheels": state.get("wheel")}

    @app.post("/api/studio/library/build")
    async def studio_library_build_job(request: Request, payload: dict):
        actor = await asyncio.to_thread(_actor, request)
        root = Path(str(payload.get("source") or payload.get("path") or "")).expanduser()
        if not root.is_dir():
            raise HTTPException(422, "请选择本地库目录或单算子目录。")
        name = str(payload.get("name") or "").strip()
        version = str(payload.get("version") or "").strip()
        if not name or not version:
            raise HTTPException(422, "打包需要库名称与版本。")
        output = str(Path(str(payload.get("output") or "")).expanduser()) if payload.get("output") else str(Path(service.directory) / "studio-wheels")
        job_id = uuid.uuid4().hex[:12]
        job = {"id": job_id, "status": "queued", "name": name, "version": version,
               "source": str(root), "output": output, "error": None, "wheel": None,
               "started_at": None, "finished_at": None, "cancelable": True}
        _library_jobs(request)[job_id] = job
        _schedule_library_job(request.app, job, {"path": str(root), "output": output,
                                                 "name": name, "version": version,
                                                 "operator": payload.get("operator"),
                                                 "created_by": actor})
        return {"job": _library_job_view(job)}

    @app.get("/api/studio/library/jobs")
    async def studio_library_jobs(request: Request):
        jobs = _library_jobs(request)
        return {"jobs": [_library_job_view(job) for job in
                         sorted(jobs.values(), key=lambda item: item.get("started_at") or "", reverse=True)]}

    @app.get("/api/studio/library/jobs/{job_id}")
    async def studio_library_job(request: Request, job_id: str):
        job = _library_jobs(request).get(job_id)
        if job is None:
            raise HTTPException(404, "打包作业不存在。")
        return {"job": _library_job_view(job)}

    @app.post("/api/studio/library/jobs/{job_id}/cancel")
    async def studio_library_job_cancel(request: Request, job_id: str):
        await asyncio.to_thread(_actor, request)
        job = _library_jobs(request).get(job_id)
        if job is None:
            raise HTTPException(404, "打包作业不存在。")
        if job["status"] == "queued":
            job.update(status="cancelled", finished_at=_now(), cancelable=False)
            return {"job": _library_job_view(job)}
        raise HTTPException(409, "构建已经开始，无法中断；完成后可重新打包。")

    @app.post("/api/studio/library/jobs/{job_id}/resume")
    async def studio_library_job_resume(request: Request, job_id: str, payload: dict | None = None):
        actor = await asyncio.to_thread(_actor, request)
        job = _library_jobs(request).get(job_id)
        if job is None:
            raise HTTPException(404, "打包作业不存在。")
        if job["status"] not in ("failed", "cancelled"):
            raise HTTPException(409, "只有失败或已取消的作业可以恢复。")
        job.update(status="queued", error=None, finished_at=None, cancelable=True)
        _schedule_library_job(request.app, job, {"path": job["source"], "output": job["output"],
                                                 "name": job["name"], "version": job["version"],
                                                 "created_by": actor})
        return {"job": _library_job_view(job)}

    @app.post("/api/studio/library/sync")
    async def studio_library_sync(request: Request, payload: dict | None = None):
        await asyncio.to_thread(_actor, request)
        state = service.plugins.state()
        return {"synced": len(state.get("packages") or []), "packages": state.get("packages") or [],
                "remote": False, "message": "已刷新本地算子库索引；远端池同步接口待接入。"}

        # -- object navigation read models -------------------------------------
    @app.get("/api/studio/identity")
    async def studio_identity(request: Request):
        actor = await asyncio.to_thread(_actor_or_none, request)
        return {"actor": actor, "authenticated": actor is not None,
                "role": "owner" if actor else "anonymous",
                "capabilities": {"write": actor is not None, "publish": actor is not None,
                                 "accept_capsule": actor is not None}}

    @app.get("/api/studio/objects")
    async def studio_objects(request: Request):
        """One cheap read model for the object navigator.

        No hashing and no network here; detail pages re-read the authoritative
        endpoint for their object.
        """
        from operon.capsule.service import CapsuleService
        from operon.tree_registry import TreeRegistry, TreeRegistryError

        actor = await asyncio.to_thread(_actor_or_none, request)
        drafts = [_summary(_read_draft(path)) for path in sorted(_drafts_root(service).glob("*.json"))]
        published = [_published_summary(plan, path) for plan, path in _published_plans(service)]
        try:
            capsules = await asyncio.to_thread(_capsule_service().list)
        except Exception:  # noqa: BLE001 - capsule store may be absent
            capsules = []
        try:
            libraries = service.plugins.state()
        except Exception:  # noqa: BLE001
            libraries = {}
        packages = libraries.get("packages") or []
        try:
            tree_state = TreeRegistry(_plugins_root(service)).trees()
        except TreeRegistryError:
            tree_state = []
        return {
            "actor": actor,
            "plans": {"drafts": drafts, "published": published},
            "capsules": capsules,
            "libraries": packages,
            "library_release": libraries.get("library_release"),
            "trees": tree_state,
            "counts": {
                "plans": len(drafts) + len(published),
                "capsules": len(capsules),
                "libraries": len(packages),
                "trees": len(tree_state),
            },
        }

    @app.get("/api/studio/store")
    async def studio_store():
        store = AssetStore(AssetStore.default_root(service.root))
        index = await asyncio.to_thread(store.load_index)
        entries = index.get("entries") or {}
        items = []
        for key, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            items.append({"key": key, "path": entry.get("path"), "kind": entry.get("kind"),
                          "size": entry.get("size"), "last_used_at": entry.get("last_used_at"),
                          "references": entry.get("references")})
        items.sort(key=lambda item: str(item.get("last_used_at") or ""), reverse=True)
        return {"root": str(store.root), "entries": items, "count": len(items)}

    def _tree_root(fingerprint: str) -> tuple[Path, dict]:
        from operon.tree_registry import TreeRegistry, TreeRegistryError
        registry = TreeRegistry(_plugins_root(service))
        try:
            record = registry.tree(fingerprint)
        except TreeRegistryError as error:
            raise HTTPException(404, "没有这个树。") from error
        root = Path(record["path"]).resolve()
        if not root.is_dir():
            raise HTTPException(404, "树目录已不存在。")
        return root, record

    def _safe_tree_path(root: Path, relative: str) -> Path:
        candidate = (root / relative).resolve() if relative else root
        if candidate != root and root not in candidate.parents:
            raise HTTPException(422, "路径不在树的根目录内。")
        return candidate

    @app.get("/api/studio/trees/{fingerprint}/files")
    async def studio_tree_files(fingerprint: str, path: str = ""):
        root, record = await asyncio.to_thread(_tree_root, fingerprint)
        target = _safe_tree_path(root, path)
        if not target.exists():
            raise HTTPException(404, "目录不存在。")
        if not target.is_dir():
            raise HTTPException(422, "不是目录。")
        entries = []
        for child in sorted(target.iterdir(), key=lambda item: (item.is_dir(), item.name.lower())):
            if child.name.startswith("."):
                continue
            entries.append({"name": child.name, "path": str(child.relative_to(root)),
                            "kind": "dir" if child.is_dir() else "file",
                            "size": child.stat().st_size if child.is_file() else None})
            if len(entries) >= 500:
                break
        return {"fingerprint": fingerprint, "tree": record, "path": path, "entries": entries}

    @app.get("/api/studio/trees/{fingerprint}/file")
    async def studio_tree_file(fingerprint: str, path: str = ""):
        root, record = await asyncio.to_thread(_tree_root, fingerprint)
        target = _safe_tree_path(root, path)
        if not target.is_file():
            raise HTTPException(404, "文件不存在。")
        if target.stat().st_size > 2 * 1024 * 1024:
            raise HTTPException(413, "文件超过 2 MiB，暂不预览。")
        try:
            text = await asyncio.to_thread(target.read_text, encoding="utf-8")
        except UnicodeDecodeError as error:
            raise HTTPException(422, "二进制文件不能文本预览。") from error
        return {"fingerprint": fingerprint, "tree": record, "path": path,
                "text": text, "size": target.stat().st_size}

    def _remote_runtime(request: Request):
        runtime = getattr(request.app.state, "remote_runtime", None)
        if runtime is None:
            raise HTTPException(503, "远端运行时尚未启动。")
        return runtime

    @app.get("/api/studio/remote/jobs")
    async def studio_remote_jobs(request: Request):
        # Read-only ledger view: no peer call, so a dead network still answers.
        _actor(request, "context")
        runtime = _remote_runtime(request)
        return await asyncio.to_thread(runtime.state)

    @app.get("/api/studio/remote/{name}/inventory")
    async def studio_remote_inventory(name: str, request: Request):
        _actor(request, "context")
        runtime = _remote_runtime(request)
        try:
            return await asyncio.to_thread(runtime.inventory, name)
        except Exception as error:  # noqa: BLE001 - mapped to a stable HTTP code
            from operon.remote_ops import RemoteOpsError

            if isinstance(error, RemoteOpsError):
                raise HTTPException(502, error.to_dict()) from error
            raise

    @app.get("/api/studio/diagnostics")
    async def studio_diagnostics():
        from operon import __version__
        assets = AssetStore(AssetStore.default_root(service.root))
        return {
            "version": __version__,
            "root": str(service.root),
            "plugins": str(service.plugins.directory),
            "capsules": str(Path(service.directory) / "capsules"),
            "assets": str(assets.root),
            "asset_index": str(assets.index_file),
            "asset_index_exists": assets.index_file.is_file(),
            "drafts": len(list(_drafts_root(service).glob("*.json"))),
            "published": len(list(_published_plans(service))),
        }

    return app
