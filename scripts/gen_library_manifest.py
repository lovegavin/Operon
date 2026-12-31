#!/usr/bin/env python3
"""Reproduce the legacy seed's library.json from source declarations and indexes."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from operonsi.libraries.manifest import SCHEMA_ID  # noqa: E402
from operonsi_sdk.declarations import source_declarations  # noqa: E402

SEED_DIR = REPO_ROOT / "library" / "seed"
MANIFEST_PATH = SEED_DIR / "library.json"
LIBRARY_NAME = "operonsi-seed"
LIBRARY_VERSION = "1.0.0"
PYTHON_REQUIRES = ">=3.10"
ASSET_PLAN_SCHEMA = "asset-plan/1"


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
        if not isinstance(entry.get("id"), str) or not entry["id"].strip():
            raise SystemExit(f"{path} contains an entry without an id")
        if entry.get("kind") != kind:
            raise SystemExit(f"{path} entry {entry.get('id')!r} is not kind {kind!r}")
    return entries


def _declaration(seed_dir: Path, entry: Mapping[str, Any]) -> tuple[Path, dict[str, Any]]:
    raw_id = entry["id"]
    # The seed asset-plan tools use the historical "doc" key to locate siblings.
    source = entry.get("doc")
    if not isinstance(source, str) or not source.endswith(".py"):
        raise SystemExit(f"{raw_id}: expected a Python source path")
    relative = Path(source)
    path = seed_dir / relative
    if relative.is_absolute() or ".." in relative.parts or not path.resolve().is_relative_to(seed_dir.resolve()):
        raise SystemExit(f"{raw_id}: source must stay inside the seed: {source!r}")
    module = ".".join(relative.with_suffix("").parts)
    try:
        matches = [item for item in source_declarations(path, module) if item.get("id") == raw_id]
    except (OSError, SyntaxError, ValueError) as exc:
        raise SystemExit(f"{raw_id}: cannot read declaration from {path}: {exc}") from None
    if len(matches) != 1 or any(matches[0].get(key) != entry.get(key) for key in ("entry_point", "kind", "version")):
        raise SystemExit(f"{raw_id}: index does not match the declaration in {path}")
    return path, matches[0]


def _parameters_path(source: Path, class_name: str) -> Path:
    """Find the parameter schema for one operator.

    The seed mixes two sidecar spellings: ``module.Class.parameters.json`` and
    ``module.parameters.json``.  Both are valid; exactly one must be present.
    """

    candidates = [
        source.with_suffix(f".{class_name}.parameters.json"),
        source.with_suffix(".parameters.json"),
    ]
    present = [candidate for candidate in candidates if candidate.is_file()]
    if len(present) != 1:
        raise SystemExit(
            f"{source}: expected exactly one parameter schema, found "
            f"{[str(candidate) for candidate in present]}"
        )
    return present[0]


def _operator(seed_dir: Path, entry: Mapping[str, Any]) -> dict[str, Any]:
    raw_id = entry["id"]
    source, declaration = _declaration(seed_dir, entry)
    module_name, class_name = declaration["entry_point"].split(":")
    schema = _read_json(_parameters_path(source, class_name))
    if schema != declaration["parameters_schema"]:
        raise SystemExit(f"{raw_id}: parameter schema does not match the declaration")
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise SystemExit(f"{raw_id}: parameter schema must be a JSON Schema object")
    if not isinstance(schema.get("properties"), dict):
        raise SystemExit(f"{raw_id}: parameter schema must declare properties")

    title = entry.get("title")
    if not isinstance(title, str) or not title.strip() or title != declaration.get("title", raw_id):
        raise SystemExit(f"{raw_id}: invalid index title")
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
    """Check the reader sources that ship in the wheel but not in library.json."""

    seen: set[str] = set()
    for entry in readers:
        raw_id = entry["id"]
        if raw_id in seen:
            raise SystemExit(f"duplicate reader id {raw_id!r}")
        seen.add(raw_id)
        _declaration(seed_dir, entry)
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
    # This reproduces historical data, not a library for the current installer.
    return document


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
