"""Bind renamed libraries to the original reviews under docs/protocol/operator.md."""

from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path

import pytest

from operonsi import table_wheel
from operonsi.capsules import interpreter, validation
from operonsi.graphs.bindings import operator_ref
from operonsi.libraries.manifest import operator_entries
from operonsi.libraries.package import read_library_wheel


RELEASES = {
    "agreement": "1.0.0", "alignment": "1.0.0", "annotation": "1.0.0", "association": "1.0.1",
    "binomial": "1.0.0", "bivariate": "1.0.0", "calibration": "1.0.0", "classification": "1.0.2",
    "diagnostics": "1.0.0", "forecast": "1.0.0", "glm": "1.0.0", "grayscale": "1.0.0",
    "influence": "1.0.1", "matrix": "1.3.1", "partial": "1.0.0", "partition": "1.1.1",
    "posthoc": "1.0.0", "probability": "1.0.0", "seed": "2.7.1", "similarity": "1.0.0",
    "spatial": "1.4.1", "statistics": "1.5.1", "twosample": "1.0.1",
}


def _renamed(key, prefix):
    library, version, name = key
    assert library.startswith("operon-")
    if library == "operon-seed":
        assert name.startswith("operon-seed.")
        name = prefix + "seed." + name.removeprefix("operon-seed.")
    return prefix + library.removeprefix("operon-"), version, name


def test_rename_preserves_previous_approvals_without_copying_older_versions():
    # Snapshot before the rename. The unrelated tables library retains its existing name.
    previous = {k: v for k, v in interpreter._APPROVED.items() if k[0].startswith("operon-")}
    evidence = {k: v for k, v in validation._REVIEWED.items() if k[0].startswith("operon-")}

    def digest(entries):
        return sha256(validation.canonical(sorted(entries.items()))).hexdigest()

    assert digest(previous) == "97fac8a2c2ce4061b9f12c5d42a79df831822774bc4563f4905d069c6b19719d"
    assert digest(evidence) == "984e3d4701af596c72af6cf512bdd43b6651cd0a50360b6d2fe471e0901629c6"
    assert digest(interpreter._BEFORE_PORT_DIGESTS) == "424932a27a25217f1f99e3383d6905269d3bf1f6118de3779407eb46b43f684c"
    for prefix in ("operonai-", "operonsi-"):
        expected = {_renamed(k, prefix) for k in previous if RELEASES.get(k[0].removeprefix("operon-")) == k[1]}
        assert len(expected) == 119
        if prefix == "operonsi-":
            patch = {(lib, "1.3.2", name) for lib, version, name in expected if lib == "operonsi-matrix"}
            assert len(patch) == 5 and patch.isdisjoint(expected)
            expected |= patch
        approved = {k: v for k, v in interpreter._APPROVED.items() if k[0].startswith(prefix)}
        reviewed = {k: v for k, v in validation._REVIEWED.items() if k[0].startswith(prefix)}
        assert approved.keys() == reviewed.keys() == expected
        assert expected.isdisjoint(interpreter._BEFORE_PORT_DIGESTS)
        if prefix == "operonai-":
            assert digest(approved) == "2ff83ddd0db84f58c4e7bda8ab709dbb35d6e7f70de2cd13ebaa575def5fcc2e"
            assert digest(reviewed) == "a40502fb21602975105533320376a50d50097ddaa92464ad1e60d960ba79a86e"


@pytest.mark.parametrize("library", RELEASES)
def test_rebuilt_wheel_differs_only_by_identity_and_bound_declaration_digest(library, tmp_path, record_property):
    module = "official" if library == "seed" else library
    builder = import_module(f"scripts.build_{module}_library")
    if library == "matrix":
        # The patch changed code. Compare the actual rename against the original wheel.
        if not (path := os.environ.get("OPERONSI_MATRIX_131")):
            pytest.skip("Requires the original operonsi-matrix 1.3.1 wheel")
        raw = Path(path).read_bytes()
        assert sha256(raw).hexdigest() == "6a2db6d7806dd7723027b19927e5aa643460db987b5992688ab25533abf1d6c1"
        wheel = tmp_path / Path(path).name
        wheel.write_bytes(raw)
    else:
        wheel = builder.build(tmp_path)
    package = read_library_wheel(wheel)
    files = package["files"]
    old_release = "operon-" + library, RELEASES[library]
    originals = {_renamed(k, "operonsi-"): k for k in interpreter.PUBLISHED_IDENTITIES if k[:2] == old_release}
    assert originals
    observations = []
    for metadata, entry, _ in operator_entries(package["manifest"], files):
        key = metadata["library_id"], metadata["library_version"], metadata["operator_id"]
        old = originals.pop(key)
        source = files[entry].decode("utf-8")
        parts = validation.companions(files, entry)
        raw = parts["validation.json"]
        document = json.loads(raw)
        assert parts["operator.json"] == validation.canonical(metadata)
        interpreter.check_trusted({key: (metadata, source)})
        validation.check(key, (metadata, source), raw)

        # Undo only identity fields. Both past reviews must authenticate the precise
        # implementation, declaration, cases, measured deviations and limitations.
        previous = _renamed(old, "operonai-")
        for historical in (previous, old):
            prior = dict(metadata, **operator_ref(historical))
            prior_digest = sha256(validation.canonical(prior)).hexdigest()
            prior_evidence = validation.canonical(dict(document, operator=operator_ref(historical),
                                                       metadata_sha256=prior_digest))
            interpreter.check_trusted({historical: (prior, source)})
            validation.check(historical, (prior, source), prior_evidence)
            assert interpreter._APPROVED[historical] == (prior_digest, sha256(files[entry]).hexdigest())
            assert validation._REVIEWED[historical] == sha256(prior_evidence).hexdigest()
            with pytest.raises(ValueError, match="unapproved operator metadata"):
                interpreter.check_trusted({key: (prior, source)})
            with pytest.raises(ValueError, match="mismatched operator validation evidence"):
                validation.check(key, (metadata, source), prior_evidence)
        assert interpreter._APPROVED[key] == (sha256(parts["operator.json"]).hexdigest(), sha256(files[entry]).hexdigest())
        assert validation._REVIEWED[key] == sha256(raw).hexdigest()
        observations.append(dict(original=old, previous=previous, renamed=key, cases=len(document["cases"]),
                                 source=interpreter._APPROVED[key][1], original_validation=validation._REVIEWED[old],
                                 previous_validation=validation._REVIEWED[previous],
                                 original_metadata=interpreter._APPROVED[old][0],
                                 previous_metadata=interpreter._APPROVED[previous][0],
                                 renamed_metadata=interpreter._APPROVED[key][0],
                                 renamed_validation=validation._REVIEWED[key]))

        with pytest.raises(ValueError, match="unapproved operator source"):
            interpreter.check_trusted({key: (metadata, source + "\n")})
        changed = dict(metadata, python_runtime=dict(metadata["python_runtime"], version="3.12.15"))
        with pytest.raises(ValueError, match="unapproved operator metadata"):
            interpreter.check_trusted({key: (changed, source)})
        document["cases"][0]["limitations"] += " (edited)"
        with pytest.raises(ValueError, match="differs from the reviewed"):
            validation.check(key, (metadata, source), validation.canonical(document))
    assert not originals
    record_property("operator_identity_migration", json.dumps(observations))


def test_matrix_patch_keeps_old_identities_and_checks_each_new_review(tmp_path):
    from scripts.build_matrix_library import build
    from test_delivered_operator_inventory import _delivered

    entries = _delivered([build(tmp_path)])
    assert len(entries) == 5 and sum(len(row["comparisons"]) for row in entries.values()) == 9
    modified = set()
    for key, row in entries.items():
        assert key[:2] == ("operonsi-matrix", "1.3.2")
        previous = (key[0], "1.3.1", key[2])
        if row["files"]["operator.py"] != interpreter._APPROVED[previous][1]:
            modified.add(key[2])
        assert row["files"]["validation.json"] != validation._REVIEWED[previous]
    assert modified == {"matrix.read_mtx", "matrix.to_mtx"}


def test_source_text_readers_match_static_registration(record_property):
    from operonsi_sdk.declarations import DeclarationCompiler, source_declarations
    from scripts.build_official_library import SEED

    registry = (SEED / "operonsi/builtin_packages.json").read_bytes()
    package, = [v for v in json.loads(registry)["packages"] if v["name"] == "operonsi-readers"]
    compiler = DeclarationCompiler(SEED)
    bindings = {}
    for name in ("TxtReader", "CsvReader", "TsvReader"):
        row, = [v for v in package["descriptors"] if v["id"] == name]
        entry = row["entry_point"]
        module, cls = entry.split(":")
        assert cls == name
        compiler.capture(entry)
        path = SEED / (module.replace(".", "/") + ".py")
        definition, = [d for d in source_declarations(path, module) if d["entry_point"] == entry]
        assert compiler.compile(definition) == row
        bindings[entry] = dict(code_sha=row["code_sha"], declaration_sha=row["declaration_sha"],
                               entry_file_sha256=sha256(path.read_bytes()).hexdigest())
    compiler.verify()
    record_property("text_reader_bindings", json.dumps(dict(bindings=bindings, acceptance=False,
                    registry_sha256=sha256(registry).hexdigest())))


def test_table_patch_preserves_reviewed_cases_and_prior_versions(record_property):
    root = Path(__file__).resolve().parents[1] / "library/tables"
    original, current = "1.4.1", "1.4.2"

    def previous(entries):
        old = sorted((k, v) for k, v in entries.items() if k[0] == "tables" and k[1] != current)
        return sha256(validation.canonical(old)).hexdigest()

    assert previous(interpreter._APPROVED) == "0ea83b982cb15866ed01af2be78c0a31a7fa6a8e015bfa28b43c62d4f6e9dcfa"
    assert previous(validation._REVIEWED) == "afde18fac40c6d1205007f962ea8a5a1b1b4aed3135bcb2c49aff2a7d048834b"
    assert {p.parent.name for p in root.glob("*/operator.json")} == table_wheel.ALL
    rows = []
    for name in sorted(table_wheel.ALL):
        key = "tables", current, name
        old = "tables", original, name
        metadata = json.loads((root / name / "operator.json").read_bytes())
        source = (root / name / "operator.py").read_bytes().decode()
        evidence = (root / name / "validation.json").read_bytes()
        interpreter.check_trusted({key: (metadata, source)})
        validation.check(key, (metadata, source), evidence)
        # The tables project keeps its original whitespace in the reviewed evidence.
        prior = dict(metadata, library_version=original)
        before, after = interpreter._APPROVED[old], interpreter._APPROVED[key]
        assert before[0] != after[0] and before[1] == after[1]
        prior_raw = evidence.replace(b'"library_version": "1.4.2"', b'"library_version": "1.4.1"')
        prior_raw = prior_raw.replace(after[0].encode(), before[0].encode())
        interpreter.check_trusted({old: (prior, source)})
        validation.check(old, (prior, source), prior_raw)
        assert json.loads(prior_raw)["cases"] == json.loads(evidence)["cases"]
        with pytest.raises(ValueError, match="mismatched operator validation evidence"):
            validation.check(key, (metadata, source), prior_raw)
        rows.append(dict(previous=old, current=key, cases=len(json.loads(evidence)["cases"]),
                         source=before[1], previous_validation=validation._REVIEWED[old],
                         validation=validation._REVIEWED[key]))
    assert sum(r["cases"] for r in rows) == 6
    record_property("table_identity_migration", json.dumps(rows))


def test_current_and_original_method_selection_covers_each_binding_once():
    from scripts.build_studio_libraries import BUILDERS
    from test_packaged_scientific_replay import (
        CURRENT_RELEASES, OPERONAI_RELEASES, PRE_MIGRATION, PREVIOUS_RELEASES, REFERENCE_SERIES, TABLES,
        _reference_key, _series,
    )
    from test_release_evidence_inventory import _portable_wheels

    releases = {(b.LIBRARY["name"], b.LIBRARY["version"]) for b in BUILDERS} | {("tables", "1.4.2")}
    assert len(releases) == 24 and releases == CURRENT_RELEASES == PRE_MIGRATION.keys()
    assert len(REFERENCE_SERIES) == 10 and REFERENCE_SERIES.keys() < releases
    assert len(OPERONAI_RELEASES) == 23 and OPERONAI_RELEASES.keys() == releases - {TABLES}
    assert PREVIOUS_RELEASES[("operonsi-matrix", "1.3.1")] == ("operonsi-matrix", "1.3.2")
    assert len(PREVIOUS_RELEASES) == 58 and releases.isdisjoint(PREVIOUS_RELEASES)
    portable = _portable_wheels()
    assert len(portable) == 10 and portable["operon_table_library-1.4.1-py3-none-any.whl"] == ("tables", "1.4.1")
    assert set(portable.values()) == {PRE_MIGRATION[k] for k in REFERENCE_SERIES}
    assert all(k.startswith(("operon_library-operon-", "operon_table_library-")) for k in portable)
    assert _series(("tables", "1.4.1")) == _series(("tables", "1.4.0")) == TABLES
    assert _series(("operon-seed", "2.7.2")) == ("operon-seed", "2.7.2")
    assert _series(("operonai-seed", "2.7.0")) == ("operonai-seed", "2.7.0")
    for group in (REFERENCE_SERIES, PRE_MIGRATION, OPERONAI_RELEASES):
        for current, past in group.items():
            present = {k for k in validation._REVIEWED if k[:2] == current}
            originals = {k for k in validation._REVIEWED if k[:2] == past}
            assert present and {_reference_key(k, past) for k in present} == originals
            assert {_reference_key(k, _series(k)) for k in originals} == present
