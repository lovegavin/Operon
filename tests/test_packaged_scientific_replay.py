"""Replay independent comparisons from pinned wheel bytes per docs/protocol/operator.md."""

from collections import Counter
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi import table_wheel
from operonsi.capsules import validation
from operonsi.capsules.validation import canonical
from operonsi.libraries.package import wheel_filename
from test_codex_portable_peer_live import _parse_sums, _release_sums
from test_delivered_operator_inventory import _contents, _delivered

SEED = ("operonsi-seed", "2.7.1")
SPATIAL = ("operonsi-spatial", "1.4.1")
TABLES = ("tables", "1.4.2")
MATRIX = ("operonsi-matrix", "1.3.2")
RENAMED_MATRIX = ("operonsi-matrix", "1.3.1")
PARTITION = ("operonsi-partition", "1.1.1")
CLASSIFICATION = ("operonsi-classification", "1.0.2")
INFLUENCE = ("operonsi-influence", "1.0.1")
TWO_SAMPLE = ("operonsi-twosample", "1.0.1")
BIVARIATE = ("operonsi-bivariate", "1.0.0")
FORECAST = ("operonsi-forecast", "1.0.0")
GLM = ("operonsi-glm", "1.0.0")
ANNOTATION = ("operonsi-annotation", "1.0.0")
ALIGNMENT = ("operonsi-alignment", "1.0.0")
BINOMIAL = ("operonsi-binomial", "1.0.0")
POSTHOC = ("operonsi-posthoc", "1.0.0")
PROBABILITY = ("operonsi-probability", "1.0.0")
PARTIAL = ("operonsi-partial", "1.0.0")
SIMILARITY = ("operonsi-similarity", "1.0.0")
GRAYSCALE = ("operonsi-grayscale", "1.0.0")
CALIBRATION = ("operonsi-calibration", "1.0.0")
AGREEMENT = ("operonsi-agreement", "1.0.0")
ASSOCIATION = ("operonsi-association", "1.0.1")
DIAGNOSTICS = ("operonsi-diagnostics", "1.0.0")
ADJUSTMENTS = ("operon-statistics", "1.0.0")
STATISTICS = ("operon-statistics", "1.1.0")
OBSERVATIONS = ("operon-statistics", "1.2.0")
NORMALITY = ("operon-statistics", "1.3.0")
CONTINGENCY = ("operonsi-statistics", "1.5.1")
STATISTICS_RELEASES = {ADJUSTMENTS: (4, 10), STATISTICS: (7, 17), OBSERVATIONS: (18, 42),
                       NORMALITY: (22, 50), CONTINGENCY: (24, 53)}
MAPPING = "m49-regions.csv"
TABLE_PACKAGE = f"operonsi_table_library-{TABLES[1]}-py3-none-any.whl"


# Only the reference method is shared. Historical wheels, records and reviewed
# evidence remain bound to their own complete identities.
OFFICIAL_COMPONENTS = {
    SEED, SPATIAL, MATRIX, PARTITION, CLASSIFICATION, INFLUENCE, TWO_SAMPLE, ASSOCIATION,
    FORECAST, BIVARIATE, GLM, ANNOTATION, ALIGNMENT, BINOMIAL, POSTHOC, PROBABILITY, PARTIAL,
    SIMILARITY, GRAYSCALE, CALIBRATION, AGREEMENT, DIAGNOSTICS, CONTINGENCY,
}
# Historical evidence includes the independently tested table identities.
CURRENT_RELEASES = OFFICIAL_COMPONENTS | {TABLES}
REFERENCE_SERIES = {
    SEED: ("operon-seed", "2.7.0"), SPATIAL: ("operon-spatial", "1.4.0"), TABLES: ("tables", "1.4.0"),
    MATRIX: ("operon-matrix", "1.3.0"), PARTITION: ("operon-partition", "1.1.0"),
    CLASSIFICATION: ("operon-classification", "1.0.1"), INFLUENCE: ("operon-influence", "1.0.0"),
    TWO_SAMPLE: ("operon-twosample", "1.0.0"), ASSOCIATION: ("operon-association", "1.0.0"),
    CONTINGENCY: ("operon-statistics", "1.5.0"),
}
PRE_MIGRATION = {
    (name, version): ("operon-" + name.removeprefix("operonsi-"), version)
    for name, version in CURRENT_RELEASES if name.startswith("operonsi-")
} | {TABLES: ("tables", "1.4.1"), MATRIX: ("operon-matrix", RENAMED_MATRIX[1])}
OPERONAI_RELEASES = {
    (name, version): ("operonai-" + name.removeprefix("operonsi-"), version)
    for name, version in OFFICIAL_COMPONENTS
} | {MATRIX: ("operonai-matrix", RENAMED_MATRIX[1])}
PREVIOUS_RELEASES = {past: now for group in (REFERENCE_SERIES, PRE_MIGRATION, OPERONAI_RELEASES)
                     for now, past in group.items()} | {RENAMED_MATRIX: MATRIX}


def _series(key):
    return PREVIOUS_RELEASES.get(key[:2], key[:2])


def _reference_key(key, release):
    # The seed library alone includes its library name in the operator ID.
    name = key[2]
    seed_names = {"operon-seed", "operonai-seed", "operonsi-seed"}
    if key[0] in seed_names:
        assert name.startswith(key[0] + ".") and release[0] in seed_names
        name = release[0] + name.removeprefix(key[0])
    return *release, name


def _write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)
    return path


def _packages(folder, digest, tmp_path):
    raw = (folder / "SHA256SUMS.txt").read_bytes()
    assert sha256(raw).hexdigest() == digest, "Unpinned delivery manifest"
    pins = _parse_sums(raw.decode("ascii"))
    assert pins == _release_sums(folder)
    available = {name for name in pins if name.endswith(".whl")}
    # Match filenames to exact identities before using the common reference methods.
    names = {wheel_filename(*pair): pair for pair in OFFICIAL_COMPONENTS}
    with_tables = TABLE_PACKAGE in available
    if with_tables:
        names[TABLE_PACKAGE] = TABLES
    expected = available & names.keys()
    libs = {names[name] for name in expected}
    assert (available == expected == {f.name for f in folder.glob("*.whl")}
            and ({SEED, SPATIAL, TABLES} <= libs if with_tables else libs == OFFICIAL_COMPONENTS)
            and (MAPPING in pins) == (folder / MAPPING).is_file() == with_tables
            and len(libs) == len({lib for lib, _ in libs})), "Unexpected library set"
    # Only parse and execute a private snapshot of the bytes that were hashed.
    copies = {}
    for name in sorted(expected | ({MAPPING} if with_tables else set())):
        data = (folder / name).read_bytes()
        assert sha256(data).hexdigest() == pins[name], name
        copies[name] = _write(tmp_path / name, data)
    mapping = copies.pop(MAPPING, None)
    rows = _delivered(copies.values())
    assert rows.keys() == {key for key in validation._REVIEWED if key[:2] in libs}
    assert {key[:2] for key in rows} == libs
    return rows, {name: _contents(path) for name, path in copies.items()}, mapping


def _measure(key, parts, root, monkeypatch):
    import test_matrix_cpm as cpm
    import test_matrix_market as market
    import test_matrix_validation_evidence as matrix
    import test_seed_validation_evidence as seed
    import test_spatial_validation_evidence as spatial
    import test_tables_validation_evidence as tables

    library, _, operator = key
    if _series(key) == TABLES:
        assert operator in table_wheel.ALL
        for name in ("operator.py", "operator.json"):
            _write(root / operator / name, parts[name])
        monkeypatch.setattr(tables, "TABLES", root)
        monkeypatch.setattr(tables, "MAPPING", root / MAPPING)
        count = 2 if operator.startswith("table.") else 1
        return [tables._measure(operator, root, i) for i in range(count)]
    name = operator.split(".", 1)[1]
    assert name.isidentifier()
    path = root / library
    _write(path / (name + ".py"), parts["operator.py"])
    if _series(key) == SEED:
        monkeypatch.setattr(seed, "SOURCES", path)
        return [seed._evidence(name)]
    if _series(key) == SPATIAL:
        monkeypatch.setattr(spatial, "ROOT", path)
        return [spatial._evidence(name)]
    if _series(key) == PARTITION:
        import test_partition_evidence as partition
        return [partition.measurement(name, path / (name + ".py"))]
    if _series(key) in STATISTICS_RELEASES:
        if name in ("chi_square", "g_test"):
            assert _series(key) == CONTINGENCY
            import test_statistics_contingency_evidence as statistics
        elif name in ("agostino_test", "anscombe_test", "normaltest", "jarque_bera"):
            assert _series(key) in (NORMALITY, CONTINGENCY)
            import test_statistics_normality_evidence as statistics
        elif name not in ("fisher_exact", "sign_test", "mcnemar", "bh_adjust", "by_adjust", "holm_adjust", "bonferroni"):
            import test_statistics_observation_evidence as statistics
        elif name in ("fisher_exact", "sign_test", "mcnemar"):
            import test_statistics_exact_evidence as statistics
        else:
            import test_statistics_validation_evidence as statistics
        return [statistics.measurement(name, path / (name + ".py"))]
    assert _series(key) == MATRIX and key[:2] in validation.RELEASES
    module = cpm if name == "cpm" else market if name in {"read_mtx", "to_mtx"} else matrix
    monkeypatch.setattr(module, "SOURCES", path)
    if module is market:
        # Only the current reader and writer declare support for additional TSV columns.
        return [market.measurement(name, wide_columns=key[:2] == MATRIX)]
    return [cpm.measurement() if module is cpm else module.measurement(name)]


def _runtime_measure(key, parts, root, data, monkeypatch):
    """Use the independent reference harnesses, but launch the measured code only in its declared runtime."""
    import runpy
    import tempfile

    from operonsi.capsules import interpreter, python_runtime

    metadata = json.loads(parts["operator.json"])
    source = parts["operator.py"].decode()
    pair = metadata, source
    interpreter.check_trusted({key: pair})
    calls = []
    with tempfile.TemporaryDirectory() as temp, monkeypatch.context() as patch:
        directory = Path(temp).resolve() / "operator"
        env = interpreter._prepare(directory, metadata, data)
        version = interpreter._verify_environment(env, metadata, source, 30)
        binary = python_runtime.executable(directory)
        assert not binary.samefile(sys.executable)

        def isolated(inputs, params):
            output = interpreter._run(env, pair, inputs, params)
            assert output.keys() == metadata["outputs"].keys()
            calls.append(dict(inputs_sha256=sha256(canonical(inputs)).hexdigest(),
                              parameters=params, outputs_sha256=sha256(canonical(output)).hexdigest()))
            return output

        def load_entry(path):
            assert Path(path).read_bytes() == parts["operator.py"]
            return {"run": isolated, "OUTPUTS": metadata["outputs"]}

        patch.setattr(runpy, "run_path", load_entry)
        if _series(key) == BIVARIATE:
            import test_bivariate_evidence as bivariate

            measured = [bivariate.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == FORECAST:
            import test_forecast_evidence as forecast

            measured = [forecast.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == GLM:
            import test_glm_evidence as glm

            measured = [glm.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == ANNOTATION:
            import test_annotation_evidence as annotation

            measured = [annotation.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == ALIGNMENT:
            import test_alignment_evidence as alignment

            measured = [alignment.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == BINOMIAL:
            import test_binomial_evidence as binomial

            measured = [binomial.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == POSTHOC:
            import test_posthoc_evidence as posthoc

            measured = [posthoc.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == PROBABILITY:
            import test_probability_evidence as probability

            measured = [probability.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == PARTIAL:
            import test_partial_evidence as partial

            measured = [partial.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == SIMILARITY:
            import test_similarity_evidence as similarity

            measured = [similarity.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == GRAYSCALE:
            import test_grayscale_evidence as grayscale

            measured = [grayscale.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == CALIBRATION:
            import test_calibration_evidence as calibration

            measured = [calibration.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == AGREEMENT:
            import test_agreement_evidence as agreement

            measured = [agreement.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == DIAGNOSTICS:
            import test_diagnostics_evidence as diagnostics

            measured = [diagnostics.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == ASSOCIATION:
            import test_association_evidence as association

            measured = [association.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == TWO_SAMPLE:
            import test_twosample_evidence as twosample

            measured = [twosample.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == INFLUENCE:
            import test_influence_evidence as influence

            measured = [influence.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif _series(key) == CLASSIFICATION:
            import test_classification_evidence as classification

            measured = [classification.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        else:
            measured = _measure(key, parts, root, patch)
        assert calls
        return measured, dict(declaration=metadata["python_runtime"], version=list(version),
                              executable_sha256=sha256(binary.read_bytes()).hexdigest(), calls=calls)


def _count_positions(metadata, saved):
    # These are positions in the reviewed comparisons, including flattened log values.
    # An integer-valued measurement need not be a count (e.g. a score or a probability).
    pair = _series((metadata["library_id"], metadata.get("library_version")))
    name, source = metadata["operator_id"], saved["input"]
    if pair == BIVARIATE:
        return {(0, 0)}
    if pair == FORECAST:
        return {(i,) for i in source["layout"]["discrete"]}
    if pair == GLM:
        return {(len(source["terms"]), 1)}
    if pair == ANNOTATION:
        return {("summary", "input_size"), ("summary", "output_size")}
    if pair == ALIGNMENT:
        return {("summary", field) for field in ("rows", "features", "matched", "left_only", "right_only")}
    if pair in (POSTHOC, BINOMIAL):
        return ({(0, i, j) for i in range(len(saved["expected"][0])) for j in (0, 1)}
                | {(1, i) for i in range(len(saved["expected"][1]))})
    if pair == PROBABILITY:
        return ({(0, i) for i in source["decisions"]}
                | {(1, source["summary_fields"].index(k)) for k in source["counts"]})
    if pair == PARTIAL and name == "partial.pearson":
        return ({(0, i, 3) for i in range(len(saved["expected"][0]))}
                | {(1, i) for i in range(len(source["summary_fields"]))})
    if pair == SIMILARITY and name == "similarity.sample_matrix":
        return {(2, i) for i in range(len(source["summary_fields"]))}
    if pair == GRAYSCALE and name == "grayscale.otsu_mask":
        return {(1, source["summary_fields"].index(k)) for k in ("pixels", "foreground_pixels")}
    if pair == PARTITION and name == "partition.pair_confusion_matrix":
        return {(i,) for i in range(4)}
    if pair == SEED and name == metadata["library_id"] + ".describe":
        return {(0, 4), (0, 5)}
    if pair == INFLUENCE and name == "influence.press":
        return {(0, 2), (0, 3)}
    if pair in (CALIBRATION, AGREEMENT, DIAGNOSTICS):
        columns = source["output_labels"]["feature"]
        discrete = {"n", "events", "n_bins", "n_categories", "n_raters", "n_conditions", "n_subjects",
                    "df", "df_num", "df_denom"}
        return {(i, columns[k]) for i in range(len(saved["expected"])) for k in columns.keys() & discrete}
    if pair == CLASSIFICATION:
        layout = source["layout"]
        nulls = {tuple(pos) for pos in layout["null_positions"]}
        names = [field for i in range(layout["rows"]) for j, field in enumerate(layout["features"])
                 if (i, j) not in nulls]
        discrete = {"n", "n_neg", "n_pos", "n_samples", "n_treat", "missing_excluded", "true_positive",
                    "false_positive", "tn", "tp", "fn", "fp"}
        assert [len(names), len(layout["numeric_summary"])] == list(map(len, saved["expected"]))
        return {(i, j) for i, fields in enumerate((names, layout["numeric_summary"]))
                for j, field in enumerate(fields) if field in discrete}
    return set()


def _relative_value(value):
    if value is None:
        return None
    try:
        result = float(value)
    except OverflowError:
        return str(value)
    return str(value) if value and not result else result


def _value_errors(metadata, saved, live):
    """Supplement the independent replay without changing frozen cases under docs/protocol/operator.md."""
    remaining = _count_positions(metadata, saved)
    cells = []
    maximum = None

    def walk(path, ref, actual, old_ref, old_actual):
        nonlocal maximum
        if isinstance(ref, (dict, list)):
            keys = sorted(ref) if isinstance(ref, dict) else range(len(ref))
            for k in keys:
                walk(path + (k,), ref[k], actual[k], old_ref[k], old_actual[k])
            return
        if type(ref) not in (float, int):
            # Exact cases may also contain names, flags or nulls.
            assert live["metric"] == "exact"
            return
        discrete = path in remaining
        if discrete:
            assert ref >= 0 and int(ref) == ref and ref == actual == old_ref == old_actual, (
                metadata["operator_id"], path, "count or degrees of freedom changed")
            remaining.remove(path)
        absolute = validation._difference(ref, actual)
        ratio = None
        if ref:
            ratio = abs((Fraction(actual) - Fraction(ref)) / Fraction(ref))
            if maximum is None or ratio > maximum:
                maximum = ratio
        cells.append(dict(path=list(path), absolute=absolute, relative=_relative_value(ratio), count_or_df=discrete))

    walk((), live["expected"], live["observed"], saved["expected"], saved["observed"])
    assert not remaining, (metadata["operator_id"], remaining)
    absolute = max((item["absolute"] for item in cells), default=None)
    if live["metric"] == "max_abs":
        assert absolute == live["deviation"]
    return dict(values=cells, max_abs=absolute, max_relative_nonzero_reference=_relative_value(maximum),
                zero_references=sum(item["relative"] is None for item in cells))


def _compare(metadata, saved, actual):
    fixed = ("input", "parameters", "scope", "limitations", "metric", "tolerance")
    for field in fixed:
        assert canonical(saved[field]) == canonical(actual[field]), (metadata["operator_id"], field)
    assert saved["reference"]["implementation"] == actual["reference"]["implementation"]
    live = {"conclusion": "pass", **actual}
    validation._case(live, metadata)
    assert live["conclusion"] == saved["conclusion"] == "pass"
    drift = {}
    for field in ("expected", "observed"):
        left, right = saved[field], live[field]
        error = (int(canonical(left) != canonical(right)) if saved["metric"] == "exact"
                 else validation._difference(left, right))
        limit = saved["tolerance"]
        if metadata["library_id"] == "tables":
            limit = 1e-9 if field == "expected" and saved["metric"] == "max_abs" else 0
        assert error <= limit, (metadata["operator_id"], field, error, limit)
        drift[field] = error
    return dict(measurement=live, recorded_reference=saved["reference"], difference_from_record=drift,
                numerical_errors=_value_errors(metadata, saved, live))


@pytest.mark.skipif(not os.getenv("OPERONSI_SCIENTIFIC_OUT"), reason="Requires a pinned delivery to replay")
def test_packaged_scientific_replay(tmp_path, monkeypatch, record_property):
    out = Path(os.environ["OPERONSI_SCIENTIFIC_OUT"]).resolve()
    digest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    folder = Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]).resolve()
    rows, packages, mapping = _packages(folder, digest, tmp_path)
    from operonsi.assets import blob_store
    from scripts.build_operator_runtime import FILENAME, SHA256

    runtime = folder / FILENAME
    assert _release_sums(folder)[FILENAME] == SHA256 == sha256(runtime.read_bytes()).hexdigest()
    data = tmp_path / "data"
    data.mkdir()
    blob_store.add_asset(data, str(runtime))
    if mapping is not None:
        blob_store.add_asset(data, str(mapping))
    monkeypatch.chdir(tmp_path)
    results = []
    for key, row in sorted(rows.items()):
        name = key[2] if _series(key) == TABLES else key[2].split(".", 1)[1]
        files = packages[row["wheel"]]
        parts = {k: files[f"{name}/{k}"] for k in row["files"]}
        assert {k: sha256(v).hexdigest() for k, v in parts.items()} == row["files"]
        evidence = json.loads(parts["validation.json"])
        metadata = json.loads(parts["operator.json"])
        assert evidence["source_sha256"] == row["files"]["operator.py"]
        try:
            measured, execution = _runtime_measure(key, parts, tmp_path, data, monkeypatch)
        except pytest.skip.Exception as error:
            pytest.fail(f"Missing required reference for {key}: {error}")
        assert all(m["source_sha256"] == evidence["source_sha256"] for m in measured)
        live = [case for item in measured for case in item["cases"]]
        cases = [_compare(metadata, old, new) for old, new in zip(evidence["cases"], live, strict=True)]
        results.append(dict(row, replay=cases, execution=execution))
    count = sum(len(row["replay"]) for row in results)
    modules = {_series(k) for k in rows}
    extra, cases = next((pair for lib, pair in STATISTICS_RELEASES.items() if lib in modules), (0, 0))
    if PARTITION in modules:
        extra += 8
        cases += 24
    if CLASSIFICATION in modules:
        extra += 7
        cases += 35
    if INFLUENCE in modules:
        extra += 8
        cases += 32
    if BIVARIATE in modules:
        extra += 6
        cases += 48
    if FORECAST in modules:
        extra += 5
        cases += 60
    if GLM in modules:
        extra += 4
        cases += 48
    if ANNOTATION in modules:
        extra += 1
        cases += 64
    if ALIGNMENT in modules:
        extra += 1
        cases += 54
    if BINOMIAL in modules:
        extra += 1
        cases += 55
    if POSTHOC in modules:
        extra += 2
        cases += 72
    if PROBABILITY in modules:
        extra += 3
        cases += 61
    if PARTIAL in modules:
        extra += 1
        cases += 17
    if SIMILARITY in modules:
        extra += 1
        cases += 30
    if GRAYSCALE in modules:
        extra += 1
        cases += 12
    if CALIBRATION in modules:
        extra += 3
        cases += 24
    if AGREEMENT in modules:
        extra += 5
        cases += 40
    if DIAGNOSTICS in modules:
        extra += 4
        cases += 32
    if ASSOCIATION in modules:
        extra += 5
        cases += 40
    if TWO_SAMPLE in modules:
        extra += 4
        cases += 24
    assert (TABLES in modules) == (mapping is not None)
    if TABLES in modules:
        extra += 4
        cases += 6
    assert (len(rows), count) == (20 + 5 * (MATRIX in modules) + extra, 22 + 9 * (MATRIX in modules) + cases)
    summary = dict(acceptance=False, platform=sys.platform, sums_sha256=digest, runtime_sha256=SHA256,
                   scope="test_set_with_tables" if mapping is not None else "official_components",
                   mapping_sha256=sha256(mapping.read_bytes()).hexdigest() if mapping is not None else None,
                   operators=len(rows), cases=count,
                   roles=Counter(row["role"] for row in results))
    report = canonical(dict(summary, results=results))
    _write(out, report)
    record_property("packaged_science", canonical(dict(summary, sha256=sha256(report).hexdigest())).decode())


@pytest.mark.parametrize("fault", ["untrusted", "missing", "extra", "substituted", "incomplete",
                                  "missing_mapping", "missing_table", "incomplete_official"])
def test_reject_inconsistent_package_set_before_import(tmp_path, fault):
    folder = tmp_path / "delivery"
    names = [TABLE_PACKAGE, wheel_filename(*SEED), wheel_filename(*SPATIAL), wheel_filename(*MATRIX), MAPPING]
    raw = b"sample bytes"
    for name in names:
        _write(folder / name, raw)
    if fault == "missing":
        (folder / names[3]).unlink()
    elif fault == "extra":
        _write(folder / "extra.whl", raw)
    elif fault == "substituted":
        (folder / names[1]).write_bytes(b"different bytes")
    elif fault in ("incomplete", "missing_mapping", "missing_table", "incomplete_official"):
        removed = {"incomplete": [names[2]], "missing_mapping": [MAPPING], "missing_table": [TABLE_PACKAGE],
                   "incomplete_official": [TABLE_PACKAGE, MAPPING]}
        for name in removed[fault]:
            (folder / name).unlink()
            names.remove(name)
    manifest = "".join(f"{sha256(raw).hexdigest()}  {name}\n" for name in names).encode()
    _write(folder / "SHA256SUMS.txt", manifest)
    digest = "0" * 64 if fault == "untrusted" else sha256(manifest).hexdigest()
    error = {"untrusted": "Unpinned", "substituted": "operonsi-seed"}.get(fault, "Unexpected library set")
    with pytest.raises(AssertionError, match=error):
        _packages(folder, digest, tmp_path / "copy")


@pytest.mark.parametrize("fault", ["both_outputs", "unit", "reference", "tolerance", "deviation"])
def test_reject_scientific_drift_even_if_outputs_agree(fault):
    metadata = dict(library_id="sample", operator_id="sample.read", inputs={"csv": "text"}, parameters={})
    saved = dict(input=dict(source="fixture", csv="x\n1\n"), parameters={},
                 reference=dict(implementation="example", version="1"), expected=[1.0], observed=[1.0],
                 metric="max_abs", tolerance=0.01, deviation=0, conclusion="pass", scope="cm", limitations="one row")
    current = dict(saved, reference=dict(saved["reference"], version="2"))
    assert _compare(metadata, saved, current)["measurement"]["reference"]["version"] == "2"
    changes = dict(both_outputs=dict(expected=[2.0], observed=[2.0]), unit=dict(scope="mm"),
                   reference=dict(reference={"implementation": "other", "version": "1"}),
                   tolerance=dict(tolerance=10), deviation=dict(deviation=0.005))
    with pytest.raises((AssertionError, ValueError)):
        _compare(metadata, saved, dict(current, **changes[fault]))
