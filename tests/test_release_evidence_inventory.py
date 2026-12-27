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

from operon.capsules import interpreter, validation
from operon.graphs.bindings import validate_declaration
from operon.libraries.manifest import operator_entries
from operon.libraries.package import wheel_filename
from scripts import build_matrix_library as matrix, build_statistics_library as statistics
from scripts import build_partition_library as partition
from test_delivered_operator_inventory import _contents, _delivered, _wheels
from test_packaged_scientific_replay import MAPPING, TABLES, _compare, _measure, _write
from test_source_evidence_inventory import _review
from test_source_role_inventory import _inventory


def _sha(raw):
    return sha256(raw).hexdigest()


def _filename(pair):
    name, version = pair
    return f"operon_table_library-{version}-py3-none-any.whl" if name == "tables" else wheel_filename(*pair)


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
            prefix = "operon_library/" + pair[0] + "/"
            files = {n[len(prefix):]: archive.read(n) for n in names if n.startswith(prefix)}
            manifest = json.loads(files["library.json"])
            assert (manifest["library"]["name"], manifest["library"]["version"]) == pair
            entries = [(meta, entry) for meta, entry, _ in operator_entries(manifest, files)]
    return [(meta, files[entry]) for meta, entry in entries]


def _historical_rows(pair, path):
    # Inspect only. Never supply files absent from the original release.
    raw = path.read_bytes()
    rows = {}
    for meta, source in _historical_payload(pair, raw):
        key = (*pair, meta["operator_id"])
        assert key not in rows and key not in validation._REVIEWED
        interpreter.check_trusted({key: (meta, source.decode())}, history=True)
        try:
            validate_declaration(meta)
        except ValueError as exc:
            role, reason = None, str(exc)
        else:
            inputs = "form" in meta["inputs"].values()
            outputs = "form" in meta["outputs"].values()
            assert inputs or outputs
            role, reason = ("computation" if inputs and outputs else "reader" if outputs else "writer"), None
        rows[key] = dict(identity=key, wheel=path.name, wheel_sha256=_sha(raw), role=role,
                         source_sha256=_sha(source), metadata_sha256=_sha(validation.canonical(meta)),
                         inputs=meta["inputs"], outputs=meta["outputs"], incompatible_declaration=reason,
                         validation_sha256=None, comparisons=[], replay=[])
    assert rows.keys() == {key for key in interpreter.PUBLISHED_IDENTITIES if key[:2] == pair}
    return rows


def _reviewed_rows(paths, scratch, patch):
    wheels = [path for pair, path in paths.items() if pair in validation.RELEASES]
    rows = _delivered(wheels)
    assert rows.keys() == validation._REVIEWED.keys()
    payloads = {w.name: _contents(w) for w in wheels}
    result = {}
    for key, row in sorted(rows.items()):
        name = key[2] if key[:2] == TABLES else key[2].split(".", 1)[1]
        parts = {k: payloads[row["wheel"]][f"{name}/{k}"] for k in row["files"]}
        assert {k: _sha(v) for k, v in parts.items()} == row["files"]
        saved = json.loads(parts["validation.json"])
        metadata = json.loads(parts["operator.json"])
        root = scratch / key[0] / key[1]
        if key[:2] == TABLES and not (root / MAPPING).exists():
            _write(root / MAPPING, (Path(__file__).resolve().parents[1] / "assets/tables" / MAPPING).read_bytes())
        with patch.context() as local:
            if key[:2] == TABLES:
                local.chdir(root)
            try:
                measured = _measure(key, parts, root, local)
            except pytest.skip.Exception as error:
                pytest.fail(f"Missing reference for {key}: {error}")
        assert all(m["source_sha256"] == saved["source_sha256"] for m in measured)
        live = [c for m in measured for c in m["cases"]]
        replay = [_compare(metadata, old, new) for old, new in zip(saved["cases"], live, strict=True)]
        assert replay and all(r["measurement"]["conclusion"] == "pass" for r in replay)
        result[key] = dict(row, replay=replay, source_sha256=saved["source_sha256"],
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
        assert bool(row["replay"]) == (key in validation._REVIEWED)
        assert len(row["comparisons"]) == len(row["replay"])
    assert not {r["entry_file_sha256"] for r in originals} & {r["source_sha256"] for r in rows.values()}
    assert all(r["protocol_role"] is None and r["accepted_validation"] is None for r in originals)
    present = [rows[k] for k in sorted(current)]
    assert len({(k[0], k[2]) for k in current}) == len(present)
    assert {(k[0], k[2]) for k in rows} == {(k[0], k[2]) for k in current}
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
                active_and_original_entries=len(originals) + len(present),
                all_versioned_identities_and_original_entries=len(originals) + len(rows),
                registered_without_validation=sum(r["validation_sha256"] is None for r in rows.values()))


@pytest.mark.skipif(not os.getenv("OPERON_HISTORY_WHEELS"), reason="Needs pinned historical wheel files")
def test_all_exact_releases_and_original_entries(tmp_path, monkeypatch, record_property):
    index = Path(os.environ["OPERON_HISTORY_WHEELS"]).resolve()
    digest = os.environ["OPERON_HISTORY_WHEELS_SHA256"]
    paths = _snapshot(Path(os.environ["OPERON_HISTORY_ROOT"]), index, digest, tmp_path / "wheels")
    rows = _reviewed_rows(paths, tmp_path / "replay", monkeypatch)
    for pair, path in paths.items():
        if pair not in validation.RELEASES:
            rows.update(_historical_rows(pair, path))
    _, sources = _review()
    originals = _inventory(sources)["rows"]
    current = _delivered([*_wheels(tmp_path / "base"), matrix.build(tmp_path / "matrix"),
                          statistics.build(tmp_path / "statistics"), partition.build(tmp_path / "partition")])
    for key, row in current.items():
        assert all(rows[key][name] == value for name, value in row.items())
    summary = _validate(rows, originals, current.keys())
    added = ("operon-statistics", "1.4.0")
    previous = [r for k, r in rows.items() if k[:2] != added]
    assert len(paths.keys() - {added}) == 32 and len(previous) == 298
    assert sum(len(r["replay"]) for r in previous) == 183
    assert len(paths) == 33 and len(rows) == 322 and len(current) == 61
    assert summary["original_entries"] == 1190 and summary["source_files"] == 1189
    assert summary["registered_source_digests"] == 102 and summary["registered_without_validation"] == 205
    assert len(summary["same_local_name_only"]) == 43
    counts = summary["registered_counts"]
    assert {k: v["listed"] for k, v in counts.items()} == dict(reader=21, computation=250, writer=19, unresolved=32)
    assert {k: v["checked"] for k, v in counts.items()} == dict(reader=5, computation=108, writer=4, unresolved=0)
    assert all(v["checked"] == v["passed"] for v in counts.values())
    assert sum(v["comparisons"] for v in counts.values()) == 236
    assert sum(v["comparisons"] for v in summary["active_counts"].values()) == 112
    report = dict(summary, platform=sys.platform, wheel_list_sha256=digest, original=originals,
                  registered=[dict(rows[k], active=k in current) for k in sorted(rows)])
    raw = validation.canonical(report)
    if out := os.getenv("OPERON_HISTORY_REPORT"):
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
