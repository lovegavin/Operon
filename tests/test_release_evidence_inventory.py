"""Keep source entries and exact release identities separate per docs/protocol/operator-library.md."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

from operonsi import table_wheel
from operonsi.capsules import interpreter, validation
from operonsi.graphs.bindings import _validate_role, validate_declaration
from operonsi.libraries.manifest import operator_entries
from operonsi.libraries.package import wheel_filename
from scripts import build_matrix_library as matrix, build_statistics_library as statistics
from scripts import build_classification_library as classification, build_partition_library as partition
from scripts import build_influence_library as influence
from scripts import build_agreement_library as agreement
from scripts import build_calibration_library as calibration
from scripts import build_grayscale_library as grayscale
from scripts import build_similarity_library as similarity
from scripts import build_partial_library as partial
from scripts import build_probability_library as probability
from scripts import build_posthoc_library as posthoc
from scripts import build_binomial_library as binomial
from scripts import build_alignment_library as alignment
from scripts import build_annotation_library as annotation
from scripts import build_glm_library as glm
from scripts import build_forecast_library as forecast, build_bivariate_library as bivariate
from scripts import build_association_library as association
from scripts import build_diagnostics_library as diagnostics
from scripts import build_twosample_library as twosample
from test_delivered_operator_inventory import _contents, _delivered, _wheels
from test_packaged_scientific_replay import (
    CURRENT_RELEASES, MAPPING, PREVIOUS_RELEASES, REFERENCE_SERIES, PRE_MIGRATION, TABLES,
    _compare, _reference_key, _runtime_measure, _series, _write,
)
from test_source_evidence_inventory import _review
from test_source_role_inventory import _inventory


def _sha(raw):
    return sha256(raw).hexdigest()


def _filename(pair):
    name, version = pair
    if name == "tables":
        prefix = "operonsi" if pair == TABLES else "operon"
        return f"{prefix}_table_library-{version}-py3-none-any.whl"
    if name.startswith("operon-"):
        return f"operon_library-{name}-{version}-py3-none-any.whl"
    if name.startswith("operonai-"):
        return f"operonai_library-{name}-{version}-py3-none-any.whl"
    return wheel_filename(*pair)


def _portable_wheels():
    releases = {PRE_MIGRATION[pair] for pair in REFERENCE_SERIES}
    return {_filename(pair): pair for pair in releases}


def _prefix(pair):
    if pair[0] == "tables":
        return "library/tables/"
    prefix = pair[0].partition("-")[0]
    assert prefix in {"operon", "operonai", "operonsi"}
    return f"{prefix}_library/{pair[0]}/"


def _pair_map():
    pairs = {key[:2] for key in interpreter.PUBLISHED_IDENTITIES}
    result = {_filename(pair): pair for pair in pairs}
    assert len(result) == len(pairs)
    return result


def _snapshot(base, index, expected, out):
    raw = index.read_bytes()
    assert _sha(raw) == expected, "Unpinned wheel list"
    files = json.loads(raw)
    expected_pairs = _pair_map()
    assert len(files) == len(expected_pairs)
    paths = {}
    for row in files:
        path = (base / row["path"]).resolve()
        assert path.is_relative_to(base.resolve()) and path.name in expected_pairs
        pair = expected_pairs[path.name]
        assert pair not in paths, "Duplicate library release"
        data = path.read_bytes()
        assert _sha(data) == row["sha256"], "Wheel changed"
        paths[pair] = _write(out / path.name, data)
    assert paths.keys() == set(expected_pairs.values())
    return paths


def _historical_payload(pair, raw):
    with ZipFile(BytesIO(raw)) as archive:
        names = archive.namelist()
        assert len(set(names)) == len(names)
        assert not any(n.endswith("/validation.json") for n in names)
        if pair[0] == "tables":
            entries = [(json.loads(archive.read(n)), n.removesuffix("json") + "py")
                       for n in names if n.endswith("/operator.json")]
            files = {entry: archive.read(entry) for _, entry in entries}
        else:
            prefix = _prefix(pair)
            files = {n[len(prefix):]: archive.read(n) for n in names if n.startswith(prefix)}
            manifest = json.loads(files["library.json"])
            assert (manifest["library"]["name"], manifest["library"]["version"]) == pair
            entries = [(meta, entry) for meta, entry, _ in operator_entries(manifest, files)]
    return [(meta, files[entry]) for meta, entry in entries]


def _archived_files(pair, raw):
    """Read all five original files directly, without installing or executing the old release."""
    with ZipFile(BytesIO(raw)) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        prefix = _prefix(pair)
        folders = [p.removesuffix("operator.json") for p in names if p.endswith("/operator.json")]
        assert folders and len(folders) == sum(p.endswith("/validation.json") for p in names)
        declarations = {}
        if pair[0] != "tables":
            manifest = json.loads(archive.read(prefix + "library.json"))
            assert (manifest["library"]["name"], manifest["library"]["version"]) == pair
            files = {p[len(prefix):] for p in names if p.startswith(prefix)}
            declarations = {prefix + path: meta for meta, path, _ in operator_entries(manifest, files)}
            assert len(declarations) == len(folders) == len(manifest["operators"])
        definitions = {}
        for folder in folders:
            assert folder.startswith(prefix)
            parts = {p: archive.read(folder + p) for p in table_wheel.OPERATOR_FILES}
            meta = json.loads(parts["operator.json"])
            key = (*pair, meta["operator_id"])
            if declarations:
                assert declarations[folder + "operator.py"] == meta
            source = parts["operator.py"]
            pair_data = meta, source.decode()
            if "python_runtime" in meta:
                validation.check_files(key, pair_data, parts, definitions=definitions)
            else:
                with pytest.raises(ValueError, match="python_runtime"):
                    validation.check_files(key, pair_data, parts)
                validation._check_contents(key, pair_data, parts, definitions=definitions)
            yield meta, source, parts


def _historical_rows(pair, path):
    raw = path.read_bytes()
    if pair in validation.RELEASES:
        original = _archived_files(pair, raw)
    else:
        original = ((meta, source, {}) for meta, source in _historical_payload(pair, raw))
    rows = {}
    for meta, source, parts in original:
        key = (*pair, meta["operator_id"])
        assert key not in rows and bool(parts) == (key in validation._REVIEWED)
        interpreter.check_trusted({key: (meta, source.decode())}, history=True)
        incompatible = None
        if "python_runtime" in meta:
            assert pair in PREVIOUS_RELEASES and parts
            validate_declaration(meta)
        else:
            with pytest.raises(ValueError, match="python_runtime") as error:
                validate_declaration(meta)
            incompatible = str(error.value)
        # Preserve the separate structural role audit even if runtime admission fails.
        try:
            _validate_role(meta)
        except ValueError as exc:
            role, issue = None, str(exc)
        else:
            inputs = "form" in meta["inputs"].values()
            outputs = "form" in meta["outputs"].values()
            assert inputs or outputs
            role, issue = ("computation" if inputs and outputs else "reader" if outputs else "writer"), None
        hashes = {name: _sha(data) for name, data in parts.items()}
        cases = json.loads(parts["validation.json"])["cases"] if parts else []
        rows[key] = dict(identity=key, wheel=path.name, wheel_sha256=_sha(raw), role=role, files=hashes,
                         source_sha256=_sha(source), metadata_sha256=_sha(validation.canonical(meta)),
                         inputs=meta["inputs"], outputs=meta["outputs"], incompatible_declaration=incompatible,
                         role_error=issue, python_runtime=meta.get("python_runtime"), execution=None,
                         validation_sha256=hashes.get("validation.json"),
                         comparisons=[{k: c[k] for k in ("reference", "metric", "tolerance", "deviation", "conclusion")}
                                      for c in cases], replay=[])
    assert rows.keys() == {key for key in interpreter.PUBLISHED_IDENTITIES if key[:2] == pair}
    return rows


def _current_rows(wheels, scratch, patch):
    from operonsi.assets import blob_store
    from runtime_assets import install

    rows = _delivered(wheels)
    payloads = {w.name: _contents(w) for w in wheels}
    result = {}
    data = scratch / "data"
    data.mkdir(parents=True)
    install(data)
    mapping = Path(__file__).resolve().parents[1] / "assets/tables" / MAPPING
    blob_store.add_asset(data, str(mapping))
    for key, row in sorted(rows.items()):
        name = key[2] if _series(key) == TABLES else key[2].split(".", 1)[1]
        parts = {k: payloads[row["wheel"]][f"{name}/{k}"] for k in row["files"]}
        assert {k: _sha(v) for k, v in parts.items()} == row["files"]
        saved = json.loads(parts["validation.json"])
        metadata = json.loads(parts["operator.json"])
        root = scratch / key[0] / key[1]
        root.mkdir(parents=True, exist_ok=True)
        if _series(key) == TABLES and not (root / MAPPING).exists():
            _write(root / MAPPING, mapping.read_bytes())
        with patch.context() as local:
            local.chdir(root)
            try:
                measured, execution = _runtime_measure(key, parts, root, data, local)
            except pytest.skip.Exception as error:
                pytest.fail(f"Missing reference for {key}: {error}")
        assert all(m["source_sha256"] == saved["source_sha256"] for m in measured)
        live = [c for m in measured for c in m["cases"]]
        replay = [_compare(metadata, old, new) for old, new in zip(saved["cases"], live, strict=True)]
        assert replay and all(r["measurement"]["conclusion"] == "pass" for r in replay)
        result[key] = dict(row, replay=replay, source_sha256=saved["source_sha256"], execution=execution,
                           python_runtime=metadata["python_runtime"], role_error=None,
                           metadata_sha256=saved["metadata_sha256"], validation_sha256=row["files"]["validation.json"],
                           inputs=metadata["inputs"], outputs=metadata["outputs"], incompatible_declaration=None)
    return result


def _count(rows):
    counts = {}
    for role in ("reader", "computation", "writer", None):
        subset = [row for row in rows if row["role"] == role]
        verified = [row for row in subset if row["replay"]]
        counts[role or "unresolved"] = dict(
            listed=len(subset), checked=len(verified),
            passed=sum(all(r["measurement"]["conclusion"] == "pass" for r in row["replay"]) for row in verified),
            comparisons=sum(len(r["replay"]) for r in verified))
    return counts


def _validate(rows, originals, current):
    assert rows.keys() == interpreter.PUBLISHED_IDENTITIES
    assert current <= validation._REVIEWED.keys()
    for key, row in rows.items():
        assert row["identity"] == key
        assert (row["metadata_sha256"], row["source_sha256"]) == tuple(interpreter._APPROVED[key])
        assert row["validation_sha256"] == validation._REVIEWED.get(key)
        assert bool(row["comparisons"]) == (key in validation._REVIEWED)
        assert bool(row["replay"]) == bool(row["execution"]) == (key in current)
        if key in current:
            assert len(row["comparisons"]) == len(row["replay"])
            assert row["python_runtime"] == row["execution"]["declaration"]
            assert row["execution"]["calls"] and not row["incompatible_declaration"]
        elif row["python_runtime"]:
            assert row["comparisons"] and row["incompatible_declaration"] is None
        else:
            assert "python_runtime" in row["incompatible_declaration"]
    assert not {r["entry_file_sha256"] for r in originals} & {r["source_sha256"] for r in rows.values()}
    assert all(r["protocol_role"] is None and r["accepted_validation"] is None for r in originals)
    present = [rows[k] for k in sorted(current)]
    assert len({(k[0], k[2]) for k in current}) == len(present)
    # Compare method coverage across the rename without changing any identity in the report.
    current_by_name = {k[0]: k[:2] for k in current}
    prior_names = {old[0]: now for old, now in PREVIOUS_RELEASES.items()}
    assert set(current_by_name.values()) == CURRENT_RELEASES
    by_library = current_by_name | prior_names
    assert {_reference_key(k, by_library[k[0]]) for k in rows} == set(current)
    counts = _count(rows.values())
    names = {r["id"] for r in originals}
    collisions = [k for k in sorted(current) if k[2].rsplit(".", 1)[-1] in names]
    assert len(names) == len(originals)
    return dict(acceptance=False, official_coverage=None, historic_source_matches=0,
                original_entries=len(originals), source_files=len({r["source"] for r in originals}),
                original_review_roles=Counter(r["review_role"] or "unresolved" for r in originals),
                original_protocol_validations=0, same_local_name_only=collisions,
                registered_identities=len(rows), registered_source_digests=len({r["source_sha256"] for r in rows.values()}),
                registered_counts=counts, active_counts=_count(present), active_identities=len(present),
                archived_missing_runtime=sum(r["python_runtime"] is None for r in rows.values()),
                archived_with_validation=sum(k not in current and bool(v["comparisons"]) for k, v in rows.items()),
                archived_comparisons=sum(len(v["comparisons"]) for k, v in rows.items() if k not in current),
                active_calls=sum(len(r["execution"]["calls"]) for r in present),
                active_and_original_entries=len(originals) + len(present),
                all_versioned_identities_and_original_entries=len(originals) + len(rows),
                registered_without_validation=sum(r["validation_sha256"] is None for r in rows.values()))


@pytest.mark.skipif(not os.getenv("OPERONSI_HISTORY_WHEELS"), reason="Needs pinned historical wheel files")
def test_all_exact_releases_and_original_entries(tmp_path, monkeypatch, record_property):
    index = Path(os.environ["OPERONSI_HISTORY_WHEELS"]).resolve()
    digest = os.environ["OPERONSI_HISTORY_WHEELS_SHA256"]
    paths = _snapshot(Path(os.environ["OPERONSI_HISTORY_ROOT"]), index, digest, tmp_path / "wheels")
    wheels = [*_wheels(tmp_path / "base"), matrix.build(tmp_path / "matrix"),
              statistics.build(tmp_path / "statistics"), partition.build(tmp_path / "partition"),
              classification.build(tmp_path / "classification"), influence.build(tmp_path / "influence"),
              twosample.build(tmp_path / "twosample"), association.build(tmp_path / "association"),
              diagnostics.build(tmp_path / "diagnostics"), agreement.build(tmp_path / "agreement"),
              calibration.build(tmp_path / "calibration"), grayscale.build(tmp_path / "grayscale"),
              similarity.build(tmp_path / "similarity"), partial.build(tmp_path / "partial"),
              probability.build(tmp_path / "probability"), posthoc.build(tmp_path / "posthoc"),
              binomial.build(tmp_path / "binomial"), alignment.build(tmp_path / "alignment"),
              annotation.build(tmp_path / "annotation"), glm.build(tmp_path / "glm"),
              forecast.build(tmp_path / "forecast"), bivariate.build(tmp_path / "bivariate")]
    pairs = {pair for pair, path in paths.items() if path.name in {w.name for w in wheels}}
    assert len(pairs) == len(wheels)
    rows = {}
    for pair, path in paths.items():
        if pair not in pairs:
            rows.update(_historical_rows(pair, path))
    rows.update(_current_rows([paths[pair] for pair in sorted(pairs)], tmp_path / "replay", monkeypatch))
    _, sources = _review()
    originals = _inventory(sources)["rows"]
    current = _delivered(wheels)
    for key, row in current.items():
        assert all(rows[key][name] == value for name, value in row.items())
    summary = _validate(rows, originals, current.keys())
    assert len(paths) == 115 and len(rows) == 777 and len(current) == 123
    # Inspect runtime-less components separately from the superseded runtime-bearing releases.
    for library, versions in {
        "operon-statistics": {"1.0.0": (4, 10), "1.1.0": (7, 17), "1.2.0": (18, 42),
                              "1.3.0": (22, 50), "1.4.0": (24, 53)},
        "operon-partition": {"1.0.0": (8, 24)},
        "operon-matrix": {"1.0.0": (2, 2), "1.1.0": (3, 3), "1.2.0": (5, 7)},
    }.items():
        for version, expected in versions.items():
            entries = {k: r for k, r in rows.items() if k[:2] == (library, version)}
            assert (len(entries), sum(len(r["comparisons"]) for r in entries.values())) == expected
            assert not entries.keys() & current.keys() and all(r["python_runtime"] is None for r in entries.values())
            if library == "operon-statistics":
                assert {k[2] for k in entries} == {"statistics." + n for n in statistics.MEMBERS[version]}
    assert summary["archived_missing_runtime"] == 322 and summary["archived_with_validation"] == 117 + 85 + 123 + 119 + 5
    assert summary["archived_comparisons"] == 236 + 243 + 860 + 854 + 7 and summary["active_calls"] == 860
    assert summary["original_entries"] == 1190 and summary["source_files"] == 1189
    assert summary["registered_source_digests"] == 166 and summary["registered_without_validation"] == 205
    assert len(summary["same_local_name_only"]) == 80
    assert ("operonsi-alignment", "1.0.0", "alignment.join") in summary["same_local_name_only"]
    counts = summary["registered_counts"]
    assert {k: v["listed"] for k, v in counts.items()} == dict(reader=40, computation=671, writer=34, unresolved=32)
    assert {k: v["checked"] for k, v in counts.items()} == dict(reader=5, computation=114, writer=4, unresolved=0)
    assert all(v["checked"] == v["passed"] for v in counts.values())
    assert sum(v["comparisons"] for v in counts.values()) == 862
    assert sum(v["comparisons"] for v in summary["active_counts"].values()) == 862
    report = dict(summary, platform=sys.platform, wheel_list_sha256=digest, original=originals,
                  registered=[dict(rows[k], active=k in current) for k in sorted(rows)])
    raw = validation.canonical(report)
    if out := os.getenv("OPERONSI_HISTORY_REPORT"):
        _write(Path(out), raw)
    record_property("release_inventory", validation.canonical(dict(summary, sha256=_sha(raw))).decode())


@pytest.mark.parametrize("fault", ["duplicate", "changed", "wrong_index", "omitted", "outside"])
def test_history_snapshot_rejects_incomplete_or_changed_sets(tmp_path, fault):
    base = tmp_path / "inputs"
    files = []
    for name in sorted(_pair_map()):
        data = name.encode()
        _write(base / name, data)
        files.append(dict(path=name, sha256=_sha(data)))
    if fault == "duplicate":
        files[-1] = files[0]
    elif fault == "omitted":
        files.pop()
    elif fault == "changed":
        (base / files[0]["path"]).write_bytes(b"replacement")
    elif fault == "outside":
        name = files[0]["path"]
        (base / name).rename(tmp_path / name)
        files[0]["path"] = "../" + name
    raw = validation.canonical(files)
    path = _write(tmp_path / "index.json", raw)
    with pytest.raises(AssertionError):
        _snapshot(base, path, "0" * 64 if fault == "wrong_index" else _sha(raw), tmp_path / "out")
