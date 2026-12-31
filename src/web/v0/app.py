"""The v0 HTTP application: one authenticated command surface.

Routes are intentionally thin: parse, authenticate, resolve the command in the
catalog, delegate to :mod:`src.web.v0.commands`, and shape the answer. No route
writes state, reads a password or re-implements a CLI behavior.
"""

from __future__ import annotations

from contextlib import asynccontextmanager, nullcontext
import asyncio
import json
import logging
import os
from datetime import datetime, timezone
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from starlette.concurrency import run_in_threadpool
from starlette.routing import get_route_path

from operonsi import command_tasks, mcp_service, root_removal, transfer_dispatch, url_operations
from operonsi.assets import saved as saved_assets
from operonsi.assets.errors import AssetError
from operonsi.receipts import HistoryAccess
from operonsi.accounts import Accounts, AccountsError
from operonsi.paths import data_dir, secrets_dir

from src.web.v0 import commands as bridge, server_files, workspace_manager
from src.web.v0 import downloads as release_downloads
from src.web.v0 import receipts as receipt_views
from src.web.v0 import status as status_views
from src.web.v0.auth import Principal, authenticate, can_execute, is_query, logout
from src.web.v0.errors import ApiError

CATALOG_SCHEMA = "catalog/1"
SESSION_SCHEMA = "session/1"
EXECUTE_SCHEMA = "execute/1"
TASKS_SCHEMA = "tasks/1"
RECEIPTS_SCHEMA = "receipts/1"
DOWNLOADS_SCHEMA = "downloads/1"
LIBRARIES_SCHEMA = "libraries/1"


def _default_root() -> Path:
    value = os.environ.get("OPERONSI_ROOT") or os.environ.get("OPERONSI_DATA_ROOT")
    if value:
        return Path(value).expanduser().resolve()
    return Path.cwd().resolve()


def _arg_document(arg: Any) -> dict[str, Any]:
    return {
        "name": str(arg.name),
        "type": str(getattr(arg, "type", "string") or "string"),
        "required": bool(getattr(arg, "required", False)),
        "flag": getattr(arg, "flag", None),
        "enum": list(arg.enum) if getattr(arg, "enum", None) else None,
        "repeatable": bool(getattr(arg, "repeatable", False)),
        "help": getattr(arg, "help", "") or "",
    }


def command_document(spec: Any, *, account=None) -> dict[str, Any]:
    query = is_query(spec)
    args = [_arg_document(arg) for arg in url_operations.external_args(spec) if arg.name != "json"]
    file_flag = getattr(spec, "file_flag", None)
    if file_flag:
        args.append(
            {
                "name": "file",
                "type": "string",
                "required": bool(getattr(spec, "file_required", False)),
                "flag": file_flag,
                "enum": None,
                "repeatable": False,
                "help": ("Reviewed wheel in @root/operator-packages/" if spec.id == "library-installer.install"
                         else "path to the JSON document this command consumes"),
            }
        )
    summary = getattr(spec, "description", "") or ""
    schema = None
    if account is not None and account.get("credential_kind"):
        from operonsi.mcp_server import command_description, input_schema

        schema = input_schema(spec, account=account)
        args = [arg for arg in args if arg["name"] in schema["properties"]]
        summary = command_description(spec, schema)
    elif spec.owner == "url":
        schema = url_operations.schema(spec, account=account)
    return {
        "id": spec.id,
        **({"input_schema": schema} if spec.owner == "url" else {}),
        "family": bridge.family_and_verb(spec)[0],
        "verb": bridge.family_and_verb(spec)[1],
        "kind": "query" if query else "invoke",
        "summary": summary,
        "args": args,
        "roles": list(getattr(spec, "roles", ()) or ()),
        "mutates": not query,
        "requires_receipt": (not query) or bool(getattr(spec, "requires_receipt", False)),
        "ticket": getattr(spec, "ticket", "none") or "none",
        "to_ui": True,
    }


def _visible(principal: Principal, spec: Any) -> bool:
    """Catalog visibility and execution use the same role policy."""
    return can_execute(principal, spec)


def _local_target(target: str) -> None:
    if target != "local":
        raise ApiError("permission_denied", "Only this root is available", status=403)


def _asset_plan_owner_name(document: dict[str, Any]) -> str | None:
    """Return the original creator recorded in a plan's provenance."""
    creator = document.get("created_by")
    if isinstance(creator, dict):
        creator = creator.get("username")
    return creator if isinstance(creator, str) and creator else None


def _studio_root(root_path: Path) -> Path:
    """Prefer the installed studio product over the copy inside the release.

    The installer records ``<root>/studio`` and that directory holds exactly
    the ``studio-1.0.0-<build>.zip`` contents. Serving the release-tree copy
    made every UI rebuild invisible until a full release zip was replaced, so
    the installed shell wins whenever it exists; a source checkout has no
    ``<root>/studio`` and falls back to the package directory.
    """
    installed = Path(root_path) / "studio"
    if (installed / "index.html").is_file():
        return installed
    return Path(__file__).parent / "studio"



def _recover_local_commands(data):
    from operonsi.mailbox_recovery import recover_mailbox
    from operonsi.deployment_recovery import recover_deployments

    recover_mailbox(data)
    recover_deployments(data)


def _run_local_queue(accounts, stopping):
    """Only the serving root dispatches background work, outside HTTP request handlers."""
    from operonsi.analysis_queue import work_once

    previous_error = None
    next_probe = time.monotonic() + 5
    while not stopping.is_set():
        try:
            if time.monotonic() >= next_probe:
                next_probe = time.monotonic() + 5
                _recover_local_commands(accounts.data_root)
            if (accounts.data_root / "analysis").is_dir() and work_once(accounts):
                previous_error = None
                continue
            previous_error = None
        except Exception as exc:
            # Do not expose exception text from a damaged plan or a private path.
            if type(exc) is not previous_error:
                logging.getLogger(__name__).warning("Local analysis queue unavailable (%s)", type(exc).__name__)
            previous_error = type(exc)
        stopping.wait(1 if previous_error else 0.5)


async def _removal_state(root):
    try:
        return await run_in_threadpool(root_removal.public_state, root)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        raise ApiError("root_removal_unavailable", "Cannot verify the removal schedule.", status=503) from None


def _drain_local_queue(accounts):
    from operonsi.analysis_queue import work_once

    while work_once(accounts):
        pass


class PrivateResponses:
    """Check admission once per request and keep private command replies out of caches."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = get_route_path(scope)
        if not path.startswith(("/api/", "/mcp", "/downloads")):
            return await self.app(scope, receive, send)

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = [(name, value) for name, value in message.get("headers", []) if name.lower() != b"cache-control"]
                message = dict(message, headers=[*headers, (b"cache-control", b"no-store")])
            await send(message)

        # The gateway also mounts the web app. Crossing the deadline after
        # admission cannot turn an in-flight call into a rejected submission.
        root = getattr(getattr(scope.get("app"), "state", None), "root", None)
        readonly = scope.get("method") == "GET" and (
            path in ("/api/status", "/api/tasks", "/api/receipts")
            or path.startswith(("/api/tasks/", "/api/receipts/"))
        )
        logout_only = scope.get("method") == "POST" and path == "/api/auth/logout"
        if not (readonly or logout_only) and root and scope.get("operonsi.admitted_root") != root:
            try:
                plan = await _removal_state(root)
                if plan and plan["due"]:
                    raise ApiError("root_removal_due", "The removal deadline has passed. This root is no longer "
                                   "accepting new work.", status=503)
            except ApiError as error:
                return await JSONResponse(error.document(), status_code=error.status)(scope, receive, private_send)
            scope["operonsi.admitted_root"] = root
        if path.startswith("/downloads"):
            return await self.app(scope, receive, send)
        if path in {"/api/workspace/upload", "/api/workspace/download", "/api/workspace/text"}:
            async with transfer_dispatch.observe(receive, body_received=scope["method"] == "GET") as monitored:
                return await self.app(scope, monitored, private_send)
        with transfer_dispatch.request_context():
            await self.app(scope, receive, private_send)


def create_app(root: Path | str | None = None, *, releases_dir: Path | str | None = None) -> FastAPI:
    """Build the authenticated application for a single serving root."""
    root_path = Path(root).expanduser().resolve() if root is not None else _default_root()
    accounts = Accounts(data_dir(root_path), secrets_dir(root_path), execution_root=root_path)

    @asynccontextmanager
    async def lifespan(_app):
        accounts.service_loop = asyncio.get_running_loop()
        controller = app.state.studio_update
        stopping = controller.queue_stop
        stopping.clear()
        if controller.queue_enabled.is_set():
            await run_in_threadpool(_recover_local_commands, accounts.data_root)

        def dispatch():
            while not stopping.is_set():
                if controller.queue_enabled.wait(.1):
                    return _run_local_queue(accounts, stopping)

        worker = threading.Thread(target=dispatch, name="operonsi-analysis")
        from operonsi.block_transfer import sweep
        sweeper = threading.Thread(target=sweep, args=(accounts.data_root, stopping), name="operonsi-transfers")
        from operonsi.mail_notifications import monitor
        mailer = threading.Thread(target=monitor, args=(accounts.data_root, stopping), name='operonsi-mail')
        mailer.start()
        sweeper.start()
        worker.start()
        try:
            yield
        finally:
            stopping.set()
            await controller.close()
            await run_in_threadpool(worker.join)
            await run_in_threadpool(sweeper.join)
            await run_in_threadpool(mailer.join)
            if controller.queue_enabled.is_set():
                try:
                    plan = await _removal_state(root_path)
                except ApiError:
                    plan = None
                if plan and plan["due"] and (accounts.data_root / "analysis").is_dir():
                    await run_in_threadpool(_drain_local_queue, accounts)

    app = FastAPI(
        lifespan=lifespan,
        title=f"OperonSI {status_views.PRODUCT_VERSION} commands",
        version=status_views.PRODUCT_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    from operonsi.studio_update import StudioUpdate

    app.add_middleware(PrivateResponses)
    app.state.root = root_path
    app.state.studio_update = StudioUpdate(root_path)
    app.state.accounts = accounts
    accounts.studio_update = app.state.studio_update
    app.state.host_started_at = datetime.now(timezone.utc).isoformat()
    task_execute_lock = threading.Lock()

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(error.document(), status_code=error.status)

    @app.exception_handler(Exception)
    async def _unexpected(_request: Request, error: Exception) -> JSONResponse:
        payload = ApiError("internal_error", "The application could not finish the request")
        return JSONResponse(payload.document(), status_code=500)

    scoped_routes = {
        ("GET", "/api/files"): "workspace.list",
        ("POST", "/api/files/inspect"): "workspace.inspect",
        ("POST", "/api/workspace/upload"): "workspace.upload",
        ("POST", "/api/workspace/files"): "workspace.change",
        ("GET", "/api/workspace/text"): "workspace.text",
        ("PUT", "/api/workspace/text"): "workspace.edit",
        ("GET", "/api/workspace/download"): "workspace.download",
        ("GET", "/api/status"): "root.status",
    }

    def _principal(request: Request) -> Principal:
        principal = authenticate(accounts, request.headers.get("authorization"))
        if principal.account.get("credential_kind") == "api":
            from operonsi.mcp_server import _scope_allows

            path = request.scope["path"]
            if (path not in ("/api/catalog", "/api/execute", "/api/tasks")
                    and not (request.method == "GET" and path.startswith("/api/tasks/"))):
                required = scoped_routes.get((request.method, path))
                if not required or not _scope_allows(principal.account["scope"], required):
                    raise ApiError("permission_denied", "This API credential does not cover the operation", status=403)
        return principal

    def _plan_access(principal: Principal):
        from operonsi.root_state import runtime_fingerprint

        return saved_assets.PlanAccess(accounts, principal.account, runtime_fingerprint(root_path, accounts.data_root) or "",
                                       root=root_path)

    async def _body(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception as error:
            raise ApiError("invalid_request", "request body must be JSON") from error
        if not isinstance(payload, dict):
            raise ApiError("invalid_request", "request body must be a JSON object")
        return payload

    # -- health -------------------------------------------------------
    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True}

    @app.get("/ready")
    async def ready(request: Request, response: Response) -> dict[str, Any]:
        result = {"ok": True, "build": status_views.build_number()}
        if app.state.studio_update.listener_pid:
            response.headers["X-OperonSI-Pid"] = str(app.state.studio_update.listener_pid)
        return result

    # -- session ------------------------------------------------------
    @app.get("/api/bootstrap")
    async def bootstrap(request: Request) -> dict[str, Any]:
        authenticated = False
        header = request.headers.get("authorization")
        if header:
            try:
                authenticate(accounts, header)
                authenticated = True
            except ApiError:
                authenticated = False
        return status_views.bootstrap_document(root_path, authenticated=authenticated)

    @app.get("/api/studio/update")
    @app.post("/api/studio/update/check")
    @app.post("/api/studio/update/import")
    @app.post("/api/studio/update/install")
    async def studio_update(request: Request) -> dict[str, Any]:
        from operonsi import updates

        principal = _principal(request)
        if not principal.is_operator:
            raise ApiError("permission_denied", "An owner or administrator is required", status=403)
        controller = app.state.studio_update
        permitted = principal.is_operator
        actor = (principal.username, principal.account["created_at"])

        def authorized():
            try:
                active = authenticate(accounts, "Bearer " + principal.token)
                return active.is_operator and actor == (active.username, active.account["created_at"])
            except ApiError:
                return False

        try:
            if request.method == "GET":
                result = controller.status(actor)
            elif request.url.path.endswith("/install"):
                result = controller.install(await _body(request), actor, authorized)
            elif request.url.path.endswith("/import"):
                if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                    raise ApiError("permission_denied", "Choose a shared root package", status=403)
                payload = await _body(request)
                _local_target(payload.get("target", "local"))
                result = await server_files.portable(root_path, principal, actor, controller, payload)
            else:
                raise ApiError("permission_denied", "Choose a package in @root/root-packages/", status=403)
        except updates.UpdateError as error:
            raise ApiError(error.code, str(error), status=409) from error
        return dict(result, in_place=permitted and result["in_place"])

    @app.post("/api/auth/login")
    async def login(request: Request) -> dict[str, Any]:
        payload = await _body(request)
        account = str(payload.get("account") or "").strip()
        password = payload.get("password")
        if not account:
            raise ApiError("invalid_argument", "'account' is required")
        if not isinstance(password, str) or not password:
            raise ApiError("invalid_argument", "'password' is required")
        try:
            channel = "https" if request.scope.get("scheme") == "https" else "http"
            session = accounts.login(account, password, source="http", channel=channel)
        except Exception as error:
            code = str(getattr(error, "code", "") or "invalid_credentials")
            raise ApiError(code, str(error)) from error
        if not isinstance(session, dict) or not session.get("token"):
            raise ApiError("invalid_credentials", "login failed")
        account_info = session.get("account")
        username = account_info.get("username") if isinstance(account_info, dict) else account_info
        return {
            "schema": SESSION_SCHEMA,
            "token": session["token"],
            "account": {
                "username": username or account,
                "role": session.get("role") or "user",
                "is_owner": bool(account_info.get("is_owner")),
                "created_at": account_info.get("created_at"),
            },
            "expires_at": session.get("expires_at"),
        }

    @app.post("/api/elevated")
    async def elevated_route(request: Request) -> dict[str, Any]:
        """Issue a one-shot ticket after re-verifying the caller's password.

        The UI uses this to open the step-up dialog required by the model for
        dangerous commands: the password is verified against the root's own
        account store, the ticket is returned once and never persisted.
        """
        principal = _principal(request)
        payload = await _body(request)
        password = payload.get("password")
        purpose = str(payload.get("purpose") or "").strip()
        target = str(payload.get("target") or "local").strip() or "local"
        if not isinstance(password, str) or not password:
            raise ApiError("invalid_argument", "'password' is required")
        if not purpose:
            raise ApiError("invalid_argument", "'purpose' is required")
        if payload.keys() - {"purpose", "target", "password"}:
            raise ApiError("invalid_argument", "Unexpected approval fields")
        _local_target(target)
        try:
            spec = bridge.find_command(root_path, purpose)
        except ApiError:
            spec = None
        if spec is None or spec.ticket != "command" or not can_execute(principal, spec):
            raise ApiError("permission_denied", "This account cannot confirm that command", status=403)
        try:
            generation = accounts.peer_generation(principal.username)
            checked = accounts.verify_password(principal.username, password)
            if (checked["created_at"] != principal.account["created_at"]
                    or not can_execute(_principal(request), spec)):
                raise ApiError("permission_denied", "The account changed during confirmation", status=403)
            issued = accounts.issue_elevated(principal.username, purpose,
                                             created_at=checked["created_at"], generation=generation)
        except AccountsError as error:
            raise ApiError(error.code, str(error)) from error
        return {
            "schema": "ticket/1",
            "ticket": issued["token"],
            "purpose": purpose,
            "target": target,
            "expires_at": issued.get("expires_at"),
        }

    @app.post("/api/auth/logout")
    async def logout_route(request: Request) -> dict[str, Any]:
        logout(accounts, request.headers.get("authorization", "").partition(" ")[2].strip() or None)
        return {"ok": True}

    # -- catalog / status --------------------------------------------
    @app.get("/api/catalog")
    async def catalog(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        items = [command_document(spec, account=principal.account)
                 for spec in bridge.iter_specs(root_path) if _visible(principal, spec)]
        if not principal.is_operator:
            for item in items:
                if item["id"] == "library-installer.list":
                    item["args"] = [arg for arg in item["args"] if arg["name"] != "official"]
                    item["summary"] = "List installed libraries."
        return {"schema": CATALOG_SCHEMA, "commands": items}

    @app.get("/api/status")
    async def status(request: Request) -> dict[str, Any]:
        # The catalog allows anonymous ``root.status``; an unauthenticated
        # caller gets the restricted projection (and the bootstrap hint).
        try:
            _principal(request)
            authenticated = True
        except ApiError:
            if request.headers.get("authorization"):
                raise
            return status_views.public_status(root_path)
        document = status_views.status_document(
            root_path, authenticated=authenticated,
            serving_pid=os.getpid(), serving_since=request.app.state.host_started_at,
        )
        if authenticated:
            from operonsi.mcp_service import read_listeners

            listeners = read_listeners(root_path)
            if listeners:
                document["listeners"] = listeners
            plan = await _removal_state(root_path)
            if plan:
                document["removal"] = {"deadline": plan["deadline"], "due": plan["due"]}
        return document

    # -- execute ------------------------------------------------------
    @app.post("/api/execute")
    async def execute(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        payload = await _body(request)
        command_id = str(payload.get("command") or "").strip()
        if not command_id:
            raise ApiError("invalid_argument", "'command' is required")
        args = payload.get("args", {})
        if not isinstance(args, dict):
            raise ApiError("invalid_argument", "'args' must be an object")
        ticket = payload.get("ticket")
        if ticket is not None and not isinstance(ticket, str):
            raise ApiError("invalid_argument", "'ticket' must be a string")
        stdin = payload.get("stdin")
        if stdin is not None and not isinstance(stdin, str):
            raise ApiError("invalid_argument", "'stdin' must be a string")
        if isinstance(stdin, str) and len(stdin) > 8192:
            raise ApiError("invalid_argument", "'stdin' is too long")
        spec = bridge.find_command(root_path, command_id)
        if command_id == "library-installer.list" and args.get("official") and not principal.is_operator:
            raise ApiError("permission_denied", "An owner or administrator is required", status=403)
        if not url_operations.allowed(principal.account, spec, args):
            raise ApiError("permission_denied", f"Account or scope cannot use {command_id}", status=403)
        _local_target(payload.get("target", "local"))
        if spec.owner == "url":
            if payload.keys() - {"command", "args", "ticket", "target"}:
                raise ApiError("invalid_argument", "Unexpected command fields")
            arguments = (root_path, accounts, principal.token, spec, args, ticket)
            if transfer_dispatch.scheduled(command_id):
                async with transfer_dispatch.observe(request.receive, body_received=True):
                    result = await transfer_dispatch.run(url_operations.execute, *arguments)
            else:
                result = await run_in_threadpool(url_operations.execute, *arguments)
            return {"schema": EXECUTE_SCHEMA, "ok": True, "result": result, "receipt_id": None,
                    "exit_code": 0, "console": {"stdout": "", "stderr": ""}}
        if payload.keys() - {"command", "args", "ticket", "target", "source_path", "stdin"}:
            raise ApiError("invalid_argument", "Unexpected command fields")
        if stdin is not None and command_id != "account.password":
            raise ApiError("invalid_argument", "Only password changes accept standard input")
        if command_id in url_operations.SOURCE_FIELDS and "source_path" not in payload:
            raise ApiError("invalid_argument", "Choose a personal workspace file using source_path")
        ticket = (ticket or "").strip() or None
        if "source_path" in payload:
            _local_target(payload.get("target", "local"))
            if stdin is not None:
                raise ApiError("invalid_argument", "Cannot combine a file and standard input")
            outcome = await run_in_threadpool(
                server_files.execute, root_path, principal, spec, args, payload["source_path"], ticket, _execute_serialized)
        else:
            outcome = await run_in_threadpool(_execute_serialized, spec, args, principal.token, ticket, stdin)
        if outcome.get("ok") and spec.id in url_operations.EXPORTS:
            def verify_delivery():
                current = _principal(request)
                if (current.username != principal.username
                        or current.account["created_at"] != principal.account["created_at"]
                        or not url_operations.allowed(current.account, spec, args)):
                    raise ApiError("permission_denied", "The export is no longer authorized", status=403)
                return current

            async with transfer_dispatch.observe(request.receive, body_received=True):
                await transfer_dispatch.run(url_operations.charge_export, root_path, principal.account,
                                            spec.id, outcome["result"], verify_delivery)
        return {"schema": EXECUTE_SCHEMA, **outcome}

    def _execute_serialized(
        spec: Any,
        args: dict[str, Any],
        token: str,
        ticket: str | None,
        stdin: str | None,
    ) -> dict[str, Any]:
        # A waiting reader must not hold up the command producing its receipt.
        lock = nullcontext() if spec.id == "receipt.wait" else task_execute_lock
        with lock:
            active = authenticate(accounts, "Bearer " + token)
            if not url_operations.allowed(active.account, spec, args):
                raise ApiError("permission_denied", "The command is no longer authorized", status=403)
            return bridge.execute(root_path, spec, args, token=token, ticket=ticket, stdin=stdin)

    # Previously persisted task records are visible only to their creating account.
    def _deployment_request(principal, request_id):
        try:
            return command_tasks.DeploymentRequest(
                principal.username, principal.account.get("created_at"), request_id)
        except ValueError:
            raise ApiError("invalid_argument", "Expected a 32-character lowercase hex request_id") from None

    @app.exception_handler(command_tasks.DeploymentConflict)
    async def _request_conflict(_request, _error):
        error = ApiError("request_conflict", "Cannot match this request to a single deployment", status=409)
        return JSONResponse(error.document(), status_code=409)

    def _task_visible(principal, access, record):
        if not access.task(record):
            return False
        if principal.account.get("credential_kind") != "api":
            return True
        return (record.get("command") == "library-installer.deploy-assets"
                and can_execute(principal, bridge.find_command(root_path, "asset.deploy")))

    @app.get("/api/tasks")
    async def task_list(request: Request, limit: int = 100, request_id: str | None = None) -> dict[str, Any]:
        principal = _principal(request)
        access = HistoryAccess(accounts, principal.account)
        if request_id is not None:
            if not can_execute(principal, bridge.find_command(root_path, "asset.deploy")):
                raise ApiError("permission_denied", "Deployment access is required", status=403)
            if len(request.query_params.getlist("request_id")) != 1:
                raise ApiError("invalid_argument", "Expected one request_id")
            submission = _deployment_request(principal, request_id)
            try:
                record = await run_in_threadpool(submission.lookup, data_dir(root_path))
            except OSError:
                raise ApiError("task_unavailable", "Could not read the request", status=503) from None
            visible = record and _task_visible(principal, access, record)
            return {"schema": TASKS_SCHEMA, "ok": True, "tasks": [record] if visible else []}
        items = command_tasks.list_tasks(
            data_dir(root_path),
            limit=max(1, min(int(limit), 500)),
            visible=lambda row: _task_visible(principal, access, row),
        )
        result: list[dict[str, Any]] = []
        for item in items:
            record = dict(item)
            result.append(record)
        return {"schema": TASKS_SCHEMA, "ok": True, "tasks": result}

    @app.get("/api/tasks/{task_id}")
    async def task_show(request: Request, task_id: str) -> dict[str, Any]:
        principal = _principal(request)
        access = HistoryAccess(accounts, principal.account)
        try:
            record = await run_in_threadpool(command_tasks.read, data_dir(root_path), task_id, strict_io=True)
        except OSError:
            raise ApiError("task_unavailable", "Could not read the task", status=503) from None
        if record is None:
            raise ApiError("task_unknown", "task not found", status=404)
        if not _task_visible(principal, access, record):
            raise ApiError("task_unknown", "task not found", status=404)
        record = dict(record)
        return {"schema": TASKS_SCHEMA, "ok": True, "task": record}

    # -- operator libraries -------------------------------------------
    @app.get("/api/libraries/release")
    async def library_release_route(request: Request) -> RedirectResponse:
        from operonsi.libraries.official import PAGE

        if not _principal(request).is_operator:
            raise ApiError("permission_denied", "An owner or administrator is required", status=403)

        return RedirectResponse(PAGE, status_code=303, headers={"Referrer-Policy": "no-referrer"})

    @app.get("/api/libraries")
    async def libraries_route(request: Request, official: bool = False) -> dict[str, Any]:
        principal = _principal(request)
        if official and not principal.is_operator:
            raise ApiError("permission_denied", "An owner or administrator is required", status=403)
        spec = bridge.find_command(root_path, "library-installer.list")
        args = {"official": True} if official else {}
        outcome = await run_in_threadpool(bridge.execute, root_path, spec, args, token=principal.token)
        return {"schema": LIBRARIES_SCHEMA, **outcome}

    @app.post("/api/libraries/uninstall")
    async def libraries_uninstall_route(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        payload = await _body(request)
        name = str(payload.get("name") or "").strip()
        version = str(payload.get("version") or "").strip()
        if not name or not version:
            raise ApiError("invalid_argument", "'name' and 'version' are required")
        ticket = payload.get("ticket")
        if ticket is not None and not isinstance(ticket, str):
            raise ApiError("invalid_argument", "'ticket' must be a string")
        spec = bridge.find_command(root_path, "library-installer.uninstall")
        if not can_execute(principal, spec):
            raise ApiError("permission_denied", "role %r may not uninstall libraries" % (principal.role,))
        outcome = bridge.execute(
            root_path,
            spec,
            {"name": name, "version": version},
            token=principal.token,
            ticket=(ticket or "").strip() or None,
        )
        return {"schema": LIBRARIES_SCHEMA, **outcome}

    workspace_manager.mount(app, root_path, accounts, _principal)

    # -- administrator-managed asset selections -----------------------
    @app.get("/api/asset-plans")
    async def asset_plan_list(request: Request, target: str = "local") -> dict[str, Any]:
        from operonsi.assets.managed import inventory

        _local_target(target)
        principal = _principal(request)
        if not principal.is_operator:
            raise ApiError("permission_denied", "Administrator required", status=403)
        try:
            listing = await run_in_threadpool(inventory, root_path, accounts, principal.account)
        except AssetError as error:
            raise ApiError(error.code, error.message, status=403) from None
        return {"schema": "asset-plans/1", "ok": True, **listing}

    @app.post("/api/asset-files/verify")
    async def verify_library_files(request: Request) -> dict[str, Any]:
        from operonsi.assets.inspection import verify_library

        principal = _principal(request)
        payload = await _body(request)
        _local_target(payload.pop("target", "local"))
        if payload.keys() != {"library", "version", "digest"}:
            raise ApiError("invalid_argument", "Choose one installed library version")
        try:
            result = await run_in_threadpool(verify_library, data_dir(root_path), **payload)
        except AssetError as error:
            raise ApiError(error.code, "Cannot verify the selected library") from None
        current = _principal(request)
        if (current.username, current.account["created_at"]) != (principal.username, principal.account["created_at"]):
            raise ApiError("permission_denied", "Account changed", status=403)
        return {"schema": "library-asset-check/1", "ok": True, **result}

    @app.post("/api/files/inspect")
    async def inspect_reader_file(request: Request) -> dict[str, Any]:
        from operonsi.analysis import AnalysisError, Workspace
        from operonsi import analysis_files, reader_files

        principal = _principal(request)
        payload = await _body(request)
        _local_target(payload.get("target", "local"))
        if "kind" in payload:
            if set(payload) - {"path", "kind", "target"}:
                raise ApiError("invalid_argument", "Select a single import type")
            return await run_in_threadpool(server_files.inspect, root_path, principal, payload["kind"], payload.get("path"))
        try:
            rules = reader_files.requested(payload.get("readers"))
            workspace = Workspace(accounts.data_root, principal.account, root=root_path)
            return await run_in_threadpool(analysis_files.inspect_file, workspace, payload.get("path"),
                                           graph_inputs=True, rules=rules)
        except AnalysisError as error:
            raise ApiError(error.code, str(error)) from None
        except (TypeError, ValueError):
            raise ApiError("invalid_argument", "Invalid reader selection") from None

    @app.get("/api/files")
    async def studio_files(request: Request, target: str = "local", path: str = "",
                           offset: int = 0, extensions: str = "", kind: str = "",
                           search: str = "", sort: str = "name", descending: bool = False, personal: bool = False) -> dict[str, Any]:
        from operonsi.analysis import AnalysisError, Workspace
        from operonsi.file_browse import list_directory

        principal = _principal(request)
        _local_target(target)
        if kind in ("library", "studio", "shared_capsule", "plan") and not principal.is_operator:
            raise ApiError("permission_denied", "An owner or administrator is required", status=403)
        try:
            workspace = Workspace(accounts.data_root, principal.account, root=root_path)
            result = await run_in_threadpool(list_directory, workspace, path, offset=offset, kind=kind,
                                             extensions=extensions.split(",") if extensions else (),
                                             search=search, sort=sort, descending=descending, personal=personal)
        except FileNotFoundError:
            raise ApiError("path_not_found", "Directory unavailable", status=404) from None
        except AnalysisError as error:
            raise ApiError(error.code, str(error)) from None
        except (OSError, ValueError, AccountsError):
            raise ApiError("permission_denied", "Cannot access the selected directory") from None
        return {"schema": "files/1", "ok": True, "os": os.name, **result}

    @app.post("/api/asset-plans/delete")
    async def asset_plan_delete(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        if not principal.is_operator:
            raise ApiError("permission_denied", "Administrator required", status=403)

        payload = await _body(request)
        target_name = str(payload.get("target") or "local").strip() or "local"
        plan_id = str(payload.get("plan_id") or "").strip()
        if not plan_id:
            raise ApiError("invalid_argument", "plan_id is required")
        _local_target(target_name)
        try:
            removed = await run_in_threadpool(
                saved_assets.delete_plan, data_dir(root_path), plan_id, _plan_access(principal))
        except AssetError as error:
            raise ApiError(error.code, error.message) from None
        except OSError as error:
            raise ApiError("asset_plan_delete_failed", "The managed plan could not be removed") from None
        return {"schema": "asset-plans/1", "ok": True, "removed": removed, "plan_id": plan_id}

    # -- receipts -----------------------------------------------------
    def _task_for_receipt(receipt_id: str) -> dict[str, Any] | None:
        return command_tasks.find_by_receipt(data_dir(root_path), receipt_id)

    @app.get("/api/receipts")
    async def receipt_list(request: Request, limit: int = 50, family: str | None = None) -> dict[str, Any]:
        principal = _principal(request)
        access = HistoryAccess(accounts, principal.account)
        from operonsi.receipts import ReceiptStore

        store = ReceiptStore(data_dir(root_path))
        # Snapshot the active tasks first. Between sealing and publishing the
        # final task the same deployment must occupy just one row.
        live_tasks = []
        if family is None:
            live_tasks = command_tasks.list_tasks(
                data_dir(root_path), limit=max(50, min(int(limit), 500)), visible=access.task,
            )
        pending = {task["task_id"]: task for task in live_tasks
                   if isinstance(task.get("task_id"), str) and task.get("request_sha256")
                   and task.get("state") in ("queued", "running") and not task.get("receipt_id")}
        items = receipt_views.list_documents(
            store,
            limit=limit,
            family=family,
            visible=access.receipt, pending=pending,
        )
        for item in items:
            task = _task_for_receipt(str(item.get("receipt_id") or ""))
            if task is not None and access.task(task):
                item["task_id"] = task.get("task_id")
        if family is None:
            sealed = {item["task_id"] for item in items if isinstance(item.get("task_id"), str)}
            for task in live_tasks:
                if not isinstance(task.get("task_id"), str) or task.get("receipt_id") or task["task_id"] in sealed:
                    continue
                row = receipt_views.summary(receipt_views.live_document(task))
                row["live"] = True
                items.append(row)
            items.sort(key=lambda item: (str(item.get("started_at") or ""), str(item.get("receipt_id") or "")), reverse=True)
            items = items[: max(1, min(int(limit), 500))]
        return {"schema": RECEIPTS_SCHEMA, "items": items}

    @app.get("/api/receipts/{receipt_id}")
    async def receipt_show(request: Request, receipt_id: str) -> dict[str, Any]:
        principal = _principal(request)
        access = HistoryAccess(accounts, principal.account)
        from operonsi.receipts import ReceiptStore

        live_task_id = receipt_views.task_id_from_live_receipt(receipt_id)
        if live_task_id is not None:
            task = command_tasks.read(data_dir(root_path), live_task_id)
            if task is None or not access.task(task):
                raise ApiError("receipt_unknown", "receipt not found", status=404)
            # A live address stamps a task, not a second ledger entry.  As
            # soon as that task names its sealed receipt, the same address
            # transitions to the immutable receipt so an open detail view
            # never stays frozen on the execution-time projection.
            sealed_id = str(task.get("receipt_id") or "")
            if sealed_id:
                sealed = receipt_views.get_document(ReceiptStore(data_dir(root_path)), sealed_id,
                                                    visible=access.receipt)
                return receipt_views.attach_task(sealed, task)
            return receipt_views.live_document(task)
        store = ReceiptStore(data_dir(root_path))
        document = receipt_views.get_document(store, receipt_id, visible=access.receipt)
        task = _task_for_receipt(receipt_id)
        if task is not None and not access.task(task):
            task = None
        return receipt_views.attach_task(document, task)

    @app.get("/api/receipts/{receipt_id}/console")
    async def receipt_console(request: Request, receipt_id: str) -> dict[str, Any]:
        principal = _principal(request)
        access = HistoryAccess(accounts, principal.account)
        from operonsi.receipts import ReceiptStore

        live_task_id = receipt_views.task_id_from_live_receipt(receipt_id)
        if live_task_id is not None:
            task = command_tasks.read(data_dir(root_path), live_task_id)
            if task is None or not access.task(task):
                raise ApiError("receipt_unknown", "receipt not found", status=404)
            sealed_id = str(task.get("receipt_id") or "")
            if not sealed_id:
                console = task.get("console") or {}
                text = ""
                if isinstance(console, dict):
                    text = str(console.get("stdout") or "") + str(console.get("stderr") or "")
                return {"schema": "console/1", "text": text, "truncated": False, "bytes": len(text.encode("utf-8"))}
            receipt_id = sealed_id
        store = ReceiptStore(data_dir(root_path))
        document = receipt_views.get_document(store, receipt_id, visible=access.receipt)
        try:
            return receipt_views.console_document(store, document, root_path)
        except ApiError as error:
            if error.status != 404:
                raise
            # A local transport-level receipt for a remote command intentionally
            # has no console file of its own: the real child console lives on
            # the submitter's durable task.  Serve that same saved text here so
            # the receipt detail never claims output was discarded.
            task = _task_for_receipt(receipt_id)
            if task is not None and access.task(task):
                console = task.get("console") or {}
                if isinstance(console, dict):
                    text = str(console.get("stdout") or "") + str(console.get("stderr") or "")
                    if text:
                        return {
                            "schema": "console/1",
                            "text": text,
                            "truncated": False,
                            "bytes": len(text.encode("utf-8")),
                        }
            raise


    @app.get("/api/preferences")
    @app.post("/api/preferences")
    async def personal_preferences(request: Request) -> dict[str, Any]:
        from operonsi import account_settings

        principal = _principal(request)
        try:
            if request.method == "GET":
                prefs = await run_in_threadpool(
                    account_settings.read_preferences, accounts.data_root, principal.account)
            else:
                prefs = await run_in_threadpool(
                    account_settings.update_preferences, accounts.data_root, principal.account, await _body(request))
        except ValueError:
            raise ApiError("invalid_argument", "Invalid account preferences") from None
        except (OSError, AccountsError):
            raise ApiError("settings_unavailable", "Account settings are unavailable", status=409) from None
        return {"ok": True, "preferences": prefs}

    @app.get("/api/mcp-service")
    async def mcp_service_route(request: Request) -> dict[str, Any]:
        _principal(request)
        available = getattr(request.app.state, "mcp_mode", "none") == "personal"
        return {"schema": mcp_service.SCHEMA, "ok": True, "path": "/mcp", "capability": {
            "mode": "personal" if available else "none", "available": available,
            "endpoint": getattr(request.app.state, "mcp_endpoint", "/mcp") if available else None,
        }}

    # -- release downloads --------------------------------------
    release_root = Path(releases_dir).expanduser().resolve() if releases_dir else None

    def _releases_dir() -> Path | None:
        if release_root is not None:
            return release_root
        value = os.environ.get("OPERONSI_RELEASES_DIR")
        return Path(value).expanduser() if value else None

    @app.get("/api/downloads")
    async def downloads() -> dict[str, Any]:
        directory = _releases_dir()
        rows = await run_in_threadpool(release_downloads.index, directory) if directory and directory.is_dir() else []
        return {"schema": DOWNLOADS_SCHEMA, "files": rows}

    @app.get("/downloads", response_class=HTMLResponse)
    async def downloads_page(request: Request, lang: str = "") -> HTMLResponse:
        rows = (await downloads())["files"]
        preferred = request.headers.get("accept-language", "").lower().strip()
        selected = lang.strip().lower().partition("-")[0]
        if selected not in ("zh", "en"):
            selected = preferred.partition(",")[0].partition(";")[0].partition("-")[0]
        zh = selected == "zh"
        page = release_downloads.page(rows, status_views.PRODUCT_VERSION, zh=zh)
        return HTMLResponse(page, headers={"Vary": "Accept-Language", "Cache-Control": "no-store"})

    @app.get("/downloads/{name}")
    async def download_file(name: str) -> Response:
        directory = _releases_dir()
        if directory is not None and Path(name).name == name:
            runtime = release_downloads.operator_runtime_asset
            if name in (release_downloads.REGION_FILE, runtime.FILENAME):
                read_asset = runtime.download if name == runtime.FILENAME else release_downloads.region_file
                content = await run_in_threadpool(read_asset, directory)
                if content is not None:
                    return Response(content, media_type="application/octet-stream", headers={
                        "Content-Disposition": f'attachment; filename="{name}"',
                        "Cache-Control": "no-store",
                    })
            elif release_downloads.package(directory / name):
                return FileResponse(directory / name, filename=name, media_type="application/octet-stream")
        raise ApiError("download_not_found", "unknown download", status=404)

    # -- v0 shell -----------------------------------------------------
    # Mounted last so every /api route above wins; html=True serves
    # index.html for '/' and the plain static files for the shell.
    studio_dir = _studio_root(root_path)
    if studio_dir.is_dir():
        from fastapi.staticfiles import StaticFiles

        class StudioFiles(StaticFiles):
            async def get_response(self, path, scope):
                response = await super().get_response(path, scope)
                response.headers["Cache-Control"] = "no-cache, must-revalidate"
                return response

        app.mount("/", StudioFiles(directory=str(studio_dir), html=True), name="studio")

    return app
