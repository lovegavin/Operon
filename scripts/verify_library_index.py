#!/usr/bin/env python3
"""Verify a published operator-library index before it reaches users.

The index is what installations trust when they decide which asset to download,
so CI must prove three things: the schema is complete, every advertised digest
matches the real bundle, and every URL points back at this repository's own
release. A missing annotation, a stale digest or a foreign host is a publish
blocker, not a warning.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

INDEX_FORMAT = "operonsi-library-index/1"
ASSET_SUFFIX = ".operon-library.zip"
PLATFORMS = {"windows", "linux", "darwin", "any"}
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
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
REQUIRED_LIBRARY_KEYS = (
    "name",
    "channel",
    "release_tag",
    "library_version",
    "minimum_application",
    "operator_count",
    "reader_count",
    "environment_count",
    "packages",
    "annotations",
    "assets",
)
CHUNK_BYTES = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK_BYTES), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path, label: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"library-index: {label} not found: {path}")
    except json.JSONDecodeError as error:
        raise SystemExit(f"library-index: {label} is not valid JSON: {path}: {error}")


def verify_document(
    document: object,
    *,
    bundle_dir: Path | None,
    repository: str,
    release: dict | None,
    annotations: dict | None,
) -> list:
    errors: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            errors.append(message)

    if not isinstance(document, dict):
        return ["the index must be a JSON object"]
    check(document.get("format") == INDEX_FORMAT, f"format must be {INDEX_FORMAT!r}, got {document.get('format')!r}")
    generated = document.get("generated_at")
    try:
        datetime.strptime(str(generated).rstrip("Z"), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        errors.append(f"generated_at must be an ISO-8601 UTC timestamp, got {generated!r}")
    check(document.get("repository") == repository, f"repository must be {repository!r}, got {document.get('repository')!r}")
    libraries = document.get("libraries")
    if not isinstance(libraries, list) or not libraries:
        return errors + ["libraries must be a non-empty list"]

    seen: set[tuple] = set()
    for position, library in enumerate(libraries):
        where = f"libraries[{position}]"
        if not isinstance(library, dict):
            errors.append(f"{where} must be an object")
            continue
        missing = [key for key in REQUIRED_LIBRARY_KEYS if key not in library]
        if missing:
            errors.append(f"{where} is missing required field(s) {', '.join(missing)}")
            continue
        name = library["name"]
        version = library["library_version"]
        where = f"library {name} {version}"
        key = (str(name), str(version))
        if key in seen:
            errors.append(f"{where} appears more than once")
        seen.add(key)
        for field in ("operator_count", "reader_count", "environment_count"):
            value = library[field]
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                errors.append(f"{where}: {field} must be a non-negative integer, got {value!r}")
        packages = library["packages"]
        if not isinstance(packages, list) or not packages:
            errors.append(f"{where}: packages must be a non-empty list")
        else:
            for package in packages:
                if not isinstance(package, dict) or not package.get("name") or not package.get("version"):
                    errors.append(f"{where}: every package needs a name and a version")
        expected_tag = f"library-v{version}"
        if library["release_tag"] != expected_tag:
            errors.append(f"{where}: release_tag must be {expected_tag!r}, got {library['release_tag']!r}")
        check(library["channel"] in {"stable", "beta", "nightly", "experimental"}, f"{where}: unknown channel {library['channel']!r}")

        described = library["annotations"]
        if not isinstance(described, dict):
            errors.append(f"{where}: annotations must be an object")
        else:
            absent = [field for field in REQUIRED_ANNOTATIONS if field not in described]
            if absent:
                errors.append(f"{where}: annotations missing {', '.join(absent)}")
            if described.get("name") != name:
                errors.append(f"{where}: annotations.name must equal the library name, got {described.get('name')!r}")
            if annotations is not None:
                for field, value in annotations.items():
                    if field == "description":
                        continue
                    if described.get(field) != value:
                        errors.append(f"{where}: annotations.{field} differs from the repository file")

        assets = library["assets"]
        if not isinstance(assets, list) or not assets:
            errors.append(f"{where}: assets must be a non-empty list")
            continue
        platforms: list[str] = []
        for asset in assets:
            if not isinstance(asset, dict):
                errors.append(f"{where}: every asset must be an object")
                continue
            asset_name = str(asset.get("name") or "")
            label = f"{where} asset {asset_name or '<unnamed>'}"
            if asset.get("platform") not in PLATFORMS:
                errors.append(f"{label}: platform must be one of {', '.join(sorted(PLATFORMS))}")
            platforms.append(str(asset.get("platform")))
            if "/" in asset_name or "\\" in asset_name or not asset_name.endswith(ASSET_SUFFIX):
                errors.append(f"{label}: name must be a bare *{ASSET_SUFFIX} filename")
            if not SHA256_PATTERN.fullmatch(str(asset.get("sha256") or "")):
                errors.append(f"{label}: sha256 must be 64 lowercase hex characters")
            size = asset.get("size_bytes")
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                errors.append(f"{label}: size_bytes must be a positive integer")
            url = str(asset.get("url") or "")
            expected_prefix = f"https://github.com/{repository}/releases/download/{expected_tag}/"
            if not url.startswith(expected_prefix) or url != expected_prefix + asset_name:
                errors.append(f"{label}: url must be {expected_prefix}{asset_name}, got {url!r}")
            if bundle_dir is not None and asset_name:
                bundle = bundle_dir / asset_name
                if not bundle.is_file():
                    errors.append(f"{label}: bundle is missing from {bundle_dir}")
                else:
                    actual = sha256_file(bundle)
                    if actual != asset.get("sha256"):
                        errors.append(f"{label}: sha256 {actual} does not match the published digest {asset.get('sha256')}")
                    size_bytes = bundle.stat().st_size
                    if size_bytes != size:
                        errors.append(f"{label}: size_bytes {size_bytes} does not match the published {size}")
        duplicates = sorted({platform for platform in platforms if platforms.count(platform) > 1})
        if duplicates:
            errors.append(f"{where}: duplicate asset platform(s) {', '.join(duplicates)}")

    if release is not None:
        declared = str(release.get("minimum_application") or "")
        if not declared:
            errors.append("release manifest has no minimum_application")
        for library in libraries:
            if isinstance(library, dict) and str(library.get("minimum_application")) != declared:
                errors.append(
                    f"library {library.get('name')} {library.get('library_version')}: minimum_application "
                    f"{library.get('minimum_application')!r} must equal the release manifest value {declared!r}"
                )
    return errors


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify an operator-library catalogue index.")
    parser.add_argument("index", type=Path, help="library-index.json to verify")
    parser.add_argument("--bundle-dir", type=Path, default=None, help="directory holding the real bundle assets")
    parser.add_argument("--annotations", type=Path, default=None, help="repository annotations the index must mirror")
    parser.add_argument("--release", type=Path, default=None, help="library/release.json declaring the minimum application")
    parser.add_argument("--repository", default="lovegavin/OperonSI")
    parser.add_argument("--json", action="store_true", help="print a machine-readable verdict")
    arguments = parser.parse_args(argv)

    document = load_json(arguments.index, "index")
    release = load_json(arguments.release, "release manifest") if arguments.release else None
    annotations = load_json(arguments.annotations, "annotations") if arguments.annotations else None
    errors = verify_document(
        document,
        bundle_dir=arguments.bundle_dir,
        repository=arguments.repository,
        release=release,
        annotations=annotations,
    )
    libraries = document.get("libraries") if isinstance(document, dict) else None
    asset_count = 0
    if isinstance(libraries, list):
        asset_count = sum(len(library.get("assets") or []) for library in libraries if isinstance(library, dict))
    if arguments.json:
        print(json.dumps({"ok": not errors, "errors": errors, "libraries": len(libraries or []), "assets": asset_count}, indent=2))
    else:
        for error in errors:
            print(f"library-index: {error}", file=sys.stderr)
        if not errors:
            print(f"library-index: ok — {len(libraries or [])} library, {asset_count} asset(s)")
    return 0 if not errors else 2


if __name__ == "__main__":
    sys.exit(main())
