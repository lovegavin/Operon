"""The v0 HTTP application: one authenticated command surface.

Routes are intentionally thin: parse, authenticate, resolve the command in the
catalog, delegate to :mod:`src.web.v0.commands`, and shape the answer. No route
writes state, reads a password or re-implements a CLI behavior.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from operon.accounts import Accounts
from operon.paths import data_dir, secrets_dir, workspaces_dir

from src.web.v0 import commands as bridge
from src.web.v0 import receipts as receipt_views
from src.web.v0 import status as status_views
from src.web.v0.auth import Principal, authenticate, can_execute, is_query, logout
from src.web.v0.errors import ApiError

CATALOG_SCHEMA = "catalog/1"
SESSION_SCHEMA = "session/1"
EXECUTE_SCHEMA = "execute/1"
RECEIPTS_SCHEMA = "receipts/1"
PLAN_SCHEMA = "plan/1"
DOWNLOADS_SCHEMA = "downloads/1"
_PLAN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.json$")
_DOWNLOAD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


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
    if principal.is_operator:
        return True
    return is_query(spec) and "agent" in (getattr(spec, "roles", ()) or ())


def create_app(root: Path | str | None = None) -> FastAPI:
    """Build the v0 app for one root."""
    root_path = Path(root).expanduser().resolve() if root is not None else _default_root()
    accounts = Accounts(data_dir(root_path), secrets_dir(root_path))
    app = FastAPI(
        title="Operon 0.0.0 commands",
        version=status_views.PRODUCT_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.root = root_path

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
    async def ready() -> dict[str, Any]:
        return {
            "ok": True,
            "root": str(root_path),
            "build": status_views.build_number(),
        }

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
            session = accounts.login(account, password, source="http", channel="loopback")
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
        if not isinstance(password, str) or not password:
            raise ApiError("invalid_argument", "'password' is required")
        if not purpose:
            raise ApiError("invalid_argument", "'purpose' is required")
        try:
            accounts.verify_password(principal.username, password)
            issued = accounts.issue_elevated(principal.username, purpose)
        except Exception as error:
            code = str(getattr(error, "code", "") or "invalid_credentials")
            raise ApiError(code, str(error)) from error
        return {
            "schema": "ticket/1",
            "ticket": issued["token"],
            "purpose": purpose,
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
        return status_views.status_document(root_path, authenticated=authenticated)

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
        spec = bridge.find_command(root_path, command_id)
        if not can_execute(principal, spec):
            raise ApiError("permission_denied", f"role {principal.role!r} may not run {command_id}")
        outcome = bridge.execute(
            root_path,
            spec,
            args,
            token=principal.token,
            ticket=(ticket or "").strip() or None,
        )
        return {"schema": EXECUTE_SCHEMA, **outcome}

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

    # -- receipts -----------------------------------------------------
    @app.get("/api/receipts")
    async def receipt_list(request: Request, limit: int = 50, family: str | None = None) -> dict[str, Any]:
        _principal(request)
        from operon.receipts import ReceiptStore

        store = ReceiptStore(root_path / "data")
        items = receipt_views.list_documents(store, limit=limit, family=family)
        return {"schema": RECEIPTS_SCHEMA, "items": items}

    @app.get("/api/receipts/{receipt_id}")
    async def receipt_show(request: Request, receipt_id: str) -> dict[str, Any]:
        _principal(request)
        from operon.receipts import ReceiptStore

        store = ReceiptStore(root_path / "data")
        return receipt_views.get_document(store, receipt_id)

    @app.get("/api/receipts/{receipt_id}/console")
    async def receipt_console(request: Request, receipt_id: str) -> dict[str, Any]:
        _principal(request)
        from operon.receipts import ReceiptStore

        store = ReceiptStore(root_path / "data")
        document = receipt_views.get_document(store, receipt_id)
        return receipt_views.console_document(store, document, root_path)

    # -- trial release downloads --------------------------------------
    def _releases_dir() -> Path | None:
        value = os.environ.get("OPERON_RELEASES_DIR")
        return Path(value).expanduser() if value else None

    def _download_rows(directory: Path) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for path in sorted(directory.iterdir()):
            if not path.is_file() or path.suffix not in {".zip", ".tgz"} and not path.name.endswith(".tar.gz"):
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
            "code{font-size:.75rem}</style><h1>Operon 0.0.0 trial downloads</h1>"
            "<p>Root build packages for Windows and Linux. Verify the SHA-256 after download.</p>"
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
    studio_dir = Path(__file__).parent / "studio"
    if studio_dir.is_dir():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=str(studio_dir), html=True), name="studio")

    return app
