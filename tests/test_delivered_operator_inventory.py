"""Measure the delivered set separately from the source index, per docs/protocol/operator.md."""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from zipfile import ZipFile

from operonsi import table_wheel
from operonsi.capsules import interpreter, validation
from operonsi.libraries.package import read_library_wheel, wheel_filename
from scripts import build_official_library as seed, build_spatial_library as spatial
from scripts.build_windows_setup import TABLE_WHEEL, build_table_wheel


def _hash(data):
    return sha256(data).hexdigest()


def _official_wheels(tmp_path):
    if supplied := os.getenv("OPERONSI_TEST_LIBRARY_DIR"):
        directory = Path(supplied)
        for item in (seed.LIBRARY, spatial.LIBRARY):
            yield directory / wheel_filename(item["name"], item["version"])
    else:
        yield seed.build(tmp_path)
        yield spatial.build(tmp_path)


def _test_table_wheel(tmp_path):
    if supplied := os.getenv("OPERONSI_TEST_LIBRARY_DIR"):
        existing = Path(supplied) / TABLE_WHEEL
        if existing.exists() or existing.is_symlink():
            return existing
    isolated = tmp_path / "table-test"
    isolated.mkdir(parents=True)
    return build_table_wheel(isolated)


def _wheels(tmp_path):
    """Include the independent table fixture for tests that exercise both catalogs."""
    yield from _official_wheels(tmp_path)
    yield _test_table_wheel(tmp_path)


def _contents(wheel):
    if wheel.name == TABLE_WHEEL:
        table_wheel.release_bytes(wheel, require_region=True)
        return table_wheel.verified(wheel)
    package = read_library_wheel(wheel)
    assert wheel.name == wheel_filename(package["name"], package["version"])
    return package["files"]


def _delivered(wheels):
    rows = {}
    definitions = {}
    for wheel in wheels:
        digest = _hash(wheel.read_bytes())
        files = _contents(wheel)
        folders = {path.rsplit("/", 1)[0] for path in files if path.endswith("/operator.json")}
        assert folders
        with ZipFile(wheel) as archive:
            assert len(folders) == sum(p.endswith("/validation.json") for p in archive.namelist())
        for folder in sorted(folders):
            parts = {name: files[f"{folder}/{name}"] for name in table_wheel.OPERATOR_FILES}
            meta = json.loads(parts["operator.json"])
            key = meta["library_id"], meta["library_version"], meta["operator_id"]
            assert key not in rows
            pair = meta, parts["operator.py"].decode()
            interpreter.check_trusted({key: pair})
            validation.check_files(key, pair, parts, definitions=definitions)
            cases = json.loads(parts["validation.json"])["cases"]
            assert cases and all(c["conclusion"] == "pass" and c["deviation"] <= c["tolerance"] for c in cases)
            inputs = list(meta["inputs"].values()).count("form")
            outputs = list(meta["outputs"].values()).count("form")
            assert inputs or outputs
            role = "computation" if inputs and outputs else "reader" if outputs else "writer"
            rows[key] = dict(identity=key, role=role, wheel=wheel.name, wheel_sha256=digest,
                             files={name: _hash(parts[name]) for name in sorted(parts)},
                             comparisons=[{k: case[k] for k in ("reference", "metric", "tolerance",
                                                                "deviation", "conclusion")} for case in cases])
    return rows


def test_delivered_wheels_have_exact_reviewed_files(tmp_path, record_property):
    rows = _delivered(_official_wheels(tmp_path))
    expected = {(lib["name"], lib["version"], prefix + source.stem)
                for lib, folder, prefix in ((seed.LIBRARY, seed.SOURCES, "operonsi-seed."),
                                             (spatial.LIBRARY, spatial.SOURCES, "spatial."))
                for source in folder.glob("*.py")}
    assert rows.keys() == expected
    assert len(rows) == 20 and sum(len(row["comparisons"]) for row in rows.values()) == 22
    record_property("delivered_operators", json.dumps({
        "operators": [rows[k] for k in sorted(rows)],
        "roles": Counter(row["role"] for row in rows.values()),
        "cases": sum(len(row["comparisons"]) for row in rows.values()),
    }, ensure_ascii=False, allow_nan=False))


def test_table_fixture_has_its_own_reviewed_files(tmp_path, record_property):
    wheel = _test_table_wheel(tmp_path)
    rows = _delivered([wheel])
    assert rows.keys() == {("tables", TABLE_WHEEL.split("-")[1], op) for op in table_wheel.ALL}
    roles = Counter(row["role"] for row in rows.values())
    count = sum(len(row["comparisons"]) for row in rows.values())
    assert roles == {"reader": 2, "writer": 2} and count == 6
    record_property("table_test_fixture", json.dumps(dict(
        operators=[rows[key] for key in sorted(rows)], roles=roles, cases=count,
        built_locally=wheel.is_relative_to(tmp_path), official=False,
    ), ensure_ascii=False, allow_nan=False))


def test_original_inventory_keeps_distinct_entries_without_inheriting_validation(record_property):
    index = seed.original_index()
    entries = []
    for kind in ("reader", "operator"):
        raw = json.loads((seed.SEED / f"{kind}_index.json").read_bytes())
        assert len(raw) == len(index[kind + "s"])
        for item in raw:
            module, symbol = item["entry_point"].split(":")
            relative = module.replace(".", "/") + ".py"
            assert relative == item["doc"] and symbol.isidentifier()
            data = (seed.SEED / relative).read_bytes()
            entries.append(dict(index=kind, id=item["id"], entry_point=item["entry_point"],
                                source_sha256=_hash(data)))
    assert len({(r["index"], r["entry_point"]) for r in entries}) == len(entries)
    counts = Counter(row["index"] for row in entries)
    assert counts == {"reader": 111, "operator": 1079}
    record_property("original_inventory", json.dumps({
        "library_id": index["library_id"], "library_version": index["library_version"],
        "counts": counts, "entries": entries,
    }, ensure_ascii=False))
