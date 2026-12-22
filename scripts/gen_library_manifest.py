#!/usr/bin/env python3
"""Generate ``library/seed/library.json`` from the seed indexes.

The seed tree predates the 1.0.0 library product: it ships the legacy
``operator_index.json`` / ``reader_index.json`` documentation indexes and an
``asset-plan/1`` plan, but no ``operator-sdk/1`` manifest.  This script is the
single source of truth for that manifest, so the seed can be packaged with
``operon.libraries.package.build_library_wheel`` and installed as a library.

Generation is deterministic: operators are sorted by id, JSON is written with
``sort_keys=True`` and no timestamps, so the same seed always produces the same
bytes.

Entry mapping: an operator doc ``src/task/step/steps/acf.AcfStep.md`` maps to
module ``src/task/step/steps/acf.py`` and entry ``src.task.step.steps.acf.AcfStep``.
The matching parameter schema is either ``<module>.<Class>.parameters.json`` or
the older ``<module>.parameters.json`` spelling; exactly one must exist.

Readers are *not* declared in the manifest: the ``operator-sdk/1`` schema has no
reader kind and 1.0.0 has no Reader noun.  They still ship in the wheel payload;
their indexed docs are checked so packaging cannot silently drop one.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from operon.libraries.manifest import (  # noqa: E402
    SCHEMA_ID,
    validate_manifest,
)

SEED_DIR = REPO_ROOT / "library" / "seed"
MANIFEST_PATH = SEED_DIR / "library.json"
LIBRARY_NAME = "operon-seed"
LIBRARY_VERSION = "1.0.0"
PYTHON_REQUIRES = ">=3.10"
ASSET_PLAN_SCHEMA = "asset-plan/1"

_CLASS_RE = r"^\s*class\s+{}\b"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SystemExit(f"cannot read {path}: {exc}") from None
    except json.JSONDecodeError as exc:
        raise SystemExit(f"invalid JSON in {path}: {exc}") from None


def _read_index(path: Path, kind: str) -> list[dict[str, Any]]:
    entries = _read_json(path)
    if not isinstance(entries, list) or not entries:
        raise SystemExit(f"{path} must be a non-empty list")
    for entry in entries:
        if not isinstance(entry, dict):
            raise SystemExit(f"{path} contains a non-object entry")
        if entry.get("kind") != kind:
            raise SystemExit(f"{path} entry {entry.get('id')!r} is not kind {kind!r}")
    return entries


def _doc_path(seed_dir: Path, entry: Mapping[str, Any]) -> tuple[Path, Path]:
    """Return ``(relative_doc, absolute_doc)`` for one index entry."""

    raw_id = entry.get("id")
    doc = entry.get("doc")
    if not isinstance(raw_id, str) or not raw_id:
        raise SystemExit(f"index entry has no id: {entry!r}")
    if not isinstance(doc, str) or not doc.strip():
        raise SystemExit(f"{raw_id}: index entry has no doc")
    relative = Path(doc)
    if relative.is_absolute() or ".." in relative.parts or relative.suffix != ".md":
        raise SystemExit(f"{raw_id}: doc must be a relative .md path, got {doc!r}")
    absolute = seed_dir / relative
    if not absolute.is_file():
        raise SystemExit(f"{raw_id}: doc not found: {absolute}")
    return relative, absolute


def _parameters_path(doc_path: Path) -> Path:
    """Find the parameter schema for one operator doc.

    The seed mixes two sidecar spellings: ``module.Class.parameters.json`` and
    ``module.parameters.json``.  Both are valid; exactly one must be present.
    """

    candidates = [
        doc_path.with_suffix(".parameters.json"),
        doc_path.with_suffix("").with_suffix("").with_suffix(".parameters.json"),
    ]
    present = [candidate for candidate in candidates if candidate.is_file()]
    if len(present) != 1:
        raise SystemExit(
            f"{doc_path}: expected exactly one parameter schema, found "
            f"{[str(candidate) for candidate in present]}"
        )
    return present[0]


def _operator(seed_dir: Path, entry: Mapping[str, Any]) -> dict[str, Any]:
    raw_id = entry["id"]
    relative, doc_path = _doc_path(seed_dir, entry)
    stem = relative.stem
    if "." not in stem:
        raise SystemExit(f"{raw_id}: doc name must be <module>.<Class>.md: {doc_path}")
    module_path = relative.with_suffix("").with_suffix("")
    class_name = stem.rsplit(".", 1)[1]
    module_name = ".".join(module_path.parts)
    source_path = seed_dir / module_path.with_suffix(".py")
    try:
        source = source_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"{raw_id}: cannot read {source_path}: {exc}") from None
    if not re.search(_CLASS_RE.format(re.escape(class_name)), source, re.MULTILINE):
        raise SystemExit(f"{raw_id}: {source_path} does not define class {class_name}")

    schema = _read_json(_parameters_path(doc_path))
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise SystemExit(f"{raw_id}: parameter schema must be a JSON Schema object")
    if not isinstance(schema.get("properties"), dict):
        raise SystemExit(f"{raw_id}: parameter schema must declare properties")

    title = entry.get("title")
    if not isinstance(title, str) or not title.strip():
        raise SystemExit(f"{raw_id}: index entry has no title")
    return {
        "id": f"{LIBRARY_NAME}.{raw_id}",
        "title": title.strip(),
        "entry": f"{module_name}.{class_name}",
        "params_schema": schema,
        "outputs": [],
        "artifacts": [],
        "runtime": {"slot": {"name": "python", "protocol": 1}},
    }


def _check_readers(seed_dir: Path, readers: list[dict[str, Any]]) -> int:
    """Check that every indexed reader doc ships, without declaring readers."""

    seen: set[str] = set()
    for entry in readers:
        raw_id = entry["id"]
        if raw_id in seen:
            raise SystemExit(f"duplicate reader id {raw_id!r}")
        seen.add(raw_id)
        _doc_path(seed_dir, entry)
    return len(seen)


def _check_asset_plan(
    plan_path: Path,
    operators: list[dict[str, Any]],
    raw_ids: set[str],
) -> None:
    plan = _read_json(plan_path)
    if not isinstance(plan, dict) or plan.get("schema") != ASSET_PLAN_SCHEMA:
        raise SystemExit(f"{plan_path}: expected schema {ASSET_PLAN_SCHEMA}")
    plan_operators = plan.get("operators")
    plan_environments = plan.get("environments")
    if not isinstance(plan_operators, dict) or not isinstance(plan_environments, dict):
        raise SystemExit(f"{plan_path}: operators/environments must be objects")
    if set(plan_operators) != raw_ids:
        missing = sorted(raw_ids - set(plan_operators))
        extra = sorted(set(plan_operators) - raw_ids)
        raise SystemExit(
            f"{plan_path}: operators do not match the index "
            f"(missing={missing[:5]}, extra={extra[:5]})"
        )
    if set(plan_environments) != raw_ids:
        missing = sorted(raw_ids - set(plan_environments))
        raise SystemExit(f"{plan_path}: no environment for {missing[:5]}")
    for operator in operators:
        raw_id = operator["id"].removeprefix(f"{LIBRARY_NAME}.")
        if not isinstance(plan_operators[raw_id], list):
            raise SystemExit(f"{plan_path}: assets for {raw_id!r} must be a list")
        environment = plan_environments[raw_id]
        if not isinstance(environment, dict):
            raise SystemExit(f"{plan_path}: environment for {raw_id!r} must be an object")
        if not isinstance(environment.get("python"), str):
            raise SystemExit(f"{plan_path}: environment for {raw_id!r} has no python")


def build_manifest(seed_dir: str | Path = SEED_DIR) -> dict[str, Any]:
    """Build the ``operator-sdk/1`` document for the seed tree."""

    seed = Path(seed_dir)
    operators_index = _read_index(seed / "operator_index.json", "operator")
    readers_index = _read_index(seed / "reader_index.json", "reader")

    raw_ids = [entry["id"] for entry in operators_index]
    if len(raw_ids) != len(set(raw_ids)):
        raise SystemExit("operator_index.json contains duplicate ids")
    operators = sorted(
        (_operator(seed, entry) for entry in operators_index),
        key=lambda operator: operator["id"],
    )
    _check_readers(seed, readers_index)
    _check_asset_plan(seed / "asset-plan.json", operators, set(raw_ids))

    document = {
        "schema": SCHEMA_ID,
        "library": {"name": LIBRARY_NAME, "version": LIBRARY_VERSION},
        "operators": operators,
        "vendor": [],
        "requires": {"python": PYTHON_REQUIRES, "sdk": SCHEMA_ID},
    }
    # The library product owns the schema; never emit a document it rejects.
    return validate_manifest(document)


def render_manifest(document: Mapping[str, Any]) -> bytes:
    """Render a manifest document as deterministic UTF-8 bytes."""

    text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False)
    return (text + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=MANIFEST_PATH,
        help=f"manifest destination (default: {MANIFEST_PATH})",
    )
    args = parser.parse_args(argv)

    document = build_manifest()
    rendered = render_manifest(document)
    out = args.out if args.out.is_absolute() else Path.cwd() / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(rendered)
    print(
        f"wrote {out} ({len(document['operators'])} operators, "
        f"{len(document['requires'])} requires)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
