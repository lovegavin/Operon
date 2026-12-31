"""Prospective repairs tested separately from reviewed identities under docs/protocol/operator.md."""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory

import pytest

from operonsi import analysis, table_wheel
from operonsi.assets import blob_store, official
from operonsi.capsules import documentation, interpreter, python_runtime, validation
from operonsi.capsules.validation import canonical
from runtime_assets import install
from scientific_observations import examples
from scripts.build_operator_runtime import SHA256
from scripts.form_candidates import VERSIONS, _check_matrix_input, candidate
from test_packaged_scientific_replay import MAPPING, TABLES, _compare, _measure, _packages, _write
from test_scientific_invalid_inputs import _batch_examples, _probe_worker, probes


def _references(key, base, pair, run, root, mapping, monkeypatch):
    # Route to the appropriate reference methods by the original family.
    # The only module executed is the newly generated source in its declared interpreter.
    meta, source = pair
    parts = {"operator.py": source.encode(), "operator.json": canonical(meta)}
    with monkeypatch.context() as patch:
        def load(path):
            assert Path(path).read_bytes() == source.encode()
            return dict(run=run, OUTPUTS=meta["outputs"])

        patch.setattr(runpy, "run_path", load)
        if key[0] == "tables":
            _write(root / MAPPING, mapping.read_bytes())
        patch.chdir(root)
        measurements = _measure(base, parts, root, patch)
    assert all(m["source_sha256"] == validation.source_digest(source) for m in measurements)
    return dict(source_sha256=validation.source_digest(source), cases=[c for m in measurements for c in m["cases"]])


def _files(key, base, original, pair, evidence):
    metadata, source = pair
    text = original["operator.md"].decode()
    prefix = documentation._heading(base) + "\n"
    assert text.startswith(prefix)
    text = documentation._heading(key) + "\n" + text[len(prefix):]
    if "form" in metadata["inputs"].values():
        header = "\n\n" + documentation._INFO + "\n\n"
        assert text.count(header) == 1 and "| " + chr(96) + "missing_code" + chr(96) + " |" in text
        note = ("矩阵输入须含 info.missing_code=null，且数据、标签位置与轴注释长度一致。\n\n"
                "Each numeric Form requires info.missing_code=null, rectangular data, valid label positions "
                "and annotations aligned to their axes.\n\n")
        text = text.replace(header, header + note)
    files = {"operator.py": source.encode(), "operator.json": canonical(metadata), "operator.md": text.encode(),
             "asset-plan.json": original["asset-plan.json"],
             "validation.json": validation.bind(metadata, source, canonical(evidence))}
    official.check_plan(json.loads(files["asset-plan.json"]))
    validation.check_files(key, pair, files)
    return files


def _measure_candidate(base, pair, inputs, context, parts, data, mapping, monkeypatch):
    key, updated = candidate(base, pair)
    metadata, source = updated
    with TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        work = root / "worker"
        env = interpreter._prepare(work, metadata, data)
        version = interpreter._verify_environment(env, metadata, source, 30)
        assert not python_runtime.executable(work).samefile(sys.executable)
        calls = []

        def run(values, params):
            result = interpreter._run(env, updated, values, params)
            assert result.keys() == metadata["outputs"].keys()
            interpreter._validate_values(result, metadata["outputs"])
            calls.append(dict(inputs_sha256=analysis._digest(values), parameters=params,
                              outputs_sha256=analysis._digest(result)))
            return result

        evidence = _references(key, base, updated, run, root, mapping, monkeypatch)
        assert calls
        prior = json.loads(parts["validation.json"])["cases"]
        comparisons = [_compare(metadata, old, live) for old, live in zip(prior, evidence["cases"], strict=True)]
        files = _files(key, base, parts, updated, evidence)
        check = _probe_worker(key, updated, inputs, context, env, version)
        assert check.pop("identity") == key
        check["original_run"] = check.pop("baseline")
        assert all(v["outcome"] == "unchanged" for v in check["additional_metadata"])
    return dict(identity=key, base=base, files={k: sha256(v).hexdigest() for k, v in files.items()},
                contents={k: v.decode() for k, v in files.items()}, reference_replay=comparisons,
                positive_calls=calls, **check)


@pytest.mark.skipif(not os.getenv("OPERONSI_CANDIDATES_OUT"), reason="Requires verified base and audited cases")
def test_form_repair_candidates(tmp_path, record_property, monkeypatch):
    digest = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    rows, packages, mapping = _packages(Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]), digest, tmp_path / "wheels")
    samples = _batch_examples(rows, examples())
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    if mapping is not None:
        blob_store.add_asset(data, str(mapping))
    results = []
    for base, (_, pair, inputs, context) in sorted(samples.items()):
        if base[:2] not in VERSIONS:
            continue
        row = rows[base]
        folder = base[2] if base[0] == "tables" else base[2].split(".", 1)[1]
        parts = {k: packages[row["wheel"]][folder + "/" + k] for k in table_wheel.OPERATOR_FILES}
        assert {k: sha256(v).hexdigest() for k, v in parts.items()} == row["files"]
        assert parts["operator.py"] == pair[1].encode() and json.loads(parts["operator.json"]) == pair[0]
        result = _measure_candidate(base, pair, inputs, context, parts, data, mapping, monkeypatch)
        results.append(dict(result, role=row["role"]))
    expected = VERSIONS.keys() - ({TABLES} if mapping is None else set())
    assert {r["base"][:2] for r in results} == expected
    assert {r["base"] for r in results} == {k for k in rows if k[:2] in VERSIONS}
    counts = Counter(t["outcome"] for r in results for t in r["tests"])
    summary = dict(operators=len(results), roles=Counter(r["role"] for r in results),
                   comparisons=sum(len(r["reference_replay"]) for r in results), outcomes=counts,
                   base_sums_sha256=digest, platform=sys.platform, runtime_sha256=SHA256,
                   acceptance=False, registered=False, candidate_capsules=False)
    report = dict(summary, results=results, scope="Test-only candidate files. Independent reference comparisons "
                  "and direct worker runs on original local inputs. No publication or candidate run records.")
    _write(Path(os.environ["OPERONSI_CANDIDATES_OUT"]), canonical(report))
    record_property("form_candidates", canonical(summary).decode())
    assert all(r["all_rejected"] for r in results), counts


def test_candidate_input_check_is_independent_of_platform():
    good = dict(dims=["sample", "feature"], data=[[None, 1], [0, 2]],
                labels={"sample": {"b": 1, "a": 0}, "feature": {"x": 0, "y": 1}},
                info=dict(missing_code=None, batch=["", "NA"], note="independent"),
                axis_info={"sample": ["batch"]})
    _check_matrix_input(good)
    for _, values in probes(("x", "1", "y"), {"inputs": {"form": "form"}}, {"form": good}):
        with pytest.raises(ValueError):
            _check_matrix_input(values["form"])
