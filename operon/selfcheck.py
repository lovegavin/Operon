"""Read-only installation self-check (design D43).

The check never repairs, never writes and never starts a service.  It reports
one finding per check and returns exit code 2 when any required check is
broken, so an installer or an agent can tell "healthy" from "needs repair"
without guessing from log output.
"""

from __future__ import annotations

import json
import os
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any
from packaging.version import InvalidVersion, Version

from . import __version__, installation
from .assets.plan import PLAN_DIR, load_plan
from .assets.store import AssetStore
from .version import APP_VERSION, FROZEN_PROTOCOLS, PROTOCOL_REVISION
from operon_sdk.protocol import PROTOCOL_VERSION

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
_AUTO = object()
_FREEZE = re.compile(r"Freeze version:\s*\*\*([^*]+)\*\*")
_FROZEN_LINE = re.compile(r"frozen at ([0-9][0-9A-Za-z.+-]*)")
_INDEX_SCHEMA = "asset-index/1"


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
        return json.loads(path.read_text(encoding="utf-8")), None
    except OSError as error:
        return None, f"cannot read {path}: {error}"
    except ValueError as error:
        return None, f"invalid JSON in {path}: {error}"


def _installation_check(root: Path, stable: Path | None) -> list[dict[str, Any]]:
    if stable is None:
        return [_finding("installation", "skipped",
                         detail="source checkout has no installation record to check")]
    path = stable / "installation.json"
    if not path.is_file():
        return [_finding("installation", "broken", path=path, expected="installation.json",
                         actual="missing", repairable=True)]
    value, error = _load_json(path)
    if error:
        return [_finding("installation", "broken", path=path, actual=error, repairable=True)]
    if not isinstance(value, dict):
        return [_finding("installation", "broken", path=path, actual="not a JSON object",
                         repairable=True)]
    if "schema_version" not in value:
        return [_finding("installation", "broken", path=path, expected="schema_version",
                         actual="missing", repairable=True)]
    if value.get("isolated") is True:
        try:
            installation.profile_id(root)
        except ValueError as error:
            return [_finding("installation", "broken", path=path, actual=str(error), repairable=True)]
    return [_finding("installation", "ok", path=path,
                     detail=f"schema_version={value.get('schema_version')}")]


def _assets_check(root: Path, stable: Path | None, assets_root: Path | None) -> list[dict[str, Any]]:
    path = assets_root or (stable / "assets" if stable is not None else AssetStore.default_root(root))
    if not path.exists():
        return [_finding("assets", "skipped", path=path, detail="asset store is not installed")]
    if not path.is_dir():
        return [_finding("assets", "broken", path=path, expected="directory", actual="not a directory")]
    try:
        next(path.iterdir(), None)
    except OSError as error:
        return [_finding("assets", "broken", path=path, actual=str(error), repairable=True)]

    findings: list[dict[str, Any]] = []
    index_path = path / "index.json"
    if index_path.exists():
        value, error = _load_json(index_path)
        if error:
            findings.append(_finding("assets.index", "broken", path=index_path, actual=error))
        elif (not isinstance(value, dict) or value.get("schema") != _INDEX_SCHEMA
              or not isinstance(value.get("entries"), dict)):
            findings.append(_finding("assets.index", "broken", path=index_path,
                                     expected=_INDEX_SCHEMA, actual="invalid asset index"))
        else:
            findings.append(_finding("assets.index", "ok", path=index_path,
                                     detail=f"{len(value['entries'])} entries"))
    if not findings:
        findings.append(_finding("assets.index", "ok", path=index_path, detail="absent; empty store"))

    plans = path / PLAN_DIR
    if plans.is_dir():
        broken = []
        for plan_path in sorted(plans.glob("*.json")):
            try:
                load_plan(plan_path)
            except Exception as error:  # plan validation raises AssetError
                broken.append(f"{plan_path.name}: {error}")
        if broken:
            findings.append(_finding("assets.plans", "broken", path=plans,
                                     actual="; ".join(broken), detail="corrupt asset plan records"))
        else:
            findings.append(_finding("assets.plans", "ok", path=plans,
                                     detail=f"{len(list(plans.glob('*.json')))} plans"))
    if not any(item["status"] == "broken" for item in findings):
        findings.insert(0, _finding("assets", "ok", path=path))
    return findings


def _bundle_finding(path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if len({name.casefold() for name in names}) != len(names):
                raise ValueError("duplicate archive entries")
            for name in names:
                parts = PurePosixPath(name).parts
                if (not parts or name.startswith("/") or "\\" in name or ":" in name
                        or any(part in {".", ".."} or part.endswith((".", " ")) for part in parts)):
                    raise ValueError(f"unsafe archive path: {name}")
            document = json.loads(archive.read("library.json"))
        if not isinstance(document, dict) or document.get("format") != "operon.library":
            raise ValueError("library.json does not declare an operon.library bundle")
        if document.get("protocol_version") != PROTOCOL_VERSION:
            raise ValueError(f"bundle protocol_version must be {PROTOCOL_VERSION}")
        version = str(document.get("version"))
        minimum = str(document.get("minimum_application"))
        Version(version)
        Version(minimum)
        files, packages = document.get("files"), document.get("packages")
        if not isinstance(files, dict) or not isinstance(packages, list) or not packages:
            raise ValueError("library manifest has no packages")
        if set(names) != {"library.json", *files}:
            raise ValueError("archive contents differ from the manifest")
        if Version(minimum) > Version(APP_VERSION):
            raise ValueError(f"bundle needs Operon {minimum}, this is {APP_VERSION}")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        return _finding("library.bundle", "broken", path=path, actual=str(error), repairable=True)
    return _finding("library.bundle", "ok", path=path,
                    detail=f"Operon library {version}, {len(packages)} packages")


def _find_bundles(*directories: Path | None) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for directory in directories:
        if directory is None or not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.operon-library.zip")):
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)
    return found


def _seed_check(root: Path, stable: Path | None) -> dict[str, Any] | None:
    for seed in (root / "library" / "seed", stable / "library" / "seed" if stable else None):
        if seed is None or not (seed / "operator_index.json").is_file():
            continue
        operators, error = _load_json(seed / "operator_index.json")
        if error or not isinstance(operators, list) or not operators:
            return _finding("library.seed", "broken", path=seed / "operator_index.json",
                            actual=error or "not a non-empty list")
        readers, error = _load_json(seed / "reader_index.json")
        if error or not isinstance(readers, list):
            return _finding("library.seed", "broken", path=seed / "reader_index.json",
                            actual=error or "not a list")
        packages, error = _load_json(seed / "operon" / "builtin_packages.json")
        if error or not isinstance(packages, dict) or not isinstance(packages.get("packages"), list):
            return _finding("library.seed", "broken", path=seed / "operon" / "builtin_packages.json",
                            actual=error or "invalid package manifest")
        return _finding("library.seed", "ok", path=seed,
                        detail=f"{len(operators)} operators, {len(readers)} readers")
    return None


def _library_check(root: Path, stable: Path | None, bundle: Path | None) -> list[dict[str, Any]]:
    candidates = [bundle] if bundle is not None else _find_bundles(
        root / "build" / "packages",
        stable / "library" if stable else None,
        root / "library" / "base",
        root / "library",
    )
    findings = [_bundle_finding(path) for path in candidates]
    if any(item["status"] == "broken" for item in findings):
        return findings
    if findings:
        return findings
    seed = _seed_check(root, stable)
    if seed is not None:
        return [seed]
    registry = (stable / "library" / "registry.json") if stable else None
    if registry is not None and registry.is_file():
        value, error = _load_json(registry)
        if error or not isinstance(value, dict):
            return [_finding("library.registry", "broken", path=registry, actual=error or "not an object")]
        return [_finding("library.registry", "ok", path=registry)]
    return [_finding("library", "broken", expected="library bundle or seed",
                     actual="none found", repairable=True)]


def _version_check(root: Path, stable: Path | None) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if not isinstance(__version__, str) or not __version__ or __version__.startswith("0.0.0"):
        findings.append(_finding("version", "degraded", expected=APP_VERSION, actual=__version__,
                                 detail="package version is unknown in this environment"))
    elif __version__ != APP_VERSION:
        findings.append(_finding("version", "broken", expected=APP_VERSION, actual=__version__,
                                 detail="operon.__version__ disagrees with operon/version.py"))
    else:
        findings.append(_finding("version", "ok", expected=APP_VERSION, actual=__version__))
    release = (stable / "library" / "release.json") if stable else root / "library" / "release.json"
    if release.is_file():
        value, error = _load_json(release)
        if error or not isinstance(value, dict):
            findings.append(_finding("version.library", "broken", path=release,
                                     actual=error or "not an object"))
        else:
            try:
                minimum = Version(str(value.get("minimum_application")))
                built = str(value.get("build_application"))
                Version(built)
                Version(str(value.get("version")))
            except (InvalidVersion, TypeError) as error:
                findings.append(_finding("version.library", "broken", path=release, actual=str(error)))
            else:
                if minimum > Version(APP_VERSION):
                    findings.append(_finding("version.library", "broken", path=release,
                                             expected=f"<= {APP_VERSION}", actual=str(minimum)))
                elif built != APP_VERSION:
                    findings.append(_finding("version.library", "degraded", path=release,
                                             expected=APP_VERSION, actual=built,
                                             detail="bundled library was built for another application version"))
                else:
                    findings.append(_finding("version.library", "ok", path=release,
                                             detail=f"library {value.get('version')} built for {built}"))
    return findings


def _protocol_check(root: Path, docs: Path | None = None) -> list[dict[str, Any]]:
    directory = docs or root / "docs" / "design" / "protocols"
    status = directory / "PROTOCOL-STATUS.md"
    if not status.is_file():
        return [_finding("protocol", "skipped", path=status,
                         detail="protocol documentation is not shipped in this layout")]
    text = status.read_text(encoding="utf-8", errors="replace")
    match = _FREEZE.search(text)
    if match is None:
        return [_finding("protocol", "broken", path=status, expected="Freeze version",
                         actual="missing")]
    declared = match.group(1).strip()
    if declared != PROTOCOL_REVISION:
        return [_finding("protocol", "broken", path=status, expected=PROTOCOL_REVISION,
                         actual=declared, repairable=True)]
    missing, wrong = [], []
    for name in FROZEN_PROTOCOLS:
        document = directory / name
        if not document.is_file():
            missing.append(name)
            continue
        body = document.read_text(encoding="utf-8", errors="replace")
        found = _FROZEN_LINE.search(body)
        if found is None or found.group(1) != PROTOCOL_REVISION:
            wrong.append(name)
    if missing or wrong:
        return [_finding("protocol", "broken", path=directory,
                         actual={"missing": missing, "wrong_revision": wrong},
                         expected=list(FROZEN_PROTOCOLS))]
    return [_finding("protocol", "ok", path=status, detail=f"frozen at {declared}")]


def run(code_root: str | os.PathLike[str] | None = None, *, stable_root: Any = _AUTO,
        assets_root: str | os.PathLike[str] | None = None,
        bundle: str | os.PathLike[str] | None = None,
        docs_root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Collect read-only findings; never writes to the installation."""
    root = Path(code_root or DEFAULT_ROOT).resolve()
    if stable_root is _AUTO:
        stable = installation.stable_root(root)
    else:
        stable = Path(stable_root).resolve() if stable_root else None
    assets = Path(assets_root).resolve() if assets_root else None
    library_bundle = Path(bundle).resolve() if bundle else None
    docs = Path(docs_root).resolve() if docs_root else None

    findings: list[dict[str, Any]] = []
    findings += _installation_check(root, stable)
    findings += _assets_check(root, stable, assets)
    findings += _library_check(root, stable, library_bundle)
    findings += _version_check(root, stable)
    findings += _protocol_check(root, docs)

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
