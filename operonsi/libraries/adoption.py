"""Static, reviewed package projection under docs/protocol/operator-library.md."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
from pathlib import Path
import re
import tempfile

from ..analysis import AnalysisError, Workspace, _available, _catalog
from ..analysis_files import _publish_csv
from ..capsules import build_material, exchange, frozen, validation
from ..capsules.sources import collect
from ..file_browse import (Visibility, _pinned_folder, checked_material, maintenance_root, open_visible_file,
                           provision, public_path)
from ..graphs.bindings import _identity, operator_ref, reference_key, validate_declaration
from .manifest import (LIBRARY_MANIFEST_FILE, LibraryError, canonical_library, invalid, operator_entries,
                       validate_library_name, validate_manifest)
from .package import WHEEL_DIST, _write_wheel, canonical_json_bytes, payload_digest, wheel_filename


def _declaration(key, pair):
    prefix = frozen._operator_dir(key)
    return {"id": key[2], "origin": operator_ref(key), "title": key[2],
            "entry": prefix.replace("/", ".") + ".operator.run",
            **{k: v for k, v in pair[0].items() if k not in operator_ref(key)}}


def projected(library, capsule, operators):
    return {"library": library, "capsule_id": capsule,
            "operators": [_declaration(key, operators[key]) for key in sorted(operators)]}


def _files(operators):
    files = {}
    for key, (declaration, source) in operators.items():
        prefix = frozen._operator_dir(key) + "/"
        files[prefix + "operator.json"] = canonical_json_bytes(declaration)
        for name, text in frozen._source_files(source, declaration["assets"]).items():
            files[prefix + name] = text.encode()
        material = dict(operators.material.get(key, {}))
        files[prefix + "operator.md"] = material.pop("operator.md", operators.companions[key]["operator.md"])
        files[prefix + "validation.json"] = operators.companions[key]["validation.json"]
        files[prefix + "build.json"] = canonical_json_bytes(build_material.manifest(key, (declaration, source), material))
    return files


def read_operator(payload, key):
    prefix = frozen._operator_dir(key)
    texts = {name: raw.decode("utf-8") for name, raw in payload.items() if name.startswith(prefix + "/")}
    pair = frozen._object(texts[prefix + "/operator.json"]), frozen._read_source(prefix, texts)
    material = build_material.read(key, pair, frozen._object(texts[prefix + "/build.json"]))
    return pair, material


def validate_collection(document, payload, library):
    """Accept only the exact operator projection, even when supplied a renamed wheel."""
    try:
        capsule = document["capsule_id"]
        if (not isinstance(capsule, str) or not re.fullmatch("cap_[0-9a-f]{64}", capsule)
                or not isinstance(payload, dict) or not isinstance(document["operators"], list)
                or not document["operators"] or library["version"] != "1.0.0"):
            raise ValueError
        operators = frozen.Operators()
        definitions = {}
        for row in document["operators"]:
            key = reference_key(row["origin"])
            if key in operators:
                raise ValueError
            pair, material = read_operator(payload, key)
            validate_declaration(pair[0])
            companions = validation.companions(payload, frozen._operator_dir(key) + "/operator.py")
            validation.check_files(key, pair, companions, definitions=definitions)
            operators[key] = pair
            operators.companions[key] = companions
            operators.material[key] = material
        expected = projected(library, capsule, operators)
        if (canonical_json_bytes(expected["operators"]) != canonical_json_bytes(document["operators"])
                or payload != _files(operators)):
            raise ValueError
        return expected
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        raise invalid("Invalid operator collection projection", "operators") from None


def _check_conflicts(data, manifest, files):
    rows = list(operator_entries(manifest, files))
    keys = {_identity(meta) for meta, _, _ in rows}
    if len(keys) != len(rows):
        raise invalid("Duplicate operator identity")
    current, _, conflicts = _available(data, _catalog(), requested=keys)
    entries = {entry for _, entry, _ in rows}
    for meta, entry, row in rows:
        key = _identity(meta)
        if "origin" in row:
            pair, material = read_operator(files, key)
        else:
            pair = meta, collect(entry, files, assets=meta["assets"], other_entries=entries)
            material = build_material.snapshot(files, entry)
        companions = validation.companions(files, entry)
        validation.check_files(key, pair, companions)
        if key in conflicts or key in current and (
                pair != current[key] or material != current.material.get(key, {})
                or any(companions[name] != current.companions[key].get(name)
                       for name in ("validation.json", "operator.md"))):
            raise LibraryError("library_identity_conflict", "An installed identity has different contents")


def _require(ws):
    if not ws.admin or not maintenance_root(ws):
        raise AnalysisError("permission_denied", "Administrator required")


def adopt(ws, file, accounts, *, name=None, sha256=None, authorize=None):
    _require(ws)
    checked_material(ws, file, "shared_capsule")
    with open_visible_file(ws, file) as (_, stream, size, check):
        raw = exchange.read_bytes(stream, expected=size)
        digest = hashlib.sha256(raw).hexdigest()
        if sha256 is not None and sha256 != digest:
            raise AnalysisError("capsule_changed", "Review the selected shared capsule again")
        document, (_, _, operators), _ = Workspace._incoming_plan(raw, inspect_only=True)
        capsule = document["capsule_id"]
        name = validate_library_name(capsule if name is None else name)
        library = {"name": name, "version": "1.0.0"}
        manifest = projected(library, capsule, operators)
        files = _files(operators)
        validate_manifest(manifest, files)
        _check_conflicts(ws.data, manifest, files)
        result = {**library, "sha256": digest, "capsule_id": capsule, "reviewed": sha256 is not None,
                  "origin": file, "subset": True,
                  "operators": [operator_ref(key) for key in sorted(operators)]}
        if sha256 is None:
            return result
        payload = canonical_library(manifest, package_sha256=payload_digest(manifest, files))
        prefix = f"{WHEEL_DIST}/{name}/"
        members = {prefix + LIBRARY_MANIFEST_FILE: canonical_json_bytes(payload),
                   **{prefix + path: raw for path, raw in files.items()}}
        filename = wheel_filename(name, library["version"])
        with tempfile.TemporaryDirectory(dir=ws.data) as temporary:
            path = Path(temporary) / filename
            _write_wheel(path, members)
            wheel = path.read_bytes()
        provision(ws, shared=True)
        folder = maintenance_root(ws) / "operator-packages"
        with _pinned_folder(Visibility(ws), folder, listing=True) as (directory, fd, verify):
            if authorize:
                authorize()
            _require(ws)
            check()
            try:
                _publish_csv(directory, fd, verify, filename, wheel)
            except FileExistsError:
                raise AnalysisError("output_conflict", "Choose another collection name") from None
        result.update(file=public_path(ws, folder / filename), wheel_sha256=hashlib.sha256(wheel).hexdigest())
        accounts.record_audit("library.adopt", account=ws.username,
                              details={**result, "reviewer_created_at": ws.created_at})
        return result


@contextmanager
def _snapshot(ws, file):
    from .installer import _workspace_package, _check_registered_identities

    _require(ws)
    checked_material(ws, file, "library")
    with open_visible_file(ws, file) as (origin, stream, size, check), tempfile.TemporaryDirectory(dir=ws.data) as tmp:
        path = Path(tmp) / origin.name
        with path.open("xb") as out:
            while block := stream.read(256 * 1024):
                out.write(block)
        check()
        if path.stat().st_size != size:
            raise AnalysisError("input_changed", "Package changed")
        package, expected = _workspace_package(path)
        if path.name != expected:
            raise LibraryError("library_wheel_invalid", "Unexpected wheel name")
        manifest, files = package["manifest"], package["files"]
        _check_registered_identities(manifest, files)
        _check_conflicts(ws.data, manifest, files)
        result = {**manifest["library"], "sha256": package["digest"], "origin": file,
                  "operators": [operator_ref(_identity(meta)) for meta, _, _ in operator_entries(manifest, files)]}
        if "capsule_id" in manifest:
            result.update(capsule_id=manifest["capsule_id"], subset=True)
        yield path, result, check


def review(ws, file):
    with _snapshot(ws, file) as (_, result, _):
        return result


def apply(ws, file, sha256, accounts, *, authorize=None, replace=False):
    from .installer import install_library

    with _snapshot(ws, file) as (path, reviewed, check):
        if reviewed["sha256"] != sha256:
            raise AnalysisError("library_digest_mismatch", "Review the updated wheel again")
        if type(replace) is not bool:
            raise AnalysisError("invalid_argument", "Invalid replacement option")

        def confirm():
            if authorize:
                authorize()
            _require(ws)
            check()

        result = install_library(ws.data, path, replace=replace, expected_sha256=sha256, confirm=confirm)
        result.pop("path", None)
        accounts.record_audit("library.apply", account=ws.username,
                              details={**reviewed, "reviewer_created_at": ws.created_at})
        return {**result, **reviewed}
