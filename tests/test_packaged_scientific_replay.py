"""Replay independent comparisons from pinned wheel bytes per docs/protocol/operator.md."""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operon import table_wheel
from operon.capsules import validation
from operon.capsules.validation import canonical
from operon.libraries.package import wheel_filename
from test_codex_portable_peer_live import _parse_sums, _release_sums
from test_delivered_operator_inventory import _contents, _delivered

SEED = ("operon-seed", "2.7.0")
SPATIAL = ("operon-spatial", "1.4.0")
TABLES = ("tables", "1.4.0")
MATRIX = ("operon-matrix", "1.3.0")
PARTITION = ("operon-partition", "1.1.0")
CLASSIFICATION = ("operon-classification", "1.0.1")
INFLUENCE = ("operon-influence", "1.0.0")
TWO_SAMPLE = ("operon-twosample", "1.0.0")
CALIBRATION = ("operon-calibration", "1.0.0")
AGREEMENT = ("operon-agreement", "1.0.0")
ASSOCIATION = ("operon-association", "1.0.0")
DIAGNOSTICS = ("operon-diagnostics", "1.0.0")
ADJUSTMENTS = ("operon-statistics", "1.0.0")
STATISTICS = ("operon-statistics", "1.1.0")
OBSERVATIONS = ("operon-statistics", "1.2.0")
NORMALITY = ("operon-statistics", "1.3.0")
CONTINGENCY = ("operon-statistics", "1.5.0")
STATISTICS_RELEASES = {ADJUSTMENTS: (4, 10), STATISTICS: (7, 17), OBSERVATIONS: (18, 42),
                       NORMALITY: (22, 50), CONTINGENCY: (24, 53)}
MAPPING = "m49-regions.csv"
TABLE_PACKAGE = "operon_table_library-1.4.0-py3-none-any.whl"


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
    libs = {SEED, SPATIAL, TABLES}
    if wheel_filename(*MATRIX) in available:
        libs.add(MATRIX)
    if wheel_filename(*PARTITION) in available:
        libs.add(PARTITION)
    if wheel_filename(*CLASSIFICATION) in available:
        libs.add(CLASSIFICATION)
    if wheel_filename(*INFLUENCE) in available:
        libs.add(INFLUENCE)
    if wheel_filename(*TWO_SAMPLE) in available:
        libs.add(TWO_SAMPLE)
    if wheel_filename(*ASSOCIATION) in available:
        libs.add(ASSOCIATION)
    if wheel_filename(*CALIBRATION) in available:
        libs.add(CALIBRATION)
    if wheel_filename(*AGREEMENT) in available:
        libs.add(AGREEMENT)
    if wheel_filename(*DIAGNOSTICS) in available:
        libs.add(DIAGNOSTICS)
    stats = {pair for pair in STATISTICS_RELEASES if wheel_filename(*pair) in available}
    assert len(stats) <= 1, "Expected one statistics release in the delivery"
    libs.update(stats)
    expected = {TABLE_PACKAGE if pair == TABLES else wheel_filename(*pair) for pair in libs}
    assert available == expected == {f.name for f in folder.glob("*.whl")}, "Unexpected library set"
    # Only parse and execute a private snapshot of the bytes that were hashed.
    copies = {}
    for name in sorted(expected | {MAPPING}):
        data = (folder / name).read_bytes()
        assert sha256(data).hexdigest() == pins[name], name
        copies[name] = _write(tmp_path / name, data)
    mapping = copies.pop(MAPPING)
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
    if key[:2] == TABLES:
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
    if key[:2] == SEED:
        monkeypatch.setattr(seed, "SOURCES", path)
        return [seed._evidence(name)]
    if key[:2] == SPATIAL:
        monkeypatch.setattr(spatial, "ROOT", path)
        return [spatial._evidence(name)]
    if key[:2] == PARTITION:
        import test_partition_evidence as partition
        return [partition.measurement(name, path / (name + ".py"))]
    if key[:2] in STATISTICS_RELEASES:
        if name in ("chi_square", "g_test"):
            assert key[:2] == CONTINGENCY
            import test_statistics_contingency_evidence as statistics
        elif name in ("agostino_test", "anscombe_test", "normaltest", "jarque_bera"):
            assert key[:2] in (NORMALITY, CONTINGENCY)
            import test_statistics_normality_evidence as statistics
        elif name not in ("fisher_exact", "sign_test", "mcnemar", "bh_adjust", "by_adjust", "holm_adjust", "bonferroni"):
            import test_statistics_observation_evidence as statistics
        elif name in ("fisher_exact", "sign_test", "mcnemar"):
            import test_statistics_exact_evidence as statistics
        else:
            import test_statistics_validation_evidence as statistics
        return [statistics.measurement(name, path / (name + ".py"))]
    assert library == MATRIX[0] and key[:2] in validation.RELEASES
    module = cpm if name == "cpm" else market if name in {"read_mtx", "to_mtx"} else matrix
    monkeypatch.setattr(module, "SOURCES", path)
    return [cpm.measurement() if module is cpm else module.measurement(name)]


def _runtime_measure(key, parts, root, data, monkeypatch):
    """Use the independent reference harnesses, but launch the measured code only in its declared runtime."""
    import runpy
    import tempfile

    from operon.capsules import interpreter, python_runtime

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
        if key[:2] == CALIBRATION:
            import test_calibration_evidence as calibration

            measured = [calibration.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif key[:2] == AGREEMENT:
            import test_agreement_evidence as agreement

            measured = [agreement.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif key[:2] == DIAGNOSTICS:
            import test_diagnostics_evidence as diagnostics

            measured = [diagnostics.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif key[:2] == ASSOCIATION:
            import test_association_evidence as association

            measured = [association.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif key[:2] == TWO_SAMPLE:
            import test_twosample_evidence as twosample

            measured = [twosample.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif key[:2] == INFLUENCE:
            import test_influence_evidence as influence

            measured = [influence.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        elif key[:2] == CLASSIFICATION:
            import test_classification_evidence as classification

            measured = [classification.measurement(key[2].split(".", 1)[1], parts["operator.py"], isolated)]
        else:
            measured = _measure(key, parts, root, patch)
        assert calls
        return measured, dict(declaration=metadata["python_runtime"], version=list(version),
                              executable_sha256=sha256(binary.read_bytes()).hexdigest(), calls=calls)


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
    return dict(measurement=live, recorded_reference=saved["reference"], difference_from_record=drift)


@pytest.mark.skipif(not os.getenv("OPERON_SCIENTIFIC_OUT"), reason="Requires a pinned delivery to replay")
def test_packaged_scientific_replay(tmp_path, monkeypatch, record_property):
    out = Path(os.environ["OPERON_SCIENTIFIC_OUT"]).resolve()
    digest = os.environ["OPERON_TEST_SUMS_SHA256"]
    folder = Path(os.environ["OPERON_TEST_LIBRARY_DIR"]).resolve()
    rows, packages, mapping = _packages(folder, digest, tmp_path)
    from operon.assets import blob_store
    from scripts.build_operator_runtime import FILENAME, SHA256

    runtime = folder / FILENAME
    assert _release_sums(folder)[FILENAME] == SHA256 == sha256(runtime.read_bytes()).hexdigest()
    data = tmp_path / "data"
    data.mkdir()
    for asset in (mapping, runtime):
        blob_store.add_asset(data, str(asset))
    monkeypatch.chdir(tmp_path)
    results = []
    for key, row in sorted(rows.items()):
        name = key[2] if key[:2] == TABLES else key[2].split(".", 1)[1]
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
    modules = {k[:2] for k in rows}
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
    assert (len(rows), count) == (24 + 5 * (MATRIX in modules) + extra, 28 + 7 * (MATRIX in modules) + cases)
    summary = dict(acceptance=False, platform=sys.platform, sums_sha256=digest, runtime_sha256=SHA256,
                   mapping_sha256=sha256(mapping.read_bytes()).hexdigest(), operators=len(rows), cases=count,
                   roles=Counter(row["role"] for row in results))
    report = canonical(dict(summary, results=results))
    _write(out, report)
    record_property("packaged_science", canonical(dict(summary, sha256=sha256(report).hexdigest())).decode())


@pytest.mark.parametrize("fault", ["untrusted", "missing", "extra", "substituted", "incomplete"])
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
    elif fault == "incomplete":
        (folder / names[2]).unlink()
        names.remove(names[2])
    manifest = "".join(f"{sha256(raw).hexdigest()}  {name}\n" for name in names).encode()
    _write(folder / "SHA256SUMS.txt", manifest)
    digest = "0" * 64 if fault == "untrusted" else sha256(manifest).hexdigest()
    error = {"untrusted": "Unpinned", "substituted": "operon-seed"}.get(fault, "Unexpected library set")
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
