"""Reference Python slot interpreter for Operon 1.0.0 (slot-interpreter/1).

The reference slot is a generic Python interpreter bundled with the root
installation.  It resolves the operator declaration from the installed
library named in the request, imports the operator entry from the library
payload and invokes it inside this fresh per-step process.
"""
from __future__ import annotations

import importlib
import inspect
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any

# The library payload is integrity-checked byte-for-byte.  Importing an
# operator must not add __pycache__ files to it, or a later list/update would
# see a changed payload and reject the installed library.
sys.dont_write_bytecode = True

SCHEMA = "slot-interpreter/1"


def adapter(request: dict[str, Any]) -> dict[str, Any]:
    """Adapter entry named by slot-manifest capabilities ["*"]."""
    return execute(request)


def _libraries_root() -> Path:
    value = os.environ.get("OPERON_LIBRARIES_ROOT")
    if not value:
        raise RuntimeError("OPERON_LIBRARIES_ROOT is not set")
    return Path(value)


def _installed_payload(root: Path, operator: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    library = str(operator.get("library") or "")
    version = str(operator.get("version") or "")
    if not library or not version:
        raise ValueError("operator request must name library and version")
    base = root / library / version / "operon_library" / library
    manifest_path = base / "library.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"installed library payload missing: {manifest_path}")
    return base, json.loads(manifest_path.read_text(encoding="utf-8"))


def _split_entry(value: str) -> tuple[str, str]:
    text = value.strip()
    if ":" in text:
        module, _, attribute = text.partition(":")
    else:
        module, _, attribute = text.rpartition(".")
    if not module or not attribute:
        raise ValueError(f"invalid operator entry: {value!r}")
    return module, attribute


def _find_operator(manifest: dict[str, Any], operator_id: str) -> dict[str, Any]:
    for item in manifest.get("operators") or []:
        if item.get("id") == operator_id:
            return item
    raise LookupError(f"operator {operator_id!r} is not declared in installed library")


def _call_legacy_step(
    target: Any,
    context: dict[str, Any],
    params: dict[str, Any],
    declaration_name: str | None,
) -> Any:
    """Run a legacy seed ``Step`` through the runtime's own context.

    Installed operator libraries built from the seed store their entry as a
    ``src.task.step.base.Step`` subclass.  That protocol is intentionally not
    callable: the runtime instantiates it, assigns ``step_params`` on a
    task-scoped context, calls ``run(ctx, inputs)`` and then ``export(ctx)``.
    The generic slot request has no forms yet, so this bridge supports the
    zero-input Step operators used by the standalone slot path.
    """
    if context.get("prior_outputs"):
        raise ValueError("legacy Step operators with prior outputs are not supported by this slot yet")
    from src.task.context import Context

    temporary = (context.get("env") or {}).get("tmp")
    if not temporary:
        raise RuntimeError("slot context did not provide a temporary directory")
    task_dir = Path(str(temporary))
    task_dir.mkdir(parents=True, exist_ok=True)
    ctx = Context(task_dir, {"params": dict(params)})
    if declaration_name:
        target.name = declaration_name
    ctx.step_params = dict(params)
    target.run(ctx, [])
    exported = target.export(ctx)
    if not isinstance(exported, dict):
        raise TypeError("legacy Step export() must return an object")
    return {"outputs": exported, "artifacts": [], "console": ""}


def _call(
    entry: Any,
    context: dict[str, Any],
    params: dict[str, Any],
    declaration_name: str | None = None,
) -> Any:
    target = entry
    if inspect.isclass(target):
        target = target()
    if not callable(target):
        if callable(getattr(target, "run", None)) and callable(getattr(target, "export", None)):
            return _call_legacy_step(target, context, params, declaration_name)
        raise TypeError("operator entry is not callable")
    try:
        signature = inspect.signature(target)
    except (TypeError, ValueError):
        return target(context, params)
    try:
        signature.bind(context, params)
    except TypeError:
        try:
            signature.bind(context)
        except TypeError:
            return target(params)
        return target(context)
    return target(context, params)


def execute(request: dict[str, Any]) -> dict[str, Any]:
    operator = request.get("operator") or {}
    if not isinstance(operator, dict):
        raise ValueError("operator must be an object")
    params = request.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError("params must be an object")
    payload_root, manifest = _installed_payload(_libraries_root(), operator)
    declaration = _find_operator(manifest, str(operator.get("name") or ""))
    module_name, attribute = _split_entry(str(declaration.get("entry") or ""))
    context = {
        "library": operator,
        "assets": request.get("assets") or [],
        "prior_outputs": (request.get("context") or {}).get("prior_outputs") or {},
        "env": request.get("env") or {},
        "request_id": request.get("request_id"),
    }
    sys.path.insert(0, str(payload_root))
    try:
        module = importlib.import_module(module_name)
        entry = getattr(module, attribute)
        returned = _call(entry, context, params, str(declaration.get("id") or ""))
    finally:
        sys.path.pop(0)
    if returned is None:
        outputs: dict[str, Any] = {}
        artifacts: list[Any] = []
        console = ""
    elif isinstance(returned, dict) and ("outputs" in returned or "artifacts" in returned or "console" in returned):
        outputs = returned.get("outputs") or {}
        artifacts = returned.get("artifacts") or []
        console = str(returned.get("console") or "")
        if not isinstance(outputs, dict) or not isinstance(artifacts, list):
            raise TypeError("operator outputs/artifacts have invalid shapes")
    else:
        outputs = {"result": returned}
        artifacts = []
        console = ""
    json.dumps({"outputs": outputs, "artifacts": artifacts})
    return {"outputs": outputs, "artifacts": artifacts, "console": console}


def _error(request_id: Any, code: str, message: str) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "request_id": request_id,
        "status": "error",
        "error": {"code": code, "message": message},
    }


def main() -> int:
    raw = sys.stdin.readline()
    if not raw.strip():
        print(json.dumps(_error(None, "slot_protocol_invalid", "empty request")))
        return 0
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as error:
        print(json.dumps(_error(None, "slot_protocol_invalid", str(error))))
        return 0
    if not isinstance(request, dict):
        print(json.dumps(_error(None, "slot_protocol_invalid", "request must be a JSON object")))
        return 0
    request_id = request.get("request_id")
    if request.get("schema") != SCHEMA:
        print(json.dumps(_error(request_id, "slot_protocol_invalid", "request schema must be slot-interpreter/1")))
        return 0
    try:
        result = adapter(request)
        response = {"schema": SCHEMA, "request_id": request_id, "status": "ok"}
        response.update(result)
    except Exception as error:  # operator/library failures become protocol errors
        sys.stderr.write(traceback.format_exc())
        response = _error(request_id, "operator_failed", f"{type(error).__name__}: {error}")
    print(json.dumps(response, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
