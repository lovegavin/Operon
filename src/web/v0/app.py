"""The v0 HTTP application: one authenticated command surface.

Routes are intentionally thin: parse, authenticate, resolve the command in the
catalog, delegate to :mod:`src.web.v0.commands`, and shape the answer. No route
writes state, reads a password or re-implements a CLI behavior.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
import re
import threading
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from starlette.concurrency import run_in_threadpool

from operon import command_tasks, mcp_service
from operon.accounts import COMPUTE_COMMANDS, SET_COMPUTE_LIMITS, Accounts
from operon.paths import data_dir, secrets_dir, workspaces_dir

from src.web.v0 import commands as bridge
from src.web.v0 import receipts as receipt_views
from src.web.v0 import status as status_views
from src.web.v0.auth import Principal, authenticate, can_execute, is_query, logout
from src.web.v0.errors import ApiError

CATALOG_SCHEMA = "catalog/1"
SESSION_SCHEMA = "session/1"
EXECUTE_SCHEMA = "execute/1"
TASKS_SCHEMA = "tasks/1"
RECEIPTS_SCHEMA = "receipts/1"
PLAN_SCHEMA = "plan/1"
DOWNLOADS_SCHEMA = "downloads/1"
LIBRARIES_SCHEMA = "libraries/1"
_PLAN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.json$")
_DOWNLOAD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CAPSULE_NAME = re.compile(r"^cap1_[0-9a-f]{64}$")


def _default_root() -> Path:
    value = os.environ.get("OPERON_ROOT") or os.environ.get("OPERON_DATA_ROOT")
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


def command_document(spec: Any) -> dict[str, Any]:
    query = is_query(spec)
    args = [_arg_document(arg) for arg in spec.args if arg.name != "json"]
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
                "help": "path to the JSON document this command consumes",
            }
        )
    return {
        "id": spec.id,
        "family": bridge.family_and_verb(spec)[0],
        "verb": bridge.family_and_verb(spec)[1],
        "kind": "query" if query else "invoke",
        "summary": getattr(spec, "description", "") or "",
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


def _remote_adapter(root_path: Path, actor: str = ""):
    """A remote adapter bound to one local account's saved sign-ins."""
    from operon.root_remote import RemoteAdapter

    adapter = RemoteAdapter(root_path, data_dir(root_path))
    adapter.actor = str(actor or "")
    return adapter


def _remote_target_access(root_path: Path, target: str, actor: str = "") -> dict[str, Any] | None:
    """Return the signed-in remote caller's inventory, or ``None`` if denied."""
    if not target or target == "local":
        return None
    try:
        adapter = _remote_adapter(root_path, actor)
        info = adapter.execute_named(target, "root.inventory", {}, timeout=30)
    except Exception:
        return None
    if not isinstance(info, dict) or not str(info.get("account") or "").strip():
        return None
    return info


def _remote_target_admin(root_path: Path, target: str, actor: str = "") -> bool:
    """True when the selected remote root's current session is an administrator."""
    info = _remote_target_access(root_path, target, actor)
    return bool(info and info.get("admin"))


def _has_remote_admin_target(root_path: Path, actor: str = "") -> bool:
    try:
        adapter = _remote_adapter(root_path, actor)
        names = [str(item.get("name") or "") for item in adapter.list()]
    except Exception:
        return False
    return any(name and _remote_target_admin(root_path, name, actor) for name in names)


def _can_manage_root(principal: Principal, target: str, root_path: Path) -> bool:
    """Operators manage their own root; remote work is checked at that root."""
    if target in ("", "local"):
        return principal.is_operator
    if not (principal.is_operator or principal.role == "agent"):
        return False
    return _remote_target_admin(root_path, target, principal.username)


def _may_view_asset_plan(principal: Principal, document: dict[str, Any]) -> bool:
    """Asset plans are visible to their creator and to root administrators."""
    return _may_manage_asset_plan(principal, document)


def _asset_plan_owner_name(document: dict[str, Any]) -> str | None:
    """Return the original creator recorded in a plan's provenance."""
    creator = document.get("created_by")
    if isinstance(creator, dict):
        creator = creator.get("username")
    return creator if isinstance(creator, str) and creator else None


def _may_manage_asset_plan(principal: Principal, document: dict[str, Any]) -> bool:
    """Only the original creator or a root operator may edit or delete a plan."""
    return bool(principal.is_operator) or _asset_plan_owner_name(document) == principal.username


def _task_visible(record: dict[str, Any], principal: Principal) -> bool:
    """Root operators see every task; an agent only sees tasks they submitted."""
    return bool(principal.is_operator) or record.get("account") == principal.username


def _find_asset_plan(root_path: Path, plan_id: str) -> tuple[Path | None, dict[str, Any] | None]:
    for directory in (root_path / "data" / "asset-plans", root_path / "data" / "plans"):
        if not directory.is_dir():
            continue
        for candidate in sorted(directory.glob("*.json")):
            try:
                document = json.loads(candidate.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(document, dict) and document.get("plan_id") == plan_id:
                return candidate, document
    return None, None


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



def _run_local_queue(accounts, stopping):
    """Only the serving root dispatches background work, outside HTTP request handlers."""
    from operon.analysis_queue import work_once

    previous_error = None
    while not stopping.is_set():
        try:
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


def create_app(root: Path | str | None = None) -> FastAPI:
    """Build the v0 app for one root."""
    root_path = Path(root).expanduser().resolve() if root is not None else _default_root()
    accounts = Accounts(data_dir(root_path), secrets_dir(root_path))

    @asynccontextmanager
    async def lifespan(_app):
        stopping = threading.Event()
        worker = threading.Thread(target=_run_local_queue, args=(accounts, stopping), name="operon-analysis")
        worker.start()
        try:
            yield
        finally:
            stopping.set()
            await run_in_threadpool(worker.join)

    app = FastAPI(
        lifespan=lifespan,
        title="Operon 1.0.0 commands",
        version=status_views.PRODUCT_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.root = root_path
    app.state.host_started_at = datetime.now(timezone.utc).isoformat()
    task_execute_lock = threading.Lock()

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(error.document(), status_code=error.status)

    @app.exception_handler(Exception)
    async def _unexpected(_request: Request, error: Exception) -> JSONResponse:
        payload = ApiError("internal_error", f"{type(error).__name__}: {error}")
        return JSONResponse(payload.document(), status_code=500)

    def _principal(request: Request) -> Principal:
        return authenticate(accounts, request.headers.get("authorization"))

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
    async def ready(request: Request) -> dict[str, Any]:
        result = {"ok": True, "build": status_views.build_number()}
        # A client of a published HTTPS origin needs no server filesystem path.
        endpoint = getattr(request.app.state, "mcp_endpoint", "")
        if request.url.scheme != "https" and not endpoint.lower().startswith("https:"):
            result["root"] = str(root_path)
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
        username = str(payload.get("username") or "").strip()
        if not isinstance(password, str) or not password:
            raise ApiError("invalid_argument", "'password' is required")
        if not purpose:
            raise ApiError("invalid_argument", "'purpose' is required")
        if target != "local":
            if purpose.partition(":")[0] in COMPUTE_COMMANDS:
                raise ApiError("permission_denied", "Compute approval requires the local owner")
            # A command against another root must be confirmed with THAT root's
            # administrator password, not with the local operator's password.
            from operon.root_remote import RemoteError

            adapter = _remote_adapter(root_path, principal.username)
            try:
                adapter.login(target, password, username=username or None)
                info = adapter.execute_named(target, "root.inventory", {}, timeout=120)
            except RemoteError as error:
                code = str(getattr(error, "code", "") or "remote_verification_failed")
                raise ApiError(code, str(error)) from error
            if not info.get("admin"):
                raise ApiError("permission_denied", "remote account %r is not an administrator" % (username or info.get("account") or ""))
            issued = accounts.issue_elevated(principal.username, purpose)
        else:
            try:
                accounts.verify_password(principal.username, password)
                options = {}
                if purpose.partition(":")[0] == SET_COMPUTE_LIMITS:
                    from operon.root_state import root_fingerprint

                    options["compute_root"] = root_fingerprint(root_path) or ""
                issued = accounts.issue_elevated(principal.username, purpose, **options)
            except Exception as error:
                code = str(getattr(error, "code", "") or "invalid_credentials")
                raise ApiError(code, str(error)) from error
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
        items = [command_document(spec) for spec in bridge.iter_specs(root_path) if _visible(principal, spec)]
        return {"schema": CATALOG_SCHEMA, "commands": items}

    @app.get("/api/status")
    async def status(request: Request) -> dict[str, Any]:
        # The catalog allows anonymous ``root.status``; an unauthenticated
        # caller gets the restricted projection (and the bootstrap hint).
        try:
            _principal(request)
            authenticated = True
        except ApiError:
            authenticated = False
        return status_views.status_document(
            root_path, authenticated=authenticated,
            serving_pid=os.getpid(), serving_since=request.app.state.host_started_at,
        )

    # -- execute ------------------------------------------------------
    @app.post("/api/execute")
    async def execute(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        payload = await _body(request)
        command_id = str(payload.get("command") or "").strip()
        if not command_id:
            raise ApiError("invalid_argument", "'command' is required")
        args = payload.get("args") or {}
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
        if not can_execute(principal, spec):
            raise ApiError("permission_denied", f"role {principal.role!r} may not run {command_id}")
        outcome = await run_in_threadpool(
            _execute_serialized,
            spec,
            args,
            principal.token,
            (ticket or "").strip() or None,
            stdin,
        )
        return {"schema": EXECUTE_SCHEMA, **outcome}

    # -- background tasks --------------------------------------------
    task_kinds = {
        "library-installer.deploy-assets": "asset-plan",
        "capsule.build": "capsule-build",
        "run.run": "capsule-run",
        "remote.run": "capsule-run",
    }

    def _execute_serialized(
        spec: Any,
        args: dict[str, Any],
        token: str,
        ticket: str | None,
        stdin: str | None,
        task_id: str = "",
    ) -> dict[str, Any]:
        # The bridge is serialized in-process. Scope the correlation variable
        # around the complete execute() so stdout redirection, adapter calls
        # and task polling all refer to this worker's own local task.
        with task_execute_lock:
            previous = os.environ.get("OPERON_COMMAND_TASK_ID")
            if task_id:
                os.environ["OPERON_COMMAND_TASK_ID"] = task_id
            try:
                return bridge.execute(
                    root_path, spec, args, token=token, ticket=ticket, stdin=stdin
                )
            finally:
                if task_id:
                    if previous is None:
                        os.environ.pop("OPERON_COMMAND_TASK_ID", None)
                    else:
                        os.environ["OPERON_COMMAND_TASK_ID"] = previous

    def _task_ticket_required(spec: Any) -> dict[str, Any]:
        return {
            "schema": TASKS_SCHEMA,
            "ok": False,
            "exit_code": 3,
            "receipt_id": None,
            "result": None,
            "task": None,
            "error": {
                "code": "ticket_required",
                "message": f"{spec.id} requires a human-signed one-shot ticket",
            },
            "console": {"stdout": "", "stderr": ""},
        }

    def _run_task(
        task_id: str,
        spec: Any,
        args: dict[str, Any],
        token: str,
        ticket: str,
        stdin: str | None,
    ) -> None:
        data = data_dir(root_path)
        command_tasks.update(data, task_id, state="running")
        step = command_tasks.add_step(
            data, task_id, key="execute", label="执行命令", detail=spec.id
        )
        step_index = int(step["index"]) if step else 0
        try:
            outcome = _execute_serialized(spec, args, token, ticket or None, stdin, task_id)
        except Exception as error:  # pragma: no cover - defensive
            message = f"{type(error).__name__}: {error}"
            if step_index:
                command_tasks.finish_step(
                    data, task_id, step_index, status="failed", detail=message
                )
            command_tasks.add_step(
                data, task_id, key="done", label="任务失败", status="failed", detail=message
            )
            command_tasks.update(
                data,
                task_id,
                state="failed",
                error={"code": "task_execution_failed", "message": message},
            )
            return
        ok = outcome.get("ok") is True
        error = outcome.get("error") or {}
        exit_code = outcome.get("exit_code")
        outcome_detail = (
            f"退出码 {exit_code}"
            if ok
            else f"{exit_code} · {error.get('message') or error.get('code') or '命令失败'}"
        )
        if step_index:
            command_tasks.finish_step(
                data,
                task_id,
                step_index,
                status="succeeded" if ok else "failed",
                detail=outcome_detail,
            )
        receipt_id = outcome.get("receipt_id")
        if receipt_id:
            command_tasks.add_step(
                data,
                task_id,
                key="receipt",
                label="登记执行回执",
                status="succeeded",
                detail=str(receipt_id),
            )
        else:
            command_tasks.add_step(
                data,
                task_id,
                key="result",
                label="返回查询结果",
                status="succeeded",
                detail="只读查询，不写入新回执",
            )
        command_tasks.add_step(
            data,
            task_id,
            key="done",
            label="任务完成" if ok else "任务失败",
            status="succeeded" if ok else "failed",
            detail="最终结果已保存" if ok else str(error.get("message") or "命令失败"),
        )
        command_tasks.update(
            data,
            task_id,
            state="succeeded" if ok else "failed",
            exit_code=exit_code,
            receipt_id=receipt_id,
            error=outcome.get("error"),
            result=outcome.get("result"),
            console=outcome.get("console"),
        )

    @app.post("/api/tasks")
    async def task_submit(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        payload = await _body(request)
        command_id = str(payload.get("command") or "").strip()
        if not command_id:
            raise ApiError("invalid_argument", "'command' is required")
        kind = task_kinds.get(command_id)
        if kind is None:
            raise ApiError("invalid_argument", f"{command_id} is not a background task command")
        args = payload.get("args") or {}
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
        if not can_execute(principal, spec):
            raise ApiError("permission_denied", f"role {principal.role!r} may not run {command_id}")
        bridge.argv_for(spec, args)
        ticket_value = (ticket or "").strip() or None
        if str(getattr(spec, "ticket", "none") or "none").lower() in ("command", "plan") and not ticket_value:
            return _task_ticket_required(spec)
        target = str(args.get("name") or "") if command_id == "remote.run" else "local"
        task_data = data_dir(root_path)
        task = command_tasks.create(
            task_data,
            command=command_id,
            kind=kind,
            target=target or "local",
            account=principal.username,
        )
        command_tasks.add_step(
            task_data,
            task["task_id"],
            key="queued",
            label="任务已受理",
            status="succeeded",
            detail="已进入后台执行队列",
        )
        task = command_tasks.read(task_data, task["task_id"]) or task
        worker = threading.Thread(
            target=_run_task,
            args=(task["task_id"], spec, args, principal.token, ticket_value or "", stdin),
            name="operon-task-" + task["task_id"],
            daemon=True,
        )
        worker.start()
        return {"schema": TASKS_SCHEMA, "ok": True, "task": task}

    def _remote_progress_pending(record: dict[str, Any]) -> bool:
        """Whether this root still owes the account a remote progress refresh.

        The local task can finish before the last remote progress poll reports
        its terminal state. A persisted non-terminal projection therefore stays
        eligible for reconciliation even after the local receipt is sealed.
        """
        if str(record.get("target") or "local") == "local":
            return False
        if record.get("state") in ("queued", "running"):
            return True
        progress = record.get("progress")
        state = progress.get("state") if isinstance(progress, dict) else None
        if not isinstance(state, str):
            # The first poll can beat the remote worker's task registration.
            # If the local task finishes while progress is still missing, the
            # snapshot remains owed until a real terminal result is merged.
            error = record.get("progress_error")
            code = error.get("code") if isinstance(error, dict) else None
            if code:
                # Only a genuinely missing snapshot is retried.  A stored
                # remote failure such as remote_unreachable (15s SSH timeout)
                # is already terminal and must not turn every receipt list
                # request into another synchronous network wait.
                return code == "remote_progress_missing"
            return record.get("state") == "succeeded"
        return state not in command_tasks.TERMINAL

    def _poll_remote_task(record: dict[str, Any]) -> None:
        if not _remote_progress_pending(record):
            return
        terminal_local = record.get("state") not in ("queued", "running")
        task_id = str(record.get("task_id") or "")
        data = data_dir(root_path)
        try:
            adapter = _remote_adapter(root_path, str(record.get("account") or ""))
            answer = adapter.execute_named(
                str(record["target"]),
                "task.progress",
                {"kind": record.get("kind"), "_client_task_id": task_id},
                timeout=15,
            )
        except Exception as error:
            patch = {
                "progress_error": {
                    "code": str(getattr(error, "code", "remote_progress_failed")),
                    "message": str(error),
                }
            }
            command_tasks.update(data, task_id, **patch)
            record.update(patch)
            return
        remote = answer.get("task") if isinstance(answer, dict) else None
        if isinstance(remote, dict):
            # A remote task reports its own real steps. Merge that snapshot into
            # this root's task so a submitting account sees the same progress,
            # not merely an opaque ``progress`` blob only visible to API clients.
            command_tasks.mirror_remote_steps(
                data,
                task_id,
                remote.get("steps") or [],
                allow_terminal=terminal_local,
            )
            merged = command_tasks.read(data, task_id) or record
            patch = {
                "progress_error": None,
                "progress": {
                    "task_id": remote.get("task_id"),
                    "state": remote.get("state"),
                    "created_at": remote.get("created_at"),
                    "started_at": remote.get("started_at"),
                    "finished_at": remote.get("finished_at"),
                    "error": remote.get("error"),
                    "steps": remote.get("steps") or [],
                },
            }
            # Preserve the target's append-only operation log while the run is
            # still in progress. Without this the live receipt view would stay
            # at the submitted snapshot until the terminal result arrives.
            live_log = answer.get("operation_log")
            if isinstance(live_log, dict):
                patch["operation_log"] = live_log
                record["operation_log"] = live_log
            # Persist the polled projection. A later GET must not fall back to
            # the queued snapshot produced when the SSH worker was launched.
            command_tasks.update(data, task_id, **patch)
            record.update(patch)
            record["steps"] = merged.get("steps") or []
        else:
            patch = {"progress_error": {"code": "remote_progress_missing", "message": "remote root did not return task progress"}}
            command_tasks.update(data, task_id, **patch)
            record.update(patch)

    _progress_polls: set[str] = set()
    _progress_polls_lock = threading.Lock()

    def _schedule_remote_progress_refresh(record: dict[str, Any]) -> None:
        """Reconcile remote progress without making a receipt-list read wait.

        The browser's first paint calls /api/receipts.  A slow or unreachable
        target must never hold that read open, so launch one bounded background
        poll per task and let the next request see the persisted projection.
        """
        task_id = str(record.get("task_id") or "")
        if not task_id:
            return
        with _progress_polls_lock:
            if task_id in _progress_polls:
                return
            _progress_polls.add(task_id)

        def refresh() -> None:
            try:
                current = command_tasks.read(data_dir(root_path), task_id)
                if current is not None:
                    _poll_remote_task(current)
            finally:
                with _progress_polls_lock:
                    _progress_polls.discard(task_id)

        threading.Thread(
            target=refresh,
            name="operon-progress-" + task_id,
            daemon=True,
        ).start()

    @app.get("/api/tasks")
    async def task_list(request: Request, limit: int = 100) -> dict[str, Any]:
        principal = _principal(request)
        items = command_tasks.list_tasks(
            data_dir(root_path),
            limit=max(1, min(int(limit), 500)),
            account=None if principal.is_operator else principal.username,
        )
        result: list[dict[str, Any]] = []
        for item in items:
            record = dict(item)
            if _remote_progress_pending(record):
                await run_in_threadpool(_poll_remote_task, record)
            result.append(record)
        return {"schema": TASKS_SCHEMA, "ok": True, "tasks": result}

    @app.get("/api/tasks/{task_id}")
    async def task_show(request: Request, task_id: str) -> dict[str, Any]:
        principal = _principal(request)
        record = command_tasks.read(data_dir(root_path), task_id)
        if record is None:
            raise ApiError("task_unknown", "task not found", status=404)
        if not _task_visible(record, principal):
            raise ApiError("task_unknown", "task not found", status=404)
        record = dict(record)
        if _remote_progress_pending(record):
            await run_in_threadpool(_poll_remote_task, record)
        return {"schema": TASKS_SCHEMA, "ok": True, "task": record}

    # -- operator libraries -------------------------------------------
    @app.get("/api/capsules/{capsule_id}")
    async def capsule_detail(request: Request, capsule_id: str) -> dict[str, Any]:
        """Read-only detail for a capsule already visible in the caller's list."""
        principal = _principal(request)
        if not _CAPSULE_NAME.fullmatch(capsule_id):
            raise ApiError("capsule_unknown", "capsule not found", status=404)
        source = data_dir(root_path) / "capsules" / f"{capsule_id}.json"
        try:
            document = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ApiError("capsule_unknown", "capsule not found", status=404)
        if not isinstance(document, dict) or document.get("capsule_id") != capsule_id:
            raise ApiError("capsule_unknown", "capsule not found", status=404)
        creator = document.get("created_by")
        if isinstance(creator, dict):
            # Current builder records use {"account": ..., "root_id": ...};
            # older capsule fixtures used {"username": ...}. Both identify
            # the native creator account of this local capsule record.
            creator = creator.get("account") or creator.get("username")
        if principal.role not in ("owner", "admin") and creator != principal.username:
            raise ApiError("capsule_unknown", "capsule not found", status=404)
        return {"schema": "capsule-detail/1", "ok": True, "capsule": document}

    @app.get("/api/libraries")
    async def libraries_route(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        spec = bridge.find_command(root_path, "library-installer.list")
        outcome = bridge.execute(root_path, spec, {}, token=principal.token)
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

    # -- package file staging -----------------------------------------
    @app.post("/api/packages/stage")
    async def packages_stage_route(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        if not (
            principal.role in ("owner", "admin")
            or (principal.role == "agent" and _has_remote_admin_target(root_path, principal.username))
        ):
            raise ApiError("permission_denied", "role %r may not stage packages" % (principal.role,))
        name = str(request.query_params.get("name") or "").strip()
        if not name or Path(name).name != name or "\\" in name:
            raise ApiError("invalid_argument", "package name must be a plain file name")
        suffix = Path(name).suffix.lower()
        if suffix not in (".opslot", ".whl"):
            raise ApiError("invalid_argument", "package must be .opslot or .whl")
        data = await request.body()
        if not data:
            raise ApiError("invalid_argument", "package file is empty")
        if len(data) > 64 * 1024 * 1024:
            raise ApiError("invalid_argument", "package file is too large (max 64 MiB)")
        directory = data_dir(root_path) / "package-uploads" / uuid.uuid4().hex[:12]
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / name
        target.write_bytes(data)
        return {
            "schema": "package-stage/1",
            "ok": True,
            "name": name,
            "path": str(target),
            "bytes": len(data),
        }

    # -- plan upload --------------------------------------------------
    @app.post("/api/plans", status_code=201)
    async def plan_upload(request: Request) -> dict[str, Any]:
        """Store one JSON plan document in the caller's workspace.

        The UI cannot hand a filesystem path to the shell, so it submits the
        document itself; the returned path is what ``--file`` consumes.
        """
        principal = _principal(request)
        payload = await _body(request)
        document = payload.get("document")
        if not isinstance(document, dict):
            raise ApiError("invalid_argument", "'document' must be a JSON object")
        raw_name = payload.get("name")
        if raw_name is None:
            name = uuid.uuid4().hex + ".json"
        elif isinstance(raw_name, str) and _PLAN_NAME.fullmatch(raw_name):
            name = raw_name
        else:
            raise ApiError(
                "invalid_argument",
                "'name' must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}.json",
            )
        encoded = json.dumps(document, sort_keys=True, indent=2).encode("utf-8") + b"\n"
        directory = workspaces_dir(root_path) / principal.username / "plans"
        path = directory / name
        if path.exists():
            raise ApiError("already_exists", "plan already exists: " + name, status=409)
        directory.mkdir(parents=True, exist_ok=True)
        path.write_bytes(encoded)
        return {
            "schema": PLAN_SCHEMA,
            "name": name,
            "path": str(path),
            "sha256": hashlib.sha256(encoded).hexdigest(),
            "bytes": len(encoded),
            "account": principal.username,
        }

    def _plan_path(username: str, name: str) -> Path:
        if not _PLAN_NAME.fullmatch(name):
            raise ApiError("invalid_argument", "plan names match [A-Za-z0-9][A-Za-z0-9._-]{0,63}.json")
        path = workspaces_dir(root_path) / username / "plans" / name
        if not path.is_file():
            raise ApiError("plan_not_found", "plan not found: " + name, status=404)
        return path

    @app.get("/api/plans")
    async def plan_list(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        directory = workspaces_dir(root_path) / principal.username / "plans"
        plans: list[dict[str, Any]] = []
        if directory.is_dir():
            for entry in sorted(directory.glob("*.json")):
                if not _PLAN_NAME.fullmatch(entry.name):
                    continue
                data = entry.read_bytes()
                plans.append(
                    {
                        "name": entry.name,
                        "path": str(entry),
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "bytes": len(data),
                    }
                )
        return {"schema": PLAN_SCHEMA, "plans": plans, "account": principal.username}

    @app.get("/api/plans/{name}")
    async def plan_show(request: Request, name: str) -> dict[str, Any]:
        principal = _principal(request)
        path = _plan_path(principal.username, name)
        data = path.read_bytes()
        try:
            document = json.loads(data)
        except ValueError:
            raise ApiError("plan_invalid", "plan is not valid JSON: " + name)
        return {
            "schema": PLAN_SCHEMA,
            "name": name,
            "path": str(path),
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "document": document,
        }

    @app.delete("/api/plans/{name}", status_code=204)
    async def plan_delete(request: Request, name: str) -> Response:
        principal = _principal(request)
        path = _plan_path(principal.username, name)
        path.unlink()
        return Response(status_code=204)

    # -- saved asset plans --------------------------------------------
    @app.get("/api/asset-plans")
    async def asset_plan_list(request: Request, target: str = "local") -> dict[str, Any]:
        principal = _principal(request)
        from operon.assets import plan as asset_plan

        remote_account = ""
        remote_admin = False
        if target != "local":
            access = _remote_target_access(root_path, target, principal.username)
            if access is None:
                raise ApiError("permission_denied", "sign in to the target root to view asset plans")
            remote_account = str(access.get("account") or "")
            remote_admin = bool(access.get("admin"))
            from operon.root_remote import RemoteError

            adapter = _remote_adapter(root_path, principal.username)
            try:
                result = adapter.execute_named(target, "asset.plan.list", {}, timeout=60)
            except RemoteError as error:
                raise ApiError(getattr(error, "code", "remote_error"), str(getattr(error, "message", error))) from None
            plans = result.get("plans") or []
        else:
            plans = asset_plan.list_plans(root_path / "data")
        decorated: list[dict[str, Any]] = []
        for item in plans:
            if not isinstance(item, dict):
                continue
            row = dict(item)
            owner = _asset_plan_owner_name(row)
            if target == "local":
                visible = bool(principal.is_operator) or owner == principal.username
            else:
                visible = remote_admin or (bool(owner) and owner == remote_account)
            if not visible:
                continue
            row.update(asset_plan.completeness(row))
            row["owner"] = owner
            row["can_manage"] = True  # visibility == editability for asset plans
            decorated.append(row)
        return {"schema": "asset-plans/1", "ok": True, "plans": decorated}

    @app.get("/api/asset-files")
    async def asset_files(request: Request, target: str = "local", path: str = "") -> dict[str, Any]:
        principal = _principal(request)
        if not _can_manage_root(principal, target, root_path):
            raise ApiError("permission_denied", "only an administrator of the target root may browse files")
        if target != "local":
            from operon.root_remote import RemoteError

            adapter = _remote_adapter(root_path, principal.username)
            try:
                result = adapter.execute_named(target, "file.list", {"path": path} if path else {}, timeout=30)
            except RemoteError as error:
                raise ApiError(getattr(error, "code", "remote_error"), str(getattr(error, "message", error))) from None
            return {"schema": "asset-files/1", "ok": True, **result}
        from operon.file_browse import FileBrowseError, list_directory

        try:
            result = list_directory(path or str(root_path))
        except FileBrowseError as error:
            raise ApiError(error.code, error.message) from None
        return {"schema": "asset-files/1", "ok": True, **result}

    @app.post("/api/asset-plans/save")
    async def asset_plan_save(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        import stat
        from operon.assets import resolver as asset_resolver

        payload = await _body(request)
        target_name = str(payload.get("target") or "local").strip() or "local"
        plan = payload.get("plan")
        if target_name != "local":
            if _remote_target_access(root_path, target_name, principal.username) is None:
                raise ApiError("permission_denied", "sign in to the target root to edit asset plans")
            from operon.root_remote import RemoteError

            adapter = _remote_adapter(root_path, principal.username)
            try:
                result = adapter.execute_named(
                    target_name, "asset.plan.save", {"plan": plan}, timeout=60
                )
            except RemoteError as error:
                raise ApiError(getattr(error, "code", "remote_error"), str(getattr(error, "message", error))) from None
            return {"schema": "asset-plans/1", "ok": True, "plan": result.get("plan") or plan}
        from operon.assets import plan as asset_plan

        if not isinstance(plan, dict) or not str(plan.get("plan_id") or ""):
            raise ApiError("asset_plan_invalid", "plan must carry its saved plan_id")
        target, existing = _find_asset_plan(root_path, str(plan.get("plan_id") or ""))
        if target is None:
            raise ApiError("asset_plan_not_found", "no saved asset plan with that id", status=404)
        if not _may_manage_asset_plan(principal, existing or {}):
            raise ApiError("permission_denied", "you may only edit your own asset plans")
        try:
            candidate = dict(plan)
            # Ownership and provenance come from the saved document, never
            # from editable request content.  created_by and capsule_id are
            # covered by the plan digest, so restore them before finalizing;
            # restoring them afterwards would silently invalidate plan_id.
            for key in ("created_by", "capsule_id", "origin", "created_at"):
                if existing and key in existing:
                    candidate[key] = existing[key]
                else:
                    candidate.pop(key, None)
            # Saved library and resolver plans both keep their original id;
            # their new content digest is recorded separately for verification.
            checked = asset_plan.finalize_plan_edit(
                candidate, existing, data_root=root_path / "data"
            )
            # finalize_plan deliberately leaves provenance out of the digest
            # and out of its return value; keep the stored origin.
            if existing and existing.get("origin") is not None:
                checked["origin"] = existing["origin"]
        except Exception as error:
            code = str(getattr(error, "code", "") or "asset_plan_invalid")
            raise ApiError(code, str(error)) from None
        try:
            payload_text = json.dumps(checked, ensure_ascii=False, indent=2) + "\n"
            # An edit rewrites the same saved identity. run_service reads the
            # plan file by id on every run, so the new content_sha256 is picked
            # up there; readiness caches derived from the old content must go.
            os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
            target.write_text(payload_text, encoding="utf-8")
            os.chmod(target, stat.S_IREAD)
            from operon.assets.install import forget_readiness
            forget_readiness(root_path / "data", str(checked["plan_id"]))
        except OSError as error:
            raise ApiError("asset_plan_save_failed", str(error)) from None
        return {"schema": "asset-plans/1", "ok": True, "plan": checked}

    @app.post("/api/asset-plans/delete")
    async def asset_plan_delete(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        import stat

        payload = await _body(request)
        target_name = str(payload.get("target") or "local").strip() or "local"
        plan_id = str(payload.get("plan_id") or "").strip()
        if not plan_id:
            raise ApiError("invalid_argument", "plan_id is required")
        if target_name != "local":
            if _remote_target_access(root_path, target_name, principal.username) is None:
                raise ApiError("permission_denied", "sign in to the target root to delete asset plans")
            from operon.root_remote import RemoteError

            adapter = _remote_adapter(root_path, principal.username)
            try:
                result = adapter.execute_named(
                    target_name, "asset.plan.delete", {"plan_id": plan_id}, timeout=60
                )
            except RemoteError as error:
                raise ApiError(getattr(error, "code", "remote_error"), str(getattr(error, "message", error))) from None
            return {"schema": "asset-plans/1", "ok": True, "removed": result.get("removed") or 0, "plan_id": plan_id}
        removed = 0
        for directory in (root_path / "data" / "asset-plans", root_path / "data" / "plans"):
            if not directory.is_dir():
                continue
            for candidate in sorted(directory.glob("*.json")):
                try:
                    document = json.loads(candidate.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(document, dict) and document.get("plan_id") == plan_id:
                    if not _may_manage_asset_plan(principal, document):
                        raise ApiError("permission_denied", "you may only delete your own asset plans")
                    try:
                        os.chmod(candidate, stat.S_IREAD | stat.S_IWRITE)
                        candidate.unlink()
                        removed += 1
                    except OSError:
                        pass
        return {"schema": "asset-plans/1", "ok": True, "removed": removed, "plan_id": plan_id}

    # -- receipts -----------------------------------------------------
    def _receipt_visible(document: dict[str, Any], principal: Any) -> bool:
        # Receipts belong to their logical requester/owner (legacy receipts:
        # executor); root administrators may inspect every account's history.
        if principal.is_operator:
            return True
        return receipt_views.owner_account(document) == principal.username

    def _task_for_receipt(receipt_id: str) -> dict[str, Any] | None:
        return command_tasks.find_by_receipt(data_dir(root_path), receipt_id)

    @app.get("/api/receipts")
    async def receipt_list(request: Request, limit: int = 50, family: str | None = None) -> dict[str, Any]:
        principal = _principal(request)
        from operon.receipts import ReceiptStore

        store = ReceiptStore(data_dir(root_path))
        items = receipt_views.list_documents(
            store,
            limit=limit,
            family=family,
            account=None if principal.is_operator else principal.username,
        )
        for item in items:
            task = _task_for_receipt(str(item.get("receipt_id") or ""))
            if task is not None and _task_visible(task, principal):
                item["task_id"] = task.get("task_id")
        if family is None:
            # A command task is a durable local record from the instant it is
            # submitted. Until the sealed receipt exists (possibly minutes
            # later, while a remote root is working), project it as the live
            # receipt row. Remote reconciliation runs in the background so a
            # slow target cannot delay this list read.
            live_tasks = command_tasks.list_tasks(
                data_dir(root_path),
                limit=max(50, min(int(limit), 500)),
                account=None if principal.is_operator else principal.username,
            )
            for task in live_tasks:
                if _remote_progress_pending(task):
                    _schedule_remote_progress_refresh(task)
            for task in live_tasks:
                if task.get("receipt_id"):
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
        from operon.receipts import ReceiptStore

        live_task_id = receipt_views.task_id_from_live_receipt(receipt_id)
        if live_task_id is not None:
            task = command_tasks.read(data_dir(root_path), live_task_id)
            if task is None or not _task_visible(task, principal):
                raise ApiError("receipt_unknown", "receipt not found", status=404)
            if _remote_progress_pending(task):
                await run_in_threadpool(_poll_remote_task, task)
            # A live address stamps a task, not a second ledger entry.  As
            # soon as that task names its sealed receipt, the same address
            # transitions to the immutable receipt so an open detail view
            # never stays frozen on the execution-time projection.
            sealed_id = str(task.get("receipt_id") or "")
            if sealed_id:
                sealed = receipt_views.get_document(ReceiptStore(data_dir(root_path)), sealed_id)
                if not _receipt_visible(sealed, principal):
                    raise ApiError("receipt_unknown", "receipt not found", status=404)
                return receipt_views.attach_task(sealed, task)
            return receipt_views.live_document(task)
        store = ReceiptStore(data_dir(root_path))
        document = receipt_views.get_document(store, receipt_id)
        if not _receipt_visible(document, principal):
            raise ApiError("receipt_unknown", "receipt not found", status=404)
        task = _task_for_receipt(receipt_id)
        if task is not None and not _task_visible(task, principal):
            task = None
        return receipt_views.attach_task(document, task)

    @app.get("/api/receipts/{receipt_id}/console")
    async def receipt_console(request: Request, receipt_id: str) -> dict[str, Any]:
        principal = _principal(request)
        from operon.receipts import ReceiptStore

        live_task_id = receipt_views.task_id_from_live_receipt(receipt_id)
        if live_task_id is not None:
            task = command_tasks.read(data_dir(root_path), live_task_id)
            if task is None or not _task_visible(task, principal):
                raise ApiError("receipt_unknown", "receipt not found", status=404)
            sealed_id = str(task.get("receipt_id") or "")
            if sealed_id:
                sealed = receipt_views.get_document(ReceiptStore(data_dir(root_path)), sealed_id)
                if not _receipt_visible(sealed, principal):
                    raise ApiError("receipt_unknown", "receipt not found", status=404)
                return receipt_views.console_document(ReceiptStore(data_dir(root_path)), sealed, root_path)
            console = task.get("console") or {}
            text = ""
            if isinstance(console, dict):
                text = str(console.get("stdout") or "") + str(console.get("stderr") or "")
            encoded = text.encode("utf-8")
            return {"schema": "console/1", "text": text, "truncated": False, "bytes": len(encoded)}
        store = ReceiptStore(data_dir(root_path))
        document = receipt_views.get_document(store, receipt_id)
        if not _receipt_visible(document, principal):
            raise ApiError("receipt_unknown", "receipt not found", status=404)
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
            if task is not None and _task_visible(task, principal):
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


    # -- MCP service selection ----------------------------------------
    def _require_live_selection(key_id: str) -> None:
        rows = accounts.list_mcp_keys(include_revoked=True)
        row = next((item for item in rows if item.get("key_id") == key_id), None)
        if row is None:
            raise ApiError("key_unknown", "MCP token does not exist", status=404)
        if row.get("revoked"):
            raise ApiError("mcp_key_revoked", "MCP token is revoked", status=409)
        expires = row.get("expires_at")
        if expires is not None:
            try:
                from datetime import datetime, timezone
                when = datetime.fromisoformat(str(expires).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                if when <= datetime.now(timezone.utc):
                    raise ApiError("mcp_key_expired", "MCP token has expired", status=409)
            except ValueError as error:
                raise ApiError("mcp_key_invalid", "Invalid MCP token expiry", status=409) from error

    def _mcp_service_document(request: Request) -> dict[str, Any]:
        """Return the stored selection together with what the live process serves.

        The selection is only effective in ``selected`` mode. A token supplied at
        startup (``static``) or a process started without MCP support (``none``)
        must not make a persisted selection look active.
        """
        service = mcp_service.read_service(root_path)
        mode = getattr(request.app.state, "mcp_mode", "none")
        if mode not in ("selected", "static"):
            mode = "none"
        effective_key_id = None
        if mode == "static":
            effective_key_id = getattr(request.app.state, "mcp_static_key_id", None)
        elif mode == "selected" and service.get("enabled"):
            effective_key_id = service.get("key_id")
        if effective_key_id:
            try:
                _require_live_selection(effective_key_id)
            except ApiError:
                effective_key_id = None
        available = mode in ("selected", "static")
        return {
            "schema": mcp_service.SCHEMA,
            "ok": True,
            "service": service,
            "path": "/mcp",
            "capability": {
                "mode": mode,
                "available": available,
                "selectable": mode == "selected",
                "endpoint": getattr(request.app.state, "mcp_endpoint", "/mcp") if available else None,
                "effective_key_id": effective_key_id,
            },
        }

    @app.get("/api/mcp-service")
    async def mcp_service_route(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        if principal.role not in ("owner", "admin"):
            raise ApiError("permission_denied", "role %r may not read MCP service settings" % (principal.role,))
        return _mcp_service_document(request)

    @app.post("/api/mcp-service")
    async def mcp_service_update(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        if principal.role not in ("owner", "admin"):
            raise ApiError("permission_denied", "role %r may not configure the MCP service" % (principal.role,))
        payload = await _body(request)
        key_id = payload.get("key_id")
        if key_id in (None, ""):
            service = mcp_service.clear_service(root_path)
            return _mcp_service_document(request)
        key_id = str(key_id).strip()
        _require_live_selection(key_id)
        mcp_service.write_service(root_path, key_id)
        return _mcp_service_document(request)

    # -- trial release downloads --------------------------------------
    def _releases_dir() -> Path | None:
        value = os.environ.get("OPERON_RELEASES_DIR")
        return Path(value).expanduser() if value else None

    def _download_rows(directory: Path) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for path in sorted(directory.iterdir()):
            if not path.is_file() or path.suffix not in {".zip", ".tgz", ".exe"} and not path.name.endswith(".tar.gz"):
                continue
            lowered = path.name.lower()
            if not lowered.startswith("operon-") or "windows" not in lowered and "linux" not in lowered:
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            platform = "linux" if "linux" in lowered else "windows"
            match = re.search(r"operon-0\.0\.0-(\d+)-", path.name)
            rows.append({"name": path.name, "platform": platform, "sha256": digest, "bytes": path.stat().st_size,
                         "build": int(match.group(1)) if match else 0})
        if rows:
            newest = max(row["build"] for row in rows)
            rows = [row for row in rows if row["build"] == newest]
        return rows

    @app.get("/api/downloads")
    async def downloads() -> dict[str, Any]:
        directory = _releases_dir()
        rows = _download_rows(directory) if directory and directory.is_dir() else []
        return {"schema": DOWNLOADS_SCHEMA, "files": rows}

    @app.get("/downloads", response_class=HTMLResponse)
    async def downloads_page() -> str:
        directory = _releases_dir()
        rows = _download_rows(directory) if directory and directory.is_dir() else []
        cells = "".join(
            f'<tr><td><a href="/downloads/{row["name"]}">{row["name"]}</a></td>'
            f'<td>{row["platform"]}</td><td>{row["bytes"]}</td>'
            f'<td><code>{row["sha256"]}</code></td></tr>'
            for row in rows
        )
        return (
            "<!doctype html><meta charset='utf-8'><title>Operon trial downloads</title>"
            "<style>body{font-family:system-ui;margin:2rem}td,th{border:1px solid #ccc;padding:.4rem}"
            "code{font-size:.75rem}</style><h1>Operon 1.0.0 trial downloads</h1>"
            "<p>Root build packages for Windows and Linux, plus the Windows .exe installer. Verify the SHA-256 after download.</p>"
            "<table><tr><th>file</th><th>platform</th><th>bytes</th><th>sha256</th></tr>"
            + cells + "</table>"
        )

    @app.get("/downloads/{name}")
    async def download_file(name: str) -> FileResponse:
        directory = _releases_dir()
        if directory is None or not _DOWNLOAD_NAME.match(name):
            raise ApiError("download_not_found", "unknown download", status=404)
        path = (directory / name).resolve()
        if path.parent != directory.resolve() or not path.is_file():
            raise ApiError("download_not_found", "unknown download", status=404)
        return FileResponse(path, filename=name, media_type="application/octet-stream")

    # -- v0 shell -----------------------------------------------------
    # Mounted last so every /api route above wins; html=True serves
    # index.html for '/' and the plain static files for the shell.
    studio_dir = _studio_root(root_path)
    if studio_dir.is_dir():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=str(studio_dir), html=True), name="studio")

    return app
