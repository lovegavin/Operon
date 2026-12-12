import asyncio
from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
from typing import Literal
import secrets
import uuid

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from operon.bytecode import io_path
import yaml

from src.core import ManifestError
from operon import __version__, build_info
from .operator_catalog import catalog_from_descriptors
from src.task.memory.config import AUTO_BUDGET_FRACTION
from .graph import GraphError, compile_graph, import_manifest, project_path, relative_manifest
from .models import Graph, ManifestImport, SaveWorkflow, RegisterRoutes, Workspace, LibraryAction
from .routes import prepare_interface
from .parameters import freeze_graph, export_bundle, import_bundle
from operon.libraries.binding import BindingError, backfill_graph, ensure_bindings_present
from .contracts import analyze_graph
from .service import JobService, Settings, read_json, safe_json
from .assets import AssetImports, accepted_extensions
from .access import AccessPolicy, admit
from operon.accounts import AccountsError
from .ui_auth import (EXEMPT_AGENT_PATHS, EXEMPT_PATHS, EXEMPT_PREFIXES, UiAuth, accounts_for,
                      bind_internal_token, login_error, token_from_request, unauthorized)


def create_app(settings=None, *, auth_required=None, accounts=None):
    root = Path(__file__).resolve().parents[2]
    if settings is None:
        from .profile import make_settings
        settings = make_settings(root)
    from operon.application import Application
    application = Application(settings)
    service = application.service
    imports = AssetImports(service)
    token = secrets.token_urlsafe(32)
    if auth_required is None:
        # In-process fixtures (Settings.testing) predate account sessions; the
        # real desktop and ``operon serve`` paths always require a session.
        auth_required = not settings.testing
    auth_required = bool(auth_required)
    if accounts is None and auth_required:
        accounts = accounts_for(settings)
    if auth_required and accounts is None:
        raise RuntimeError("UI authentication requires an account store")
    ui_auth = UiAuth(accounts) if accounts is not None else None
    policy = AccessPolicy.from_settings(settings)
    # Admission owns the one host snapshot. UI and workers use that same value.
    automatic_memory_budget = service.resources().get('capacity_bytes') or None
    remote_runtime = None
    @asynccontextmanager
    async def lifespan(app):
        bridge.publish(getattr(app.state, "instance_url", None) or settings.instance_url)
        if not settings.testing:
            from operon.runtime import remember_runtime
            remember_runtime()
            if remote_runtime is not None:
                remote_runtime.start()
        from operon import processes as managed
        tree_root, tree_fp = managed.resolve_tree_identity()
        if tree_root is not None and tree_fp:
            managed.sweep(tree_fp, root=tree_root)
        yield
        if remote_runtime is not None:
            remote_runtime.stop()
        bridge.close()
        application.shutdown()
        if tree_root is not None and tree_fp:
            managed.terminate_tree(tree_fp, root=tree_root, reason="app_shutdown")
    app = FastAPI(title="Operon Studio", version=__version__, lifespan=lifespan)
    app.state.service, app.state.token = service, token
    app.state.accounts, app.state.ui_auth = accounts, ui_auth
    app.state.auth_required = auth_required
    app.state.application = application
    from operon.bridge import Bridge
    bridge = Bridge(app, service, token)
    app.state.bridge = bridge
    from .plugin_api import mount_plugins
    mount_plugins(app, service)
    from .library_api import mount_library
    mount_library(app, service)
    from .asset_plan_api import mount_asset_plans
    mount_asset_plans(app, service)
    from .studio_api import mount_studio
    mount_studio(app, service)
    from .update_api import mount_updates
    mount_updates(app, service)
    from .resource_api import mount_resources
    mount_resources(app, service)
    from .pool_api import mount_pool
    mount_pool(app, service)
    from .pool_plan_api import mount_pool_plans
    mount_pool_plans(app, service)
    from .environment_api import mount_environments
    mount_environments(app, service)
    from .script_api import mount_scripts
    mount_scripts(app, service)
    from .preferences import mount_preferences
    mount_preferences(app, service)
    from .examples_api import mount_examples
    mount_examples(app, service)
    from .remote_api import mount_remote
    remote_events, remote_console = mount_remote(app, service)
    from .capsule_api import mount_capsules
    mount_capsules(app, application, bridge)
    from .remote_capsule_api import mount_remote_capsules
    mount_remote_capsules(app, application, bridge)
    from operon.remote.runtime import RemoteJobLedger, RemoteRuntime, ledger_path, poll_seconds
    from .capsule_api import _capsule_service as _local_capsules
    from .remote_capsule_api import _manager as _remote_manager
    remote_runtime = RemoteRuntime(
        _remote_manager(application),
        ledger=RemoteJobLedger(ledger_path(settings)),
        capsule_service=lambda: _local_capsules(application),
        interval=poll_seconds(settings),
    )
    app.state.remote_runtime = remote_runtime
    from .nodes_api import mount_nodes
    mount_nodes(app, service)
    executions = application.executions
    app.state.executions = service.executions = executions
    from .execution_api import mount_execution, ACTIVE_STATUSES
    execution_events, execution_console = mount_execution(app, service, executions)
    from operon.control_api import mount_control
    mount_control(app, application, bridge)

    def graph_catalog(graph):
        return executions.catalog(graph) if executions.applies(graph) else service.graph_catalog(graph)

    def prepare(graph):
        return executions.prepare(graph) if executions.applies(graph) else service.prepare_graph(graph)

    service.routes.catalog_for = graph_catalog

    @app.middleware("http")
    async def local_boundary(request, call_next):
        request_id = uuid.uuid4().hex[:12]
        rejection = admit(request, policy, token=token, enforce_csrf=True)
        if rejection is not None:
            return rejection.response()
        try:
            service.request_catalog_refresh()
            response = await call_next(request)
        except Exception as error:
            if isinstance(error, LookupError):
                message = str(error.args[0]) if error.args else str(error)
                response = JSONResponse({"code": "not_found", "message": message, "request_id": request_id},
                                        status_code=404)
            else:
                logging.exception("studio request failure", extra={"request_id": request_id})
                response = JSONResponse({"code": "internal_error",
                                         "message": "本地服务处理失败，请检查服务日志。",
                                         "request_id": request_id}, status_code=500)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
        return response

    @app.middleware("http")
    async def ui_session(request, call_next):
        if ui_auth is None:
            return await call_next(request)
        path = request.url.path
        if (not path.startswith("/api") or path in EXEMPT_PATHS or path in EXEMPT_AGENT_PATHS
                or path.startswith(EXEMPT_PREFIXES) or request.method == "OPTIONS"):
            return await call_next(request)
        value = token_from_request(request)
        account = ui_auth.account(value)
        if account is None:
            return unauthorized()
        request.state.account = account
        request.state.session_token = value
        bind_internal_token(request, token)
        return await call_next(request)

    @app.exception_handler(GraphError)
    async def graph_error(request, exc):
        payload = {"message": str(exc), "node_id": exc.node_id}
        code = getattr(exc, "code", None)
        details = getattr(exc, "details", None)
        if code:
            payload["code"] = code
        if details:
            payload["details"] = details
        return JSONResponse(payload, status_code=422)

    @app.exception_handler(ManifestError)
    async def manifest_error(request, exc):
        return JSONResponse({"message": str(exc)}, status_code=422)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"message": str(exc).strip("'")}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid_value(request, exc):
        return JSONResponse({"code": getattr(exc, "code", "invalid_request"), "message": str(exc),
                             "details": getattr(exc, "details", None)}, status_code=422)

    @app.post("/api/login")
    def login(payload: dict):
        if ui_auth is None:
            return JSONResponse({"error": "unavailable", "code": "authentication_disabled"},
                                status_code=503)
        username = payload.get("username") if isinstance(payload, dict) else None
        password = payload.get("password") if isinstance(payload, dict) else None
        if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
            return JSONResponse({"error": "bad_request", "code": "credentials_required"},
                                status_code=400)
        try:
            return ui_auth.login(username, password)
        except AccountsError as error:
            return login_error(error)

    @app.get("/api/session")
    def session(request: Request):
        account = getattr(request.state, "account", None)
        if account is None:
            return unauthorized()
        return {"authenticated": True, "account": account}

    @app.post("/api/logout")
    def logout(request: Request):
        value = getattr(request.state, "session_token", "")
        if ui_auth is not None and value:
            ui_auth.logout(value)
        return {"ok": True}

    @app.get("/health")
    @app.get("/ready")
    def health():
        return {"status": "ok", "studio": __version__, **build_info.info()}

    @app.get("/api/version")
    def version():
        return build_info.info()

    @app.get("/api/bootstrap")
    def bootstrap():
        import sys
        import platform
        from .preferences import load as load_preferences
        catalog = service.catalog
        agent_args = ["-m", "operon", "--workspace", str(service.root), "--data-dir", str(service.directory), "mcp", "--allow-run"]
        from operon.installation import installed_root, stable_root
        layout = installed_root(Path(service.settings.code_root or service.root))
        stable = stable_root(Path(service.settings.code_root or service.root)) if layout else None
        current = None
        if stable is not None:
            try:
                receipt = json.loads((Path(stable) / 'installation.json').read_text(encoding='utf-8'))
                current = receipt.get('current') if isinstance(receipt, dict) else None
            except (OSError, ValueError):
                current = None
        return {"token": token, "studio": build_info.info(), "catalog": catalog, "demo": service.demo,
                "current": current,
                "installation_root": str(layout) if layout else None,
                "stable_root": str(stable) if stable else None,
                "system": platform.system().lower().replace('darwin', 'macos'),
                "automatic_memory_fraction": AUTO_BUDGET_FRACTION,
                "automatic_memory_budget_bytes": automatic_memory_budget,
                "agent_config": {"command": sys.executable, "args": agent_args},
                "history": history(),
                "upload_limit_mb": settings.max_upload / 1024**2 if settings.max_upload is not None else None,
                "upload_extensions": accepted_extensions(catalog),
                "storage": settings.profile or {"workspace": str(service.root), "data_dir": str(service.directory),
                                                "registry": str(service.routes.directory / "registry.json")},
                "desktop": settings.desktop, "preferences": load_preferences(service.directory).model_dump()}

    @app.get("/api/workspace")
    def workspace():
        return service.routes.load_workspace()

    @app.post("/api/workspace")
    def save_workspace(workspace: Workspace):
        service.routes.save_workspace(workspace)
        return {"saved": True}

    @app.get("/api/workflows")
    def saved_workflows():
        return service.routes.list_saved()

    @app.post("/api/workflows/prepare")
    def prepare_workflow(graph: Graph):
        return prepare(graph).model_dump(mode="json")

    @app.post("/api/workflows/export")
    def export_workflow(graph: Graph):
        prepared = Graph.model_validate(prepare_workflow(graph))
        return Response(export_bundle(prepared), media_type="application/zip")

    @app.post('/api/workflows/export-yaml')
    def export_public_yaml(graph: Graph):
        from operon.workflow_archive import export_archive
        staging = service.directory / 'staging'
        staging.mkdir(exist_ok=True)
        return Response(export_archive(prepare(graph), staging), media_type='application/zip')

    @app.post("/api/workflows/import")
    async def import_workflow(request: Request):
        try:
            data = await request.body()
            from operon.workflow_archive import is_workflow_archive, import_archive
            if is_workflow_archive(data):
                staging = service.directory / 'staging'
                staging.mkdir(exist_ok=True)
                return import_archive(data, staging, settings.root)
            # Import keeps the bare-graph contract (callers validate the response
            # as a Graph); bindings are filled in on the nodes themselves.
            graph, _backfilled, _unresolved = backfill_graph(import_bundle(data))
            return graph.model_dump(mode="json")
        except ValueError as exc:
            raise GraphError(str(exc)) from exc

    @app.post("/api/routes/import-archive")
    async def import_route_archive(request: Request):
        from .route_archive import route_members
        try:
            members = route_members(await request.body())
        except (ValueError, KeyError) as exc:
            raise GraphError(str(exc)) from exc
        registered = {}
        failed = []
        migrations = []
        from operon.pins import strip_pins
        for name, content in members:
            try:
                graph, _backfilled, _unresolved = backfill_graph(import_bundle(content))
                # Routes resolve operators by id against the installed library;
                # the pins a bundle was built with are provenance, not a gate.
                pins = strip_pins(graph)
                if pins:
                    migrations.append({
                        'route': name,
                        'pins': pins,
                        'reason': 'Recorded route pins; operators resolve by id '
                                  'against the installed library'})
                key = application.workflows.save(graph)["id"]
                for item in service.routes.register([key]):
                    registered[item["id"]] = item
            except Exception as exc:
                failed.append({"name": name, "error": str(exc)})
        if not registered:
            detail = failed[0]["error"] if failed else "没有可导入的路线"
            raise GraphError(f"路线包中没有可导入的路线：{detail}")
        return {"routes": list(registered.values()), "failed": failed, "pin_migrations": migrations}

    @app.post("/api/workflows/save")
    def save_workflow(payload: SaveWorkflow):
        from operon.documents import CommandError
        filled, backfilled, unresolved = backfill_graph(payload.graph)
        try:
            ensure_bindings_present(filled)
            result = application.workflows.save(filled, workflow_id=payload.id, expected_version=payload.expected_version)
            return {**result, "bindings_backfilled": backfilled, "bindings_unresolved": unresolved}
        except BindingError as error:
            raise GraphError(str(error), code=error.code, details=error.details) from error
        except CommandError as error:
            if error.code == 'revision_conflict':
                # Preserve the desktop endpoint's established error contract;
                # the public versioned API uses HTTP409 with the same CAS guard.
                raise GraphError('流程已被其他页面更新，请重新打开。') from error
            raise

    @app.get("/api/workflows/{key}")
    def get_workflow(key: str):
        item = service.routes.get(key)
        graph, backfilled, unresolved = backfill_graph(item["graph"])
        item = {**item, "graph": graph.model_dump(mode="json")}
        if backfilled:
            item["bindings_backfilled"] = backfilled
        if unresolved:
            item["bindings_unresolved"] = unresolved
        return item

    @app.get("/api/routes")
    def routes():
        return service.routes.routes()

    @app.get("/api/routes/invalid")
    def invalid_routes():
        return service.routes.invalid_routes()

    @app.post("/api/routes/register")
    def register_routes(payload: RegisterRoutes):
        return service.routes.register(payload.workflow_ids)

    @app.get("/api/library/state")
    def library_state():
        return service.routes.library_state()

    @app.post("/api/library/manage")
    def manage_library(payload: LibraryAction):
        return service.routes.manage_item(payload.key, payload.action)

    def _attach_environment_owners(catalog) -> None:
        """Project the forward environment declarations onto the catalog.

        Section 14.9 keeps ownership in the library manifest: every environment
        lists the operators and readers it provides, and a descriptor never
        names an environment back.  The panel still needs ``environment`` per
        entry, so this derives it from ``environments.json`` at request time
        instead of storing a reverse declaration in every descriptor.
        """

        if not isinstance(catalog, dict):
            return
        try:
            from operon.registry import environment_owners
            owners = environment_owners(None)
        except Exception:  # noqa: BLE001 - a broken manifest must not break the list
            return
        import dataclasses

        for kind, field in (("operator", "operators"), ("reader", "readers")):
            mapping = owners.get(kind) or {}
            entries = list(catalog.get(field) or ())
            replaced = False
            for index, entry in enumerate(entries):
                identifier = (
                    entry.get("id") if isinstance(entry, dict) else getattr(entry, "id", None)
                )
                owner = mapping.get(str(identifier)) if identifier is not None else None
                if not owner:
                    continue
                if isinstance(entry, dict):
                    if not entry.get("environment"):
                        entry["environment"] = owner
                    continue
                if getattr(entry, "environment", None):
                    continue
                try:
                    setattr(entry, "environment", owner)
                except Exception:  # noqa: BLE001 - frozen descriptor: copy instead
                    try:
                        entries[index] = dataclasses.replace(entry, environment=owner)
                        replaced = True
                    except Exception:  # noqa: BLE001
                        pass
            if replaced:
                catalog[field] = entries

    @app.get("/api/operators")
    def operators(generation: str | None = None):
        # Poll the generation without transferring/rendering the full library.
        # A hot install/uninstall must be visible to the very next poll even if
        # the asynchronous boundary refresh has not run yet; refresh_catalog is
        # a cheap no-op when the catalog stamp did not change.
        service.refresh_catalog()
        catalog = service.catalog
        _attach_environment_owners(catalog)
        return None if generation and generation == catalog.get('plugin_generation') else catalog

    @app.post("/api/validate")
    def validate(graph: Graph):
        # Validation is a read/compile path for old canvases: backfill unique
        # bindings first and only reject what remains unresolvable.
        graph, _backfilled, _unresolved = backfill_graph(graph)
        return application.validate(graph, require_files=True)

    @app.post('/api/prepare-environment')
    def prepare_environment(graph: Graph):
        return application.check_environment(graph, repair=True)

    @app.post('/api/check-environment')
    def check_environment(graph: Graph):
        return application.check_environment(graph)

    @app.post("/api/contracts")
    def contracts(graph: Graph):
        return analyze_graph(graph, graph_catalog(graph), settings.root, input_roots=settings.input_roots)

    @app.post("/api/export")
    def export(graph: Graph):
        from .source_paths import remote_profile
        if executions.applies(graph):
            raise GraphError('多环境工作流请导出路线包。')
        if remote_profile(graph):
            return service.remotes.call(remote_profile(graph), 'export', {'graph': graph.model_dump(mode='json')})
        manifest, order = compile_graph(graph, service.plugins.catalog_for(graph, service.base_catalog), settings.root,
                                        input_roots=settings.input_roots)
        manifest = relative_manifest(manifest, project_path(settings.root, ".", graph.base_dir), service.plugins.catalog_for(graph, service.base_catalog))
        return {"yaml": yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), "order": order}

    @app.post("/api/import")
    def import_yaml(payload: ManifestImport):
        try:
            import_root = settings.code_root or settings.root
            raw = yaml.safe_load(payload.text)
            if isinstance(raw, dict) and raw.get('format') in ('operon.workflow', 'operon.workflow'):
                from operon.workflow_spec import parse, compile_spec, WorkflowError
                try:
                    directory = project_path(settings.root, '.', payload.base_dir)
                except GraphError as error:
                    raise WorkflowError(f'The YAML project base directory must be inside the current workspace: {settings.root}. '
                                        'Copy the complete YAML project there and select its relative directory, '
                                        'or import a complete workflow ZIP.') from error
                return compile_spec(parse(payload.text), directory)
            sources = raw.get('sources') if isinstance(raw, dict) else None
            if isinstance(sources, dict) and sources:
                from .graph import input_path
                # Existing workspace inputs take precedence over auto-location
                # in the installation's task/example directories.
                try:
                    if all(input_path(settings.root, source['path'], payload.base_dir, settings.input_roots).is_file()
                           for source in sources.values()):
                        import_root = settings.root
                except (GraphError, KeyError, TypeError):
                    pass
            return import_manifest(payload.text, payload.base_dir, service.catalog, import_root,
                                   input_roots=settings.input_roots).model_dump(mode="json")
        except yaml.YAMLError as exc:
            raise GraphError("YAML 格式有误，请检查缩进及字段。") from exc

    @app.post("/api/assets/batches")
    async def begin_upload(request: Request):
        payload = await request.json()
        return imports.create(payload.get('filenames') if isinstance(payload, dict) else None,
                              payload.get('reader') if isinstance(payload, dict) else None)

    @app.post("/api/assets/batches/{key}/complete")
    async def complete_upload(key: str, request: Request):
        payload = await request.json()
        return imports.complete(key, payload.get('base_dir', '.'))

    @app.post("/api/assets/batches/{key}/cancel")
    def cancel_upload(key: str):
        imports.cancel(key)
        return {'cancelled': True}

    @app.post("/api/assets")
    async def upload(request: Request, filename: str = "data.csv", batch: str | None = None):
        single = batch is None
        if single:
            batch = imports.create([filename])['id']
        path = imports.target(batch, filename)
        temporary = path.with_name('.' + path.name + '.part')
        total = 0
        owns_temporary = False
        try:
            with open(temporary, "xb") as file:
                owns_temporary = True
                async for block in request.stream():
                    total += len(block)
                    if settings.max_upload is not None and total > settings.max_upload:
                        raise HTTPException(413, "文件超过本地上传上限。")
                    file.write(block)
            if not total:
                raise GraphError("上传的文件为空。")
            temporary.replace(path)
            if single:
                imports.complete(batch)
        except BaseException as exc:
            if owns_temporary:
                temporary.unlink(missing_ok=True)
            if single:
                imports.cancel(batch)
            if isinstance(exc, FileExistsError):
                raise GraphError('文件正在上传，请勿重复提交。') from exc
            raise
        return {"path": str(path.relative_to(settings.root)).replace("\\", "/"), "filename": filename, "bytes": total}

    @app.get("/api/jobs")
    def history():
        parents = executions.history()
        child_ids = set()
        for parent in parents:
            for child in parent.get('children', []):
                if not isinstance(child, dict):
                    continue
                key = child.get('id') or child.get('job_id')
                if not key:
                    continue
                location = child.get('target') or {}
                profile = location.get('profile_id') if location.get('kind') == 'ssh' else None
                if profile:
                    # Older cached remote summaries omitted parent lineage and
                    # wrap their server ID when reconnecting to the editor.
                    prefix = f'ssh-{profile}-'
                    child_ids.add(key if key.startswith(prefix) else prefix + key)
                else:
                    child_ids.add(key)
        local = [job for job in service.history()
                 if not job.get('execution_parent_id') and job['id'] not in child_ids]
        return sorted(local + parents, key=lambda job: job['created_at'], reverse=True)[:60]

    @app.post("/api/jobs", status_code=202)
    def run_job(graph: Graph, allow_version_mismatch: bool = False):
        return application.jobs.launch(graph, allow_version_mismatch=allow_version_mismatch)

    @app.get("/api/jobs/{key}")
    def details(key: str, request: Request):
        try:
            return application.jobs.details(key)
        except Exception:
            pass
        # Environment installs (prepare / dependency) have their own queue and
        # job ids; mount_environments publishes that dict on the app state so the
        # desktop can poll this route for both kinds of work.
        jobs = getattr(request.app.state, 'environment_jobs', None) or {}
        job = jobs.get(key)
        if job is not None:
            keep = ('id', 'name', 'kind', 'status', 'error', 'message',
                    'progress', 'started_at', 'finished_at', 'created_at')
            return {field: job.get(field) for field in keep if field in job}
        raise HTTPException(status_code=404, detail={
            "code": "unknown_job",
            "message": f"unknown job or resource operation: {key}",
        })

    @app.post("/api/jobs/{key}/cancel")
    def cancel(key: str):
        return application.jobs.cancel(key)

    @app.get("/api/jobs/{key}/events")
    async def events(key: str, request: Request):
        if executions.owns(key):
            return await execution_events(key, request)
        if service.remotes.owns(key):
            return await remote_events(key, request)
        service.require(key)
        async def stream():
            offsets = {}
            console_signature = None
            sequence = 0
            while not await request.is_disconnected():
                # Read completion first: a terminal snapshot guarantees all logs
                # were flushed. Reading it after the files can lose their last rows.
                job = service.details(key)
                terminal = job["status"] not in ACTIVE_STATUSES and job.get("logs_complete", True)
                batch, eof = [], True
                for path in service.event_paths(key):
                    with open(io_path(path), encoding="utf-8") as file:
                        file.seek(offsets.get(path, 0))
                        for _ in range(200):
                            previous = file.tell()
                            line = file.readline()
                            if not line or (not terminal and not line.endswith("\n")):
                                offsets[path] = previous
                                break
                            offsets[path] = file.tell()
                            try:
                                batch.append(json.loads(line))
                            except json.JSONDecodeError:
                                continue
                        else:
                            eof = False
                batch.sort(key=lambda event: event.get("time", ""))
                console_signature, console = service.console_snapshot(key, job, console_signature)
                # The graph is fetched once at launch/restore, not retransmitted
                # every 400 ms for a large DAG.
                job.pop("graph", None)
                done = terminal and eof
                sequence += 1
                payload = safe_json({"job": job, "events": batch, "done": done, **(console or {})})
                yield f"id: {sequence}\nevent: update\ndata: {json.dumps(payload, ensure_ascii=False, allow_nan=False)}\n\n"
                if done:
                    break
                await asyncio.sleep(.4)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})

    def result_service(key):
        if executions.owns(key):
            return executions
        if service.remotes.owns(key):
            return service.remotes
        return service

    @app.get("/api/jobs/{key}/artifacts/{artifact_id}/preview")
    def preview(key: str, artifact_id: str):
        return result_service(key).preview(key, artifact_id)

    @app.get("/api/jobs/{key}/artifacts/{artifact_id}/download")
    def download(key: str, artifact_id: str):
        path, descriptor = result_service(key).artifact(key, artifact_id)
        suffix = ".files.json" if descriptor.get("kind") == "file" else ".npy"
        return FileResponse(io_path(path), filename=descriptor["name"] + suffix, media_type="application/octet-stream")

    @app.get("/api/jobs/{key}/artifacts/{artifact_id}/files/{role}")
    def artifact_file(key: str, artifact_id: str, role: str):
        path = result_service(key).artifact_file(key, artifact_id, role)
        return FileResponse(io_path(path), filename=path.name, media_type="application/octet-stream")

    @app.get("/api/jobs/{key}/exports/{index}")
    def step_export(key: str, index: int):
        path = result_service(key).export_file(key, index)
        if io_path(path).stat().st_size > 4 * 1024**2:
            return {"message": "步骤报告较大，请下载查看。"}
        return safe_json(read_json(path))

    @app.get("/api/jobs/{key}/exports/{index}/download")
    def export_download(key: str, index: int):
        path = result_service(key).export_file(key, index)
        return FileResponse(io_path(path), filename=path.name, media_type="application/json")

    @app.get("/api/jobs/{key}/exports/{index}/figure")
    def figure(key: str, index: int, format: Literal["png", "pdf", "svg", "jpg", "jpeg", "webp", "tif", "tiff"] | None = None, figure_id: str | None = None):
        path = result_service(key).figure_file(key, index, format=format, **({"figure_id": figure_id} if figure_id is not None else {}))
        return FileResponse(io_path(path), filename=path.name, content_disposition_type="inline")

    @app.get("/api/jobs/{key}/console")
    def console(key: str):
        if executions.owns(key):
            return execution_console(key)
        if service.remotes.owns(key):
            return remote_console(key)
        job = service.require(key)
        path = service.jobs_dir / key / "console.log"
        if not io_path(path).is_file() or io_path(path).stat().st_size == 0:
            _, snapshot = service.console_snapshot(key, job)
            return PlainTextResponse(snapshot["console"])
        return FileResponse(io_path(path), media_type="text/plain", filename="console.log")

    if settings.dist_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.dist_dir, html=True), name="studio")
    return app
