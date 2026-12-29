"""Stage cumulative library wheels for review under docs/protocol/operator-library.md."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from zipfile import ZipFile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operon import table_wheel
from operon.capsules import documentation, interpreter, validation
from operon.libraries.manifest import operator_declaration, operator_entries
from operon.libraries.package import build_library_wheel, file_sha256, read_library_wheel, wheel_filename
from scripts import check_docs
from scripts.build_studio_libraries import BUILDERS
from scripts.build_windows_setup import TABLE_WHEEL, build_table_wheel
from scripts.verify_operator_assets import inventory, operators as wheel_operators


# Only unpublished components move. Never resolve a saved binding to a new group.
GROUPS = {
    "operon-analysis": (
        "alignment", "annotation", "grayscale", "similarity",
        "agreement", "binomial", "partial", "posthoc", "probability",
    ),
    "operon-modeling": ("calibration", "diagnostics", "forecast", "glm"),
}
CANDIDATE = "1.0.0-rc.1"
KEYWORDS = "form-info.json"
ANCHOR_PIN = "2dc26e5d85d4996b9c1e49952cec30f01316fcd399200a2ae5360b351d958b7e"
ANCHOR_TABLE = "operon_table_library-1.4.0-py3-none-any.whl"
# Only the checksum-pinned 1.0.1 bundle used workspace links in every operator.
SOURCE_UPGRADES = {
    wheel_filename("operon-" + name, before): wheel_filename("operon-" + name, after)
    for name, before, after in (
        ("association", "1.0.0", "1.0.1"), ("classification", "1.0.1", "1.0.2"),
        ("influence", "1.0.0", "1.0.1"), ("matrix", "1.3.0", "1.3.1"),
        ("partition", "1.1.0", "1.1.1"), ("seed", "2.7.0", "2.7.1"),
        ("spatial", "1.4.0", "1.4.1"), ("statistics", "1.5.0", "1.5.1"),
        ("twosample", "1.0.0", "1.0.1"),
    )
}
SOURCE_UPGRADES[ANCHOR_TABLE] = "operon_table_library-1.4.1-py3-none-any.whl"


def keyword_snapshot():
    """Project docs/protocol/form-info.md for inspection alongside a cumulative set."""
    path = check_docs.ROOT / "docs/protocol/form-info.md"
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    text = raw.decode("utf-8")
    if (digest != check_docs.PROTOCOL[path.name] or
            check_docs.form_info_projection(text) != check_docs.INFO_MODULE.read_bytes()):
        raise ValueError("Unconfirmed Form info table or stale generated catalog")
    active, retired = {}, {}
    for key, (axis, en, zh, inactive) in check_docs._form_info_rows(text).items():
        (retired if inactive else active)[key] = dict(axis=axis, en=en, zh=zh)
    return dict(source="docs/protocol/form-info.md", sha256=digest, active=active, retired=retired)


def _wheel(module):
    return wheel_filename(module.LIBRARY["name"], module.LIBRARY["version"])


def _prior(folder, pin):
    manifest = folder / "SHA256SUMS.txt"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("Missing previous release checksum list")
    raw = manifest.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError("Previous release checksum list differs from the supplied digest")
    wheels = {}
    seen = set()
    for line in raw.decode("ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([a-zA-Z0-9][a-zA-Z0-9_+.-]*)", line)
        if not match:
            raise ValueError("Invalid previous release checksum")
        digest, name = match.groups()
        if name in seen:
            raise ValueError(f"Duplicate previous release file {name}")
        seen.add(name)
        if name in (KEYWORDS, "inventory.json"):
            file = folder / name
            if file.is_symlink() or not file.is_file() or file_sha256(file) != digest:
                label = "Form info snapshot" if name == KEYWORDS else "inventory"
                raise ValueError(f"Changed previous {label}")
        if not name.endswith(".whl"):
            continue
        file = folder / name
        if file.is_symlink() or not file.is_file() or file_sha256(file) != digest:
            raise ValueError(f"Duplicate or changed previous wheel {name}")
        wheels[name] = digest
    if KEYWORDS not in seen and ("inventory.json" in seen or (folder / KEYWORDS).exists() or any(
            wheel_filename(name, CANDIDATE) in wheels for name in GROUPS)):
        raise ValueError("Missing previous Form info checksum")
    if (KEYWORDS in seen or (folder / "inventory.json").exists()) and "inventory.json" not in seen:
        raise ValueError("Missing previous inventory checksum")
    if "inventory.json" in seen:
        if seen != wheels.keys() | {KEYWORDS, "inventory.json"}:
            raise ValueError("Unexpected previous library checksum")
        report = json.loads((folder / "inventory.json").read_bytes())
        path = folder / KEYWORDS
        old = json.loads(path.read_bytes())
        expected = dict(file=KEYWORDS, sha256=file_sha256(path), source_sha256=old["sha256"],
                        active=len(old["active"]), retired=len(old["retired"]))
        if report["wheels"] != wheels or report["form_info"] != expected:
            raise ValueError("Previous inventory differs from wheel or keyword checksums")
        check_docs._check_history(_entries(keyword_snapshot()), _entries(old))
    return wheels


def _entries(snapshot):
    result = {}
    for section in ("active", "retired"):
        for key, row in snapshot[section].items():
            if key in result:
                raise ValueError(f"Duplicate Form info key {key}")
            result[key] = (row["axis"], row["en"], row["zh"], section == "retired")
    return result


def _plan(previous):
    modules = {module.LIBRARY["name"]: module for module in BUILDERS}
    groups = {name: [modules["operon-" + key] for key in members] for name, members in GROUPS.items()}
    chosen = [_wheel(module) for group in groups.values() for module in group]
    if len(chosen) != len(set(chosen)) or set(chosen).intersection(previous):
        raise ValueError("Duplicate or already published component")
    prior_groups = {wheel_filename(name, CANDIDATE) for name in groups}
    if set(chosen).union(set(previous) - prior_groups) != {TABLE_WHEEL, *map(_wheel, BUILDERS)}:
        raise ValueError("Cumulative wheel inventory does not cover the complete build")
    return groups


def _combine(root, output, name, modules):
    target = root / name
    target.mkdir()
    library = dict(name=name, version=CANDIDATE)
    operators, mapping = [], []
    for module in modules:
        wheel = module.build(root / "components")
        package = read_library_wheel(wheel)
        if package["manifest"]["library"] != module.LIBRARY:
            raise ValueError("Unexpected source library")
        files = package["files"]
        used = set()
        for old, entry, item in operator_entries(package["manifest"], files):
            source = files[entry].decode("utf-8")
            old_key = old["library_id"], old["library_version"], item["id"]
            interpreter.check_trusted({old_key: (old, source)})
            companions = validation.companions(files, entry)
            validation.check_files(old_key, (old, source), companions)
            old_result = json.loads(companions["validation.json"])
            if not all(c["conclusion"] == "pass" for c in old_result["cases"]):
                raise ValueError("A source comparison failed")
            # Operator files are staged in a private build directory, never in the source library.
            relative = Path(entry).parent
            directory = target / relative
            directory.mkdir(parents=True)
            meta = operator_declaration(item, library)
            key = name, CANDIDATE, item["id"]
            if meta != dict(old, library_id=name, library_version=CANDIDATE):
                raise ValueError("Repackaging changed operator requirements")
            measurements = {k: old_result[k] for k in ("source_sha256", "cases")}
            rebound = validation.bind(meta, source, validation.canonical(measurements))
            heading, body = companions["operator.md"].decode().split("\n", 1)
            if heading != documentation._heading(old_key):
                raise ValueError("Wrong original description")
            parts = {
                "operator.py": files[entry], "asset-plan.json": companions["asset-plan.json"],
                "operator.md": (documentation._heading(key) + "\n" + body).encode(),
                "operator.json": validation.canonical(meta), "validation.json": rebound,
            }
            validation.check_files(key, (meta, source), parts)
            for filename, data in parts.items():
                used.add((relative / filename).as_posix())
                with (directory / filename).open("xb") as stream:
                    stream.write(data)
            operators.append(item)
            mapping.append(dict(component=list(old_key), candidate=list(key), component_sha256=package["digest"],
                                source_sha256=old_result["source_sha256"],
                                original_validation_sha256=sha256(companions["validation.json"]).hexdigest(),
                                candidate_validation_sha256=sha256(rebound).hexdigest(),
                                reused_comparisons=len(old_result["cases"]), fresh_execution=False))
        if used != files.keys():
            raise ValueError("Unexpected component files or shared modules")
    (target / "library.json").write_bytes(validation.canonical(dict(library=library, operators=operators)))
    wheel = Path(build_library_wheel(target, output))
    rebuilt = read_library_wheel(wheel)
    if rebuilt["manifest"]["operators"] != operators:
        raise ValueError("Candidate manifest changed")
    return wheel, mapping


def _originals(wheel):
    if wheel.name != ANCHOR_TABLE:
        yield from wheel_operators(wheel)
        return
    # Read the verified historical distribution without installing it as current tables.
    with ZipFile(wheel) as archive:
        for name in sorted(table_wheel.ALL):
            parts = {member: archive.read(f"library/tables/{name}/{member}")
                     for member in table_wheel.OPERATOR_FILES}
            yield json.loads(parts["operator.json"]), parts


def _check_upgrade(old, new):
    originals = {meta["operator_id"]: (meta, parts) for meta, parts in _originals(old)}
    records = []
    for meta, parts in wheel_operators(new):
        op = meta["operator_id"]
        before, files = originals.pop(op)
        key = before["library_id"], before["library_version"], op
        pair = before, files["operator.py"].decode("utf-8")
        validation.check_files(key, pair, files)
        interpreter.check_trusted({key: pair})
        interpreter.check_trusted({(key[0], meta["library_version"], op): (meta, pair[1])})
        prior = json.loads(files["validation.json"])
        current = json.loads(parts["validation.json"])
        if (meta != dict(before, library_version=meta["library_version"])
                or before["library_version"] == meta["library_version"]
                or files["operator.py"] != parts["operator.py"]
                or prior["cases"] != current["cases"] or prior["source_sha256"] != current["source_sha256"]):
            raise ValueError(f"Source upgrade changed requirements, implementation or measurements for {op}")
        records.append(dict(operator_id=op, source_sha256=prior["source_sha256"], cases=len(prior["cases"]),
                            previous_validation_sha256=sha256(files["validation.json"]).hexdigest(),
                            validation_sha256=sha256(parts["validation.json"]).hexdigest(), fresh_execution=False))
    if originals:
        raise ValueError("An operator was lost in the source upgrade")
    return records


def _upgrade_anchor(released, previous, root, preview):
    builders = {_wheel(module): module for module in BUILDERS}
    updated = {}
    for old, name in SOURCE_UPGRADES.items():
        original = released / old
        if name == TABLE_WHEEL:
            target = preview / name
            target.write_bytes(build_table_wheel(root).read_bytes())
        else:
            target = builders[name].build(preview)
        if target.name != name or file_sha256(original) != previous[old]:
            raise ValueError("Changed source upgrade input")
        updated[old] = dict(previous_sha256=previous[old], replacement=name, sha256=file_sha256(target),
                            comparisons=_check_upgrade(original, target))
    if sum(len(item["comparisons"]) for item in updated.values()) != 85:
        raise ValueError("Incomplete 1.0.1 operator inventory")
    return updated


def stage(released, pin, out, *, add=None, maintenance_proofs=None):
    if os.path.lexists(out):
        raise FileExistsError(out)
    previous = _prior(released, pin)
    upgrading = pin == ANCHOR_PIN
    if upgrading and previous.keys() != SOURCE_UPGRADES.keys():
        raise ValueError("Unexpected 1.0.1 wheel inventory")
    retained = {} if upgrading else previous
    base = set(SOURCE_UPGRADES.values()) if upgrading else set(retained)
    groups = _plan(base)
    existing = {name for name in groups if wheel_filename(name, CANDIDATE) in previous}
    available = groups.keys() - existing
    maintenance = maintenance_proofs is not None
    if maintenance and (not upgrading or add is not None):
        raise ValueError("Maintenance requires the original Studio anchor and no new group")
    selected = set() if maintenance else (available if add is None else {add})
    if not maintenance and (not selected or not selected <= available):
        raise ValueError("Select a new, known library group")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        root = Path(temp)
        preview = root / "preview"
        preview.mkdir()
        superseded = _upgrade_anchor(released, previous, root, preview) if upgrading else {}
        for name, digest in retained.items():
            wheel = preview / name
            wheel.write_bytes((released / name).read_bytes())
            if file_sha256(wheel) != digest:
                raise ValueError(f"Changed during copy: {name}")
            if name == TABLE_WHEEL:
                table_wheel.release_bytes(wheel, require_region=True)
            else:
                package = read_library_wheel(wheel)
                if name != wheel_filename(package["name"], package["version"]):
                    raise ValueError(f"Previous wheel name differs from library identity: {name}")
        staged = {}
        for name, modules in groups.items():
            if name in existing:
                # Rebuild separately to catch a changed payload under an existing identity.
                check, _ = _combine(root, root / "rebuilt", name, modules)
                if file_sha256(check) != previous[check.name]:
                    raise ValueError(f"Conflicting contents for retained library {name}")
            elif name in selected:
                wheel, mapping = _combine(root, preview, name, modules)
                staged[wheel.name] = mapping
        sums = {p.name: file_sha256(p) for p in sorted(preview.glob("*.whl"))}
        if sums.keys() != base | staged.keys():
            raise ValueError("Missing or unexpected wheel")
        reviewed = inventory(preview)
        if {row["wheel"] for row in reviewed.values()} != sums.keys():
            raise ValueError("Incomplete operator plan inspection")
        snapshot = keyword_snapshot()
        (preview / KEYWORDS).write_bytes(validation.canonical(snapshot))
        info = dict(file=KEYWORDS, sha256=file_sha256(preview / KEYWORDS),
                    source_sha256=snapshot["sha256"], active=len(snapshot["active"]), retired=len(snapshot["retired"]))
        report = dict(form_info=info, previous_manifest_sha256=pin, retained=retained, superseded=superseded,
                      regrouped=staged, wheels=sums, operator_plans=len(reviewed),
                      deferred=sorted(available - selected), published=False, release_ready=False,
                      acceptance=False, make_latest=False,
                      scope="Package review only. New identities need target application approval and run evidence.")
        if maintenance:
            from scripts.library_maintenance import review

            proof = review(preview, reviewed, maintenance_proofs)
            for upgrade in superseded.values():
                for row in upgrade["comparisons"]:
                    row["fresh_execution"] = True
            report.update(maintenance=proof, release_ready=True,
                          scope="Independent operator wheels tested with Studio 1.0.2 on Windows and Linux. "
                                "Studio 1.0.1 binaries cannot execute these new identities.")
        (preview / "inventory.json").write_bytes(validation.canonical(report))
        checked = {**sums, KEYWORDS: info["sha256"], "inventory.json": file_sha256(preview / "inventory.json")}
        (preview / "SHA256SUMS.txt").write_bytes("".join(f"{v}  {k}\n" for k, v in checked.items()).encode())
        preview.rename(out)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--released", type=Path, required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--add", choices=sorted(GROUPS), help="Stage just one new group alongside prior wheels")
    parser.add_argument("--maintenance-proofs", type=Path, help="Windows and Linux replay and asset receipts")
    args = parser.parse_args()
    result = stage(args.released, args.manifest_sha256, args.out, add=args.add,
                   maintenance_proofs=args.maintenance_proofs)
    print(json.dumps(dict(wheels=len(result["wheels"]), retained=len(result["retained"]),
                          superseded=len(result["superseded"]),
                          candidates={k: len(v) for k, v in result["regrouped"].items()},
                          deferred=result["deferred"], published=False)))
