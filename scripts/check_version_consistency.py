#!/usr/bin/env python3
"""Verify the one product version every active Operon 1.0.0 surface declares.

``operon/version.py`` is the single source of the product version.  Packaging
scripts derive artefact names from it (or are checked to carry the same
literal); Studio, the desktop shell, the seed library, the reference slot and
the current documentation must all agree.

Exit status 0 means every active surface carries the same product version.
``--strict`` also rejects a stale ``0.0.0`` product-version literal on an
active surface and verifies the current documentation paths exist.  Historical
evidence under docs/HANDOVER, docs/archive, docs/e2e-evidence and
docs/design/protocols is out of scope: it records what happened and is not
rewritten.  Protocol identifiers are namespaced (``name/1``); the deprecated
pre-0.0.0 protocol revision is not part of the current identity.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from operon import version as product_version  # noqa: E402

_STALE = re.compile(r"(?<![\d.])0\.0\.0(?![\d.])")
_VERSION_LINE = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
_TITLE = re.compile(r"<title>Operon ([^<]+)</title>")
_CSHARP_VERSION = re.compile(r'<Version>([^<]+)</Version>')

_HISTORICAL_DOC_PREFIXES = (
    "docs/HANDOVER",
    "docs/archive",
    "docs/e2e-evidence",
    "docs/design/protocols",
)
_DEFAULT_STRICT_DIRS = ("operon", "src", "slots/python", "scripts/windows_setup", "library/seed")
_STRICT_DIRS = _DEFAULT_STRICT_DIRS
_STRICT_DOC_FILES = (
    "docs/README.md",
    "docs/design/OPERON-1.0.0-GOALS.md",
    "docs/design/OPERON-MODEL-1.0.0.md",
    "docs/design/OPERON-POOLS-1.0.0.md",
    "docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md",
    "docs/design/PROJECT-INDEX.md",
    "docs/design/COMMAND-CATALOG.md",
    "docs/design/WEB-ACCESS-2026-12-11.md",
    "docs/user/TRIAL-GUIDE-1.0.0.md",
    "docs/user/QUICKSTART-ZH-1.0.0.md",
    "docs/user/RELEASE-NOTES-1.0.0.md",
    "docs/user/GATEWAY-AND-ASSETS-1.0.0.md",
    "docs/user/DB-ASSETS.md",
    "docs/RELEASE-NOTES-1.0.0.md",
    "README.md",
    "README.zh.md",
    "AGENTS.md",
    "QUICKSTART.md",
    "QUICKSTART.zh.md",
    ".gitignore",
)
_REQUIRED_DOCS = (
    "docs/design/OPERON-1.0.0-GOALS.md",
    "docs/design/OPERON-MODEL-1.0.0.md",
    "docs/design/OPERON-POOLS-1.0.0.md",
    "docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md",
    "docs/design/PROJECT-INDEX.md",
    "docs/design/COMMAND-CATALOG.md",
    "docs/user/TRIAL-GUIDE-1.0.0.md",
    "docs/user/QUICKSTART-ZH-1.0.0.md",
    "docs/user/RELEASE-NOTES-1.0.0.md",
    "docs/user/GATEWAY-AND-ASSETS-1.0.0.md",
    "docs/RELEASE-NOTES-1.0.0.md",
    "docs/README.md",
)
_OLD_DOCS = (
    "docs/design/OPERON-0.0.0-GOALS.md",
    "docs/design/OPERON-0.0.0-MODEL.md",
    "docs/design/OPERON-MODEL-0.0.0.md",
    "docs/design/OPERON-POOLS-0.0.0.md",
    "docs/design/REMOTE-EXECUTION-MODEL-0.0.0.md",
    "docs/user/TRIAL-GUIDE-0.0.0.md",
    "docs/user/QUICKSTART-ZH-0.0.0.md",
    "docs/user/RELEASE-NOTES-0.0.0.md",
    "docs/user/GATEWAY-AND-ASSETS-0.0.0.md",
    "docs/RELEASE-NOTES-0.0.0.md",
)

_STRICT_SUFFIXES = {
    ".py", ".js", ".mjs", ".ts", ".tsx", ".html", ".css", ".json", ".md",
    ".toml", ".ps1", ".sh", ".txt", ".yml", ".yaml", ".cs", ".csproj",
}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""



def _strict_roots(root: Path) -> tuple[str, ...]:
    """Read the guarded source roots from [tool.operon-version-guard] in pyproject.toml."""
    try:
        document = tomllib.loads(_read(root / "pyproject.toml"))
    except tomllib.TOMLDecodeError:
        return _DEFAULT_STRICT_DIRS
    table = (document.get("tool") or {}).get("operon-version-guard")
    if not isinstance(table, dict) or "roots" not in table:
        return _DEFAULT_STRICT_DIRS
    roots = table["roots"]
    if not isinstance(roots, list) or not roots or not all(isinstance(item, str) and item for item in roots):
        raise SystemExit("pyproject.toml [tool.operon-version-guard].roots must be a non-empty list of directories")
    if any(Path(item).is_absolute() or ".." in Path(item).parts for item in roots):
        raise SystemExit("pyproject.toml [tool.operon-version-guard].roots must stay inside the repository")
    return tuple(roots)


def _strict_exemptions(root: Path) -> tuple[str, ...]:
    """Read explicit repository-relative file exemptions from the guard config."""
    try:
        document = tomllib.loads(_read(root / "pyproject.toml"))
    except tomllib.TOMLDecodeError:
        return ()
    table = (document.get("tool") or {}).get("operon-version-guard")
    if not isinstance(table, dict) or "exempt" not in table:
        return ()
    exempt = table["exempt"]
    if not isinstance(exempt, list) or not all(isinstance(item, str) and item for item in exempt):
        raise SystemExit("pyproject.toml [tool.operon-version-guard].exempt must be a list of repository-relative file paths")
    paths: list[str] = []
    for item in exempt:
        candidate = Path(item)
        if candidate.is_absolute() or ".." in candidate.parts or not candidate.parts or candidate.as_posix() in ("", "."):
            raise SystemExit("pyproject.toml [tool.operon-version-guard].exempt must stay inside the repository")
        if not (root / candidate).is_file():
            raise SystemExit(f"pyproject.toml [tool.operon-version-guard].exempt names a missing file: {item}")
        paths.append(candidate.as_posix())
    return tuple(paths)


def _match(pattern: str, text: str) -> str | None:
    found = re.search(pattern, text, re.MULTILINE)
    return found.group(1).strip() if found else None


def check(root: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (surface name, declared value) pairs and a list of problems."""
    expected = product_version.PRODUCT
    sources: list[tuple[str, str]] = []
    problems: list[str] = []

    def same(label: str, actual: object) -> None:
        sources.append((label, str(actual)))
        if actual != expected:
            problems.append(f"{label} is {actual!r}, expected {expected!r}")

    def require(condition: bool, message: str) -> None:
        if not condition:
            problems.append(message)

    require(bool(re.fullmatch(r"\d+\.\d+\.\d+", expected)) and not expected.endswith("+unknown"),
            f"operon.version.PRODUCT is not a released version: {expected!r}")

    same("pyproject.toml", _match(r'^version\s*=\s*"([^"]+)"', _read(root / "pyproject.toml")))
    try:
        slot = json.loads(_read(root / "slots" / "python" / "slot-manifest.json"))
    except ValueError:
        slot = {}
    if not isinstance(slot, dict):
        slot = {}
    slot_version = slot.get("version")
    require(isinstance(slot_version, str) and bool(re.fullmatch(r"\d+\.\d+\.\d+", slot_version)),
            f"slots/python/slot-manifest.json version is not a semantic version: {slot_version!r}")
    require(isinstance(slot_version, str) and slot_version.split(".", 1)[0] == "1",
            "slots/python/slot-manifest.json version must have protocol major 1")
    sources.append(("slots/python/slot-manifest.json version", str(slot_version)))
    same("operon.version.APP_VERSION", product_version.APP_VERSION)

    import operon

    same("operon.__version__", operon.__version__)

    status_text = _read(root / "src" / "web" / "v0" / "status.py")
    derived_status = "from operon.version import PRODUCT as PRODUCT_VERSION" in status_text
    require(derived_status, "src/web/v0/status.py must derive PRODUCT_VERSION from operon.version.PRODUCT")
    same("src/web/v0/status.py PRODUCT_VERSION", expected if derived_status else "drifted")

    index_text = _read(root / "src" / "web" / "v0" / "studio" / "index.html")
    same("Studio <title>", _match(r"<title>Operon ([^<]+)</title>", index_text))
    require(f'<span class="muted"> {expected}</span>' in index_text,
            "Studio header span does not display the product version")
    app_text = _read(root / "src" / "web" / "v0" / "studio" / "app.js")
    for needle in (
        f'row.version : "{expected}"',
        f"· Operon {expected}",
        f'version: "{expected}"',
        f'status.product?.version || "{expected}"',
        f'brandVersion.textContent = "{expected}"',
    ):
        require(needle in app_text, f"Studio app.js does not carry {needle!r}")

    program_text = _read(root / "desktop" / "v0" / "Program.cs")
    desktop_version = _match(r'internal const string Version = "([^"]+)"', program_text)
    same("desktop/v0/Program.cs", desktop_version)
    same("desktop/v0/OperonStudio.Desktop.csproj",
         _match(r"<Version>([^<]+)</Version>", _read(root / "desktop" / "v0" / "OperonStudio.Desktop.csproj")))

    release_py = _read(root / "scripts" / "package_release.py")
    require("from operon.version import DATA_SCHEMA, PRODUCT" in release_py,
            "scripts/package_release.py must import DATA_SCHEMA and PRODUCT from operon.version")
    require(not re.search(r'^PRODUCT\s*=\s*["\']', release_py, re.MULTILINE),
            "scripts/package_release.py must not declare its own PRODUCT literal")
    sources.append(("scripts/package_release.py", "operon.version.PRODUCT"))

    studio_py = _read(root / "scripts" / "package_studio.py")
    require("from operon.version import PRODUCT as VERSION" in studio_py,
            "scripts/package_studio.py must import PRODUCT as VERSION from operon.version")
    require(not re.search(r'^VERSION\s*=\s*["\']', studio_py, re.MULTILINE),
            "scripts/package_studio.py must not declare its own VERSION literal")
    sources.append(("scripts/package_studio.py", "operon.version.VERSION"))

    required_literals = {
        "scripts/build_platform_packages.py": [
            f"operon-{expected}-", f"studio-{expected}-",
            f"operon-{expected}-<build>-windows-x86_64.zip",
            f"operon-{expected}-<build>-linux-x86_64.tar.gz",
        ],
        "scripts/build_windows_setup.py": [
            f'operon-{expected}-", "studio-{expected}-',
            f"TRIAL-GUIDE-{expected}.md", f"QUICKSTART-ZH-{expected}.md",
            f"operon-{expected}-{{build}}-windows-x64-setup.exe",
            f"operon_library-operon-seed-{expected}-py3-none-any.whl",
        ],
        "scripts/build_release.sh": [
            f"operon-{expected}-$BUILD.zip", f"studio-{expected}-$BUILD.zip",
            f"operon-{expected}-$BUILD-linux-x86_64.tar.gz",
            f"operon-{expected}-$BUILD-windows-x64-setup.exe",
            f"operon-{expected}-$BUILD-windows-x86_64.zip",
            f"operon_library-operon-seed-{expected}-py3-none-any.whl",
            f"python-{slot_version}.opslot",
        ],
        "scripts/install_server.py": [f'PRODUCT = "{expected}"'],
        "scripts/install.ps1": [f"Operon {expected}"],
        "scripts/gen_command_catalog.py": [
            f"OPERON-MODEL-{expected}.md", f'data.get("version") == "{expected}"',
            f"# Operon {expected} Command Catalog",
        ],
    }
    for relative, needles in required_literals.items():
        text = _read(root / relative)
        missing = [needle for needle in needles if needle not in text]
        if missing:
            problems.append(f"{relative} no longer carries the {expected} packaging literal(s): {missing}")
        else:
            sources.append((relative, expected))

    try:
        seed = json.loads(_read(root / "library" / "seed" / "library.json"))
        seed_version = (seed.get("library") or {}).get("version") if isinstance(seed, dict) else None
    except ValueError:
        seed_version = None
    same("library/seed/library.json", seed_version)

    expected_built_by = f"operon-reference-slot/{slot_version}"
    built_by = slot.get("built_by")
    require(built_by == expected_built_by,
            f"slots/python/slot-manifest.json built_by is {built_by!r}, expected {expected_built_by!r}")
    sources.append(("slots/python/slot-manifest.json built_by", str(built_by)))
    require(slot.get("protocol") == 1, "slots/python/slot-manifest.json protocol must be the integer 1")

    for relative in _REQUIRED_DOCS:
        if not (root / relative).is_file():
            problems.append(f"missing current documentation file: {relative}")
    for relative in _OLD_DOCS:
        if (root / relative).exists():
            problems.append(f"stale pre-1.0 documentation path is still present: {relative}")
    for relative in _REQUIRED_DOCS:
        if (root / relative).is_file():
            sources.append((relative, expected if expected in _read(root / relative) else "does-not-mention-version"))

    return sources, problems


def _strict_candidates(root: Path):
    seen: set[Path] = set()
    exempt = set(_strict_exemptions(root))

    def emit(path: Path):
        if path in seen or not path.is_file():
            return None
        if path.relative_to(root).as_posix() in exempt:
            return None
        if path.suffix.lower() not in _STRICT_SUFFIXES or "__pycache__" in path.parts:
            return None
        seen.add(path)
        return path

    for directory in _strict_roots(root):
        base = root / directory
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                item = emit(path)
                if item is not None:
                    yield item
    for relative in _STRICT_DOC_FILES:
        item = emit(root / relative)
        if item is not None:
            yield item
    docs = root / "docs"
    if docs.is_dir():
        for path in sorted(docs.rglob("*")):
            relative = path.relative_to(root).as_posix()
            if any(relative == prefix or relative.startswith(prefix + "/") for prefix in _HISTORICAL_DOC_PREFIXES):
                continue
            item = emit(path)
            if item is not None:
                yield item


def stale_surfaces(root: Path) -> list[str]:
    """Return active source/doc locations that still carry a 0.0.0 literal."""
    stale: list[str] = []
    for path in _strict_candidates(root):
        text = _read(path)
        match = _STALE.search(text)
        if match is None:
            continue
        line = text.count("\n", 0, match.start()) + 1
        stale.append(f"{path.relative_to(root).as_posix()}:{line}")
    return stale


def check_manifest(path: Path) -> list[str]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [f"cannot read manifest {path}: {error}"]
    if not isinstance(document, dict):
        return [f"manifest {path} is not a JSON object"]
    expected = product_version.PRODUCT
    return [] if str(document.get("version")) == expected else [
        f"{path}: version is {document.get('version')!r}, expected {expected!r}"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root to inspect")
    parser.add_argument("--manifest", type=Path, action="append", default=[],
                        help="optional generated release manifest to check")
    parser.add_argument("--strict", action="store_true",
                        help="also scan active surfaces for stale 0.0.0 literals and verify doc paths")
    args = parser.parse_args(argv)
    root = args.root.resolve()

    sources, problems = check(root)
    for manifest in args.manifest:
        problems.extend(check_manifest(manifest))
    if problems:
        for problem in problems:
            print(f"version drift: {problem}", file=sys.stderr)
        return 1
    print(f"version consistent: {product_version.PRODUCT} ({len(sources)} surfaces checked)")
    if args.strict:
        stale = stale_surfaces(root)
        if stale:
            for location in stale:
                print(f"stale product version literal: {location}", file=sys.stderr)
            return 1
        for relative in _OLD_DOCS:
            if (root / relative).exists():
                print(f"stale documentation path: {relative}", file=sys.stderr)
                return 1
        print(f"strict scan clean: active {product_version.PRODUCT} surfaces carry no 0.0.0 literal")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())