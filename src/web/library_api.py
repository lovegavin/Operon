"""Install immutable 5.0.0 library and route-collection archives locally."""
import asyncio
from pathlib import Path
import shutil
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

BAD_NAME = '\\/:*?"<>|'


def mount_library(app, service):
    async def receive(request: Request, label: str):
        """Return (archive path, temporary directory, name, version)."""
        content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        key = uuid.uuid4().hex
        name = None
        version = None
        if content_type == "multipart/form-data":
            form = await request.form()
            raw_name = form.get("name")
            if isinstance(raw_name, str) and raw_name.strip():
                name = raw_name.strip()
            raw_version = form.get("version")
            if isinstance(raw_version, str) and raw_version.strip():
                version = raw_version.strip()
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                raise HTTPException(422, f"请选择要导入的{label} ZIP 文件。")
            filename = Path(upload.filename or "").name
            if (not filename or filename != (upload.filename or "")
                    or any(c in filename for c in BAD_NAME)
                    or not filename.lower().endswith(".zip")):
                raise HTTPException(422, f"请选择有效的{label} ZIP 文件。")
            temporary = service.plugins.directory / "incoming" / key
            try:
                temporary.mkdir(parents=True)
                target = temporary / filename
                size = 0
                with target.open("wb") as output:
                    while True:
                        chunk = await upload.read(1024 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if service.settings.max_upload is not None and size > service.settings.max_upload:
                            raise HTTPException(413, "文件超过已配置的上传上限。")
                        output.write(chunk)
                if not size:
                    raise HTTPException(422, "文件为空。")
                return target, temporary, name, version
            except BaseException:
                shutil.rmtree(temporary, ignore_errors=True)
                raise
        if content_type == "application/json":
            try:
                payload = await request.json()
            except ValueError as exc:
                raise HTTPException(422, "请求不是有效的 JSON。") from exc
            raw = payload.get("path") if isinstance(payload, dict) else None
            if not isinstance(raw, str) or not raw.strip():
                raise HTTPException(422, "请提供 ZIP 文件路径。")
            source = Path(raw).expanduser()
            if not source.is_file():
                raise HTTPException(404, f"文件不存在：{source}")
            raw_name = payload.get("name")
            if isinstance(raw_name, str) and raw_name.strip():
                name = raw_name.strip()
            raw_version = payload.get("version")
            if isinstance(raw_version, str) and raw_version.strip():
                version = raw_version.strip()
            return source, None, name, version
        raise HTTPException(
            415, '请使用 multipart/form-data 上传文件，或发送 {"path": "..."} 的 JSON 请求。'
        )

    @app.get("/api/libraries")
    async def list_libraries_route():
        from operon.library_install import libraries_view
        return await asyncio.to_thread(libraries_view, service.plugins)

    @app.post("/api/libraries/install")
    async def install_library_route(request: Request):
        return JSONResponse(status_code=410, content={"error": {
            "code": "library_zip_removed",
            "message": "整库 ZIP 包已移除；请使用 provider wheel（.whl）。"}})
        from operon.library_install import LegacyLibrary, LibraryConflict, install_library
        path, temporary, name, version = await receive(request, "算子库")
        try:
            try:
                result = await asyncio.to_thread(
                    install_library, service.plugins, path, name=name, version=version
                )
            except LegacyLibrary as exc:
                raise HTTPException(400, str(exc)) from exc
            except LibraryConflict as exc:
                return JSONResponse(status_code=409, content={"error": {
                    "code": "library_conflict",
                    "message": str(exc),
                    "conflicts": exc.conflicts,
                }})
            except (OSError, ValueError) as exc:
                raise HTTPException(400, str(exc)) from exc
            await asyncio.to_thread(service.refresh_catalog)
            return result
        finally:
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)

    @app.delete("/api/libraries/{name}")
    async def remove_library_route(name: str):
        from operon.library_install import uninstall_library
        try:
            result = await asyncio.to_thread(uninstall_library, service.plugins, name)
        except ValueError as exc:
            return JSONResponse(status_code=404, content={"error": {
                "code": "library_missing",
                "message": str(exc),
            }})
        await asyncio.to_thread(service.refresh_catalog)
        return result

    @app.get("/api/route-collections")
    async def list_route_collections_route():
        from operon.library_install import route_collections
        return await asyncio.to_thread(route_collections, service)

    @app.delete("/api/route-collections/{slug}")
    async def remove_route_collection_route(slug: str):
        from operon.library_install import uninstall_routes_collection
        try:
            result = await asyncio.to_thread(uninstall_routes_collection, service, slug)
        except ValueError as exc:
            return JSONResponse(status_code=404, content={"error": {
                "code": "collection_missing",
                "message": str(exc),
            }})
        await asyncio.to_thread(service.refresh_catalog)
        return result

    # -- operator catalogue -------------------------------------------------
    # The catalogue is a discovery aid on top of the release assets: the index
    # itself carries no executable content, and installing an entry reuses the
    # exact validated path of an uploaded archive.
    def _catalogue_error(exc, status, code):
        detail = getattr(exc, 'detail', None)
        message = str(exc)
        content = {'error': {'code': code, 'message': message}}
        content['detail'] = message
        if detail:
            content['error']['detail'] = detail
        return JSONResponse(status_code=status, content=content)

    async def _catalogue(offline=False, refresh=False):
        from operon import library_catalog
        return await asyncio.to_thread(
            library_catalog.fetch_index, workspace=service.root,
            offline=offline, refresh=refresh,
        )

    @app.get("/api/library/catalog")
    async def library_catalogue_route(q: str = "", tag: str = "", category: str = "",
                                      limit: int = 25, compatible: bool = False,
                                      offline: bool = False, refresh: bool = False):
        from operon import library_catalog
        try:
            index = await _catalogue(offline=offline, refresh=refresh)
        except library_catalog.CatalogDisabled as exc:
            return _catalogue_error(exc, 409, "catalog_disabled")
        except library_catalog.CatalogOffline as exc:
            return _catalogue_error(exc, 503, "catalog_offline")
        except (library_catalog.CatalogError, OSError, ValueError) as exc:
            return _catalogue_error(exc, 502, "catalog_error")
        installed = {}
        try:
            from operon.library_install import libraries_view
            view = await asyncio.to_thread(libraries_view, service.plugins)
            installed = {str(entry.get("name")): str(entry.get("version") or "")
                         for entry in view.get("libraries", []) if entry.get("name")}
        except Exception:
            installed = {}
        result = library_catalog.search(
            index, query=q, tag=tag, category=category, limit=limit,
            compatible_only=compatible, installed=installed,
        )
        return dict(result, source=index.get("source", "network"),
                    stale=bool(index.get("stale")), release_tag=index.get("release_tag"))

    @app.post("/api/library/catalog/install")
    async def library_catalogue_install_route(request: Request):
        from operon import library_catalog
        from operon.library_install import install_library
        payload = {}
        if request.headers.get("content-length") not in (None, "", "0"):
            try:
                payload = await request.json()
            except ValueError as exc:
                raise HTTPException(400, "请求不是有效的 JSON。") from exc
        name = str((payload or {}).get("name") or "").strip()
        version = str((payload or {}).get("version") or "").strip() or None
        if not name:
            raise HTTPException(422, "请提供要安装的算子库名称。")
        try:
            index = await _catalogue()
        except library_catalog.CatalogDisabled as exc:
            return _catalogue_error(exc, 409, "catalog_disabled")
        except library_catalog.CatalogOffline as exc:
            return _catalogue_error(exc, 503, "catalog_offline")
        except (library_catalog.CatalogError, OSError, ValueError) as exc:
            return _catalogue_error(exc, 502, "catalog_error")

        def installer(path):
            return install_library(service.plugins, path)

        try:
            receipt = await asyncio.to_thread(
                library_catalog.install, index, name, installer=installer,
                workspace=service.root, version=version,
            )
        except library_catalog.CatalogNotFound as exc:
            return _catalogue_error(exc, 404, "catalog_unknown")
        except library_catalog.CatalogError as exc:
            return _catalogue_error(exc, 409, "catalog_install_refused")
        except (OSError, ValueError) as exc:
            return _catalogue_error(exc, 400, "library_rejected")
        await asyncio.to_thread(service.refresh_catalog)
        return receipt

    @app.get("/api/library/catalog/{name}")
    async def library_catalogue_entry_route(name: str, offline: bool = False,
                                            refresh: bool = False):
        from operon import library_catalog
        try:
            index = await _catalogue(offline=offline, refresh=refresh)
        except library_catalog.CatalogDisabled as exc:
            return _catalogue_error(exc, 409, "catalog_disabled")
        except library_catalog.CatalogOffline as exc:
            return _catalogue_error(exc, 503, "catalog_offline")
        except (library_catalog.CatalogError, OSError, ValueError) as exc:
            return _catalogue_error(exc, 502, "catalog_error")
        try:
            return library_catalog.describe(index, name)
        except library_catalog.CatalogNotFound as exc:
            return _catalogue_error(exc, 404, "catalog_unknown")

    @app.post("/api/routes/import-collection")
    async def import_collection_route(request: Request):
        from operon.library_install import RoutePinMismatch, install_routes_collection
        path, temporary, _name, _version = await receive(request, "路线包")
        try:
            try:
                return await asyncio.to_thread(install_routes_collection, service, path)
            except (KeyError, OSError, RoutePinMismatch, ValueError) as exc:
                raise HTTPException(400, str(exc)) from exc
        finally:
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)
