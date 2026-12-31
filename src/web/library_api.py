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
                raise HTTPException(422, f"请选择要导入的{label} .whl 文件。")
            filename = Path(upload.filename or "").name
            if (not filename or filename != (upload.filename or "")
                    or any(c in filename for c in BAD_NAME)):
                raise HTTPException(422, f"请选择有效的{label}文件。")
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
                raise HTTPException(422, "请提供 .whl 文件路径。")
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
            415, '请使用 multipart/form-data 上传 .whl 文件，或发送 {"path": "..."} 的 JSON 请求。'
        )

    @app.get("/api/libraries")
    async def list_libraries_route():
        from operonsi.library_install import libraries_view
        return await asyncio.to_thread(libraries_view, service.plugins)

    package_jobs = getattr(app.state, "library_package_jobs", None)
    if package_jobs is None:
        package_jobs = {}
        app.state.library_package_jobs = package_jobs

    @app.post("/api/libraries/install")
    @app.post("/api/v1/libraries/install")
    async def install_library_route(request: Request):
        from operonsi.library_install import (
            LegacyLibrary, LibraryConflict, LibraryFormatError, install_library,
        )
        path, temporary, name, version = await receive(request, "算子库")
        try:
            try:
                result = await asyncio.to_thread(
                    install_library, service.plugins, path, name=name, version=version
                )
            except LibraryFormatError as exc:
                return JSONResponse(status_code=422, content={"error": {
                    "code": exc.code,
                    "message": str(exc),
                }})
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

    @app.post("/api/v1/libraries/package")
    async def package_library_route(request: Request):
        """Package a library root or one operator into an OperonSI wheel (v1).

        The builder is synchronous; the route still returns a job envelope so
        the UI can poll the same shape a future worker-backed implementation
        will expose.
        """
        from operonsi.library_wheel import LibraryWheelError, build_library_wheel

        try:
            payload = await request.json()
        except ValueError as exc:
            raise HTTPException(422, "请求不是有效的 JSON。") from exc
        if not isinstance(payload, dict):
            raise HTTPException(422, "请求 JSON 必须是对象。")
        raw_source = payload.get("source")
        if not isinstance(raw_source, str) or not raw_source.strip():
            raise HTTPException(422, "请提供算子库或算子源路径 source。")
        source = Path(raw_source).expanduser()
        operator = payload.get("operator")
        if operator is not None and (not isinstance(operator, str) or not operator.strip()):
            raise HTTPException(422, "operator 必须是非空字符串。")
        name = payload.get("name")
        version = payload.get("version")
        if name is not None and (not isinstance(name, str) or not name.strip()):
            raise HTTPException(422, "name 必须是非空字符串。")
        if version is not None and (not isinstance(version, str) or not version.strip()):
            raise HTTPException(422, "version 必须是非空字符串。")
        raw_output = payload.get("output_dir")
        if raw_output is not None and (not isinstance(raw_output, str) or not raw_output.strip()):
            raise HTTPException(422, "output_dir 必须是非空字符串。")
        output = Path(raw_output).expanduser() if raw_output else (
            Path(service.plugins.directory) / "packages"
        )
        job = {"id": uuid.uuid4().hex, "status": "running", "source": str(source),
               "operator": operator, "output_dir": str(output)}
        package_jobs[job["id"]] = job
        try:
            result = await asyncio.to_thread(
                build_library_wheel, source, output,
                name=(name.strip() if isinstance(name, str) else source.name),
                version=(version.strip() if isinstance(version, str) else "1.0.0"),
                operator=(operator.strip() if isinstance(operator, str) else None),
            )
        except LibraryWheelError as exc:
            job.update(status="failed", error={"code": exc.code, "message": str(exc)})
            return JSONResponse(status_code=422, content=job)
        except OSError as exc:
            job.update(status="failed", error={"code": "library_wheel_io", "message": str(exc)})
            return JSONResponse(status_code=422, content=job)
        job.update(status="succeeded", result=result,
                   wheel=result["path"], sha256=result["sha256"], size=result["size"])
        return JSONResponse(status_code=202, content=job)

    @app.get("/api/v1/libraries/package/jobs/{job_id}")
    async def package_library_job_route(job_id: str):
        job = package_jobs.get(job_id)
        if job is None:
            return JSONResponse(status_code=404, content={"error": {
                "code": "package_job_missing",
                "message": f"Unknown packaging job: {job_id}",
            }})
        return job

    @app.delete("/api/libraries/{name}")
    async def remove_library_route(name: str):
        from operonsi.library_install import uninstall_library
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
        from operonsi.library_install import route_collections
        return await asyncio.to_thread(route_collections, service)

    @app.delete("/api/route-collections/{slug}")
    async def remove_route_collection_route(slug: str):
        from operonsi.library_install import uninstall_routes_collection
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
        from operonsi import library_catalog
        return await asyncio.to_thread(
            library_catalog.fetch_index, workspace=service.root,
            offline=offline, refresh=refresh,
        )

    @app.get("/api/library/catalog")
    async def library_catalogue_route(q: str = "", tag: str = "", category: str = "",
                                      limit: int = 25, compatible: bool = False,
                                      offline: bool = False, refresh: bool = False):
        from operonsi import library_catalog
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
            from operonsi.library_install import libraries_view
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
        from operonsi import library_catalog
        from operonsi.library_install import install_library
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
        from operonsi import library_catalog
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
        from operonsi.library_install import RoutePinMismatch, install_routes_collection
        path, temporary, _name, _version = await receive(request, "路线包")
        try:
            try:
                return await asyncio.to_thread(install_routes_collection, service, path)
            except (KeyError, OSError, RoutePinMismatch, ValueError) as exc:
                raise HTTPException(400, str(exc)) from exc
        finally:
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)
