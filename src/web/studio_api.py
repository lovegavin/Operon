"""Historical Studio views. Asset extraction follows docs/protocol/asset-plan.md."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from operonsi.assets.plan import ASSET_PLAN_DIR, AssetError, load_any_plan, prepare_store_plan, require_current_plan
from operonsi.assets.store import AssetStore
from operonsi.authorization import is_admin
from operonsi.capsule.cli import history as capsule_history
from operonsi.capsule.errors import CapsuleError

UPLOAD_LIMIT = 1024 * 1024 * 1024
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _plugins_root(service) -> Path:
    return Path(service.plugins.directory)


def _drafts_root(service) -> Path:
    return Path(service.directory) / "asset-plan-drafts"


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
    if not isinstance(value, dict) or value.get("schema") != "operonsi.asset-plan-draft/1":
        raise HTTPException(500, "草稿格式不受支持。")
    return value


def _readiness(service, plan: dict) -> dict:
    try:
        require_current_plan(plan)
    except AssetError:
        return {"historical": True}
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
        "historical": True,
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
            yield load_any_plan(path), path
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


def _detail(draft: dict, actor: str | None) -> dict:
    return {
        "draft": draft,
        "plan": draft.get("plan") or {},
        "summary": _summary(draft),
        "historical": True,
        "readiness": draft.get("readiness") or {},
        "capabilities": {"write": False, "actor": actor},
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
            "capabilities": {"write": False},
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
                "capabilities": {"write": False},
                "actor": await asyncio.to_thread(_actor_or_none, request)}

    @app.post("/api/studio/plans", include_in_schema=False)
    @app.post("/api/studio/plans/import", include_in_schema=False)
    @app.put("/api/studio/plans/{draft_id}", include_in_schema=False)
    @app.patch("/api/studio/plans/{draft_id}", include_in_schema=False)
    @app.post("/api/studio/plans/{draft_id}/validate", include_in_schema=False)
    @app.post("/api/studio/plans/{draft_id}/publish", include_in_schema=False)
    async def retired_plan_write(request: Request):
        await asyncio.to_thread(_actor, request)
        return JSONResponse({"error": {"code": "asset_plan_read_only",
                                       "message": "Historical asset plan drafts are read-only"}}, status_code=410)

    @app.get("/api/studio/plans/{draft_id}")
    async def studio_plan_show(request: Request, draft_id: str):
        actor = await asyncio.to_thread(_actor_or_none, request)
        return _detail(_read_draft(_draft_path(service, draft_id)), actor)

    @app.get("/api/studio/plans/{draft_id}/readiness")
    async def studio_plan_readiness(draft_id: str):
        draft = _read_draft(_draft_path(service, draft_id))
        return {"draft_id": draft_id, "historical": True, "readiness": draft.get("readiness") or {}}

    @app.get("/api/studio/published/{identifier:path}")
    async def studio_published_show(identifier: str):
        def lookup():
            matches = [(doc, file) for doc, file in _published_plans(service)
                       if identifier in (doc["plan_id"], file.name, file.stem, str(file))]
            if len(matches) != 1:
                raise HTTPException(404, "Published plan unavailable")
            return matches[0]

        plan, path = await asyncio.to_thread(lookup)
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

    # Historical metadata only. Current computation follows docs/protocol/capsule.md.
    def _can_read_history(request: Request) -> bool:
        # These shared records predate account ownership. The middleware gives
        # every signed-in account an internal Studio token, including agents.
        account = getattr(request.state, "account", None)
        bearer = request.headers.getlist("authorization")
        if (not is_admin(account) or account.get("status") != "active" or account.get("locked") is not False
                or "x-pool-token" in request.headers or len(bearer) != 1):
            return False
        scheme, _, value = bearer[0].partition(" ")
        return scheme.lower() == "bearer" and bool(value) and value == getattr(request.state, "session_token", None)

    def _require_history(request: Request, *, retired=False):
        if not _can_read_history(request):
            raise HTTPException(403, "History access denied")
        if not retired and (request.query_params or "transfer-encoding" in request.headers
                            or request.headers.getlist("content-length") not in ([], ["0"])):
            raise HTTPException(400, "Invalid history query")

    def _capsule_metadata(action, capsule_id=None):
        try:
            return capsule_history(Path(service.directory) / "capsules", action, capsule_id)
        except CapsuleError as exc:
            status = 422 if exc.code == "capsule_id_invalid" else 404
            raise HTTPException(status, {"code": exc.code, "message": exc.message}) from None

    @app.get("/api/studio/capsules")
    def studio_capsules(request: Request):
        _require_history(request)
        return {"capsules": _capsule_metadata("list")}

    @app.get("/api/studio/capsules/{capsule_id}")
    def studio_capsule_show(capsule_id: str, request: Request):
        _require_history(request)
        return _capsule_metadata("show", capsule_id)

    @app.get("/api/studio/capsules/{capsule_id}/asset-plan")
    def studio_capsule_asset_plan(capsule_id: str, request: Request):
        _require_history(request)
        return _capsule_metadata("asset-plan", capsule_id)

    @app.post("/api/studio/capsules/{capsule_id}/accept", include_in_schema=False)
    @app.post("/api/studio/capsules/{capsule_id}/reject", include_in_schema=False)
    @app.get("/api/studio/capsules/{capsule_id}/export", include_in_schema=False)
    @app.post("/api/studio/capsules/{capsule_id}/run", include_in_schema=False)
    @app.post("/api/studio/capsules/compose", include_in_schema=False)
    @app.post("/api/studio/capsules/import", include_in_schema=False)
    @app.post("/api/studio/capsules/build", include_in_schema=False)
    @app.get("/api/studio/remote/{name}/inventory", include_in_schema=False)
    def retired_capsule_route(request: Request):
        _require_history(request, retired=True)
        return JSONResponse({"error": {"code": "capsule_read_only",
                                       "message": "Historical capsules are read-only"}}, status_code=410)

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
        from operonsi.library_wheel import LibraryWheelError, build_library_wheel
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
        account = getattr(request.state, "account", None) or {}
        return {"actor": actor, "authenticated": actor is not None,
                "role": account.get("role", "anonymous"),
                "capabilities": {"write": actor is not None, "publish": False,
                                 "accept_capsule": False}}

    @app.get("/api/studio/objects")
    async def studio_objects(request: Request):
        """Local summaries for the object navigator."""
        from operonsi.tree_registry import TreeRegistry, TreeRegistryError

        actor = await asyncio.to_thread(_actor_or_none, request)
        drafts_dir = _drafts_root(service)
        drafts = [_summary(_read_draft(path)) for path in sorted(drafts_dir.glob("*.json"))]
        published = [_published_summary(plan, path) for plan, path in _published_plans(service)]
        capsules = []
        if _can_read_history(request):
            _require_history(request)
            try:
                capsules = await asyncio.to_thread(_capsule_metadata, "list")
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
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
        from operonsi.tree_registry import TreeRegistry, TreeRegistryError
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

    @app.get("/api/studio/remote/jobs")
    def studio_remote_jobs(request: Request):
        from .remote_capsule_api import job_history

        _require_history(request)
        return {"jobs": job_history(request.app.state.remote_job_history)}

    @app.get("/api/studio/diagnostics")
    async def studio_diagnostics(request: Request):
        from operonsi import __version__
        assets = AssetStore(AssetStore.default_root(service.root))
        return {
            "version": __version__,
            "root": str(service.root),
            "plugins": str(service.plugins.directory),
            "capsules": str(Path(service.directory) / "capsules") if _can_read_history(request) else None,
            "assets": str(assets.root),
            "asset_index": str(assets.index_file),
            "asset_index_exists": assets.index_file.is_file(),
            "drafts": len(list((Path(service.directory) / "asset-plan-drafts").glob("*.json"))),
            "published": len(list(_published_plans(service))),
        }

    return app
