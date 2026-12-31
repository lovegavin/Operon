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

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi.capsules import documentation, interpreter, validation
from operonsi.libraries import official
from operonsi.libraries.manifest import operator_declaration, operator_entries
from operonsi.libraries.package import build_library_wheel, file_sha256, read_library_wheel, wheel_filename
from scripts import check_docs
from scripts.build_studio_libraries import BUILDERS, builder_wheel as _wheel
from scripts.verify_operator_assets import inventory, operators as wheel_operators


# Only unpublished components move. Never resolve a saved binding to a new group.
GROUPS = {
    "operonsi-analysis": (
        "alignment", "annotation", "grayscale", "similarity",
        "agreement", "binomial", "partial", "posthoc", "probability", "bivariate",
    ),
    "operonsi-modeling": ("calibration", "diagnostics", "forecast", "glm"),
}
CANDIDATE = "1.0.0-rc.2"
KEYWORDS = "form-info.json"
ANCHOR_PIN = "2dc26e5d85d4996b9c1e49952cec30f01316fcd399200a2ae5360b351d958b7e"
ARCHIVE_PIN = official.ARCHIVE_PIN
# Both ends of this completed transition are immutable Operon distributions.
# Never derive their filenames from the current package builder.
ANCHOR_TABLE = "operon_table_library-1.4.0-py3-none-any.whl"
SOURCE_UPGRADES = {
    f"operon_library-operon-{name}-{before}-py3-none-any.whl":
    f"operon_library-operon-{name}-{after}-py3-none-any.whl"
    for name, before, after in (
        ("association", "1.0.0", "1.0.1"), ("classification", "1.0.1", "1.0.2"),
        ("influence", "1.0.0", "1.0.1"), ("matrix", "1.3.0", "1.3.1"),
        ("partition", "1.1.0", "1.1.1"), ("seed", "2.7.0", "2.7.1"),
        ("spatial", "1.4.0", "1.4.1"), ("statistics", "1.5.0", "1.5.1"),
        ("twosample", "1.0.0", "1.0.1"),
    )
}
SOURCE_UPGRADES[ANCHOR_TABLE] = "operon_table_library-1.4.1-py3-none-any.whl"


def _check_archive(report):
    """Inspect the pinned 1.0.2 receipt without granting a new release permission."""
    if (report["previous_manifest_sha256"] != ANCHOR_PIN or report["regrouped"] or report["retained"]
            or report["make_latest"] is not False or report["published"] is not False
            or report["release_ready"] is not True or report["acceptance"] is not False
            or report["wheels"].keys() != set(SOURCE_UPGRADES.values())
            or report["superseded"].keys() != SOURCE_UPGRADES.keys()
            or report["maintenance"]["tested_studio"] != "1.0.2"
            or report["maintenance"]["systems"].keys() != {"linux", "win32"}):
        raise ValueError("Invalid historical maintenance set")
    count = 0
    for old, value in report["superseded"].items():
        if (value["replacement"] != SOURCE_UPGRADES[old]
                or value["sha256"] != report["wheels"][value["replacement"]]
                or not value["comparisons"] or not all(c["fresh_execution"] is True for c in value["comparisons"])):
            raise ValueError("Missing historical maintenance execution evidence")
        count += len(value["comparisons"])
    if count != report["operator_plans"] or count != 85:
        raise ValueError("Incomplete historical operator inventory")


def require_current(pin, wheels, *, preview=False):
    if pin in (ANCHOR_PIN, ARCHIVE_PIN) or any(name.startswith("operon_") for name in wheels):
        raise ValueError("Historical Operon distributions are read-only and cannot authorize OperonSI builds")
    candidates = {wheel_filename(name, CANDIDATE) for name in GROUPS}
    for filename in wheels:
        if "-" in CANDIDATE and filename in candidates:
            if not preview:
                raise ValueError("A candidate cannot be published as a final library")
        else:
            official.identity(filename)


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


def _prior(folder, pin, *, with_report=False):
    manifest = folder / "SHA256SUMS.txt"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("Missing previous release checksum list")
    raw = manifest.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError("Previous release checksum list differs from the supplied digest")
    wheels, report = {}, {}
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
    if pin == ANCHOR_PIN and wheels.keys() != SOURCE_UPGRADES.keys():
        raise ValueError("Unexpected 1.0.1 wheel inventory")
    if any(name.startswith("operon_") for name in wheels) and any(name.startswith("operonsi_") for name in wheels):
        raise ValueError("Mixed historical and current wheel identities")
    if pin == ARCHIVE_PIN and "inventory.json" not in seen:
        raise ValueError("Missing historical inventory")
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
        if pin == ARCHIVE_PIN:
            _check_archive(report)
        elif "historical" in report:
            _check_preview(report)
    return (wheels, report) if with_report else wheels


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
    if len(modules) != len(BUILDERS):
        raise ValueError("Duplicate library builder")
    groups = {name: [modules["operonsi-" + key] for key in members] for name, members in GROUPS.items()}
    chosen = [_wheel(module) for group in groups.values() for module in group]
    if len(chosen) != len(set(chosen)) or set(chosen).intersection(previous):
        raise ValueError("Duplicate or already published component")
    prior_groups = {wheel_filename(name, CANDIDATE) for name in groups}
    if set(chosen).union(set(previous) - prior_groups) != set(map(_wheel, BUILDERS)):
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


def _base_builders():
    grouped = {"operonsi-" + member for members in GROUPS.values() for member in members}
    return {_wheel(module): module for module in BUILDERS if module.LIBRARY["name"] not in grouped}


def _check_preview(report):
    history = report["historical"]
    old = history["wheels"]
    entries = {**dict(sorted(old.items())), KEYWORDS: history["form_info_sha256"],
               "inventory.json": history["inventory_sha256"]}
    original = "".join(f"{value}  {name}\n" for name, value in entries.items()).encode("ascii")
    if (history["manifest_sha256"] != ARCHIVE_PIN or sha256(original).hexdigest() != ARCHIVE_PIN
            or old.keys() != set(SOURCE_UPGRADES.values()) or old.keys() & report["wheels"].keys()
            or report["superseded"] or "maintenance" in report
            or any(report[key] is not False for key in
                   ("published", "release_ready", "make_latest", "acceptance", "fresh_execution"))):
        raise ValueError("Invalid historical reference or publication claim in local preview")
    rebuilt, retained = report["rebuilt"], report["retained"]
    expected = set(_base_builders()) if report["previous_manifest_sha256"] == ARCHIVE_PIN else set()
    base = {**rebuilt, **retained}
    if (rebuilt.keys() != expected or (rebuilt and retained)
            or not base.items() <= report["wheels"].items() or base.keys() & report["regrouped"].keys()
            or base.keys() | report["regrouped"].keys() != report["wheels"].keys()):
        raise ValueError("Invalid rebuilt or retained preview inventory")


def _rebuild_base(preview):
    builders = _base_builders()
    for name, builder in builders.items():
        if builder.build(preview) != preview / name:
            raise ValueError("Unexpected source wheel")
    result = {}
    for name in builders:
        path = preview / name
        pair = official.identity(name)
        approved = {key for key in interpreter.PUBLISHED_IDENTITIES if key[:2] == pair}
        identities = set()
        for meta, files in wheel_operators(path):
            key = meta["library_id"], meta["library_version"], meta["operator_id"]
            interpreter.check_trusted({key: (meta, files["operator.py"].decode())})
            identities.add(key)
        if not approved or identities != approved:
            raise ValueError("Incomplete current source preview")
        result[name] = file_sha256(path)
    return result


def _replayed_updates(folder, filename, reviewed, replays):
    """Bind fresh measurements to the exact new wheel on each platform."""
    from scripts import library_maintenance
    from scripts.build_operator_runtime import SHA256

    expected = {key: row for key, row in reviewed.items() if row["wheel"] == filename}
    runs, systems = {}, {}
    if replays is not None:
        executables = set()
        for system in library_maintenance.SYSTEMS:
            raw = (replays / (system + ".json")).read_bytes()
            report = json.loads(raw)
            if report["platform"] != system or report["runtime_sha256"] != SHA256:
                raise ValueError("Wrong replay platform or operator runtime")
            selected = [r for r in report["results"] if r["wheel"] == filename]
            systems[system] = library_maintenance._indexed(selected, expected)
            binaries = {r["execution"]["executable_sha256"] for r in selected}
            if len(binaries) != 1 or binaries & executables:
                raise ValueError("Expected separate Windows and Linux operator runtimes")
            executables.update(binaries)
            runs[system] = sha256(raw).hexdigest()

    rows = []
    for meta, files in wheel_operators(folder / filename):
        key = meta["library_id"], meta["library_version"], meta["operator_id"]
        interpreter.check_trusted({key: (meta, files["operator.py"].decode())})
        cases = json.loads(files["validation.json"])["cases"]
        measurements = {}
        inputs = None
        for system, index in systems.items():
            calls = library_maintenance._measure(index[key], meta, cases)
            current = [(call["inputs_sha256"], call["parameters"]) for call in calls]
            if inputs is not None and current != inputs:
                raise ValueError("Different operator inputs across platforms")
            inputs = current
            measurements[system] = dict(calls=len(calls), comparisons=len(cases))
        rows.append(dict(candidate=list(key), fresh_execution=bool(systems), systems=measurements))
    return rows, runs


def _stage_updates(released, pin, out, previous, add, replays):
    """Append an independent version without regrouping published components."""
    from scripts import library_delivery

    require_current(pin, previous)
    builders = {builder.LIBRARY["name"]: builder for builder in BUILDERS}
    available = {name for name, builder in builders.items() if _wheel(builder) not in previous}
    if add is not None and add not in available:
        raise ValueError("Select an unpublished official library version")
    if replays is not None and add is None:
        raise ValueError("Select a single new library for publication")
    selected = sorted(available) if add is None else [add]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp) / "cumulative"
        folder.mkdir()
        for name, digest in previous.items():
            target = folder / name
            target.write_bytes((released / name).read_bytes())
            if file_sha256(target) != digest:
                raise ValueError("Retained package changed")
        added = []
        for name in selected:
            builder = builders[name]
            filename = _wheel(builder)
            if builder.build(folder) != folder / filename:
                raise ValueError("Unexpected official library output")
            added.append(filename)
        expected = previous.keys() | set(added)
        if {p.name for p in folder.iterdir()} != expected:
            raise ValueError("Unexpected cumulative release files")
        wheels = {name: file_sha256(folder / name) for name in sorted(expected)}
        if not previous.items() <= wheels.items():
            raise ValueError("Retained package changed")
        reviewed = inventory(folder)
        updates, runs = {}, {}
        for filename in added:
            updates[filename], runs = _replayed_updates(folder, filename, reviewed, replays)
        snapshot = keyword_snapshot()
        (folder / KEYWORDS).write_bytes(validation.canonical(snapshot))
        info = dict(file=KEYWORDS, sha256=file_sha256(folder / KEYWORDS),
                    source_sha256=snapshot["sha256"], active=len(snapshot["active"]), retired=len(snapshot["retired"]))
        report = dict(previous_manifest_sha256=pin, retained=previous, superseded={}, wheels=wheels,
                      form_info=info, operator_plans=len(reviewed), regrouped=updates, runs=runs,
                      published=False, acceptance=False, make_latest=False, release_ready=bool(runs),
                      deferred=sorted(available - set(selected)))
        if runs:
            library_delivery.check_ready(report, folder)
        (folder / "inventory.json").write_bytes(validation.canonical(report))
        sums = {**wheels, KEYWORDS: info["sha256"], "inventory.json": file_sha256(folder / "inventory.json")}
        (folder / "SHA256SUMS.txt").write_bytes("".join(f"{v}  {k}\n" for k, v in sums.items()).encode())
        folder.rename(out)
    return report


def stage(released, pin, out, *, add=None, maintenance_proofs=None, replays=None):
    if os.path.lexists(out):
        raise FileExistsError(out)
    previous, prior_report = _prior(released, pin, with_report=True)
    if maintenance_proofs is not None:
        raise ValueError("The historical Studio maintenance transition is read-only")
    if {p.name for p in released.glob("*.whl")} != previous.keys():
        raise ValueError("Unexpected wheel outside the previous checksum list")
    if pin != ARCHIVE_PIN and prior_report.get("release_ready") is True:
        from scripts import library_delivery

        library_delivery.check_ready(prior_report, released)
        return _stage_updates(released, pin, out, previous, add, replays)
    if replays is not None:
        raise ValueError("Replay evidence requires a released OperonSI predecessor")
    if pin == ARCHIVE_PIN:
        # Old bytes stay in their archive. Build all current identities from local sources.
        historical = dict(manifest_sha256=pin, wheels=previous, form_info_sha256=file_sha256(released / KEYWORDS),
                          inventory_sha256=file_sha256(released / "inventory.json"))
        retained, base = {}, set(_base_builders())
    else:
        require_current(pin, previous, preview=True)
        historical = prior_report.get("historical")
        retained, base = previous, set(previous)
    groups = _plan(base)
    existing = {name for name in groups if wheel_filename(name, CANDIDATE) in retained}
    available = groups.keys() - existing
    selected = available if add is None else {add}
    if not selected or not selected <= available:
        raise ValueError("Select a new, known library group")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        root = Path(temp)
        preview = root / "preview"
        preview.mkdir()
        rebuilt = _rebuild_base(preview) if pin == ARCHIVE_PIN else {}
        for name, digest in retained.items():
            wheel = preview / name
            wheel.write_bytes((released / name).read_bytes())
            if file_sha256(wheel) != digest:
                raise ValueError(f"Changed during copy: {name}")
            package = read_library_wheel(wheel)
            if name != wheel_filename(package["name"], package["version"]):
                raise ValueError(f"Previous wheel name differs from library identity: {name}")
        staged = {}
        for name, modules in groups.items():
            if name in existing:
                # Rebuild separately to catch a changed payload under an existing identity.
                check, _ = _combine(root, root / "rebuilt", name, modules)
                if file_sha256(check) != retained[check.name]:
                    raise ValueError(f"Conflicting contents for retained library {name}")
            elif name in selected:
                wheel, mapping = _combine(root, preview, name, modules)
                staged[wheel.name] = mapping
        files = sorted(preview.iterdir())
        if ({p.name for p in files} != base | staged.keys()
                or any(p.is_symlink() or not p.is_file() for p in files)):
            raise ValueError("Missing or unexpected wheel or extra asset")
        sums = {p.name: file_sha256(p) for p in files}
        reviewed = inventory(preview)
        if {row["wheel"] for row in reviewed.values()} != sums.keys():
            raise ValueError("Incomplete operator plan inspection")
        snapshot = keyword_snapshot()
        (preview / KEYWORDS).write_bytes(validation.canonical(snapshot))
        info = dict(file=KEYWORDS, sha256=file_sha256(preview / KEYWORDS),
                    source_sha256=snapshot["sha256"], active=len(snapshot["active"]), retired=len(snapshot["retired"]))
        report = dict(form_info=info, previous_manifest_sha256=pin, retained=retained, superseded={},
                      regrouped=staged, wheels=sums, operator_plans=len(reviewed),
                      deferred=sorted(available - selected), published=False, release_ready=False,
                      acceptance=False, make_latest=False,
                      scope="Package review only. New identities need target application approval and run evidence.")
        if historical:
            report.update(historical=historical, rebuilt=rebuilt, fresh_execution=False,
                          scope="Local preview only. Archived wheels are read-only references. "
                                "Current sources require independent execution evidence and publication review.")
            _check_preview(report)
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
    parser.add_argument("--add", help="Stage one new library version alongside prior wheels")
    parser.add_argument("--replays", type=Path, help="Directory with linux.json and win32.json replay evidence")
    parser.add_argument("--maintenance-proofs", type=Path, help="Retired Studio 1.0.1 option, rejected for current builds")
    args = parser.parse_args()
    result = stage(args.released, args.manifest_sha256, args.out, add=args.add, replays=args.replays,
                   maintenance_proofs=args.maintenance_proofs)
    print(json.dumps(dict(wheels=len(result["wheels"]), retained=len(result["retained"]),
                          superseded=len(result["superseded"]), rebuilt=len(result.get("rebuilt", {})),
                          historical=len(result.get("historical", {}).get("wheels", {})), release_ready=result["release_ready"],
                          candidates={k: len(v) for k, v in result["regrouped"].items()},
                          deferred=result["deferred"], published=False)))
