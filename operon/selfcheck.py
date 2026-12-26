"""Read-only installation checks for docs/protocol/{operator-library,capsule-run}.md."""

from __future__ import annotations

import ast
from base64 import urlsafe_b64encode
import csv
import hashlib
from importlib import metadata
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Any

from . import __version__, installation, paths, read_declared_version
from .assets import AssetError, blob_store
from .assets.manifest import strict_loads
from .assets.plan import ASSET_PLAN_DIR, PLAN_DIR, load_any_plan
from .assets.index import INDEX_SCHEMA
from .version import APP_VERSION, DATA_SCHEMA

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
_AUTO = object()


def _finding(check: str, status: str, *, path: Any = None, expected: Any = None,
             actual: Any = None, detail: str | None = None, repairable: bool = False) -> dict[str, Any]:
    finding = {"check": check, "status": status, "repairable": bool(repairable)}
    if path is not None:
        finding["path"] = str(path)
    if expected is not None:
        finding["expected"] = expected
    if actual is not None:
        finding["actual"] = actual
    if detail:
        finding["detail"] = detail
    return finding


def _load_json(path: Path) -> tuple[Any | None, str | None]:
    try:
        return strict_loads(path.read_bytes()), None
    except OSError as error:
        return None, f"cannot read {path}: {error}"
    except (AssetError, ValueError, RecursionError) as error:
        return None, f"invalid JSON in {path}: {error}"


def _record(path: Path) -> dict:
    value, error = _load_json(path)
    if error or not isinstance(value, dict):
        raise ValueError(error or f"{path} is not a JSON object")
    return value


def _server(root: Path, owner: Path):
    """Resolve an active scripts/install_server.py release without invoking its launcher."""
    path = owner / "installation.json"
    stable = None
    try:
        installed = _record(path)
        current = _record(owner / "current.json")
        for record in (installed, current):
            if (record.get("schema") != "installation/1" or record.get("product") != "operon"
                    or record.get("version") != APP_VERSION or type(record.get("build")) is not int
                    or record["build"] < 0):
                raise ValueError("unexpected server installation identity")
        # installation.json retains the initial build across upgrades and rollback.
        build = current["build"]
        selected = owner / "releases" / str(build)
        if root not in (owner, selected) or selected.resolve() != selected:
            raise ValueError("not the active server release")
        root = selected
        if (root / "operon/__build__.py").read_text(encoding="utf-8").strip() != f"BUILD = {build}":
            raise ValueError("application build disagrees with current.json")
        data = Path(installed["data_root"])
        home = data.parent if data.name == "data" else data
        if (not data.is_absolute() or Path(installed["install_root"]) != owner
                or Path(installed["root_dir"]) != home or Path(installed["secrets_root"]) != home / "secrets"):
            raise ValueError("inconsistent installation paths")
        if (_record(data / "root/root.json").get("schema") != DATA_SCHEMA
                or not re.fullmatch("[0-9a-f]{64}", (data / "root_id").read_text(encoding="utf-8").strip())):
            raise ValueError("invalid root identity")
        stable = data
    except (KeyError, TypeError, OSError, ValueError, RuntimeError) as error:
        return root, stable, _finding("installation", "broken", path=path, actual=str(error), repairable=True)
    return root, stable, _finding("installation", "ok", path=path, detail=f"active build {build}")


def _installation_check(root: Path, stable: Path | None) -> dict:
    locator = installation.isolated_root(root)
    if stable is None and locator is None:
        return _finding("installation", "skipped", detail="no managed installation record")
    path = stable / "installation.json" if stable is not None else locator / "operon-install.json"
    try:
        value = _record(path)
        if locator is not None or value.get("isolated") is True:
            installation.profile_namespace(root)
            installation.home_root(root)
            installation.workspace_root(root)
            if "current" in value and (locator is None or (locator / value["current"]).resolve() != root):
                raise ValueError("not the selected application directory")
        elif type(value.get("schema_version")) is not int or value["schema_version"] != 1:
            raise ValueError("invalid installation schema")
    except (OSError, TypeError, ValueError, RuntimeError) as error:
        return _finding("installation", "broken", path=path, actual=str(error), repairable=True)
    return _finding("installation", "ok", path=path)


def _assets_check(root: Path, stable: Path | None, assets_root: Path | None) -> list[dict[str, Any]]:
    if assets_root is not None:
        path = assets_root
    elif stable is not None:
        path = stable / "assets"
    elif root == DEFAULT_ROOT:
        path = paths.assets_dir(paths.default_root())
    else:
        return [_finding("assets", "skipped", detail="no workspace selected for this installation")]
    try:
        if path.is_symlink() or path.resolve() != path.absolute():
            return [_finding("assets", "broken", path=path, actual="unexpected asset path link")]
    except (OSError, RuntimeError) as error:
        return [_finding("assets", "broken", path=path, actual=str(error))]
    if not path.exists():
        return [_finding("assets", "skipped", path=path, detail="asset store is not installed")]
    if not path.is_dir():
        return [_finding("assets", "broken", path=path, expected="directory", actual="not a directory")]
    try:
        next(path.iterdir(), None)
    except OSError as error:
        return [_finding("assets", "broken", path=path, actual=str(error), repairable=True)]

    findings: list[dict[str, Any]] = []
    if path.name == "assets":
        store = path / "store.json"
        try:
            records = blob_store._load_store(path.parent)["assets"]
            for row in records:
                blob_store.supply(path.parent, {"sha256": row["sha256"]}, None)
        except blob_store.BlobStoreError as error:
            findings.append(_finding("assets.store", "broken", path=store, actual=error.code, detail=error.message))
        else:
            findings.append(_finding("assets.store", "ok", path=store,
                                     detail=f"{len(records)} verified local assets"))
    index_path = path / "index.json"
    if index_path.exists():
        value, error = _load_json(index_path)
        if error:
            findings.append(_finding("assets.index", "broken", path=index_path, actual=error))
        elif (not isinstance(value, dict) or value.get("schema") != INDEX_SCHEMA
              or not isinstance(value.get("entries"), dict)):
            findings.append(_finding("assets.index", "broken", path=index_path,
                                     expected=INDEX_SCHEMA, actual="invalid asset index"))
        else:
            findings.append(_finding("assets.index", "ok", path=index_path,
                                     detail=f"{len(value['entries'])} entries"))
    if not findings:
        findings.append(_finding("assets.index", "ok", path=index_path, detail="absent; empty store"))

    plan_dirs = [path / ASSET_PLAN_DIR, path / PLAN_DIR]
    if path.name == "assets":
        plan_dirs.extend((path.parent / ASSET_PLAN_DIR, path.parent / PLAN_DIR))
    plan_dirs = [directory for directory in plan_dirs if directory.is_dir()]
    if plan_dirs:
        plan_paths = [plan_path for directory in plan_dirs
                      for plan_path in sorted(directory.glob("*.json"))]
        broken = []
        for plan_path in plan_paths:
            try:
                if plan_path.resolve() != plan_path.absolute():
                    raise ValueError("unexpected asset plan link")
                load_any_plan(plan_path)
            except Exception as error:  # plan validation raises AssetError
                broken.append(f"{plan_path.name}: {error}")
        if broken:
            findings.append(_finding("assets.plans", "broken", path=plan_dirs[0],
                                     actual="; ".join(broken), detail="corrupt asset plan records"))
        else:
            findings.append(_finding("assets.plans", "ok", path=plan_dirs[0],
                                     detail=f"{len(plan_paths)} plans"))
    if not any(item["status"] == "broken" for item in findings):
        findings.insert(0, _finding("assets", "ok", path=path))
    return findings


def _interpreter_check(root: Path) -> dict:
    # Do not import code from a caller-supplied tree, start workers or run a sample.
    required = {
        "capsules/interpreter.py": {"check_trusted", "execute", "verify_record"},
        "capsules/frozen.py": {"freeze", "verify"},
        "capsules/sources.py": {"collect", "check_imports"},
        "graphs/bindings.py": {"validate_declaration", "normalize"},
    }
    path = root / "operon/capsules/interpreter.py"
    try:
        # An installed wheel also has file digests. Source checkouts and
        # server releases have no distribution record at the application root.
        info = next(root.glob("operon_studio-*.dist-info"), None)
        wheel = metadata.Distribution.at(info) if info else None
        recorded = {item.as_posix(): item.hash for item in wheel.files or ()} if wheel else {}
        for name, functions in required.items():
            path = root / "operon" / name
            if not path.is_file() or path.resolve() != path:
                raise ValueError("expected an embedded application file")
            data = path.read_bytes()
            if wheel is not None:
                entry = recorded.get(f"operon/{name}")
                digest = urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
                if not entry or entry.mode != "sha256" or entry.value != digest:
                    raise ValueError("file differs from the installed application wheel")
            source = ast.parse(data, str(path))
            compile(source, str(path), "exec", dont_inherit=True)
            missing = functions - {node.name for node in source.body if isinstance(node, ast.FunctionDef)}
            if missing:
                raise ValueError(f"missing functions: {', '.join(sorted(missing))}")
    except (OSError, SyntaxError, TypeError, ValueError, RuntimeError, OverflowError, csv.Error) as error:
        return _finding("interpreter", "broken", path=path, actual=str(error), repairable=True)
    return _finding("interpreter", "ok", path=root / "operon/capsules/interpreter.py",
                    detail="Embedded interpreter and frozen plan verification entry points present")


def _library_check(root: Path) -> dict:
    tables = root / "library/tables"
    try:
        from .analysis import table_library

        catalog = table_library(tables)
    except (ImportError, SyntaxError, OSError, ValueError, RuntimeError) as error:
        return _finding("table_library", "broken", path=tables, actual=str(error), repairable=True)
    state = catalog["state"]
    # pip may leave an empty directory after uninstall. Keep the exact
    # catalog state while reporting the same capabilities as an absent library.
    try:
        empty = state == "incomplete" and not catalog["operators"] and not any(tables.iterdir())
    except OSError:
        empty = False
    if state == "absent" or empty:
        status = "degraded"
        detail = "No table operators installed. Existing frozen capsules do not require the library."
    elif state == "ready":
        status = "ok"
        detail = f"{len(catalog['operators'])} installed table operators verified"
    else:
        status = "broken"
        detail = f"Missing: {catalog['missing']}. Invalid: {catalog['invalid']}."
    return _finding("table_library", status, path=tables, actual=catalog,
                    detail=detail, repairable=state != "ready")


def _bundle_finding(path: Path) -> dict:
    try:
        from .table_wheel import verified

        files = verified(path)
    except (OSError, ImportError, SyntaxError, TypeError, KeyError, ValueError, RuntimeError,
            zipfile.BadZipFile) as error:
        return _finding("library.bundle", "broken", path=path, actual=str(error), repairable=True)
    identities = {member.split("/", 1)[0] for member in files}
    return _finding("library.bundle", "ok", path=path,
                    detail=f"Candidate table wheel contains {len(identities)} verified operators")


def _version_check(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if not isinstance(__version__, str) or not __version__ or __version__.endswith("+unknown"):
        findings.append(_finding("version", "degraded", expected=APP_VERSION, actual=__version__,
                                 detail="package version is unknown in this environment"))
    elif __version__ != APP_VERSION:
        findings.append(_finding("version", "broken", expected=APP_VERSION, actual=__version__,
                                 detail="operon.__version__ disagrees with operon/version.py"))
    else:
        findings.append(_finding("version", "ok", expected=APP_VERSION, actual=__version__))
    try:
        marker = root / "operon/_version.txt"
        if (root / "pyproject.toml").is_file():
            version = read_declared_version(root / "pyproject.toml")
        elif marker.is_file():
            version = marker.read_text(encoding="utf-8").strip()
        else:
            records = root.glob("operon_studio-*.dist-info")
            versions = [metadata.Distribution.at(item).version for item in records]
            version = versions[0] if len(versions) == 1 else None
    except (OSError, ValueError, KeyError) as error:
        version = str(error)
    findings.append(_finding("version.installation", "ok" if version == APP_VERSION else "broken",
                             path=root, expected=APP_VERSION, actual=version or "missing or ambiguous"))
    return findings


def run(code_root: str | os.PathLike[str] | None = None, *, stable_root: Any = _AUTO,
        assets_root: str | os.PathLike[str] | None = None,
        bundle: str | os.PathLike[str] | None = None,
        docs_root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Collect read-only findings; never writes to the installation."""
    root = Path(code_root or DEFAULT_ROOT).resolve()
    if root.parent.name == "releases" and root.name.isdecimal():
        root, stable, identity = _server(root, root.parent.parent)
    elif (root / "current.json").is_file() or (root / "releases").is_dir():
        root, stable, identity = _server(root, root)
    else:
        stable = installation.stable_root(root) if stable_root is _AUTO else (
            Path(stable_root).resolve() if stable_root else None)
        identity = _installation_check(root, stable)
    assets = Path(assets_root).absolute() if assets_root else None
    findings = [identity, _interpreter_check(root), _library_check(root)]
    if bundle is not None:
        findings.append(_bundle_finding(Path(bundle).absolute()))
    findings += _assets_check(root, stable, assets)
    findings += _version_check(root)

    broken = any(item["status"] == "broken" for item in findings)
    degraded = any(item["status"] == "degraded" for item in findings)
    return {
        "schema": "operon.selfcheck/1",
        "status": "broken" if broken else "degraded" if degraded else "ok",
        "root": str(root),
        "stable_root": str(stable) if stable else None,
        "findings": findings,
    }


def render(report: dict[str, Any]) -> str:
    lines = [f"Operon selfcheck: {report['status']}", f"root: {report['root']}"]
    for item in report["findings"]:
        label = item["status"].upper()
        line = f"  {label:<9} {item['check']}"
        if item.get("path"):
            line += f" ({item['path']})"
        lines.append(line)
        if item.get("detail"):
            lines.append(f"            {item['detail']}")
        elif item["status"] == "broken":
            lines.append(f"            expected {item.get('expected')!r}, got {item.get('actual')!r}")
    broken = sum(1 for item in report["findings"] if item["status"] == "broken")
    lines.append(f"Result: {report['status']} ({broken} broken)")
    return "\n".join(lines)


def exit_code(report: dict[str, Any]) -> int:
    return 2 if report.get("status") == "broken" else 0


def cli(json_output: bool = False, code_root: str | os.PathLike[str] | None = None,
        stable_root: str | os.PathLike[str] | None = None) -> int:
    report = run(code_root, stable_root=_AUTO if stable_root is None else stable_root)
    if json_output:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render(report))
    return exit_code(report)
