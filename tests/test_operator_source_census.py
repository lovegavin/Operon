"""Read-only source and delivery census under docs/protocol/{operator,operator-library}.md."""

import ast
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path

from operonsi.capsules import interpreter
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
        matches = [key for key in current if key[0] == "operonsi-seed" and key[2] == "operonsi-seed." + entry["id"]]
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
    if path := os.getenv("OPERONSI_CENSUS_OUT"):
        with Path(path).open("xb") as stream:
            stream.write(payload)
    record_property("source_and_release_counts", json.dumps(dict(summary, sha256=sha256(payload).hexdigest())))


def test_development_bindings_keep_downloaded_release_distinct(tmp_path, record_property):
    from scripts import build_classification_library as classification, build_partition_library as partition
    from scripts import build_influence_library as influence, build_twosample_library as twosample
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
    from scripts import build_association_library as association, build_diagnostics_library as diagnostics
    from scripts import build_matrix_library as matrix, build_statistics_library as stats

    # Rebuild current sources only. The archived wheels are checked by test_release_evidence_inventory.
    base = list(_wheels(tmp_path))
    for module in (matrix, stats, partition):
        base.append(module.build(tmp_path / "new"))
    base.extend((classification.build(tmp_path / "new"), influence.build(tmp_path / "new")))
    base.append(twosample.build(tmp_path / "new"))
    base.append(association.build(tmp_path / "new"))
    released = _delivered(base)
    assert len(released) == 85 and sum(len(v["comparisons"]) for v in released.values()) == 245
    wheels = [*base, diagnostics.build(tmp_path / "new"), agreement.build(tmp_path / "new"),
              calibration.build(tmp_path / "new"), grayscale.build(tmp_path / "new"),
              similarity.build(tmp_path / "new"), partial.build(tmp_path / "new"), probability.build(tmp_path / "new"),
              posthoc.build(tmp_path / "new"), binomial.build(tmp_path / "new"),
              alignment.build(tmp_path / "new"), annotation.build(tmp_path / "new"),
              glm.build(tmp_path / "new"), forecast.build(tmp_path / "new"), bivariate.build(tmp_path / "new")]
    combined = _delivered(wheels)
    assert {key: combined[key] for key in released} == released
    extra = combined.keys() - released.keys()
    expected = {("operonsi-diagnostics", "1.0.0", "diagnostics." + name) for name in diagnostics.METHODS}
    expected.update(("operonsi-agreement", "1.0.0", "agreement." + name) for name in agreement.METHODS)
    expected.update(("operonsi-calibration", "1.0.0", "calibration." + name) for name in calibration.METHODS)
    expected.update(("operonsi-grayscale", "1.0.0", "grayscale." + name) for name in grayscale.METHODS)
    expected.update(("operonsi-similarity", "1.0.0", "similarity." + name) for name in similarity.METHODS)
    expected.update(("operonsi-partial", "1.0.0", "partial." + name) for name in partial.METHODS)
    expected.update(("operonsi-probability", "1.0.0", "probability." + name) for name in probability.METHODS)
    expected.update(("operonsi-posthoc", "1.0.0", "posthoc." + name) for name in posthoc.METHODS)
    expected.add(("operonsi-binomial", "1.0.0", "binomial.interval"))
    expected.add(("operonsi-alignment", "1.0.0", "alignment.join"))
    expected.add(("operonsi-annotation", "1.0.0", "annotation.expand"))
    expected.update(("operonsi-glm", "1.0.0", "glm." + k) for k in glm.METHODS)
    expected.update(("operonsi-forecast", "1.0.0", "forecast." + k) for k in forecast.METHODS)
    expected.update(("operonsi-bivariate", "1.0.0", "bivariate." + k) for k in bivariate.METHODS)
    assert extra == expected
    assert len(combined) == 123 and sum(len(v["comparisons"]) for v in combined.values()) == 862
    report = _census(wheels)
    assert report["current_roles"] == {"reader": 5, "computation": 114, "writer": 4}
    # The asset-source update retained the prior ten releases as distinct bindings.
    from test_packaged_scientific_replay import OPERONAI_RELEASES, PRE_MIGRATION, REFERENCE_SERIES, _reference_key

    def baseline(key):
        if key[:2] == ("operonsi-matrix", "1.3.2"):
            return ("operonsi-matrix", "1.3.1")
        return key[:2]

    superseded = {(*baseline(k), k[2]) for k in released if baseline(k) != k[:2]}
    assert len(superseded) == 5 and superseded <= interpreter.PUBLISHED_IDENTITIES - combined.keys()
    prior = {_reference_key(key, REFERENCE_SERIES[key[:2]]) for key in released}
    originals = {_reference_key(k, PRE_MIGRATION[k[:2]]) for k in combined}
    previous = {_reference_key(k, OPERONAI_RELEASES[k[:2]]) for k in combined if k[:2] in OPERONAI_RELEASES}
    assert len(originals) == 123 and originals.isdisjoint(prior | combined.keys())
    assert len(prior) == 85 and prior.isdisjoint(combined)
    assert len(previous) == 119 and previous.isdisjoint(prior | originals | combined.keys())
    assert prior | originals | previous <= interpreter.PUBLISHED_IDENTITIES
    archived = 322 + len(superseded) + len(prior) + len(originals) + len(previous)
    assert report["registered_outside_current_delivery"] == archived
    assert report["registered_identities"] == archived + len(combined)
    assert not any(x["evidence_in_current_wheels"] for x in report["original"])
    original = report.pop("original")
    registered = report.pop("registered")
    report.update(stage="development", released_identities=len(released), additional=[combined[k] for k in sorted(extra)],
                  original_sha256=sha256(json.dumps(original, sort_keys=True).encode()).hexdigest(),
                  registered_sha256=sha256(json.dumps(registered, sort_keys=True).encode()).hexdigest())
    if path := os.getenv("OPERONSI_DEVELOPMENT_CENSUS"):
        with Path(path).open("xb") as stream:
            stream.write(json.dumps(dict(report, original=original, registered=registered), sort_keys=True,
                                    ensure_ascii=False, indent=2, allow_nan=False).encode())
    record_property("development_census", json.dumps(report))
