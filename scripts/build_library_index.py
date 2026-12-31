#!/usr/bin/env python3
"""Build the machine-readable index for published operator libraries.

The index is the contract between publishing and the in-application catalogue.
It answers three questions an installation must not guess: which library
releases exist, what each release contains, and which asset belongs to the
current platform. Every digest and count is measured from a real bundle file,
never transcribed from a build log.

The bundle format itself is intentionally untouched: ``library.json`` inside a
bundle keeps the exact key set that both ``operonsi_library_builder`` and every
installed application already validate. Annotations therefore travel in the
index, next to the library they describe.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

INDEX_FORMAT = "operonsi-library-index/1"
ANNOTATIONS_FORMAT = "operonsi-library-annotations/1"
DEFAULT_REPOSITORY = "lovegavin/OperonSI"
ASSET_SUFFIX = ".operon-library.zip"
PLATFORM_TOKENS = {
    "windows": "windows",
    "win": "windows",
    "win32": "windows",
    "win64": "windows",
    "linux": "linux",
    "darwin": "darwin",
    "macos": "darwin",
    "osx": "darwin",
}
REQUIRED_ANNOTATIONS = (
    "name",
    "display_name",
    "summary",
    "tags",
    "categories",
    "author",
    "license",
    "homepage",
    "platforms",
    "channels",
)
STRING_ANNOTATIONS = ("name", "display_name", "summary", "author", "license", "homepage")
LIST_ANNOTATIONS = ("tags", "categories", "platforms", "channels")
REQUIRED_BUNDLE_KEYS = (
    "library_name",
    "library_version",
    "minimum_application",
    "operator_count",
    "reader_count",
)
MAX_DESCRIPTION_BYTES = 256 * 1024
CHUNK_BYTES = 1024 * 1024


def fail(message: str) -> "NoReturn":
    """Report one actionable reason and stop without writing a partial index."""
    print(f"library-index: {message}", file=sys.stderr)
    raise SystemExit(2)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(block)
    return digest.hexdigest()


def platform_of(name: str) -> str:
    for token in re.split(r"[^a-z0-9]+", name.lower()):
        platform = PLATFORM_TOKENS.get(token)
        if platform:
            return platform
    return "any"


def version_key(text: str) -> tuple:
    parts = re.findall(r"\d+", str(text))
    return tuple(int(part) for part in parts) if parts else (0,)


def normalize_timestamp(value: str, option: str) -> str:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        fail(f"{option} must be an ISO-8601 timestamp, got {value!r}")
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_annotations(path: Path) -> dict:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"annotations file not found: {path}; a published library must describe itself")
    except json.JSONDecodeError as error:
        fail(f"annotations file is not valid JSON: {path}: {error}")
    if not isinstance(document, dict):
        fail(f"annotations file must contain a JSON object: {path}")
    if document.get("format") != ANNOTATIONS_FORMAT:
        fail(f"annotations file must declare format {ANNOTATIONS_FORMAT!r}: {path}")
    missing = [key for key in REQUIRED_ANNOTATIONS if key not in document]
    if missing:
        fail(
            f"annotations file is missing required field(s) {', '.join(missing)}: {path}; "
            "add them so the catalogue can present the library"
        )
    for key in STRING_ANNOTATIONS:
        value = document[key]
        if not isinstance(value, str) or not value.strip():
            fail(f"annotations field {key!r} must be a non-empty string: {path}")
    for key in LIST_ANNOTATIONS:
        value = document[key]
        if not isinstance(value, list) or not value or not all(isinstance(item, str) and item.strip() for item in value):
            fail(f"annotations field {key!r} must be a non-empty list of strings: {path}")
    return document


def load_description(annotations: dict, repository_root: Path) -> str:
    relative = annotations.get("description")
    if relative is None:
        return ""
    if not isinstance(relative, str) or not relative.strip():
        fail("annotations field 'description' must be a repository-relative Markdown path")
    root = repository_root.resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        fail(f"annotations description path escapes the repository: {relative}")
    if not candidate.is_file():
        fail(f"annotations description file does not exist: {relative}")
    raw = candidate.read_bytes()
    if len(raw) > MAX_DESCRIPTION_BYTES:
        fail(f"annotations description is larger than {MAX_DESCRIPTION_BYTES} bytes: {relative}")
    return raw.decode("utf-8", "replace")


def read_bundle(path: Path) -> dict:
    if not path.is_file():
        fail(f"bundle not found: {path}")
    try:
        with zipfile.ZipFile(path) as archive:
            try:
                document = json.loads(archive.read("library.json").decode("utf-8"))
            except KeyError:
                fail(f"bundle has no library.json: {path.name}")
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                fail(f"bundle library.json is unreadable: {path.name}: {error}")
            try:
                manifest = json.loads(archive.read("environments.json").decode("utf-8"))
            except KeyError:
                manifest = {}
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                fail(f"bundle environments.json is unreadable: {path.name}: {error}")
    except zipfile.BadZipFile:
        fail(f"bundle is not a readable zip archive: {path}")
    missing = [key for key in REQUIRED_BUNDLE_KEYS if key not in document]
    if missing:
        fail(f"bundle library.json is missing {', '.join(missing)}: {path.name}")
    declared = manifest.get("environments") if isinstance(manifest, dict) else None
    environments = len(declared) if isinstance(declared, (list, dict)) else 0
    packages = document.get("packages") or []
    if not isinstance(packages, list):
        fail(f"bundle library.json has a non-list 'packages': {path.name}")
    return {
        "library_name": str(document["library_name"]),
        "library_version": str(document["library_version"]),
        "minimum_application": str(document["minimum_application"]),
        "operator_count": int(document["operator_count"]),
        "reader_count": int(document["reader_count"]),
        "environment_count": environments,
        "packages": [
            {"name": str(item.get("name")), "version": str(item.get("version"))}
            for item in packages
            if isinstance(item, dict)
        ],
        "asset_name": path.name,
        "platform": platform_of(path.name),
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def collect_bundles(arguments: argparse.Namespace) -> list:
    paths: list[Path] = []
    for directory in arguments.bundle_dir or []:
        if not directory.is_dir():
            fail(f"bundle directory not found: {directory}")
        found = sorted(path for path in directory.glob(f"*{ASSET_SUFFIX}") if path.is_file())
        if not found:
            fail(f"no {ASSET_SUFFIX} files in bundle directory: {directory}")
        paths.extend(found)
    paths.extend(arguments.bundle or [])
    unique: dict[Path, None] = {}
    for path in paths:
        unique[path.resolve()] = None
    if not unique:
        fail("no bundles given; pass --bundle-dir or --bundle")
    return sorted(unique)


def build_index(
    bundles: list,
    annotations: dict,
    description: str,
    *,
    repository: str,
    base_url: str,
    tag: str | None,
    channel: str,
    generated_at: str,
) -> dict:
    libraries: dict[tuple, dict] = {}
    for bundle in bundles:
        if bundle["library_name"] != annotations["name"]:
            fail(
                f"annotations describe library {annotations['name']!r} but {bundle['asset_name']} "
                f"contains {bundle['library_name']!r}; give every library its own annotations file"
            )
        key = (bundle["library_name"], bundle["library_version"])
        entry = libraries.get(key)
        release_tag = tag or f"library-v{bundle['library_version']}"
        if entry is None:
            entry = {
                "name": bundle["library_name"],
                "channel": channel,
                "release_tag": release_tag,
                "library_version": bundle["library_version"],
                "minimum_application": bundle["minimum_application"],
                "operator_count": bundle["operator_count"],
                "reader_count": bundle["reader_count"],
                "environment_count": bundle["environment_count"],
                "packages": sorted(bundle["packages"], key=lambda item: item["name"]),
                "annotations": {
                    field: value for field, value in annotations.items() if field != "description"
                },
                "description_path": annotations.get("description", ""),
                "description_markdown": description,
                "assets": [],
            }
            libraries[key] = entry
        elif entry["release_tag"] != release_tag:
            fail(f"two bundles of {bundle['library_name']} {bundle['library_version']} map to different release tags")
        entry["assets"].append(
            {
                "platform": bundle["platform"],
                "name": bundle["asset_name"],
                "url": f"{base_url.rstrip('/')}/{release_tag}/{bundle['asset_name']}",
                "sha256": bundle["sha256"],
                "size_bytes": bundle["size_bytes"],
            }
        )
    for entry in libraries.values():
        platforms = [asset["platform"] for asset in entry["assets"]]
        duplicates = sorted({platform for platform in platforms if platforms.count(platform) > 1})
        if duplicates:
            fail(
                f"library {entry['name']} {entry['library_version']} has more than one asset for "
                f"platform(s) {', '.join(duplicates)}; publish one bundle per platform"
            )
        entry["assets"].sort(key=lambda asset: (asset["platform"], asset["name"]))
    return {
        "format": INDEX_FORMAT,
        "generated_at": generated_at,
        "repository": repository,
        "libraries": sorted(
            libraries.values(),
            key=lambda item: (item["name"], version_key(item["library_version"])),
        ),
    }


def write_index(index: dict, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(index, indent=2, sort_keys=False, ensure_ascii=False) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".library-index-", suffix=".json", dir=str(output.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
        os.replace(temporary, output)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the operator-library catalogue index from real bundles.")
    parser.add_argument("--bundle-dir", type=Path, action="append", default=[], help="directory holding *.operon-library.zip assets")
    parser.add_argument("--bundle", type=Path, action="append", default=[], help="one explicit bundle asset")
    parser.add_argument("--annotations", type=Path, default=Path("library/annotations.json"), help="release annotations for the library")
    parser.add_argument("--repository-root", type=Path, default=None, help="root used to resolve the annotations description path")
    parser.add_argument("--repository", default=DEFAULT_REPOSITORY, help="GitHub repository that publishes the assets")
    parser.add_argument("--base-url", default=None, help="release download base URL (default: https://github.com/<repository>/releases/download)")
    parser.add_argument("--tag", default=None, help="release tag shared by every bundle (default: library-v<version>)")
    parser.add_argument("--channel", default="stable", help="release channel advertised to applications")
    parser.add_argument("--generated-at", default=None, help="ISO-8601 timestamp; defaults to the current UTC time")
    parser.add_argument("--output", type=Path, required=True, help="index file to write")
    arguments = parser.parse_args(argv)

    annotations = load_annotations(arguments.annotations)
    repository_root = arguments.repository_root or arguments.annotations.resolve().parent.parent
    description = load_description(annotations, repository_root)
    bundles = [read_bundle(path) for path in collect_bundles(arguments)]
    repository = arguments.repository.strip()
    if not repository or repository.count("/") != 1:
        fail(f"--repository must be 'owner/name', got {arguments.repository!r}")
    base_url = arguments.base_url or f"https://github.com/{repository}/releases/download"
    generated_at = (
        normalize_timestamp(arguments.generated_at, "--generated-at")
        if arguments.generated_at
        else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    index = build_index(
        bundles,
        annotations,
        description,
        repository=repository,
        base_url=base_url,
        tag=arguments.tag,
        channel=arguments.channel,
        generated_at=generated_at,
    )
    write_index(index, arguments.output)
    asset_count = sum(len(entry["assets"]) for entry in index["libraries"])
    print(
        f"library-index: wrote {arguments.output} "
        f"({len(index['libraries'])} library, {asset_count} asset(s), {generated_at})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
