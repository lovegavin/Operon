"""Shared URL commands for docs/protocol/{capsule-run,operator-library,asset-plan,identity}.md."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

COMMANDS = {
    "capsule.receipts": ("List personal run receipts, latest updates first", "query", "user"),
    "capsule.save-record": ("Save a verified computation record in the personal workspace", "invoke", "user"),
    "capsule.extract": ("Extract verified writer results to the personal workspace", "invoke", "user"),
    "library.adopt": ("Review or extract operators from a shared capsule", "invoke", "admin"),
    "library.review": ("Review a shared operator package", "query", "admin"),
    "library.apply": ("Install a reviewed shared operator package by digest", "invoke", "admin"),
    "asset.generate": ("Generate a managed plan for installed operators", "invoke", "admin"),
    "asset.inventory": ("List this root's managed plan summaries", "query", "admin"),
    "asset.deploy": ("Preview or confirm deployment of a managed plan", "invoke", "admin"),
    "studio.package": ("Review or apply a shared portable root update", "invoke", "admin"),
}


def _schema(*required, **optional):
    fields = {}
    for key in (*required, *optional):
        if key in ("operators", "outputs"):
            field = {"type": "array", "items": {"type": "string"}, "minItems": 1, "uniqueItems": True}
        elif key == "offset":
            field = {"type": "integer", "minimum": 0}
        elif key in ("replace", "confirm"):
            field = {"type": "boolean"}
        elif key == "confirmation":
            field = _schema("tag", "sha256")
        elif key == "action":
            field = {"type": "string", "enum": ["status", "import", "install"]}
        else:
            field = {"type": "string", "minLength": 1}
        if key in optional:
            field["description"] = optional[key]
        fields[key] = field
    return {"type": "object", "properties": fields, "additionalProperties": False, "required": list(required)}


SCHEMAS = {
    "capsule.receipts": _schema(offset="Start of the page of 25 receipts"),
    "capsule.save-record": _schema("capsule", "run", "path"),
    "capsule.extract": _schema("capsule", "run", "destination", outputs="Final writer outputs, defaults to all"),
    "library.adopt": _schema("file", name="Defaults to the capsule ID", sha256="Omit for review, pass to extract"),
    "library.review": _schema("file"),
    "library.apply": _schema("file", "sha256", replace="Replace an existing installation of the same release"),
    "asset.generate": _schema("library", "version", "operators"),
    "asset.inventory": _schema(),
    "asset.deploy": _schema("plan_id", "content_sha256", confirm="Only true publishes verified assets"),
    "studio.package": _schema("action", path="Shared root package", sha256="Expected package digest",
                              confirmation="Reviewed tag and digest for install"),
}


def _valid(schema, args):
    if (not isinstance(args, dict) or args.keys() - schema["properties"].keys()
            or set(schema["required"]) - args.keys()):
        return False
    for key, value in args.items():
        field = schema["properties"][key]
        if field["type"] == "array":
            if (not isinstance(value, list) or not value or not all(type(v) is str and v for v in value)
                    or len(set(value)) != len(value)):
                return False
        elif field["type"] == "integer":
            if type(value) is not int or value < 0:
                return False
        elif field["type"] == "boolean":
            if type(value) is not bool:
                return False
        elif field["type"] == "object":
            if not _valid(field, value):
                return False
        elif type(value) is not str or not value or ("enum" in field and value not in field["enum"]):
            return False
    return True


def _package(root, accounts, account, authorize, action, **params):
    from src.web.v0 import server_files
    from src.web.v0.errors import ApiError

    actor = (account["username"], account["created_at"])
    controller = getattr(accounts, "studio_update", None)
    loop = getattr(accounts, "service_loop", None)
    if not controller or not loop or not loop.is_running():
        raise ApiError("unavailable", "The service update controller is unavailable", status=503)

    def authorized():
        try:
            return bool(authorize())
        except ApiError:
            return False

    async def operate():
        if action == "status" and not params:
            return controller.status(actor)
        if action == "import" and "path" in params and set(params) <= {"path", "sha256"}:
            principal = SimpleNamespace(account=account, is_operator=True)
            return await server_files.portable(root, principal, actor, controller, params)
        if action == "install" and set(params) == {"confirmation"}:
            return controller.install(params["confirmation"], actor, authorized)
        raise ApiError("invalid_argument", "Invalid root package request")

    return asyncio.run_coroutine_threadsafe(operate(), loop).result()


def execute(root, accounts, account, command, args, *, authorize):
    from src.web.v0.errors import ApiError
    from .analysis import AnalysisError, Workspace
    from .analysis_export import extract_results
    from .assets import AssetError, managed
    from .libraries import adoption
    from .libraries.manifest import LibraryError
    from .updates import UpdateError

    if command not in SCHEMAS or not _valid(SCHEMAS[command], args):
        raise ApiError("invalid_argument", "Invalid command fields")
    actor = authorize()
    try:
        if command == "studio.package":
            return _package(root, accounts, actor, authorize, **args)
        if command == "asset.inventory":
            return managed.inventory(root, accounts, actor)
        if command in ("asset.generate", "asset.deploy"):
            operation = managed.generate if command == "asset.generate" else managed.deploy
            return operation(root, accounts, actor, **args, authorize=authorize)
        ws = Workspace(accounts.data_root, actor, root=root)
        if command == "capsule.receipts":
            from .capsules.receipts import listing
            return listing(ws, **args)
        if command == "capsule.save-record":
            from .workspace_io import location, publish
            path = location(ws, args["path"], personal=True)
            if path.suffix.lower() != ".json":
                raise AnalysisError("invalid_argument", "Choose a personal .json file")
            data = ws.export_record(args["capsule"], args["run"])["content"].encode("utf-8")
            return publish(ws, path, data, authorize)
        if command == "capsule.extract":
            return extract_results(ws, **args, authorize=authorize)
        if command == "library.review":
            result = adoption.review(ws, **args)
            authorize()
            return result
        operation = adoption.adopt if command == "library.adopt" else adoption.apply
        return operation(ws, accounts=accounts, **args, authorize=authorize)
    except (AnalysisError, AssetError, LibraryError, UpdateError) as error:
        raise ApiError(error.code, error.code.replace("_", " ")) from None
    except FileExistsError:
        raise ApiError("output_conflict", "A workspace file already exists", status=409) from None
    except FileNotFoundError:
        raise ApiError("path_not_found", "Workspace material not found", status=404) from None
    except (OSError, ValueError, KeyError, OverflowError, RecursionError):
        raise ApiError("invalid_material", "Invalid or unavailable workspace material") from None
