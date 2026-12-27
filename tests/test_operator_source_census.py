"""Read-only source and delivery census under docs/protocol/{operator,operator-library}.md."""

import ast
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path

from operon.capsules import interpreter
from scripts.build_official_library import SEED
from test_delivered_operator_inventory import _contents, _delivered, _wheels


def _definitions():
    entries = {}
    for kind, relative in (("reader", "src/reader/readers"), ("operator", "src/task/step/steps")):
        for file in sorted((SEED / relative).rglob("*.py")):
            module = file.relative_to(SEED).with_suffix("")
            source = file.read_bytes()
            for node in ast.parse(source, filename=str(file)).body:
                if not isinstance(node, ast.ClassDef):
                    continue
                values = []
                for stmt in node.body:
                    if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                        if any(isinstance(t, ast.Name) and t.id == "definition" for t in targets):
                            values.append(stmt.value)
                if not values:
                    assert node.name.startswith("_") or not any(
                        isinstance(x, ast.Name) and x.id in {"Reader", "BaseReader", "Step"} for x in node.bases
                    ), (module, node.name)
                    continue
                literal, = values
                declaration = ast.literal_eval(literal)
                assert declaration["kind"] == kind
                entry = ".".join(module.parts) + ":" + node.name
                assert entry not in entries
                entries[entry] = (declaration, file.relative_to(SEED).as_posix(), sha256(source).hexdigest())
    return entries


def _shape(kind, arity, inputs, outputs):
    # Historical format signatures describe review work. They cannot confer an executable identity.
    if kind == "reader":
        assert not inputs and arity is None
        return "reader_to_form" if outputs == ["form"] else "reader_to_file"
    if arity == "*":
        return "variable_arity"
    assert arity == len(inputs)
    if not inputs:
        return "no_declared_input"
    if "file_artifact" in inputs:
        if "form" in inputs:
            return "mixed_inputs"
        return "files_to_form" if outputs == ["form"] else "files_to_file"
    if not outputs:
        return "forms_without_declared_output"
    return "forms_to_form" if outputs == ["form"] else "forms_to_file"


def _original():
    entries = _definitions()
    result = []
    for kind in ("reader", "operator"):
        for row in json.loads((SEED / (kind + "_index.json")).read_bytes()):
            d, relative, source = entries.pop(row["entry_point"])
            assert d["kind"] == row["kind"] == kind and d["id"] == row["id"] and row["doc"] == relative
            assert row["version"] == d["version"]
            formats = d["data_formats"]
            inputs, outputs = ([v["logical_type"] for v in formats[side]] for side in ("inputs", "outputs"))
            assert set(inputs + outputs) <= {"form", "file_artifact"} and len(outputs) <= 1
            arity = d.get("inputs_arity")
            result.append(dict(index=kind, entry_point=row["entry_point"], id=row["id"], source=relative,
                               entry_file_sha256=source, declaration_version_in_source=d["version"], arity=arity,
                               inputs=inputs, outputs=outputs, shape=_shape(kind, arity, inputs, outputs),
                               evidence_in_current_wheels=False))
    assert not entries
    assert len({(row["index"], row["id"]) for row in result}) == len(result)
    return result


def _census(wheels):
    sources = _original()
    assert Counter(r["index"] for r in sources) == {"reader": 111, "operator": 1079}
    wheels = list(wheels)
    current = _delivered(wheels)
    canonical = {}
    for wheel in wheels:
        for path, data in _contents(wheel).items():
            if path.endswith("/operator.json"):
                encoded = json.dumps(json.loads(data), sort_keys=True, ensure_ascii=False, allow_nan=False,
                                     separators=(",", ":")).encode()
                canonical[sha256(data).hexdigest()] = sha256(encoded).hexdigest()
    registered = interpreter.PUBLISHED_IDENTITIES
    assert current.keys() <= registered
    snapshots = []
    for key in sorted(registered):
        metadata, source = interpreter._APPROVED[key]
        row = dict(identity=key, metadata_sha256=metadata, source_sha256=source,
                   in_current_delivery=key in current, role=None, current_validation_sha256=None)
        if key in current:
            files = current[key]["files"]
            assert files["operator.py"] == source and canonical[files["operator.json"]] == metadata
            row.update(role=current[key]["role"], declaration_file_sha256=files["operator.json"],
                       current_validation_sha256=files["validation.json"])
        snapshots.append(row)
    for entry in sources:
        matches = [key for key in current if key[0] == "operon-seed" and key[2] == "operon-seed." + entry["id"]]
        entry["name_matches"] = sorted(matches)
        for key in matches:
            assert current[key]["files"]["operator.py"] != entry["entry_file_sha256"]
    shapes = Counter(r["shape"] for r in sources)
    assert sum(shapes.values()) == len(sources)
    return dict(acceptance=False, official_coverage=None, original_entry_points=len(sources),
                original_entry_files=len({r["source"] for r in sources}), original_shapes=shapes,
                original_name_matches=sum(bool(v["name_matches"]) for v in sources),
                registered_identities=len(registered), distinct_library_and_operator_names=len({(a, c) for a, b, c in registered}),
                registered_outside_current_delivery=len(registered - current.keys()),
                current_roles=Counter(v["role"] for v in current.values()), current_identities=len(current),
                original=sources, registered=snapshots)


def test_all_legacy_entry_points_match_files_and_current_evidence_is_not_inherited(tmp_path, record_property):
    report = _census(_wheels(tmp_path))
    assert report["original_entry_files"] == 1189
    assert report["original_shapes"] == {
        "reader_to_form": 99, "reader_to_file": 12, "forms_to_form": 934, "forms_to_file": 2,
        "forms_without_declared_output": 16, "mixed_inputs": 8, "files_to_form": 57,
        "files_to_file": 11, "no_declared_input": 44, "variable_arity": 7,
    }
    summary = {k: v for k, v in report.items() if k not in ("original", "registered")}
    payload = json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False).encode()
    if path := os.getenv("OPERON_CENSUS_OUT"):
        with Path(path).open("xb") as stream:
            stream.write(payload)
    record_property("source_and_release_counts", json.dumps(dict(summary, sha256=sha256(payload).hexdigest())))


def test_development_bindings_keep_downloaded_release_distinct(tmp_path, record_property):
    from scripts import build_partition_library as partition
    from scripts import build_matrix_library as matrix, build_statistics_library as stats

    base = list(_wheels(tmp_path))
    add_on = matrix.build(tmp_path / "new")
    released = _delivered(base)
    combined = _delivered([*base, add_on])
    extra = {k for k in combined if k not in released}
    assert {key: combined[key] for key in released} == released
    assert extra == {("operon-matrix", "1.2.0", name) for name in (
        "matrix.cpm", "matrix.select", "matrix.score_difference", "matrix.read_mtx", "matrix.to_mtx")}
    assert len(released) == 24 and len(combined) == 29
    assert sum(len(v["comparisons"]) for v in released.values()) == 28
    assert sum(len(v["comparisons"]) for v in combined.values()) == 35
    statistics = stats.build(tmp_path / "new", version="1.0.0")
    previous = combined
    combined = _delivered([*base, add_on, statistics])
    assert {k: combined[k] for k in previous} == previous
    assert combined.keys() - previous.keys() == {
        ("operon-statistics", "1.0.0", "statistics." + name)
        for name in ("bonferroni", "holm_adjust", "bh_adjust", "by_adjust")}
    assert len(combined) == 33 and sum(len(v["comparisons"]) for v in combined.values()) == 45
    statistics = stats.build(tmp_path / "new", version="1.1.0")
    combined = _delivered([*base, add_on, statistics])
    assert {k: combined[k] for k in previous} == previous
    assert combined.keys() - previous.keys() == {
        ("operon-statistics", "1.1.0", "statistics." + name)
        for name in ("bonferroni", "holm_adjust", "bh_adjust", "by_adjust", "sign_test", "mcnemar", "fisher_exact")}
    assert len(combined) == 36 and sum(len(v["comparisons"]) for v in combined.values()) == 52
    statistics = stats.build(tmp_path / "new", version="1.2.0")
    combined = _delivered([*base, add_on, statistics])
    assert {k: combined[k] for k in previous} == previous
    assert combined.keys() - previous.keys() == {
        ("operon-statistics", "1.2.0", "statistics." + name) for name in stats.MEMBERS["1.2.0"]}
    assert len(combined) == 47 and sum(len(v["comparisons"]) for v in combined.values()) == 77
    partitions = partition.build(tmp_path / "new")
    previous = combined
    combined = _delivered([*base, add_on, statistics, partitions])
    assert {k: combined[k] for k in previous} == previous
    assert combined.keys() - previous.keys() == {
        ("operon-partition", "1.0.0", "partition." + name) for name in partition.TITLES}
    assert len(combined) == 55 and sum(len(v["comparisons"]) for v in combined.values()) == 101
    previous = {k: v for k, v in combined.items() if k[0] != "operon-statistics"}
    statistics = stats.build(tmp_path / "new", version="1.3.0")
    combined = _delivered([*base, add_on, statistics, partitions])
    assert {k: combined[k] for k in previous} == previous
    assert combined.keys() - previous.keys() == {
        ("operon-statistics", "1.3.0", "statistics." + name) for name in stats.MEMBERS["1.3.0"]}
    assert len(combined) == 59 and sum(len(v["comparisons"]) for v in combined.values()) == 109
    statistics = stats.build(tmp_path / "new")
    combined = _delivered([*base, add_on, statistics, partitions])
    assert {k: combined[k] for k in previous} == previous
    assert combined.keys() - previous.keys() == {
        ("operon-statistics", "1.4.0", "statistics." + name) for name in stats.TITLES}
    assert len(combined) == 61 and sum(len(v["comparisons"]) for v in combined.values()) == 112
    extra = combined.keys() - released.keys()
    report = _census([*base, add_on, statistics, partitions])
    assert report["current_roles"] == {"reader": 5, "computation": 52, "writer": 4}
    assert not any(x["evidence_in_current_wheels"] for x in report["original"])
    original = report.pop("original")
    registered = report.pop("registered")
    report.update(stage="development", mvp_identities=len(released), additional=[combined[k] for k in sorted(extra)],
                  original_sha256=sha256(json.dumps(original, sort_keys=True).encode()).hexdigest(),
                  registered_sha256=sha256(json.dumps(registered, sort_keys=True).encode()).hexdigest())
    if path := os.getenv("OPERON_DEVELOPMENT_CENSUS"):
        with Path(path).open("xb") as stream:
            stream.write(json.dumps(dict(report, original=original, registered=registered), sort_keys=True,
                                    ensure_ascii=False, indent=2, allow_nan=False).encode())
    record_property("development_census", json.dumps(report))
