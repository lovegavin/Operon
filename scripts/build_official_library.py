"""Package the independent official library (docs/protocol/operator-library.md)."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from operonsi.assets.official import check_plan
from operonsi.capsules import documentation, validation
from operonsi.capsules.sources import check_imports
from operonsi.libraries.manifest import operator_declaration, operator_entries, parse_manifest
from scripts.build_operator_runtime import runtime_declaration
from operonsi.libraries.package import build_library_wheel, canonical_json_bytes, read_library_wheel

SEED = ROOT / "library/seed"
SOURCES = ROOT / "library/official"
LIBRARY = {"name": "operonsi-seed", "version": "2.7.1"}
INDEX = "catalog/original.json"
READERS = {"read_table": ("CsvReader", "TsvReader", "JsonTableReader")}
EXTRA = {"read_table": "Read numeric Form · CSV / TSV / JSON", "to_csv": "Export Form to CSV"}


def original_index(seed=SEED):
    """Project original names, never step classes, code, slots or independent versions."""
    manifest = parse_manifest((seed / "library.json").read_bytes())
    library = manifest["library"]
    if library != {"name": LIBRARY["name"], "version": "1.0.0"}:
        raise ValueError("unexpected original library")
    entries = {row["id"]: row for row in manifest["operators"]}
    if len(entries) != len(manifest["operators"]):
        raise ValueError("duplicate original operator ID")
    result = dict(library_id=library["name"], library_version=library["version"])
    for kind in ("operator", "reader"):
        rows = []
        seen = set()
        for row in parse_manifest((seed / f"{kind}_index.json").read_bytes()):
            name = row["id"]
            if row["kind"] != kind or name in seen or not name:
                raise ValueError(f"invalid {kind} {name}")
            seen.add(name)
            item = {"title": row["title"], "category": row["category"] or "Data"}
            if kind == "operator":
                key = library["name"] + "." + name
                declared = entries.pop(key)
                if (declared["title"] != row["title"].strip()
                        or declared["entry"] != row["entry_point"].replace(":", ".")):
                    raise ValueError(f"stale operator index: {name}")
                item["operator_id"] = key
            else:
                item["id"] = name
            rows.append(item)
        result[kind + "s"] = rows
    if entries:
        raise ValueError("incomplete operator index")
    return result


def stage_operator(source, dest, names):
    """Check an official entry alone, then stage exactly the source inspected."""
    text = source.read_text(encoding="utf-8")
    tree = ast.parse(text, source.name)
    # These libraries declare no package assets. No sibling modules are provided.
    try:
        check_imports(tree, assets=())
    except ValueError as exc:
        raise ValueError(f"{source.name}: operator must run independently: {exc}") from exc
    fields = {}
    for statement in tree.body:
        if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
            continue
        target = statement.targets[0]
        if isinstance(target, ast.Name) and target.id in names:
            if target.id in fields:
                raise ValueError(f"duplicate {target.id}: {source.stem}")
            fields[target.id] = ast.literal_eval(statement.value)
    if fields.keys() != set(names):
        raise ValueError(f"missing declarations: {source.stem}")
    folder = dest / source.stem
    folder.mkdir()
    (folder / "operator.py").write_bytes(text.encode())
    return fields


def stage_files(source, dest, item, library):
    """Write the companions alongside the checked entry in the temporary wheel payload."""
    folder = dest / source.stem
    metadata = operator_declaration(item, library)
    key = library["name"], library["version"], item["id"]
    text = (folder / "operator.py").read_bytes().decode()
    pair = metadata, text
    files = {
        "operator.json": validation.canonical(metadata),
        "operator.md": documentation.build({"nodes": []}, {key: pair})[key].encode(),
        "asset-plan.json": source.with_suffix(".asset-plan.json").read_bytes(),
        "validation.json": validation.bind(metadata, text, source.with_suffix(".validation.json").read_bytes()),
    }
    validation.check_files(key, pair, files)
    check_plan(json.loads(files["asset-plan.json"]))
    for name, raw in files.items():
        (folder / name).write_bytes(raw)


def declaration(source, titles, dest):
    name = source.stem
    key = LIBRARY["name"] + "." + name
    fields = stage_operator(source, dest, {"PARAMETERS", "OUTPUTS"})
    return dict(id=key, title=EXTRA[name] if name in EXTRA else titles[key],
                entry=f"{name}.operator.run", inputs={"text": "text"} if name in READERS else {"form": "form"},
                outputs=fields["OUTPUTS"], parameters=fields["PARAMETERS"], **runtime_declaration())


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    original = original_index()
    readers = {r["id"] for r in original["readers"]}
    if not all(set(names) <= readers for names in READERS.values()):
        raise ValueError("missing reader reference")
    titles = {item["operator_id"]: item["title"] for item in original["operators"]}
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp)
        operators = []
        for src in sorted(SOURCES.glob("*.py")):
            operators.append(declaration(src, titles, dest))
            stage_files(src, dest, operators[-1], LIBRARY)
        (dest / INDEX).parent.mkdir()
        (dest / INDEX).write_bytes(canonical_json_bytes(original))
        (dest / "library.json").write_bytes(canonical_json_bytes(dict(library=LIBRARY, operators=operators)))
        return Path(build_library_wheel(dest, out))


def inspect_wheel(wheel, *, index=INDEX):
    package = read_library_wheel(wheel)
    files = package["files"]
    pins = {meta["operator_id"]: [hashlib.sha256(canonical_json_bytes(meta)).hexdigest(),
                                  hashlib.sha256(files[entry]).hexdigest()]
            for meta, entry, _ in operator_entries(package["manifest"], files)}
    proof = dict(wheel=wheel.name, sha256=package["digest"], package_sha256=package["package_sha256"],
                 operators=pins)
    if index is not None:
        proof["index_sha256"] = hashlib.sha256(files[index]).hexdigest()
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(inspect_wheel(build(args.out)), sort_keys=True))
